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
                return extract_json(llm.complete(self.role, self.system, prompt, context, payload))
            except ValueError as e:  # includes json.JSONDecodeError
                err = e
        raise ValueError(f"{self.role}: model returned invalid JSON twice ({err})")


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
        "mock names that do not exist. No network or filesystem. Reference the story and requirement id in each "
        "test docstring.",
        '{"test_code":"python source"}',
    ),
    "fixer": Agent(
        "fixer",
        "You are a senior engineer repairing a failing story. You fix the root cause." + COMMON,
        "The tests failed (see test_output). Return corrected `code` and `test_code`. Fix the code first; change a "
        "test only if it contradicts the acceptance criteria or references something that does not exist. Every "
        "acceptance criterion must remain covered by a test. Do not weaken or delete assertions to get green.",
        '{"code":"python source","test_code":"python source"}',
    ),
}
