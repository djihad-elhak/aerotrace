"""Command line: aerotrace ask | impact | diff | serve"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aerotrace")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask", help="answer a question with verified citations")
    a.add_argument("question")
    a.add_argument("--json", action="store_true")
    i = sub.add_parser("impact", help="what does a change to this requirement affect?")
    i.add_argument("citation", help='for example "25.1309(b)"')
    i.add_argument("--json", action="store_true")
    d = sub.add_parser("diff", help="compare two versions of one section file")
    d.add_argument("old", type=Path)
    d.add_argument("new", type=Path)
    g = sub.add_parser("agent", help="a task in several steps, ending with a checked report")
    g.add_argument("task")
    sub.add_parser("check-model", help="does the language model that you configured answer?")
    s = sub.add_parser("serve", help="start the API and web interface")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)

    if args.cmd == "serve":
        import uvicorn
        from prometheus_client import start_http_server

        if port := int(os.environ.get("AEROTRACE_METRICS_PORT", "0")):
            start_http_server(port)  # on its own port, never on the public one

        uvicorn.run("aerotrace.api:app", host=args.host, port=args.port)
        return 0
    if args.cmd == "diff":
        return _diff(args.old, args.new)

    if args.cmd == "check-model":
        return _check_model()

    from .service import Service

    service = Service()
    if args.cmd == "agent":
        return _agent(service, args.task)
    if args.cmd == "ask":
        out = service.ask(args.question)
        if args.json:
            print(json.dumps(out, indent=2, ensure_ascii=False))
        else:
            print(f"[{out['status']}]  relevance {out['confidence']}\n{out['text']}")
            for c in out["rejected"]:
                print(f"  removed claim: {c['text']}  ({c['reason']})")
        return 0
    try:
        out = service.impact(args.citation)
    except (KeyError, ValueError) as e:
        print(e.args[0], file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    print(f"Change to {out['changed']}  {out['title']}")
    for name in ("direct", "transitive", "suggested"):
        print(f"\n{name} ({len(out[name])})")
        for x in out[name]:
            via = f"  via {x['via']}" if "via" in x else ""
            print(f"  {x['citation']:22s} {x['title']}{via}")
    print(f"\ntest sheets ({len(out['test_sheets'])})")
    for t in out["test_sheets"]:
        print(f"  {t['id']:8s} {t['title']}  -> {t['impact']}")
    return 0


def _check_model() -> int:
    from .config import Settings
    from .llm import Fallback, Unavailable, from_env
    from .pipeline import parse_claims, schema_for

    llm = from_env(Settings().model_dir)
    if not llm:
        print("No model. Set AEROTRACE_LLM_URL, AEROTRACE_LLM_MODEL and AEROTRACE_LLM_KEY.")
        return 1
    ask = [{"role": "system", "content": "Answer from the passage."},
           {"role": "user", "content": "[S1] The bird weighs 8 pounds.\n\nHow heavy is the bird? Return JSON. /no_think"}]  # fmt: skip
    bad = 0
    for m in llm.models if isinstance(llm, Fallback) else [llm]:
        try:
            claims = parse_claims(m.complete(ask, schema_for(1)))
            how = getattr(m, "formats", ["schema"])[0]
            print(
                f"{m.name}: {'works' if claims else 'answers, but not in the right format'}, output format: {how}"
            )
            bad += not claims
        except Unavailable as e:
            print(f"Does not work. {e}")
            bad += 1
    return int(bad > 0)


def _agent(service, task: str) -> int:
    from .agent import Agent, markdown
    from .llm import Unavailable

    try:
        for name, x in Agent(service.pipeline, service.analyzer, service.sheets).run(task):
            if name == "step":
                print(f"{x['n']}. {x['tool']} {' / '.join(x['args'].values())}", file=sys.stderr)
            elif name == "report":
                print(markdown(x))
    except Unavailable as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def _diff(old: Path, new: Path) -> int:
    from .impact import diff_sections, word_diff
    from .parsing import parse_section

    a, b = (parse_section(f.read_text(encoding="utf-8")) for f in (old, new))
    if a is None or b is None:
        print("Both files must be section files in the corpus format", file=sys.stderr)
        return 2
    changes = diff_sections(a, b)
    for c in changes:
        flag = "  ** numeric value changed **" if c.numbers_changed else ""
        print(f"{c.kind:9s}{c.citation}{flag}\n    {word_diff(c.before, c.after)}")
    print(f"{len(changes)} paragraph(s) changed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
