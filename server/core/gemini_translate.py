"""Context-aware translation of one chapter into Korean with the Gemini API.

A sentence-level machine translator (DeepL in core/translate.py) loses names, speaker voice and who is talking to
whom. Here the model gets the work's title and author, a glossary of names it already settled on in earlier chapters, and
the last few translated lines before each batch, and it hands back new glossary entries so the next chapter stays
consistent. Lines are translated one-to-one: the answer must have exactly as many lines as the batch, otherwise the batch is
split and asked again, so the translated chapter always lines up with the source (images, rules and markers stay put).

The key comes from GEMINI_API_KEY (.env); it goes in a request header, never in a URL or a log line.
"""
from __future__ import annotations

import contextvars
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# gemini-3.1-flash-lite: the free tier of gemini-3.5-flash allows 20 requests PER DAY (a work of 436 episodes needs ~450), the lite
# model did not stop at 45 test requests and translates correctly (3.5-flash-lite answered with the Japanese unchanged; 2.5-flash is
# closed to new users). Set GEMINI_MODEL=gemini-3.5-flash for the best quality when the account is billed.
DEFAULT_MODEL = "gemini-3.1-flash-lite"
# A small work (an AsianFanFics story of 13 chapters) is worth the better model: its free tier allows 20 requests a day, which a short work
# fits. Compared on a Chinese chapter: 3.5-flash read as natural Korean fiction, the lite model translated word by word.
QUALITY_MODEL = "gemini-3.5-flash"
SMALL_WORK_CHAPTERS = 20
BATCH_CHARS = 12000         # source characters per request: one request per episode (a request costs ~6 s, a lot of it waiting)
BATCH_LINES = 200
CONTEXT_PAIRS = 4           # translated lines carried into the next batch
MAX_GLOSSARY = 200
_BACKOFF = (5, 15, 30)       # seconds before each retry of a 429 / 5xx answer or a network error
MAX_CHAPTER_CHARS = 80_000  # a guard against sending a whole book by mistake

_LETTER = re.compile(r"[^\W\d_]")
_HANGUL = re.compile(r"[가-힣ㄱ-ㆎ]")
_URL_ONLY = re.compile(r"^\s*(?:https?://\S+|!\[[^\]]*\]\([^)]*\))\s*$")

_INSTRUCTIONS = (
    "You are a professional literary translator working into Korean. Translate every input line into natural, fluent Korean "
    "that reads like a published Korean web novel or post: keep each speaker's voice and level of politeness consistent with "
    "the context, keep who-is-speaking-to-whom clear, and prefer the idiom a Korean writer would use over a literal rendering. "
    "Use the glossary for names and terms exactly as given and add every new proper noun or recurring term you decide on "
    "to the `glossary` answer (source form and Korean form). Keep markers such as ** , [ ] tags, emoji, numbers and URLs "
    "unchanged. Never add notes, explanations or quotation marks of your own. Return exactly one translation per input line, "
    "in the same order; a line that needs no translation is returned as it is. Write Korean fiction, not a word-for-word rendering: "
    "do not turn every he / she pronoun (他, 她, 彼, 彼女) into '그' / '그녀'; repeat the name or leave the subject out as a Korean "
    "novelist would, and keep '그녀' rare."
)


class TranslationError(RuntimeError):
    """A failure the user can act on (no key, quota, network); the message never contains the key.

    `fatal`: retrying the next piece cannot work either (bad key / model, quota used up), so a long run should stop.
    `daily`: the model's free quota for the day is used up (another model may still work)."""

    def __init__(self, message: str, *, fatal: bool = False, daily: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal
        self.daily = daily


class _Blocked(TranslationError):
    """The model refused or cut off one batch: split it and try again."""


def api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


_model_override: contextvars.ContextVar[str] = contextvars.ContextVar("gemini_model", default="")


def model_name() -> str:
    return _model_override.get() or os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


@contextmanager
def use_model(name: str) -> Iterator[None]:
    """Ask `name` instead of the default inside the block (this thread only)."""
    restore = _model_override.set(name)
    try:
        yield
    finally:
        _model_override.reset(restore)


def pick_model(chapter_count: int | None) -> str:
    """The model for a work of this size: the one named in .env when there is one; else the quality model for a small work and the
    default (fast, high free quota) for a big one."""
    explicit = os.environ.get("GEMINI_MODEL", "").strip()
    if explicit:
        return explicit
    small = os.environ.get("GEMINI_QUALITY_MODEL", "").strip() or QUALITY_MODEL
    return small if chapter_count is not None and 0 < chapter_count <= SMALL_WORK_CHAPTERS else DEFAULT_MODEL


def needs_translation(line: str) -> bool:
    """False for blank lines, rules, image / URL lines, number-only lines and lines that are already mostly Hangul."""
    if not line.strip() or _URL_ONLY.match(line):
        return False
    letters = _LETTER.findall(line)
    if not letters:
        return False
    return len(_HANGUL.findall(line)) / len(letters) < 0.5


def _post(payload: dict[str, Any]) -> dict[str, Any]:
    import requests

    key = api_key()
    if not key:
        raise TranslationError("GEMINI_API_KEY is missing: add it to .env and restart the server", fatal=True)
    url = GEMINI_URL.format(model=model_name())
    last = ""
    status = 0
    for attempt in range(len(_BACKOFF) + 1):
        try:
            r = requests.post(url, json=payload, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, timeout=120)
        except requests.RequestException as exc:
            last = f"network error ({type(exc).__name__})"
        else:
            if r.status_code == 200:
                return r.json()
            status = r.status_code
            last = f"HTTP {status}: {_api_message(r)}"
            if status == 400 and payload.get("generationConfig", {}).pop("thinkingConfig", None):
                continue                                 # this model has no switch for thinking: ask again without it
            wait: float | None = None
            if status == 429:
                daily, wait, detail = _quota_info(r)
                if daily:                                # retrying today cannot work: stop at once, with what to do about it
                    raise TranslationError(f"Gemini daily free quota used up for {model_name()} ({detail}). Use another model "
                                           "(GEMINI_MODEL in .env, e.g. gemini-3.1-flash-lite), enable billing, or try tomorrow", fatal=True, daily=True)
            if status not in (429, 500, 503):
                break
            if wait is not None and attempt < len(_BACKOFF):
                time.sleep(min(wait, 60))                # a per-minute limit says how long to wait
                continue
        if attempt < len(_BACKOFF):
            time.sleep(_BACKOFF[attempt])
    # a rejected request (key, model, bad input) or a quota that stayed used up will fail the same way next time
    raise TranslationError(f"Gemini request failed: {last}", fatal=status in (400, 401, 403, 404, 429))


def _quota_info(r: Any) -> tuple[bool, float | None, str]:
    """(is it a per-DAY limit, seconds the API says to wait, short description) of a 429 answer."""
    try:
        details = r.json().get("error", {}).get("details", [])
    except ValueError:
        return False, None, ""
    daily, wait, text = False, None, ""
    for d in details:
        kind = str(d.get("@type", ""))
        if kind.endswith("QuotaFailure"):
            for v in d.get("violations", []):
                daily = daily or "PerDay" in str(v.get("quotaId", ""))
                text = f"limit {v.get('quotaValue', '?')} requests per day" if "PerDay" in str(v.get("quotaId", "")) else str(v.get("quotaId", ""))
        elif kind.endswith("RetryInfo"):
            m = re.match(r"([\d.]+)s", str(d.get("retryDelay", "")))
            wait = float(m.group(1)) if m else None
    return daily, wait, text


def _api_message(r: Any) -> str:
    try:
        return str(r.json().get("error", {}).get("message", ""))[:200]
    except ValueError:
        return ""


POLISH_INSTRUCTIONS = (
    "You are a Korean fiction editor rewriting a machine translation (from Chinese or Japanese) of a romance novel so that it reads as if "
    "a Korean author had written it. Be bold: rewrite every line freely in natural Korean prose. Restructure sentences, reorder clauses, "
    "split or join sentences inside the line, and replace every stiff or literal phrase with what a Korean novelist would really say. "
    "Remove the translated feel: '그녀' / '그' pronouns (name the person, or drop the subject), '~의 ~의' chains, '~에 대한', '~로 인해', "
    "'~하는 중이었다', '~를 가지고 있다', 'N 동안이나', 'A와 함께한 B', redundant 'also' / 'then' connectives, passive voice, and noun-heavy "
    "phrases; prefer short, rhythmic sentences, concrete verbs, and natural Korean sentence endings. Dialogue must sound like speech between "
    "these two people ('언니', 반말 / 존댓말). Keep every fact, event, name (as in the glossary; first names alone are fine) and the mood: "
    "add nothing, leave nothing out, and never intensify or shift the meaning of a sentence (a quiet 'persuade' must not become 'manipulate'). Do not merge lines or split one line into several; keep quotation marks and * markers. Return exactly "
    "one line per input line, in the same order."
)


def _payload(work: dict[str, str], glossary: list[dict[str, str]], previous: list[dict[str, str]], lines: list[str]) -> dict[str, Any]:
    work = dict(work)
    instructions = work.pop("_instructions", _INSTRUCTIONS)          # polish_lines() swaps the instruction, the prompt stays the same shape
    prompt = json.dumps({"work": work, "glossary": glossary[:MAX_GLOSSARY], "previous": previous, "lines": lines}, ensure_ascii=False)
    config: dict[str, Any] = {
        "temperature": 0.3,
        "responseMimeType": "application/json",
        "responseSchema": {
            "type": "OBJECT",
            "properties": {
                "translations": {"type": "ARRAY", "items": {"type": "STRING"}},
                "glossary": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"src": {"type": "STRING"}, "ko": {"type": "STRING"}}, "required": ["src", "ko"]}},
            },
            "required": ["translations"],
        },
    }
    if "flash" in model_name():
        config["thinkingConfig"] = {"thinkingBudget": 0}     # quality is carried by the context; thinking only adds delay
    return {
        "systemInstruction": {"parts": [{"text": instructions}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": config,
        "safetySettings": [{"category": c, "threshold": "BLOCK_NONE"} for c in (
            "HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")],
    }


def _parse(data: dict[str, Any]) -> tuple[list[str], list[dict[str, str]]]:
    cands = data.get("candidates") or []
    if not cands or (data.get("promptFeedback") or {}).get("blockReason"):
        raise _Blocked("the model returned nothing for this passage")
    cand = cands[0]
    if cand.get("finishReason") not in (None, "STOP"):
        raise _Blocked(f"the model stopped early ({cand.get('finishReason')})")
    try:
        body = json.loads(cand["content"]["parts"][0]["text"])
        out = [str(x) for x in body["translations"]]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise _Blocked("the model's answer was not the expected JSON") from exc
    terms = [{"src": str(g["src"]).strip(), "ko": str(g["ko"]).strip()} for g in (body.get("glossary") or [])
             if isinstance(g, dict) and str(g.get("src", "")).strip() and str(g.get("ko", "")).strip()]
    return out, terms


@dataclass
class TranslationResult:
    lines: list[str]
    glossary: list[dict[str, str]]
    skipped: int = 0                     # single lines the model would not translate (kept as written)
    new_terms: list[dict[str, str]] = field(default_factory=list)


def polish_lines(lines: list[str], *, title: str = "", author: str = "", glossary: list[dict[str, str]] | None = None,
                 post: Callable[[dict[str, Any]], dict[str, Any]] | None = None) -> TranslationResult:
    """Make an existing Korean translation read as natural Korean (same lines, same content, no original needed)."""
    return translate_lines(lines, title=title, author=author, glossary=glossary, post=post,
                           instructions=POLISH_INSTRUCTIONS, wanted=lambda ln: bool(ln.strip()))


def merge_glossary(current: list[dict[str, str]], more: list[dict[str, str]]) -> list[dict[str, str]]:
    """Earlier choices win: a name is never re-spelled by a later chapter."""
    seen = {g["src"] for g in current}
    out = list(current)
    for g in more:
        if g["src"] not in seen and len(out) < MAX_GLOSSARY:
            seen.add(g["src"])
            out.append(g)
    return out


def _batches(indices: list[int], lines: list[str]) -> list[list[int]]:
    batches: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for i in indices:
        if cur and (size + len(lines[i]) > BATCH_CHARS or len(cur) >= BATCH_LINES):
            batches.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(lines[i])
    if cur:
        batches.append(cur)
    return batches


def translate_lines(
    lines: list[str],
    *,
    title: str = "",
    author: str = "",
    glossary: list[dict[str, str]] | None = None,
    note: str = "",
    post: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    progress: Callable[[int, int], None] | None = None,
    instructions: str = "",
    wanted: Callable[[str], bool] | None = None,
) -> TranslationResult:
    """Translate `lines` (one chapter, split on newlines). Lines that need no translation come back unchanged.
    `instructions` / `wanted` swap the editor's brief and which lines are worked on (polish_lines())."""
    post = post or _post
    if sum(len(x) for x in lines) > MAX_CHAPTER_CHARS:
        raise TranslationError(f"This chapter is longer than {MAX_CHAPTER_CHARS:,} characters; split it first")
    work = {"title": title, "author": author}
    if note:
        work["note"] = note                              # what the lines are (names, tags, titles): the model translates accordingly
    if instructions:
        work["_instructions"] = instructions
    terms = list(glossary or [])
    out = list(lines)
    todo = [i for i, ln in enumerate(lines) if (wanted or needs_translation)(ln)]
    batches = _batches(todo, lines)
    previous: list[dict[str, str]] = []
    skipped = 0
    for n, batch in enumerate(batches):
        if progress:
            progress(n, len(batches))
        done, skip, got = _translate_batch(batch, lines, work, terms, previous, post)
        for i, ko in done.items():
            out[i] = ko
        skipped += skip
        terms = merge_glossary(terms, got)
        previous = [{"src": lines[i], "ko": done[i]} for i in batch if i in done][-CONTEXT_PAIRS:]
    if progress:
        progress(len(batches), len(batches))
    added = [g for g in terms if g not in (glossary or [])]
    return TranslationResult(lines=out, glossary=terms, skipped=skipped, new_terms=added)


def _translate_batch(batch: list[int], lines: list[str], work: dict[str, str], terms: list[dict[str, str]],
                     previous: list[dict[str, str]], post: Callable[[dict[str, Any]], dict[str, Any]]) -> tuple[dict[int, str], int, list[dict[str, str]]]:
    """(index -> Korean, lines given up on, new glossary entries). A wrong line count or a refusal splits the batch in half."""
    try:
        got, new = _parse(post(_payload(work, terms, previous, [lines[i] for i in batch])))
        if len(got) == len(batch):
            return dict(zip(batch, got)), 0, new
    except _Blocked:
        pass
    if len(batch) == 1:
        return {}, 1, []
    mid = len(batch) // 2
    left, s1, g1 = _translate_batch(batch[:mid], lines, work, terms, previous, post)
    tail = [{"src": lines[i], "ko": left[i]} for i in batch[:mid] if i in left][-CONTEXT_PAIRS:] or previous
    right, s2, g2 = _translate_batch(batch[mid:], lines, work, merge_glossary(terms, g1), tail, post)
    return {**left, **right}, s1 + s2, g1 + g2
