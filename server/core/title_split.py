"""
Split a merged title string into (series_title, subtitle).

Postype stores title + subtitle (pairing/member names) as separate fields,
but the pipeline has been merging them into one string before storage.
This module provides a split function used by the library index builder.

Priority:
  0. Leading [PairingName] bracket at start of title  (e.g. "[예시] 제목")
  1. Direct pairing name match at end of title         (e.g. "해앤달", "두별")
  2. Known member names at end of title                (e.g. "김하나 이두리")
  3. Return (original_title, "") if nothing matches
"""

from __future__ import annotations

import re


def _collect_pairing_and_member_names(registry: dict) -> tuple[set[str], set[str]]:
    pairing_names: set[str] = set()
    member_names: set[str] = set()
    for fandom_data in registry.values():
        for p in fandom_data.get("pairings", []):
            name = p.get("name", "")
            if name:
                pairing_names.add(name)
            for alias in p.get("aliases", []):
                if alias:
                    pairing_names.add(alias)
            for m in p.get("members", []):
                if m:
                    member_names.add(m)
        # Also collect stage name aliases (real names, nicknames) from members[] array
        for m in fandom_data.get("members", []):
            n = m.get("name", "")
            if n:
                member_names.add(n)
            for alias in m.get("aliases", []):
                if alias:
                    member_names.add(alias)
    return pairing_names, member_names


def _stage0_leading_bracket_pairing(title: str, pairing_names: set[str]) -> tuple[str, str] | None:
    """Leading [PairingName] bracket — only if bracket content is a known pairing."""
    bracket_m = re.match(r'^\[([^\]]+)\]\s*(.*)', title)
    if not bracket_m:
        return None
    tag = bracket_m.group(1).strip()
    if tag not in pairing_names:
        return None
    # Strip any duplicate leading [tag] from the remainder too
    remainder = bracket_m.group(2).strip()
    dup = re.match(r'^\[' + re.escape(tag) + r'\]\s*(.*)', remainder)
    if dup:
        remainder = dup.group(1).strip()
    return remainder, tag


def _stage1_trailing_pairing_name(title: str, pairing_names: set[str]) -> tuple[str, str] | None:
    """Title ends with a known pairing name."""
    for pname in sorted(pairing_names, key=len, reverse=True):
        suffix = " " + pname
        if title.endswith(suffix):
            return title[: -len(suffix)].strip(), pname
    return None


def _stage1_5_trailing_x_coupling(title: str, member_names: set[str]) -> tuple[str, str] | None:
    """Title ends with "이름 x 이름" coupling pattern (both known members)."""
    xm = re.search(r'^(.*?)\s+([가-힣]{2,5}\s*[xX×]\s*[가-힣]{2,5})$', title)
    if not xm:
        return None
    coupling = xm.group(2).strip()
    parts = [t.strip() for t in re.split(r'\s*[xX×]\s*', coupling)]
    if len(parts) == 2 and all(p in member_names for p in parts):
        return xm.group(1).strip(), coupling
    return None


def _stage2_trailing_member_list(title: str, member_names: set[str]) -> tuple[str, str] | None:
    """Title ends with 2+ known member names (space or comma separated)."""
    m = re.search(r"^(.*?)\s+([가-힣]{2,5}(?:[,\s]+[가-힣]{2,5})+)$", title)
    if not m:
        return None
    candidate = m.group(2)
    tokens = [t for t in re.split(r"[,\s]+", candidate) if t]
    if len(tokens) >= 2 and all(t in member_names for t in tokens):
        return m.group(1).strip(), candidate
    return None


def _stage3_numbered_episode_subtitle(title: str) -> tuple[str, str] | None:
    """"시리즈 + 번호 + 한국어 소제목" (e.g. "고슴도치 관찰일기 17 조용하던 아침").
    Only triggers when the trailing part is Korean (avoids splitting "01 Magic" style)."""
    ep_m = re.search(r'^(.*?\s+\d{1,3}(?:화)?)\s+([가-힣A-Za-z][가-힣A-Za-z\s,·~!?.…\']{2,})$', title)
    if not ep_m:
        return None
    series_part = ep_m.group(1).strip()
    sub_part = ep_m.group(2).strip()
    if not sub_part:
        return None
    return series_part, sub_part


def split_title_subtitle(title: str, registry: dict) -> tuple[str, str]:
    """
    Returns (series_title, subtitle).
    subtitle is empty when no pairing/member pattern is detected.
    """
    title = title.strip()
    if not title or not registry:
        return title, ""

    pairing_names, member_names = _collect_pairing_and_member_names(registry)

    for stage in (
        lambda: _stage0_leading_bracket_pairing(title, pairing_names),
        lambda: _stage1_trailing_pairing_name(title, pairing_names),
        lambda: _stage1_5_trailing_x_coupling(title, member_names),
        lambda: _stage2_trailing_member_list(title, member_names),
        lambda: _stage3_numbered_episode_subtitle(title),
    ):
        result = stage()
        if result is not None:
            return result

    return title, ""
