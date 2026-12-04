"""Re-attach highlights of books that left the library to the file that now holds the same text."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

_WS = re.compile(r"\s+")
_FOLD = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "…": "..."})
MIN_LEN = 6


def _norm(text: object) -> str:
    return _WS.sub("", str(text or "").translate(_FOLD))


@dataclass(frozen=True)
class Target:
    file_id: str
    chapter: int
    title: str
    author: str


@dataclass
class Plan:
    old_id: str
    entry: dict[str, Any]
    target: Target | None
    reason: str          # "ok" | "no_match" | "ambiguous" | "author_mismatch" | "too_short"


Candidates = Callable[[str], Iterable[tuple[str, int]]]
ChapterInfo = Callable[[str, int], tuple[str, str, str] | None]     # (body, title, author)


def locate(text: str, candidates: Candidates, chapter_info: ChapterInfo) -> list[Target]:
    """Chapters whose body contains `text` (whitespace / quote style ignored)."""
    needle = _norm(text)
    lines = sorted((ln.strip() for ln in str(text).splitlines() if len(_norm(ln)) >= MIN_LEN), key=lambda ln: -len(_norm(ln)))
    if len(needle) < MIN_LEN or not lines:
        return []
    hits: dict[tuple[str, int], Target] = {}
    seen: set[tuple[str, int]] = set()
    for query in lines[:3]:
        for key in candidates(query):
            if key in seen:
                continue
            seen.add(key)
            info = chapter_info(*key)
            if info and needle in _norm(info[0]):
                hits[key] = Target(key[0], key[1], info[1], info[2])
    return list(hits.values())


def _pick(hits: list[Target], title: str, voted: set[str]) -> tuple[Target | None, str]:
    files = {t.file_id for t in hits}
    if not hits:
        return None, "no_match"
    if len(files) > 1:
        narrowed = [t for t in hits if t.file_id in voted] or [t for t in hits if _norm(t.title) == _norm(title)]
        files = {t.file_id for t in narrowed}
        hits = narrowed
    if len(files) != 1 or len(hits) != 1:
        return None, "ambiguous"
    return hits[0], "ok"


def plan_relink(orphans: dict[str, list[dict[str, Any]]], candidates: Candidates, chapter_info: ChapterInfo) -> list[Plan]:
    """One Plan per highlight of every orphan book; only reason == "ok" ones may be applied."""
    plans: list[Plan] = []
    for old_id, entries in orphans.items():
        found = [(e, locate(e.get("selected_text") or e.get("text") or "", candidates, chapter_info)) for e in entries]
        voted = {hits[0].file_id for _, hits in found if len({t.file_id for t in hits}) == 1}   # unique hits vote for the book
        for entry, hits in found:
            text = entry.get("selected_text") or entry.get("text") or ""
            if len(_norm(text)) < MIN_LEN:
                plans.append(Plan(old_id, entry, None, "too_short"))
                continue
            target, reason = _pick(hits, str(entry.get("bookTitle") or ""), voted)
            author = _norm(entry.get("bookAuthor"))
            if target and author and _norm(target.author) != author:
                target, reason = None, "author_mismatch"
            plans.append(Plan(old_id, entry, target, reason))
    return plans


def _moved(entry: dict[str, Any], target: Target, old_id: str) -> dict[str, Any]:
    moved = {k: v for k, v in entry.items() if k not in ("blockIndices", "start_offset", "end_offset")}
    moved.update(chapter=target.chapter, chapter_id=f"{target.file_id}::{target.chapter}", relinked_from=old_id)
    return moved


def apply_plans(plans: list[Plan], backup_dir: Path, push: Callable[[str, dict[str, Any]], bool] | None = None) -> dict[str, int]:
    """Move the "ok" highlights into their target overrides (originals backed up first); returns counts."""
    from core.overrides import annotation_data, override_path, save_override

    todo = [(p, p.target) for p in plans if p.reason == "ok" and p.target]
    ids = {p.old_id for p, _ in todo} | {t.file_id for _, t in todo}
    backup_dir.mkdir(parents=True, exist_ok=True)
    for file_id in ids:
        src = override_path(file_id)
        if src.exists():
            shutil.copy2(src, backup_dir / src.name)

    result = {"moved": 0, "already_there": 0, "push_failed": 0}
    by_target: dict[str, list[tuple[Plan, Target]]] = {}
    for p, t in todo:
        by_target.setdefault(t.file_id, []).append((p, t))
    for file_id, group in by_target.items():
        items = list(annotation_data(file_id)["highlights"])
        have_ids = {h.get("id") for h in items}
        have_text = {(str(h.get("chapter")), _norm(h.get("selected_text"))) for h in items}
        for p, t in group:
            new = _moved(p.entry, t, p.old_id)
            if new.get("id") in have_ids or (str(new["chapter"]), _norm(new.get("selected_text"))) in have_text:
                result["already_there"] += 1
                continue
            items.append(new)
            result["moved"] += 1
            if push and not push(file_id, new):
                result["push_failed"] += 1
        save_override(file_id, {"highlights": items})

    gone: dict[str, set[Any]] = {}
    for p, _ in todo:
        gone.setdefault(p.old_id, set()).add(p.entry.get("id"))
    for old_id, moved_ids in gone.items():
        remaining = [h for h in annotation_data(old_id)["highlights"] if h.get("id") not in moved_ids]
        save_override(old_id, {"highlights": remaining})
    return result


def library_lookups() -> tuple[Candidates, ChapterInfo, Callable[[], None]]:
    """The real search index: substring candidates, chapter bodies read from library.db (+ a close handle)."""
    from core.library_search import SEARCH_DB_PATH, search_library

    conn = sqlite3.connect(f"file:{SEARCH_DB_PATH}?mode=ro", uri=True, timeout=30)

    def candidates(query: str) -> Iterable[tuple[str, int]]:
        return [(r["bookId"], r["chapterIndex"]) for r in search_library(query, mode="body", limit=50)]

    def chapter_info(file_id: str, chapter: int) -> tuple[str, str, str] | None:
        row = conn.execute(
            "SELECT body, book_title, author FROM chapters WHERE file_id = ? AND chapter_index = ?", (file_id, chapter)
        ).fetchone()
        return (row[0] or "", row[1] or "", row[2] or "") if row else None

    return candidates, chapter_info, conn.close


def find_orphans(only_ids: set[str] | None = None) -> dict[str, list[dict[str, Any]]]:
    """{book id: highlights} for annotated books with no library folder (virtual thread books excluded)."""
    import os

    from core.overrides import all_annotations
    from core.settings import LIBRARY_DIR

    live = set(os.listdir(LIBRARY_DIR))
    return {
        book_id: list(data["highlights"])
        for book_id, data in all_annotations().items()
        if data["highlights"] and book_id not in live and not book_id.startswith("threads:")   # threads are virtual books
        and (not only_ids or book_id in only_ids)
    }


def backup_dir_now() -> Path:
    from core.settings import BACKUP_DIR

    return BACKUP_DIR / f"annotation_relink_{time.strftime('%Y%m%d_%H%M%S')}"


RETRY_S = 6 * 3600


def cloud_push(book_id: str, entry: dict[str, Any]) -> bool:
    import cloudflare_sync

    return bool(cloudflare_sync.push_annotation(book_id, "highlights", entry, wait=True))


def _state_path() -> Path:
    from core.settings import VAR_DIR

    return VAR_DIR / "annotation_relink_state.json"


def _load_state() -> dict[str, float]:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: float(v) for k, v in data.items()} if isinstance(data, dict) else {}


def relink_due(force: bool = False, log: Callable[[str], None] = print) -> dict[str, int]:
    """Relink the orphans not tried in the last RETRY_S (all of them with force); what stays unmatched is retried later."""
    now = time.time()
    state = _load_state()
    orphans = find_orphans()
    due = {i: h for i, h in orphans.items() if force or now - state.get(i, 0.0) >= RETRY_S}
    out = {"orphans": len(orphans), "tried": len(due), "moved": 0, "already_there": 0, "push_failed": 0}
    if due:
        candidates, chapter_info, close = library_lookups()
        try:
            plans = plan_relink(due, candidates, chapter_info)
        finally:
            close()
        if any(p.reason == "ok" for p in plans):
            out.update(apply_plans(plans, backup_dir_now(), push=cloud_push))
            log(f"[relink] highlights followed their text: {out['moved']} moved, {out['already_there']} already there")
        left = {p.old_id for p in plans if p.reason != "ok"}
        new_state = {i: now for i in left}
        try:
            _state_path().parent.mkdir(parents=True, exist_ok=True)
            _state_path().write_text(json.dumps(new_state), encoding="utf-8")
        except OSError as exc:
            log(f"[relink] could not save the retry state: {exc}")
    return out


def prune_orphans(backup_dir: Path) -> dict[str, int]:
    """Delete the annotations of every book that is still an orphan (override files backed up first)."""
    from core import annotation_lifecycle as lifecycle
    from core.overrides import override_path

    orphans = find_orphans()
    backup_dir.mkdir(parents=True, exist_ok=True)
    removed = 0
    for book_id in orphans:
        src = override_path(book_id)
        if src.exists():
            shutil.copy2(src, backup_dir / src.name)
        entries = lifecycle.drop(book_id)
        lifecycle.push_to_cloud(book_id, entries, deleted=True, wait=True)
        removed += len(entries)
    return {"books": len(orphans), "removed": removed}
