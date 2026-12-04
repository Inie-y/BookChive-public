"""
The text form of a book (raw files, imports): cutting and writing it at rule lines, and its YAML rendering.

A built book is stored as chapters (core.book_doc), so nothing here is used to read one.
"""

import json
import re

from core.book_doc import RULE, split
from core.tags import normalize_tags


# 기본값 — 구분선 앞뒤 공백 줄 1개 (= "\n\n" 두 개)
DIVIDER = f"\n\n{RULE}\n\n"


def build_divider(blank_lines: int = 1) -> str:
    """blank_lines: 구분선 앞뒤의 빈 줄 수 (1 = 기본값, "\n\n─…─\n\n")."""
    nl = "\n" * (blank_lines + 1)
    return nl + RULE + nl


def get_divider() -> str:
    """설정에서 divider_blank_lines를 읽어 구분선 문자열을 반환한다."""
    try:
        from core.settings import load_settings
        n = int(load_settings().get("divider_blank_lines", 1))
        n = max(1, min(n, 5))
    except Exception:
        n = 1
    return build_divider(n)


def split_on_divider(text: str, maxsplit: int = 0):
    """The header and the sections of a raw or imported text (core.book_doc.split)."""
    return split(text, maxsplit)


def divider_in_text(text: str) -> bool:
    """텍스트에 구분선이 포함되어 있으면 True."""
    return len(split(text, 1)) > 1


def yaml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return '""'
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def yaml_list_lines(key, values):
    values = normalize_tags(values) if key in ("tags", "candidate_tags", "pairing") else [
        x for x in values if x not in (None, "")
    ]
    lines = [f"{key}:"]
    if not values:
        lines.append("  []")
        return lines
    for value in values:
        lines.append(f"  - {yaml_value(value)}")
    return lines
