"""
SCRIPT_CLASS: report
DESTRUCTIVE: no (read-only; prints a report, exits 0 regardless of findings)
DRY_RUN_DEFAULT: n/a
MANAGE_REGISTERED: no (run directly, or via `npm run lint:citations`)

Advisory-only (always exits 0, never fails CI, same style as
lint:size:ts/lint:size:py -- see .claude/CLAUDE.md Anti-Spaghetti rule 1).

A comment/docstring that justifies a regex or branch with "see
data/library/<id>/output.txt" cites GENERATED output as evidence --
data/library/ (and data/dirty/, data/var/) are regenerated/cleaned up in
the ordinary course of this project's own recovery flows, so a later
recrawl or data-quality fix can silently erase exactly the file a past
session pointed to. data/raw/ is NOT scanned: raw is the source of truth
and is never deleted in ordinary recovery (.claude/CLAUDE.md), so a raw
citation does not go stale the same way.

Found 2026-09-25 by a repo-wide sweep (devlogs/TODO.md): 5 of 6 such
citations were already dead by the time anyone checked, and one dead
citation was the SOLE justification `postype_parsing.py::
strip_char_count_footer()` gave for a regex choice, with no inline test
copy of the evidence. This script turns that one-off manual sweep into a
repeatable check: scan every git-tracked *.py/*.js/*.ts/*.tsx file for a
citation shaped like `(data/)?library/<entry_id>` (and the data/dirty/,
data/var/ equivalents), resolve each against this repo's real data/ tree,
and print one line per citation whose path no longer exists.

Deliberately does NOT verify file *contents* match the prose claim next to
the citation -- that would need the claim itself parsed out of free text,
which isn't worth it. Path-exists catches the most common failure (the
entry/file was deleted or regenerated); the convention this script's own
TODO entry recommends (inline the cited sample into a test in the same
commit) covers the rest.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SERVER_ROOT = REPO_ROOT / "server"
sys.path.insert(0, str(SERVER_ROOT))

from core.settings import DIRTY_DIR, LIBRARY_DIR, VAR_DIR  # noqa: E402

SCAN_EXTENSIONS = {".py", ".js", ".ts", ".tsx"}

# One (kind, base_dir, pattern) per generated tree, re-resolved from this
# module's own LIBRARY_DIR/DIRTY_DIR/VAR_DIR names each call (not frozen at
# import time) so tests can monkeypatch them.
#
# `library/` needed two rounds of tightening against real data (first pass
# against this repo's own tracked files found 209 "dead" hits, nearly all
# false positives -- see devlogs/DEVLOG-2026-10.md):
#   1. The id segment must contain a digit. A real file_id always has one
#      (a numeric post id or a hex hash) -- bare English words picked up by
#      a loose `library/<word>` match (SPA route literals like
#      `"/library/book"`, a docstring's `library/index.json` chopped at the
#      extension, `data/library/raw`, `.../novel`, `.../series`) never do.
#      Also doubles as the placeholder guard: a Python f-string ("{file_id}")
#      or prose placeholder ("<id>") has a brace/angle-bracket right where a
#      real citation would have its first id character, so neither matches.
#   2. Bare `library/` (no `data/` prefix -- several real citations in this
#      repo omit it) must NOT be immediately preceded by `/` or a word
#      char, which is what excludes a URL route literal like `"/library/book"`
#      while still matching `# library/postype_.../output.txt` (preceded by
#      a space) and `data/library/...` (matched by its own alternative).
_LIBRARY_RE = re.compile(r"(?:data/library/|(?<![\w/])library/)([A-Za-z0-9_]*\d[A-Za-z0-9_]*)")
_DIRTY_RE = re.compile(r"data/dirty/([A-Za-z0-9_.\-]+)")
_VAR_RE = re.compile(r"data/var/([A-Za-z0-9_.\-]+)")


def _citation_patterns() -> list[tuple[str, Path, re.Pattern]]:
    return [
        ("library", LIBRARY_DIR, _LIBRARY_RE),
        ("dirty", DIRTY_DIR, _DIRTY_RE),
        ("var", VAR_DIR, _VAR_RE),
    ]


def tracked_source_files() -> list[Path]:
    """git-tracked files under SCAN_EXTENSIONS, repo-wide -- lets .gitignore
    (node_modules, web/ build output, data/ itself) do the exclusion
    instead of a second hand-maintained ignore list."""
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    ).stdout
    return [
        REPO_ROOT / line
        for line in out.splitlines()
        if Path(line).suffix in SCAN_EXTENSIONS
    ]


def find_dead_citations(paths: list[Path]) -> list[tuple[str, int, str, str]]:
    """Returns (relative_file, line_no, kind, cited_entry) for every
    citation whose resolved path does not exist on disk."""
    dead = []
    patterns = _citation_patterns()
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        try:
            rel = path.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            rel = str(path)  # test fixtures outside REPO_ROOT
        for lineno, line in enumerate(text.splitlines(), start=1):
            for kind, base_dir, pattern in patterns:
                for m in pattern.finditer(line):
                    entry = m.group(1)
                    if not (base_dir / entry).exists():
                        dead.append((rel, lineno, kind, entry))
    return dead


def main() -> int:
    paths = tracked_source_files()
    dead = find_dead_citations(paths)
    if not dead:
        print(f"OK: every scanned data/{{library,dirty,var}} citation in {len(paths)} tracked file(s) still resolves.")
        return 0
    print(f"{len(dead)} citation(s) point at generated paths that no longer exist "
          f"(data/library, data/dirty, data/var are regenerated -- see this script's own docstring):")
    for rel, lineno, kind, entry in dead:
        print(f"  {rel}:{lineno}: data/{kind}/{entry} -- not found")
    return 0  # advisory only -- never fails CI


if __name__ == "__main__":
    raise SystemExit(main())
