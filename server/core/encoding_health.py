"""Encoding health scan and safe repair helpers for raw files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from core.raw_metadata import split_front_matter
from core.settings import RAW_DIR
from core.utils import remove_singleton_question_artifacts

MOJIBAKE_RE = re.compile(
    r"(?:\u00c3.|\u00c2.|\u00e2[\u20ac\u2122\u201d\u2122\u02dc]|"
    r"\u00ec[\x80-\xff]?|\u00eb[\x80-\xff]?|\u00ea[\x80-\xff]?|\u00ed[\x80-\xff]?)"
)


@dataclass(frozen=True)
class EncodingIssue:
    file_id: str
    path: Path
    severity: str
    reasons: tuple[str, ...]
    repair: str
    question_artifacts: int
    replacement_chars: int
    mojibake_hits: int
    hangul_ratio: float
    preview: str


def _file_id_from_path(path: Path) -> str:
    stem = path.stem
    if stem.endswith(".thread"):
        return stem[:-len(".thread")]
    return stem


def _raw_paths(file_ids: set[str] | None = None) -> list[Path]:
    # glob("*.txt") already matches "<id>.thread.txt" (it ends in .txt) --
    # no separate *.thread.txt pass needed.
    paths = sorted(RAW_DIR.glob("*.txt"))
    if not file_ids:
        return paths
    return [path for path in paths if _file_id_from_path(path) in file_ids]


def _question_artifact_count(body: str) -> int:
    lines = str(body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    count = 0
    for idx, line in enumerate(lines):
        if line.strip() != "?":
            continue
        has_prev = any(prev.strip() for prev in lines[:idx])
        has_next = any(next_line.strip() for next_line in lines[idx + 1 :])
        if has_prev and has_next:
            count += 1
    return count


def _hangul_ratio(text: str) -> float:
    letters = re.findall(r"[A-Za-z\uac00-\ud7a3]", text or "")
    if not letters:
        return 0.0
    hangul = sum(1 for char in letters if "\uac00" <= char <= "\ud7a3")
    return hangul / len(letters)


def _body_preview(body: str, limit: int = 180) -> str:
    value = re.sub(r"\s+", " ", str(body or "")).strip()
    return value[:limit]


def inspect_raw_file(path: Path) -> EncodingIssue | None:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    meta, body = split_front_matter(text)
    reasons: list[str] = []

    q_count = _question_artifact_count(body)
    replacement_count = text.count("\ufffd")
    mojibake_count = len(MOJIBAKE_RE.findall(text))
    ratio = _hangul_ratio(body)
    encoding_warning = bool(meta.get("encoding_warning"))

    repair = ""
    if q_count >= 100:
        reasons.append(f"repeated singleton '?' lines: {q_count}")
        repair = "remove_singleton_question_artifacts"
    if replacement_count:
        reasons.append(f"replacement characters: {replacement_count}")
    if mojibake_count:
        reasons.append(f"mojibake-like sequences: {mojibake_count}")
    if encoding_warning:
        reasons.append("raw metadata has encoding_warning")
    if len(body) >= 1000 and ratio < 0.02 and mojibake_count:
        reasons.append(f"low Hangul ratio: {ratio:.1%}")

    if not reasons:
        return None

    severity = "high" if repair else "medium"
    return EncodingIssue(
        file_id=_file_id_from_path(Path(path)),
        path=Path(path),
        severity=severity,
        reasons=tuple(reasons),
        repair=repair,
        question_artifacts=q_count,
        replacement_chars=replacement_count,
        mojibake_hits=mojibake_count,
        hangul_ratio=ratio,
        preview=_body_preview(body),
    )


def scan_encoding_health(limit: int = 200, file_ids: set[str] | None = None) -> list[EncodingIssue]:
    issues: list[EncodingIssue] = []
    for path in _raw_paths(file_ids):
        issue = inspect_raw_file(path)
        if issue is None:
            continue
        issues.append(issue)
        if limit and len(issues) >= limit:
            break
    return issues


def repair_singleton_question_artifacts(file_ids: set[str]) -> list[str]:
    changed: list[str] = []
    for path in _raw_paths(file_ids):
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body = split_front_matter(text)
        if _question_artifact_count(body) < 100:
            continue
        repaired_body = remove_singleton_question_artifacts(body)
        if repaired_body == body:
            continue
        if meta:
            header, _old_body = text.split("---", 2)[1:]
            new_text = "---" + header + "---\n" + repaired_body.lstrip("\n")
        else:
            new_text = repaired_body
        if text.endswith("\n") and not new_text.endswith("\n"):
            new_text += "\n"
        path.write_text(new_text, encoding="utf-8")
        changed.append(_file_id_from_path(path))
    return changed
