"""Work-item adapters. One interface, many trackers.

Each adapter builds an HTTP request (`build`) and, unless dry_run, sends it (`send`).
Dry-run is the default so the accelerator is safe to demo without credentials.
Add Linear / ServiceNow / ClickUp / monday.com by subclassing `Tracker`.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Request:
    method: str
    url: str
    headers: dict
    body: dict | list | None = None

    def redacted(self) -> dict:
        h = {k: ("***" if k.lower() == "authorization" else v) for k, v in self.headers.items()}
        return {"method": self.method, "url": self.url, "headers": h, "body": self.body}


@dataclass
class WorkItem:
    kind: str  # epic | story | task
    title: str
    description: str = ""
    parent_ref: str | None = None
    labels: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)


class Tracker:
    name = "base"

    def __init__(self, dry_run: bool = True):
        self.dry_run = dry_run
        self.requests: list[Request] = []
        self.created: list[str] = []  # refs of items really created (live), for rollback
        self._n = 0

    def prepare(self) -> dict | None:
        """Runs after the work-items approval, before the first item. Returns details of any container it created."""
        return None

    def build(self, item: WorkItem) -> Request:
        raise NotImplementedError

    def ref_from(self, response: dict) -> str:
        raise NotImplementedError

    def undo_request(self, ref: str) -> Request:
        """Request that removes (or, where deletion is impossible, closes) a created item."""
        raise NotImplementedError

    def rollback(self) -> list[str]:
        """Best-effort undo of every item created so far, newest first. Returns refs that could NOT be undone."""
        failed = []
        for ref in reversed(self.created):
            try:
                req = self.undo_request(ref)
                data = json.dumps(req.body).encode() if req.body is not None else None
                r = urllib.request.Request(req.url, data=data, headers=req.headers, method=req.method)
                with urllib.request.urlopen(r, timeout=60):
                    pass
            except Exception:  # keep going; report what is left behind
                failed.append(ref)
        self.created = [r for r in self.created if r in failed]
        return failed

    @staticmethod
    def text(item: WorkItem) -> str:
        """Description plus acceptance criteria, for trackers without a dedicated field."""
        if not item.acceptance:
            return item.description
        ac = "\n".join(f"- {a}" for a in item.acceptance)
        return f"{item.description}\n\nAcceptance criteria:\n{ac}".strip()

    def create(self, item: WorkItem) -> str:
        req = self.build(item)
        self.requests.append(req)
        self._n += 1
        if self.dry_run:
            return f"{self.name.upper()}-DRY-{self._n}"
        data = json.dumps(req.body).encode() if req.body is not None else None
        r = urllib.request.Request(req.url, data=data, headers=req.headers, method=req.method)
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                ref = self.ref_from(json.load(resp))
            self.created.append(ref)
            return ref
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:600]
            raise RuntimeError(f"{self.name} API {e.code} creating '{item.title}': {detail}") from e


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


class LocalTracker(Tracker):
    """Writes work items to a JSONL file. Default for offline demos."""

    name = "local"

    def __init__(self, path: str | Path, dry_run: bool = False):
        super().__init__(dry_run=False)
        self.path = Path(path)

    def build(self, item):  # not HTTP
        return Request("LOCAL", str(self.path), {}, item.__dict__)

    def create(self, item):
        self._n += 1
        ref = f"LOCAL-{self._n}"
        self.requests.append(self.build(item))
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ref": ref, **item.__dict__}) + "\n")
        return ref


class AzureDevOps(Tracker):
    """Azure DevOps Boards (REST API 7.1).

    Env: ADLC_ADO_ORG, ADLC_ADO_PAT (scopes: Work Items read & write; Project and Team read, write & manage
         if the accelerator should create a missing project)
    Optional: ADLC_ADO_PROJECT (default: the run's project name). A missing project is created in live mode.
    Optional: ADLC_ADO_PROCESS=agile|scrum|basic|cmmi (default agile),
              ADLC_ADO_EPIC_TYPE (default Epic; use Feature if your backlog levels require it),
              ADLC_ADO_AREA, ADLC_ADO_ITERATION (e.g. "MyProject\\Team A", "MyProject\\Sprint 1").
    """

    name = "ado"
    # process template -> (epic type is configurable, story type, has AcceptanceCriteria field)
    PROCESS = {
        "agile": ("User Story", True),
        "scrum": ("Product Backlog Item", True),
        "cmmi": ("Requirement", True),
        "basic": ("Issue", False),
    }

    DETECT = (("Product Backlog Item", "scrum"), ("User Story", "agile"), ("Requirement", "cmmi"), ("Issue", "basic"))

    # Built-in process template IDs (the same in every organization)
    TEMPLATE_IDS = {
        "agile": "adcc42ab-9882-485e-a3ed-7678f01f66bc",
        "scrum": "6b724908-ef14-45cf-84f8-768b5384da45",
        "cmmi": "27450541-8e31-4150-9947-dc59f998fc01",
        "basic": "b8a3a935-7e91-48b8-a94c-606d37c3e9f2",
    }
    CREATE_TIMEOUT = 180

    def __init__(self, dry_run: bool = True, project_name: str = ""):
        super().__init__(dry_run)
        self._project_name = re.sub(r"""[\\/:*?"'<>|;#$&%{},+=\[\]@~^`]+""", " ", project_name)
        self._project_name = " ".join(self._project_name.split())[:64].strip(" ._")
        self.needs_project = False
        self._detected: str | None = None
        self._type_names: list[str] | None = None
        if not dry_run and not self._creds():
            raise RuntimeError("Live Azure DevOps writes require ADLC_ADO_ORG and ADLC_ADO_PAT.")
        if not dry_run:
            if not self.project:
                raise RuntimeError("Set ADLC_ADO_PROJECT or use a project name that Azure DevOps accepts.")
            self._preflight()

    @property
    def project(self) -> str:
        return _env("ADLC_ADO_PROJECT", "") or self._project_name

    @staticmethod
    def _creds() -> bool:
        return bool(_env("ADLC_ADO_ORG", "") and _env("ADLC_ADO_PAT", ""))

    @staticmethod
    def _org_call(path: str, body: dict | None = None) -> dict:
        pat = base64.b64encode(f":{_env('ADLC_ADO_PAT', '')}".encode()).decode()
        req = urllib.request.Request(
            f"https://dev.azure.com/{_env('ADLC_ADO_ORG', '')}/_apis/{path}",
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Basic {pat}", "Content-Type": "application/json"},
            method="POST" if body is not None else "GET",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def _project_missing(self) -> bool:
        """After a 404: True if the organization answers but has no such project (else the org name is wrong)."""
        names = [p["name"].lower() for p in self._org_call("projects?$top=1000&api-version=7.1")["value"]]
        return self.project.lower() not in names

    def prepare(self) -> dict | None:
        """Create the missing project (private, Git) and wait until Azure DevOps has finished provisioning it."""
        if self.dry_run or not self.needs_project:
            return None
        process = (_env("ADLC_ADO_PROCESS", "") or "agile").lower()
        try:
            op = self._org_call("projects?api-version=7.1", {
                "name": self.project,
                "description": "Created by the ADLC accelerator",
                "visibility": "private",
                "capabilities": {"versioncontrol": {"sourceControlType": "Git"},
                                 "processTemplate": {"templateTypeId": self.TEMPLATE_IDS[process]}},
            })
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise RuntimeError(
                    f"Azure DevOps refused to create project '{self.project}' ({e.code}). The PAT needs the scope "
                    "'Project and Team: Read, write, & manage', and your account needs permission to create projects."
                ) from e
            raise RuntimeError(f"Azure DevOps could not create project '{self.project}' ({e.code}): "
                               f"{e.read().decode('utf-8', 'replace')[:400]}") from e
        deadline = time.monotonic() + self.CREATE_TIMEOUT
        while (status := op.get("status")) != "succeeded":
            if status in ("failed", "cancelled"):
                raise RuntimeError(f"Azure DevOps project creation {status}: {op.get('resultMessage') or self.project}")
            if time.monotonic() > deadline:
                raise RuntimeError(f"Azure DevOps is still creating project '{self.project}'. Check it in the browser, "
                                   "then start a new run.")
            time.sleep(1)
            op = self._org_call(f"operations/{op['id']}?api-version=7.1")
        self.needs_project = False
        self._preflight()  # confirm the new project has the work item types we are about to use
        if self.needs_project:
            raise RuntimeError(f"Project '{self.project}' was created but is not available yet; start a new run shortly.")
        url = f"https://dev.azure.com/{_env('ADLC_ADO_ORG', '')}/{urllib.parse.quote(self.project)}"
        return {"project": self.project, "process": process, "url": url}

    def _fetch_types(self) -> list[str]:
        org, proj = _env("ADLC_ADO_ORG", ""), self.project
        pat = base64.b64encode(f":{_env('ADLC_ADO_PAT', '')}".encode()).decode()
        url = f"https://dev.azure.com/{org}/{urllib.parse.quote(proj)}/_apis/wit/workitemtypes?api-version=7.1"
        req = urllib.request.Request(url, headers={"Authorization": f"Basic {pat}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return [t["name"] for t in json.load(r)["value"]]

    def _preflight(self) -> None:
        """Detect the project's process template; fail before creating anything if the config contradicts it."""
        forced = _env("ADLC_ADO_PROCESS", "").lower()
        if forced and forced not in self.PROCESS:
            raise ValueError(f"ADLC_ADO_PROCESS must be one of {sorted(self.PROCESS)}")
        try:
            try:
                self._type_names = names = self._fetch_types()
            except urllib.error.HTTPError as exc:
                if exc.code != 404 or not self._project_missing():
                    raise
                self.needs_project = True  # created by prepare(), once the work items are approved
                return
        except (urllib.error.URLError, KeyError, ValueError) as exc:
            raise RuntimeError(f"Could not detect the Azure DevOps project process; refusing live writes: {exc}") from exc
        self._detected = next((p for t, p in self.DETECT if t in names), None)
        if forced in self.PROCESS and self.PROCESS[forced][0] not in names:
            raise RuntimeError(
                f"ADLC_ADO_PROCESS={forced} needs work item type '{self.PROCESS[forced][0]}', which this project "
                f"does not have (found: {', '.join(names)}). Unset it to auto-detect"
                f"{f' (detected: {self._detected})' if self._detected else ''}."
            )
        chosen = forced or self._detected
        if not chosen:
            raise RuntimeError(f"Could not detect an Azure DevOps process template from: {', '.join(names)}")
        story_type, _ = self.PROCESS[chosen]
        epic_type = _env("ADLC_ADO_EPIC_TYPE", "Epic")
        missing = [t for t in (epic_type, story_type, "Task") if t not in names]
        if missing:
            raise RuntimeError(f"Azure DevOps project is missing required work item type(s): {', '.join(missing)}")

    def _types(self):
        proc = (_env("ADLC_ADO_PROCESS", "") or self._detected or "agile").lower()
        if proc not in self.PROCESS:
            raise ValueError(f"ADLC_ADO_PROCESS must be one of {sorted(self.PROCESS)}")
        story, has_ac = self.PROCESS[proc]
        return {"epic": _env("ADLC_ADO_EPIC_TYPE", "Epic"), "story": story, "task": "Task"}, has_ac

    @staticmethod
    def _html(s: str) -> str:
        return html.escape(s).replace("\n", "<br>")

    def build(self, item):
        org, proj = _env("ADLC_ADO_ORG", "ORG"), self.project or "PROJECT"
        pat = base64.b64encode(f":{_env('ADLC_ADO_PAT', 'PAT')}".encode()).decode()
        types, has_ac = self._types()
        desc = item.description
        if item.acceptance and not (item.kind == "story" and has_ac):
            desc = self.text(item)  # no dedicated field (e.g. Basic process): fold into description
        ops = [
            {"op": "add", "path": "/fields/System.Title", "value": item.title[:255]},
            {"op": "add", "path": "/fields/System.Description", "value": self._html(desc)},
        ]
        if item.acceptance and item.kind == "story" and has_ac:
            ac = "<ul>" + "".join(f"<li>{html.escape(a)}</li>" for a in item.acceptance) + "</ul>"
            ops.append({"op": "add", "path": "/fields/Microsoft.VSTS.Common.AcceptanceCriteria", "value": ac})
        if item.labels:
            ops.append({"op": "add", "path": "/fields/System.Tags", "value": "; ".join(item.labels)})
        if _env("ADLC_ADO_AREA", ""):
            ops.append({"op": "add", "path": "/fields/System.AreaPath", "value": _env("ADLC_ADO_AREA", "")})
        if _env("ADLC_ADO_ITERATION", "") and item.kind != "epic":
            ops.append({"op": "add", "path": "/fields/System.IterationPath", "value": _env("ADLC_ADO_ITERATION", "")})
        if item.parent_ref:
            ops.append(
                {
                    "op": "add",
                    "path": "/relations/-",
                    "value": {
                        "rel": "System.LinkTypes.Hierarchy-Reverse",
                        "url": f"https://dev.azure.com/{org}/_apis/wit/workItems/{item.parent_ref}",
                    },
                }
            )
        wit = urllib.parse.quote(types[item.kind])
        return Request(
            "POST",
            f"https://dev.azure.com/{org}/{urllib.parse.quote(proj)}/_apis/wit/workitems/${wit}?api-version=7.1",
            {"Content-Type": "application/json-patch+json", "Authorization": f"Basic {pat}"},
            ops,
        )

    def ref_from(self, response):
        return str(response["id"])

    def undo_request(self, ref):
        org, proj = _env("ADLC_ADO_ORG", "ORG"), self.project or "PROJECT"
        pat = base64.b64encode(f":{_env('ADLC_ADO_PAT', 'PAT')}".encode()).decode()
        return Request("DELETE", f"https://dev.azure.com/{org}/{urllib.parse.quote(proj)}/_apis/wit/workitems/{ref}?api-version=7.1",
                       {"Authorization": f"Basic {pat}"})  # goes to the recycle bin (recoverable)

    def check(self) -> str:
        """Verify org/project/PAT with a read-only call. Returns a human-readable result."""
        if not self._creds() or not self.project:
            return "FAILED: missing ADLC_ADO_ORG / ADLC_ADO_PROJECT / ADLC_ADO_PAT"
        try:
            names = self._fetch_types()
        except urllib.error.HTTPError as e:
            try:
                if e.code == 404 and self._project_missing():
                    return (f"OK: project '{self.project}' does not exist yet; a live run will create it with the "
                            f"'{_env('ADLC_ADO_PROCESS', '') or 'agile'}' process (the PAT needs Project and Team: "
                            "Read, write, & manage)")
            except (urllib.error.URLError, KeyError, ValueError):
                pass  # the organization itself did not answer: report the original error
            hint = {401: "PAT invalid/expired or wrong org", 403: "PAT lacks scope (needs Work Items: Read & write)",
                    404: "organization or project name not found"}.get(e.code, "")
            return f"FAILED {e.code}: {hint}"
        except urllib.error.URLError as e:
            return f"FAILED: cannot reach dev.azure.com ({e.reason})"
        det = next((p for t, p in self.DETECT if t in names), None)
        if not det:
            return f"FAILED: could not detect a process template from work item types: {', '.join(names)}"
        forced = _env("ADLC_ADO_PROCESS", "")
        note = f"; ADLC_ADO_PROCESS={forced} overrides it" if forced and forced.lower() != det else ""
        return f"OK: detected process template '{det}'{note}"


class Jira(Tracker):
    name = "jira"
    TYPES = {"epic": "Epic", "story": "Story", "task": "Sub-task"}

    def build(self, item):
        base = _env("JIRA_BASE_URL", "https://example.atlassian.net")
        tok = base64.b64encode(f"{_env('JIRA_EMAIL', 'me@example.com')}:{_env('JIRA_TOKEN', 'TOKEN')}".encode()).decode()
        fields = {
            "project": {"key": _env("JIRA_PROJECT", "PROJ")},
            "summary": item.title,
            "issuetype": {"name": self.TYPES[item.kind]},
            "description": {
                "type": "doc",
                "version": 1,
                "content": [{"type": "paragraph", "content": [{"type": "text", "text": self.text(item) or item.title}]}],
            },
            "labels": item.labels,
        }
        if item.parent_ref:
            fields["parent"] = {"key": item.parent_ref}
        return Request(
            "POST",
            f"{base}/rest/api/3/issue",
            {"Content-Type": "application/json", "Authorization": f"Basic {tok}"},
            {"fields": fields},
        )

    def ref_from(self, response):
        return response["key"]

    def undo_request(self, ref):
        base = _env("JIRA_BASE_URL", "https://example.atlassian.net")
        tok = base64.b64encode(f"{_env('JIRA_EMAIL', 'me@example.com')}:{_env('JIRA_TOKEN', 'TOKEN')}".encode()).decode()
        return Request("DELETE", f"{base}/rest/api/3/issue/{ref}?deleteSubtasks=true", {"Authorization": f"Basic {tok}"})


class Asana(Tracker):
    name = "asana"

    def build(self, item):
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {_env('ASANA_TOKEN', 'TOKEN')}"}
        notes = f"[{item.kind}] {self.text(item)}"
        data = {"name": item.title, "notes": notes}
        if item.parent_ref:  # subtask
            return Request(
                "POST", f"https://app.asana.com/api/1.0/tasks/{item.parent_ref}/subtasks", headers, {"data": data}
            )
        data["projects"] = [_env("ASANA_PROJECT_GID", "PROJECT_GID")]
        return Request("POST", "https://app.asana.com/api/1.0/tasks", headers, {"data": data})

    def ref_from(self, response):
        return response["data"]["gid"]

    def undo_request(self, ref):
        return Request("DELETE", f"https://app.asana.com/api/1.0/tasks/{ref}",
                       {"Authorization": f"Bearer {_env('ASANA_TOKEN', 'TOKEN')}"})


class GitHubIssues(Tracker):
    name = "github"

    def build(self, item):
        repo = _env("GITHUB_REPO", "owner/repo")
        body = self.text(item) + (f"\n\nPart of #{item.parent_ref}" if item.parent_ref else "")
        return Request(
            "POST",
            f"https://api.github.com/repos/{repo}/issues",
            {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {_env('GITHUB_TOKEN', 'TOKEN')}",
                "Content-Type": "application/json",
            },
            # GitHub rejects absent labels; keep traceability in the body unless a future adapter provisions labels.
            {"title": f"[{item.kind}] {item.title}", "body": body},
        )

    def ref_from(self, response):
        return str(response["number"])

    def undo_request(self, ref):  # GitHub cannot delete issues via the REST API: close them instead
        return Request(
            "PATCH", f"https://api.github.com/repos/{_env('GITHUB_REPO', 'owner/repo')}/issues/{ref}",
            {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {_env('GITHUB_TOKEN', 'TOKEN')}",
             "Content-Type": "application/json"},
            {"state": "closed", "state_reason": "not_planned"},
        )


def get_tracker(name: str, out_dir: str | Path, live: bool = False, project_name: str = "") -> Tracker:
    if name == "local":
        return LocalTracker(Path(out_dir) / "workitems.jsonl")
    cls = {"ado": AzureDevOps, "jira": Jira, "asana": Asana, "github": GitHubIssues}.get(name)
    if not cls:
        raise ValueError(f"Unknown tracker: {name}")
    if cls is AzureDevOps:
        return cls(dry_run=not live, project_name=project_name)
    return cls(dry_run=not live)
