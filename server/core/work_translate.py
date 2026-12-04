"""Korean translation of a crawled chapter in the context of its work (shared by the Kakuyomu and AsianFanFics crawls).

Every chapter of a work is translated with the same work-level context: the work title and author, a glossary that grows
chapter by chapter (names are spelled once and kept), and the lines just before each batch. The work title is translated ONCE
and reused, so every chapter of a series carries the identical Korean series name (translating it per chapter gave slightly
different names, which splits a series). Each translated chapter is stored right away (core/translation_store.py, keyed by the
chapter's own text), so a crawl that stops half-way, or the same work crawled again, pays only for the chapters not done yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from core import gemini_translate as engine
from core import translation_store as store

Post = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass
class ChapterTranslation:
    title: str          # Korean chapter title (after `fix_title`)
    body: str
    work_title: str
    skipped: int        # lines the model refused (kept in the source language)
    cached: bool


def _with_model(chapter_count: int | None, run: Callable[[], Any]) -> Any:
    """`run()` with the model that fits the work's size; when that model's daily quota is used up, once more with the default one."""
    model = engine.pick_model(chapter_count)
    try:
        with engine.use_model(model):
            return run()
    except engine.TranslationError as exc:
        if not exc.daily or model == engine.DEFAULT_MODEL:
            raise
        with engine.use_model(engine.DEFAULT_MODEL):
            return run()


def translated_work_title(key: str, work_title: str, author: str, post: Post | None = None, *, chapter_count: int | None = None) -> str:
    """The Korean work title, translated the first time and the same afterwards."""
    cached = store.get_meta(key, "work_title")
    if isinstance(cached, dict) and cached.get("src") == work_title and cached.get("ko"):
        return str(cached["ko"])
    res = _with_model(chapter_count, lambda: engine.translate_lines([work_title], title=work_title, author=author,
                                                                      glossary=store.glossary(key), post=post))
    ko = res.lines[0].strip()
    if res.skipped or not ko:
        return work_title                              # refused: keep it readable, and ask again next time
    store.put_meta(key, "work_title", {"src": work_title, "ko": ko})
    return ko


def translate_cached(key: str, meta_key: str, sources: list[str], *, note: str, work_title: str = "", author: str = "",
                     post: Post | None = None) -> dict[str, str]:
    """Korean for a few short source strings (a pen name, tags, chapter titles), asked once and remembered per work. A string the
    model refused stays as it was and is asked again next time. Returns {source: Korean (or the source itself)}."""
    cached = store.get_meta(key, meta_key)
    known: dict[str, str] = {str(k): str(v) for k, v in cached.items()} if isinstance(cached, dict) else {}
    missing = [s for s in dict.fromkeys(sources) if s.strip() and s not in known]
    if missing:
        res = engine.translate_lines(missing, title=work_title, author=author, glossary=store.glossary(key), note=note, post=post)
        for src, ko in zip(missing, res.lines):
            if ko.strip() and (res.skipped == 0 or ko.strip() != src):
                known[src] = ko.strip()
        store.put_meta(key, meta_key, known)
        store.put_glossary(key, res.glossary)
    return {s: known.get(s, s) for s in sources}


def compose_title(work_title: str, episode_title: str) -> str:
    """The saved book title: the work name then the episode ("작품명 12화"), the form the series logic reads. A title that already
    starts with the work name is left alone."""
    work, ep = work_title.strip(), episode_title.strip()
    if not work or ep.startswith(work):
        return ep or work
    return f"{work} {ep}".strip()


def translate_chapter(*, key: str, chapter: int, title: str, work_title: str, author: str, body: str,
                      fix_title: Callable[[str, str], str] | None = None, post: Post | None = None,
                      chapter_count: int | None = None, note: str = "") -> ChapterTranslation:
    """Translate one chapter (title + body) in the context of its work `key`. Raises engine.TranslationError when it cannot.
    `fix_title(source_title, translated_title)` lets a site keep its own numbering in the Korean title. `chapter_count` (the
    work's size) picks the model; `note` tells the model what kind of text this is."""
    lines = [title, ""] + body.split("\n")
    text = "\n".join(lines)
    work_ko = translated_work_title(key, work_title, author, post, chapter_count=chapter_count)
    hit = store.get(key, chapter, text)
    if hit:
        out, skipped, cached = [str(x) for x in hit["lines"]], int(hit.get("skipped") or 0), True
    else:
        used: list[str] = []

        def run() -> Any:
            used.append(engine.model_name())
            return engine.translate_lines(lines, title=work_title, author=author, glossary=store.glossary(key), note=note, post=post)

        res = _with_model(chapter_count, run)
        store.put(key, chapter, text, res.lines, res.glossary, model=used[-1], skipped=res.skipped)
        out, skipped, cached = res.lines, res.skipped, False
    ko_title = fix_title(title, out[0]) if fix_title else (out[0].strip() or title)
    return ChapterTranslation(title=ko_title, body="\n".join(out[2:]), work_title=work_ko, skipped=skipped, cached=cached)
