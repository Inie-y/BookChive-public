"""
태그 정규화 — text_extractor.py 와 reader_app.py 공통.

왜 분리했나:
- text_extractor.py 에는 normalize_tags(list) 만 있었고
- reader_app.py 에는 normalize_tag(단일) 만 있었다.
- 두 블록리스트가 조금씩 달랐다.
단일 출처로 통일해 한쪽을 고칠 때 다른 쪽을 빠뜨리지 않는다.
"""

import re
from typing import Any

_BLOCKLIST = frozenset({
    "목차", "[목차]", "contents", "[contents]", "toc", "table of contents", "tags", "tag",
    "누락 경고", "작가", "제목", "링크", "출처", "태그",
    "Unknown", "unknown",
})


def normalize_tag(tag: Any) -> str:
    """단일 태그 정규화. 유효하지 않으면 빈 문자열 반환."""
    tag = str(tag or "").strip().lstrip("#").strip("[](){}<>.,;:|")
    if not tag:
        return ""
    if tag.casefold() in _BLOCKLIST:
        return ""
    if re.fullmatch(r"\d+(?:\.\d+)*", tag):
        return ""
    if len(tag) > 40:
        return ""
    return tag


def normalize_tags(tags: Any) -> list[str]:
    """
    태그 목록 정규화. 중복 제거(대소문자 무시), 블록리스트 필터, 길이 제한 적용.
    dict 형태 태그({'name': '...', ...})도 처리한다.
    """
    result: list[str] = []
    seen: set[str] = set()
    for tag in tags or []:
        if isinstance(tag, dict):
            tag = tag.get("name") or tag.get("title") or tag.get("tag") or tag.get("label") or ""
        tag = normalize_tag(tag)
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(tag)
    return result
