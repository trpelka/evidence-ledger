"""Command line for the evidence ledger, the collectors and the assessment renderer.

    python -m intel collect --country PL --id 0000000001 --out out/x.md
    python -m intel coverage
    python -m intel verify --subject "SAMPLE TRANSLATIONS ..."
    python -m intel diff --subject "..." --out out/changes.md
    python -m intel assess --subject "..." --lang pl --out out/x.md --html out/x.html
    python -m intel import --file facts/localization.csv
    python -m intel list
    python -m intel stats --subject "..."
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from .assess import assess
from .ledger import Fact, Ledger, now_iso
from .monitor import compare, render_changes
from .render import render_html, render_markdown
from .sources import ADAPTERS, collect as collect_sources, to_facts
from .verify import BLOCKER, NOTE, WARNING, verify
from . import coverage

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "ledger.db"


def _ledger(args: argparse.Namespace) -> Ledger:
    return Ledger(args.db)


def cmd_add(args: argparse.Namespace) -> int:
    with _ledger(args) as led:
        new = led.add(Fact(
            subject=args.subject, claim=args.claim, source_name=args.source_name,
            source_url=args.url, retrieved_at=args.retrieved_at, language=args.lang,
            reliability=args.reliability, credibility=args.credibility,
            quote=args.quote, kind=args.kind,
        ))
    print("added" if new else "already recorded")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    with _ledger(args) as led:
        n = led.import_csv(args.file)
    print(f"imported {n} new fact(s) from {args.file}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    with _ledger(args) as led:
        for subject, n in led.subjects():
            print(f"{n:4d}  {subject}")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    with _ledger(args) as led:
        s = led.stats(args.subject)
    for k, v in s.items():
        print(f"{k:22s} {v}")
    return 0


def cmd_assess(args: argparse.Namespace) -> int:
    with _ledger(args) as led:
        a = assess(led, args.subject)

    print(f"verdict    {a.verdict}")
    print(f"confidence {a.confidence}")
    print(f"findings   {len(a.findings)}  sources {a.sources}  languages {len(a.languages)}")
    for m in a.missing:
        print(f"  missing: {m}")

    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_markdown(a, args.lang), encoding="utf-8")
        print(f"wrote {path}")
    if args.html:
        path = Path(args.html)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_html(a, args.lang), encoding="utf-8")
        print(f"wrote {path}")

    # non-zero when the assessment is withheld, so a pipeline can stop on it
    return 0 if a.is_publishable else 2


def cmd_collect(args: argparse.Namespace) -> int:
    """Fetch, grade and record every fact the sources will give for one company."""
    try:
        result = collect_sources(
            args.country, args.id,
            with_vies=not args.no_vies, with_ted=not args.no_ted,
            today=args.date, name=args.name,
        )
    except Exception as exc:  # SourceError, plus http errors that escape
        print(f"collect failed: {exc}", file=sys.stderr)
        return 2

    subject = args.subject or result.subject
    day = args.date or now_iso()
    facts = [replace(f, subject=subject)
             for f in to_facts(result, retrieved_at=day)]

    sources = sorted({h.source_name for h in result.hits})
    print(f"subject  {subject}")
    print(f"facts    {len(result.hits)} from {len(sources)} source(s)")
    for name in sources:
        print(f"           {sum(1 for h in result.hits if h.source_name == name):2d}  {name}")
    if result.errors:
        for error in result.errors:
            print(f"warning  {error}")
    else:
        print("warnings none")

    if args.dry_run:
        print("dry run: nothing written")
    else:
        with _ledger(args) as led:
            new = led.add_many(facts)
            led.save_snapshot(subject, facts, day)
        print(f"ledger   {new} new, {len(facts) - new} already recorded")

    if args.out or args.html:
        with _ledger(args) as led:
            a = assess(led, subject)
        if args.out:
            path = Path(args.out)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_markdown(a, args.lang), encoding="utf-8")
            print(f"wrote {path}")
        if args.html:
            path = Path(args.html)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_html(a, args.lang), encoding="utf-8")
            print(f"wrote {path}")
        print(f"verdict  {a.verdict} / risk {a.subject_risk} / confidence {a.confidence}")
        return 0 if a.is_publishable else 2

    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Deterministic evidence checks. Reports issues; never changes the verdict."""
    with _ledger(args) as led:
        facts = led.facts(args.subject)
    today = args.today or now_iso()
    result = verify(facts, today=today)

    print(f"subject   {result.subject or args.subject}")
    print(f"facts     {result.checked}")
    if not result.issues:
        print(f"checked   against {today}: no issues")
        return 0
    for level in (BLOCKER, WARNING, NOTE):
        items = result.by_level(level)
        if not items:
            continue
        print(f"\n{level.lower():8s} {len(items)}")
        for issue in items:
            print(f"  [{issue.code}] {issue.message}")

    print()
    if result.ok:
        print("passes the deterministic checks; the verdict is still assess's call")
        return 0
    print(f"BLOCKED: {len(result.blockers)} issue(s) a reader would catch")
    return 1


def cmd_diff(args: argparse.Namespace) -> int:
    """Compare two saved collections: the monitoring product."""
    with _ledger(args) as led:
        snapshots = led.snapshots(args.subject, limit=100)
    if len(snapshots) < 2:
        print("need at least two collections for this subject; run `collect` "
              "again on a later date", file=sys.stderr)
        return 2

    latest = snapshots[0]
    if args.since:
        baseline = next((s for s in snapshots[1:] if s["taken_at"] <= args.since), None)
        if baseline is None:
            print(f"no collection on or before {args.since}; "
                  f"have {', '.join(s['taken_at'] for s in snapshots[1:])}",
                  file=sys.stderr)
            return 2
    else:
        baseline = snapshots[1]

    changes = compare(baseline["facts"], latest["facts"])
    print(f"subject   {args.subject}")
    print(f"compared  {baseline['taken_at']} → {latest['taken_at']}")
    print(f"changes   {len(changes)} "
          f"({sum(c.kind == 'added' for c in changes)} added, "
          f"{sum(c.kind == 'changed' for c in changes)} changed, "
          f"{sum(c.kind == 'no longer returned' for c in changes)} no longer returned)")
    for change in changes:
        print(f"  [{change.kind}] {change.source}: {change.claim}")

    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_changes(args.subject, baseline["taken_at"],
                                       latest["taken_at"], changes), encoding="utf-8")
        print(f"wrote {path}")
    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    headers = ["lang", "market", "identifier", "access", "vat", "accounts",
               "contracts", "best"]
    rows = coverage.table()
    widths = [max(len(str(r[i])) for r in ([headers] + rows)) for i in range(len(headers))]
    line = "  ".join(h.ljust(w) for h, w in zip(headers, widths))
    print(line)
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(str(cell).ljust(w) for cell, w in zip(row, widths)))

    problems = coverage.validate(ADAPTERS)
    machine = sum(1 for m in coverage.MARKETS if m.machine_readable)
    print(f"\n{len(coverage.MARKETS)} markets · {machine} machine-readable · "
          f"{sum(1 for m in coverage.MARKETS if m.status == coverage.BLIND)} blind spots")
    if problems:
        print("coverage table is out of sync with the adapters:")
        for problem in problems:
            print(f"  {problem}")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="intel", description=__doc__)
    p.add_argument("--db", default=str(DEFAULT_DB), help="ledger database path")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("add", help="add one graded fact")
    a.add_argument("--subject", required=True)
    a.add_argument("--claim", required=True)
    a.add_argument("--source-name", required=True)
    a.add_argument("--url", default="")
    a.add_argument("--retrieved-at", default="")
    a.add_argument("--lang", default="en")
    a.add_argument("--reliability", default="C", choices=list("ABCDEF"))
    a.add_argument("--credibility", type=int, default=3, choices=[1, 2, 3, 4, 5, 6])
    a.add_argument("--quote", default="")
    a.add_argument("--kind", default="notice")
    a.set_defaults(func=cmd_add)

    i = sub.add_parser("import", help="import facts from CSV")
    i.add_argument("--file", required=True)
    i.set_defaults(func=cmd_import)

    ls = sub.add_parser("list", help="list subjects")
    ls.set_defaults(func=cmd_list)

    st = sub.add_parser("stats", help="evidence stats for one subject")
    st.add_argument("--subject", required=True)
    st.set_defaults(func=cmd_stats)

    s = sub.add_parser("assess", help="build an assessment")
    s.add_argument("--subject", required=True)
    s.add_argument("--lang", default="en", choices=["en", "pl"])
    s.add_argument("--out", help="markdown output path")
    s.add_argument("--html", help="html output path")
    s.set_defaults(func=cmd_assess)

    c = sub.add_parser("collect", help="fetch graded facts for one company")
    c.add_argument("--country", required=True, help="PL, GB, NO, DK, FR, FI, CZ")
    c.add_argument("--id", required=True, help="register identifier for that country")
    c.add_argument("--name", default="", help="subject name; needed for the key-free UK check")
    c.add_argument("--subject", default="", help="override the ledger subject label")
    c.add_argument("--date", default="", help="retrieval date (default: today)")
    c.add_argument("--no-vies", action="store_true", help="skip the EU VAT check")
    c.add_argument("--no-ted", action="store_true", help="skip EU award search")
    c.add_argument("--dry-run", action="store_true", help="print without writing")
    c.add_argument("--out", help="write markdown assessment after collecting")
    c.add_argument("--html", help="write html assessment after collecting")
    c.add_argument("--lang", default="en", choices=["en", "pl"])
    c.set_defaults(func=cmd_collect)

    cov = sub.add_parser("coverage", help="which markets can be checked, and how")
    cov.set_defaults(func=cmd_coverage)

    d = sub.add_parser("diff", help="what changed between two saved collections")
    d.add_argument("--subject", required=True)
    d.add_argument("--since", default="", help="compare with the collection on/before this date")
    d.add_argument("--out", help="markdown output path")
    d.set_defaults(func=cmd_diff)

    v = sub.add_parser("verify", help="deterministic evidence checks for one subject")
    v.add_argument("--subject", required=True)
    v.add_argument("--today", default="", help="date to treat as now (default: today)")
    v.set_defaults(func=cmd_verify)
    return p


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to a legacy codepage and mangle PL/CZ/NO names.
    # The files are written as UTF-8 regardless; this fixes the console only.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
