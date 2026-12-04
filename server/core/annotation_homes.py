"""Where a highlight lives: ONE home, the book it was made in (user directive 2026-11-18).

A highlight is stored in the override file of the book its `chapter_id` ("<book id>::<chapter>") names. The retired physical
merge stored highlights under the merged canonical's id and kept each chapter's own chapter_id; nothing moved them back, so
150 of 1,173 highlights sat in a book they do not belong to and "Open in reader" opened the wrong book.

* route_highlight(): every write (API POST, cloud pull) asks where the entry belongs. A chapter_id that names a LIVE book wins
  (a phone re-uploading an old misfiled copy lands in the right book); one that names a book that is gone, or none, is claimed
  by the book the entry was written for.
* plan_homes() / apply_home_plans(): the audit of what is already stored. move = the quote is in the named book's text;
  rekey = the quote is in the file that holds it (the named book is gone / lacks it); leave = the quote is nowhere (reported).
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

MIN_LEN = 4
_FOLD = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "…": "..."})
ChaptersOf = Callable[[str], list[tuple[int, str]]]      # book id -> [(chapter index, normalized body)]
Push = Callable[[str, dict[str, Any]], bool]


def _norm(text: object) -> str:
    return re.sub(r"\s+", "", str(text or "").translate(_FOLD))


def _canon(text: object) -> str:
    """Same canon as design/data/highlightQuoteMatch.ts: no whitespace, no * markers."""
    return re.sub(r"[*\s]+", "", str(text or ""))


def book_of(entry: dict[str, Any]) -> str:
    return str(entry.get("chapter_id") or "").split("::")[0].strip()


def chapter_of(entry: dict[str, Any]) -> int:
    try:
        return int(entry.get("chapter") or 0)
    except (TypeError, ValueError):
        return 0


def named_chapter(entry: dict[str, Any]) -> int:
    """The chapter part of chapter_id ("book::3" -> 3), else the stored chapter."""
    tail = str(entry.get("chapter_id") or "").partition("::")[2]
    return int(tail) if tail.isdigit() else chapter_of(entry)


def same_book(a: str, b: str) -> bool:
    from core.overrides import safe_file_id

    return safe_file_id(a) == safe_file_id(b)


def is_live(book_id: str) -> bool:
    from core.settings import LIBRARY_DIR

    return bool(book_id) and (LIBRARY_DIR / book_id).is_dir()


def route_highlight(owner_id: str, entry: dict[str, Any], live: Callable[[str], bool] = is_live) -> tuple[str, dict[str, Any]]:
    """(home book id, entry) for a highlight written for `owner_id`."""
    named = book_of(entry)
    if named and same_book(named, owner_id):
        return owner_id, entry
    if named and live(named):
        return named, entry
    return owner_id, {**entry, "chapter_id": f"{owner_id}::{chapter_of(entry)}"}


@dataclass
class HomePlan:
    owner: str
    entry: dict[str, Any]
    action: str            # "move" | "rekey" | "drop" (a copy of one that is already at its home) | "leave"
    book: str = ""
    chapter: int = 0
    reason: str = ""


def _same_content(copy: dict[str, Any], home: dict[str, Any]) -> bool:
    """The copy adds nothing the home entry lacks: same text / image / colour, and no note of its own (or the same note)."""
    same = all((copy.get(k) or "") == (home.get(k) or "") for k in ("selected_text", "text", "imageUrl", "color"))
    note = str(copy.get("note") or "").strip()
    return same and (not note or note == str(home.get("note") or "").strip())


def plan_homes(by_owner: dict[str, list[dict[str, Any]]], chapters_of: ChaptersOf, live: Callable[[str], bool] = is_live) -> list[HomePlan]:
    """One plan per highlight whose chapter_id names another book than the one that holds it."""
    plans: list[HomePlan] = []
    at_home = {str(h.get("id")): (o, h) for o, hs in by_owner.items() for h in hs if book_of(h) and same_book(book_of(h), o)}
    for owner, entries in by_owner.items():
        for entry in entries:
            named = book_of(entry)
            if not named or same_book(named, owner):
                continue
            twin = at_home.get(str(entry.get("id")))
            if twin and twin[0] != owner and _same_content(entry, twin[1]):
                plans.append(HomePlan(owner, entry, "drop", twin[0], chapter_of(twin[1]), "the same highlight is already stored at its home"))
                continue
            quote = _norm(entry.get("selected_text") or entry.get("text"))
            if len(quote) < MIN_LEN:
                plans.append(HomePlan(owner, entry, "leave", reason="image or too short to verify"))
                continue
            wanted = named_chapter(entry)
            for book, action, why in ((named, "move", "quote found in the named book"), (owner, "rekey", "quote found in the book that holds it")):
                if action == "move" and not live(book):
                    continue
                hits = [ci for ci, body in chapters_of(book) if quote in body]
                if hits:
                    plans.append(HomePlan(owner, entry, action, book, wanted if wanted in hits else hits[0], why))
                    break
            else:
                plans.append(HomePlan(owner, entry, "leave", reason="quote not found in the named book or in its holder"))
    return plans


def library_chapters() -> tuple[ChaptersOf, Callable[[], None]]:
    """Chapter bodies from the search database (read-only) + a close handle."""
    from core.library_search import SEARCH_DB_PATH

    conn = sqlite3.connect(f"file:{SEARCH_DB_PATH}?mode=ro", uri=True, timeout=30)
    cache: dict[str, list[tuple[int, str]]] = {}

    def chapters_of(book_id: str) -> list[tuple[int, str]]:
        if book_id not in cache:
            cache[book_id] = [(int(r[0]), _norm(r[1])) for r in conn.execute(
                "SELECT chapter_index, body FROM chapters WHERE file_id = ? ORDER BY chapter_index", (book_id,))]
        return cache[book_id]

    return chapters_of, conn.close


def _flat(block: Any) -> str:
    if isinstance(block, str):
        return block
    if not isinstance(block, dict):
        return ""
    inlines = block.get("inlines")
    text = "".join(x if isinstance(x, str) else str(x.get("text", x.get("url", ""))) for x in inlines) if isinstance(inlines, list) else str(block.get("text", ""))
    for key in ("blocks", "replies"):
        for kid in block.get(key) or []:
            text += " " + _flat(kid)
    return text


def block_texts(book_id: str) -> list[str]:
    """Canon text of every top-level block of the book's raw (the reader's block list); [] when there is none."""
    from core.settings import RAW_DIR

    try:
        lines = (RAW_DIR / f"{book_id}.txt").read_text(encoding="utf-8").split("\n")
        line = next(ln for ln in lines if ln.startswith("body_blocks: "))
        return [_canon(_flat(b)) for b in json.loads(json.loads(line[len("body_blocks: "):]))]
    except (OSError, StopIteration, ValueError):
        return []


def _holds(texts: list[str], parts: list[str], indices: list[float]) -> bool:
    if not indices or not parts:
        return False
    if len(indices) == len(parts):
        return all(0 <= int(ix) < len(texts) and parts[k] in texts[int(ix)] for k, ix in enumerate(indices))
    return 0 <= int(indices[0]) < len(texts) and all(p in texts[int(indices[0])] for p in parts)


def moved_indices(texts: list[str], quote: str, indices: list[float]) -> list[float] | None:
    """Python twin of highlightQuoteMatch.ts movedIndices: the saved indices shifted by one distance to where the quote is now;
    None when it is not found or only some lines would hold."""
    parts = [_canon(p) for p in re.split(r"\n+", quote) if _canon(p)]
    if not parts or not indices:
        return None
    base = int(indices[0])
    best: list[float] | None = None
    best_distance = 10 ** 9
    for i, text in enumerate(texts):
        if parts[0] not in text:
            continue
        moved = [round(ix + i - base, 3) for ix in indices]
        if abs(i - base) < best_distance and _holds(texts, parts, moved):
            best, best_distance = moved, abs(i - base)
    return best


def _positions(texts: list[str], entry: dict[str, Any], saved: list[float] | None) -> list[float] | None:
    """The entry's old positions moved to where its quote is in `texts` (None: no old positions or not found)."""
    quote = str(entry.get("selected_text") or entry.get("text") or "")
    return moved_indices(texts, quote, saved) if saved else None


def _restore_positions(book: str, ids: set[str], saved: dict[str, list[float] | None], rekey: dict[str, int]) -> list[dict[str, Any]]:
    """In `book`'s override: the entries in `ids` get their positions re-found (relink and a new chapter_id drop the old ones);
    `rekey` = {id: chapter} also re-keys them to this book. Saved, and returned for the cloud push."""
    from core.overrides import annotation_data, save_override

    items = annotation_data(book)["highlights"]
    texts = block_texts(book)
    touched: list[dict[str, Any]] = []
    for h in items:
        hid = str(h.get("id"))
        if hid not in ids:
            continue
        if hid in rekey:
            h["chapter"], h["chapter_id"] = rekey[hid], f"{book}::{rekey[hid]}"
        h.pop("blockIndices", None)
        found = _positions(texts, h, saved.get(hid))
        if found:
            h["blockIndices"] = found
        touched.append(h)
    save_override(book, {"highlights": items})
    return touched


def apply_home_plans(plans: Iterable[HomePlan], backup_dir: Path, push: Push | None = None, push_delete: Push | None = None) -> dict[str, int]:
    """Carry out the move / rekey plans (originals backed up first). Cloud: the entry is upserted where it now lives and a move
    leaves a delete tombstone at the old place. Counts come back; "leave" plans are never touched."""
    from core import annotation_relink as relink
    from core.overrides import annotation_data, override_path, save_override

    todo =[p for p in plans if p.action in ("move", "rekey", "drop")]
    backup_dir.mkdir(parents=True, exist_ok=True)
    for book in {p.owner for p in todo} | {p.book for p in todo if p.action == "move"}:
        if override_path(book).exists():
            shutil.copy2(override_path(book), backup_dir / override_path(book).name)

    saved = {str(p.entry.get("id")): _indices(p.entry) for p in todo}
    moves = [p for p in todo if p.action == "move"]
    done = relink.apply_plans([relink.Plan(p.owner, p.entry, relink.Target(p.book, p.chapter, "", ""), "ok") for p in moves], backup_dir)
    result = {"moved": done["moved"], "rekeyed": 0, "already_there": done["already_there"], "push_failed": 0}

    touched: list[tuple[str, dict[str, Any]]] = []
    for book in {p.book for p in moves}:
        ids = {str(p.entry.get("id")) for p in moves if p.book == book}
        touched += [(book, h) for h in _restore_positions(book, ids, saved, {})]
    for owner in {p.owner for p in todo if p.action == "rekey"}:
        chapters = {str(p.entry.get("id")): p.chapter for p in todo if p.action == "rekey" and p.owner == owner}
        rekeyed = _restore_positions(owner, set(chapters), saved, chapters)
        result["rekeyed"] += len(rekeyed)
        touched += [(owner, h) for h in rekeyed]

    drops = [p for p in todo if p.action == "drop"]
    for owner in {p.owner for p in drops}:
        gone = {str(p.entry.get("id")) for p in drops if p.owner == owner}
        save_override(owner, {"highlights": [h for h in annotation_data(owner)["highlights"] if str(h.get("id")) not in gone]})
    result["dropped"] = len(drops)

    result["push_failed"] += sum(1 for book, h in touched if push and not push(book, h))
    result["push_failed"] += sum(1 for p in moves + drops if push_delete and not push_delete(p.owner, {"id": p.entry.get("id")}))
    return result


def _indices(entry: dict[str, Any]) -> list[float] | None:
    raw = entry.get("blockIndices")
    if isinstance(raw, list) and raw and all(isinstance(x, (int, float)) for x in raw):
        return [float(x) for x in raw]
    return None


def cloud_push(book_id: str, entry: dict[str, Any]) -> bool:
    import cloudflare_sync

    return bool(cloudflare_sync.push_annotation(book_id, "highlights", entry, wait=True))


def cloud_delete(book_id: str, entry: dict[str, Any]) -> bool:
    import cloudflare_sync

    return bool(cloudflare_sync.push_annotation(book_id, "highlights", entry, deleted=True, wait=True))


def audit(apply: bool = False, report: Path | None = None) -> dict[str, Any]:
    """Every highlight against its home (plan_homes); with apply=True the move / rekey plans are carried out (backed up in
    data/backup/annotation_homes_*, pushed to the cloud). The report lists every plan, "leave" ones included."""
    import time

    from core.overrides import all_annotations
    from core.settings import BACKUP_DIR

    by_owner = {book: data["highlights"] for book, data in all_annotations().items() if data["highlights"]}
    chapters_of, close = library_chapters()
    try:
        plans = plan_homes(by_owner, chapters_of)
    finally:
        close()
    counts: dict[str, Any] = {"highlights": sum(len(v) for v in by_owner.values())}
    for action in ("move", "rekey", "drop", "leave"):
        counts[action] = sum(1 for p in plans if p.action == action)
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("\n".join(
            f"{p.action:5} {p.owner} ch={p.entry.get('chapter')} -> {p.book or '-'} ch={p.chapter} :: {p.reason} :: "
            f"{str(p.entry.get('selected_text') or p.entry.get('text') or '')[:30]!r}" for p in plans), encoding="utf-8")
    if apply:
        backup = BACKUP_DIR / f"annotation_homes_{time.strftime('%Y%m%d_%H%M%S')}"
        counts.update(apply_home_plans(plans, backup, cloud_push, cloud_delete))
        counts["backup"] = str(backup)
    return counts
