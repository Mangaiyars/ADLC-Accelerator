"""LLM abstraction. `mock` runs fully offline; `anthropic` calls the Messages API.

Swap in Bedrock / Azure AI Foundry / Vertex AI by adding another LLM subclass:
only `complete()` needs implementing, so the rest of the accelerator stays cloud-neutral.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request


def slugify(text: str, sep: str = "_", max_len: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", sep, text.lower()).strip(sep)
    return s[:max_len].strip(sep) or "item"


def extract_json(raw: str) -> dict:
    """Pull the first JSON object out of a model reply (handles code fences / chatter)."""
    raw = raw.strip()
    try:  # a clean JSON reply may itself contain ``` inside string values; try it whole first
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    fence = re.match(r"^```(?:json)?\s*(.*)```\s*$", raw, re.S)  # outer fence only (greedy to the last fence)
    if fence:
        raw = fence.group(1).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object in model output: {raw[:200]!r}")
    return json.loads(raw[start : end + 1])


class LLM:
    name = "base"

    def complete(self, role: str, system: str, prompt: str, context: str = "", payload: dict | None = None) -> str:
        raise NotImplementedError


class AnthropicLLM(LLM):
    name = "anthropic"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        self.model = model or os.getenv("ADLC_MODEL") or "claude-sonnet-5-5"
        self.api_key = api_key or os.environ["ANTHROPIC_API_KEY"]

    def complete(self, role, system, prompt, context="", payload=None) -> str:
        user = f"Relevant knowledge:\n{context}\n\n{prompt}" if context else prompt
        body = {
            "model": self.model,
            "max_tokens": 8000,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps(body).encode(),
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Anthropic API {e.code}: {e.read().decode('utf-8', 'replace')[:500]}") from e
        return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")


class OpenAILLM(LLM):
    """OpenAI Chat Completions. Set OPENAI_API_KEY and, ideally, ADLC_MODEL to a model on your account.

    ADLC_OPENAI_BASE_URL lets you point at an OpenAI-compatible gateway or proxy.
    ADLC_OPENAI_JSON_MODE=0 disables response_format=json_object if your model rejects it.
    """

    name = "openai"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        self.model = model or os.getenv("ADLC_MODEL") or "gpt-4.1"
        self.api_key = api_key or os.environ["OPENAI_API_KEY"]
        self.base = os.getenv("ADLC_OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.json_mode = os.getenv("ADLC_OPENAI_JSON_MODE", "1") != "0"

    def complete(self, role, system, prompt, context="", payload=None) -> str:
        user = f"Relevant knowledge:\n{context}\n\n{prompt}" if context else prompt
        body = {
            "model": self.model,
            "max_completion_tokens": 8000,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            f"{self.base}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"OpenAI API {e.code}: {e.read().decode('utf-8', 'replace')[:500]}") from e
        return data["choices"][0]["message"]["content"] or ""


class MockLLM(LLM):
    """Deterministic stand-in so the whole pipeline is runnable and testable offline.

    It derives plausible artifacts from the payload. Real code quality comes from a real model.
    """

    name = "mock"

    def complete(self, role, system, prompt, context="", payload=None) -> str:
        payload = payload or {}
        return json.dumps(getattr(self, f"_{role}")(payload), indent=2)

    # --- roles -----------------------------------------------------------------
    def _analyst(self, p):
        intent = p["intent"]
        m = re.search(r"\b(?:can|should|must|to|with|that)\b(.*)", intent, re.I)
        body = m.group(1) if m else intent
        parts = [x.strip(" .;") for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", body) if x.strip(" .;")]
        parts = parts[:8] or [intent]
        reqs = [
            {
                "id": f"REQ-{i}",
                "title": part[:1].upper() + part[1:],
                "text": f"The system shall allow users to {part}.",
                "priority": "must" if i <= 2 else "should",
            }
            for i, part in enumerate(parts, 1)
        ]
        return {"requirements": reqs}

    def _pm(self, p):
        stories = []
        for i, r in enumerate(p["requirements"], 1):
            stories.append(
                {
                    "id": f"US-{i}",
                    "req": r["id"],
                    "title": r["title"],
                    "as_a": "user",
                    "i_want": r["title"].lower(),
                    "so_that": "I can achieve my goal without manual effort",
                    "acceptance": [
                        f"Given a valid user, when they {r['title'].lower()}, then the system confirms success",
                        "Given invalid input, when submitted, then a clear error is returned and nothing is persisted",
                    ],
                }
            )
        return {"stories": stories}

    def _architect(self, p):
        lines = ["# Design", "", "## Context", f"Derived from {len(p['requirements'])} requirements.", "", "## Components"]
        comps = []
        for r in p["requirements"]:
            name = slugify(r["title"], "-", 30)
            comps.append({"name": name, "req": r["id"]})
            lines.append(f"- **{name}** — realises {r['id']}")
        lines += ["", "## Applicable standards (retrieved from the knowledge base)"]
        for s in p.get("standards", []):
            lines.append(f"- {s['source']} › {s['heading']}")
        lines += ["", "## Decisions", "- API-first, stateless services, secrets from a vault, structured logging."]
        return {"design_md": "\n".join(lines), "components": comps}

    def _scrum_master(self, p):
        tasks = []
        n = 1
        for s in p["stories"]:
            for t in ("Implement", "Write tests for", "Review"):
                tasks.append({"id": f"T-{n}", "story": s["id"], "title": f"{t}: {s['title']}"})
                n += 1
        return {
            "epic": {"id": "EP-1", "title": p["project"], "description": p["intent"]},
            "tasks": tasks,
        }

    def _developer(self, p):
        s = p["story"]
        module = slugify(s["id"] + "_" + s["title"], "_", 40)
        code = (
            f'"""{s["id"]}: {s["title"]} (implements {s["req"]})."""\n\n\n'
            f"def run(payload: dict | None = None) -> dict:\n"
            f'    """Placeholder generated by the mock LLM; a real model writes real logic."""\n'
            f'    return {{"story": "{s["id"]}", "requirement": "{s["req"]}", "status": "ok"}}\n'
        )
        return {"module": module, "code": code}

    def _fixer(self, p):
        story, module, pkg = p["story"], p["module"], p["package"]
        code = self._developer({"story": story, "package": pkg})["code"]
        return {"code": code, "test_code": self._qa({"story": story, "module": module, "package": pkg})["test_code"]}

    def _qa(self, p):
        s, module, pkg = p["story"], p["module"], p["package"]
        test = (
            f"from {pkg}.{module} import run\n\n\n"
            f"def test_{module}_happy_path():\n"
            f'    """{s["id"]} / {s["req"]}"""\n'
            f"    assert run()[\"status\"] == \"ok\"\n"
        )
        return {"test_code": test}


def get_llm(name: str) -> LLM:
    if name == "mock":
        return MockLLM()
    if name == "anthropic":
        return AnthropicLLM()
    if name == "openai":
        return OpenAILLM()
    raise ValueError(f"Unknown LLM provider: {name}")
