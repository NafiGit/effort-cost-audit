#!/usr/bin/env python3
"""Find dominated LLM reasoning-effort settings in your own eval results."""

import argparse
import csv
import io
import json
import math
import re
import sys

REQUIRED = ("model", "effort", "score", "cost_per_task")
COLUMNS = REQUIRED + ("tasks",)
NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", re.ASCII)


class InputError(ValueError):
    """Bad input. The message says where and why."""


def _number(value, field, where):
    if isinstance(value, str):
        value = value.strip()
        if not NUMBER.fullmatch(value):
            raise InputError(f"{where}: {field} must be a number, got {value!r}")
    elif isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError(f"{where}: {field} must be a number, got {value!r}")
    try:
        number = float(value)
    except OverflowError:
        number = math.inf
    if not math.isfinite(number):
        raise InputError(f"{where}: {field} must be finite")
    return number


def _text(value, field, where):
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{where}: {field} must be non-empty text")
    value = value.strip()
    if not value.isprintable():
        raise InputError(f"{where}: {field} contains control characters")
    return value


def _clean_row(raw, where):
    unknown = sorted(set(raw) - set(COLUMNS))
    if unknown:
        raise InputError(f"{where}: unknown field(s): {', '.join(map(repr, unknown))}")
    for field in REQUIRED:
        if raw.get(field) is None or raw.get(field) == "":
            raise InputError(f"{where}: missing {field}")
    cost = _number(raw["cost_per_task"], "cost_per_task", where)
    if cost < 0:
        raise InputError(f"{where}: cost_per_task must not be negative")
    tasks = raw.get("tasks")
    if tasks is None or (isinstance(tasks, str) and not tasks.strip()):
        tasks = 1
    tasks = _number(tasks, "tasks", where)
    if tasks < 1 or not tasks.is_integer():
        raise InputError(f"{where}: tasks must be a whole number, 1 or more")
    return {
        "model": _text(raw["model"], "model", where),
        "effort": _text(raw["effort"], "effort", where),
        "score": _number(raw["score"], "score", where),
        "cost_per_task": cost,
        "tasks": int(tasks),
    }


def _parse_csv(text):
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    header = None
    try:
        for values in reader:
            if not any(v.strip() for v in values):
                continue
            where = f"line {reader.line_num}"
            if header is None:
                header = [v.strip().lower() for v in values]
                missing = [c for c in REQUIRED if c not in header]
                if missing:
                    raise InputError(f"{where}: header is missing column(s): {', '.join(missing)}")
                if len(set(header)) != len(header):
                    raise InputError(f"{where}: header has a repeated column")
                unknown = [c for c in header if c not in COLUMNS]
                if unknown:
                    raise InputError(f"{where}: unknown column(s): {', '.join(map(repr, unknown))}")
                continue
            if len(values) != len(header):
                raise InputError(f"{where}: expected {len(header)} values, got {len(values)}")
            yield where, dict(zip(header, values))
    except csv.Error as exc:
        raise InputError(f"line {reader.line_num}: malformed CSV: {exc}") from exc


def _parse_json(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise InputError(f"invalid JSON: {exc}") from exc
    if not isinstance(data, list):
        raise InputError("JSON input must be a list of row objects")
    for index, raw in enumerate(data, 1):
        if not isinstance(raw, dict):
            raise InputError(f"row {index}: must be an object")
        yield f"row {index}", raw


def parse_rows(text, fmt="csv"):
    """Parse and validate CSV or JSON text into a list of row dicts."""
    text = text.lstrip("\ufeff")
    rows, seen = [], {}
    for where, raw in (_parse_json if fmt == "json" else _parse_csv)(text):
        row = _clean_row(raw, where)
        key = (row["model"], row["effort"])
        if key in seen:
            raise InputError(f"{where}: duplicate model and effort, first seen at {seen[key]}")
        seen[key] = where
        rows.append(row)
    if not rows:
        raise InputError("no data rows found")
    return rows


def dominates(a, b):
    """True if a is no worse than b on score and cost, and better on at least one."""
    return (
        a["score"] >= b["score"]
        and a["cost_per_task"] <= b["cost_per_task"]
        and (a["score"] > b["score"] or a["cost_per_task"] < b["cost_per_task"])
    )


def _cheapest(rows):
    """Lowest cost; ties go to the higher score, then to input order."""
    return min(rows, key=lambda r: (r["cost_per_task"], -r["score"]), default=None)


def audit(rows, min_score=None):
    results, total = [], 0.0
    for row in rows:
        best = _cheapest([other for other in rows if dominates(other, row)])
        waste = (row["cost_per_task"] - best["cost_per_task"]) * row["tasks"] if best else 0.0
        total += waste
        dominator = None
        if best:
            dominator = {k: best[k] for k in ("model", "effort", "score", "cost_per_task")}
        results.append({**row, "dominated": best is not None, "dominated_by": dominator, "waste": round(waste, 6)})
    if not math.isfinite(total):
        raise InputError("total waste is too large to compute; check cost_per_task and tasks")
    recommendation = None
    if min_score is not None:
        recommendation = _cheapest([r for r in rows if r["score"] >= min_score])
    return {
        "rows": results,
        "dominated_count": sum(r["dominated"] for r in results),
        "total_waste": round(total, 6),
        "min_score": min_score,
        "recommendation": recommendation,
    }


def _money(value):
    text = f"{value:,.4f}"
    while text.endswith("0") and len(text.split(".")[1]) > 2:
        text = text[:-1]
    return "$" + text


def _score(value):
    return str(int(value)) if value.is_integer() else str(value)


def format_table(report):
    header = ["Model", "Effort", "Score", "Cost/task", "Tasks", "Status", "Dominated by", "Waste"]
    body = []
    for r in report["rows"]:
        by = r["dominated_by"]
        body.append([
            r["model"], r["effort"], _score(r["score"]), _money(r["cost_per_task"]), f"{r['tasks']:,}",
            "DOMINATED" if by else "ok",
            f"{by['model']} ({by['effort']})" if by else "-",
            _money(r["waste"]) if by else "-",
        ])
    widths = [max(len(line[i]) for line in [header] + body) for i in range(len(header))]
    right = {2, 3, 4, 7}

    def render(line):
        cells = (c.rjust(w) if i in right else c.ljust(w) for i, (c, w) in enumerate(zip(line, widths)))
        return "  ".join(cells).rstrip()

    lines = [render(header), render(["-" * w for w in widths])] + [render(line) for line in body]
    lines.append("")
    lines.append(f"Dominated rows: {report['dominated_count']} of {len(report['rows'])}")
    lines.append(f"Total waste: {_money(report['total_waste'])}")
    if report["min_score"] is not None:
        best, floor = report["recommendation"], _score(report["min_score"])
        if best:
            lines.append(
                f"Cheapest with score >= {floor}: {best['model']} ({best['effort']}), "
                f"score {_score(best['score'])}, {_money(best['cost_per_task'])} per task"
            )
        else:
            lines.append(f"Cheapest with score >= {floor}: no row meets this threshold")
    return "\n".join(lines)


def _min_score(value):
    try:
        return _number(value, "--min-score", "argument")
    except InputError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description="Find dominated LLM reasoning-effort settings.")
    parser.add_argument("input", help="CSV or JSON file, or - for stdin")
    parser.add_argument("--format", choices=("csv", "json"), help="input format (default: from file extension, else csv)")
    parser.add_argument("--min-score", type=_min_score, help="recommend the cheapest row with at least this score")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    fmt = args.format or ("json" if args.input.lower().endswith(".json") else "csv")
    try:
        if args.input == "-":
            text = sys.stdin.read()
        else:
            with open(args.input, encoding="utf-8-sig", newline="") as handle:
                text = handle.read()
        report = audit(parse_rows(text, fmt), args.min_score)
    except (OSError, UnicodeError, InputError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else format_table(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
