"""
Shared IO and text utilities used across text_extractor, organize, and reader modules.

Stat/view-count helpers live in core.stats.
Dedup helpers live in core.cluster.
"""

import json
import re
from pathlib import Path
from typing import Callable

def read_text_safely(path: Path, fallback: str = "") -> str:
    """
    파일을 안전하게 읽는다. 인코딩을 순서대로 시도하고, 모두 실패하면 fallback을 반환한다.

    반환값이 항상 str이므로 호출부에서 None 체크 없이 `if not text:` 로 실패를 감지할 수 있다.
    파일이 없거나 읽기 자체가 불가능하면 fallback("")을 반환한다.
    """
    path = Path(path)
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
        except Exception:
            return fallback
    try:
        return path.read_text(errors="replace")
    except Exception:
        return fallback


def safe_filename(name: str, fallback: str = "untitled") -> str:
    """Windows 파일명으로 쓸 수 없는 문자를 제거하고 120자로 자른다."""
    name = str(name or "")
    name = re.sub(r'[\\/:*?"<>|]', "", name)
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    return (name or fallback)[:120]


def strip_yaml_quotes(value: str) -> str:
    """YAML 스칼라 값의 앞뒤 따옴표를 벗긴다."""
    value = str(value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        try:
            return json.loads(value) if value[0] == '"' else value[1:-1]
        except Exception:
            return value[1:-1]
    return value


def escape_yaml_value(value: str) -> str:
    """백슬래시/큰따옴표만 이스케이프한다 — 따옴표로 감싸지 않음(호출부가 직접 감쌀 때 사용).

    quote_yaml_value()와 이름이 같은 예전 `_yaml_quote` 헬퍼가 파일마다 따옴표
    포함/미포함으로 다르게 구현돼 있던 걸 통합한 것 — 이름을 다르게 지어서
    "동일 이름, 다른 동작"이 재발하지 않게 함(DEVLOG 코드 방대화 감사 참고).
    """
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def quote_yaml_value(value: str) -> str:
    """이스케이프한 뒤 앞뒤로 큰따옴표를 씌운, 완전한 YAML 스칼라 문자열을 반환한다."""
    return '"' + escape_yaml_value(value) + '"'


def remove_singleton_question_artifacts(body: str) -> str:
    """Drop repeated lone '?' lines caused by lossy legacy text conversion."""
    text = str(body or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    candidate_indexes: list[int] = []

    for idx, line in enumerate(lines):
        if line.strip() != "?":
            continue
        has_prev = any(prev.strip() for prev in lines[:idx])
        has_next = any(next_line.strip() for next_line in lines[idx + 1 :])
        if has_prev and has_next:
            candidate_indexes.append(idx)

    if len(candidate_indexes) < 100:
        return text

    candidates = set(candidate_indexes)
    return "\n".join(line for idx, line in enumerate(lines) if idx not in candidates)




def remove_noise(body: str) -> str:
    """크롤링 결과물에서 UI 아티팩트와 노이즈를 제거한다."""
    body = remove_singleton_question_artifacts(body)
    # 디시 이미지 갤러리 JS 템플릿 아티팩트
    body = re.sub(
        r'\{\{each\b[\s\S]{0,500}?\{\{/each\}\}\s*(?:\{\{if\s+tip\}\}\s*)?'
        r'마우스\s+커서를\s+올리면\s*이미지\s+순서를\s+ON/OFF\s+할\s+수\s+있습니다\.?',
        '',
        body,
        flags=re.IGNORECASE,
    )
    body = re.sub(r'\{\{/?(?:each|if)\b[^\n]*\}\}', '', body, flags=re.IGNORECASE)
    body = re.sub(r'\{\{[^\n]*\}\}', '', body)
    body = re.sub(r'마우스\s+커서를\s+올리면[^\n]*', '', body, flags=re.IGNORECASE)
    body = re.sub(r'(?m)^[ \t]*조회수?\s*[:：]?\s*[\d,]+[ \t]*$', '', body)
    body = re.sub(r'(?m)^[ \t]*(?:후보태그|Candidate tags)\s*[:：][^\n]*$', '', body)
    body = re.sub(r'\n(다음 시간에 만나요|구독자 [\d,]+명).*$', '', body, flags=re.DOTALL)
    body = re.sub(r'\n+\*+\s*$', '', body)
    body = re.sub(r'\n+_\s*$', '', body)
    body = re.sub(r'(\n+<[^>]+>\s*\n+完).*$', r'\1', body, flags=re.DOTALL)
    body = re.sub(r'\n{3,}', '\n\n', body)
    return body.strip()


def emit_progress(
    progress_callback: Callable[..., object] | None,
    message: str | None = None,
    detail: str | None = None,
    value: int | None = None,
    maximum: int | None = None,
) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback(message=message, detail=detail, value=value, maximum=maximum)
    except TypeError:
        progress_callback({
            'message': message, 'detail': detail,
            'value': value, 'maximum': maximum,
        })
