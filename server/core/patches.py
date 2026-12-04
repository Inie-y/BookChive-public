"""
User edit patches — persisted in overrides/{book_id}/patches.json.

patches.json schema:
{
    "version": 1,
    "book_id": "postype_...",
    "patches": [
        {
            "chapter_index": 0,
            "chapter_title_hint": "original title at patch time",
            "title": "new title",      # null = unchanged
            "body":  "new body text",  # null = unchanged
            "adult": true,             # null = unchanged
            "patched_at": "2026-06-11T21:00:00Z"
        }
    ]
}

Invariants:
- patches are keyed by chapter_index; same index = last write wins
- apply_patches() always runs AFTER build_output_text() in the pipeline
- if chapter_index >= chapter_count after rebuild → skip + warn (patch not lost)
- raw/ is never touched; overrides/ is never touched by rebuild
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from core import book_text
from core.book_doc import Chapter
from core.settings import OVERRIDES_DIR

_SCHEMA_VERSION = 1


# ── Internal helpers ──────────────────────────────────────────────────────────

def _patches_path(book_id: str) -> Path:
    return OVERRIDES_DIR / book_id / 'patches.json'


def _load_raw(book_id: str) -> dict:
    p = _patches_path(book_id)
    if not p.exists():
        return {'version': _SCHEMA_VERSION, 'book_id': book_id, 'patches': []}
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
        if data.get('version') != _SCHEMA_VERSION:
            print(f'[patches] {book_id}: unknown schema version {data.get("version")!r}, ignoring')
            return {'version': _SCHEMA_VERSION, 'book_id': book_id, 'patches': []}
        return data
    except Exception as e:
        print(f'[patches] {book_id}: failed to read patches.json: {e}')
        return {'version': _SCHEMA_VERSION, 'book_id': book_id, 'patches': []}


def _save_raw(book_id: str, data: dict) -> None:
    p = _patches_path(book_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


# ── Public API ────────────────────────────────────────────────────────────────

def load_patches(book_id: str) -> list[dict]:
    """Return sorted list of patch dicts for this book."""
    return _load_raw(book_id).get('patches', [])


def upsert_patch(
    book_id: str,
    chapter_index: int,
    chapter_title_hint: str,
    *,
    title: Optional[str] = None,
    body: Optional[str] = None,
    adult: Optional[bool] = None,
) -> None:
    """Create or update a patch for one chapter. At least one field must be set."""
    if title is None and body is None and adult is None:
        return

    data = _load_raw(book_id)
    patches = data['patches']

    existing = next((p for p in patches if p.get('chapter_index') == chapter_index), None)
    if existing is None:
        existing = {'chapter_index': chapter_index}
        patches.append(existing)

    existing['chapter_title_hint'] = chapter_title_hint
    if title is not None:
        existing['title'] = title
    if body is not None:
        existing['body'] = body
    if adult is not None:
        existing['adult'] = adult
    existing['patched_at'] = datetime.now(timezone.utc).isoformat()

    data['patches'] = patches
    _save_raw(book_id, data)


def apply_patches(book_id: str, output_path: Path) -> int:
    """Apply all patches for book_id to output_path in-place.

    Returns number of patches actually applied.
    Called by the rebuild pipeline after writing output.txt from raw.
    """
    patches = load_patches(book_id)
    if not patches:
        return 0
    return _apply_to_file(output_path, patches, book_id)


# ── Core apply logic ──────────────────────────────────────────────────────────

def _apply_to_file(output_path: Path, patches: list[dict], book_id: str) -> int:
    if not book_text.exists(output_path):
        return 0

    doc = book_text.read_doc(output_path)
    if not doc.chapters:
        print(f'[patches] {book_id}: output.txt has no chapters, skipping')
        return 0

    chapter_count = len(doc.chapters)
    applied = 0
    any_adult_forced = False

    for patch in sorted(patches, key=lambda p: p.get('patched_at', '')):
        idx = patch.get('chapter_index')
        if not isinstance(idx, int) or idx < 0:
            print(f'[patches] {book_id}: invalid chapter_index {idx!r}, skipping')
            continue
        if idx >= chapter_count:
            hint = patch.get('chapter_title_hint', '')
            print(
                f'[patches] {book_id}: patch ch{idx} ({hint!r}) out of range '
                f'(book has {chapter_count} chapters) — patch preserved but not applied'
            )
            continue

        chapter = doc.chapters[idx]
        numbered = re.match(r'^(\d+)\.\s+(.+)$', chapter.heading)
        current_title = numbered.group(2).strip() if numbered else ''

        new_title = patch['title'] if patch.get('title') is not None else current_title
        new_body  = patch.get('body')
        new_adult = patch.get('adult')

        changed = False
        if new_body is not None:
            doc.chapters[idx] = Chapter.titled(f'{idx + 1}. {new_title}', f'\n{new_body}')
            changed = True
        elif new_title != current_title:
            if numbered:
                chapter.heading = f'{idx + 1}. {new_title}'
            changed = True

        if new_adult is True:
            any_adult_forced = True
            changed = True

        if changed:
            applied += 1

    if applied == 0:
        return 0

    # Patch adult flag in YAML header
    header = doc.header
    if any_adult_forced:
        if re.search(r'(?m)^adult:\s*false', header):
            header = re.sub(r'(?m)^adult:\s*\S+', 'adult: true', header, count=1)

    # Rebuild ToC
    def _toc_repl(m: re.Match) -> str:
        num = int(m.group(1))
        if 1 <= num <= len(doc.chapters):
            listed = re.match(r'^\d+\.\s+(.+)$', doc.chapters[num - 1].heading)
            if listed:
                return f'{num}. {listed.group(1).strip()}'
        return m.group(0)
    doc.header = re.sub(r'(?m)^(\d+)\.\s+.+$', _toc_repl, header).rstrip()

    book_text.write_doc(output_path, doc)
    print(f'[patches] {book_id}: applied {applied}/{len(patches)} patches')
    return applied
