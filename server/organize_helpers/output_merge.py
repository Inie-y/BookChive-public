"""Merge-group resolution for consolidated output files.

Split out of organize_helpers/structure.py (structure.py grew past the
size gate -- see devlogs/TODO.md structure.py split-plan entry,
2026-08-16). Handles merge_groups.json-driven forced merges and
cross-file spinoff/series-group resolution used by
organize_helpers/output_inventory.py and output_consolidate.py.
"""
import json
import re
import re as _re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.file_inventory import text_files
from core.merge import parse_existing_output
from core.settings import MERGE_GROUPS_FILE, RAW_DIR
from core.text_parse import _title_from_filename

from organize_helpers.structure import organize_cluster_base, output_series_key_for_existing_file


def load_merge_groups():
    """merge_groups.json에서 강제 병합 설정을 읽는다."""
    if not MERGE_GROUPS_FILE.exists():
        return []
    try:
        data = json.loads(MERGE_GROUPS_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def apply_forced_merge_groups(groups):
    """merge_groups.json 설정을 group_map에 적용해 강제 그룹을 주입한다."""
    configs = load_merge_groups()
    if not configs:
        return groups

    path_to_key = {}
    for key, entries in groups.items():
        for entry in entries:
            path_to_key[entry['path'].resolve()] = key

    for config in configs:
        author = (config.get('author') or '').strip()
        canonical_title = (config.get('canonical_title') or '').strip()
        files_in_order = config.get('files_in_order') or []
        if not canonical_title or not files_in_order:
            continue

        forced_key = f'__forced__{author}__{canonical_title}'.casefold()
        ordered_entries = []

        for filename in files_in_order:
            target_stem = Path(filename).stem.casefold()
            matched_rpath = None
            for rpath in list(path_to_key):
                if _title_from_filename(Path(str(rpath))).casefold() == target_stem:
                    matched_rpath = rpath
                    break
            if matched_rpath is None:
                continue

            key = path_to_key[matched_rpath]
            for entry in groups.get(key, []):
                if entry['path'].resolve() == matched_rpath:
                    for item in entry['items']:
                        item['series_title'] = canonical_title
                    ordered_entries.append(entry)
                    groups[key] = [e for e in groups[key] if e['path'].resolve() != matched_rpath]
                    if not groups[key]:
                        del groups[key]
                    del path_to_key[matched_rpath]
                    break

        if ordered_entries:
            groups[forced_key] = ordered_entries

    return groups


def collect_existing_output_series_groups(paths=None):
    source_paths = sorted(paths) if paths is not None else text_files(RAW_DIR)

    def _parse_one(path):
        items = parse_existing_output(path)
        if not items:
            return None
        key = output_series_key_for_existing_file(path, items)
        if not key:
            return None
        stem_title = re.sub(r'^\[[^\]]+\]\s*', '', Path(path).stem).strip()
        is_subtitle_file = bool(re.search(r':\s*\S', stem_title))
        if is_subtitle_file:
            for item in items:
                item.setdefault('_subtitle_source', True)
        return key, path, items

    groups = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for result in ex.map(_parse_one, source_paths):
            if result is None:
                continue
            key, path, items = result
            groups.setdefault(key, []).append({'path': path, 'items': items})

    groups = _merge_groups_by_series_id(groups)
    return _resolve_cross_file_spinoffs(apply_forced_merge_groups(groups))


def _merge_groups_by_series_id(groups: dict) -> dict:
    """series_id가 같은 저자의 그룹들을 하나로 합친다.

    Postype에서 에피소드별로 크롤된 파일들은 각 제목에 번호+부제("01 Magic")가
    붙어 있어 organize_cluster_base가 다른 키로 분류한다. YAML series_id가 있으면
    플랫폼이 보장하는 동일 시리즈이므로 강제 합병한다.
    """
    # 키마다 대표 series_id 추출 (첫 번째 파일 첫 번째 item)
    key_to_sid: dict[str, str] = {}
    for key, entries in groups.items():
        for entry in entries:
            sid = str(entry['items'][0].get('series_id') or '').strip() if entry.get('items') else ''
            if sid:
                key_to_sid[key] = sid
                break

    # (author, series_id) → [key, ...] 매핑
    sid_to_keys: dict[tuple, list[str]] = {}
    for key, sid in key_to_sid.items():
        author_m = _re.match(r'^\[([^\]]+)\]', key)
        author = author_m.group(1) if author_m else ''
        bucket = (author, sid)
        sid_to_keys.setdefault(bucket, []).append(key)

    merged = dict(groups)
    for (author, sid), keys in sid_to_keys.items():
        if len(keys) < 2:
            continue
        # 챕터 수가 가장 많은 그룹을 대표 키로 선택 (없으면 사전순 첫 번째)
        canonical = max(keys, key=lambda k: sum(len(e['items']) for e in merged.get(k, [])))
        for other_key in keys:
            if other_key == canonical:
                continue
            merged[canonical].extend(merged.pop(other_key, []))

    return merged


_GROUP_KEY_AUTHOR_RE = _re.compile(r'^\[([^\]]+)\]')


def _resolve_cross_file_spinoffs(groups: dict) -> dict:
    """
    같은 저자의 그룹들 사이에서, 소수 그룹이 대형 그룹과 챕터 base-title
    교집합이 없고 챕터 수가 메인의 20% 이하이면 spinoff로 흡수한다.

    Guard:
    - 메인 그룹이 5챕터 미만이면 건드리지 않는다 (단편 저자 보호).
    - 소수 그룹 챕터 수 > 메인 * 0.20 → 독립 시리즈로 간주, 건드리지 않는다.
    - base-title 교집합이 1개라도 있으면 건드리지 않는다.
    - 그룹 키(파일명 기반 시리즈 제목)가 명백히 다른 시리즈면 흡수 금지.
      챕터 제목이 숫자뿐인 파일은 base_set이 {""}로 수렴하므로
      챕터 base만으로는 독립 시리즈 여부를 판별할 수 없다.
    """
    def _chapter_count(entries):
        return sum(len(e['items']) for e in entries)

    def _base_set(entries):
        return {
            organize_cluster_base(item.get('title', ''))[0]
            for e in entries for item in e['items']
        }

    def _series_base_from_key(key: str) -> str:
        """그룹 키에서 저자 부분을 제거하고 시리즈 base를 추출한다."""
        title_part = _re.sub(r'^\[[^\]]+\]\s*', '', key).strip()
        return organize_cluster_base(title_part)[0]

    # 저자별로 그룹 분류
    by_author: dict[str, list[tuple[str, list]]] = {}
    for key, entries in groups.items():
        m = _GROUP_KEY_AUTHOR_RE.match(key)
        author = m.group(1) if m else ''
        by_author.setdefault(author, []).append((key, entries))

    to_remove: set[str] = set()

    for author, keyed_entries in by_author.items():
        if len(keyed_entries) < 2:
            continue

        sorted_ke = sorted(keyed_entries, key=lambda ke: _chapter_count(ke[1]), reverse=True)
        main_key, main_entries = sorted_ke[0]
        main_count = _chapter_count(main_entries)

        if main_count < 5:
            continue

        main_bases = _base_set(main_entries)
        main_series_base = _series_base_from_key(main_key)

        for small_key, small_entries in sorted_ke[1:]:
            if small_key in to_remove:
                continue
            small_count = _chapter_count(small_entries)
            if small_count > main_count * 0.20:
                continue
            # 파일명 기반 시리즈 key가 명백히 다른 독립 시리즈면 흡수 금지
            # 두 시리즈 base가 모두 비어있지 않고 서로 다를 때 → 독립 시리즈
            small_series_base = _series_base_from_key(small_key)
            if main_series_base and small_series_base and main_series_base != small_series_base:
                continue
            small_bases = _base_set(small_entries)
            if small_bases & main_bases:
                continue
            # base 교집합 없고 소수 → spinoff로 흡수
            for e in small_entries:
                for item in e['items']:
                    item.setdefault('_subtitle_source', True)
            groups[main_key].extend(small_entries)
            to_remove.add(small_key)

    for k in to_remove:
        del groups[k]

    return groups


