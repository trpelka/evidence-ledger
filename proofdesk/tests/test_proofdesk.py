"""ProofDesk regression tests — deterministic, no network."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from proofdesk import agent, extract as ex, ledger, pack, rules
from proofdesk.ingest import load_bundle, make_source, normalise

FIXTURES = ROOT / "tests" / "fixtures"


class ExtractionTests(unittest.TestCase):
    def test_deadlines_ignore_publication_and_questions(self):
        t = ("Published 09-Dec-2026. UNGM header: Deadline 17-Jan-2027 23:59 (GMT+2). "
             "Notice body: submissions must be received by 17-Jan-2027 23:00 Cairo time. "
             "Clarification questions by 06-Jan-2027 14:00 Cairo time.")
        ds = ex.extract_deadlines(t)
        subs = [d for d in ds if d.kind == "submission"]
        self.assertEqual(len(subs), 2)
        self.assertEqual({(d.time, d.tz) for d in subs}, {("23:59", "GMT+2"), ("23:00", "Cairo time")})
        self.assertEqual(len([d for d in ds if d.kind == "questions"]), 1)
        self.assertEqual(len([d for d in ds if d.kind == "publication"]), 1)

    def test_values_filter_corrupt_small_amounts(self):
        vals = ex.extract_values("Estimated value GBP 40,000,000 excluding VAT; reference EUR 1; bid security USD 500.")
        self.assertEqual(len(vals), 1)
        self.assertEqual(vals[0]["currency"], "GBP")
        self.assertEqual(vals[0]["amount"], 40_000_000)

    def test_annex_obligations(self):
        t = ("Annex A Letter of Intent and Annex B Confidentiality Undertaking must be signed and submitted by the deadline. "
             "The package lists Annex G Joint Venture/Consortium/Association Information. Participation rules not described.")
        a = {x["annex"]: x["obligatory"] for x in ex.extract_annex_obligations(t)}
        self.assertTrue(a["Annex A"])
        self.assertTrue(a["Annex B"])
        self.assertFalse(a["Annex G"])

    def test_ingest_html_and_json(self):
        self.assertIn("Due Diligence", normalise("<p>Due&nbsp;Diligence</p><script>bad()</script>", "html"))
        flat = normalise('{"procurement_method_name": "Quality And Cost-Based Selection"}', "json")
        self.assertIn("procurement_method_name: Quality And Cost-Based Selection", flat)


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.sources, self.claims, self.meta = load_bundle(FIXTURES / "draft_bundle.json")

    def rules_for(self, lead_id: str):
        srcs = [s for s in self.sources if s.lead_id == lead_id]
        claims = [c for c in self.claims if c.lead_id == lead_id]
        rows = [r for r in self.meta["rows"] if r["id"].startswith(lead_id)]
        return rules.audit(srcs, claims, rows)

    def test_invented_value_blocked(self):
        r = self.rules_for("SY-01")
        self.assertTrue(any(f.rule == "R05_VALUE_UNSUPPORTED" and f.severity == "HIGH" for f in r.flags))
        self.assertEqual(r.claims[0].verdict, "UNSUPPORTED")
        self.assertIn("HOLD", r.grades["SY-01"])

    def test_deadline_conflict_detected(self):
        r = self.rules_for("SY-03")
        flags = [f for f in r.flags if f.rule == "R01_DEADLINE_CONFLICT"]
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0].severity, "HIGH")
        self.assertIn("23:59", flags[0].message)
        self.assertIn("23:00", flags[0].message)

    def test_consortium_not_inferred_from_annex(self):
        r = self.rules_for("SY-03")
        self.assertTrue(any(f.rule == "R06_CONSORTIUM_INFERRED" for f in r.flags))
        self.assertEqual(next(c for c in r.claims if c.id == "d.SY-03.route").verdict, "FLAGGED")

    def test_mandatory_annex_omission(self):
        r = self.rules_for("SY-03")
        f = next(f for f in r.flags if f.rule == "R08_ANNEX_OBLIGATION_OMITTED")
        self.assertIn("Annex A", f.message)
        self.assertIn("Annex B", f.message)

    def test_capacity_building_framing(self):
        r = self.rules_for("SY-02")
        self.assertTrue(any(f.rule == "R12_SCOPE_FRAMING" for f in r.flags))

    def test_insurance_exclusion(self):
        r = self.rules_for("SY-04")
        self.assertTrue(any(f.rule == "R10_INSURANCE_EXCLUSION" for f in r.flags))

    def test_cross_source_method_conflict(self):
        r = self.rules_for("SY-05")
        self.assertTrue(any(f.rule == "R09_METHOD_CONFLICT" for f in r.flags))
        self.assertEqual(next(c for c in r.claims if c.id == "d.SY-05.method").verdict, "FLAGGED")

    def test_invented_duration_unsupported(self):
        r = self.rules_for("SY-06")
        self.assertEqual(next(c for c in r.claims if c.id == "d.SY-06.duration").verdict, "UNSUPPORTED")
        self.assertTrue(any(f.rule == "R14_DURATION_UNSTATED" for f in r.flags))


class PackAndLedgerTests(unittest.TestCase):
    def test_strict_gate_blocks_draft_passes_final(self):
        srcs, claims, meta = load_bundle(FIXTURES / "draft_bundle.json")
        draft = rules.audit(srcs, claims, meta["rows"])
        self.assertTrue(draft.blocking)
        with self.assertRaises(ValueError):
            pack.write_pack(meta, meta["rows"], Path("unused"), draft, pdf=False, strict=True)
        srcs, claims, meta = load_bundle(FIXTURES / "final_bundle.json")
        final = rules.audit(srcs, claims, meta["rows"])
        self.assertEqual(final.blocking, [])
        self.assertTrue(all(g.startswith("A1") for g in final.grades.values()))
        self.assertTrue(all(c.verdict == "SUPPORTED" for c in final.claims))

    def test_client_safety_lint(self):
        self.assertIn("proofdesk", pack.lint("Generated by ProofDesk v1"))
        self.assertIn("CHECK.md", pack.lint("See CHECK.md"))
        self.assertEqual(pack.lint("Synthetic Verification Sample"), [])

    def test_ledger_diff(self):
        srcs, claims, meta = load_bundle(FIXTURES / "draft_bundle.json")
        r1 = rules.audit(srcs, claims, meta["rows"])
        srcs, claims, meta = load_bundle(FIXTURES / "final_bundle.json")
        r2 = rules.audit(srcs, claims, meta["rows"])
        d = ledger.diff(r1, r2)
        self.assertTrue(d["resolved_flags"])
        # Claim verdict transitions are detected when a claim ID is reused
        r2.claims[0].id = r1.claims[0].id
        self.assertTrue(ledger.diff(r1, r2)["claim_changes"])

    def test_packet_slices_long_source(self):
        long_text = ("Notice title. " + "Standard procurement clauses. " * 60 +
                     "Deadline: 11 Feb 2027 14:00 CET. Contract value GBP 40,000,000 estimated. " +
                     "Standard procurement clauses. " * 60)
        s = make_source(long_text, "S1", "L1", grade="A1")
        res = rules.audit([s], [])
        from proofdesk.packet import build
        text, stats = build(res, [s], [])
        self.assertGreater(stats["source_slicing_saved_pct"], 60)
        self.assertIn("11 Feb 2027 14:00 CET", text)

    def test_seed_csv_creates_hold_bundle(self):
        import csv
        import tempfile
        from proofdesk.ingest import seed_from_csv
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "candidates.csv"
            with p.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["id", "organisation", "title", "original_url"])
                w.writeheader()
                w.writerow({"id": "L-1", "organisation": "Buyer", "title": "TPM",
                            "original_url": "https://example.org/notice/1"})
            b = seed_from_csv(p, "Acme")
        self.assertEqual(len(b["rows"]), 1)
        self.assertEqual(b["sources"][0]["grade"], "A3")
        res = rules.audit([make_source("", "L-1", "L-1", grade="A3")], [], b["rows"])
        self.assertTrue(res.blocking)

    def test_optional_llm_only_called_on_flagged_subset(self):
        class Spy:
            calls = 0
            def review(self, packet_text, instruction):
                self.calls += 1
                self.last = packet_text
                return "[]"
        import tempfile
        spy = Spy()
        with tempfile.TemporaryDirectory() as tmp:
            agent.run_bundle(FIXTURES / "draft_bundle.json", Path(tmp), llm=spy, pdf=False, strict=False)
        self.assertEqual(spy.calls, 1)
        self.assertIn("SY-03", spy.last)


if __name__ == "__main__":
    unittest.main()
