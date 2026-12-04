"""
SCRIPT_CLASS: pre-commit utility
DESTRUCTIVE: no (read-only; scans git diff output)
DRY_RUN_DEFAULT: n/a (report-only; exit 1 if secrets detected)
MANAGE_REGISTERED: no (run as pre-commit hook or manually)

Scan git diffs for likely secrets before committing."""

from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|pwd)\b\s*[:=]\s*['\"]?[^'\"\s]{12,}"),
    re.compile(r"(?i)\bauthorization\s*[:=]\s*bearer\s+[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(r"(?i)\bcookie\s*[:=]\s*[^;\n]{20,}"),
    re.compile(r"\b(?:sk|pk)_[A-Za-z0-9]{20,}\b"),
]
ALLOWLIST = (
    "BOOKCHIVE_ADMIN_TOKEN",
    "BOOKCHIVE_UPLOAD_TOKEN",
    "GOOGLE_TTS_API_KEY",
    "NAVER_TTS_CLIENT_ID",
    "NAVER_TTS_CLIENT_SECRET",
    "example",
    "placeholder",
    "여기에토큰입력",
)
SKIP_PATH_PREFIXES = (
    "web/assets/",
    "node_modules/",
    "package-lock.json",
)


def _git(args: list[str]) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    return proc.stdout


def _diffs(include_worktree: bool) -> list[tuple[str, str]]:
    result = [("staged", _git(["diff", "--cached", "--no-ext-diff"]))]
    if include_worktree:
        result.append(("worktree", _git(["diff", "--no-ext-diff"])))
    return result


def _looks_allowed(line: str) -> bool:
    lowered = line.casefold()
    return any(token.casefold() in lowered for token in ALLOWLIST)


def scan_text(label: str, text: str) -> list[str]:
    findings: list[str] = []
    current_file = ""
    for line in text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
            continue
        if current_file.startswith(SKIP_PATH_PREFIXES):
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        if _looks_allowed(line):
            continue
        for pattern in SECRET_PATTERNS:
            if pattern.search(line):
                findings.append(f"{label}:{current_file}: {line[:180]}")
                break
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worktree", action="store_true", help="scan unstaged git diff too")
    args = parser.parse_args()

    findings: list[str] = []
    for label, text in _diffs(include_worktree=args.worktree):
        findings.extend(scan_text(label, text))

    if findings:
        print("Potential secrets found:")
        for item in findings:
            print(f"  {item}")
        return 1
    print("No likely secrets found in git diff.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
