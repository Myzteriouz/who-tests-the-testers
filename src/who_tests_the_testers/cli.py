"""`wttt` command-line interface."""
from __future__ import annotations

import argparse
import json
import sys

from .heal_audit import audit_from_dicts
from .judge_eval import evaluate_judge
from .oracle import score_file
from .trust_routing import route_many, route_test


def _load_json(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wttt", description="Who Tests the Testers toolkit")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("score-oracle", help="score oracle strength of a Python test file")
    p.add_argument("file")

    p = sub.add_parser("heal-audit", help="audit heals from a JSON list of heal records")
    p.add_argument("json")

    p = sub.add_parser("judge-eval", help="score judge verdicts against a trap set")
    p.add_argument("trap")
    p.add_argument("verdicts")

    p = sub.add_parser("route", help="route tests from dimension scores JSON")
    p.add_argument("json")

    args = parser.parse_args(argv)

    if args.command == "score-oracle":
        result = score_file(args.file).to_dict()
    elif args.command == "heal-audit":
        data = _load_json(args.json)
        result = audit_from_dicts(data["records"] if isinstance(data, dict) else data)
    elif args.command == "judge-eval":
        trap = _load_json(args.trap)
        items = trap["items"] if isinstance(trap, dict) else trap
        result = evaluate_judge(items, _load_json(args.verdicts))
    elif args.command == "route":
        data = _load_json(args.json)
        result = route_many(data) if isinstance(data, list) else route_test(data)
    else:  # pragma: no cover
        parser.error("unknown command")
        return 2
    json.dump(result, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
