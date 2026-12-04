"""Resolver layer between public library paths and stable file_id storage."""

from __future__ import annotations

from dataclasses import dataclass, field

from core import book_text
from core import book_meta_store
from core.library_index import load_library_index
from core.library_naming import assign_library_paths, build_library_path
from core.library_store import LibraryEntity, entity_for_id, scan_library_entities


class LibraryPathValidationError(RuntimeError):
    pass


@dataclass
class LibraryPathIssue:
    file_id: str
    issue: str
    detail: str = ""


@dataclass
class LibraryPathReport:
    ok: bool
    total: int
    issues: list[LibraryPathIssue] = field(default_factory=list)

    def raise_if_invalid(self) -> None:
        if self.ok:
            return
        lines = [f"{issue.file_id}: {issue.issue} {issue.detail}".strip() for issue in self.issues]
        raise LibraryPathValidationError("\n".join(lines))


def _read_metadata(file_id: str) -> dict:
    return book_meta_store.read(file_id) or {}


def _metadata_row(file_id: str) -> dict:
    data = _read_metadata(file_id)
    _book_raw = data.get("book")
    book: dict = _book_raw if isinstance(_book_raw, dict) else {}
    return {
        "file_id": file_id,
        "id": file_id,
        "author": book.get("author") or "Unknown",
        "title": book.get("title") or file_id,
        "libraryPath": book.get("library_path") or data.get("library_path") or "",
    }


def resolve_library_path(file_id: str) -> str:
    """Return the deterministic user-facing path for a stable file_id."""
    file_id = str(file_id or "").strip()
    if not file_id:
        return ""
    row = _metadata_row(file_id)
    return row.get("libraryPath") or build_library_path(row)


def resolve_file_id_from_library_path(library_path: str) -> str:
    """Resolve a user-facing libraryPath back to the stable file_id.

    A linear scan of load_library_index() for a matching libraryPath field
    -- NOT merge-aware. Distinct from core.identity.resolve_file_id(any_id),
    which resolves any id (uuid / file_id / absorbed uuid) forward through
    the merge-tracking system. Renamed from `resolve_file_id` 2026-09-07 so
    a grep for that name surfaces only the merge-aware resolver.
    """
    key = str(library_path or "").strip().replace("\\", "/").strip("/")
    if not key:
        return ""
    for item in load_library_index():
        file_id = str(item.get("file_id") or item.get("id") or "").strip()
        candidates = {
            str(item.get("libraryPath") or "").replace("\\", "/").strip("/"),
            str(item.get("library_path") or "").replace("\\", "/").strip("/"),
        }
        if key in candidates:
            return file_id
    return ""


def resolve_storage_entity(identifier: str) -> LibraryEntity | None:
    """Resolve either a file_id or a libraryPath to the current storage entity."""
    value = str(identifier or "").strip()
    if not value:
        return None
    file_id = resolve_file_id_from_library_path(value) if ("/" in value or "\\" in value) else value
    if not file_id:
        return None
    entity = entity_for_id(file_id)
    if entity.raw_path.exists() or book_text.exists(entity.output_path) or book_meta_store.exists(file_id):
        return entity
    return None


def validate_library_paths(items: list[dict] | None = None) -> LibraryPathReport:
    """Validate index/metadata path determinism before physical migration."""
    full_scan = items is None
    source_items = [dict(item) for item in (items if items is not None else load_library_index())]
    assigned = assign_library_paths(source_items)
    issues: list[LibraryPathIssue] = []
    seen: dict[str, str] = {}

    for item in assigned:
        file_id = str(item.get("file_id") or item.get("id") or "").strip()
        library_path = str(item.get("libraryPath") or item.get("library_path") or "").strip()
        if not file_id:
            issues.append(LibraryPathIssue("", "missing file_id", library_path))
            continue
        if not library_path:
            issues.append(LibraryPathIssue(file_id, "missing libraryPath"))
            continue

        key = library_path.casefold()
        previous = seen.get(key)
        if previous and previous != file_id:
            issues.append(LibraryPathIssue(file_id, "duplicate libraryPath", f"{library_path} also used by {previous}"))
        else:
            seen[key] = file_id

        if full_scan:
            metadata_path = resolve_library_path(file_id)
            if metadata_path and metadata_path != library_path:
                issues.append(LibraryPathIssue(file_id, "metadata/index mismatch", f"metadata={metadata_path} index={library_path}"))

    if full_scan:
        for entity in scan_library_entities():
            if not resolve_library_path(entity.id):
                issues.append(LibraryPathIssue(entity.id, "metadata has no resolvable library_path"))

    return LibraryPathReport(ok=not issues, total=len(assigned), issues=issues)


def migration_readiness_check(raise_on_error: bool = False) -> LibraryPathReport:
    """Return whether library paths are safe enough for a future physical move."""
    report = validate_library_paths()
    if raise_on_error:
        report.raise_if_invalid()
    return report
