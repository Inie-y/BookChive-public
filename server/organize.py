"""BookChive - file organisation CLI

Usage:
  python organize.py                  # interactive menu
  python organize.py all              # run all (except recover)
  python organize.py dupes            # remove duplicate chapters
  python organize.py rename           # normalise filenames
  python organize.py retag            # recompute tags
  python organize.py fandom           # auto-fill fandom field
  python organize.py resort           # re-sort chapters by episode/volume/part
  python organize.py strip-meta       # remove legacy source-link/date/views lines
  python organize.py sync             # remove deleted-file URLs from .done + links.txt
  python organize.py clean            # remove completed URLs from links.txt
  python organize.py prune            # delete old backups
  python organize.py recover          # recover missing links (slow)
  python organize.py fix-unknown      # interactively fix files with unknown author/title
  python organize.py fix-joara        # remove Joara series-name prefix from chapter titles
  python organize.py fix-joara-auto   # Joara normalisation (included in all)
  python organize.py download-images  # download [illustration: URL] markers to local files
  python organize.py prune-dead-images  # remove [illustration: images/...] markers for missing files
  python organize.py prune-dead-images --dry  # preview only (no file changes)
  python organize.py fix-postype-footer  # remove Postype support/donation footer noise
  python organize.py fix-encoding     # convert CP949/EUC-KR files to UTF-8
  python organize.py fix-series-nav   # remove [series] navigation blocks from body
  python organize.py import-raw       # convert YAML-less DC Inside raw files to standard format
  python organize.py prune-unpurchased  # remove unpurchased chapters (payment UI only)
  python organize.py re-queue [file]  # move raw file back to links.txt for re-crawl
"""

import sys
import time
from pathlib import Path
from typing import Callable

# Must run before any other import that might print() scraped/library
# content -- see core/console_encoding.py.
from core.console_encoding import ensure_utf8_console
ensure_utf8_console()

from terminal_ui import ProgressBar

# SERVER_ROOT (this file's own dir) goes on sys.path -- REPO_ROOT (one level
# up) is for paths that stayed at the true repo root when this file moved
# under server/ (repo-restructure sub-item 2): .env.
SERVER_ROOT = Path(__file__).parent
REPO_ROOT = SERVER_ROOT.parent
sys.path.insert(0, str(SERVER_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / '.env')
except ImportError:
    pass

from core.settings import RAW_DIR
from core.image_store import batch_download_all
from core.file_inventory import text_files

# Site-specific raw/ normalization -- split out to organize_helpers/site_fixups.py
# (crawl.py/crawl_helpers pattern). Re-exported here so OPS dispatch below and
# existing callers (tests/test_organize_import_raw.py and
# tests/test_organize_divider_toc.py import the private raw-parsing helpers
# directly) keep working unchanged.
from organize_helpers.site_fixups import (
    run_fix_series_nav, run_fix_postype_footer, run_fix_encoding,
    run_normalize_joara_titles,
)


# Tag/fandom metadata cleanup -- split out to organize_helpers/tagging.py.
# Re-exported so OPS dispatch below and existing callers (api/run.py imports
# retag_existing_outputs/format_retag_output_summary/fill_fandom_in_outputs/
# format_fandom_fill_summary directly; manage.py imports
# fandom_list/fandom_add_pairing/fandom_remove_pairing/run_detect_fandom)
# keep working unchanged.
from organize_helpers.tagging import (
    retag_existing_outputs, format_retag_output_summary,
    fill_fandom_in_outputs, format_fandom_fill_summary, run_detect_fandom,
    run_enrich_tags, run_inject_meta_fields,
    fandom_list, fandom_add_pairing, fandom_remove_pairing,  # noqa: F401 -- re-export for manage.py
)

# File-structure cleanup -- split out to organize_helpers/structure.py,
# further split 2026-08-16 into structure.py (core) + output_merge.py +
# output_inventory.py + output_consolidate.py once structure.py grew past
# the size gate (devlogs/TODO.md structure.py split-plan entry). Re-exported
# so OPS dispatch below keeps working unchanged. Actual outside callers of
# these re-exports, verified via grep: organize_helpers/body_cleanup.py
# (organize_sort_items_for_output only) and organize_helpers/review_flow.py
# (_fix_meta_in_file only, imported directly from organize_helpers.structure,
# not through this facade) -- api/run.py and text_extractor.py do NOT import
# any of this module's functions directly (a prior version of this comment
# claimed otherwise; api/run.py only has a 'clean-structure' op-name string,
# text_extractor.py doesn't import organize_helpers at all), and
# tests/test_output_sorting.py imports output_series_key_for_existing_file
# through this facade rather than from organize_helpers.structure directly.
from organize_helpers.structure import (
    run_split_anthology, run_fix_url_titles,
    organize_sort_items_for_output,  # noqa: F401 -- re-export for tests/test_output_sorting.py
    output_series_key_for_existing_file,  # noqa: F401 -- re-export for tests/test_output_sorting.py
    organize_cluster_base, organize_has_explicit_episode_marker,  # noqa: F401 -- re-export for tests/test_output_sorting.py
    organize_normal_episode_no, organize_parse_episode_components,  # noqa: F401 -- re-export for tests/test_output_sorting.py
)
from organize_helpers.output_inventory import (
    rename_outputs_from_headers, format_header_rename_summary,
    write_output_inventory_report,
    output_inventory_item_key,  # noqa: F401 -- re-export for tests/test_output_sorting.py
)
from organize_helpers.output_consolidate import cleanup_all_duplicate_chapters

# Illustration-marker cleanup -- split out to organize_helpers/images.py.
# Re-exported so OPS dispatch below keeps working unchanged.
from organize_helpers.images import run_prune_dead_images

# Housekeeping ops -- split out to organize_helpers/maintenance.py.
# Re-exported so OPS dispatch below and existing callers (api/run.py imports
# recover_missing_links_in_outputs/prune_old_backups directly;
# text_extractor.py imports recover_missing_links_in_outputs directly) keep
# working unchanged.
from organize_helpers.maintenance import (
    run_clean_links, run_sync_done, prune_old_backups,
)

from organize_helpers.review_flow import (
    run_fix_unknown, run_re_queue,
)

# Generic (site-agnostic) body noise removal -- split out to
# organize_helpers/body_cleanup.py. Re-exported so OPS dispatch below keeps
# working unchanged. This is the last content-bearing group; organize.py is
# now OPS/dispatch plumbing plus a few small shared UI helpers (_hline/
# _header/_progress), matching the crawl.py/crawl_helpers split.
from organize_helpers.body_cleanup import (
    run_prune_unpurchased, strip_meta_from_outputs, resort_output_chapters,
)


def _hline():
    print('─' * 52)

def _header(title):
    _hline()
    print(f'  {title}')
    _hline()

def _done(label, elapsed):
    print(f'  Done ({elapsed:.1f}s)')


_progress_bar = ProgressBar()

def _progress(message=None, detail=None, value=None, maximum=None, **info):
    if isinstance(message, dict):
        info = {**message, **info}
        message = info.get('message') or info.get('stage') or ''
        detail = info.get('detail') or info.get('path') or info.get('title') or ''
        value = info.get('value', info.get('file_index', info.get('item_index')))
        maximum = info.get('maximum', info.get('total_files', info.get('total_items')))
    elif isinstance(message, (int, float)) and isinstance(detail, (int, float)):
        value, maximum, detail, message = message, detail, value, ''

    # 왼쪽에는 파일명만 (경로에서 basename 추출)
    raw = str(detail or message or '')
    if '/' in raw or '\\' in raw:
        raw = raw.replace('\\', '/').rsplit('/', 1)[-1]
    if raw.endswith('.txt'):
        raw = raw[:-4]
    _progress_bar.update(raw, value, maximum)


# URL 스캔용 (헤더 섹션에서 수집)


# review summary YAML 파싱

# 로컬 경로로 저장된 삽화 마커 (download-images 실행 후 남는 trailing 노이즈)


# =========================================================================
# 파일 정리 핵심 로직 (text_extractor.py에서 이관)
# =========================================================================


# ─────────────────────────────────────────────────────────────────────────────
# review: input/ → output/ 파일 하나하나 승인
# ─────────────────────────────────────────────────────────────────────────────


# ── 전체 명령 사전 ──────────────────────────────────────────────────────────────
# [인코딩/포맷 선처리]
# [사이트별 정규화]
# [본문 노이즈 제거]
# [파일 구조 정리]
# [메타/태그 정리]
# [유지보수]
# [고급/대화식 — 메뉴에 미표시]
OPS = {
    # ── encoding / format pre-processing ─────────────────────────────────────
    'fix-encoding':     'Convert CP949/EUC-KR files to UTF-8',
    # ── site-specific normalisation ───────────────────────────────────────────
    'fix-joara-auto':   'Normalise Joara chapter titles/filenames (non-interactive)',
    'fix-postype-footer': 'Remove Postype support/donation footer noise',
    'fix-series-nav':   'Remove [series] navigation blocks from body',
    # ── body noise removal ────────────────────────────────────────────────────
    'strip-meta':       'Remove legacy source-link/date/views lines from body',
    'prune-unpurchased': 'Remove unpurchased chapters (payment UI only)',
    # ── file structure ────────────────────────────────────────────────────────
    'split-anthology':  'Auto-split raw/ files with multiple independent works by title pattern (not the manage.py split-anthology <file_id> tool)',
    'dupes':            'Remove duplicate chapters',
    'rename':           'Normalise filenames',
    # ── meta / tag cleanup ────────────────────────────────────────────────────
    'retag':            'Recompute tags',
    'fandom':           'Auto-fill fandom field',
    'inject-meta':      'Insert empty fandom/pairing fields for manual input',
    # ── maintenance ───────────────────────────────────────────────────────────
    'sync':             'Remove deleted-file URLs from .done + links.txt',
    'prune':            'Delete old backups',
    'clean':            'Remove completed URLs from links.txt',
    # ── advanced / interactive (not shown in menu, not in all) ───────────────
    'resort':           'Re-sort chapters by episode/volume/part',
    'fix-unknown':      'Interactively fix files with unknown author/title',
    'fix-joara':        'Remove repeated series-name prefix from Joara chapter titles (interactive)',
    'detect-fandom':    'Infer fandom/pairing from filename/body (--dry / --low)',
    'enrich-tags':      'Auto-fill candidateTags by member-name frequency (--apply / --force)',
    'download-images':  'Download [illustration: URL] markers and replace with local paths',
    'prune-dead-images': 'Remove [illustration: images/...] markers for missing files (--dry to preview)',
}

# Commands shown in the interactive menu (display order)
_MENU_OPS = [
    'fix-encoding',
    'strip-meta',
    'prune-unpurchased',
    'split-anthology',
    'dupes',
    'rename',
    'retag',
    'fandom',
    'fix-postype-footer',
    'fix-series-nav',
    'prune',
    'sync',
    'clean',
]

# Execution order for "all" (encoding → site normalise → noise → structure → meta → maintenance)
ALL_ORDER = [
    'fix-encoding',
    'fix-joara-auto',
    'fix-postype-footer',
    'fix-series-nav',
    'strip-meta',
    'prune-unpurchased',
    'split-anthology',
    'dupes',
    'rename',
    'retag',
    'fandom',
    'prune',
    'sync',
    'clean',
]


def _split_cli_args(args: list[str] | None = None) -> tuple[set[str], list[str]]:
    values = list(args or [])
    flags = {arg for arg in values if arg.startswith('--')}
    positional = [arg for arg in values if not arg.startswith('--')]
    return flags, positional


def _op_resort(flags: set[str], positional: list[str]) -> None:
    r = resort_output_chapters()
    for w in r['warnings'][:10]:
        print(f'  ⚠ {w}')
    print(f'\n  {r["changed"]}개 파일 재정렬 / {r["skipped"]}개 변경 없음')


def _op_strip_meta(flags: set[str], positional: list[str]) -> None:
    r = strip_meta_from_outputs()
    print(f'\n  {r["changed"]}개 파일 정리 완료')


def _op_dupes(flags: set[str], positional: list[str]) -> None:
    cleanup_all_duplicate_chapters(progress_callback=_progress)


def _op_rename(flags: set[str], positional: list[str]) -> None:
    run_fix_url_titles()
    summaries = rename_outputs_from_headers(dry_run=False)
    result = format_header_rename_summary(summaries) if summaries else 'No changes'
    _print_result(result)


def _op_retag(flags: set[str], positional: list[str]) -> None:
    rp, rpts = retag_existing_outputs(dry_run=False)
    _print_result(format_retag_output_summary(rp, rpts, dry_run=False))


def _op_fandom(flags: set[str], positional: list[str]) -> None:
    total, updated = fill_fandom_in_outputs(dry_run=False, progress_callback=None)
    _print_result(format_fandom_fill_summary(total, updated, dry_run=False))


def _op_inject_meta(flags: set[str], positional: list[str]) -> None:
    run_inject_meta_fields(dry_run='--dry' in flags)




def _op_prune(flags: set[str], positional: list[str]) -> None:
    prune_old_backups()
    print('  Backup cleanup done')


def _op_sync(flags: set[str], positional: list[str]) -> None:
    run_sync_done()


def _op_clean(flags: set[str], positional: list[str]) -> None:
    run_clean_links()


def _op_fix_unknown(flags: set[str], positional: list[str]) -> None:
    run_fix_unknown()


def _op_fix_joara(flags: set[str], positional: list[str]) -> None:
    run_normalize_joara_titles()


def _op_fix_joara_auto(flags: set[str], positional: list[str]) -> None:
    run_normalize_joara_titles(auto=True)


def _op_detect_fandom(flags: set[str], positional: list[str]) -> None:
    dry = '--dry' in flags
    low = '--low' in flags
    run_detect_fandom(dry_run=dry, min_confidence='low' if low else 'medium')


def _op_download_images(flags: set[str], positional: list[str]) -> None:
    out = Path(RAW_DIR)
    processed, ok, fail = batch_download_all(out, progress_callback=_progress)
    print(f'  {processed} files processed | images ok {ok} / failed {fail}')


def _op_prune_dead_images(flags: set[str], positional: list[str]) -> None:
    run_prune_dead_images(dry='--dry' in flags)


def _op_enrich_tags(flags: set[str], positional: list[str]) -> None:
    run_enrich_tags(
        dry_run='--apply' not in flags,
        force='--force' in flags,
    )


def _op_fix_postype_footer(flags: set[str], positional: list[str]) -> None:
    run_fix_postype_footer()


def _op_fix_encoding(flags: set[str], positional: list[str]) -> None:
    run_fix_encoding()


def _op_fix_series_nav(flags: set[str], positional: list[str]) -> None:
    run_fix_series_nav()




def _op_prune_unpurchased(flags: set[str], positional: list[str]) -> None:
    run_prune_unpurchased()


def _op_split_anthology(flags: set[str], positional: list[str]) -> None:
    run_split_anthology()


def _op_re_queue(flags: set[str], positional: list[str]) -> None:
    dry = '--dry' in flags
    postype = '--postype' in flags
    # 파일명 인자: --dry / --postype 제외한 나머지
    result = run_re_queue(positional if positional else None, postype_only=postype, dry_run=dry)
    print(result)


# op -> handler. Each handler takes (flags, positional) and does its own
# printing; run_op() only handles dispatch, timing, and error boundaries.
_OP_HANDLERS: dict[str, Callable[[set[str], list[str]], None]] = {
    'resort':              _op_resort,
    'strip-meta':          _op_strip_meta,
    'dupes':               _op_dupes,
    'rename':              _op_rename,
    'retag':               _op_retag,
    'fandom':               _op_fandom,
    'inject-meta':          _op_inject_meta,
    'prune':                _op_prune,
    'sync':                 _op_sync,
    'clean':                _op_clean,
    'fix-unknown':          _op_fix_unknown,
    'fix-joara':            _op_fix_joara,
    'fix-joara-auto':       _op_fix_joara_auto,
    'detect-fandom':        _op_detect_fandom,
    'download-images':      _op_download_images,
    'prune-dead-images':    _op_prune_dead_images,
    'enrich-tags':          _op_enrich_tags,
    'fix-postype-footer':   _op_fix_postype_footer,
    'fix-encoding':         _op_fix_encoding,
    'fix-series-nav':       _op_fix_series_nav,
    'prune-unpurchased':    _op_prune_unpurchased,
    'split-anthology':      _op_split_anthology,
    're-queue':             _op_re_queue,
}

# Ops whose handler prints its own summary/result -- run_op() skips the
# generic _done() footer for these (see each handler's own print()).
_OPS_SKIP_DONE = {'re-queue'}


def run_op(op: str, args: list[str] | None = None):
    label = OPS.get(op, op)
    _header(label)
    t0 = time.time()
    flags, positional = _split_cli_args(args)

    handler = _OP_HANDLERS.get(op)
    if handler is None:
        print(f'  Unknown operation: {op}')
        return

    try:
        handler(flags, positional)
        if op not in _OPS_SKIP_DONE:
            _done(label, time.time() - t0)

    except KeyboardInterrupt:
        print('\n  Interrupted (Ctrl+C)')
        raise
    except Exception as e:
        print(f'  Error: {e}')


def _print_result(text: str, max_lines: int = 5):
    """Print result text, truncated to max_lines."""
    if not text:
        return
    lines = [l for l in str(text).splitlines() if l.strip()]
    for line in lines[:max_lines]:
        print(f'  {line}' if not line.startswith('  ') else line)
    if len(lines) > max_lines:
        print(f'  ... ({len(lines) - max_lines} more lines)')


def interactive_menu():
    files = text_files(RAW_DIR)
    print()
    print('  BookChive — file organisation')
    print(f'  raw/ files: {len(files)}')
    print()
    for i, key in enumerate(_MENU_OPS, 1):
        print(f'  {i:2d}. {OPS[key]}  [{key}]')
    print(f'  {len(_MENU_OPS)+1:2d}. Run all  [all]')
    print('   0. Exit')
    print()

    try:
        raw = input('  Number or command (comma-separate for multiple): ').strip()
    except (KeyboardInterrupt, EOFError):
        print()
        sys.exit(0)

    if not raw or raw == '0':
        sys.exit(0)

    selected = []
    for token in raw.replace(' ', '').split(','):
        if token == str(len(_MENU_OPS) + 1) or token == 'all':
            selected = ALL_ORDER[:]
            break
        elif token.isdigit():
            idx = int(token) - 1
            if 0 <= idx < len(_MENU_OPS):
                selected.append(_MENU_OPS[idx])
        elif token in OPS:
            selected.append(token)

    if not selected:
        print('  Nothing selected.')
        return

    print()
    for op in selected:
        run_op(op)
    print()
    print('  All done.')


def main():
    if any(arg in ('--help', '-h', 'help') for arg in sys.argv[1:]):
        print(__doc__.strip())
        return

    if len(sys.argv) < 2:
        while True:
            try:
                interactive_menu()
            except KeyboardInterrupt:
                print('\n  Exiting.')
                break
        return

    arg = sys.argv[1].lower()

    if arg == 'all':
        files = text_files(RAW_DIR)
        print(f'\n  raw/ files: {len(files)}\n')
        for op in ALL_ORDER:
            run_op(op)
        print('\n  All done.')
        return

    if arg == 're-queue':
        run_op('re-queue', sys.argv[2:])
        return

    if arg in OPS:
        files = text_files(RAW_DIR)
        print(f'\n  raw/ files: {len(files)}\n')
        run_op(arg, sys.argv[2:])
        return

    print(f'  Unknown argument: {arg}')
    print(f'  Available: {", ".join(OPS.keys())}, all, re-queue')
    sys.exit(1)


if __name__ == '__main__':
    main()
