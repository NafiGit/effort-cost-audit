import contextlib
import io
import json
import os
import tempfile
import unittest

import effort_cost_audit as eca

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.join(HERE, "examples", "grok5-effort.csv")
HEADER = "model,effort,score,cost_per_task,tasks\n"


def row(model, score, cost, tasks=1, effort="high"):
    return {"model": model, "effort": effort, "score": float(score), "cost_per_task": float(cost), "tasks": tasks}


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = eca.main(list(argv))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class DominanceTests(unittest.TestCase):
    def test_same_score_lower_cost(self):
        self.assertTrue(eca.dominates(row("a", 60, 1), row("b", 60, 2)))
        self.assertFalse(eca.dominates(row("b", 60, 2), row("a", 60, 1)))

    def test_higher_score_same_cost(self):
        self.assertTrue(eca.dominates(row("a", 61, 2), row("b", 60, 2)))

    def test_identical_rows_do_not_dominate(self):
        report = eca.audit([row("a", 60, 2), row("b", 60, 2)])
        self.assertEqual(report["dominated_count"], 0)

    def test_tradeoff_is_not_dominance(self):
        report = eca.audit([row("a", 60, 1), row("b", 70, 5)])
        self.assertEqual(report["dominated_count"], 0)

    def test_reports_cheapest_dominator(self):
        report = eca.audit([row("target", 50, 9), row("mid", 55, 5), row("cheap", 51, 2)])
        self.assertEqual(report["rows"][0]["dominated_by"]["model"], "cheap")

    def test_cost_tie_prefers_higher_score(self):
        report = eca.audit([row("target", 50, 9), row("low", 51, 2), row("high", 55, 2)])
        self.assertEqual(report["rows"][0]["dominated_by"]["model"], "high")


class WasteTests(unittest.TestCase):
    def test_waste_uses_tasks_of_dominated_row(self):
        report = eca.audit([row("a", 60, 1.5, tasks=7), row("b", 60, 4, tasks=100)])
        self.assertAlmostEqual(report["rows"][1]["waste"], 250.0)
        self.assertAlmostEqual(report["total_waste"], 250.0)
        self.assertEqual(report["rows"][0]["waste"], 0)

    def test_tasks_default_is_one(self):
        rows = eca.parse_rows("model,effort,score,cost_per_task\na,high,1,2\n")
        self.assertEqual(rows[0]["tasks"], 1)

    def test_example_file(self):
        with open(EXAMPLE, encoding="utf-8") as handle:
            report = eca.audit(eca.parse_rows(handle.read()))
        self.assertEqual([r["dominated"] for r in report["rows"]], [True, True, False, True, True])
        self.assertEqual([r["waste"] for r in report["rows"]], [780, 4770, 0, 1190, 8590])
        self.assertEqual(report["total_waste"], 15330)


class RecommendationTests(unittest.TestCase):
    rows = [row("cheap", 50, 1), row("mid", 60, 3), row("top", 70, 9)]

    def test_cheapest_meeting_threshold_is_inclusive(self):
        self.assertEqual(eca.audit(self.rows, 60)["recommendation"]["model"], "mid")

    def test_none_meets_threshold(self):
        self.assertIsNone(eca.audit(self.rows, 99)["recommendation"])
        self.assertIn("no row meets", eca.format_table(eca.audit(self.rows, 99)))

    def test_without_threshold(self):
        self.assertIsNone(eca.audit(self.rows)["recommendation"])


class BadInputTests(unittest.TestCase):
    def assert_bad(self, text, message, fmt="csv"):
        with self.assertRaisesRegex(eca.InputError, message):
            eca.parse_rows(text, fmt)

    def test_bad_csv_rows(self):
        cases = {
            "a,high,abc,1,1": "line 2: score must be a number",
            "a,high,nan,1,1": "score must be a number",
            "a,high,1e999,1,1": "score must be finite",
            "a,high,1,-1,1": "must not be negative",
            "a,high,1,$2,1": "cost_per_task must be a number",
            "a,high,1,1,0": "tasks must be a whole number",
            "a,high,1,1,1.5": "tasks must be a whole number",
            ",high,1,1,1": "missing model",
            "a,high,1,,1": "missing cost_per_task",
            "a,high,1,1": "expected 5 values, got 4",
            "a,high,1,1,1,9": "expected 5 values, got 6",
            'a,"high,1,1,1': "malformed CSV",
            "a\x1b[31m,high,1,1,1": "control characters",
            "a,high,1,1,1\na,high,2,2,1": "line 3: duplicate",
        }
        for body, message in cases.items():
            with self.subTest(body=body):
                self.assert_bad(HEADER + body + "\n", message)

    def test_bad_headers_and_empty(self):
        self.assert_bad("model,effort,score\n", "missing column")
        self.assert_bad("model,effort,score,cost_per_task,task\n", "unknown column")
        self.assert_bad("model,model,effort,score,cost_per_task\n", "repeated column")
        self.assert_bad(HEADER, "no data rows")
        self.assert_bad("", "no data rows")

    def test_bad_json(self):
        good = '"model":"a","effort":"high","cost_per_task":1'
        self.assert_bad("{", "invalid JSON", "json")
        self.assert_bad("{}", "must be a list", "json")
        self.assert_bad("[1]", "row 1: must be an object", "json")
        self.assert_bad("[{%s}]" % good, "missing score", "json")
        self.assert_bad('[{%s,"score":true}]' % good, "score must be a number", "json")
        self.assert_bad('[{%s,"score":NaN}]' % good, "must be finite", "json")
        self.assert_bad('[{%s,"score":1,"x":2}]' % good, "unknown field", "json")

    def test_cli_error_exit(self):
        code, out, err = run_cli(os.path.join(HERE, "does-not-exist.csv"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("error:", err)

    def test_cli_rejects_nan_threshold(self):
        code, _, err = run_cli(EXAMPLE, "--min-score", "nan")
        self.assertEqual(code, 2)
        self.assertIn("--min-score", err)


class CliTests(unittest.TestCase):
    def test_table(self):
        code, out, _ = run_cli(EXAMPLE, "--min-score", "60")
        self.assertEqual(code, 0)
        self.assertIn("Total waste: $15,330.00", out)
        self.assertIn("Cheapest with score >= 60: Claude Opus 5.6 (high)", out)

    def test_json_input_and_output(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "runs.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump([
                    {"model": "a", "effort": "high", "score": 60, "cost_per_task": 1},
                    {"model": "a", "effort": "max", "score": 60, "cost_per_task": 3, "tasks": 10},
                ], handle)
            code, out, _ = run_cli(path, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["total_waste"], 20)


if __name__ == "__main__":
    unittest.main()
