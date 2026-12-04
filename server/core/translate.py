"""Translation engine abstraction for BookChive.

The user's language (settings translation_language) switches translation on; the engine follows from the keys at hand,
or from TRANSLATION_ENGINE / settings translation_engine when one of these is named:
  none   — return original text unchanged
  deepl  — DeepL API (500K chars/month free)
  gemini — Gemini API (context-aware; Kakuyomu crawls use core.kakuyomu_translate, which keeps a glossary per work)

Required env vars per engine:
  deepl:  DEEPL_API_KEY
  gemini: GEMINI_API_KEY
"""

from __future__ import annotations

import os


def _get_engine() -> str:
    """The engine that translates a crawled Kakuyomu / AsianFanFics chapter, chosen by the user's language alone. These
    engines write Korean: any other language, or translation switched off, keeps the source text."""
    from core.settings import load_settings, reader_language
    if reader_language() != "ko":
        return "none"
    chosen = str(load_settings().get("translation_engine") or os.environ.get("TRANSLATION_ENGINE", "")).strip().lower()
    if chosen in ("gemini", "deepl"):
        return chosen
    from core.env import load_env
    load_env()
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return "gemini"
    return "deepl" if os.environ.get("DEEPL_API_KEY", "").strip() else "none"


def _split_chunks(text: str, max_chars: int) -> list[str]:
    """Split text into chunks of at most max_chars, preserving paragraph breaks."""
    paragraphs = text.split("\n")
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for para in paragraphs:
        # +1 for the newline we'll join back
        if current_len + len(para) + 1 > max_chars and current:
            chunks.append("\n".join(current))
            current = []
            current_len = 0
        current.append(para)
        current_len += len(para) + 1

    if current:
        chunks.append("\n".join(current))
    return chunks


def _translate_deepl(text: str, src: str, tgt: str) -> str:
    import requests as _req

    api_key = os.environ.get("DEEPL_API_KEY", "")
    if not api_key:
        raise RuntimeError("DeepL API key missing: set DEEPL_API_KEY")

    # Free tier uses api-free.deepl.com
    base = "https://api-free.deepl.com" if api_key.endswith(":fx") else "https://api.deepl.com"
    # DeepL lang codes: JA → KO
    src_dl = src.upper()
    tgt_dl = tgt.upper()

    results: list[str] = []
    for chunk in _split_chunks(text, 120_000):  # DeepL: 128K chars/request
        r = _req.post(
            f"{base}/v2/translate",
            headers={"Authorization": f"DeepL-Auth-Key {api_key}"},
            data={"text": chunk, "source_lang": src_dl, "target_lang": tgt_dl},
            timeout=30,
        )
        r.raise_for_status()
        results.append(r.json()["translations"][0]["text"])
    return "\n".join(results)


def translate_text(text: str, src: str = "ja", tgt: str = "ko", engine: str | None = None) -> str:
    """Translate text. Returns original if engine is 'none' or unset.

    Args:
        text: source text
        src: BCP-47 source language code (e.g. 'ja')
        tgt: BCP-47 target language code (e.g. 'ko')
        engine: override engine; None reads from settings/env
    """
    eng = (engine or _get_engine()).lower()
    if not text or eng == "none" or not eng:
        return text
    if eng == "deepl":
        return _translate_deepl(text, src, tgt)
    if eng == "gemini":
        # no work context here (plain text in, text out); a Kakuyomu crawl goes through core.kakuyomu_translate instead
        from core.gemini_translate import translate_lines
        return "\n".join(translate_lines(text.split("\n")).lines)
    raise RuntimeError(f"Unknown translation engine: {eng!r}. Valid: none, deepl, gemini")


def translation_engine_active() -> bool:
    """Return True if a real translation engine is configured."""
    return _get_engine() not in ("none", "")
