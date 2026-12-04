"""
Filename + body scan based fandom/pairing inference.

Role separation from fill-fandom (YAML header based):
  fill-fandom      → supplements fandom for files with pairing: already in YAML header
  fandom_detector  → infers fandom/pairing from scratch using filename and body text

Usage:
    from core.fandom_detector import detect_fandom
    result = detect_fandom(path, registry)
    # result = {'fandom': 'DEMO', 'pairing': ['가나가', '가람', '나리'],
    #           'confidence': 'high', 'reason': 'direct pairing name match in filename "가나가"'}
"""

import re
from collections import defaultdict
from pathlib import Path

from core.fandom_registry import load_registry, resolve_fandom_and_pairing
from core.utils import read_text_safely

# Match member names only at word boundaries (Korean particles as delimiters)

# Max body length to scan (focus on first chapter; more = more noise)
_SCAN_CHARS = 6000


def _build_lookup(registry: dict) -> tuple[dict, dict]:
    """
    registry → (pairing_lookup, member_lookup)

    pairing_lookup: pairing_name → (fandom, pairing_entry)
    member_lookup:  member_name  → {fandom: [pairing_names]}
    """
    pairing_lookup: dict[str, tuple[str, dict]] = {}
    member_lookup: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))

    for fandom, data in registry.items():
        for p in data.get('pairings', []):
            pname = p.get('name', '')
            if pname:
                pairing_lookup[pname] = (fandom, p)
            for member in p.get('members', []):
                if member:
                    member_lookup[member][fandom].append(pname)

    return dict(pairing_lookup), dict(member_lookup)


def _count_occurrences(text: str, name: str) -> int:
    """Count occurrences of name in text. Only names >= 2 chars are counted."""
    if len(name) < 2:
        return 0
    return len(re.findall(re.escape(name), text))


def detect_fandom(
    path: Path,
    registry: dict | None = None,
    title: str = '',
) -> dict:
    """
    Infer fandom/pairing for a single file.

    Args:
        title: Work title (preferred over path.stem when the file is named 'output.txt').

    Returns:
        {
            'fandom': str,
            'pairing': list[str],
            'confidence': 'high' | 'medium' | 'low' | 'none',
            'reason': str,
        }
    """
    if registry is None:
        registry = load_registry()

    pairing_lookup, member_lookup = _build_lookup(registry)
    # Title takes precedence; fall back to filesystem stem
    label = title.strip() if title else path.stem

    # Stage 1: direct pairing name match in title/filename
    for pname, (fandom, _) in pairing_lookup.items():
        if pname and pname in label:
            resolved_fandom, resolved_pairing = resolve_fandom_and_pairing([pname], registry)
            return {
                'fandom': resolved_fandom or fandom,
                'pairing': resolved_pairing,
                'confidence': 'high',
                'reason': f'direct pairing name match in title "{pname}"',
            }

    # Stage 2: member name match in title/filename
    label_hits = _member_hits_in_text(label, member_lookup)
    if label_hits:
        best = _best_fandom_from_hits(label_hits, pairing_lookup, registry)
        if best:
            return {**best, 'confidence': 'high', 'reason': f'member name match in title: {best["_matched"]}'}

    # Stage 3: pairing name scan in body prefix
    raw = read_text_safely(path) or ''
    body = raw[:_SCAN_CHARS]

    for pname, (fandom, _) in pairing_lookup.items():
        if pname and pname in body:
            resolved_fandom, resolved_pairing = resolve_fandom_and_pairing([pname], registry)
            return {
                'fandom': resolved_fandom or fandom,
                'pairing': resolved_pairing,
                'confidence': 'medium',
                'reason': f'pairing name match in body "{pname}"',
            }

    # Stage 4: member name frequency analysis in body
    return _result_from_body_members(body, member_lookup, pairing_lookup, registry)


def _member_hits_in_text(
    text: str,
    member_lookup: dict,
    min_count: int = 1,
) -> dict[str, dict[str, int]]:
    """
    Scan text for member names and return occurrence counts.

    Returns:
        {member_name: {fandom: count, ...}}
        (only members appearing >= min_count times)
    """
    hits: dict[str, dict[str, int]] = {}
    for member, fandom_map in member_lookup.items():
        cnt = _count_occurrences(text, member)
        if cnt >= min_count:
            hits[member] = {f: cnt for f in fandom_map}
    return hits


def _result_from_body_members(body: str, member_lookup: dict, pairing_lookup: dict, registry: dict) -> dict:
    """The fandom of the members the body names at least twice, else "no match"."""
    body_hits = _member_hits_in_text(body, member_lookup, min_count=2)
    if body_hits:
        best = _best_fandom_from_hits(body_hits, pairing_lookup, registry)
        if best:
            confidence = 'medium' if len(best.get('_matched', [])) >= 2 else 'low'
            return {**best, 'confidence': confidence,
                    'reason': f'{len(best["_matched"])} member names in body: {best["_matched"]}'}

    return {'fandom': '', 'pairing': [], 'confidence': 'none', 'reason': 'no match'}


def _best_fandom_from_hits(
    hits: dict[str, dict[str, int]],
    pairing_lookup: dict,
    registry: dict,
) -> dict | None:
    """
    Determine the most likely fandom and pairing from member hits.

    Requires >= 2 members from the same fandom to infer a pairing.
    Uses top-2 by frequency to avoid pairing list explosion.
    """
    fandom_members: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for member, fandom_cnt in hits.items():
        for fandom, cnt in fandom_cnt.items():
            fandom_members[fandom].append((member, cnt))

    # Only fandoms with >= 2 matched members
    valid = {f: members for f, members in fandom_members.items() if len(members) >= 2}
    if not valid:
        return None

    # Pick fandom by: most matched members → highest total frequency
    best_fandom = max(valid, key=lambda f: (len(valid[f]), sum(cnt for _, cnt in valid[f])))

    # Use top-2 by frequency to infer pairing (prevents list explosion)
    sorted_members = sorted(valid[best_fandom], key=lambda x: -x[1])
    top2 = [m for m, _ in sorted_members[:2]]
    all_matched = [m for m, _ in sorted_members]

    resolved_fandom, resolved_pairing = resolve_fandom_and_pairing(top2, registry)
    return {
        'fandom': resolved_fandom or best_fandom,
        'pairing': resolved_pairing,
        '_matched': all_matched,
    }


def extract_fanfic_candidate_tags(
    path: Path,
    registry: dict | None = None,
    min_count: int = 2,
    max_tags: int = 8,
) -> list[str]:
    """
    Scan the full body for fandom_registry member names and return candidate_tags.

    Returns members appearing >= min_count times, sorted by frequency, capped at max_tags.
    Fanfic-specific: uses actual character (member) names instead of genre tags.
    """
    if registry is None:
        registry = load_registry()

    _, member_lookup = _build_lookup(registry)
    raw = read_text_safely(path) or ''

    # candidate_tags: full body scan (no 6000-char limit — recall over precision)
    hits: dict[str, int] = {}
    for member in member_lookup:
        cnt = _count_occurrences(raw, member)
        if cnt >= min_count:
            hits[member] = cnt

    sorted_members = sorted(hits, key=lambda m: -hits[m])
    return sorted_members[:max_tags]


def detect_fandom_from_items(
    items: list[dict],
    registry: dict | None = None,
) -> dict:
    """Detect fandom from in-memory items list (title + body text, no file I/O).

    Used in the live write pipeline before the output file is created.
    Only returns 'high' or 'medium' confidence results; body scan uses first
    _SCAN_CHARS characters of concatenated item bodies.

    Returns same dict shape as detect_fandom().
    """
    if not items:
        return {'fandom': '', 'pairing': [], 'confidence': 'none', 'reason': 'no items'}

    if registry is None:
        registry = load_registry()

    pairing_lookup, member_lookup = _build_lookup(registry)

    # Use the first non-empty title as the label
    label = ''
    for item in items:
        label = str(item.get('title') or '').strip()
        if label:
            break

    # Stage 1: pairing name match in title
    if label:
        for pname, (fandom, _) in pairing_lookup.items():
            if pname and pname in label:
                resolved_fandom, resolved_pairing = resolve_fandom_and_pairing([pname], registry)
                return {
                    'fandom': resolved_fandom or fandom,
                    'pairing': resolved_pairing,
                    'confidence': 'high',
                    'reason': f'direct pairing name match in title "{pname}"',
                }

    # Stage 2: member name match in title
    if label:
        label_hits = _member_hits_in_text(label, member_lookup)
        if label_hits:
            best = _best_fandom_from_hits(label_hits, pairing_lookup, registry)
            if best:
                return {**best, 'confidence': 'high', 'reason': f'member name in title: {best["_matched"]}'}

    # Stage 3 + 4: body scan (concatenate first items up to _SCAN_CHARS)
    body = ''
    for item in items[:5]:
        chunk = str(item.get('body') or '')[:_SCAN_CHARS]
        body += chunk
        if len(body) >= _SCAN_CHARS:
            break
    body = body[:_SCAN_CHARS]

    for pname, (fandom, _) in pairing_lookup.items():
        if pname and pname in body:
            resolved_fandom, resolved_pairing = resolve_fandom_and_pairing([pname], registry)
            return {
                'fandom': resolved_fandom or fandom,
                'pairing': resolved_pairing,
                'confidence': 'medium',
                'reason': f'pairing name match in body "{pname}"',
            }

    return _result_from_body_members(body, member_lookup, pairing_lookup, registry)
