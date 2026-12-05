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
