"""Deterministic verification rules and claim checker.

Every flag carries exact supporting quotes. No inference is permitted from a
form/annex listing to an eligibility right, nor from silence to a permission.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from . import extract as ex
from .model import AuditResult, Claim, ClaimResult, Fact, Flag, Source, lead_id_of, utcnow

PERMISSION_CLAIM_RE = re.compile(
    r"(?:consorti\w*|joint ventures?|\bJV\b|subcontract\w*|partnerships?)"
    r".{0,60}?(?:permitted|allowed|eligible|open|may bid|can bid|encouraged|available)|"
    r"(?:permitted|allowed|eligible|open to)"
    r".{0,60}?(?:consorti\w*|joint ventures?|\bJV\b|subcontract\w*)", re.I)
DELIVERY_CLAIM_RE = re.compile(r"\b(?:provides?|delivers?|conducts?|performs?|supplies?)\b"
                               r".{0,60}\b(?:monitoring|intelligence|due diligence|investigation|verification)\b", re.I)
VALUE_CLAIM_RE = re.compile(r"(?:GBP|USD|EUR|£|\$|€)\s?\d|[\d,]{4,}")
DATE_CLAIM_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[- ]?[A-Za-z]{3}[- ]?\d{2,4}\b")
GRADE_RANK = {"A1": 0, "A2": 1, "A3": 2}
# Rules that must never ship as a client claim.
BLOCKING_RULES = {"R05_VALUE_UNSUPPORTED", "R06_CONSORTIUM_INFERRED",
                  "R08_ANNEX_OBLIGATION_OMITTED", "R10_INSURANCE_EXCLUSION",
                  "R11_LICENCE_EXCLUSION", "R15_SOURCE_UNAVAILABLE"}
# Source conflicts / gaps that are acceptable only if explicitly disclosed in the client row.
DISCLOSURE_CUES: dict[str, re.Pattern[str]] = {
    "R01_DEADLINE_CONFLICT": re.compile(r"confirm|discrepancy|\bvs\b|conflict|divergen", re.I),
    "R02_MULTIPLE_DEADLINES": re.compile(r"confirm|multiple|verify", re.I),
    "R03_NO_DEADLINE": re.compile(r"not stated|unverified|confirm", re.I),
    "R04_VALUE_NOT_STATED": re.compile(r"not stated", re.I),
    "R07_PARTICIPATION_RULES_UNVERIFIED": re.compile(r"unverified|not described|confirm|not stated", re.I),
    "R09_METHOD_CONFLICT": re.compile(r"discrepancy|conflict|verify|\bCQS\b.{0,60}\bQCBS\b|\bQCBS\b.{0,60}\bCQS\b", re.I),
    "R12_SCOPE_FRAMING": re.compile(r"capacity|not (?:a |the )?(?:monitoring|fraud|intelligence)", re.I),
    "R13_SANCTIONS_REVIEW": re.compile(r"sanctions|licen[cs]ing", re.I),
    "R14_DURATION_UNSTATED": re.compile(r"not stated|unverified|duration", re.I),
}


def is_disclosed(rule: str, draft: str) -> bool:
    pat = DISCLOSURE_CUES.get(rule)
    return bool(pat and pat.search(draft or ""))


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _contains(text: str, needle: str) -> bool:
    return bool(needle) and _key(needle) in _key(text)


def _unique(items: list[str]) -> list[str]:
    seen, out = set(), []
    for x in items:
        k = _key(x)
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


class Auditor:
    def __init__(self, sources: list[Source], claims: list[Claim] | None = None,
                 rows: list[dict[str, Any]] | None = None):
        self.sources = sources
        self.claims = claims or []
        self.rows = rows or []
        self.by_lead: dict[str, list[Source]] = defaultdict(list)
        for s in sources:
            self.by_lead[s.lead_id].append(s)
        self.rows_by_id = {lead_id_of(r.get("id", "")): r for r in self.rows}
        self.extracted: dict[str, dict[str, Any]] = {
            s.id: ex.extract_all(s.text) for s in sources
        }
        self.flags: list[Flag] = []
        self.facts: list[Fact] = []
        self.grades: dict[str, str] = {}
        self._n = 0

    def _flag(self, lead_id: str, rule: str, severity: str, message: str,
              quotes: list[str] | None = None, source_ids: list[str] | None = None,
              suggestion: str = "") -> Flag:
        self._n += 1
        f = Flag(f"{rule}:{lead_id}:{self._n}", lead_id, rule, severity, message,
                 [ex.clip(q) for q in (quotes or [])], source_ids or [], suggestion)
        self.flags.append(f)
        return f

    def _fact(self, lead_id: str, field: str, value: str,
              quotes: list[str], source_ids: list[str]) -> None:
        self.facts.append(Fact(lead_id, field, value,
                               [ex.clip(q) for q in quotes], source_ids))

    def _draft_text(self, lead_id: str) -> str:
        parts = [str(c.assertion) for c in self.claims if c.lead_id == lead_id]
        row = self.rows_by_id.get(lead_id)
        if row:
            parts += [str(row.get(k, "")) for k in ("title", "service_line", "eligibility",
                                                     "route", "value", "deadline", "status")]
        return "\n".join(parts)

    # ---------- rules ----------

    def _deadline_rules(self, lead_id: str, srcs: list[Source]) -> None:
        subs: list[tuple[Source, dict[str, Any]]] = []
        for s in srcs:
            for d in self.extracted[s.id]["deadlines"]:
                if d["kind"] == "submission" and d["time"]:
                    subs.append((s, d))
        sigs: dict[str, list[tuple[Source, dict[str, Any]]]] = defaultdict(list)
        for s, d in subs:
            sigs[d["date"]].append((s, d))
        # Same date, different time or timezone -> explicit conflict
        for date, group in sigs.items():
            times = {d["time"] for _, d in group}
            tzs = {d["tz"].lower() for _, d in group if d["tz"]}
            if len(times) > 1 or len(tzs) > 1:
                quotes = [f"[{s.id}] {d['context']}" for s, d in group]
                self._flag(lead_id, "R01_DEADLINE_CONFLICT", "HIGH",
                           f"Conflicting closing times/timezones for {date}: "
                           f"{', '.join(sorted(times))} / {', '.join(sorted(tzs)) or 'tz not stated'}.",
                           quotes, [s.id for s, _ in group],
                           "Recheck the original notice and tender docs; do not round or pick one silently.")
        # Different submission dates across sources
        dates = sorted({d["date"] for _, d in subs})
        if len(dates) > 1 and not any(f.rule == "R01_DEADLINE_CONFLICT" and f.lead_id == lead_id for f in self.flags):
            quotes = [f"[{s.id}] {d['context']}" for s, d in subs]
            self._flag(lead_id, "R02_MULTIPLE_DEADLINES", "MEDIUM",
                       f"Multiple submission dates found ({', '.join(dates)}); confirm which applies.",
                       quotes, [s.id for s, _ in subs], "Check lots/extensions on the original notice.")
        if not subs:
            any_dates = [d for s in srcs for d in self.extracted[s.id]["deadlines"]]
            self._flag(lead_id, "R03_NO_DEADLINE", "MEDIUM",
                       "No dated submission deadline extracted from source text.",
                       [d["context"] for d in any_dates[:2]], [s.id for s in srcs],
                       "Confirm the closing date on the original notice; mark 'not stated' if absent.")
        else:
            best = subs[0][1]
            self._fact(lead_id, "deadline", best["raw"], [best["context"]], [subs[0][0].id])

    def _value_rules(self, lead_id: str, srcs: list[Source]) -> None:
        vals = [(s, v) for s in srcs for v in self.extracted[s.id]["values"]]
        if not vals:
            self._flag(lead_id, "R04_VALUE_NOT_STATED", "INFO",
                       "No qualifying contract value stated in source; report as 'Not stated'.",
                       suggestion="Never substitute an estimate, framework ceiling or 0.")
            self._fact(lead_id, "value", "Not stated", [], [s.id for s in srcs])
        else:
            v = vals[0][1]
            val = f"{v['currency']} {v['amount']:,.0f}"
            self._fact(lead_id, "value", val, [v["context"]], [vals[0][0].id])
        row = self.rows_by_id.get(lead_id)
        if row and VALUE_CLAIM_RE.search(str(row.get("value", ""))) and not vals:
            self._flag(lead_id, "R05_VALUE_UNSUPPORTED", "HIGH",
                       f"Draft states value '{row.get('value')}' but no value appears in source text.",
                       [f"[row] {row.get('value')}"], [s.id for s in srcs],
                       "Remove the figure or add the original quote proving it.")

    def _permission_rules(self, lead_id: str, srcs: list[Source], draft: str) -> None:
        explicit: list[tuple[Source, str]] = []
        forms: list[tuple[Source, str]] = []
        for s in srcs:
            p = self.extracted[s.id]["permissions"]
            explicit += [(s, q) for q in p["explicit"]]
            forms += [(s, q) for q in p["forms_only"]]
        claims_participation = bool(PERMISSION_CLAIM_RE.search(draft))
        if claims_participation and not explicit:
            quotes = [f"[{s.id}] {q}" for s, q in forms[:3]] or [f"[{s.id}] source silent" for s in srcs]
            self._flag(lead_id, "R06_CONSORTIUM_INFERRED", "HIGH",
                       "Draft asserts consortium/JV/subcontract participation is permitted, but the source "
                       "contains no explicit permission clause" +
                       (" (only a form/annex listing)." if forms else "."),
                       quotes, [s.id for s, q in forms] or [s.id for s in srcs],
                       "Mark participation rules 'unverified' until the tender documents confirm them.")
        elif forms and not explicit:
            self._flag(lead_id, "R07_PARTICIPATION_RULES_UNVERIFIED", "MEDIUM",
                       "Participation form/annex listed; explicit consortium/subcontract rules not in source.",
                       [f"[{s.id}] {q}" for s, q in forms[:2]], [s.id for s, q in forms],
                       "Check tender package before stating a route that depends on JV/subcontracting.")

    def _annex_rules(self, lead_id: str, srcs: list[Source], draft: str) -> None:
        obligatory = [(s, a) for s in srcs for a in self.extracted[s.id]["annexes"] if a["obligatory"]]
        if not obligatory:
            return
        missing = [(s, a) for s, a in obligatory if a["annex"].lower() not in draft.lower()]
        if missing:
            self._flag(lead_id, "R08_ANNEX_OBLIGATION_OMITTED", "HIGH",
                       "Mandatory annex/submission requirement(s) omitted from draft: " +
                       ", ".join(sorted({a["annex"] for _, a in missing})),
                       [f"[{s.id}] {a['context']}" for s, a in missing[:4]],
                       [s.id for s, _ in missing],
                       "Include each required annex and its due time in the client-facing entry.")

    def _cross_source_rules(self, lead_id: str, srcs: list[Source]) -> None:
        if len(srcs) < 2:
            return
        methods = [(s, m) for s in srcs for m in self.extracted[s.id]["methods"]]
        canon = defaultdict(list)
        for s, m in methods:
            k = ("CQS" if m.upper() == "CQS" or "QUALIFICATION SELECTION" in m.upper() else
                 "QCBS" if m.upper() == "QCBS" or "COST-BASED SELECTION" in m.upper() else
                 "OTHER")
            canon[k].append((s, m))
        if "CQS" in canon and "QCBS" in canon:
            quotes = [f"[{s.id}] {m}: {ex.quote_window(s.text, m, 70)}"
                      for k in ("CQS", "QCBS") for s, m in canon[k][:2]]
            self._flag(lead_id, "R09_METHOD_CONFLICT", "HIGH",
                       "Selection method conflicts across sources: CQS vs QCBS.", quotes,
                       [s.id for k in ("CQS", "QCBS") for s, _ in canon[k]],
                       "Verify method in the ToR / original notice before describing the route.")

    def _scope_rules(self, lead_id: str, srcs: list[Source], draft: str) -> None:
        cues = {k: q for s in srcs for k, q in self.extracted[s.id]["scope_cues"].items()}
        row = self.rows_by_id.get(lead_id, {})
        route = str(row.get("route", "")) + " " + str(row.get("service_line", ""))
        route_only = str(row.get("route", ""))
        if "insurance" in cues and not re.search(r"\bD\b|EXCLUDED|exclude|inaccessible", route_only, re.I):
            self._flag(lead_id, "R10_INSURANCE_EXCLUSION", "HIGH",
                       "Source describes an insurance/reinsurance panel, but the draft does not exclude it.",
                       [ex.clip(q) for q in cues["insurance"][:2]], [s.id for s in srcs],
                       "Route D / exclude unless licensed insurance capacity is in scope.")
        if "audit_licence" in cues and not re.search(r"\bD\b|EXCLUDED|exclude|licensed", route_only, re.I):
            self._flag(lead_id, "R11_LICENCE_EXCLUSION", "HIGH",
                       "Source requires licensed/chartered audit status; draft does not flag the bar.",
                       [ex.clip(q) for q in cues["audit_licence"][:2]], [s.id for s in srcs],
                       "Mark eligibility as restricted/verify in tender docs.")
        if "capacity_building" in cues and DELIVERY_CLAIM_RE.search(draft) and "capacity" not in draft.lower():
            self._flag(lead_id, "R12_SCOPE_FRAMING", "MEDIUM",
                       "Source frames the assignment as capacity-building, while draft presents direct service delivery.",
                       [ex.clip(q) for q in cues["capacity_building"][:2]], [s.id for s in srcs],
                       "State the deliverable faithfully (e.g. 'establishing institutional capacity').")
        if "sanctions" in cues or "sanctions" in draft.lower():
            self._flag(lead_id, "R13_SANCTIONS_REVIEW", "MEDIUM",
                       "Sanctions / payment-licensing exposure mentioned; compliance review required.",
                       [ex.clip(q) for q in cues.get("sanctions", [])[:2]], [s.id for s in srcs],
                       "Flag as a practical-fit / compliance consideration, not a legal opinion.")
        if re.search(r"framework", draft, re.I) and not any(
                self.extracted[s.id]["duration"] for s in srcs):
            self._flag(lead_id, "R14_DURATION_UNSTATED", "MEDIUM",
                       "Framework agreement mentioned; duration not stated in source.", [],
                       [s.id for s in srcs], "Report duration as 'not stated'; do not infer a term.")

    def _unfetchable_rules(self, lead_id: str, srcs: list[Source]) -> None:
        empty = [s for s in srcs if not s.text.strip()]
        if empty or not srcs:
            self._flag(lead_id, "R15_SOURCE_UNAVAILABLE", "HIGH",
                       "No source text available for verification (" +
                       ", ".join(s.id for s in empty) + "); manual check required.",
                       suggestion="Paste the notice text/PDF or fetch explicitly; do not grade A1.")

    # ---------- claim checking ----------

    def _check_claims(self) -> list[ClaimResult]:
        results: list[ClaimResult] = []
        for c in self.claims:
            srcs = [s for s in self.by_lead.get(c.lead_id, [])
                    if not c.source_id or s.id == c.source_id]
            relevant_flags = [f.id for f in self.flags
                              if f.lead_id == c.lead_id and
                              (c.field in ("eligibility", "route") and f.rule.startswith(("R06", "R07", "R08", "R10", "R11", "R13")) or
                               c.field == "value" and f.rule.startswith(("R04", "R05")) or
                               c.field == "deadline" and f.rule.startswith(("R01", "R02", "R03")) or
                               c.field == "status" and f.rule in ("R09_METHOD_CONFLICT",))]
            if not srcs or not any(s.text.strip() for s in srcs):
                results.append(ClaimResult(c.id, c.lead_id, c.field, c.assertion, "UNVERIFIED",
                                           [], relevant_flags))
                continue
            blob = "\n".join(s.text for s in srcs)
            evidence: list[str] = []
            verdict = "SUPPORTED"
            required_quotes = [q for q in ([c.quote] if c.quote else []) + list(c.quotes) if q]
            if c.mode == "quote" or required_quotes:
                missing = [q for q in required_quotes if not _contains(blob, q)]
                if not required_quotes or missing:
                    verdict = "UNSUPPORTED"
                    evidence = ([f"Supplied quote not found verbatim: {q[:90]}" for q in missing]
                                if missing else ["mode=quote requires at least one verbatim quote"])
                else:
                    for q in required_quotes:
                        s = next((s for s in srcs if _contains(s.text, q)), srcs[0])
                        evidence.append(f"[{s.id}] {ex.quote_window(s.text, q, 70)}")
            elif c.mode == "absent":
                if _contains(blob, c.assertion):
                    verdict = "CONTRADICTED"
                    s = next(s for s in srcs if _contains(s.text, c.assertion))
                    evidence = [f"[{s.id}] {ex.quote_window(s.text, c.assertion, 70)}"]
                else:
                    evidence = ["Term not present in source text"]
            else:
                ok, win = ex.grounded(c.assertion, blob)
                if not ok:
                    verdict = "UNSUPPORTED"
                    evidence = ["Assertion content words not grounded in source text"]
                else:
                    s = next((s for s in srcs if ex.grounded(c.assertion, s.text)[0]), srcs[0])
                    evidence = [f"[{s.id}] {win}"]
            if relevant_flags and verdict == "SUPPORTED" and any(
                    f.severity == "HIGH" and f.status == "open" for f in self.flags if f.id in relevant_flags):
                verdict = "FLAGGED"
            results.append(ClaimResult(c.id, c.lead_id, c.field, c.assertion, verdict,
                                       evidence, relevant_flags))
        return results

    def run(self) -> AuditResult:
        for lead_id in sorted(self.by_lead):
            srcs = self.by_lead[lead_id]
            draft = self._draft_text(lead_id)
            self._unfetchable_rules(lead_id, srcs)
            self._deadline_rules(lead_id, srcs)
            self._value_rules(lead_id, srcs)
            self._permission_rules(lead_id, srcs, draft)
            self._annex_rules(lead_id, srcs, draft)
            self._cross_source_rules(lead_id, srcs)
            self._scope_rules(lead_id, srcs, draft)
            lead_flags = [f for f in self.flags if f.lead_id == lead_id]
            for f in lead_flags:
                if f.rule in DISCLOSURE_CUES and is_disclosed(f.rule, draft):
                    f.status = "disclosed"
                elif f.rule in BLOCKING_RULES and f.severity == "HIGH":
                    f.status = "open"
            base = min((GRADE_RANK.get(s.grade, "A2") for s in srcs), default=2)
            grade = {0: "A1", 1: "A2", 2: "A3"}[base]
            open_highs = [f for f in lead_flags if f.severity == "HIGH" and f.status == "open"]
            disclosed = [f for f in lead_flags if f.status == "disclosed"]
            meds = [f for f in lead_flags if f.severity == "MEDIUM" and f.status == "open"]
            if open_highs:
                grade = "A3 — HOLD (" + open_highs[0].rule + ")"
            elif disclosed and grade == "A1":
                grade = "A1 — verified; " + f"{len(disclosed)} disclosed item(s)"
            elif meds and grade == "A1":
                grade = "A1 — verified; " + f"{len(meds)} item(s) unverified"
            self.grades[lead_id] = grade
            self._fact(lead_id, "confidence", grade, [], [s.id for s in srcs])
        self.flags.sort(key=lambda f: (f.lead_id, {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "INFO": 3}[f.severity], f.rule))
        claims = self._check_claims()
        source_meta = [{
            "id": s.id, "lead_id": s.lead_id, "label": s.label, "url": s.url,
            "kind": s.kind, "grade": s.grade, "retrieved": s.retrieved,
            "sha256": s.sha256, "chars": len(s.text),
        } for s in self.sources]
        text_size = sum(len(s.text) for s in self.sources) + sum(len(c.assertion) for c in self.claims)
        return AuditResult(
            run_id="run-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
            timestamp=utcnow(), sources=source_meta, facts=self.facts,
            flags=self.flags, claims=claims, grades=self.grades,
            token_estimate=max(1, text_size // 4),
        )


def audit(sources: list[Source], claims: list[Claim] | None = None,
          rows: list[dict[str, Any]] | None = None) -> AuditResult:
    return Auditor(sources, claims, rows).run()
