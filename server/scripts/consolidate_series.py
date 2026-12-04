"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: merges library entity dirs and moves old dirs to dirty/ (raw files untouched)
DRY_RUN_DEFAULT: yes (--apply requires --ids)
MANAGE_REGISTERED: yes — manage.py consolidate

Consolidate split series entries into single library entities.

A "split series" is when one logical work (same author + same base title) is
stored as multiple library/<id>/ entries — typically because the original files
were individual per-chapter .txt files imported separately.

There used to be a whole-library "scan everything and apply immediately"
mode (consolidate(apply=True, filter_series=..., filter_author=...)) with no
per-group human review step. It was removed (see DEVLOG dated log,
2026-07-28) after it silently merged one series down to 3 of its 182
chapters with no record of why — the review step (dry-run first, apply by
explicit entryIds second) exists specifically so a person confirms which
entries go into which canonical book before anything is moved to dirty/.
The reviewed path is what the Admin "병합 제안" UI and consolidate_by_ids()
already used; this script now only exposes that same path.

Usage:
  python scripts/consolidate_series.py                          # dry-run: list candidate groups + their entryIds
  python scripts/consolidate_series.py --series "build me up"   # dry-run, limited to one series key
  python scripts/consolidate_series.py --author "🍙"             # dry-run, limited to one author
  python scripts/consolidate_series.py --ids A,B,C              # dry-run merge preview for exactly these entries
  python scripts/consolidate_series.py --apply --ids A,B,C      # merge exactly these entries, move the rest to dirty/
"""

from __future__ import annotations

import argparse
import hashlib
import json
import functools
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import book_text  # noqa: E402
from core import book_meta_store  # noqa: E402
from core.settings import LIBRARY_DIR, ensure_dirs  # noqa: E402
from core.pipeline import normalize_title_for_pipeline  # noqa: E402
from core.merge import parse_existing_output
from core.merge_policy import is_no_merge
from core.cluster import deduplicate_chunks
from core.normalize import _strip_arc_and_chapter_noise, extract_episode_no, has_version_tag, strip_version_tag


def _load_meta(entry_dir: Path) -> dict:
    return book_meta_store.read(entry_dir.name) or {}


_TRAILING_EPISODE_RE = re.compile(
    r"\s*\d+\s*~\s*\d+\s*화?\s*$"       # "1~40화"  "1~40"
    r"|\s*\d+\s*~\s*\d+\s*편?\s*$"      # "1~40편"
    r"|\s*\d+\s*화\s*$"                  # "40화"
    r"|\s*\d+\s*편\s*$"                  # "1편" (joara)
    r"|\s*\d+\s*부\s*$"                  # "1부" volume
    r"|\s*\d+\s*$",                      # trailing number
    re.IGNORECASE,
)

@functools.lru_cache(maxsize=50000)
def _series_key_for_group(title: str) -> str:
    """Extract series-level grouping key, stripping arc-chapter suffixes.

    "창가자리 - 자각 (1) - 10 - 소설"  →  normalize("창가자리")
    "일반 제목 1~40화"               →  normalize("일반 제목")
    """
    return normalize_title_for_pipeline(_strip_arc_and_chapter_noise(strip_version_tag(title)))


def _clean_for_base(title: str) -> str:
    """Strip import noise and arc-chapter suffixes from a title."""
    t = _strip_arc_and_chapter_noise(title)
    t = _TRAILING_EPISODE_RE.sub("", t).strip()
    return t


def _series_base_title(entries_meta: list[dict]) -> str:
    """Derive a clean base title from a group of episode-numbered entries.

    We want to PRESERVE fandom prefixes like [원작판타지] and only strip
    trailing episode-range suffixes like '1~40화' and arc-chapter markers
    like ' - 자각 (1) - 10 - 소설'.
    """
    titles = []
    for m in entries_meta:
        t = (m.get("book") or {}).get("title") or ""
        if t:
            titles.append(t)
    if not titles:
        return ""
    cleaned = [_clean_for_base(t) for t in titles]
    cleaned = [t for t in cleaned if t]
    if not cleaned:
        return titles[0]
    return min(cleaned, key=len)


_ANTHOLOGY_KEYWORDS = re.compile(
    r"앤솔로지|앤쏠로지|anthology|옴니버스|합본|모음집|단편집|선집",
    re.IGNORECASE,
)


def _is_anthology_by_keyword(title: str) -> bool:
    """Literal anthology-keyword match on a SINGLE title string.

    Not to be confused with organize_helpers/structure.py::
    _is_anthology_structurally(items) -- that one takes a LIST of chapter
    items and structurally detects a file bundling multiple distinct
    stories (2+ base titles, at least one in a "Part" format). Different
    input, different question, no shared caller. Renamed apart 2026-09-07
    (was both `_is_anthology`).
    """
    return bool(_ANTHOLOGY_KEYWORDS.search(title or ""))


def _group_key_for(title: str, author: str, series_id: str) -> tuple[str, str]:
    """Group key for **platform-supplied series_id** (Postype/Joara/DCInside).

    Uses series_id as primary grouping signal -- trusted for official platforms. This is the
    one grouping policy behind the Merge tab's suggestions; the crawler no longer groups
    anything itself (core.cluster.cluster_series was deleted 2026-10-14).
    """
    series_key = f"series_id:{series_id}" if series_id else _series_key_for_group(title)
    # 앤솔로지 키워드가 제목에 있으면 작가 구분 없이 제목으로만 묶는다
    if _is_anthology_by_keyword(title):
        return ("__anthology__", series_key)
    return (author, series_key)


# A platform series_id is sometimes a fandom/collection-level container an
# author uses to bucket many unrelated one-shots together, not a per-work id
# (confirmed live: one author's Postype series_id held 48 entries spanning
# several unrelated works -- see devlogs/TODO.md, 먼 나라의 지도/SAMPLEWORK bug,
# 2026-08-19). Grouping purely by (author, series_id) then produces one
# noisy blob that either buries the real narrower series inside ~45 unrelated
# one-shots, or -- if ever dismissed once -- hides all of them behind a
# single ignored-suggestion hash. A real single-work series realistically
# tops out well under this threshold (a long serialized work still tends to
# stay one library entry per platform-side "part", not one per chapter);
# treat anything larger as a shared container and only then require members
# to also share a normalized title root before grouping them together.
_LARGE_SERIES_ID_GROUP_THRESHOLD = 8


def _split_oversized_series_id_group(
    author: str,
    series_key: str,
    members: list,
    title_of,
) -> dict[tuple[str, str], list]:
    """Re-cluster an oversized series_id-keyed group by title root.

    Shared by the CLI grouping path (_group_entries()) and the API
    suggestion path (core/merge_suggestions.py::build_consolidate_suggestions())
    so both stay in sync on this policy (Anti-Spaghetti Rule 3 -- do not let
    this drift into two separately-maintained thresholds/heuristics).

    `members` can be any list (Path dirs for the CLI path, book dicts for the
    API path) -- `title_of(member)` extracts the title text to cluster by.
    Non-series_id keys and small series_id groups pass through unchanged.
    Sub-clusters of size 1 (a lone unrelated one-shot with nothing to merge
    with) are dropped -- there's nothing to consolidate them into.
    """
    if not series_key.startswith("series_id:") or len(members) <= _LARGE_SERIES_ID_GROUP_THRESHOLD:
        return {(author, series_key): members}
    by_root: dict[str, list] = {}
    for member in members:
        root = _series_key_for_group(title_of(member)) or "?"
        by_root.setdefault(root, []).append(member)
    return {
        (author, f"{series_key}::{root}"): group
        for root, group in by_root.items()
        if len(group) >= 2
    }


def _unify_same_title_groups(groups: dict, title_of) -> dict:
    """Priority 1 of the merge suggestions: the SAME title (root) by the same author is the same work.

    Grouping used to start from the platform series id and only then look at titles, so a work that carries several
    ids showed up as several suggestions -- DCInside derives its id from text that differs per post (the samplegall
    translation "한 달에 한 번 도서관에 가는 이야기" was stored under five ids, 2026-10-21: four suggestions of
    87 / 83 / 5 / 12 files). The id stays a stored field and still groups (priority 2: books with different titles
    that share one platform series id, e.g. a side story); but when the title root is identical it decides first:
    series_id groups of the same author whose members all share ONE title root are joined, whatever the platform.
    A group whose members have several title roots (a container series, see _split_oversized_series_id_group) is not
    touched, and cross-author anthology groups are never involved. The group that keeps its key is the lowest one,
    so a suggestion's id (what "Ignore" remembers) does not move when a group grows. Shared by the API suggestion path
    and the CLI path (Rule 3); the id-less files of the work are attached right after by _absorb_idless_groups."""
    result = {key: list(members) for key, members in groups.items()}
    keys_by_work: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for key, members in result.items():
        author, series_key = key
        if author == "__anthology__" or not series_key.startswith("series_id:"):
            continue
        roots = {_series_key_for_group(title_of(member)) for member in members}
        if len(roots) == 1:
            keys_by_work.setdefault((author, next(iter(roots))), []).append(key)
    for keys in keys_by_work.values():
        if len(keys) < 2:
            continue
        target = min(keys)
        for key in keys:
            if key != target:
                result[target].extend(result.pop(key))
    return result


def _absorb_idless_groups(groups: dict, title_of) -> dict:
    """Join a series_id-less title-root group to the ONE platform series_id group of the same work.

    A work often has some episodes with a platform series_id (crawled from Postype) and others
    without (imported by hand), e.g. "X", "X 1" with series_id and "X 2".."X 5" without. Keyed
    separately they surface as two suggestions. An id-less group (key = title root) is absorbed
    when exactly ONE series_id group of the SAME author has a member with that title root. Zero or
    several candidates (two real series sharing a title) leave it untouched, and anthology groups
    (cross-author) are never involved. Shared by the API suggestion path and the CLI path (Rule 3).
    """
    result = {key: list(members) for key, members in groups.items()}
    sid_keys_by_author: dict[str, list[tuple[str, str]]] = {}
    for key in result:
        author, series_key = key
        if series_key.startswith("series_id:") and author != "__anthology__":
            sid_keys_by_author.setdefault(author, []).append(key)
    # Title roots of each series_id group, derived ONCE per member (not once per id-less group).
    roots_of: dict[tuple[str, str], set[str]] = {}

    def roots(sid_key: tuple[str, str]) -> set[str]:
        if sid_key not in roots_of:
            roots_of[sid_key] = {_series_key_for_group(title_of(member)) for member in result[sid_key]}
        return roots_of[sid_key]

    for key in list(result):
        author, series_key = key
        if series_key.startswith("series_id:") or author == "__anthology__":
            continue
        candidates = [sid_key for sid_key in sid_keys_by_author.get(author, []) if series_key in roots(sid_key)]
        if len(candidates) == 1:
            result[candidates[0]].extend(result.pop(key))
            roots_of.pop(candidates[0], None)       # its member set changed
    return result


def _merge_version_siblings(groups: dict, title_of) -> dict:
    """Join platform series_id groups that are two EDITIONS of one work.

    "지금 바로 출발" exists as two Postype series of the same author: one for the book edition (titles with
    "(Book ver.)") and one for the original (titles with "(Original ver.)"). Grouping per series_id made two
    suggestions. Two series_id groups of the SAME author are joined when BOTH carry at least one edition-tagged
    title and share a title root. A tagged group next to an untagged one, or no tags at all, stays separate
    (two real series that merely share a title). Anthology groups (cross-author) are never involved. Shared by the
    API suggestion path and the CLI path (Rule 3)."""
    result = {key: list(members) for key, members in groups.items()}
    by_author: dict[str, list[tuple[str, str]]] = {}
    for key in result:
        author, series_key = key
        if series_key.startswith("series_id:") and author != "__anthology__":
            by_author.setdefault(author, []).append(key)
    for keys in by_author.values():
        tagged_roots = {
            key: {_series_key_for_group(title_of(m)) for m in result[key] if has_version_tag(title_of(m))}
            for key in keys
        }
        candidates = [k for k in keys if tagged_roots[k]]
        parent = {k: k for k in candidates}

        def find(k):
            while parent[k] != k:
                parent[k] = parent[parent[k]]
                k = parent[k]
            return k

        for i, a in enumerate(candidates):
            for b in candidates[i + 1:]:
                if tagged_roots[a] & tagged_roots[b]:
                    parent[find(a)] = find(b)
        clusters: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for k in candidates:
            clusters.setdefault(find(k), []).append(k)
        for members in clusters.values():
            if len(members) < 2:
                continue
            keep = max(members, key=lambda k: (len(result[k]), k))
            for other in members:
                if other != keep:
                    result[keep].extend(result.pop(other))
    return result


def _group_entries_from_index() -> dict[tuple[str, str], list[Path]] | None:
    """Fast path: build groups from the cached library/index.json instead of
    scanning every library/ dir and parsing its metadata.json individually
    (measured 16.2s for ~1250 entries — see DEVLOG [Perf P1]).

    Returns None when the index is empty/unbuilt so callers fall back to
    _group_entries_from_disk() (e.g. a bare CLI checkout with no server-built
    index.json yet).
    """
    from core.library_index import load_library_index

    items = load_library_index()
    if not items:
        return None

    groups: dict[tuple[str, str], list[Path]] = {}
    _ENTRY_TITLES.clear()
    for item in items:
        file_id = str(item.get("file_id") or item.get("id") or "").strip()
        if not file_id:
            continue
        d = LIBRARY_DIR / file_id
        if not book_text.exists(d / "output.txt"):
            continue
        # 수동 split된 항목 — 병합 금지
        if is_no_merge(d):
            continue
        title = str(item.get("title") or file_id)
        author = str(item.get("author") or "").strip()
        series_id = str(item.get("series_id") or "").strip()
        # 작가 미상 항목은 병합 제외 — Unknown 끼리 묶이면 전혀 다른 작품이 합쳐짐
        if not author or author.lower() in ("unknown", "알 수 없음"):
            continue
        groups.setdefault(_group_key_for(title, author, series_id), []).append(d)
        _ENTRY_TITLES[d] = title
    return groups


def _group_entries_from_disk() -> dict[tuple[str, str], list[Path]]:
    groups: dict[tuple[str, str], list[Path]] = {}
    if not LIBRARY_DIR.exists():
        return groups
    for d in sorted(LIBRARY_DIR.iterdir()):
        if not d.is_dir():
            continue
        if not book_text.exists(d / "output.txt"):
            continue
        # 수동 split된 항목 — 병합 금지
        if is_no_merge(d):
            continue
        meta = _load_meta(d)
        book = meta.get("book") or {}
        title = book.get("title") or d.name
        author = (book.get("author") or "").strip()
        series_id = str(book.get("series_id") or meta.get("series_id") or "").strip()
        # 작가 미상 항목은 병합 제외 — Unknown 끼리 묶이면 전혀 다른 작품이 합쳐짐
        if not author or author.lower() in ("unknown", "알 수 없음"):
            continue
        groups.setdefault(_group_key_for(title, author, series_id), []).append(d)
    return groups


# Titles the index fast path already knows (dir -> title), so grouping steps that need a title per member
# (_absorb_idless_groups, _merge_version_siblings) never open ~3,900 metadata.json files.
_ENTRY_TITLES: dict[Path, str] = {}


def _title_of_entry_dir(d: Path) -> str:
    known = _ENTRY_TITLES.get(d)
    if known is not None:
        return known
    book = _load_meta(d).get("book") or {}
    return str(book.get("title") or d.name)


def _group_entries() -> dict[tuple[str, str], list[Path]]:
    groups = _group_entries_from_index()
    if groups is None:
        groups = _group_entries_from_disk()
    groups = _absorb_idless_groups(_unify_same_title_groups(_merge_version_siblings(groups, _title_of_entry_dir), _title_of_entry_dir), _title_of_entry_dir)
    result: dict[tuple[str, str], list[Path]] = {}
    for (author, series_key), members in groups.items():
        result.update(_split_oversized_series_id_group(author, series_key, members, _title_of_entry_dir))
    return result


def _pick_canonical(entries: list[Path]) -> Path:
    """Pick the best canonical entry: prefer the one with the most chapters."""
    def _score(p: Path) -> int:
        meta = _load_meta(p)
        return len((meta.get("chapters") or []))
    return max(entries, key=_score)


def _plan_item_id(author: str, series_key: str) -> str:
    key = f"{author}\0{series_key}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def build_consolidation_plan(
    *,
    filter_series: str | None = None,
    filter_author: str | None = None,
) -> dict:
    """Return a structured dry-run plan for Admin preview/apply UI.

    This intentionally does not parse CLI output. The UI should consume this
    stable JSON shape while the existing CLI keeps its human-readable dry-run.
    """
    ensure_dirs()
    groups = _group_entries()
    items: list[dict] = []

    for (author, series_key), entries in sorted(groups.items()):
        if len(entries) < 2:
            continue
        if filter_series and series_key != filter_series.lower():
            continue
        if filter_author and author not in (filter_author, "__anthology__"):
            continue

        warnings: list[str] = []
        all_items: list[dict] = []
        for entry_dir in entries:
            parsed = parse_existing_output(entry_dir / "output.txt")
            if not parsed:
                warnings.append(f"no parseable items in {entry_dir.name}/output.txt")
            all_items.extend(parsed)

        before_count = len(all_items)
        deduped = deduplicate_chunks(all_items) if all_items else []
        removed = before_count - len(deduped)
        canonical = _pick_canonical(entries)
        others = [e for e in entries if e != canonical]
        base_title = _series_base_title([_load_meta(e) for e in entries])
        chapter_titles = [
            str(it.get("title") or "").strip()
            for it in sorted(deduped, key=lambda it: extract_episode_no(it.get("title") or ""))
        ]

        items.append({
            "itemId": _plan_item_id(author, series_key),
            "targetId": canonical.name,
            "title": base_title or series_key,
            "summary": f"{len(entries)} entries -> {canonical.name} ({len(deduped)} chapters)",
            "before": {
                "entryIds": [e.name for e in entries],
                "chapterCount": before_count,
            },
            "after": {
                "canonicalId": canonical.name,
                "movedToDirty": [e.name for e in others],
                "chapterCount": len(deduped),
                "dedupedChapters": removed,
                "sampleChapters": chapter_titles[:5],
            },
            "actions": [
                f"write merged output to library/{canonical.name}/output.txt",
                f"move {len(others)} non-canonical entries and raws to dirty/",
                "record absorbed UUID mappings when available",
            ],
            "warnings": warnings,
            "applyArgs": {
                "author": author,
                "seriesKey": series_key,
            },
            "status": "pending",
        })

    return {
        "planId": hashlib.sha1(json.dumps(
            [(it["itemId"], it["targetId"], it["before"]["entryIds"]) for it in items],
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")).hexdigest()[:16],
        "opId": "consolidate",
        "title": "Consolidate split series",
        "summary": f"{len(items)} merge group(s) found",
        "risk": "high",
        "items": items,
    }


def consolidate_by_ids(
    file_ids: list[str], *, apply: bool = True, title_override: str | None = None,
) -> dict:
    """Register a confirmed merge suggestion into core.series_registry
    instead of physically merging library files (devlogs/TODO.md "Retire
    physical series merging" sub-item 5 -- user decision 2026-09-04: no new
    consolidated.flag entries should ever be created again; every entry
    stays its own independent library/raw file, grouped only by a
    series_registry record. Old name/signature/return-shape kept
    unchanged on purpose so its 3 existing callers (api/series.py's
    POST /api/series/consolidate-group, api/run.py, manage.py's
    `consolidate --apply`) needed zero changes -- only what happens
    inside changed. This is now the ONLY thing this function does; the
    old physical-merge implementation (parse/dedup/rewrite output.txt,
    retire absorbed entries to dirty/, identity/output_files/index
    bookkeeping) was deleted outright, not deprecated in place --
    no consolidated.flag entry is left to un-merge.

    Returns {'merged': int, 'already_done': bool, 'index_cleanup_failed': bool,
    'partial_failure': bool, 'warnings': list[str]}. 'merged' now means
    "1 if a series was registered, 0 if skipped" (no longer a chapter/file
    count -- there's nothing left to count once nothing gets rewritten).
    already_done/index_cleanup_failed are kept only for return-shape
    compatibility with the old already-in-dirty/ case, which can no
    longer happen going forward (nothing moves to dirty/ here anymore) --
    always False/False now, never removed the fields because callers
    still read them.

    title_override: optional user-chosen series title -- overrides the
    auto-derived title used when registering each entry.
    """
    import core.series_registry as sr

    # LIBRARY_DIR read via the module-level name (imported at file top),
    # not a fresh local re-import -- a local `from core.settings import
    # LIBRARY_DIR as _LIB` here would silently bypass a caller/test that
    # monkeypatches this module's own LIBRARY_DIR attribute (found while
    # rewriting this function's own test suite, 2026-09-04 -- the old
    # tests never caught this since they called _consolidate_entries()
    # directly, never consolidate_by_ids() itself).
    entries = [fid for fid in file_ids if book_text.exists(LIBRARY_DIR / fid / "output.txt")]
    if len(entries) < 2:
        # Fewer than 2 still-existing entries -- most commonly a group that
        # was already handled (by an old physical merge, pre-migration, or
        # by this same registration path running twice). Clean up any
        # stale index rows so the group stops resurfacing as a merge
        # suggestion. Failure is surfaced via index_cleanup_failed rather
        # than swallowed (devlogs/TODO.md, 2026-08-19 addendum -- kept
        # unchanged by this rewrite, still relevant either way).
        index_cleanup_failed = False
        try:
            from core.library_index import batch_update_index_items
            batch_update_index_items(remove_ids=file_ids)
        except Exception as _idx_exc:
            index_cleanup_failed = True
            print(f"  WARN already-done index cleanup failed: {_idx_exc}")
        return {"merged": 0, "already_done": True, "index_cleanup_failed": index_cleanup_failed}

    if not apply:
        print(f"\n[DRY-RUN] would register {len(entries)} entries as one series (no files touched):")
        for fid in entries:
            print(f"  - {fid}")
        return {"merged": 1, "already_done": False, "partial_failure": False, "warnings": [], "refresh_ids": []}

    series_id = sr.find_or_create_synthetic_series_id(entries)
    existing = sr.get_series(series_id) or {}
    override = str(title_override or "").strip()
    # Reading every member's metadata.json (~40 ms each on this disk) only to derive a title/author is wasted
    # when the series already has them (adding 1 file to a 60-member series took 4.4 s). An empty value leaves
    # the series' own title/author untouched; an explicit title the user typed always wins.
    if override:
        title = override
    elif existing.get("title"):
        title = ""
    else:
        title = _series_base_title([_load_meta(LIBRARY_DIR / fid) for fid in entries])
    author = "" if existing.get("author") else _first_author(entries)
    sr.register_entries(series_id=series_id, title=title, author=author, platform="", file_ids=entries)
    # One series per file: a member that also sits in another series (a Postype copy in its platform series) is moved out.
    from core.series_group import claim_files
    taken_from: list[str] = []
    claim_files(series_id, entries, touched=taken_from)
    print(f"[REGISTERED] series {series_id!r} ({title or existing.get('title')!r}, {len(entries)} members): {', '.join(entries)}")

    # refresh_ids: members left behind in the series the files were taken from (their index rows are stale now).
    return {"merged": 1, "already_done": False, "partial_failure": False, "warnings": [],
            "refresh_ids": list(dict.fromkeys(taken_from))}


def _first_author(entries: list[str]) -> str:
    """Author of the first member that has one; metadata is read lazily and stops at the first hit."""
    for fid in entries:
        author = str((_load_meta(LIBRARY_DIR / fid).get("book") or {}).get("author") or "").strip()
        if author:
            return author
    return ""


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(
        description="Consolidate split series into single library entries "
                     "(preview-then-apply only — see DEVLOG [Bug] 2026-07-28: the "
                     "old whole-library auto-scan-and-apply mode was removed "
                     "because it merged without any human review step)"
    )
    parser.add_argument("--apply", action="store_true", help="perform changes; requires --ids")
    parser.add_argument("--series", help="preview only: limit candidate scan to this series key (normalized, lowercase)")
    parser.add_argument("--author", help="preview only: limit candidate scan to this author")
    parser.add_argument("--ids", default="", help="comma-separated file_ids: merge exactly these entries (required with --apply)")
    args = parser.parse_args()

    ids = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else []

    if args.apply:
        if not ids:
            print("[FAIL] --apply requires --ids (explicit file_id list).")
            print("Run without --apply first to see candidate groups and their entryIds, then re-run with --apply --ids <comma-separated entryIds>.")
            return
        result = consolidate_by_ids(ids, apply=True)
        suffix = " (already merged)" if result.get("already_done") else ""
        print(f"\n[APPLIED] merged {result.get('merged', 0)} series{suffix}")
        return

    if ids:
        result = consolidate_by_ids(ids, apply=False)
        print(f"\n[DRY-RUN] merged {result.get('merged', 0)} series")
        return

    plan = build_consolidation_plan(filter_series=args.series, filter_author=args.author)
    for item in plan.get("items") or []:
        entry_ids = ",".join(item["before"]["entryIds"])
        print(f"\n[CANDIDATE] {item['title']!r}  ({item['summary']})")
        print(f"  entryIds: {entry_ids}")
    print(f"\n[DRY-RUN] {len(plan.get('items') or [])} series candidates")
    print("Re-run with --apply --ids <entryIds from a candidate above> to merge that group.")


if __name__ == "__main__":
    main()
