import sys
import unicodedata

# Must run before any other import that might print() scraped/library
# content -- see core/console_encoding.py.
from core.console_encoding import ensure_utf8_console
ensure_utf8_console()

_active_bar = None

# ANSI 색상
_GREEN  = "\033[92m"
_GREY   = "\033[90m"
_RESET  = "\033[0m"


# 고정 레이아웃 상수
_NAME_COLS = 15   # 파일명 디스플레이 너비 (terminal columns)
_BAR_BLOCKS = 10  # 진행 바 블록 수
_PCT_COLS   = 4   # " 45%" 포함 4 cols
# 전체 라인 디스플레이 너비 = _NAME_COLS + 1(sep) + _BAR_BLOCKS + 1(sp) + _PCT_COLS = 31
_FIXED_LINE_COLS = _NAME_COLS + 1 + _BAR_BLOCKS + 1 + _PCT_COLS


def _col_width(ch: str) -> int:
    """단일 문자의 터미널 표시 너비 (한글/CJK full-width = 2, 나머지 = 1)."""
    return 2 if unicodedata.east_asian_width(ch) in ('W', 'F') else 1


def _fit_to_cols(text: str, cols: int) -> str:
    """text를 정확히 cols 디스플레이 칸에 맞게 자르고 오른쪽 공백 패딩."""
    cur = 0
    result = []
    for ch in text:
        w = _col_width(ch)
        if cur + w > cols:
            break
        cur += w
        result.append(ch)
    return ''.join(result) + ' ' * (cols - cur)


def _safe_write(text):
    try:
        sys.__stdout__.write(text)
    except UnicodeEncodeError:
        encoding = sys.__stdout__.encoding or "utf-8"
        safe_text = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        sys.__stdout__.write(safe_text)


class _BarAwareStdout:
    """sys.stdout 래퍼. print() 호출 시 활성 progress bar 줄을 먼저 지운다."""

    def __init__(self, wrapped):
        self._wrapped = wrapped

    def write(self, text):
        global _active_bar
        if _active_bar is not None and _active_bar._last_len > 0 and "\n" in text:
            try:
                self._wrapped.write("\r" + " " * _active_bar._last_len + "\r")
            except Exception:
                pass
            _active_bar._last_len = 0
        try:
            self._wrapped.write(text)
        except UnicodeEncodeError:
            encoding = getattr(self._wrapped, "encoding", None) or "utf-8"
            safe = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
            self._wrapped.write(safe)

    def flush(self):
        self._wrapped.flush()

    def __getattr__(self, name):
        return getattr(self._wrapped, name)


def _install_wrapper():
    if not isinstance(sys.stdout, _BarAwareStdout):
        sys.stdout = _BarAwareStdout(sys.stdout)


class ProgressBar:
    """고정 레이아웃 1줄 진행 바.

    왼쪽 15 terminal cols: 현재 파일명 (초과 시 잘림)
    오른쪽 15 terminal cols: 전체 진행률 bar + 퍼센트
    """

    def __init__(self, total=None):
        global _active_bar
        self.total = total
        self._last_len = 0
        _install_wrapper()
        _active_bar = self

    def update(self, message="", value=None, maximum=None):
        if maximum is not None:
            self.total = maximum
        total = self.total

        # ── 왼쪽: 파일명/레이블, 정확히 _NAME_COLS 디스플레이 칸 ──────────────
        left = _fit_to_cols(str(message or ""), _NAME_COLS)

        # ── 오른쪽: 전체 진행 바 + % ─────────────────────────────────────────
        if value is not None and total:
            try:
                ratio = max(0.0, min(1.0, float(value) / float(total)))
            except (TypeError, ValueError, ZeroDivisionError):
                ratio = 0.0
            filled = int(ratio * _BAR_BLOCKS)
            bar = (
                _GREEN + "█" * filled + _RESET
                + _GREY  + "░" * (_BAR_BLOCKS - filled) + _RESET
            )
            pct = int(ratio * 100)
        else:
            bar = _GREY + "░" * _BAR_BLOCKS + _RESET
            pct = 0

        right = f"{bar} {pct:3d}%"  # _BAR_BLOCKS + 1 + 4 = 15 cols

        line = f"{left} {right}"

        # _last_len = 디스플레이 너비(31)로 고정 → 한글 wide char 불일치 없이 정확히 지워짐
        padding = " " * max(0, self._last_len - _FIXED_LINE_COLS)
        _safe_write(f"\r{line}{padding}")
        sys.__stdout__.flush()
        self._last_len = _FIXED_LINE_COLS

    def done(self):
        global _active_bar
        if self._last_len:
            _safe_write("\n")
        sys.__stdout__.flush()
        self._last_len = 0
        _active_bar = None
