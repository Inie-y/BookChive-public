"""Make the site's highlights / notes / bookmarks match the PC's.

An annotation is pushed only at the moment it is edited, so one failed push, or a book id change (merge, relink),
left the site wrong for good (2026-11-16: 123 highlights only on the PC, 113 of them filed under a merged book's new id)."""
from typing import Any, Callable

KINDS = ('bookmarks', 'highlights', 'notes')
_PASS_LIMIT = 500

Op = tuple[str, str, dict[str, Any]]


def plan(local: dict[str, dict], site_rows: list[dict]) -> list[Op]:
    """PC entries whose id the site does not hold at all. D1 keys an annotation by (id, kind), not by book: the same id held
    by two PC books (113 of them on 2026-11-16) would flip between the books on every pass, so any site row counts as known.
    A tombstone counts too, so a phone-side delete is never undone. Site rows are never retired: the pull routes an absorbed
    book's rows to its canonical book, so a tombstone filed under the old id would delete the PC's live copy."""
    known = {(r['kind'], str(r['id'])) for r in site_rows}
    return [
        (book, kind, entry)
        for book, groups in local.items() for kind in KINDS for entry in groups.get(kind) or []
        if entry.get('id') and (kind, str(entry['id'])) not in known
    ]


def reconcile(local: dict[str, dict] | None = None, *, get: Callable[[str], Any] | None = None,
              push: Callable[..., Any] | None = None, limit: int = _PASS_LIMIT) -> dict[str, Any]:
    """One pass; at most `limit` pushes (the rest waits for the next pass). {'ok': False} when the site did not answer."""
    if get is None or push is None:
        import cloudflare_sync
        get, push = get or cloudflare_sync._get, push or cloudflare_sync.push_annotation
    if local is None:
        from core.overrides import all_annotations
        local = all_annotations()
    data = get('/api/d1/pending')
    if not data or not isinstance(data.get('annotations'), list):
        return {'ok': False}
    pushed = failed = 0
    for book, kind, entry in plan(local, data['annotations'])[:limit]:
        if push(book, kind, entry, deleted=False, wait=True):
            pushed += 1
        else:
            failed += 1
    return {'ok': True, 'pushed': pushed, 'failed': failed}
