import threading
import time

import pytest

from adlc import server
from adlc.graph import KnowledgeGraph


def test_bridge_preserves_approval_gates_and_serves_run_artifacts(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "OUT", tmp_path)
    run = server.Run({
        "name": "Bridge Demo",
        "intent": "A simple customer portal where users can register, submit and track service requests",
        "llm": "mock", "tracker": "jira", "live": False, "confirmLive": False,
    })
    worker = threading.Thread(target=server._start, args=(run,), daemon=True)
    worker.start()
    deadline = time.time() + 30
    decisions = []
    while worker.is_alive() and time.time() < deadline:
        with run.lock:
            if run.pending and run.answer is None:
                stage = run.pending["stage"]
                decisions.append(stage)
                run.answer = ("approve", "")
                run.lock.notify_all()
        time.sleep(.01)
    worker.join(timeout=1)
    assert not worker.is_alive(), "workflow did not finish after approval"
    assert run.status == "completed", run.error
    assert run.result["tests_passed"] is True
    assert decisions == ["requirements", "stories", "design", "work-items", "construction"]
    files = {f.relative_to(run.root).as_posix() for f in run.root.rglob("*") if f.is_file()}
    assert {"specs/requirements.md", "graph.json", "TRACEABILITY.md", "audit.jsonl", "workitems.json"} <= files
    graph = KnowledgeGraph.load(run.root / "graph.json")
    assert len(graph.coverage()) == 3 and all(r["complete"] for r in graph.coverage())
    assert server._artifact_path(run.root, "specs/requirements.md").is_file()
    with pytest.raises(FileNotFoundError):
        server._artifact_path(run.root, "../../.env")


def test_bridge_validates_confirmation_and_intent():
    base = {"name": "Project", "intent": "A useful intent with several meaningful words", "llm": "mock", "tracker": "jira", "live": True}
    assert "Confirm live tracker writes" in server._validate_start(base)
    base["confirmLive"] = True
    base["live"] = False
    assert server._validate_start(base) is None
    base["intent"] = "..."
    assert "four meaningful words" in server._validate_start(base)


def test_bridge_repairs_only_finished_failing_runs(tmp_path, monkeypatch):
    import json
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    from adlc.llm import MockLLM

    class Flaky(MockLLM):
        fixed = False

        def _developer(self, p):
            out = super()._developer(p)
            return out if Flaky.fixed else {**out, "code": "def run(payload=None):\n    raise RuntimeError('x')\n"}

    monkeypatch.setattr(server, "OUT", tmp_path)
    monkeypatch.setattr(server, "RUNS", {})
    monkeypatch.setattr(server, "get_llm", lambda _: Flaky())
    run = server.Run({"name": "Fix Me", "intent": "A portal where users can register", "llm": "mock",
                      "tracker": "local", "live": False})
    monkeypatch.setattr(run, "review", lambda *_: ("approve", ""))
    server.RUNS[run.id] = run
    server._start(run)
    assert run.status == "completed" and run.result["tests_passed"] is False
    (run.root / "specs" / "stories.json").unlink()  # runs made by older versions fall back to the event history

    http = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()

    def post():
        req = urllib.request.Request(f"http://127.0.0.1:{http.server_port}/api/runs/{run.id}/repair", data=b"{}",
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    try:
        items = (run.root / "workitems.jsonl").read_bytes()
        Flaky.fixed = True
        code, snap = post()
        assert code == 202 and snap["activity"]["stage"] == "verification"
        deadline = time.time() + 60
        while run.status == "running" and time.time() < deadline:
            time.sleep(.02)
        assert run.status == "completed" and run.error is None and run.result["tests_passed"] is True
        assert run.activity is None and (run.root / "workitems.jsonl").read_bytes() == items
        assert post()[0] == 409  # nothing left to repair
    finally:
        http.shutdown()
        http.server_close()


def test_restart_during_repair_keeps_the_finished_run(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "OUT", tmp_path)
    monkeypatch.setattr(server, "RUNS", {})
    run = server.Run({"name": "X"})
    run.status, run.result = "running", {"tests_passed": False}
    run._persist()
    server._restore_runs()
    assert server.RUNS[run.id].status == "completed" and "again" in server.RUNS[run.id].error
