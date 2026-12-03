"""
Import downloaded historical ground-truth reports into resources/ground_truth/.

Source files are named like `087_1900-1910.md`, `016_0AD-50AD.md`, `001_2000BC-1800BC.md`
or `072_1720-1740_v1-earlier.md`. For each report this script:

- skips BC periods (the app's date model cannot represent them yet)
- skips superseded `-earlier` runs
- keeps the H1 title, drops the preamble (provenance comment, lede, TL;DR), any
  other TL;DR block, and
  everything after the Conclusion section (appendix, sources, bibliography, bias audit)
- writes it as `YYYY-YYYY.md` with zero-padded years (e.g. `0000-0050.md`), the
  filename format the history service and vector-store indexer expect

Usage (from backend/):
    python scripts/import_ground_truth_reports.py [--src DIR] [--dest DIR] [--clean]
"""

import argparse
import re
import sys
from pathlib import Path

FILENAME_RE = re.compile(r"^\d{3}_(\w+?)-(\w+?)(_v\d+-earlier)?\.md$")
H1_RE = re.compile(r"^# .+$", re.MULTILINE)
EXEC_SUMMARY_RE = re.compile(r"^## I\. Executive Summary\s*$", re.MULTILINE | re.IGNORECASE)
CONCLUSION_RE = re.compile(r"^## V\. Conclusion\s*$", re.MULTILINE | re.IGNORECASE)
NEXT_H2_RE = re.compile(r"^## ", re.MULTILINE)
# A TL;DR label line plus the bullet list under it (one report nests it inside the summary)
TLDR_BLOCK_RE = re.compile(r"^\*\*TL;DR\*\*[ \t]*\n(?:[ \t]*\n)?(?:[ \t]*- .*\n)+\n?", re.MULTILINE)


def parse_year(token: str) -> int | None:
    """'50AD' -> 50, '1900' -> 1900, '200BC' -> None."""
    if token.endswith("BC"):
        return None
    return int(token.removesuffix("AD"))


def trim_report(text: str) -> str:
    h1 = H1_RE.search(text)
    exec_summary = EXEC_SUMMARY_RE.search(text)
    conclusion = CONCLUSION_RE.search(text)
    if not (h1 and exec_summary and conclusion):
        raise ValueError("missing H1, '## I. Executive Summary' or '## V. Conclusion'")

    after_conclusion = NEXT_H2_RE.search(text, conclusion.end())
    body_end = after_conclusion.start() if after_conclusion else len(text)
    body = TLDR_BLOCK_RE.sub("", text[exec_summary.start():body_end]).rstrip()
    body = re.sub(r"\n-{3,}\s*$", "", body).rstrip()  # trailing horizontal rule
    return f"{h1.group(0)}\n\n{body}\n"


def main() -> int:
    backend = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--src", type=Path, default=backend / "data/historical-ground-truth-reports/reports")
    parser.add_argument("--dest", type=Path, default=backend / "resources/ground_truth")
    parser.add_argument("--clean", action="store_true", help="delete existing *.md in dest first")
    args = parser.parse_args()

    if args.clean:
        for old in args.dest.glob("*.md"):
            old.unlink()

    written, skipped, failed = [], [], []
    for src in sorted(args.src.glob("*.md")):
        m = FILENAME_RE.match(src.name)
        if not m:
            failed.append((src.name, "unrecognised filename"))
            continue
        start, end = parse_year(m.group(1)), parse_year(m.group(2))
        if m.group(3) or start is None or end is None:
            skipped.append(src.name)
            continue
        try:
            trimmed = trim_report(src.read_text(encoding="utf-8"))
        except ValueError as e:
            failed.append((src.name, str(e)))
            continue
        out = args.dest / f"{start:04d}-{end:04d}.md"
        out.write_text(trimmed, encoding="utf-8")
        written.append(out.name)

    print(f"written: {len(written)}  skipped: {len(skipped)}  failed: {len(failed)}")
    for name in skipped:
        print(f"  skipped {name}")
    for name, reason in failed:
        print(f"  FAILED  {name}: {reason}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
