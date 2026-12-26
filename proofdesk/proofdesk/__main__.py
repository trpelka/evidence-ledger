"""ProofDesk CLI — compact stdout by default (token-saving)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import agent, ledger, pack, rules
from .ingest import load_bundle, seed_from_csv
from .model import AuditResult


def _audit_from_bundle(path: Path, fetch: bool = False) -> tuple[AuditResult, list, list, dict]:
    sources, claims, meta = load_bundle(path, fetch=fetch)
    return rules.audit(sources, claims, meta.get("rows")), sources, claims, meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="proofdesk", description="Fetch-agnostic evidence ledger & client pack")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("audit", help="Check sources and claims; print compact brief")
    a.add_argument("--bundle", required=True, type=Path)
    a.add_argument("--ledger", type=Path)
    a.add_argument("--json", dest="json_out", type=Path)
    a.add_argument("--fetch", action="store_true", help="Opt-in network fetch for URL-only sources")
    a.add_argument("--strict", action="store_true", help="Exit 2 on HIGH flags / bad claims")

    p = sub.add_parser("packet", help="Build token-minimised evidence packet")
    p.add_argument("--bundle", required=True, type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--full", action="store_true")
    p.add_argument("--window", type=int, default=110)
    p.add_argument("--max-spans", type=int, default=8)

    d = sub.add_parser("diff", help="Compare last two ledger runs")
    d.add_argument("--ledger", required=True, type=Path)

    k = sub.add_parser("pack", help="Generate client pack (XLSX + HTML/PDF + provenance)")
    k.add_argument("--bundle", required=True, type=Path)
    k.add_argument("--out", required=True, type=Path)
    k.add_argument("--no-pdf", action="store_true")
    k.add_argument("--no-strict", action="store_true")
    k.add_argument("--fetch", action="store_true")

    g = sub.add_parser("agent", help="Full pipeline: audit -> ledger -> packet -> gate -> pack")
    g.add_argument("--bundle", required=True, type=Path)
    g.add_argument("--out", required=True, type=Path)
    g.add_argument("--ledger", type=Path)
    g.add_argument("--llm-url", default="")
    g.add_argument("--llm-model", default="gpt-4o-mini")
    g.add_argument("--llm-key", default="")
    g.add_argument("--no-pdf", action="store_true")
    g.add_argument("--no-strict", action="store_true")
    g.add_argument("--fetch", action="store_true")

    v = sub.add_parser("verify", help="Re-lint an existing pack folder against ledger")
    v.add_argument("--out", required=True, type=Path)
    v.add_argument("--ledger", required=True, type=Path)

    l = sub.add_parser("lint", help="Check a client-facing text/HTML for internal strings")
    l.add_argument("--file", required=True, type=Path)

    s = sub.add_parser("seed", help="Create a verification bundle skeleton from a candidate CSV")
    s.add_argument("--csv", required=True, type=Path)
    s.add_argument("--out", required=True, type=Path)
    s.add_argument("--client", default="Research")
    s.add_argument("--title", default="")

    args = ap.parse_args(argv)

    if args.cmd == "audit":
        result, _, _, _ = _audit_from_bundle(args.bundle, args.fetch)
        if args.ledger:
            ledger.append(args.ledger, result)
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(result.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        print(ledger.brief(result))
        if args.strict and (result.blocking or any(c.verdict in ("CONTRADICTED", "UNSUPPORTED", "UNVERIFIED", "FLAGGED") for c in result.claims)):
            return 2
        return 0

    if args.cmd == "packet":
        result, sources, claims, _ = _audit_from_bundle(args.bundle)
        from .packet import build
        text, stats = build(result, sources, claims, args.window, args.max_spans, args.full)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        print(f"# stats: {stats['total_packet_tokens']} packet tokens vs "
              f"{stats['raw_source_tokens']} raw source tokens "
              f"({stats['source_slicing_saved_pct']}% source sliced out)", file=sys.stderr)
        return 0

    if args.cmd == "diff":
        runs = ledger.read_all(args.ledger)
        if len(runs) < 2:
            print("Need at least two ledger runs")
            return 1
        for k, vals in ledger.diff(runs[-2], runs[-1]).items():
            print(f"{k}: {len(vals)}")
            for v in vals:
                print("  ", v)
        return 0

    if args.cmd == "pack":
        result, _, _, meta = _audit_from_bundle(args.bundle, args.fetch)
        try:
            out = pack.write_pack(meta, meta.get("rows", []), args.out, result,
                                  pdf=not args.no_pdf, strict=not args.no_strict)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        print(json.dumps(out, indent=2))
        return 0

    if args.cmd == "agent":
        llm = None
        if args.llm_url:
            llm = agent.OpenAICompat(args.llm_url, args.llm_model, args.llm_key)
        res = agent.run_bundle(args.bundle, args.out, args.ledger, llm,
                               pdf=not args.no_pdf, strict=not args.no_strict, fetch=args.fetch)
        print(res["brief"])
        st = res["packet_stats"]
        print(f"Packet: {res['packet']} ({st['total_packet_tokens']} tokens; "
              f"{st['source_slicing_saved_pct']}% source sliced out)")
        print(f"Pack: {json.dumps(res['written'])}")
        return 0

    if args.cmd == "verify":
        problems = agent.verify_pack(args.out, args.ledger)
        print("OK — pack clean" if not problems else "PROBLEMS:\n  - " + "\n  - ".join(problems))
        return 0 if not problems else 2

    if args.cmd == "lint":
        hits = pack.lint(args.file.read_text(encoding="utf-8", errors="replace"))
        print("OK" if not hits else "BANNED: " + ", ".join(hits))
        return 0 if not hits else 2

    if args.cmd == "seed":
        bundle = seed_from_csv(args.csv, args.client, args.title)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Seeded {len(bundle['rows'])} rows into {args.out} (all A3/HOLD until source text is added)")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
