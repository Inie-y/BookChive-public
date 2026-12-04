"""
팬덤/커플링 레지스트리.

fandom_registry.json 에 팬덤별 공식명·별칭·커플링 목록을 저장하고
텍스트에서 팬덤/커플링을 추론한다.
"""

import json

from core.settings import FANDOM_REGISTRY_FILE

REGISTRY_FILE = FANDOM_REGISTRY_FILE


# ── 파일 I/O ──────────────────────────────────────────────────────────────────

def load_registry() -> dict:
    if not REGISTRY_FILE.exists():
        return {}
    try:
        return json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_registry(registry: dict) -> None:
    tmp = REGISTRY_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(registry, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(REGISTRY_FILE)


# ── 조회 ──────────────────────────────────────────────────────────────────────

def normalize_fandom(name: str, registry: dict | None = None) -> str:
    """별칭을 공식 팬덤명으로 변환. 모르면 입력값 그대로 반환."""
    if not name:
        return name
    if registry is None:
        registry = load_registry()
    name_cmp = name.strip().lower()
    for canonical, data in registry.items():
        if name_cmp == canonical.lower():
            return canonical
        for alias in data.get("aliases", []):
            if name_cmp == alias.lower():
                return canonical
    return name


# ── 추론 ──────────────────────────────────────────────────────────────────────

def _pairing_names(p: dict) -> list[str]:
    return [x for x in [p.get('name'), *p.get('aliases', [])] if x]


def _member_alias_map(pairings: list[dict]) -> dict[str, str]:
    result: dict[str, str] = {}
    for p in pairings:
        for member in p.get('members', []):
            result[member] = member
        aliases = p.get('member_aliases', {})
        if isinstance(aliases, dict):
            for member, alias_values in aliases.items():
                result[member] = member
                if isinstance(alias_values, str):
                    alias_values = [alias_values]
                for alias in alias_values or []:
                    if alias:
                        result[alias] = member
    return result


def _score_fandom_match(names_cmp: list[str], fandom_pairings: list[dict]) -> int:
    """커플링명 일치 = 2점, 멤버명 일치 = 1점."""
    pairing_name_set = {name for p in fandom_pairings for name in _pairing_names(p)}
    member_set = set(_member_alias_map(fandom_pairings))
    return sum(
        2 if n in pairing_name_set else (1 if n in member_set else 0)
        for n in names_cmp
    )


def _best_matching_fandom(names_cmp: list[str], registry: dict) -> tuple[str, int]:
    best_fandom = ''
    best_score = 0
    for canonical, data in registry.items():
        score = _score_fandom_match(names_cmp, data.get('pairings', []))
        if score > best_score:
            best_score = score
            best_fandom = canonical
    return best_fandom, best_score


def _pairing_name_lookup_maps(fandom_pairings: list[dict]) -> tuple[dict[str, dict], dict[str, str], dict[str, str]]:
    pairing_by_name = {p['name']: p for p in fandom_pairings}
    pairing_alias_to_name = {
        alias: p['name']
        for p in fandom_pairings
        for alias in _pairing_names(p)
    }
    member_alias_to_name = _member_alias_map(fandom_pairings)
    return pairing_by_name, pairing_alias_to_name, member_alias_to_name


def _members_in_order(members: list[str], names: list[str]) -> bool:
    indices = []
    for m in members:
        try:
            indices.append(names.index(m))
        except ValueError:
            return False
    return indices == sorted(indices)


def _reverse_search_pairings(fandom_pairings: list[dict], canonical_names: list[str]) -> list[str]:
    """멤버명만으로 커플링이 완성되는 경우 역검색 (symmetric 커플링 제외).
    입력 순서를 그대로 반영한다: 헤더에 "A B"로 쓰면 A가 수(왼쪽)."""
    reverse_pairings: list[str] = []
    for p in fandom_pairings:
        if p.get('symmetric'):
            continue
        members = p.get('members', [])
        if members and _members_in_order(members, canonical_names):
            if p['name'] not in reverse_pairings:
                reverse_pairings.append(p['name'])
    return reverse_pairings


def _expand_pairings_and_members(
    canonical_names: list[str],
    pairing_by_name: dict[str, dict],
    reverse_pairings: list[str],
) -> tuple[list[str], list[str]]:
    """커플링명(직접 언급 + 역검색)을 멤버로 확장하고, 남은 이름은 멤버로 처리."""
    result_pairings: list[str] = []
    result_members: list[str] = []
    member_seen: set[str] = set()

    # 커플링명 (입력 직접 언급) → 멤버 확장
    for name in canonical_names:
        if name in pairing_by_name and name not in result_pairings:
            result_pairings.append(name)
            for m in pairing_by_name[name].get('members', []):
                if m not in member_seen:
                    member_seen.add(m)
                    result_members.append(m)

    # 역검색된 커플링명 추가 (멤버명만 입력된 경우)
    for pname in reverse_pairings:
        if pname not in result_pairings:
            result_pairings.append(pname)
            for m in pairing_by_name[pname].get('members', []):
                if m not in member_seen:
                    member_seen.add(m)
                    result_members.append(m)

    # 어떤 커플링에도 속하지 않는 이름은 멤버로 처리
    for name in canonical_names:
        if name not in pairing_by_name and name not in member_seen:
            member_seen.add(name)
            result_members.append(name)

    return result_pairings, result_members


def resolve_fandom_and_pairing(names: list[str], registry: dict | None = None) -> tuple[str, list[str]]:
    """
    이름 목록(커플링명 또는 멤버명)에서 팬덤과 커플링 목록을 추론한다.

    - 커플링명이 있으면 멤버명을 함께 추가한다 (members 배열 왼/오 순서 보존).
    - 멤버명만 있으면 해당 멤버 전원이 속한 커플링명을 역검색해 앞에 붙인다.

    Returns:
        (canonical_fandom, pairing_list)
        pairing_list = 커플링명들 + 멤버명들 (순서 보존)
    """
    if not names:
        return '', []
    if registry is None:
        registry = load_registry()

    names_cmp = [n.strip() for n in names if n.strip()]
    if not names_cmp:
        return '', []

    best_fandom, best_score = _best_matching_fandom(names_cmp, registry)
    if not best_fandom or best_score == 0:
        return '', list(names_cmp)

    fandom_pairings = registry[best_fandom].get('pairings', [])
    pairing_by_name, pairing_alias_to_name, member_alias_to_name = _pairing_name_lookup_maps(fandom_pairings)
    canonical_names = [
        pairing_alias_to_name.get(name) or member_alias_to_name.get(name) or name
        for name in names_cmp
    ]

    reverse_pairings = _reverse_search_pairings(fandom_pairings, canonical_names)
    result_pairings, result_members = _expand_pairings_and_members(canonical_names, pairing_by_name, reverse_pairings)

    return best_fandom, result_pairings + result_members
