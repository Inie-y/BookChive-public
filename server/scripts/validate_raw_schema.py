"""
SCRIPT_CLASS: validation/audit
DESTRUCTIVE: no (read-only; writes no files)
DRY_RUN_DEFAULT: n/a (report-only)
MANAGE_REGISTERED: yes — manage.py validate-schema

Audit all raw/*.txt files against the canonical schema.

Usage:
    python scripts/validate_raw_schema.py
    python scripts/validate_raw_schema.py --limit 200          # only the first 200 raw files
    python scripts/validate_raw_schema.py --fix-source-type   # infer source_type from filename when missing

Also prints the MINIMUM-fields report (core.schema.SOURCE_MINIMUM): per source, which works lack what the tools
need, and which raw files never became a library entry.

Output:
    Prints summary to stdout.
    Writes detailed report to scripts/raw_schema_report.txt
"""

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from core.raw_metadata import split_front_matter
from core.schema import PROBLEM_CONSEQUENCE, check_minimum, source_kind, validate_raw_front_matter
from core.settings import LIBRARY_DIR, RAW_DIR

# Map filename prefix → source_type for files that don't have source_type in meta
_PREFIX_MAP = {
    'postype_': 'postype',
    'joara_':   'joara',
    'dc_':      'dcinside',
    'twitter_': 'twitter',
}


def _infer_source_type(path: pathlib.Path, meta: dict) -> str:
    st = str(meta.get('source_type') or '').strip().lower()
    if st:
        return st
    for prefix, platform in _PREFIX_MAP.items():
        if path.name.lower().startswith(prefix):
            return platform
    return ''


def audit_minimum(raw_dir: pathlib.Path, library_dir: pathlib.Path, limit: int | None = None) -> dict:
    """The minimum-fields audit: {kind: {problem: [file_id, ...]}} plus the raw files with no library entry.

    X thread files (tw_*.thread.txt) are not library entries by design and are left out of "unbuilt"."""
    by_kind: dict[str, dict[str, list[str]]] = {}
    unbuilt: dict[str, list[str]] = {}
    built = {p.name for p in library_dir.iterdir()} if library_dir.is_dir() else set()
    files = sorted(raw_dir.glob('*.txt'))
    for path in files[:limit] if limit else files:
        file_id = path.stem
        try:
            meta, body = split_front_matter(path.read_text(encoding='utf-8', errors='replace'))
        except OSError:
            continue
        kind = source_kind(file_id, meta) or 'other'
        for problem in check_minimum({**meta, 'file_id': meta.get('file_id') or file_id, 'body': body}, kind):
            by_kind.setdefault(kind, {}).setdefault(problem, []).append(file_id)
        if kind != 'twitter' and file_id not in built:
            unbuilt.setdefault(kind, []).append(file_id)
    return {'by_kind': by_kind, 'unbuilt': unbuilt, 'scanned': len(files[:limit] if limit else files)}


def print_minimum_report(report: dict) -> None:
    print(f"\n=== Minimum fields by source (scanned {report['scanned']} raw files) ===")
    if not report['by_kind'] and not report['unbuilt']:
        print('  every scanned work has its minimum fields and a library entry')
    for kind in sorted(report['by_kind']):
        print(f'  [{kind}]')
        for problem, ids in sorted(report['by_kind'][kind].items(), key=lambda kv: -len(kv[1])):
            print(f"    {len(ids):5d}  {problem} -- {PROBLEM_CONSEQUENCE.get(problem, '')}   e.g. {', '.join(ids[:2])}")
    for kind in sorted(report['unbuilt']):
        ids = report['unbuilt'][kind]
        print(f"  [{kind}] {len(ids):5d} raw file(s) with NO library entry (invisible everywhere)   e.g. {', '.join(ids[:2])}")
    if report['unbuilt']:
        print('  -> run: python manage.py sync-index   (stop app.py / watcher / crawl first: SQLite has one writer)')


def audit_all(raw_dir: pathlib.Path, limit: int | None = None) -> list[dict]:
    results = []
    paths = sorted(raw_dir.glob('*.txt'))
    for path in (paths[:limit] if limit else paths):
        if path.name == 'output_index.json':
            continue
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except Exception as exc:
            results.append({'path': path, 'violations': [f'read error: {exc}']})
            continue
        meta, _ = split_front_matter(text)
        st = _infer_source_type(path, meta)
        violations = validate_raw_front_matter(meta, source_type=st)
        results.append({'path': path, 'meta': meta, 'source_type': st, 'violations': violations})
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description='Audit raw schema compliance')
    parser.add_argument('--limit', type=int, default=None, help='scan only the first N raw files')
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')   # file names with emoji / Hangul under a cp949 console

    print(f'Scanning {RAW_DIR} ...')
    results = audit_all(RAW_DIR, args.limit)

    total = len(results)
    clean = sum(1 for r in results if not r['violations'])
    dirty = total - clean

    # Group violations by type
    violation_counts: dict[str, int] = {}
    for r in results:
        for v in r.get('violations', []):
            # Normalize: strip the specific value, keep the pattern
            key = v.split(':')[0].strip()
            violation_counts[key] = violation_counts.get(key, 0) + 1

    print(f'\n=== Raw Schema Audit ===')
    print(f'Total files : {total}')
    print(f'Clean       : {clean}')
    print(f'Violations  : {dirty}')

    if violation_counts:
        print('\nViolation types:')
        for vtype, count in sorted(violation_counts.items(), key=lambda x: -x[1]):
            print(f'  {count:4d}  {vtype}')

    minimum = audit_minimum(RAW_DIR, LIBRARY_DIR, args.limit)
    print_minimum_report(minimum)

    # Detailed report
    report_path = pathlib.Path(__file__).parent / 'raw_schema_report.txt'
    lines = [
        f'Raw Schema Audit Report',
        f'Total: {total}  Clean: {clean}  Violations: {dirty}',
        '',
    ]
    for r in results:
        if not r['violations']:
            continue
        lines.append(f'--- {r["path"].name} ---')
        for v in r['violations']:
            lines.append(f'  {v}')
    report_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'\nDetailed report: {report_path}')

    # Print worst offenders (files with most violations)
    worst = sorted(
        [r for r in results if r['violations']],
        key=lambda r: len(r['violations']),
        reverse=True,
    )[:10]
    if worst:
        print('\nTop offenders:')
        for r in worst:
            print(f'  {r["path"].name}: {len(r["violations"])} violation(s)')
            for v in r['violations']:
                print(f'    - {v}')

    # Machine-readable summary for the Admin web UI -- "Total/Clean/Violations"
    # above match none of parseLine()'s done/warn/error keyword heuristics, so
    # this op currently shows nothing useful in the web UI. See DEVLOG [Cleaning P15].
    print('[SCHEMA_JSON]' + json.dumps({
        'total': total,
        'clean': clean,
        'violations': dirty,
        'violationTypes': [
            {'type': vtype, 'count': count}
            for vtype, count in sorted(violation_counts.items(), key=lambda x: -x[1])
        ],
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
