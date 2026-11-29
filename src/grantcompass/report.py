"""Render scored.json into a compact output/report.md (top N + upcoming deadlines) + output/full_results.csv."""
import csv
import json
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"

COLUMNS = ["name", "type", "source", "country_code", "gpa_fit", "match_score", "deadline", "pay", "url"]
DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y")


def _row(r: dict) -> dict:
    return {
        "name": r.get("name") or r.get("title") or "(unnamed)",
        "type": r.get("degree_type") or ("PI" if "h_index" in r else "program"),
        "source": r.get("source", ""),
        "country_code": r.get("country_code") or r.get("country") or "",
        "gpa_fit": r.get("gpa_fit", ""),
        "match_score": r.get("match_score", ""),
        "deadline": r.get("deadline") or "unknown",
        "pay": r.get("pay") or r.get("stipend") or r.get("stipend_info") or "",
        "url": r.get("url") or r.get("openalex_id") or "",
    }


def parse_deadline(value) -> date | None:
    """Best-effort parse of a deadline string; None for 'unknown', 'rolling' and anything unclear."""
    text = str(value or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def upcoming_deadlines(rows: list[dict], today: date | None = None) -> list[tuple[date, dict]]:
    """Rows whose deadline parses and is today or later, soonest first."""
    today = today or date.today()
    dated = [(parse_deadline(r["deadline"]), r) for r in rows]
    return sorted(((d, r) for d, r in dated if d and d >= today), key=lambda pair: pair[0])


def _table(rows: list[dict], columns: list[str]) -> list[str]:
    lines = ["| " + " | ".join(columns) + " |", "|" + "|".join(["---"] * len(columns)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(row[c]).replace("|", "/") for c in columns) + " |")
    return lines


def render_markdown(rows: list[dict], top_n: int, today: date | None = None) -> str:
    # Only show pay when at least one record carries it, so PI-only runs stay compact.
    columns = [c for c in COLUMNS if c != "pay" or any(r["pay"] for r in rows)]
    lines = [f"# Top {min(top_n, len(rows))} matches ({len(rows)} total scored)", ""]
    lines += _table(rows[:top_n], columns)
    upcoming = upcoming_deadlines(rows, today)
    undated = sum(1 for r in rows if r["type"] != "PI" and not parse_deadline(r["deadline"]))
    lines += ["", f"## Upcoming deadlines ({len(upcoming)})", ""]
    if upcoming:
        lines += _table([r for _, r in upcoming], ["deadline", "name", "country_code", "pay", "url"])
    else:
        lines.append("No dated deadlines ahead.")
    if undated:
        lines += ["", f"{undated} program record(s) have no parseable deadline; check them on the source page."]
    return "\n".join(lines) + "\n"


def run(top_n: int = 15) -> Path:
    scored_path = DATA_DIR / "scored.json"
    scored = json.loads(scored_path.read_text()) if scored_path.exists() else []
    rows = [_row(r) for r in scored]

    OUTPUT_DIR.mkdir(exist_ok=True)

    csv_path = OUTPUT_DIR / "full_results.csv"
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    md_path = OUTPUT_DIR / "report.md"
    md_path.write_text(render_markdown(rows, top_n))
    return md_path


if __name__ == "__main__":
    path = run()
    print(f"Wrote {path}")
