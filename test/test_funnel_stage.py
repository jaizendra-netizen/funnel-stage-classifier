import csv
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import funnel_stage as fs  # noqa: E402

CFG = fs.Config(fit_min=70, engagement_min=30)


def stage(row, cfg=CFG):
    return fs.classify(row, cfg)[0]


class Classify(unittest.TestCase):
    def test_lead_when_below_both(self):
        self.assertEqual(stage({"fit_score": "10", "engagement_score": "5"}), "lead")

    def test_fit_without_engagement_is_not_mql(self):
        s, why = fs.classify({"fit_score": "95", "engagement_score": "10"}, CFG)
        self.assertEqual(s, "lead")
        self.assertIn("engagement 10 below 30", why)

    def test_engagement_without_fit_is_not_mql(self):
        self.assertEqual(stage({"fit_score": "20", "engagement_score": "90"}), "lead")

    def test_mql_at_exact_thresholds(self):
        self.assertEqual(stage({"fit_score": "70", "engagement_score": "30"}), "mql")

    def test_missing_scores_are_named(self):
        s, why = fs.classify({}, CFG)
        self.assertEqual(s, "lead")
        self.assertIn("no fit_score", why)
        self.assertIn("no engagement_score", why)

    def test_sql_needs_every_bant_criterion(self):
        base = {"sales_conversation": "yes", "budget": "yes", "authority": "yes", "need": "yes", "timeline": "yes"}
        self.assertEqual(stage(base), "sql")
        base["timeline"] = "no"
        s, why = fs.classify(dict(base, fit_score="80", engagement_score="50"), CFG)
        self.assertEqual(s, "mql")
        self.assertIn("timeline", why)

    def test_conversation_required_for_sql(self):
        row = {"budget": "yes", "authority": "yes", "need": "yes", "timeline": "yes"}
        self.assertNotEqual(stage(row), "sql")

    def test_same_lead_can_pass_bant_but_fail_meddic(self):
        row = {"sales_conversation": "yes", "budget": "yes", "authority": "yes", "need": "yes", "timeline": "yes"}
        self.assertEqual(stage(row, fs.Config(70, 30, framework="bant")), "sql")
        self.assertNotEqual(stage(row, fs.Config(70, 30, framework="meddic")), "sql")

    def test_custom_criteria_replace_framework(self):
        cfg = fs.Config(70, 30, criteria=["has_pain", "has_owner"])
        row = {"sales_conversation": "yes", "has_pain": "yes", "has_owner": "yes"}
        self.assertEqual(stage(row, cfg), "sql")
        row["has_owner"] = "no"
        self.assertNotEqual(stage(row, cfg), "sql")

    def test_sal_only_when_enabled(self):
        row = {"sales_accepted": "yes"}
        self.assertEqual(stage(row), "lead")
        self.assertEqual(stage(row, fs.Config(70, 30, use_sal=True)), "sal")

    def test_opportunity_needs_need_value_and_close_date(self):
        row = {"sales_conversation": "yes", "need": "yes", "value": "5000", "close_date": "2026-12-01"}
        self.assertEqual(stage(row), "opportunity")
        for missing in ("need", "value", "close_date"):
            r = dict(row)
            r[missing] = ""
            self.assertNotEqual(stage(r), "opportunity", missing)

    def test_opportunity_timing_moves_with_budget_rule(self):
        row = {"sales_conversation": "yes", "need": "yes", "value": "5000", "close_date": "2026-12-01", "budget": "no"}
        self.assertEqual(stage(row, fs.Config(70, 30, opportunity_after="discovery")), "opportunity")
        self.assertNotEqual(stage(row, fs.Config(70, 30, opportunity_after="budget")), "opportunity")
        row["budget"] = "yes"
        self.assertEqual(stage(row, fs.Config(70, 30, opportunity_after="budget")), "opportunity")

    def test_column_mapping(self):
        cfg = fs.Config(70, 30, columns={"fit_score": "Fit", "engagement_score": "Eng"})
        self.assertEqual(stage({"Fit": "80", "Eng": "40"}, cfg), "mql")

    def test_bad_framework_and_rule(self):
        with self.assertRaises(ValueError):
            fs.Config(1, 1, framework="nope")
        with self.assertRaises(ValueError):
            fs.Config(1, 1, opportunity_after="never")


class Summary(unittest.TestCase):
    def rows(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "examples", "leads.csv"), newline="") as f:
            return list(csv.DictReader(f))

    def test_example_counts(self):
        out, summary = fs.run(self.rows(), fs.Config(70, 30))
        self.assertEqual(summary["total"], 7)
        self.assertEqual(dict(summary["counts"]), {"lead": 3, "mql": 3, "sal": 0, "sql": 0, "opportunity": 1})

    def test_handoff_shows_denominator(self):
        _, summary = fs.run(self.rows(), fs.Config(70, 30))
        self.assertEqual((summary["accepted"], summary["mql_or_beyond"]), (3, 4))
        self.assertIn("accepted 3 of 4", fs.render(summary))

    def test_multi_department_accounts(self):
        _, summary = fs.run(self.rows(), fs.Config(70, 30))
        self.assertEqual(list(summary["multi_department"]), ["Northwind Example"])

    def test_incomplete_opportunity_flagged(self):
        _, summary = fs.run(self.rows(), fs.Config(70, 30))
        names = [w for w, _ in summary["flags"]]
        self.assertEqual(names, ["Gus"])

    def test_crm_mismatch_column(self):
        out, _ = fs.run(self.rows(), fs.Config(70, 30))
        by = {r["name"]: r for r in out}
        self.assertEqual(by["Ben"]["crm_mismatch"], "")
        self.assertEqual(by["Gus"]["crm_mismatch"], "yes")
        self.assertEqual(by["Chloe"]["crm_mismatch"], "")


class Cli(unittest.TestCase):
    def test_requires_thresholds(self):
        with self.assertRaises(SystemExit):
            fs.main(["examples/leads.csv"])

    def test_writes_output_csv(self):
        path = os.path.join(os.path.dirname(__file__), "..", "examples", "leads.csv")
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.csv")
            self.assertEqual(fs.main([path, "--fit-min", "70", "--engagement-min", "30", "-o", out]), 0)
            with open(out, newline="") as f:
                rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 7)
        self.assertIn("stage_reason", rows[0])


if __name__ == "__main__":
    unittest.main()
