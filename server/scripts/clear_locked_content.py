"""
SCRIPT_CLASS: operational command
DESTRUCTIVE: rewrites library output .txt files; raw files untouched
DRY_RUN_DEFAULT: yes (--apply to write)
MANAGE_REGISTERED: yes — manage.py clear-locked-content

Clear wrong body content from library entries whose raw file shows locked content.

Usage:
    python scripts/clear_locked_content.py            # dry-run
    python scripts/clear_locked_content.py --apply    # write changes + rebuild entries

What it does:
  1. Reads the raw file in raw/<file_id>.txt
  2. Verifies body_blocks frontmatter contains {"type": "locked"}
  3. Copies the raw file to raw/backup/ before any write (apply only)
  4. Strips the wrong body from the raw file, replaces with a locked placeholder
  5. Runs process_library_file to rebuild library/<file_id>/ from the cleaned raw file
  6. Updates library/index.json

Safety:
  - Dry-run by default; --apply required to write any file
  - Backup is written to raw/backup/<timestamp>_<filename> before modification
  - Guard: only clears if body_blocks frontmatter marks the entry as locked
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.settings import RAW_DIR
from core.raw_metadata import split_front_matter, _upsert_front_matter


# Divider pattern that separates chapters in raw/output files
_DIVIDER_RE = re.compile(r'^─{10,}\s*$', re.MULTILINE)

# Placeholder inserted where the locked body used to be
_LOCKED_PLACEHOLDER = (
    "[콘텐츠 잠김 — Postype 계정 로그인 후 재크롤 필요]\n"
    "[LOCKED CONTENT — re-crawl after logging in to Postype]\n"
)


def _is_locked(body_blocks_str: str) -> bool:
    """Return True if the body_blocks frontmatter field contains a locked block."""
    if not body_blocks_str:
        return False
    try:
        import json
        blocks = json.loads(str(body_blocks_str))
        return any(isinstance(b, dict) and b.get('type') == 'locked' for b in blocks)
    except Exception:
        return '"type": "locked"' in str(body_blocks_str) or "'type': 'locked'" in str(body_blocks_str)


def _strip_body_from_raw(text: str) -> str:
    """Remove wrong body content from raw text, keep metadata + placeholder.

    Structure to preserve:
        ---
        <YAML frontmatter>
        ---
        작가: ...
        ...
        [챕터 링크]
        ...
        [목차]
        ...

        ──────── (first divider)

        1. <chapter title>   ← keep
                             ← REPLACE body below with placeholder

    Also clears the `body_blocks` YAML field (see devlogs/TODO.md [Bug] 본문이
    글의 제목/작가와 안 맞음, 2026-07-31): this function used to only strip
    the plain-text body after the divider, leaving the OLD (wrong, contaminated
    trial-chapter) body_blocks value sitting in the frontmatter untouched --
    core/book_metadata.py's chapter builder prefers a present body_blocks over
    the flat body when body_blocks_look_incomplete() doesn't flag it, and that
    check only catches blocks SHORTER than body, not longer/unrelated ones, so
    the wrong story kept rendering in the reader even after this script "cleared"
    the entry. Clearing body_blocks to an empty list forces the renderer to fall
    back to text_to_blocks(body) -- i.e. the correct locked placeholder.
    """
    # Find the first divider line
    m = _DIVIDER_RE.search(text)
    if m is None:
        return text  # no divider found — leave unchanged

    divider_end = m.end()
    # Keep everything up to and including the divider
    pre_divider = text[:divider_end]

    # After the divider: grab the chapter title line (first non-blank line)
    remainder = text[divider_end:]
    lines = remainder.split('\n')
    chapter_title_lines = []
    body_started = False
    for i, line in enumerate(lines):
        if not line.strip():
            if not body_started:
                chapter_title_lines.append(line)
            else:
                break
        else:
            if not body_started:
                chapter_title_lines.append(line)
                body_started = True
            else:
                break  # first non-blank after chapter title = body starts here

    chapter_title_block = '\n'.join(chapter_title_lines)
    cleaned = pre_divider + chapter_title_block + '\n\n' + _LOCKED_PLACEHOLDER
    return _upsert_front_matter(cleaned, {'body_blocks': []})


def _backup_raw(raw_path: Path) -> Path:
    """Copy raw file to raw/backup/ with a timestamp prefix. Returns backup path."""
    backup_dir = raw_path.parent / 'backup'
    backup_dir.mkdir(exist_ok=True)
    ts = int(time.time())
    dest = backup_dir / f'{ts}_{raw_path.name}'
    dest.write_bytes(raw_path.read_bytes())
    return dest


def _preview_first_chapter_title(text: str) -> str:
    """Extract the first chapter title line after the divider for dry-run preview."""
    m = _DIVIDER_RE.search(text)
    if not m:
        return ''
    remainder = text[m.end():]
    for line in remainder.split('\n'):
        stripped = line.strip()
        if stripped:
            return stripped[:80]
    return ''


def process_file_id(file_id: str, apply: bool) -> dict:
    """Process a single file_id. Returns a result dict."""
    raw_path = None
    for ext in ('.txt', '.thread.txt'):
        candidate = RAW_DIR / f'{file_id}{ext}'
        if candidate.exists():
            raw_path = candidate
            break

    if raw_path is None:
        return {'file_id': file_id, 'status': 'ERROR', 'msg': 'raw file not found'}

    text = raw_path.read_text(encoding='utf-8', errors='replace')
    meta, _body = split_front_matter(text)

    # Guard: only clear if body_blocks says locked
    body_blocks_val = meta.get('body_blocks') or ''
    if not _is_locked(str(body_blocks_val)):
        return {
            'file_id': file_id,
            'status': 'SKIP',
            'msg': 'body_blocks does not contain locked — skipping to avoid data loss',
        }

    cleaned = _strip_body_from_raw(text)
    if cleaned == text:
        return {'file_id': file_id, 'status': 'SKIP', 'msg': 'no divider found in raw file'}

    body_len_before = len(text) - len(cleaned)
    if not apply:
        first_title = _preview_first_chapter_title(text)
        preview = f' | chapter: "{first_title}"' if first_title else ''
        return {
            'file_id': file_id,
            'status': 'DRY-RUN',
            'msg': f'would strip ~{body_len_before} chars{preview}',
        }

    # Back up the raw file before any modification
    backup_path = _backup_raw(raw_path)

    # Write cleaned raw file
    raw_path.write_text(cleaned, encoding='utf-8')

    # Rebuild library entry from cleaned raw file
    try:
        from db import process_library_file
        ok = process_library_file(file_id, update_index=False)
        rebuild_status = 'rebuilt OK' if ok else 'rebuild returned False'
    except Exception as exc:
        rebuild_status = f'rebuild error: {exc}'

    return {
        'file_id': file_id,
        'status': 'CLEANED',
        'msg': f'stripped ~{body_len_before} chars | {rebuild_status} | backup: {backup_path.name}',
    }


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

    parser = argparse.ArgumentParser(
        description='Clear wrong body content from locked Postype raw files'
    )
    parser.add_argument(
        '--apply', action='store_true',
        help='Write changes. Default is dry-run.'
    )
    parser.add_argument(
        'file_ids', nargs='*',
        help='Specific file_id(s) to clean. If omitted, scans all raw files with locked body_blocks.'
    )
    args = parser.parse_args()

    if args.file_ids:
        targets = args.file_ids
    else:
        # Auto-discover: scan raw/ for files with locked body_blocks
        targets = []
        for raw_path in sorted(RAW_DIR.glob('*.txt')):
            text = raw_path.read_text(encoding='utf-8', errors='replace')
            meta, _ = split_front_matter(text)
            if _is_locked(str(meta.get('body_blocks') or '')):
                fid = raw_path.stem
                if fid.endswith('.thread'):
                    fid = fid[:-len('.thread')]
                targets.append(fid)
        print(f'Auto-discovered {len(targets)} file(s) with locked body_blocks.')

    if not targets:
        print('No targets found.')
        return

    results = []
    for fid in targets:
        result = process_file_id(fid, apply=args.apply)
        results.append(result)
        status = result['status']
        msg = result['msg']
        print(f'  [{status:8s}] {fid}  — {msg}')

    if args.apply:
        # Rebuild index once after all files processed
        print('\nRebuilding library index...')
        try:
            from core.library_index import write_library_index
            write_library_index()
            print('Index rebuilt.')
        except Exception as exc:
            print(f'Index rebuild error: {exc}')

    cleaned = [r for r in results if r['status'] == 'CLEANED']
    skipped = [r for r in results if r['status'] == 'SKIP']
    dry = [r for r in results if r['status'] == 'DRY-RUN']
    errors = [r for r in results if r['status'] == 'ERROR']

    print(f'\nSummary: cleaned={len(cleaned)}  skip={len(skipped)}  dry={len(dry)}  error={len(errors)}')
    if not args.apply and dry:
        print('Run with --apply to write changes.')


if __name__ == '__main__':
    main()
