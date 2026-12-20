"""Agent personas (BMAD-style roles) that each own one AI-DLC artifact."""
from __future__ import annotations

import json
from dataclasses import dataclass

from .llm import LLM, extract_json


@dataclass
class Agent:
    role: str
    system: str
    instruction: str
    schema: str

    def run(self, llm: LLM, payload: dict, context: str = "") -> dict:
        prompt = (
            f"{self.instruction}\n\nInput:\n{json.dumps(payload, indent=2)}\n\n"
            f"Return ONLY a JSON object matching this shape:\n{self.schema}"
        )
        err: Exception | None = None
        for _ in range(2):  # one retry on a malformed / truncated reply
            try:
                result = extract_json(llm.complete(self.role, self.system, prompt, context, payload))
                self._validate(result, payload)
                return result
            except ValueError as e:  # includes json.JSONDecodeError
                err = e
        raise ValueError(f"{self.role}: model returned invalid JSON twice ({err})")

    def _validate(self, result: dict, payload: dict) -> None:
        """Reject structurally incomplete model output before it reaches the workflow."""
        def require_list(key: str, fields: tuple[str, ...]) -> list[dict]:
            value = result.get(key)
            if not isinstance(value, list) or not value:
                raise ValueError(f"{self.role}: '{key}' must be a non-empty list")
            for i, item in enumerate(value):
                if not isinstance(item, dict) or any(not isinstance(item.get(field), str) or not item[field].strip()
                                                     for field in fields):
                    raise ValueError(f"{self.role}: '{key}[{i}]' is missing required text fields")
            return value

        if self.role == "analyst":
            items = require_list("requirements", ("id", "title", "text", "priority"))
            ids = [r["id"] for r in items]
            if len(ids) != len(set(ids)) or any(r["priority"] not in {"must", "should", "could"} for r in items):
                raise ValueError("analyst: requirement IDs must be unique and priorities must be must/should/could")
        elif self.role == "pm":
            items = require_list("stories", ("id", "req", "title", "as_a", "i_want", "so_that"))
            if any(not isinstance(s.get("acceptance"), list) or not s["acceptance"] or
                   any(not isinstance(a, str) or not a.strip() for a in s["acceptance"]) for s in items):
                raise ValueError("pm: each story must have non-empty string acceptance criteria")
            if len({s["id"] for s in items}) != len(items):
                raise ValueError("pm: story IDs must be unique")
            known = {r.get("id") for r in payload.get("requirements", []) if isinstance(r, dict)}
            if any(s["req"] not in known for s in items):
                raise ValueError("pm: every story must reference a supplied requirement")
        elif self.role == "architect":
            if not isinstance(result.get("design_md"), str) or not result["design_md"].strip() or not isinstance(result.get("components"), list):
                raise ValueError("architect: design_md and components are required")
            for c in result["components"]:
                if not isinstance(c, dict) or not all(isinstance(c.get(k), str) and c[k].strip() for k in ("name", "req")):
                    raise ValueError("architect: every component needs a name and requirement ID")
            known = {r.get("id") for r in payload.get("requirements", []) if isinstance(r, dict)}
            if any(c["req"] not in known for c in result["components"]):
                raise ValueError("architect: every component must reference a supplied requirement")
        elif self.role == "scrum_master":
            epic = result.get("epic")
            if not isinstance(epic, dict) or any(not isinstance(epic.get(k), str) or not epic[k].strip() for k in ("id", "title")):
                raise ValueError("scrum_master: epic needs an ID and title")
            tasks = require_list("tasks", ("id", "story", "title"))
            if len({t["id"] for t in tasks}) != len(tasks):
                raise ValueError("scrum_master: task IDs must be unique")
            known = {s.get("id") for s in payload.get("stories", []) if isinstance(s, dict)}
            if any(t["story"] not in known for t in tasks):
                raise ValueError("scrum_master: every task must reference a supplied story")
        elif self.role == "developer":
            if any(not isinstance(result.get(k), str) or not result[k].strip() for k in ("module", "code")):
                raise ValueError("developer: module and code are required")
        elif self.role == "qa":
            if not isinstance(result.get("test_code"), str) or not result["test_code"].strip():
                raise ValueError("qa: test_code is required")
        elif self.role == "fixer":
            if any(not isinstance(result.get(k), str) or not result[k].strip() for k in ("code", "test_code")):
                raise ValueError("fixer: corrected code and test_code are required")


COMMON = (
    " Work from the stated intent and standards only; do not invent scope."
    " If reviewer_feedback is present in the input, revise accordingly."
)

AGENTS = {
    "analyst": Agent(
        "analyst",
        "You are a business analyst. You turn a statement of intent into atomic, testable requirements." + COMMON,
        "Extract requirements from the intent.",
        '{"requirements":[{"id":"REQ-1","title":"...","text":"The system shall ...","priority":"must|should|could"}]}',
    ),
    "pm": Agent(
        "pm",
        "You are a product manager. You write user stories with Given/When/Then acceptance criteria." + COMMON,
        "Write one or more user stories per requirement; every story must reference its requirement id in `req`.",
        '{"stories":[{"id":"US-1","req":"REQ-1","title":"...","as_a":"...","i_want":"...","so_that":"...","acceptance":["Given ... when ... then ..."]}]}',
    ),
    "architect": Agent(
        "architect",
        "You are a solution architect. You produce a concise design that complies with the retrieved standards." + COMMON,
        "Produce a design document in markdown and a component list; cite the standards you applied.",
        '{"design_md":"# Design ...","components":[{"name":"...","req":"REQ-1"}]}',
    ),
    "scrum_master": Agent(
        "scrum_master",
        "You are a scrum master. You decompose approved stories into an epic and implementable tasks." + COMMON,
        "Create one epic and tasks (implement, test, review) for each story.",
        '{"epic":{"id":"EP-1","title":"...","description":"..."},"tasks":[{"id":"T-1","story":"US-1","title":"..."}]}',
    ),
    "developer": Agent(
        "developer",
        "You are a senior developer. You write clean, minimal Python that satisfies the story's acceptance criteria."
        + COMMON,
        "Implement the story as one Python module exposing `run(payload: dict | None = None) -> dict`. "
        "Use only the Python standard library. Keep it self-contained and deterministic: no network, files or "
        "databases (keep state in memory). Validate input and return errors as {\"error\": \"...\"} instead of raising. "
        "Satisfy every acceptance criterion.",
        '{"module":"snake_case_module_name","code":"python source"}',
    ),
    "qa": Agent(
        "qa",
        "You are a QA engineer. You write pytest tests that verify each acceptance criterion." + COMMON,
        "Write pytest tests for the provided `code`, one per acceptance criterion; import it as "
        "`from <package>.<module> import run`. Test ONLY names that exist in the provided code and never patch or "
        "mock names that do not exist. Import only pytest, the standard library and the module under test; build sample "
        "files as literal bytes and never skip a test. No network or filesystem. Reference the story and requirement id in each "
        "test docstring.",
        '{"test_code":"python source"}',
    ),
    "fixer": Agent(
        "fixer",
        "You are a senior engineer repairing a failing story. You fix the root cause." + COMMON,
        "The tests failed (see test_output). Return corrected `code` and `test_code`. Fix the code first; change a "
        "test only if it contradicts the acceptance criteria or references something that does not exist. Every "
        "acceptance criterion must remain covered by a test. Do not weaken, skip or delete tests to get green. "
        "Both files may use only the Python standard library (plus pytest in tests): if a third-party package is "
        "imported, even optionally, replace it with standard-library code. Follow reviewer_feedback when present.",
        '{"code":"python source","test_code":"python source"}',
    ),
}
