"""Try-it support: call a finished run's generated code from the UI, one long-lived child process per run.

The child keeps module state between calls (submit, then track) and is killed if a call hangs. Generated code runs
with the current user's permissions, as it does during verification, but without credentials in its environment.
"""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from .graph import KnowledgeGraph

HERE = Path(__file__).resolve().parent / "tryrun"
CALL_TIMEOUT = 10
EXAMPLES_TIMEOUT = 15
MAX_EXAMPLES = 8


def _env(**extra: str) -> dict:
    secret = re.compile(r"KEY|TOKEN|PAT$|SECRET|PASSWORD|CREDENTIAL", re.I)
    safe = {k: v for k, v in os.environ.items() if k.upper() == "PATH" or not secret.search(k)}
    return {**safe, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", **extra}


class TrySession:
    def __init__(self, root: Path, stories: list[dict]):
        self.project = root / "project"
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.replies: queue.Queue = queue.Queue()
        graph = KnowledgeGraph.load(root / "graph.json")
        self.stories = []
        for s in stories:
            links = [(rel, graph.nodes[d]) for src, rel, d in graph.edges if src == s["id"]]
            path = next(Path(n["path"]) for rel, n in links if rel == "realized_by")
            test = next(n for rel, n in links if rel == "verified_by")
            self.stories.append({**{k: s[k] for k in ("id", "req", "title", "as_a", "i_want", "so_that", "acceptance")},
                                 "module": f"{path.parent.name}.{path.stem}", "path": f"project/{path.as_posix()}",
                                 "passed": test.get("passed")})
        self._examples: list[dict] | None = None

    def describe(self) -> list[dict]:
        with self.lock:
            if self._examples is None:
                self._examples = self._capture()
            out = []
            for s in self.stories:
                mine, seen = [], set()
                for e in self._examples:
                    key = json.dumps(e["payload"], sort_keys=True)
                    if e["module"] == s["module"] and key not in seen:
                        seen.add(key)
                        mine.append({k: e[k] for k in ("test", "payload", "accepted")})
                mine.sort(key=lambda e: not e["accepted"])  # start from an input the code accepts
                out.append({**s, "examples": mine[:MAX_EXAMPLES]})
            return out

    def _capture(self) -> list[dict]:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            out = Path(tmp) / "examples.json"
            env = _env(PYTHONPATH=str(HERE), ADLC_CAPTURE_OUT=str(out),
                       ADLC_CAPTURE_MODULES=json.dumps([s["module"] for s in self.stories]))
            try:
                subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "adlc_capture",
                                "--continue-on-collection-errors", "tests"],
                               cwd=self.project, env=env, capture_output=True, stdin=subprocess.DEVNULL,
                               timeout=EXAMPLES_TIMEOUT)
                return json.loads(out.read_text(encoding="utf-8"))
            except (subprocess.TimeoutExpired, OSError, ValueError):
                return []  # examples are a convenience; the page works without them

    def _start(self):
        self.proc = subprocess.Popen(
            [sys.executable, str(HERE / "worker.py"), str(self.project / "src")], cwd=self.project, env=_env(),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.replies = replies = queue.Queue()
        stdout = self.proc.stdout

        def read():
            for line in stdout:
                replies.put(line)
            replies.put(None)

        threading.Thread(target=read, daemon=True).start()

    def call(self, story_id: str, payload) -> dict:
        story = next((s for s in self.stories if s["id"] == story_id), None)
        if not story:
            raise ValueError(f"Unknown story: {story_id}")
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            try:
                self.proc.stdin.write(json.dumps({"module": story["module"], "payload": payload}) + "\n")
                self.proc.stdin.flush()
                line = self.replies.get(timeout=CALL_TIMEOUT)
                if line is None:
                    raise OSError
                return json.loads(line)
            except queue.Empty:
                self._stop()
                return {"ok": False, "error": f"No answer within {CALL_TIMEOUT} seconds. Saved data was reset.", "printed": ""}
            except (OSError, ValueError):
                self._stop()
                return {"ok": False, "error": "The generated code stopped unexpectedly. Saved data was reset.", "printed": ""}

    def _stop(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            for pipe in (self.proc.stdin, self.proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
            self.proc = None

    def reset(self):
        with self.lock:
            self._stop()
