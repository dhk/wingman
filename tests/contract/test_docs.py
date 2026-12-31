"""Documentation links resolve, and the RFC index is current (#305).

Offline by construction: only relative links are checked, against files in
this checkout. External URLs are not fetched.
"""

from __future__ import annotations

import importlib.util
import re
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
_HEADING = re.compile(r"^#{1,6} (.+?)\s*#*\s*$")


def _rfc_index_module():
    spec = importlib.util.spec_from_file_location("rfc_index", ROOT / "scripts" / "rfc_index.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RFC_INDEX = _rfc_index_module()


def _prose_lines(path: Path) -> list[tuple[int, str]]:
    """Lines outside fenced code blocks, with their line numbers."""
    out, fenced = [], False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            out.append((number, line))
    return out


@cache
def _anchors(path: Path) -> frozenset[str]:
    """GitHub's heading anchors for a Markdown file, with -1, -2 for repeats,
    plus explicit <a name> / <a id> targets."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    for _, line in _prose_lines(path):
        match = _HEADING.match(line)
        if match:
            text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", match.group(1))
            slug = RFC_INDEX.github_slug(re.sub(r"[`*]", "", text))
            count = seen.get(slug, 0)
            seen[slug] = count + 1
            found.add(slug if count == 0 else f"{slug}-{count}")
        found.update(re.findall(r'<a (?:name|id)="([^"]+)"', line))
    return frozenset(found)


def _markdown_files() -> list[Path]:
    return sorted([*ROOT.glob("*.md"), *(ROOT / "docs").glob("**/*.md")])


def test_relative_links_and_anchors_resolve() -> None:
    problems = []
    for path in _markdown_files():
        for number, line in _prose_lines(path):
            for target in _LINK.findall(line):
                if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                    continue  # external: not fetched
                file_part, _, fragment = target.partition("#")
                dest = (path.parent / file_part).resolve() if file_part else path.resolve()
                where = f"{path.relative_to(ROOT)}:{number}"
                if not dest.exists():
                    problems.append(f"{where}: no such file {target}")
                elif fragment and dest.suffix == ".md" and fragment not in _anchors(dest):
                    problems.append(f"{where}: no such anchor {target}")
    assert problems == [], "\n".join(problems)


def test_the_rfc_index_is_current() -> None:
    ledger = (ROOT / "docs" / "RFC.md").read_text(encoding="utf-8")
    index = (ROOT / "docs" / "RFC-INDEX.md").read_text(encoding="utf-8")
    assert index == RFC_INDEX.render(ledger), (
        "docs/RFC-INDEX.md is stale: run `uv run python scripts/rfc_index.py`"
    )


def test_the_index_lists_every_rfc_heading_once() -> None:
    ledger = (ROOT / "docs" / "RFC.md").read_text(encoding="utf-8")
    headings = [line for line in ledger.splitlines() if line.startswith("## RFC-")]
    assert len(RFC_INDEX.entries(ledger)) == len(headings)
