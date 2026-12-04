"""Pairing names learned from the books' own tags, so new couplings do not have to be typed into fandom_registry.json.

A coupling name shows its shape in tags: the same two syllables swapped ("AB" / "BA"), or the first one repeated at the
end ("ABA"). A spelling pair like that used by AUTO_AUTHORS different authors is accepted by itself; with fewer (down to
MIN_AUTHORS) it waits for the owner (Admin). Decisions are remembered in var/learned_pairings.json; fandom_registry.json
stays the hand-kept list and is never written here. Each spelling stays as tagged: "AB" and "BA" are not merged.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Iterable

from core import fandom_registry
from core.library_store import write_text_atomic
from core.settings import VAR_DIR

STATE_PATH = VAR_DIR / 'learned_pairings.json'
MIN_AUTHORS = 2
AUTO_AUTHORS = 3
DECISIONS = ('approved', 'rejected')

_NAME = re.compile(r'^[가-힣]{2}$')
_lock = threading.Lock()
_cache: dict[tuple[str, int, str, int], frozenset[str]] = {}


def _clean(tag: Any) -> str:
    return str(tag).lstrip('#').strip()


def registered_spellings(registry: dict | None = None) -> set[str]:
    """Every pairing name and alias of the hand-kept registry."""
    registry = fandom_registry.load_registry() if registry is None else registry
    return {str(n) for fandom in registry.values() for p in fandom.get('pairings', [])
            for n in [p.get('name'), *(p.get('aliases') or [])] if n}


def find_candidates(items: Iterable[dict], registered: set[str]) -> list[dict]:
    """Unregistered pairing spellings in the tags of `items`, grouped per couple of syllables, most used first."""
    users: dict[str, set[str]] = {}
    books: dict[str, set[str]] = {}
    for item in items:
        for tag in {_clean(t) for t in item.get('tags') or []}:
            users.setdefault(tag, set()).add(str(item.get('author') or ''))
            books.setdefault(tag, set()).add(str(item.get('file_id') or item.get('id') or ''))
    groups: dict[str, set[str]] = {}
    for tag in users:
        if not _NAME.match(tag) or tag[0] == tag[1]:
            continue
        swapped, repeated = tag[::-1], tag + tag[0]
        if swapped in users or repeated in users:
            forms = {f for f in (tag, swapped, repeated, swapped + swapped[0]) if f in users}
            groups.setdefault(min(tag, swapped), set()).update(forms)
    result = []
    for key, forms in groups.items():
        new = sorted(forms - registered, key=lambda f: (-len(books[f]), f))
        authors = set().union(*(users[f] for f in forms))
        if new and len(authors) >= MIN_AUTHORS:
            result.append({'key': key, 'forms': new, 'authors': len(authors),
                           'books': len(set().union(*(books[f] for f in new)))})
    return sorted(result, key=lambda c: (-c['books'], c['key']))


def load_state(path: Path | None = None) -> dict:
    path = path or STATE_PATH
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        data = {}
    return {'candidates': list(data.get('candidates') or []), 'decisions': dict(data.get('decisions') or {})}


def status_of(candidate: dict, decisions: dict) -> str:
    """'approved' / 'rejected' (the owner), else 'auto' or 'pending' by how many authors use it."""
    decided = decisions.get(candidate['key'])
    if decided in DECISIONS:
        return decided
    return 'auto' if candidate['authors'] >= AUTO_AUTHORS else 'pending'


def _save(state: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, json.dumps(state, ensure_ascii=False, indent=2))
    _cache.clear()


def refresh(items: Iterable[dict], path: Path | None = None) -> dict:
    """Recompute the candidates from the tags; the owner's decisions are kept."""
    path = path or STATE_PATH
    found = find_candidates(items, registered_spellings())
    with _lock:
        state = load_state(path)
        if found != state['candidates']:
            state['candidates'] = found
            _save(state, path)
    return state


def decide(key: str, decision: str, path: Path | None = None) -> None:
    path = path or STATE_PATH
    if decision not in DECISIONS:
        raise ValueError(f'decision must be one of {DECISIONS}')
    with _lock:
        state = load_state(path)
        if not any(c['key'] == key for c in state['candidates']):
            raise KeyError(key)
        state['decisions'][key] = decision
        _save(state, path)


def accepted_spellings(path: Path | None = None) -> frozenset[str]:
    """Registered spellings plus the learned ones in force. Cached until one of the two files changes."""
    path = path or STATE_PATH
    registry_file = fandom_registry.REGISTRY_FILE
    cache_key = (str(path), _mtime(path), str(registry_file), _mtime(registry_file))
    if cache_key not in _cache:
        state = load_state(path)
        learned = {f for c in state['candidates'] if status_of(c, state['decisions']) in ('auto', 'approved')
                   for f in c['forms']}
        _cache[cache_key] = frozenset(registered_spellings() | learned)
    return _cache[cache_key]


def _mtime(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return 0


def pairings_from_tags(tags: Iterable[Any], accepted: frozenset[str] | None = None) -> list[str]:
    """The tags that are pairing names, in tag order."""
    accepted = accepted_spellings() if accepted is None else accepted
    return list(dict.fromkeys(t for t in map(_clean, tags or []) if t in accepted))
