"""Local HTTP bridge for the React UI. Run with ``python -m adlc.server``."""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .cli import DEFAULT_KB, _load_dotenv
from .graph import KnowledgeGraph
from .llm import get_llm, slugify
from .rag import KnowledgeBase
from .trackers import LocalTracker, get_tracker
from .tryit import TrySession
from .workflow import MAX_REVISIONS, Config, Rejected, Workflow

OUT = Path(os.getenv("ADLC_OUT", "out")).resolve()
RUNS: dict[str, "Run"] = {}
MAX_TRY_SESSIONS = 5
LOCK = threading.RLock()
STAGES = {"requirements", "stories", "design", "work-items", "construction"}


class Run:
    def __init__(self, data: dict):
        self.id = uuid.uuid4().hex
        self.lock = threading.Condition()
        self.data = data
        self.events: list[dict] = []
        self.status = "queued"
        self.pending: dict | None = None
        self.answer: tuple[str, str] | None = None
        self.root: Path | None = None
        self.error: str | None = None
        self.result: dict = {}
        self.trial: TrySession | None = None  # try-it page: calls the generated code
        self.activity: dict | None = None  # which agent is working now; not stored in the event history

    def _persist(self):
        """Store a local recovery record so server restarts do not erase run history."""
        folder = OUT / ".runs"
        folder.mkdir(parents=True, exist_ok=True)
        payload = {
            "id": self.id, "data": self.data, "events": self.events[-200:], "status": self.status,
            "pending": self.pending, "answer": self.answer, "root": str(self.root) if self.root else None,
            "error": self.error, "result": self.result,
        }
        target = folder / f"{self.id}.json"
        temp = folder / f"{self.id}.tmp"
        temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temp.replace(target)

    def _delete_persisted(self):
        (OUT / ".runs" / f"{self.id}.json").unlink(missing_ok=True)

    def emit(self, event: dict):
        with self.lock:
            if event["type"] == "agent_started":
                self.activity = {k: v for k, v in event.items() if k != "type"}
                return
            if event["type"] in {"approval_required", "run_completed", "run_stopped", "run_failed", "repair_failed"}:
                self.activity = None
            self.events.append(event)
            if len(self.events) > 200:
                self.events = self.events[-200:]
            if event["type"] == "approval_required":
                self.status = "waiting_approval"
                self.pending = event
            elif event["type"] == "stage_started":
                self.status = "running"
            elif event["type"] == "run_completed":
                self.status = "completed"
                self.result = {k: v for k, v in event.items() if k != "type"}
            self._persist()
            self.lock.notify_all()

    def review(self, stage: str, output: dict, summary: str) -> tuple[str, str]:
        if stage in STAGES:
            with self.lock:
                attempt = next((e.get("attempt", 1) for e in reversed(self.events)
                                if e.get("type") == "stage_result" and e.get("stage") == stage), 1)
                self.pending = {"type": "approval_required", "stage": stage, "summary": summary,
                                "output": output, "attempt": attempt}
                self.status = "waiting_approval"
                self._persist()
                self.lock.notify_all()
                while self.answer is None:
                    self.lock.wait()
                answer, feedback = self.answer
                self.answer = None
                self.pending = None
                self.status = "running"
                return answer, feedback
        return "approve", ""

    def snapshot(self):
        with self.lock:
            return {"id": self.id, "status": self.status, "events": self.events[-100:],
                    "pending": self.pending, "result": self.result, "error": self.error, "activity": self.activity,
                    "outDir": str(self.root) if self.root else None,
                    "config": {"tracker": self.data.get("tracker"), "live": bool(self.data.get("live"))}}


def _start(run: Run):
    try:
        name = run.data["name"].strip()
        intent = run.data["intent"].strip()
        llm_name, tracker_name = run.data["llm"], run.data["tracker"]
        if len(re.findall(r"[A-Za-z]{3,}", intent)) < 4:
            raise ValueError("Describe the project in a complete sentence (at least four meaningful words).")
        if llm_name not in {"mock", "openai", "anthropic"}:
            raise ValueError("Choose mock, OpenAI, or Anthropic.")
        if tracker_name not in {"local", "ado", "jira", "asana", "github"}:
            raise ValueError("Choose local, Azure DevOps, Jira, Asana, or GitHub Issues.")
        if llm_name == "openai" and not os.getenv("OPENAI_API_KEY"):
            raise ValueError("Set OPENAI_API_KEY in the server environment or .env before choosing OpenAI.")
        if llm_name == "anthropic" and not os.getenv("ANTHROPIC_API_KEY"):
            raise ValueError("Set ANTHROPIC_API_KEY in the server environment or .env before choosing Anthropic.")
        live = bool(run.data.get("live")) and tracker_name != "local"
        if run.data.get("live") and tracker_name == "local":
            raise ValueError("Local work items are written to the run output and do not use live mode.")
        run.status = "running"
        run.emit({"type": "stage_started", "stage": "inception"})
        root = OUT / slugify(name, "-") / run.id
        run.root = root
        run._persist()
        tracker = get_tracker(tracker_name, root, live=live, project_name=name)
        cfg = Config(name=name, intent=intent, out_dir=OUT, llm=get_llm(llm_name), tracker=tracker,
                     knowledge=KnowledgeBase.from_dir(Path(os.getenv("ADLC_KNOWLEDGE", str(DEFAULT_KB)))),
                     review=run.review, on_event=run.emit, run_id=run.id)
        result = Workflow(cfg).run()
        run.root = result.out_dir
        if run.status not in ("completed", "stopped"):
            run.status = "completed"
    except Rejected as exc:
        run.error = f"Stopped at approval gate: {exc}"
        run.status = "stopped"
        run.emit({"type": "run_stopped", "reason": str(exc)})
    except Exception as exc:  # surface actionable details without process crash
        run.error = str(exc)
        run.status = "failed"
        run.emit({"type": "run_failed", "error": run.error})


def _run_stories(run: Run) -> list[dict]:
    saved = run.root / "specs" / "stories.json"
    if saved.is_file():
        return json.loads(saved.read_text(encoding="utf-8"))
    for event in reversed(run.events):  # runs made before stories.json existed
        if event.get("type") == "stage_result" and event.get("stage") == "stories":
            return event["output"]["stories"]
    raise ValueError("The stories for this run are no longer available; start a new run.")


def _close_trial(run: Run):
    with run.lock:
        trial, run.trial = run.trial, None
    if trial:
        trial.reset()


def _trial(run: Run) -> TrySession:
    with run.lock:
        if run.trial is None:
            run.trial = TrySession(run.root, _run_stories(run))
        trial = run.trial
    with LOCK:
        others = [r for r in RUNS.values() if r is not run and r.trial]
    for old in others[:max(0, len(others) + 1 - MAX_TRY_SESSIONS)]:
        _close_trial(old)
    return trial


def _repair(run: Run, feedback: str):
    """Retest and repair a completed run whose tests failed. Never touches the tracker."""
    try:
        cfg = Config(name=run.data["name"].strip(), intent=run.data["intent"].strip(), out_dir=run.root.parent.parent,
                     llm=get_llm(run.data["llm"]), tracker=LocalTracker(run.root / "workitems.jsonl"),
                     knowledge=KnowledgeBase.from_dir(Path(os.getenv("ADLC_KNOWLEDGE", str(DEFAULT_KB)))),
                     on_event=run.emit, run_id=run.id)
        Workflow(cfg).repair(_run_stories(run), feedback, run.result.get("refs"))
    except Exception as exc:  # keep the earlier result so the user can try again
        with run.lock:
            run.error = f"Repair did not finish: {exc}"
            run.status = "completed"
            run.emit({"type": "repair_failed", "error": run.error})


def _validate_start(body: dict) -> str | None:
    if not isinstance(body, dict):
        return "Request body must be a JSON object."
    if not isinstance(body.get("name"), str) or not body["name"].strip() or len(body["name"]) > 100:
        return "Enter a project name (1–100 characters)."
    if not isinstance(body.get("intent"), str) or not body["intent"].strip() or len(body["intent"]) > 30000:
        return "Enter project intent, or provide it from a text file (maximum 30,000 characters)."
    if len(re.findall(r"[A-Za-z]{3,}", body["intent"])) < 4:
        return "Describe the project in a complete sentence with at least four meaningful words."
    if body.get("llm") not in {"mock", "openai", "anthropic"}:
        return "Choose mock, OpenAI, or Anthropic."
    if body.get("tracker") not in {"local", "ado", "jira", "asana", "github"}:
        return "Choose local, Azure DevOps, Jira, Asana, or GitHub Issues."
    if body.get("live") not in (None, False, True) or body.get("confirmLive") not in (None, False, True):
        return "Live mode and its confirmation must be selected explicitly."
    if body.get("live") and not body.get("confirmLive"):
        return "Confirm live tracker writes before starting this run."
    if body.get("live") and body.get("tracker") == "local":
        return "Local work items are written to the run output and do not use live mode."
    if body.get("llm") == "openai" and not os.getenv("OPENAI_API_KEY"):
        return "Set OPENAI_API_KEY in the server environment or .env before choosing OpenAI."
    if body.get("llm") == "anthropic" and not os.getenv("ANTHROPIC_API_KEY"):
        return "Set ANTHROPIC_API_KEY in the server environment or .env before choosing Anthropic."
    if body.get("live"):
        required = {"ado": ("ADLC_ADO_ORG", "ADLC_ADO_PAT"),
                    "jira": ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_TOKEN", "JIRA_PROJECT"),
                    "asana": ("ASANA_TOKEN", "ASANA_PROJECT_GID"),
                    "github": ("GITHUB_TOKEN", "GITHUB_REPO")}[body["tracker"]]
        missing = [key for key in required if not os.getenv(key)]
        if missing:
            return f"Set tracker credentials in the server environment or .env: {', '.join(missing)}."
    return None


def _restore_runs():
    """Restore prior snapshots; mark nonterminal runs interrupted instead of silently losing them."""
    folder = OUT / ".runs"
    if not folder.is_dir():
        return
    for record in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            saved = json.loads(record.read_text(encoding="utf-8"))
            run = Run(saved["data"])
            run.id = saved["id"]
            run.events = saved.get("events", [])[-200:]
            run.status = saved.get("status", "failed")
            run.pending = saved.get("pending")
            answer = saved.get("answer")
            run.answer = tuple(answer) if answer else None
            run.root = Path(saved["root"]) if saved.get("root") else None
            run.error = saved.get("error")
            run.result = saved.get("result", {})
            if run.status in {"queued", "running", "waiting_approval"}:
                run.pending = None
                if run.result:  # interrupted during a later repair: the finished run is still usable
                    run.status = "completed"
                    run.error = "The bridge restarted during the repair. You can repair and retest again."
                    RUNS[run.id] = run
                    run._persist()
                    continue
                run.status = "failed"
                run.error = "The bridge restarted before this run finished; the run was interrupted and cannot resume."
                run.events.append({"type": "run_failed", "error": run.error})
            RUNS[run.id] = run
            run._persist()
        except (OSError, ValueError, KeyError, TypeError):
            continue


def _artifact_path(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise FileNotFoundError("Artifact not found in this run.")
    return target


class Handler(BaseHTTPRequestHandler):
    server_version = "ADLCBridge/1.0"

    def log_message(self, *_):
        pass

    def _json(self, code: int, body: dict):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", os.getenv("ADLC_UI_ORIGIN", "http://localhost:3000"))
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(raw)

    def _host_error(self) -> str | None:
        """Block DNS rebinding: only answer requests addressed to a known local host name."""
        host = (self.headers.get("Host") or "").strip().lower()
        name = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.rsplit(":", 1)[0]
        extra = {h.strip().lower() for h in os.getenv("ADLC_ALLOWED_HOSTS", "").split(",") if h.strip()}
        allowed = {"localhost", "127.0.0.1", "::1", os.getenv("ADLC_API_HOST", "127.0.0.1").lower()} | extra
        return None if name in allowed else "Host not allowed."

    def do_OPTIONS(self):
        bad = self._host_error()
        if bad:
            return self._json(403, {"error": bad})
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", os.getenv("ADLC_UI_ORIGIN", "http://localhost:3000"))
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _csrf_error(self) -> str | None:
        """Reject cross-site writes: browsers cannot send application/json cross-origin without a preflight."""
        origin = self.headers.get("Origin")
        if origin and origin != os.getenv("ADLC_UI_ORIGIN", "http://localhost:3000"):
            return "Origin not allowed."
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            return "Content-Type must be application/json."
        return None

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length.") from exc
        if length < 0 or length > 1_000_000:
            raise ValueError("Request body too large.")
        try:
            value = json.loads(self.rfile.read(length) or b"{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Request body must contain valid JSON.") from exc
        if not isinstance(value, dict):
            raise ValueError("Request body must be a JSON object.")
        return value

    def do_POST(self):
        path = urlparse(self.path).path.strip("/").split("/")
        csrf = self._host_error() or self._csrf_error()
        if csrf:
            return self._json(403, {"error": csrf})
        try:
            body = self._body()
            if path == ["api", "runs"]:
                validation_error = _validate_start(body)
                if validation_error:
                    return self._json(400, {"error": validation_error})
                run = Run(body)
                with LOCK:
                    RUNS[run.id] = run
                    for old_id, old_run in list(RUNS.items()):
                        if len(RUNS) <= 100:
                            break
                        if old_id != run.id and old_run.status in {"completed", "failed", "stopped"}:
                            old_run._delete_persisted()
                            _close_trial(old_run)
                            del RUNS[old_id]
                threading.Thread(target=_start, args=(run,), daemon=True).start()
                return self._json(202, run.snapshot())
            if len(path) == 4 and path[:2] == ["api", "runs"] and path[3] == "action":
                run = RUNS.get(path[2])
                if not run:
                    return self._json(404, {"error": "Run not found."})
                decision, feedback = body.get("decision"), body.get("feedback", "")
                with run.lock:
                    if not run.pending:
                        return self._json(409, {"error": "There is no approval waiting for this run."})
                    stage = run.pending.get("stage")
                    allowed = {"approve", "revise", "quit"}
                    if decision not in allowed:
                        return self._json(400, {"error": f"Unsupported decision for {stage}."})
                    if decision == "revise" and run.pending.get("attempt", 1) > MAX_REVISIONS:
                        return self._json(409, {"error": "No revisions remain for this stage. Approve it or quit."})
                    if decision == "revise" and (not isinstance(feedback, str) or not feedback.strip() or len(feedback) > 4000):
                        return self._json(400, {"error": "Provide revision feedback (maximum 4,000 characters)."})
                    run.answer = (decision, feedback.strip() if isinstance(feedback, str) else "")
                    run.pending = None
                    run.status = "running"
                    run._persist()
                    run.lock.notify_all()
                return self._json(200, run.snapshot())
            if len(path) == 4 and path[:2] == ["api", "runs"] and path[3] == "repair":
                run = RUNS.get(path[2])
                if not run:
                    return self._json(404, {"error": "Run not found."})
                feedback = body.get("feedback", "")
                if not isinstance(feedback, str) or len(feedback) > 4000:
                    return self._json(400, {"error": "Repair guidance must be text (maximum 4,000 characters)."})
                with run.lock:
                    if run.status != "completed" or run.result.get("tests_passed") is not False:
                        return self._json(409, {"error": "Only a completed run with failing tests can be repaired."})
                    if not run.root or not (run.root / "graph.json").is_file():
                        return self._json(409, {"error": "This run's files are no longer available; start a new run."})
                    run.status, run.error = "running", None
                    run.activity = {"stage": "verification", "role": "test_runner"}
                    run._persist()
                _close_trial(run)  # the code is about to change
                threading.Thread(target=_repair, args=(run, feedback.strip()), daemon=True).start()
                return self._json(202, run.snapshot())
            if len(path) == 4 and path[:2] == ["api", "runs"] and path[3] == "try":
                run = RUNS.get(path[2])
                if not run:
                    return self._json(404, {"error": "Run not found. Start the workflow again to create a new one."})
                if run.status != "completed":  # only code the user has already approved for execution
                    return self._json(409, {"error": "The generated code can be tried once the run has completed."})
                if not run.root or not (run.root / "graph.json").is_file():
                    return self._json(409, {"error": "This run's files are no longer available; start a new run."})
                action = body.get("action")
                if action == "open":
                    return self._json(200, {"name": run.data.get("name", ""), "stories": _trial(run).describe()})
                if action == "run":
                    return self._json(200, _trial(run).call(str(body.get("story")), body.get("payload")))
                if action == "reset":
                    _close_trial(run)
                    return self._json(200, {"ok": True})
                return self._json(400, {"error": "Choose open, run, or reset."})
            return self._json(404, {"error": "Unknown endpoint."})
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            return self._json(400, {"error": str(exc)})

    def do_GET(self):
        parts = [unquote(x) for x in urlparse(self.path).path.strip("/").split("/")]
        bad = self._host_error()
        if bad:
            return self._json(403, {"error": bad})
        try:
            if parts == ["api", "health"]:
                return self._json(200, {"ok": True})
            if len(parts) >= 3 and parts[:2] == ["api", "runs"]:
                run = RUNS.get(parts[2])
                if not run:
                    return self._json(404, {"error": "Run not found."})
                if len(parts) == 3:
                    return self._json(200, run.snapshot())
                if len(parts) == 4 and parts[3] == "artifacts":
                    if not run.root:
                        return self._json(200, {"artifacts": []})
                    files = []
                    for file in run.root.rglob("*"):
                        if file.is_file() and "__pycache__" not in file.parts and file.resolve().is_relative_to(run.root.resolve()):
                            files.append(file.relative_to(run.root).as_posix())
                    return self._json(200, {"artifacts": sorted(files)})
                if len(parts) >= 5 and parts[3] == "artifacts":
                    if not run.root:
                        return self._json(404, {"error": "Run output is not available yet."})
                    try:
                        target = _artifact_path(run.root, "/".join(parts[4:]))
                    except FileNotFoundError:
                        return self._json(404, {"error": "Artifact not found in this run."})
                    return self._json(200, {"path": target.relative_to(run.root).as_posix(),
                                            "content": target.read_text(encoding="utf-8", errors="replace")[:200000]})
                if len(parts) == 4 and parts[3] == "trace":
                    if not run.root or not (run.root / "graph.json").is_file():
                        return self._json(409, {"error": "Traceability is available after the workflow completes."})
                    graph = KnowledgeGraph.load(run.root / "graph.json")
                    node = self.path_query().get("node", [None])[0]
                    if node:
                        if node not in graph.nodes:
                            return self._json(404, {"error": f"Unknown graph node: {node}"})
                        return self._json(200, {"impact": graph.impact(node)})
                    return self._json(200, {"coverage": graph.coverage()})
            return self._json(404, {"error": "Unknown endpoint."})
        except Exception as exc:
            return self._json(400, {"error": str(exc)})

    def path_query(self):
        from urllib.parse import parse_qs
        return parse_qs(urlparse(self.path).query)


def main():
    global OUT
    _load_dotenv()
    OUT = Path(os.getenv("ADLC_OUT", "out")).resolve()
    address = os.getenv("ADLC_API_HOST", "127.0.0.1")
    port = int(os.getenv("ADLC_API_PORT", "8765"))
    OUT.mkdir(parents=True, exist_ok=True)
    _restore_runs()
    print(f"ADLC API listening on http://{address}:{port} (output: {OUT})")
    ThreadingHTTPServer((address, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
