"""Tag/fandom metadata cleanup, split out of organize.py.

Handles the meta/tag maintenance group that runs against raw/ files:
adult-keyword detection, tag recomputation, fandom auto-fill (registry-based
and body-inference), candidate-tag enrichment, empty fandom/pairing
placeholder insertion, and the fandom_registry.json CLI helpers. Pure
metadata transforms plus their own file I/O -- no CLI dispatch here (that
stays in organize.py, same split as crawl.py/crawl_helpers).
"""
import json
import re
from pathlib import Path
import re as _re

from core.enrich import update_tag_memory_for_items
from core.fandom_registry import (
    load_registry as _load_fandom_registry,
    resolve_fandom_and_pairing as _resolve_fandom,
)
from core.file_inventory import text_files
from core.logs import write_missing_log, write_warning_coordinate_log
from core.merge import parse_existing_output
from core.output import _invalidate_parse_cache, backup_existing_file, verify_result
from core.output_render import build_output_text
from core.archive_format import split_on_divider
from core.settings import LOG_DIR, RAW_DIR
from core.tags import normalize_tags
from core.utils import read_text_safely

from organize_helpers.dc_raw_import import _raw_metadata_from_text


def run_inject_meta_fields(dry_run: bool = False):
    """output 파일 YAML 헤더에 fandom: / pairing: 빈 칸이 없으면 추가한다.

    사용자가 직접 값을 채울 수 있도록 placeholder를 삽입하는 준비 명령.
    이미 두 필드가 모두 있는 파일은 건너뛴다.
    """
    _YAML_BLOCK_RE = _re.compile(r'^(---\n)(.*?)(\n---\n)', _re.DOTALL)

    out = Path(RAW_DIR)
    changed = skipped = 0
    for p in sorted(out.glob('*.txt')):
        try:
            text = p.read_text(encoding='utf-8')
        except Exception:
            skipped += 1
            continue

        m = _YAML_BLOCK_RE.match(text)
        if not m:
            skipped += 1
            continue

        yaml_body = m.group(2)
        has_fandom = _re.search(r'(?m)^fandom:', yaml_body) is not None
        has_pairing = _re.search(r'(?m)^pairing:', yaml_body) is not None
        if has_fandom and has_pairing:
            skipped += 1
            continue

        additions = []
        if not has_fandom:
            additions.append('fandom: ""')
        if not has_pairing:
            additions.append('pairing: []')

        new_yaml_body = yaml_body + '\n' + '\n'.join(additions)
        new_text = text[:m.start(2)] + new_yaml_body + text[m.end(2):]

        if dry_run:
            print(f'  [dry] {p.name}  +  {", ".join(additions)}')
        else:
            backup_existing_file(p)
            p.write_text(new_text, encoding='utf-8')
            print(f'  {p.name}  +  {", ".join(additions)}')
        changed += 1

    print(f'\n  {changed}개 파일 수정{"(dry)" if dry_run else ""} / {skipped}개 이미 완비 또는 YAML 없음')


def retag_existing_outputs(dry_run=True, limit=0, include_paths=None):
    paths = text_files(RAW_DIR)
    if include_paths is not None:
        wanted = {str(p) for p in include_paths}
        paths = [p for p in paths if str(p) in wanted or p.name in wanted]
    if limit:
        paths = paths[:int(limit)]

    def _compute(path):
        items = parse_existing_output(path)
        if not items:
            return None
        for item in items:
            item['tags'] = []
            item['candidate_tags'] = []
        old_text = read_text_safely(path) or ''
        old_header = split_on_divider(old_text, maxsplit=1)[0]
        old_tags, old_candidate_tags = [], []
        m = re.search(r'(?m)^(?:Tags|태그):[ \t]*(.+)$', old_header)
        if m:
            old_tags = normalize_tags(re.split(r'\s+', m.group(1)))
        m = re.search(r'(?m)^(?:Candidate tags|후보태그):[ \t]*(.+)$', old_header)
        if m:
            old_candidate_tags = normalize_tags(re.split(r'\s+', m.group(1)))
        result, warnings = build_output_text(items, output_path=path)
        new_header = split_on_divider(result, maxsplit=1)[0]
        new_tags, new_candidate_tags = [], []
        m = re.search(r'(?m)^(?:Tags|태그):[ \t]*(.+)$', new_header)
        if m:
            new_tags = normalize_tags(re.split(r'\s+', m.group(1)))
        m = re.search(r'(?m)^(?:Candidate tags|후보태그):[ \t]*(.+)$', new_header)
        if m:
            new_candidate_tags = normalize_tags(re.split(r'\s+', m.group(1)))
        return path, items, result, warnings, old_text, old_tags, old_candidate_tags, new_tags, new_candidate_tags

    computed = []
    for p in paths:
        r = _compute(p)
        if r:
            computed.append(r)

    reports = []
    for path, items, result, warnings, old_text, old_tags, old_cands, new_tags, new_cands in computed:
        changed = result != old_text
        if changed and not dry_run:
            backup_existing_file(path)
            path.write_text(result, encoding='utf-8')
            _invalidate_parse_cache(path)
            update_tag_memory_for_items(items)
            write_missing_log(path, warnings)
            write_warning_coordinate_log(path, result, verify_result(result) + warnings)
        if changed:
            reports.append({
                'path': str(path),
                'old_tags': old_tags,
                'old_candidate_tags': old_cands,
                'new_tags': new_tags,
                'new_candidate_tags': new_cands,
                'applied': not dry_run,
            })

    report_path = LOG_DIR / ('retag_output_applied.json' if not dry_run else 'retag_output_preview.json')
    report_path.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding='utf-8')
    return report_path, reports


def _extract_pairing_names_from_yaml(header_block: str) -> list[str]:
    """YAML 헤더 블록에서 pairing 목록을 추출한다."""
    pairing_names: list[str] = []
    inline = re.search(r'^pairing:\s*\[([^\]]*)\]', header_block, re.MULTILINE)
    if inline:
        for item in re.split(r',\s*', inline.group(1)):
            v = item.strip().strip("\"'")
            if v:
                pairing_names.append(v)
    else:
        block = re.search(r'^pairing:\s*\n((?:[ \t]+-[^\n]*\n?)*)', header_block, re.MULTILINE)
        if block:
            for item in re.findall(r'^\s+-\s+(.+)$', block.group(1), re.MULTILINE):
                v = item.strip().strip("\"'")
                if v:
                    pairing_names.append(v)
    return pairing_names


def _scan_text_for_registry(search_text: str, registry: dict) -> tuple[str, list[str]]:
    """검색 텍스트에서 레지스트리의 알려진 pairing명·fandom명·aliases를 스캔한다."""
    best_fandom = ''
    best_score = 0
    best_pairings: list[str] = []
    for canonical, data in registry.items():
        score = 0
        matched_pairings: list[str] = []
        for p in data.get('pairings', []):
            pname = p['name']
            if pname and pname in search_text:
                score += 2
                matched_pairings.append(pname)
        if canonical in search_text:
            score += 1
        for alias in data.get('aliases', []):
            if alias and alias in search_text:
                score += 1
                break
        if score > best_score:
            best_score = score
            best_fandom = canonical
            best_pairings = matched_pairings
    if best_score == 0:
        return '', []
    return best_fandom, best_pairings


def fill_fandom_in_outputs(dry_run=False, progress_callback=None, include_paths=None, return_reports: bool = False, limit: int = 0):
    """output/*.txt 파일을 순회하며 fandom/pairing이 비어 있는 경우를 채운다.
    이미 fandom이 기록된 파일은 건드리지 않는다.
    Returns: (검사한 파일 수, 업데이트한 파일 수)
    """
    registry = _load_fandom_registry()
    from core.trash_ops import load_excluded_ids
    _excl = load_excluded_ids()
    def _raw_book_id(p: Path) -> str:
        n = p.name
        return n[:-len('.thread.txt')] if n.endswith('.thread.txt') else p.stem
    paths = [p for p in sorted(Path(RAW_DIR).glob('*.txt')) if _raw_book_id(p) not in _excl]
    if include_paths is not None:
        wanted = {str(p) for p in include_paths}
        paths = [p for p in paths if str(p) in wanted or p.name in wanted]
    if limit:
        paths = paths[:int(limit)]
    total = len(paths)
    updated = 0
    reports = []
    for i, path in enumerate(paths):
        if progress_callback:
            progress_callback(i, total, path.name)
        text = read_text_safely(path)
        if not text or not text.startswith('---'):
            continue
        end = text.find('\n---', 3)
        if end == -1:
            continue
        header_block = text[3:end]
        if re.search(r'^fandom:\s*\S', header_block, re.MULTILINE):
            continue
        pairing_names = _extract_pairing_names_from_yaml(header_block)
        fandom = ''
        extra_pairings: list[str] = []
        if pairing_names:
            fandom, _ = _resolve_fandom(pairing_names, registry)
        if not fandom:
            title_m = re.search(r'^title:\s*"?([^"\n]+)"?', header_block, re.MULTILINE)
            file_title = title_m.group(1).strip() if title_m else ''
            search_text = f'{file_title} {path.stem}'
            fandom, extra_pairings = _scan_text_for_registry(search_text, registry)
        if not fandom:
            continue
        new_header_block = header_block
        if extra_pairings and not pairing_names:
            pairing_yaml = ', '.join(f'"{p}"' for p in extra_pairings)
            new_header_block = new_header_block.rstrip('\n') + f'\npairing: [{pairing_yaml}]\n'
        if re.search(r'^pairing:', new_header_block, re.MULTILINE):
            new_header_block = re.sub(
                r'(^pairing:)',
                f'fandom: "{fandom}"\n\\1',
                new_header_block,
                count=1,
                flags=re.MULTILINE,
            )
        else:
            new_header_block = new_header_block.rstrip('\n') + f'\nfandom: "{fandom}"\n'
        new_text = '---' + new_header_block + text[end:]
        reports.append({
            'path': str(path),
            'file_id': path.stem,
            'fandom': fandom,
            'pairing': extra_pairings if extra_pairings and not pairing_names else pairing_names,
            'applied': not dry_run,
        })
        if not dry_run:
            backup_existing_file(path)
            path.write_text(new_text, encoding='utf-8')
        updated += 1
    if return_reports:
        return total, updated, reports
    return total, updated


def run_detect_fandom(dry_run: bool = False, min_confidence: str = 'medium') -> None:
    """
    raw/ 파일을 스캔해 fandom/pairing을 본문 기반으로 추론한다.
    이미 fandom이 채워진 파일은 건드리지 않는다.

    --dry : 파일 수정 없이 추론 결과만 출력
    --low : confidence=low 파일도 포함 (기본: medium 이상)
    """
    from core.fandom_detector import detect_fandom

    registry = _load_fandom_registry()
    candidates = []
    for scan_dir in (RAW_DIR,):
        for p in sorted(Path(scan_dir).glob('*.txt')):
            try:
                text = p.read_text(encoding='utf-8')
            except Exception:
                continue
            # 이미 fandom 채워진 파일 제외
            header_end = text.find('\n---', 3) if text.startswith('---') else -1
            header = text[3:header_end] if header_end != -1 else ''
            if _re.search(r'^fandom:\s*\S', header, _re.MULTILINE):
                continue
            candidates.append(p)

    if not candidates:
        print('  fandom이 비어있는 파일이 없습니다.')
        return

    order = ['high', 'medium', 'low', 'none']
    threshold = order.index(min_confidence)
    applied = skipped = 0

    for p in candidates:
        try:
            raw_text = p.read_text(encoding='utf-8')
        except Exception:
            raw_text = ''
        title = _raw_metadata_from_text(p, raw_text).get('title', '')
        result = detect_fandom(p, registry, title=title)
        conf = result['confidence']
        if order.index(conf) > threshold or conf == 'none':
            skipped += 1
            continue

        fandom = result['fandom']
        pairing = result['pairing']
        tag = f'[{conf}]'
        print(f'  {tag} {p.name}')
        print(f'         fandom : {fandom}')
        print(f'         pairing: {pairing}')
        print(f'         근거   : {result["reason"]}')

        if dry_run:
            continue

        # YAML 헤더에 fandom/pairing 직접 삽입
        try:
            full_text = p.read_text(encoding='utf-8')
            end = full_text.find('\n---', 3)
            if end == -1:
                continue
            hblock = full_text[3:end]
            # fandom 삽입 (pairing 필드 바로 앞, 없으면 끝)
            pairing_yaml = ', '.join(f'"{m}"' for m in pairing)
            if not _re.search(r'^pairing:\s*\[', hblock, _re.MULTILINE) and pairing:
                hblock = hblock.rstrip('\n') + f'\npairing: [{pairing_yaml}]\n'
            if not _re.search(r'^fandom:', hblock, _re.MULTILINE):
                hblock = _re.sub(
                    r'(^pairing:)',
                    f'fandom: "{fandom}"\n\\1',
                    hblock, count=1, flags=_re.MULTILINE,
                )
                if not _re.search(r'^fandom:', hblock, _re.MULTILINE):
                    hblock = hblock.rstrip('\n') + f'\nfandom: "{fandom}"\n'
            backup_existing_file(p)
            p.write_text('---' + hblock + full_text[end:], encoding='utf-8')
            applied += 1
        except Exception as exc:
            print(f'         [오류] {exc}')

    suffix = ' (dry-run)' if dry_run else ''
    print(f'\n  추론 완료{suffix}: {applied}개 저장 / {skipped}개 신뢰도 부족')


_CAND_TAGS_RE = _re.compile(r'^(candidateTags:\s*)(\[.*?\])', _re.MULTILINE)


def run_enrich_tags(dry_run: bool = True, force: bool = False, min_count: int = 2) -> None:
    """
    output/ 파일에 candidateTags가 비어있으면 fandom_detector로 채운다.
    force=True 면 이미 있는 것도 덮어씀.
    """
    from core.fandom_detector import extract_fanfic_candidate_tags

    registry = _load_fandom_registry()
    from core.trash_ops import load_excluded_ids
    _excl = load_excluded_ids()
    def _raw_book_id(p: Path) -> str:
        n = p.name
        return n[:-len('.thread.txt')] if n.endswith('.thread.txt') else p.stem
    files = [p for p in sorted(Path(RAW_DIR).glob('*.txt')) if _raw_book_id(p) not in _excl]
    filled = skipped = errors = 0

    for p in files:
        try:
            full_text = p.read_text(encoding='utf-8')
        except Exception as exc:
            print(f'  [오류] {p.name}: {exc}')
            errors += 1
            continue

        end = full_text.find('\n---', 3) if full_text.startswith('---') else -1
        if end == -1:
            skipped += 1
            continue

        hblock = full_text[3:end]
        m = _CAND_TAGS_RE.search(hblock)
        existing_val = m.group(2).strip() if m else '[]'
        has_tags = existing_val not in ('[]', '')
        if has_tags and not force:
            skipped += 1
            continue

        tags = extract_fanfic_candidate_tags(p, registry=registry, min_count=min_count)
        if not tags:
            skipped += 1
            continue

        tag_str = '[' + ', '.join(tags) + ']'
        print(f'  {p.name}')
        print(f'    candidate_tags: {tag_str}')

        if dry_run:
            filled += 1
            continue

        if _CAND_TAGS_RE.search(hblock):
            new_hblock = _CAND_TAGS_RE.sub(lambda mo: mo.group(1) + tag_str, hblock, count=1)
        else:
            new_hblock = hblock.rstrip('\n') + f'\ncandidateTags: {tag_str}\n'

        try:
            backup_existing_file(p)
            p.write_text('---' + new_hblock + full_text[end:], encoding='utf-8')
            filled += 1
        except Exception as exc:
            print(f'    [오류] {exc}')
            errors += 1

    suffix = ' (dry-run)' if dry_run else ''
    print(f'\n  enrich-tags{suffix}: {filled}개 채움 / {skipped}개 스킵 / {errors}개 오류')


def format_fandom_fill_summary(total: int, updated: int, dry_run: bool) -> str:
    """fill_fandom_in_outputs 결과를 요약 문자열로 변환한다."""
    action = '미리보기' if dry_run else '적용'
    return f'팬덤 자동 채우기 {action}: 검사 {total}개 파일 중 {updated}개 업데이트'


def fandom_list(fandom_filter: str = '') -> None:
    """Print fandom registry contents. Optionally filter by fandom name."""
    from core.fandom_registry import load_registry
    registry = load_registry()
    if not registry:
        print('  (registry empty)')
        return
    for canonical, data in sorted(registry.items()):
        if fandom_filter and fandom_filter.lower() not in canonical.lower():
            continue
        aliases = data.get('aliases', [])
        pairings = data.get('pairings', [])
        print(f'\n{canonical}')
        if aliases:
            print(f'  aliases  : {", ".join(aliases)}')
        print(f'  pairings : {len(pairings)}')
        for p in pairings:
            members = ', '.join(p.get('members', []))
            print(f'    {p["name"]:10s}  {members}')


def fandom_add_pairing(fandom: str, pairing_name: str, members: list[str]) -> None:
    """Add a pairing to the fandom registry. Creates fandom entry if missing."""
    from core.fandom_registry import load_registry, save_registry
    registry = load_registry()

    # Find or create fandom entry
    canonical = next(
        (k for k in registry if k.lower() == fandom.lower()), None
    )
    if canonical is None:
        canonical = fandom
        registry[canonical] = {'aliases': [], 'pairings': []}
        print(f'  Created new fandom: {canonical}')

    pairings = registry[canonical].setdefault('pairings', [])

    # Check duplicate
    existing = next((p for p in pairings if p['name'] == pairing_name), None)
    if existing:
        old = existing.get('members', [])
        if sorted(old) == sorted(members):
            print(f'  Already exists: {pairing_name} ({", ".join(old)})')
            return
        existing['members'] = members
        print(f'  Updated: {pairing_name} → {", ".join(members)}')
    else:
        pairings.append({'name': pairing_name, 'members': members})
        print(f'  Added: [{canonical}] {pairing_name} ({", ".join(members)})')

    save_registry(registry)
    print(f'  Saved to fandom_registry.json')


def fandom_remove_pairing(fandom: str, pairing_name: str) -> None:
    """Remove a pairing from the fandom registry."""
    from core.fandom_registry import load_registry, save_registry
    registry = load_registry()
    canonical = next((k for k in registry if k.lower() == fandom.lower()), None)
    if not canonical:
        print(f'  Fandom not found: {fandom}')
        return
    before = len(registry[canonical].get('pairings', []))
    registry[canonical]['pairings'] = [
        p for p in registry[canonical].get('pairings', [])
        if p['name'] != pairing_name
    ]
    after = len(registry[canonical]['pairings'])
    if before == after:
        print(f'  Pairing not found: {pairing_name} in {canonical}')
        return
    save_registry(registry)
    print(f'  Removed {pairing_name} from {canonical}')


def format_retag_output_summary(report_path, reports, dry_run=True):
    action = '미리보기' if dry_run else '적용'
    lines = [
        f'리디 태그 재계산 {action} 완료',
        '',
        f'변경 대상: {len(reports)}개',
        f'로그: {report_path}',
    ]
    if reports:
        lines.append('')
        lines.append('[예시]')
        for row in reports[:15]:
            old_bits = ' '.join(f'#{tag}' for tag in row.get('old_tags') or row.get('old_candidate_tags') or [])
            new_bits = ' '.join(f'#{tag}' for tag in ((row.get('new_tags') or []) + (row.get('new_candidate_tags') or [])))
            lines.append(f'- {Path(row["path"]).name}')
            lines.append(f'  기존: {old_bits or "(없음)"}')
            lines.append(f'  변경: {new_bits or "(없음)"}')
        if len(reports) > 15:
            lines.append(f'- ... 외 {len(reports) - 15}개')
    return '\n'.join(lines)
