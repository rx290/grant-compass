import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from grantcompass.report import _row, parse_deadline, render_markdown, upcoming_deadlines  # noqa: E402

TODAY = date(2026, 11, 29)


def program(name, deadline=None, **extra):
    return _row({"name": name, "degree_type": "PhD", "deadline": deadline, **extra})


class TestParseDeadline(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_deadline("2027-03-15"), date(2027, 3, 15))
        self.assertEqual(parse_deadline("15 March 2027"), date(2027, 3, 15))
        self.assertEqual(parse_deadline("Mar 15, 2027"), date(2027, 3, 15))

    def test_unclear_values(self):
        for value in (None, "", "unknown", "rolling", "2027-03"):
            self.assertIsNone(parse_deadline(value))


class TestDeadlinesView(unittest.TestCase):
    def test_sorted_and_past_dropped(self):
        rows = [program("late", "2027-05-01"), program("past", "2026-01-01"),
                program("soon", "2026-12-15"), program("none")]
        self.assertEqual([r["name"] for _, r in upcoming_deadlines(rows, TODAY)], ["soon", "late"])

    def test_today_counts_as_upcoming(self):
        self.assertEqual(len(upcoming_deadlines([program("today", "2026-11-29")], TODAY)), 1)

    def test_markdown_has_section_and_undated_note(self):
        md = render_markdown([program("a", "2026-12-15"), program("b")], top_n=5, today=TODAY)
        self.assertIn("## Upcoming deadlines (1)", md)
        self.assertIn("1 program record(s) have no parseable deadline", md)


class TestPayColumn(unittest.TestCase):
    def test_pay_from_any_known_field(self):
        self.assertEqual(program("x", stipend_info="USD 25k")["pay"], "USD 25k")
        self.assertEqual(program("x", pay="EUR 3k/month")["pay"], "EUR 3k/month")

    def test_pay_column_only_when_present(self):
        header_without = render_markdown([program("a")], 5, TODAY).splitlines()[2]
        header_with = render_markdown([program("a", pay="EUR 3k")], 5, TODAY).splitlines()[2]
        self.assertNotIn("pay", header_without)
        self.assertIn("pay", header_with)

    def test_pipe_in_value_does_not_break_table(self):
        md = render_markdown([program("a | b")], 5, TODAY)
        self.assertIn("a / b", md)


if __name__ == "__main__":
    unittest.main()
