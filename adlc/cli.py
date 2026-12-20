from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .graph import KnowledgeGraph
from .llm import get_llm, slugify
from .rag import KnowledgeBase
import os
import re
import uuid

from .trackers import AzureDevOps, get_tracker
from .workflow import Config, Rejected, Workflow

DEFAULT_KB = Path(__file__).resolve().parent.parent / "knowledge"


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines); real environment variables win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="adlc", description="AI-DLC reference accelerator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="Run Inception -> Construction -> Verify from a statement of intent")
    r.add_argument("--intent", help="What you want built, in plain language")
    r.add_argument("--intent-file", help="Read the intent from a file")
    r.add_argument("--name", required=True)
    r.add_argument("--out", default="out")
    r.add_argument("--llm", choices=["mock", "openai", "anthropic"], default="mock")
    r.add_argument("--tracker", choices=["local", "ado", "jira", "asana", "github"], default="local")
    r.add_argument("--live", action="store_true", help="Actually call the tracker API (default: dry-run)")
    r.add_argument("--knowledge", default=str(DEFAULT_KB), help="Folder of markdown standards / ADRs")
    r.add_argument("--auto-approve", action="store_true", help="Skip human gates (demo/CI only)")

    t = sub.add_parser("trace", help="Show requirement coverage or impact for a node")
    t.add_argument("project_dir")
    t.add_argument("--node", help="Node id (e.g. REQ-1) to show downstream/upstream impact")

    sub.add_parser("ado-check", help="Verify Azure DevOps org/project/PAT with a read-only call")

    _load_dotenv()
    a = ap.parse_args(argv)

    if a.cmd == "ado-check":
        msg = AzureDevOps().check()
        print(msg)
        return 0 if msg.startswith("OK") else 1

    if a.cmd == "trace":
        g = KnowledgeGraph.load(Path(a.project_dir) / "graph.json")
        if a.node:
            print(json.dumps(g.impact(a.node), indent=2))
        else:
            print(g.to_markdown())
        return 0

    intent = a.intent or (Path(a.intent_file).read_text(encoding="utf-8") if a.intent_file else None)
    if not intent:
        ap.error("provide --intent or --intent-file")
    if len(re.findall(r"[A-Za-z]{3,}", intent)) < 4:
        ap.error("the intent looks like a placeholder; describe what to build in a real sentence, e.g. "
                 "--intent \"A claims portal where customers can register, track claims and upload documents\"")
    out = Path(a.out)
    run_id = uuid.uuid4().hex
    run_dir = out / slugify(a.name, "-") / run_id
    cfg = Config(
        name=a.name,
        intent=intent.strip(),
        out_dir=out,
        llm=get_llm(a.llm),
        tracker=get_tracker(a.tracker, run_dir, live=a.live, project_name=a.name),
        knowledge=KnowledgeBase.from_dir(a.knowledge),
        auto_approve=a.auto_approve,
        run_id=run_id,
    )
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        res = Workflow(cfg).run()
    except Rejected as e:
        print(f"Stopped at: {e}")
        return 2
    print(f"\nOutput: {res.out_dir}")
    if a.tracker != "local" and not a.live:
        print(f"*** DRY-RUN: {len(res.refs)} work items were PLANNED but NOTHING was sent to {a.tracker}. "
              f"Re-run with --live to create them. Requests saved in {res.out_dir / 'workitems.json'} ***")
    else:
        print(f"Tracker: {a.tracker}; work items created: {len(res.refs)} -> {res.refs}")
    done = sum(1 for c in res.coverage if c["complete"])
    ok = sum(1 for c in res.coverage if c["verified"])
    print(f"Traceability: {done}/{len(res.coverage)} requirements traced to story+code+test; {ok}/{len(res.coverage)} with passing tests")
    print(f"Generated tests: {'PASS' if res.tests_passed else 'FAIL'}")
    if not res.tests_passed:
        print(res.test_output)
    return 0 if res.tests_passed else 1


if __name__ == "__main__":
    sys.exit(main())
