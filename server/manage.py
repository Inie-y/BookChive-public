# manage.py

import sys
import os
import json
import time
import importlib
from dataclasses import dataclass
from pathlib import Path

# Must run before any other import that might print() scraped/library
# content -- see core/console_encoding.py. Replaces this file's own
# hand-rolled UTF-8 stdout/stderr reconfiguration (errors='replace' there
# silently dropped unmappable characters instead of keeping them visible).
from core.console_encoding import ensure_utf8_console
ensure_utf8_console()

# Load .env so CF_SYNC_TOKEN and similar vars are available without manual
# export -- .env stays at the true repo root, one level up from this file's
# new location under server/ (repo-restructure sub-item 2).
try:
    from dotenv import load_dotenv as _load_dotenv
    _load_dotenv(Path(__file__).parent.parent / '.env')
except ImportError:
    pass



def _rebuild_all(*a, **kw):
    from scripts.rebuild_library import rebuild_all
    return rebuild_all(*a, **kw)


def _make_tqdm_callback(desc: str = ''):
    """Return (pbar, callback) for use with rebuild_all / recrawl_all."""
    try:
        from tqdm import tqdm
        pbar = tqdm(
            total=None,
            unit='file',
            dynamic_ncols=True,
            desc=desc,
            bar_format='{l_bar}{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}, {rate_fmt}]',
        )
        def _cb(current: int, total: int, label: str) -> None:
            if pbar.total != total:
                pbar.total = total
                pbar.refresh()
            pbar.n = current
            pbar.set_postfix_str(label[:35], refresh=False)
            pbar.update(1)
        return pbar, _cb
    except ImportError:
        return None, None

# ── Terminal color helpers ────────────────────────────────────────────────────
# sys.stdout is None under pythonw (the sync-watch Scheduled Task has no console).
_NO_COLOR = not (sys.stdout and sys.stdout.isatty()) or os.environ.get('NO_COLOR')

def _c(code: str, text: str) -> str:
    if _NO_COLOR:
        return text
    return f'\033[{code}m{text}\033[0m'

def ok(msg: str)   -> str: return _c('32', f'[OK] {msg}')
def fail(msg: str) -> str: return _c('31', f'[FAIL] {msg}')
def warn(msg: str) -> str: return _c('33', f'[WARN] {msg}')
def info(msg: str) -> str: return _c('36', f'[INFO] {msg}')
def head(msg: str) -> str: return _c('1',  msg)


@dataclass(frozen=True)
class HelpEntry:
    command: str
    description: str


@dataclass(frozen=True)
class HelpSection:
    title: str | None
    entries: tuple[HelpEntry, ...]


_HELP_SECTIONS: tuple[HelpSection, ...] = (
    HelpSection(None, (
        HelpEntry("rebuild", "rebuild outdated library"),
        HelpEntry("rebuild-all", "force rebuild all"),
        HelpEntry("sync-index", "refresh index.json + library.db only (no raw->output)"),
        HelpEntry("file <id> --rebuild-only", "rebuild one file only"),
        HelpEntry("push-r2", "push new/missing books to R2 (incremental)"),
        HelpEntry("push-r2 --force", "force re-upload all books to R2"),
        HelpEntry("push-r2 <N>", "limit to N books (smoke test)"),
        HelpEntry("push-r2 --workers <N>", "parallel workers (default: 10)"),
        HelpEntry("sync-mobile", "push R2 bodies + D1 book list so the phone sees new books (no app.py); only changed D1 rows are sent, --full re-sends all"),
        HelpEntry("prune-r2", "list R2 book bodies that are no longer library books (--apply deletes, --limit N, --force)"),
        HelpEntry("sync-watch", "watch the library, run queued web ops, and sync-mobile on change (Ctrl+C stops; --once = one pass; --status = is it alive?)"),
        HelpEntry("relink-annotations", "re-attach highlights of removed books to the file holding the same text (dry-run; --apply moves, --prune also deletes what stays unmatched, --ids a,b, --limit N)"),
        HelpEntry("prune-series", "list series files with no books (dry-run; --apply backs up and deletes the derived ones, hand-made ones stay)"),
        HelpEntry("split <id>", "split mixed series (dry-run)"),
        HelpEntry("split <id> --apply", "apply split (keep raw originals)"),
        HelpEntry("split <id> --apply --rebuild", "split + immediate rebuild"),
        HelpEntry("split-all", "scan all raw files and preview mixed-series splits"),
        HelpEntry("split-all --apply", "apply all mixed-series splits"),
        HelpEntry("split-all --apply --rebuild", "split all + immediate rebuild"),
        HelpEntry("trash list", "show trash contents"),
        HelpEntry("trash purge", "delete entries older than 30 days now"),
        HelpEntry("trash restore <id>", "restore entry from trash to library"),
        HelpEntry("delete <id>", "move library entry to trash (CLI)"),
        HelpEntry("edit <id> key value", "edit override value"),
        HelpEntry("edit <id> --remove key", "remove override key"),
        HelpEntry("edit <id> --toggle-bookmark", "toggle bookmark"),
        HelpEntry("edit <id> --clear-highlights", "clear highlights"),
        HelpEntry("status", "library status summary"),
    )),
    HelpSection("verify / audit", (
        HelpEntry("verify", "full integrity check (raw->output coverage + groups + sort)"),
        HelpEntry("verify --raw", "raw -> output coverage only"),
        HelpEntry("verify --groups", "detect multi-author anomalies in series groups"),
        HelpEntry("verify --sort", "detect chapter sort anomalies"),
        HelpEntry("audit", "full library quality audit report"),
        HelpEntry("validate-paths", "validate library display paths"),
        HelpEntry("validate-paths --strict", "exit 1 on anomaly"),
        HelpEntry("validate-schema", "audit all raw files for schema violations (source URL, file_id format)"),
        HelpEntry("cleanup-chapters", "scan for duplicate chapters in output files (dry-run)"),
        HelpEntry("cleanup-chapters --apply", "fix duplicate chapters in all output files"),
        HelpEntry("cleanup-chapters --limit 100", "scan/apply only first 100 output files"),
        HelpEntry("cleanup-chapters <id>", "dry-run for one specific entry"),
        HelpEntry("cleanup-chapters <id> --apply", "fix one specific entry"),
    )),
    HelpSection("library maintenance", (
        HelpEntry("consolidate", "list split-series candidate groups + entryIds (dry-run)"),
        HelpEntry("consolidate --apply --ids A,B,C", "register exactly these entries as one series_registry group (explicit ids required; each file stays independent, no physical merge -- 2026-09-04)"),
        HelpEntry("consolidate --series KEY", "dry-run: limit candidate scan to one series key"),
        HelpEntry("consolidate --author NAME", "dry-run: limit candidate scan to one author"),
        HelpEntry("clean-dupes", "move duplicate library entities to dirty/ (dry-run)"),
        HelpEntry("clean-dupes --apply", "apply"),
        HelpEntry("dirty <id>", "move library entity to dirty/ + enqueue for reprocess"),
        HelpEntry("dirty <id> --no-queue", "move to dirty/ only (no queue)"),
        HelpEntry("audit-dirty", "read-only: classify dirty/ entries by raw/ presence + content"),
        HelpEntry("audit-dirty --limit 50", "audit only the first 50 entries"),
        HelpEntry("audit-dirty --category orphan_valid_content", "list file_ids in one category"),
        HelpEntry("audit-raw-mismatch", "read-only: library/<id> entries with no matching raw/<id> file"),
        HelpEntry("audit-raw-mismatch --limit 50", "audit only the first 50 library entries"),
        HelpEntry("reprocess-pending", "reprocess pending-queued dirty/ entries (dry-run)"),
        HelpEntry("reprocess-pending --apply", "apply"),
        HelpEntry("reprocess-pending --limit 50", "reprocess only first 50 pending entries"),
        HelpEntry("reprocess-pending <id...> --apply", "reprocess specific id(s) only"),
        HelpEntry("rebuild-series-index", "rebuild series/ index (dry-run) -- manual recovery tool, see core/series_registry.py"),
        HelpEntry("rebuild-series-index --dry-run", "explicit dry-run"),
        HelpEntry("rebuild-series-index --merge", "keep existing + add missing only"),
        HelpEntry("refresh-names", "refresh library display path names"),
        HelpEntry("full-rebuild", "full migration + DB rebuild (dry-run)"),
        HelpEntry("full-rebuild --apply", "apply"),
    )),
    HelpSection("data import", (
        HelpEntry("import [path]", "import local text files to raw/ (dry-run)"),
        HelpEntry("import [path] --apply", "apply"),
        HelpEntry("split-anthology <id>", "split anthology raw by series (dry-run)"),
        HelpEntry("split-anthology <id> --apply", "apply"),
        HelpEntry("split-anthology <id> --apply --rebuild", "split + rebuild"),
        HelpEntry("clear-locked-content [id...]", "strip locked-content bodies (dry-run)"),
        HelpEntry("clear-locked-content [id...] --apply", "write cleaned raw + rebuild entries"),
    )),
    HelpSection("cover backfill", (
        HelpEntry("backfill-covers", "fetch missing covers into raw YAML headers (dry-run preview)"),
        HelpEntry("backfill-covers --dry-run", "preview only, no writes"),
        HelpEntry("backfill-covers --limit 10", "stop after 10 covers fetched"),
        HelpEntry("backfill-covers --rebuild", "rebuild index.json after backfill"),
    )),
    HelpSection("fandom registry", (
        HelpEntry("fandom list", "list all fandoms + pairings"),
        HelpEntry('fandom list "SAMPLE*BAND"', "filter by fandom name"),
        HelpEntry("fandom add-pairing <fandom> <pairing> <m1> <m2> ...", "add pairing"),
        HelpEntry("fandom remove-pairing <fandom> <pairing>", "remove pairing"),
        HelpEntry("fandom detect [--dry] [--low]", "auto-detect fandom from raw files"),
    )),
    HelpSection("watch", (
        HelpEntry("watch", "process pending raw/ files into library once, then exit"),
        HelpEntry("watch --retry <id>", "reprocess specific file"),
        HelpEntry("watch --retry-errors", "reprocess all error files"),
    )),
)


def _format_help() -> str:
    lines = ["", "Usage:"]
    for section in _HELP_SECTIONS:
        if section.title:
            lines.extend(["", f"-- {section.title} " + "-" * max(1, 60 - len(section.title))])
        for entry in section.entries:
            lines.append(f"  python manage.py {entry.command:<42} # {entry.description}")
    lines.append("")
    return "\n".join(lines)


def _print_help() -> None:
    print(_format_help())


_SCRIPT_COMMANDS: dict[str, tuple[str, str]] = {
    "verify": ("scripts.verify_library", "main"),
    "audit": ("scripts.audit_output", "main"),
    "validate-paths": ("scripts.validate_library_paths", "main"),
    "backfill-covers": ("scripts.backfill_covers", "main"),
    "watch": ("scripts.watch_library", "main"),
    "clear-locked-content": ("scripts.clear_locked_content", "main"),
    "validate-schema": ("scripts.validate_raw_schema", "main"),
}


def _run_script_command(cmd: str, args: list[str]) -> None:
    """Run a script main() with manage.py args, restoring sys.argv afterwards."""
    module_name, function_name = _SCRIPT_COMMANDS[cmd]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError:
        if cmd == "backfill-covers":
            print("[ERROR] backfill-covers not implemented yet.")
            return
        raise

    original_argv = sys.argv[:]
    sys.argv = [original_argv[0], *args]
    try:
        result = getattr(module, function_name)()
    finally:
        sys.argv = original_argv
    if isinstance(result, int):
        raise SystemExit(result)


def _option_value(args: list[str], name: str, default: str | None = None) -> str | None:
    try:
        idx = args.index(name)
    except ValueError:
        return default
    if idx + 1 >= len(args) or args[idx + 1].startswith("--"):
        return default
    return args[idx + 1]


def _option_int(args: list[str], name: str, default: int = 0) -> int:
    value = _option_value(args, name)
    if value is None:
        return default
    return int(value)


def _positionals(args: list[str], value_options: set[str] | None = None) -> list[str]:
    value_options = value_options or set()
    result: list[str] = []
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg in value_options:
            skip_next = True
            continue
        if arg.startswith("--"):
            continue
        result.append(arg)
    return result


def _parse_edit_value(raw: str):
    try:
        return json.loads(raw)
    except Exception:
        lower = raw.lower()
        if lower in ("true", "yes", "on"):
            return True
        if lower in ("false", "no", "off"):
            return False
        try:
            return float(raw) if "." in raw else int(raw)
        except Exception:
            return raw


def _fmt_size(n_bytes: int) -> str:
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n_bytes < 1024:
            return f'{n_bytes:.1f} {unit}'
        n_bytes /= 1024
    return f'{n_bytes:.1f} GB'


def _status_raw_files() -> tuple[int, int]:
    """Return (raw file count, total size in bytes)."""
    from core.settings import RAW_DIR
    raw_files = list(RAW_DIR.glob('*.txt')) if RAW_DIR.exists() else []
    return len(raw_files), sum(f.stat().st_size for f in raw_files)


def _status_library() -> tuple[int, int, list]:
    """Return (library count, total chars, recent_items) from the pre-built
    index.json (O(1)) instead of rglob (O(n×m))."""
    from core.settings import LIBRARY_DIR
    index_path = LIBRARY_DIR / 'index.json'
    lib_count = 0
    lib_chars = 0
    recent_items: list = []
    if index_path.exists():
        try:
            idx = json.loads(index_path.read_text(encoding='utf-8'))
            items = idx.get('items') or []
            lib_count = len(items)
            lib_chars = sum(int(b.get('charCount') or 0) for b in items)
            # sort by modified timestamp for "recently added"
            recent_items = sorted(items, key=lambda b: b.get('modified') or 0, reverse=True)[:5]
        except Exception:
            lib_count = sum(1 for d in LIBRARY_DIR.iterdir() if d.is_dir()) if LIBRARY_DIR.exists() else 0
    return lib_count, lib_chars, recent_items


def _status_trash() -> int:
    from core.settings import TRASH_DIR
    trash_count = 0
    if TRASH_DIR and TRASH_DIR.exists():
        for day_dir in TRASH_DIR.iterdir():
            if day_dir.is_dir():
                trash_count += sum(1 for e in day_dir.iterdir() if e.is_dir())
    return trash_count


def _status_db_size() -> str | None:
    """Return the formatted bookchive.db file size, or None if it doesn't
    exist. Entry count comes from index.json (no WAL overhead)."""
    from core.db_paths import resolve_bookchive_db_path
    db_path = resolve_bookchive_db_path()
    return _fmt_size(db_path.stat().st_size) if db_path.exists() else None


def _status_links_pending() -> int | None:
    """Return the pending-URL count, or None if links.txt doesn't exist
    (distinct from 0 -- the file existing-but-empty still prints a line)."""
    from core.settings import LINKS_PLAIN
    links_path = LINKS_PLAIN
    if not links_path.exists():
        return None
    lines = [l for l in links_path.read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')]
    return len(lines)


def _status_auth() -> tuple[str, str, bool]:
    """Return (admin_token, upload_token, remote_writes_unprotected)."""
    admin_token = os.environ.get('BOOKCHIVE_ADMIN_TOKEN', '')
    upload_token = os.environ.get('BOOKCHIVE_UPLOAD_TOKEN', '')
    allow_remote = os.environ.get('BOOKCHIVE_ALLOW_REMOTE_WRITES', '') == '1'
    remote_unprotected = bool(not admin_token and allow_remote)
    return admin_token, upload_token, remote_unprotected


def _print_recently_added(recent_items: list) -> None:
    if not recent_items:
        return
    print(f'\n  Recently added:')
    for b in recent_items:
        mtime = time.strftime('%Y-%m-%d', time.localtime(b.get('modified') or 0))
        title = (b.get('series_title') or b.get('title') or b.get('id') or '')[:38]
        if len(b.get('series_title') or b.get('title') or '') > 38:
            title += '…'
        print(f'    {mtime}  {title}')


def _print_auth_status(admin_token: str, upload_token: str, remote_unprotected: bool) -> None:
    print(f'\n  Auth:')
    print(f'    ADMIN_TOKEN   : {"[SET]" if admin_token else warn("not set")}')
    print(f'    UPLOAD_TOKEN  : {"[SET]" if upload_token else "not set"}')
    if remote_unprotected:
        print(f'    {warn("ALLOW_REMOTE_WRITES=1 — remote mutations unprotected!")}')
    elif not admin_token:
        print(f'    Remote mutations: loopback-only (safe default)')


def _cmd_status(args: list[str] | None = None, *, root: "Path | None" = None) -> None:
    """Print library status summary."""
    print(head('\n─── BookChive Status ────────────────────────────────'))

    raw_count, raw_size = _status_raw_files()
    print(f'  Raw files  : {raw_count:>5}  ({_fmt_size(raw_size)})')

    lib_count, lib_chars, recent_items = _status_library()
    # rough size estimate: ~1 KB per 800 chars of text + 3 KB overhead per book
    lib_size_est = lib_chars // 800 * 1024 + lib_count * 3072
    print(f'  Library    : {lib_count:>5}  (~{_fmt_size(lib_size_est)} est.)')

    _print_recently_added(recent_items)  # from index, no filesystem scan

    trash_count = _status_trash()
    print(f'\n  Trash      : {trash_count:>5}  items')

    db_size = _status_db_size()
    if db_size:
        print(f'  bookchive.db : {lib_count} entries  ({db_size})')

    links_pending = _status_links_pending()
    if links_pending is not None:
        print(f'  links.txt  : {links_pending:>5}  URL(s) pending')
    links_pending = links_pending or 0

    admin_token, upload_token, remote_unprotected = _status_auth()  # 인증 상태
    _print_auth_status(admin_token, upload_token, remote_unprotected)

    print(head('─' * 52 + '\n'))

    # Machine-readable summary for the Admin web UI -- the human-oriented
    # print()s above use MB/padding formatting not meant for programmatic
    # parsing, so the UI would otherwise have to regex-scrape terminal text.
    # See DEVLOG [Cleaning P14].
    print('[STATUS_JSON]' + json.dumps({
        'rawFiles': raw_count,
        'rawSizeBytes': raw_size,
        'libraryCount': lib_count,
        'librarySizeEstBytes': lib_size_est,
        'trashCount': trash_count,
        'linksPending': links_pending,
        'adminTokenSet': bool(admin_token),
        'uploadTokenSet': bool(upload_token),
        'remoteWritesUnprotected': remote_unprotected,
        'recentlyAdded': [
            {
                'date': time.strftime('%Y-%m-%d', time.localtime(b.get('modified') or 0)),
                'title': (b.get('series_title') or b.get('title') or b.get('id') or ''),
            }
            for b in recent_items
        ],
    }, ensure_ascii=False))


# ── Command handlers (one function per command) ───────────────────────────────



def _parse_ids(args: list[str]) -> list[str] | None:
    for a in args:
        if a.startswith("--ids="):
            ids = [x.strip() for x in a[6:].split(",") if x.strip()]
            return ids if ids else None
    return None






def _cmd_rebuild(args: list[str]) -> None:
    ids = _parse_ids(args)
    pbar, cb = _make_tqdm_callback('rebuild')
    _rebuild_all(only_changed=True, ids=ids, progress_callback=cb)
    if pbar is not None: pbar.close()


def _cmd_rebuild_all(args: list[str]) -> None:
    ids = _parse_ids(args)
    pbar, cb = _make_tqdm_callback('rebuild-all')
    _rebuild_all(force=True, ids=ids, progress_callback=cb)
    if pbar is not None: pbar.close()


def _cmd_sync_index(args: list[str]) -> None:
    from core.index_ops import sync_library_index
    result = sync_library_index()
    print(f"[INDEX] refreshed ({result.documents} documents from {result.items} items)")


def _cmd_file(args: list[str]) -> None:
    if not args:
        print("Usage: python manage.py file <file_id> [--rebuild-only]")
        return
    _rebuild_all(ids=[args[0]], force=True)        # ids= scopes the index refresh to this file


def _cmd_edit(args: list[str]) -> None:
    from core.overrides import add_highlight, remove_override_key, save_override, toggle_bookmark
    if len(args) < 2:
        print("Usage: python manage.py edit <file_id> key value")
        print("       python manage.py edit <file_id> --remove key")
        print("       python manage.py edit <file_id> --toggle-bookmark")
        print("       python manage.py edit <file_id> --clear-highlights")
        return
    fid = args[0]
    if args[1] == "--remove":
        if len(args) < 3:
            print("Usage: python manage.py edit <file_id> --remove key")
            return
        saved = remove_override_key(fid, args[2])
    elif args[1] == "--toggle-bookmark":
        saved = toggle_bookmark(fid)
    elif args[1] == "--clear-highlights":
        saved = save_override(fid, {"highlights": []})
    elif args[1] == "highlight":
        if len(args) < 3:
            print("Usage: python manage.py edit <file_id> highlight '{\"start\":1,\"end\":2,\"text\":\"...\"}'")
            return
        saved = add_highlight(fid, json.loads(args[2]))
    else:
        if len(args) < 3:
            print("Usage: python manage.py edit <file_id> key value")
            return
        key = args[1]
        raw = " ".join(args[2:])
        value = _parse_edit_value(raw)
        saved = save_override(fid, {key: value})
    print(json.dumps(saved, ensure_ascii=False, indent=2))




def _cmd_push_r2(args: list[str]) -> None:
    from cloudflare_sync import push_all_books_to_r2
    _force = '--force' in args
    _limit = next((int(v) for v in args if v.isdigit()), 0)
    _workers = _option_int(args, '--workers', 10)
    _r2_result = push_all_books_to_r2(limit=_limit, workers=_workers, skip_existing=not _force)
    if _r2_result.get('reason') == 'no_token':
        sys.exit(1)
    if _r2_result.get('errors', 0) > 0:
        print(f"[push-r2] finished with {_r2_result['errors']} error(s)")
        sys.exit(1)


def _cmd_sync_mobile(args: list[str]) -> None:
    """Make the phone see the current library without app.py running.

    R2 bodies first, then the D1 book list: the list is what the mobile app
    renders, so it must never reference a book whose body is not in R2 yet.
    """
    from core.sync_mobile import run_sync_mobile
    result = run_sync_mobile(workers=_option_int(args, '--workers', 10), full='--full' in args)
    if result.reason == 'no_token':
        sys.exit(1)
    print(f"[sync-mobile] done in {result.seconds:.1f}s")
    if result.errors > 0:
        print(f"[sync-mobile] R2 finished with {result.errors} error(s); rerun to retry")
        sys.exit(1)


def _cmd_prune_r2(args: list[str]) -> None:
    """Delete R2 book bodies whose id is no longer a library book (dry-run unless --apply)."""
    from cloudflare_sync import prune_r2_orphans
    out = prune_r2_orphans(
        apply='--apply' in args, limit=_option_int(args, '--limit', 0), force='--force' in args,
    )
    if out['refused']:
        print(f"[prune-r2] refused: {out['refused']}")
        sys.exit(1)
    print(f"[prune-r2] {len(out['orphans'])} orphan object(s) in R2"
          + (f"; deleted {out['deleted']}, {out['errors']} error(s)" if '--apply' in args else " (dry-run: add --apply to delete)"))
    for book_id in out['orphans'][:10]:
        print(f"  {book_id}")
    if out['errors']:
        sys.exit(1)


def _cmd_sync_watch(args: list[str]) -> None:
    """Keep the phone current automatically: watch the library and run the same
    sync as `sync-mobile` whenever it changes. Ctrl+C to stop."""
    if '--status' in args:
        from core.settings import SYNC_WATCH_STATUS_FILE
        from core.sync_watch import watcher_health
        health = watcher_health(SYNC_WATCH_STATUS_FILE)
        print(f"[sync-watch] {health['message']}")
        sys.exit(0 if health['state'] in ('running', 'failing') else 1)
    from core.settings import LOG_DIR
    from core.sync_watch import attach_log_if_headless, run_sync_watch
    sys.stdout, sys.stderr = attach_log_if_headless(LOG_DIR / 'sync_watch.log', sys.stdout, sys.stderr)
    sys.exit(run_sync_watch(
        poll=float(_option_int(args, '--poll', 5)),
        debounce=float(_option_int(args, '--debounce', 10)),
        workers=_option_int(args, '--workers', 10),
        once='--once' in args,
    ))


def _cmd_relink_annotations(args: list[str]) -> None:
    """Highlights of books that left the library follow their text into the file that holds it now.
    --misfiled: audit every stored highlight against its home book instead (dry-run; --apply moves / re-keys)."""
    from collections import Counter
    from core import annotation_relink as relink
    from core.settings import LOG_DIR

    if '--misfiled' in args:
        from core import annotation_homes
        report = LOG_DIR / f"annotation_homes_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        counts = annotation_homes.audit(apply='--apply' in args, report=report)
        print(f"[homes] {counts}")
        print(f"[homes] report: {report}")
        if '--apply' not in args:
            print('[homes] dry-run; nothing changed. Re-run with --apply to move / re-key the "move" and "rekey" ones.')
        return

    ids_arg = _option_value(args, '--ids')
    orphans = relink.find_orphans(set(ids_arg.split(',')) if ids_arg else None)
    limit = _option_int(args, '--limit', 0)
    if limit:
        orphans = dict(list(orphans.items())[:limit])
    candidates, chapter_info, close = relink.library_lookups()
    try:
        plans = relink.plan_relink(orphans, candidates, chapter_info)
    finally:
        close()

    stamp = time.strftime('%Y%m%d_%H%M%S')
    report = LOG_DIR / f'relink_annotations_{stamp}.txt'
    report.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"{p.reason:16} {p.old_id} ch={p.entry.get('chapter')} -> "
        + (f"{p.target.file_id} ch={p.target.chapter} ({p.target.title})" if p.target else '-')
        + f" :: {str(p.entry.get('selected_text') or '')[:30]!r}"
        for p in plans
    ]
    report.write_text(os.linesep.join(lines), encoding='utf-8')
    counts = Counter(p.reason for p in plans)
    print(f"[relink] {len(orphans)} orphan book(s), {len(plans)} highlight(s): {dict(counts)}")
    print(f"[relink] report: {report}")
    if '--apply' not in args:
        print('[relink] dry-run; nothing changed. Re-run with --apply to move the "ok" ones.')
        return

    backup = relink.backup_dir_now()
    result = relink.apply_plans(plans, backup, push=relink.cloud_push)
    print(f"[relink] {result}; originals backed up in {backup}")
    if '--prune' in args:
        pruned = relink.prune_orphans(relink.backup_dir_now().with_name('annotation_prune_' + time.strftime('%Y%m%d_%H%M%S')))
        print(f"[relink] pruned the annotations of {pruned['books']} orphan book(s): {pruned['removed']} removed (backed up in data/backup/annotation_prune_*)")


def _cmd_prune_series(args: list[str]) -> None:
    """Series files with no books left. Derived ones are deleted with --apply (backed up); hand-made ones stay."""
    from core import series_prune

    plan = series_prune.plan_prune()
    for row in plan.delete:
        print(f"[series] delete  {row['id']:34} {row['author']} / {row['title']}  (saved {row['updated_at'][:10] or '?'})")
    for row in plan.keep_user:
        print(f"[series] keep    {row['id']:34} {row['author']} / {row['title']}  (hand-made)")
    print(f"[series] {len(plan.delete)} to delete, {len(plan.keep_user)} hand-made kept")
    if '--apply' not in args:
        print('[series] dry-run; nothing changed. Re-run with --apply to delete.')
        return
    backup = series_prune.BACKUP_DIR / f"series_prune_{time.strftime('%Y%m%d_%H%M%S')}"
    print(f"[series] deleted {series_prune.apply_prune(plan, backup)}; originals in {backup}")


def _relink_after_split() -> None:
    from core.annotation_relink import relink_due
    relink_due(force=True)


def _cmd_split(args: list[str]) -> None:
    if not args:
        print("Usage: python manage.py split <file_id> [--apply] [--rebuild]")
        return
    fid = args[0]
    flags = args[1:]
    from scripts.split_series import split_series
    created = split_series(fid, dry_run="--apply" not in flags)
    if created and "--apply" in flags and "--rebuild" in flags:
        from scripts.rebuild_helpers import rebuild_ids
        rebuild_ids(created)
        _relink_after_split()


def _cmd_split_all(args: list[str]) -> None:
    flags = args
    from scripts.split_all_mixed import split_all_mixed
    created = split_all_mixed(dry_run="--apply" not in flags)
    if created and "--apply" in flags and "--rebuild" in flags:
        from scripts.rebuild_helpers import rebuild_ids
        rebuild_ids(created)
        _relink_after_split()


def _cmd_trash(args: list[str]) -> None:
    sub = args[0] if args else "list"
    if sub == "list":
        from core.settings import TRASH_DIR
        from datetime import datetime, timedelta
        if not TRASH_DIR.exists() or not any(TRASH_DIR.iterdir()):
            print("(trash is empty)")
        else:
            total = 0
            for day_dir in sorted(TRASH_DIR.iterdir(), reverse=True):
                if not day_dir.is_dir():
                    continue
                try:
                    day_dt = datetime.strptime(day_dir.name, "%Y-%m-%d")
                except ValueError:
                    continue
                expire = (day_dt + timedelta(days=30)).strftime("%Y-%m-%d")
                entries = list(day_dir.iterdir())
                print(f"\n  {day_dir.name}  (expires: {expire})")
                for e in sorted(entries):
                    print(f"    {e.name}")
                    total += 1
            print(f"\n  total {total}")
    elif sub == "purge":
        from api.trash import _purge_old_trash
        removed = _purge_old_trash()
        print(f"[PURGE] {removed} expired entries deleted")
    elif sub == "restore":
        if len(args) < 2:
            print("Usage: python manage.py trash restore <id>")
            return
        book_id = args[1]
        from core.trash_ops import restore_book
        result = restore_book(book_id)
        if not result.ok:
            print(f"[FAIL] {result.message}")
            return
        for warning in result.warnings:
            print(warn(warning))
        print(f"[RESTORED] {book_id}")
    else:
        print(f"Unknown trash subcommand: {sub}")
        print("  trash list | trash purge | trash restore <id>")


def _cmd_delete(args: list[str]) -> None:
    if not args:
        print("Usage: python manage.py delete <book_id>")
        return
    book_id = args[0]
    from core.trash_ops import trash_book
    result = trash_book(book_id)
    if not result.ok:
        print(f"[FAIL] {result.message}")
        return
    for warning in result.warnings:
        print(warn(warning))
    print(f"[TRASHED] {book_id}  → {result.trashed_path}")
    print(f"  Restore: python manage.py trash restore {book_id}")


def _cmd_consolidate(args: list[str]) -> None:
    from scripts.consolidate_series import build_consolidation_plan, consolidate_by_ids
    apply = "--apply" in args
    ids_arg = _option_value(args, "--ids", "")
    ids = [v.strip() for v in ids_arg.split(",") if v.strip()] if ids_arg else []

    if apply:
        if not ids:
            print("[FAIL] --apply requires --ids (explicit file_id list) — whole-library "
                  "auto-scan-and-apply was removed, see DEVLOG dated log 2026-07-28.")
            print("Run without --apply first to see candidate groups and their entryIds.")
            return
        result = consolidate_by_ids(ids, apply=True)
        suffix = " (already registered / not enough entries)" if result.get("already_done") else ""
        if result.get("index_cleanup_failed"):
            suffix += " [WARN: index cleanup failed, may resurface as a suggestion]"
        print(f"[applied] registered={result.get('merged', 0)}{suffix}")
        return

    plan = build_consolidation_plan(filter_series=_option_value(args, "--series"),
                                    filter_author=_option_value(args, "--author"))
    for item in plan.get("items") or []:
        print(f"[PLAN] {item['title']}: {item['summary']}  entryIds={','.join(item['before']['entryIds'])}")
    print(f"[dry-run] {len(plan.get('items') or [])} series candidates")


def _cmd_clean_dupes(args: list[str]) -> None:
    from scripts.clean_duplicate_library import clean_duplicate_library
    apply = "--apply" in args
    groups, moved = clean_duplicate_library(apply=apply,
                                            include_singletons="--include-singletons" in args)
    print(f"[{'applied' if apply else 'dry-run'}] duplicate_groups={groups}, duplicates_to_dirty={moved}")


def _cmd_dirty(args: list[str]) -> None:
    if not args:
        print("Usage: python manage.py dirty <file_id> [--no-queue]")
        return
    from scripts.dirty_library import mark_library_dirty
    mark_library_dirty(args[0], queue="--no-queue" not in args[1:])


def _cmd_audit_dirty(args: list[str]) -> None:
    from scripts.audit_dirty_entities import audit_dirty
    limit = _option_int(args, "--limit", 0)
    category = _option_value(args, "--category", "") or ""
    results = audit_dirty(limit=limit)
    by_category: dict[str, list] = {}
    for r in results:
        by_category.setdefault(r.category, []).append(r)
    print(f"[audit-dirty] scanned {len(results)} dirty/ directories")
    for cat, items in sorted(by_category.items(), key=lambda kv: -len(kv[1])):
        print(f"  {cat}: {len(items)}")
    if category:
        print(f"\n--- {category} ---")
        for r in by_category.get(category, []):
            print(f"{r.file_id}\t{r.chapter_count} ch\t{r.title}")


def _cmd_audit_raw_mismatch(args: list[str]) -> None:
    from scripts.audit_library_raw_mismatch import audit_raw_mismatch
    limit = _option_int(args, "--limit", 0)
    results = audit_raw_mismatch(limit=limit)
    consolidated_n = sum(1 for r in results if r.consolidated)
    print(f"[audit-raw-mismatch] scanned library/, {len(results)} entries have no matching raw/<id> file")
    print(f"  of those, {consolidated_n} carry consolidated.flag (expected -- old-style merged-range "
          f"IDs from many originally-separate raw files, none matching the synthesized combined ID)")
    print(f"  remaining {len(results) - consolidated_n} are candidates for the 1000006-style ID-scheme drift")
    for r in results:
        if not r.consolidated:
            print(f"  {r.file_id}\t{r.chapter_count} ch\t{r.title}")


def _cmd_rebuild_series_index(args: list[str]) -> None:
    from scripts.rebuild_series_index import rebuild as _rebuild_series
    _rebuild_series(dry_run="--apply" not in args, merge="--merge" in args)


def _cmd_refresh_names(args: list[str]) -> None:
    from scripts.refresh_library_names import refresh_library_names
    refresh_library_names()


def _cmd_full_rebuild(args: list[str]) -> None:
    from scripts.full_rebuild import run_full_rebuild
    raise SystemExit(run_full_rebuild(apply="--apply" in args,
                                     reason=_option_value(args, "--reason", "full library rebuild")))


def _cmd_reprocess_pending(args: list[str]) -> None:
    from scripts.reprocess_pending import reprocess_pending
    apply = "--apply" in args
    limit = _option_int(args, "--limit", 0)
    ids = _positionals(args, {"--limit"}) or None
    result = reprocess_pending(apply=apply, limit=limit, ids=ids)
    mode = "APPLY" if apply else "DRY-RUN"
    print(f"[{mode}] reprocessed={len(result['reprocessed'])} "
          f"missing_raw={len(result['missing_raw'])} failed={len(result['failed'])}")


def _cmd_import(args: list[str]) -> None:
    from scripts.import_manual_files import import_manual_files, DEFAULT_INPUT_DIR
    from pathlib import Path
    positionals = _positionals(args, {"--limit"})
    source = positionals[0] if positionals else str(DEFAULT_INPUT_DIR)
    apply = "--apply" in args
    summary = import_manual_files(Path(source), apply=apply, limit=_option_int(args, "--limit", 0))
    mode = "DONE" if apply else "DRY-RUN"
    print(f"[{mode}] scanned={summary['scanned']} imported={summary['imported']} skipped={summary['skipped']}")


def _cmd_split_anthology(args: list[str]) -> None:
    if not args:
        print("Usage: python manage.py split-anthology <file_id> [--apply] [--rebuild]")
        return
    from scripts.split_anthology import split_anthology, rebuild_for_ids
    fid = args[0]
    flags = args[1:]
    dry = "--apply" not in flags
    created = split_anthology(fid, dry_run=dry)
    if created and not dry:
        print(f"\n생성된 파일: {created}")
        if "--rebuild" in flags:
            rebuild_for_ids(created)
            _relink_after_split()


def _cmd_fandom(args: list[str]) -> None:
    sub = args[0] if args else "list"
    rest = args[1:]
    if sub == "list":
        from organize import fandom_list
        fandom_list(rest[0] if rest else '')
    elif sub == "add-pairing":
        if len(rest) < 3:
            print("Usage: python manage.py fandom add-pairing <fandom> <pairing_name> <member1> <member2> ...")
            print("Example: python manage.py fandom add-pairing SAMPLE*BAND 갑권 김하나 이두리")
            return
        from organize import fandom_add_pairing
        fandom_add_pairing(rest[0], rest[1], rest[2:])
    elif sub == "remove-pairing":
        if len(rest) < 2:
            print("Usage: python manage.py fandom remove-pairing <fandom> <pairing_name>")
            return
        from organize import fandom_remove_pairing
        fandom_remove_pairing(rest[0], rest[1])
    elif sub == "detect":
        from organize import run_detect_fandom
        run_detect_fandom(dry_run="--dry" in rest, min_confidence='low' if "--low" in rest else 'medium')
    else:
        print(f"Unknown fandom subcommand: {sub}")
        print("  fandom list [<name>]")
        print("  fandom add-pairing <fandom> <pairing> <member1> <member2> ...")
        print("  fandom remove-pairing <fandom> <pairing>")
        print("  fandom detect [--dry] [--low]")


def _cmd_cleanup_chapters(args: list[str]) -> None:
    from scripts.cleanup_chapters_plan import build_cleanup_chapters_plan, apply_cleanup_chapters
    apply = "--apply" in args
    try:
        limit = _option_int(args, "--limit", 0)
    except ValueError:
        print("[FAIL] --limit must be an integer")
        return
    positionals = _positionals(args, {"--limit"})
    book_id = positionals[0] if positionals else None

    if apply:
        if book_id:
            changed_files, total_removed = apply_cleanup_chapters({book_id})
        else:
            changed_files, total_removed = apply_cleanup_chapters(limit=max(0, limit))
    else:
        plan = build_cleanup_chapters_plan(book_id, limit=max(0, limit))
        for warning in plan.get("warnings") or []:
            print(f"[WARN] {warning}")
        changed_files = len(plan.get("items") or [])
        total_removed = 0
        for item in plan.get("items") or []:
            removed = int((item.get("after") or {}).get("removed") or 0)
            print(f"[HAS-DUPES] {item.get('targetId')}  removed={removed}")
            total_removed += removed

    mode = "APPLIED" if apply else "DRY-RUN"
    print(f"\n[{mode}] files_with_dupes={changed_files}  chapters_removed={total_removed}")
    if not apply and changed_files:
        print("  Run with --apply to fix.")


# ── Dispatch table ────────────────────────────────────────────────────────────

_DISPATCH: dict[str, object] = {
    'rebuild':              _cmd_rebuild,
    'rebuild-all':          _cmd_rebuild_all,
    'sync-index':           _cmd_sync_index,
    'file':                 _cmd_file,
    'edit':                 _cmd_edit,
    'push-r2':              _cmd_push_r2,
    'sync-mobile':          _cmd_sync_mobile,
    'sync-watch':           _cmd_sync_watch,
    'prune-r2':             _cmd_prune_r2,
    'relink-annotations':   _cmd_relink_annotations,
    'prune-series':         _cmd_prune_series,
    'split':              _cmd_split,
    'split-all':            _cmd_split_all,
    'trash':                _cmd_trash,
    'delete':               _cmd_delete,
    'consolidate':          _cmd_consolidate,
    'clean-dupes':          _cmd_clean_dupes,
    'dirty':                _cmd_dirty,
    'audit-dirty':          _cmd_audit_dirty,
    'audit-raw-mismatch':   _cmd_audit_raw_mismatch,
    'rebuild-series-index': _cmd_rebuild_series_index,
    'refresh-names':        _cmd_refresh_names,
    'full-rebuild':         _cmd_full_rebuild,
    'reprocess-pending':    _cmd_reprocess_pending,
    'import':               _cmd_import,
    'split-anthology':      _cmd_split_anthology,
    'fandom':               _cmd_fandom,
    'status':               _cmd_status,
    'cleanup-chapters':     _cmd_cleanup_chapters,
}


_LIBRARY_MUTATING_COMMANDS = {
    'crawl', 'recrawl', 'recrawl-all', 'rebuild', 'rebuild-all', 'consolidate', 'reprocess-pending',
    # Audited 2026-08-03 (devlogs/TODO.md [Cleaning]): every _DISPATCH command
    # whose handler can write to library/ under some argument combination was
    # missing here -- opt-in-by-comment had already been forgotten once.
    # `dirty`/`refresh-names` mutate unconditionally; the rest gate on
    # --apply (dry-run by default). `edit` is deliberately NOT here -- it
    # only writes to overrides/, which syncs via a separate annotation-push
    # path, not push_books()/index.json.
    'file', 'split', 'split-all', 'clean-dupes',
    'dirty', 'rebuild-series-index',
    'refresh-names', 'full-rebuild', 'import', 'split-anthology', 'fandom',
    'cleanup-chapters',
    # recrawl-view-counts only rewrites raw stats: blocks; with --rebuild
    # (how the Admin Ops button runs it) it also regenerates library/ +
    # index.json, so the D1 push must follow. Without --rebuild the push
    # is a harmless no-op (index.json unchanged).
    'recrawl-view-counts',
}


def _push_books_after_cli() -> None:
    """crawl/recrawl/rebuild/consolidate 등으로 라이브러리가 바뀐 뒤 D1에 push.

    Admin UI의 몇몇 버튼에만 push가 배선돼 있어 CLI 경로로 크롤/재구축하면
    your-domain.example이 계속 뒤처지던 문제(DEVLOG [Sync P1] 슬라이스 A)를 고치는
    중앙 배선 지점 — 새 명령을 추가할 때 여기 _LIBRARY_MUTATING_COMMANDS에
    넣는 것만 기억하면 되고, 각 커맨드 함수 안에 개별로 push를 심지 않아도 된다.
    wait=True로 블록 — manage.py는 명령이 끝나면 프로세스가 바로 죽어서
    push_books()의 데몬 스레드가 못 끝내고 함께 죽는다.
    """
    try:
        from api.cloud_sync import _push_books_if_enabled
        _push_books_if_enabled(wait=True)
    except Exception as e:
        print(f"[cf_sync] push_books failed: {e}")


def main() -> None:
    if len(sys.argv) < 2:
        _print_help()
        return
    cmd = sys.argv[1]
    if cmd in _SCRIPT_COMMANDS:
        _run_script_command(cmd, sys.argv[2:])
        if cmd in _LIBRARY_MUTATING_COMMANDS:
            _push_books_after_cli()
        return
    handler = _DISPATCH.get(cmd)
    if handler is None:
        print(f"Unknown command: {cmd}")
        print("  python manage.py  (run without arguments for full help)")
        sys.exit(1)
    handler(sys.argv[2:])  # type: ignore[call-arg]
    if cmd in _LIBRARY_MUTATING_COMMANDS:
        _push_books_after_cli()


if __name__ == "__main__":
    main()
