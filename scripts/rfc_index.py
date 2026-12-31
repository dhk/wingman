"""Generate docs/RFC-INDEX.md from the headings of docs/RFC.md (#305).

The ledger stays one file so every existing link and anchor keeps working;
this index is the searchable table of decisions. Run it after adding an RFC:

    uv run python scripts/rfc_index.py

tests/contract/test_docs.py fails when the index is out of date.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / "docs" / "RFC.md"
INDEX = ROOT / "docs" / "RFC-INDEX.md"

_HEADING = re.compile(r"^## (RFC-\d+[a-z]?(?: / RFC-\d+[a-z]?)?):? (.+)$")
_STATUS = re.compile(r"\s+[—-]+\s+(Durable decision|Proposed|Superseded)\s*$")


def github_slug(heading: str) -> str:
    """GitHub's anchor for a Markdown heading: lowercase, punctuation dropped,
    each space a hyphen (so " — " becomes "--")."""
    slug = heading.strip().lower()
    slug = re.sub(r"[^\w\- ]", "", slug)
    return slug.replace(" ", "-")


def entries(ledger: str) -> list[tuple[str, str, str, str]]:
    """(number, title, status, anchor) for every RFC heading, in ledger order."""
    out = []
    for line in ledger.splitlines():
        match = _HEADING.match(line)
        if not match:
            continue
        number, rest = match.groups()
        status_match = _STATUS.search(rest)
        status = status_match.group(1) if status_match else ""
        title = _STATUS.sub("", rest).strip()
        out.append((number, title, status, github_slug(line[3:])))
    return out


def render(ledger: str) -> str:
    rows = entries(ledger)
    lines = [
        "# RFC index",
        "",
        "Generated from [`RFC.md`](RFC.md) by `scripts/rfc_index.py`; don't edit by hand.",
        f"{len(rows)} entries, in ledger order. Each number links to the entry's",
        "anchor in the ledger, so existing links into `RFC.md` keep working.",
        "",
        "Splitting the ledger into one file per decision (`docs/rfcs/`) is a",
        "possible later step. It would need a redirect stub per anchor, because",
        "code, tests and other documents link to `RFC.md#rfc-...` anchors.",
        "",
        "| RFC | Decision | Status |",
        "|---|---|---|",
    ]
    for number, title, status, anchor in rows:
        safe = title.replace("|", "\\|")
        lines.append(f"| [{number}](RFC.md#{anchor}) | {safe} | {status} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    INDEX.write_text(render(LEDGER.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"wrote {INDEX.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
