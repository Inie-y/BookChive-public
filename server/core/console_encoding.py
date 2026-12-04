"""Windows console codepage (cp949 etc.) safety for stdout/stderr.

print() with an em-dash, arrow, or other character outside the active
console codepage crashes outright with UnicodeEncodeError on a Korean-
locale Windows console with no UTF-8 override -- confirmed root cause of a
crawl silently stopping partway through (a print() deep in Postype
extraction hit an em-dash already present in the scraped content, the
process died with only the raw text written so far ever reaching disk,
read by the user as "only ~80% crawled"). Separately, this exact class of
crash already took down app.py at startup once (see .claude/PITFALLS.md).

errors='backslashreplace' means a character the console still can't render
comes out as visible escaped text (\\u2014) instead of raising -- readable
enough for logs, never fatal. Call this as the very first thing an
entrypoint does, before any other import that might print something.
"""
import sys


def ensure_utf8_console() -> None:
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (ValueError, OSError) as exc:
            # Stream refused reconfiguration (already detached/closed, or
            # a non-negotiable encoding). Surface it on the real stderr
            # instead of silently leaving the original codepage in place --
            # that would defeat the whole point of this function.
            print(f"[console_encoding] could not reconfigure {stream_name}: {exc}",
                  file=sys.__stderr__)
