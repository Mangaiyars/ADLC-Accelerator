"""AI-DLC workflow: Inception -> Construction -> Verification, with human approval gates.

Every agent call and every approval is appended to audit.jsonl (governance evidence).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .agents import AGENTS
from .graph import KnowledgeGraph
from .llm import LLM, slugify
from .rag import KnowledgeBase
from .scaffold import scaffold
from .trackers import Tracker, WorkItem

MAX_REVISIONS = 2
MAX_REPAIRS = 2


class Rejected(Exception):
    pass


@dataclass
class Config:
    name: str
    intent: str
    out_dir: Path
    llm: LLM
    tracker: Tracker
    knowledge: KnowledgeBase
    auto_approve: bool = False
    ask: Callable[[str], str] = input  # injectable for tests


@dataclass
class Result:
    out_dir: Path
    tests_passed: bool
    test_output: str
    coverage: list[dict] = field(default_factory=list)
    refs: dict = field(default_factory=dict)


class Workflow:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.root = Path(cfg.out_dir) / slugify(cfg.name, "-")
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "specs").mkdir(exist_ok=True)
        self.graph = KnowledgeGraph()
        self.package = slugify(cfg.name)

    # -- governance --------------------------------------------------------------
    def _audit(self, event: str, **data):
        with (self.root / "audit.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **data}) + "\n")

    def _stage(self, stage: str, role: str, payload: dict, render: Callable[[dict], str], context: str = "") -> dict:
        """Run an agent, show the artifact, and loop on reviewer feedback until approved."""
        feedback = None
        for attempt in range(MAX_REVISIONS + 1):
            p = dict(payload, **({"reviewer_feedback": feedback} if feedback else {}))
            out = AGENTS[role].run(self.cfg.llm, p, context)
            self._audit("agent_call", stage=stage, role=role, llm=self.cfg.llm.name, attempt=attempt)
            summary = render(out)
            if self.cfg.auto_approve:
                self._audit("gate", stage=stage, decision="auto-approved")
                return out
            print(f"\n=== {stage} (by {role}) ===\n{summary}")
            ans = self.cfg.ask("Approve? [y]es / [n]o+feedback / [q]uit: ").strip().lower()
            if ans in ("y", "yes", ""):
                self._audit("gate", stage=stage, decision="approved")
                return out
            if ans in ("q", "quit"):
                self._audit("gate", stage=stage, decision="quit")
                raise Rejected(stage)
            feedback = self.cfg.ask("Feedback for the agent: ").strip()
            self._audit("gate", stage=stage, decision="revise", feedback=feedback)
        raise Rejected(f"{stage}: too many revisions")

    # -- pipeline ----------------------------------------------------------------
    def run(self) -> Result:
        cfg, g = self.cfg, self.graph
        self._audit("start", name=cfg.name, intent=cfg.intent)

        # INCEPTION 1: requirements
        reqs = self._stage(
            "requirements", "analyst", {"intent": cfg.intent},
            lambda o: "\n".join(f"{r['id']} [{r['priority']}] {r['title']}" for r in o["requirements"]),
        )["requirements"]
        (self.root / "specs" / "requirements.md").write_text(
            "# Requirements\n\n" + "\n".join(f"- **{r['id']}** ({r['priority']}): {r['text']}" for r in reqs) + "\n",
            encoding="utf-8",
        )
        for r in reqs:
            g.add_node(r["id"], "requirement", title=r["title"])

        # INCEPTION 2: stories
        stories = self._stage(
            "stories", "pm", {"requirements": reqs},
            lambda o: "\n".join(f"{s['id']} ({s['req']}) {s['title']}" for s in o["stories"]),
        )["stories"]
        md = ["# User stories", ""]
        for s in stories:
            md += [f"## {s['id']}: {s['title']}  _(→ {s['req']})_",
                   f"As a {s['as_a']}, I want {s['i_want']} so that {s['so_that']}.", ""]
            md += [f"- {a}" for a in s["acceptance"]] + [""]
            g.add_node(s["id"], "story", title=s["title"])
            g.add_edge(s["req"], "refined_into", s["id"])
        (self.root / "specs" / "stories.md").write_text("\n".join(md), encoding="utf-8")

        # INCEPTION 3: design, grounded by RAG over standards
        query = cfg.intent + " " + " ".join(r["title"] for r in reqs)
        hits = cfg.knowledge.search(query, k=4)
        design = self._stage(
            "design", "architect", {"requirements": reqs, "standards": [{"source": h["source"], "heading": h["heading"]} for h in hits]},
            lambda o: o["design_md"], context=cfg.knowledge.as_context(hits),
        )
        (self.root / "specs" / "design.md").write_text(design["design_md"] + "\n", encoding="utf-8")
        g.add_node("DESIGN", "design", title="Design")
        for c in design.get("components", []):
            if c["req"] in g.nodes:
                g.add_edge(c["req"], "covered_by", "DESIGN")
        for h in hits:
            sid = f"STD:{h['source']}#{slugify(h['heading'], '-')}"
            g.add_node(sid, "standard", title=h["heading"])
            g.add_edge(sid, "constrains", "DESIGN")
        self._audit("rag", query=query[:200], hits=[f"{h['source']}#{h['heading']}" for h in hits])

        # INCEPTION 4: work items -> tracker
        plan = self._stage(
            "work-items", "scrum_master", {"project": cfg.name, "intent": cfg.intent, "stories": stories},
            lambda o: f"Epic: {o['epic']['title']}\n" + "\n".join(f"  {t['id']} ({t['story']}) {t['title']}" for t in o["tasks"]),
        )
        refs = self._push_work_items(plan, stories)

        # CONSTRUCTION: scaffold + code + tests per story ("bolt")
        project = self.root / "project"
        scaffold(project, slugify(cfg.name, "-"), self.package)
        built: dict[str, dict] = {}
        for s in stories:
            dev = AGENTS["developer"].run(cfg.llm, {"story": s, "package": self.package})
            self._audit("agent_call", stage="construction", role="developer", story=s["id"])
            module = slugify(dev["module"])
            qa = AGENTS["qa"].run(
                cfg.llm, {"story": s, "module": module, "package": self.package, "code": dev["code"]}
            )  # QA sees the code, so it cannot test things that do not exist
            self._audit("agent_call", stage="construction", role="qa", story=s["id"])
            built[s["id"]] = {"module": module, "code": dev["code"], "test": qa["test_code"], "story": s}
            self._write_story(project, built[s["id"]])
            code_id, test_id = f"CODE:{module}", f"TEST:{module}"
            g.add_node(code_id, "code", path=f"src/{self.package}/{module}.py")
            g.add_node(test_id, "test", path=f"tests/test_{module}.py", passed=None)
            g.add_edge(s["id"], "realized_by", code_id)
            g.add_edge(s["id"], "verified_by", test_id)
        if not cfg.auto_approve:
            print(f"\n=== construction ===\nGenerated {len(built)} modules + tests in {project}")
            if cfg.ask("Run verification? [y/n]: ").strip().lower() in ("n", "no"):
                raise Rejected("construction")
        self._audit("gate", stage="construction", decision="approved" if not cfg.auto_approve else "auto-approved")

        # VERIFY: run each story's tests; repair failing stories (bounded), always audited
        passed, output = self._verify(project, built, g)

        g.save(self.root / "graph.json")
        (self.root / "TRACEABILITY.md").write_text(g.to_markdown(), encoding="utf-8")
        return Result(self.root, passed, output, g.coverage(), refs)

    def _write_story(self, project: Path, b: dict) -> None:
        (project / "src" / self.package / f"{b['module']}.py").write_text(b["code"], encoding="utf-8")
        (project / "tests" / f"test_{b['module']}.py").write_text(b["test"], encoding="utf-8")

    def _pytest(self, project: Path, target: str) -> tuple[bool, str]:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", target],
            cwd=project, capture_output=True, text=True, timeout=300,
        )
        return proc.returncode == 0, (proc.stdout + proc.stderr)[-3000:]

    def _verify(self, project: Path, built: dict, g: KnowledgeGraph) -> tuple[bool, str]:
        if importlib.util.find_spec("pytest") is None:
            self._audit("verify", passed=False, reason="pytest missing")
            return False, (
                f"pytest is not installed for this Python ({sys.executable}).\n"
                f"Fix: {sys.executable} -m pip install pytest\n"
                f"Then: cd {project} && {sys.executable} -m pytest -q"
            )
        results: dict[str, tuple[bool, str]] = {}
        for attempt in range(MAX_REPAIRS + 1):
            results = {sid: self._pytest(project, f"tests/test_{b['module']}.py") for sid, b in built.items()}
            failing = [sid for sid, (ok, _) in results.items() if not ok]
            self._audit("verify", attempt=attempt, passed=not failing, failing=failing)
            if not failing or attempt == MAX_REPAIRS:
                break
            for sid in failing:
                b = built[sid]
                fix = AGENTS["fixer"].run(self.cfg.llm, {
                    "story": b["story"], "module": b["module"], "package": self.package,
                    "code": b["code"], "test_code": b["test"], "test_output": results[sid][1],
                })
                b["code"], b["test"] = fix["code"], fix["test_code"]
                self._write_story(project, b)
                self._audit("repair", story=sid, attempt=attempt + 1)
        for sid, (ok, _) in results.items():
            g.nodes[f"TEST:{built[sid]['module']}"]["passed"] = ok
        bad = {sid: out for sid, (ok, out) in results.items() if not ok}
        if not bad:
            return True, f"{len(results)} story test files passed"
        return False, "\n".join(f"--- {sid} ---\n{out}" for sid, out in bad.items())

    def _push_work_items(self, plan: dict, stories: list[dict]) -> dict:
        t = self.cfg.tracker
        epic = plan["epic"]
        refs = {epic["id"]: t.create(WorkItem("epic", epic["title"], epic.get("description", "")))}
        by_story = {}
        for s in stories:
            desc = f"As a {s['as_a']}, I want {s['i_want']} so that {s['so_that']}.\n\nTraces to {s['req']}"
            refs[s["id"]] = t.create(
                WorkItem("story", f"{s['id']}: {s['title']}", desc, refs[epic["id"]], [s["req"]], s["acceptance"])
            )
            by_story[s["id"]] = refs[s["id"]]
        for task in plan["tasks"]:
            parent = by_story.get(task["story"], refs[epic["id"]])
            refs[task["id"]] = t.create(WorkItem("task", task["title"], "", parent))
            if task["story"] in self.graph.nodes:
                self.graph.add_node(task["id"], "task", title=task["title"], ref=refs[task["id"]])
                self.graph.add_edge(task["story"], "decomposed_into", task["id"])
        (self.root / "workitems.json").write_text(
            json.dumps({"tracker": t.name, "dry_run": t.dry_run, "refs": refs,
                        "requests": [r.redacted() for r in t.requests]}, indent=2),
            encoding="utf-8",
        )
        return refs
