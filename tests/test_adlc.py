import json
from pathlib import Path

import pytest

from adlc.graph import KnowledgeGraph
from adlc.llm import AnthropicLLM, MockLLM, OpenAILLM, extract_json
from adlc.rag import KnowledgeBase
from adlc.trackers import Asana, AzureDevOps, GitHubIssues, Jira, LocalTracker, WorkItem
from adlc.workflow import Config, Rejected, Workflow

KB_DIR = Path(__file__).resolve().parent.parent / "knowledge"
INTENT = "A claims portal where customers can register, track claims and upload documents"


def test_extract_json_handles_fences():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}


def test_rag_retrieves_relevant_standard():
    kb = KnowledgeBase.from_dir(KB_DIR)
    top = kb.search("upload documents virus scan size limit", k=1)[0]
    assert top["source"] == "api-standards.md" and top["heading"] == "Document upload"


def test_graph_coverage_and_impact():
    g = KnowledgeGraph()
    g.add_node("REQ-1", "requirement", title="x")
    g.add_node("US-1", "story")
    g.add_node("C", "code")
    g.add_edge("REQ-1", "refined_into", "US-1")
    g.add_edge("US-1", "realized_by", "C")
    assert g.coverage()[0]["complete"] is False  # no test yet
    assert {n["id"] for n in g.impact("REQ-1")["affects"]} == {"US-1", "C"}
    assert [n["id"] for n in g.impact("C")["because_of"]] == ["US-1", "REQ-1"]


def test_graph_rejects_unknown_nodes():
    with pytest.raises(KeyError):
        KnowledgeGraph().add_edge("a", "r", "b")


@pytest.mark.parametrize(
    "cls,needle",
    [
        (AzureDevOps, "_apis/wit/workitems/$User%20Story"),
        (Jira, "/rest/api/3/issue"),
        (Asana, "/api/1.0/tasks/P1/subtasks"),
        (GitHubIssues, "/issues"),
    ],
)
def test_tracker_request_shape(cls, needle):
    t = cls(dry_run=True)
    ref = t.create(WorkItem("story", "T", "D", parent_ref="P1", labels=["REQ-1"]))
    assert ref.endswith("-DRY-1")
    req = t.requests[0]
    assert needle in req.url
    assert req.redacted()["headers"]["Authorization"] == "***"


def _ops(req):
    return {op["path"]: op["value"] for op in req.body}


def test_ado_agile_story_uses_acceptance_field_and_html(monkeypatch):
    monkeypatch.setenv("ADLC_ADO_ORG", "acme")
    monkeypatch.setenv("ADLC_ADO_PROJECT", "My Project")
    req = AzureDevOps().build(WorkItem("story", "T", "a <b>\nline2", "42", ["REQ-1"], ["Given x <y>"]))
    assert "/acme/My%20Project/_apis/wit/workitems/$User%20Story" in req.url
    ops = _ops(req)
    assert ops["/fields/System.Description"] == "a &lt;b&gt;<br>line2"
    assert ops["/fields/Microsoft.VSTS.Common.AcceptanceCriteria"] == "<ul><li>Given x &lt;y&gt;</li></ul>"
    assert ops["/fields/System.Tags"] == "REQ-1"
    assert req.headers["Content-Type"] == "application/json-patch+json"


def test_ado_process_templates(monkeypatch):
    monkeypatch.setenv("ADLC_ADO_PROCESS", "scrum")
    assert "$Product%20Backlog%20Item" in AzureDevOps().build(WorkItem("story", "T")).url
    monkeypatch.setenv("ADLC_ADO_PROCESS", "basic")
    req = AzureDevOps().build(WorkItem("story", "T", "d", acceptance=["A1"]))
    assert "$Issue" in req.url
    ops = _ops(req)
    assert "/fields/Microsoft.VSTS.Common.AcceptanceCriteria" not in ops
    assert "A1" in ops["/fields/System.Description"]  # folded into description
    monkeypatch.setenv("ADLC_ADO_PROCESS", "nope")
    with pytest.raises(ValueError):
        AzureDevOps().build(WorkItem("story", "T"))


def test_ado_epic_type_and_area_iteration(monkeypatch):
    monkeypatch.setenv("ADLC_ADO_EPIC_TYPE", "Feature")
    monkeypatch.setenv("ADLC_ADO_AREA", "P\\Team")
    monkeypatch.setenv("ADLC_ADO_ITERATION", "P\\Sprint 1")
    epic = AzureDevOps().build(WorkItem("epic", "E"))
    assert "$Feature" in epic.url and "/fields/System.IterationPath" not in _ops(epic)
    task = AzureDevOps().build(WorkItem("task", "T"))
    assert _ops(task)["/fields/System.IterationPath"] == "P\\Sprint 1"


def test_ado_check_without_credentials(monkeypatch):
    for k in ("ADLC_ADO_ORG", "ADLC_ADO_PROJECT", "ADLC_ADO_PAT"):
        monkeypatch.delenv(k, raising=False)
    msg = AzureDevOps().check()
    assert msg.startswith("FAILED") and "ADLC_ADO_ORG" in msg


def test_ado_links_parent_and_jira_sets_parent():
    ado = AzureDevOps().build(WorkItem("task", "T", parent_ref="42"))
    assert any(op["path"] == "/relations/-" for op in ado.body)
    jira = Jira().build(WorkItem("task", "T", parent_ref="PROJ-7"))
    assert jira.body["fields"]["parent"] == {"key": "PROJ-7"}
    assert jira.body["fields"]["issuetype"]["name"] == "Sub-task"


def _cfg(tmp_path, **kw):
    return Config(
        name="Claims Portal",
        intent=INTENT,
        out_dir=tmp_path,
        llm=MockLLM(),
        tracker=LocalTracker(tmp_path / "wi.jsonl"),
        knowledge=KnowledgeBase.from_dir(KB_DIR),
        **kw,
    )


def test_end_to_end_auto(tmp_path):
    res = Workflow(_cfg(tmp_path, auto_approve=True)).run()
    root = res.out_dir
    for f in ["specs/requirements.md", "specs/stories.md", "specs/design.md", "workitems.json",
              "graph.json", "TRACEABILITY.md", "audit.jsonl", "project/pyproject.toml"]:
        assert (root / f).exists(), f
    assert len(res.coverage) == 3 and all(c["complete"] for c in res.coverage)
    assert res.tests_passed, res.test_output
    assert "api-standards.md" in (root / "specs/design.md").read_text()  # RAG grounded the design


def test_gate_revision_then_approval(tmp_path):
    answers = iter(["n", "make it stricter", "y", "y", "y", "y", "y", "y"])
    seen = []

    def ask(prompt):
        seen.append(prompt)
        return next(answers)

    res = Workflow(_cfg(tmp_path, ask=ask)).run()
    audit = (res.out_dir / "audit.jsonl").read_text()
    assert '"decision": "revise"' in audit and "make it stricter" in audit


@pytest.mark.parametrize("auto,decision", [(True, "auto-approved"), (False, "approved")])
def test_construction_approval_is_audited_once(tmp_path, auto, decision):
    res = Workflow(_cfg(tmp_path, auto_approve=auto, ask=lambda _: "y")).run()
    events = [json.loads(line) for line in (res.out_dir / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
    gates = [e["decision"] for e in events if e["event"] == "gate" and e["stage"] == "construction"]
    assert gates == [decision]


@pytest.mark.parametrize("cls,default", [(OpenAILLM, "gpt-4.1"), (AnthropicLLM, "claude-sonnet-5-5")])
def test_blank_model_setting_uses_default(monkeypatch, cls, default):
    monkeypatch.setenv("ADLC_MODEL", "")  # .env.example ships with ADLC_MODEL blank
    assert cls(api_key="test").model == default


def test_gate_quit_stops_pipeline(tmp_path):
    with pytest.raises(Rejected):
        Workflow(_cfg(tmp_path, ask=lambda p: "q")).run()


def test_openai_provider_request_and_full_pipeline(tmp_path, monkeypatch):
    """Fake the OpenAI endpoint with MockLLM answers to prove the provider wiring end to end."""
    import io
    import json
    import urllib.request

    from adlc.llm import OpenAILLM

    seen = []

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    mock = MockLLM()

    def fake(req, timeout=0):
        body = json.loads(req.data)
        seen.append((req.full_url, req.headers["Authorization"], body))
        payload = json.loads(body["messages"][1]["content"].split("Input:\n", 1)[1].split("\n\nReturn ONLY", 1)[0])
        role = next(r for r in ("analyst", "pm", "architect", "scrum_master", "developer", "qa")
                    if r in _ROLE_HINTS(body["messages"][0]["content"]))
        text = mock.complete(role, "", "", "", payload)
        return R(json.dumps({"choices": [{"message": {"content": text}}]}).encode())

    def _ROLE_HINTS(system):
        return {"business analyst": ["analyst"], "product manager": ["pm"], "solution architect": ["architect"],
                "scrum master": ["scrum_master"], "senior developer": ["developer"], "QA engineer": ["qa"]
                }[next(k for k in ("business analyst", "product manager", "solution architect",
                                   "scrum master", "senior developer", "QA engineer") if k in system)]

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    cfg = _cfg(tmp_path, auto_approve=True)
    cfg.llm = OpenAILLM()
    res = Workflow(cfg).run()
    assert res.tests_passed
    url, auth, body = seen[0]
    assert url == "https://api.openai.com/v1/chat/completions" and auth == "Bearer sk-test"
    assert body["response_format"] == {"type": "json_object"} and "max_completion_tokens" in body


def test_cli_rejects_placeholder_intent(capsys):
    from adlc.cli import main

    with pytest.raises(SystemExit):
        main(["run", "--name", "X", "--intent", "..."])
    assert "placeholder" in capsys.readouterr().err


def test_cli_dry_run_banner_and_live_flag(tmp_path, capsys):
    from adlc.cli import main

    main(["run", "--name", "Claims Portal", "--out", str(tmp_path), "--tracker", "ado", "--auto-approve",
          "--intent", "A portal where customers can register, track claims and upload documents"])
    out = capsys.readouterr().out
    assert "DRY-RUN" in out and "NOTHING was sent" in out


def test_missing_pytest_is_reported_clearly(tmp_path, monkeypatch):
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a: None if n == "pytest" else real(n, *a))
    res = Workflow(_cfg(tmp_path, auto_approve=True)).run()
    assert not res.tests_passed and "pip install pytest" in res.test_output


def _fake_ado_types(monkeypatch, names):
    import io
    import json
    import urllib.request

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=0: R(json.dumps({"value": [{"name": n} for n in names]}).encode()))
    monkeypatch.setenv("ADLC_ADO_ORG", "acme")
    monkeypatch.setenv("ADLC_ADO_PROJECT", "P")
    monkeypatch.setenv("ADLC_ADO_PAT", "x")
    monkeypatch.delenv("ADLC_ADO_PROCESS", raising=False)


@pytest.mark.parametrize("names,proc,story", [
    (["Epic", "Issue", "Task"], "basic", "$Issue"),
    (["Epic", "Feature", "User Story", "Task", "Issue", "Bug"], "agile", "$User%20Story"),
    (["Epic", "Feature", "Product Backlog Item", "Task", "Bug"], "scrum", "$Product%20Backlog%20Item"),
])
def test_ado_autodetects_process_template(monkeypatch, names, proc, story):
    _fake_ado_types(monkeypatch, names)
    t = AzureDevOps(dry_run=False)
    assert t._detected == proc
    assert story in t.build(WorkItem("story", "T")).url
    assert t.check().startswith(f"OK: detected process template '{proc}'")


def test_ado_preflight_fails_before_creating_anything(monkeypatch):
    _fake_ado_types(monkeypatch, ["Epic", "Issue", "Task"])  # Basic project
    monkeypatch.setenv("ADLC_ADO_PROCESS", "agile")          # but user forced Agile
    with pytest.raises(RuntimeError, match="User Story"):
        AzureDevOps(dry_run=False)


class BrokenFirstDraftLLM(MockLLM):
    """Developer ships broken code on the first pass; the fixer repairs it."""

    name = "broken-first"
    qa_saw_code = []

    def _developer(self, p):
        out = super()._developer(p)
        out["code"] = "def run(payload=None):\n    raise RuntimeError('broken')\n"
        return out

    def _qa(self, p):
        if "code" in p:  # only record QA calls made by the workflow (not the mock fixer's internal call)
            BrokenFirstDraftLLM.qa_saw_code.append(p["code"])
        return super()._qa(p)

    def _fixer(self, p):
        assert "broken" in p["code"] and "RuntimeError" in p["test_output"]  # fixer sees code + failure output
        good = MockLLM._developer(self, {"story": p["story"], "package": p["package"]})["code"]
        test = MockLLM._qa(self, {"story": p["story"], "module": p["module"], "package": p["package"]})["test_code"]
        return {"code": good, "test_code": test}


class NeverFixedLLM(BrokenFirstDraftLLM):
    name = "never-fixed"

    def _fixer(self, p):
        return {"code": p["code"], "test_code": p["test_code"]}


def test_qa_receives_developer_code_and_failures_are_repaired(tmp_path):
    BrokenFirstDraftLLM.qa_saw_code.clear()
    cfg = _cfg(tmp_path, auto_approve=True)
    cfg.llm = BrokenFirstDraftLLM()
    res = Workflow(cfg).run()
    assert len(BrokenFirstDraftLLM.qa_saw_code) == 3
    assert all("broken" in c for c in BrokenFirstDraftLLM.qa_saw_code)
    assert res.tests_passed and all(c["verified"] for c in res.coverage)
    audit = (res.out_dir / "audit.jsonl").read_text()
    assert audit.count('"event": "repair"') == 3  # one repair per story
    assert "✅" in (res.out_dir / "TRACEABILITY.md").read_text()


def test_unfixable_code_is_reported_not_verified(tmp_path):
    cfg = _cfg(tmp_path, auto_approve=True)
    cfg.llm = NeverFixedLLM()
    res = Workflow(cfg).run()
    assert not res.tests_passed and "broken" in res.test_output
    assert all(c["complete"] and not c["verified"] for c in res.coverage)  # exists, but not passing
    assert "❌" in (res.out_dir / "TRACEABILITY.md").read_text()
    audit = (res.out_dir / "audit.jsonl").read_text()
    assert audit.count('"event": "repair"') == 6  # 3 stories x MAX_REPAIRS(2), then it stops


def test_extract_json_keeps_fences_inside_strings():
    from adlc.llm import extract_json

    raw = r'{"design_md": "# D\n```mermaid\ngraph TD\n```\nend", "components": []}'
    assert extract_json(raw)["design_md"].count("```") == 2
    assert extract_json('Sure!\n```json\n{"a": 1}\n```')["a"] == 1


def test_bridge_rejects_cross_site_posts():
    from adlc import server

    class H:
        def __init__(self, headers):
            self.headers = headers

    check = server.Handler._csrf_error
    assert check(H({"Content-Type": "text/plain"})) is not None
    assert check(H({"Content-Type": "application/json", "Origin": "https://evil.example"})) is not None
    assert check(H({"Content-Type": "application/json"})) is None
    assert check(H({"Content-Type": "application/json; charset=utf-8", "Origin": "http://localhost:3000"})) is None


def test_failed_live_push_is_rolled_back(monkeypatch, tmp_path):
    import io
    import json
    import urllib.request

    calls = []

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    def fake(req, timeout=0):
        calls.append((req.method, req.full_url))
        if req.method == "POST":
            if sum(c[0] == "POST" for c in calls) > 2:
                raise RuntimeError("boom")
            return R(json.dumps({"key": f"P-{len(calls)}"}).encode())
        return R(b"")

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    from adlc.trackers import Jira

    t = Jira(dry_run=False)
    t.create(WorkItem("epic", "E"))
    t.create(WorkItem("story", "S"))
    with pytest.raises(RuntimeError):
        t.create(WorkItem("task", "T"))
    assert t.rollback() == [] and t.created == []
    assert [c[0] for c in calls if c[0] == "DELETE"] == ["DELETE", "DELETE"]
    assert calls[-2][1].endswith("/P-2?deleteSubtasks=true") and calls[-1][1].endswith("/P-1?deleteSubtasks=true")


def test_bridge_rejects_unknown_host_header(monkeypatch):
    from adlc import server

    class H:
        def __init__(self, host):
            self.headers = {"Host": host}

    monkeypatch.delenv("ADLC_ALLOWED_HOSTS", raising=False)
    monkeypatch.setenv("ADLC_API_HOST", "127.0.0.1")
    check = server.Handler._host_error
    for ok in ("localhost:8765", "127.0.0.1:8765", "[::1]:8765", "localhost"):
        assert check(H(ok)) is None, ok
    for bad in ("evil.example:8765", "attacker.com", ""):
        assert check(H(bad)) is not None, bad


class FakeAdo:
    """In-memory Azure DevOps organization behind urlopen."""

    def __init__(self, monkeypatch, project=None, org_ok=True, create_error=None):
        import urllib.request

        self.projects = ["Other"]
        self.calls, self.polls = [], 0
        self.org_ok, self.create_error = org_ok, create_error
        monkeypatch.setattr(urllib.request, "urlopen", self)
        monkeypatch.setattr("adlc.trackers.time.sleep", lambda _: None)
        monkeypatch.setenv("ADLC_ADO_ORG", "acme")
        monkeypatch.setenv("ADLC_ADO_PAT", "x")
        monkeypatch.setenv("ADLC_ADO_PROCESS", "agile")
        monkeypatch.delenv("ADLC_ADO_EPIC_TYPE", raising=False)
        monkeypatch.setenv("ADLC_ADO_PROJECT", project or "")

    def __call__(self, req, timeout=0):
        import io
        import urllib.error
        from urllib.parse import unquote

        path = unquote(req.full_url.split("/acme/", 1)[1].split("?")[0])
        body = json.loads(req.data) if req.data else None
        self.calls.append((req.get_method(), path, body))

        def fail(code):
            raise urllib.error.HTTPError(req.full_url, code, "err", {}, io.BytesIO(b"detail"))

        if not self.org_ok:
            fail(404)
        if path == "_apis/projects" and req.get_method() == "GET":
            out = {"value": [{"name": n} for n in self.projects]}
        elif path == "_apis/projects":
            if self.create_error:
                fail(self.create_error)
            self.new, out = body["name"], {"id": "op1", "status": "queued"}
        elif path == "_apis/operations/op1":
            self.polls += 1
            if self.polls == 2:
                self.projects.append(self.new)
            out = {"id": "op1", "status": "succeeded" if self.polls == 2 else "inProgress"}
        elif path.split("/")[0] not in self.projects:
            fail(404)
        elif path.endswith("workitemtypes"):
            out = {"value": [{"name": n} for n in ("Epic", "User Story", "Task")]}
        else:
            out = {"id": len(self.calls)}
        return io.BytesIO(json.dumps(out).encode())

    def created(self):
        return [b for m, p, b in self.calls if m == "POST" and p == "_apis/projects"]


def test_ado_creates_missing_project_after_approval(monkeypatch, tmp_path):
    ado = FakeAdo(monkeypatch)
    asked = []

    def ask(_):
        asked.append(len(ado.created()))
        return "y"

    cfg = _cfg(tmp_path, ask=ask)
    cfg.tracker = AzureDevOps(dry_run=False, project_name="Claims: Portal")
    assert "does not exist yet" in cfg.tracker.check()
    res = Workflow(cfg).run()
    assert asked == [0, 0, 0, 0, 1]  # nothing is created before the work-items approval
    (body,) = ado.created()
    assert body["name"] == "Claims Portal" and body["visibility"] == "private"
    assert body["capabilities"]["processTemplate"]["templateTypeId"] == AzureDevOps.TEMPLATE_IDS["agile"]
    items = [p for _, p, _ in ado.calls if "/workitems/$" in p]
    assert len(items) == 13 and all(p.startswith("Claims Portal/") for p in items)
    assert "tracker_project_created" in (res.out_dir / "audit.jsonl").read_text(encoding="utf-8")


def test_ado_quit_leaves_no_project(monkeypatch, tmp_path):
    ado = FakeAdo(monkeypatch, "New One")
    answers = iter(["y", "y", "y", "q"])
    cfg = _cfg(tmp_path, ask=lambda _: next(answers))
    cfg.tracker = AzureDevOps(dry_run=False)
    with pytest.raises(Rejected):
        Workflow(cfg).run()
    assert ado.created() == []


def test_ado_reuses_existing_project_and_dry_run_never_creates(monkeypatch):
    ado = FakeAdo(monkeypatch, "Other")
    assert AzureDevOps(dry_run=False).prepare() is None
    monkeypatch.setenv("ADLC_ADO_PROJECT", "Missing")
    assert AzureDevOps(dry_run=True).prepare() is None
    assert ado.created() == []


def test_ado_project_creation_errors_are_clear(monkeypatch):
    FakeAdo(monkeypatch, "New One", create_error=403)
    with pytest.raises(RuntimeError, match="Project and Team"):
        AzureDevOps(dry_run=False).prepare()
    FakeAdo(monkeypatch, "New One", org_ok=False)
    with pytest.raises(RuntimeError, match="404"):
        AzureDevOps(dry_run=False)
    assert AzureDevOps().check().startswith("FAILED 404")


def test_repair_retests_a_finished_run_with_guidance(tmp_path):
    cfg = _cfg(tmp_path, auto_approve=True)
    cfg.llm = NeverFixedLLM()
    first = Workflow(cfg).run()
    assert not first.tests_passed
    seen, events = [], []

    class Guided(BrokenFirstDraftLLM):
        def _fixer(self, p):
            seen.append(p["reviewer_feedback"])
            return super()._fixer(p)

    cfg.llm, cfg.on_event = Guided(), events.append
    stories = json.loads((first.out_dir / "specs" / "stories.json").read_text(encoding="utf-8"))
    res = Workflow(cfg).repair(stories, "use the standard library", {"EP-1": "LOCAL-1"})
    assert res.tests_passed and res.out_dir == first.out_dir and res.refs == {"EP-1": "LOCAL-1"}
    assert set(seen) == {"use the standard library"}
    assert all(c["verified"] for c in KnowledgeGraph.load(res.out_dir / "graph.json").coverage())
    assert {e["role"] for e in events if e["type"] == "agent_started"} == {"test_runner", "fixer"}
