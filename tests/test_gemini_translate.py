"""Chapter translation: line handling, retries, glossary carry-over, the store (no network, fake Gemini)."""
import json

import pytest

from core import gemini_translate as gt
from core import translation_store as store


def reply(translations, glossary=None, finish="STOP"):
    body = {"translations": translations, "glossary": glossary or []}
    return {"candidates": [{"finishReason": finish, "content": {"parts": [{"text": json.dumps(body, ensure_ascii=False)}]}}]}


def sent_lines(payload):
    return json.loads(payload["contents"][0]["parts"][0]["text"])["lines"]


def test_needs_translation():
    assert gt.needs_translation("Hello, Watson.")
    assert gt.needs_translation("**It is** raining.")
    assert not gt.needs_translation("")
    assert not gt.needs_translation("   ")
    assert not gt.needs_translation("---")
    assert not gt.needs_translation("1234 !!")
    assert not gt.needs_translation("![img](x.png)")
    assert not gt.needs_translation("https://example.com/a")
    assert not gt.needs_translation("이미 한국어입니다.")
    assert gt.needs_translation("Mostly English with 한 글자")


def test_only_translatable_lines_are_sent_and_put_back_in_place():
    seen = []

    def post(payload):
        seen.append(sent_lines(payload))
        return reply(["안녕하세요, 왓슨.", "**비**가 오고 있어요."])

    lines = ["", "Hello, Watson.", "![img](x.png)", "**It is** raining.", "이미 한국어입니다."]
    res = gt.translate_lines(lines, post=post)
    assert seen == [["Hello, Watson.", "**It is** raining."]]
    assert res.lines == ["", "안녕하세요, 왓슨.", "![img](x.png)", "**비**가 오고 있어요.", "이미 한국어입니다."]
    assert res.skipped == 0


def test_wrong_line_count_splits_the_batch_and_still_lines_up():
    calls = []

    def post(payload):
        lines = sent_lines(payload)
        calls.append(len(lines))
        if len(lines) > 1:
            return reply(["하나만"])                       # wrong count for a batch of 2+
        return reply([f"KO:{lines[0]}"])

    res = gt.translate_lines(["One.", "Two.", "Three."], post=post)
    assert res.lines == ["KO:One.", "KO:Two.", "KO:Three."]
    assert calls[0] == 3 and 1 in calls


def test_a_refused_line_is_kept_as_written_and_counted():
    def post(payload):
        lines = sent_lines(payload)
        if "Bad line." in lines:
            return reply([], finish="SAFETY")
        return reply([f"KO:{x}" for x in lines])

    res = gt.translate_lines(["Good one.", "Bad line.", "Fine too."], post=post)
    assert res.lines == ["KO:Good one.", "Bad line.", "KO:Fine too."]
    assert res.skipped == 1


def test_glossary_and_previous_lines_reach_the_next_batch(monkeypatch):
    monkeypatch.setattr(gt, "BATCH_CHARS", 12)
    payloads = []

    def post(payload):
        payloads.append(json.loads(payload["contents"][0]["parts"][0]["text"]))
        n = len(payloads)
        return reply([f"KO{n}"], glossary=[{"src": "Holmes", "ko": "홈즈"}] if n == 1 else [])

    res = gt.translate_lines(["Holmes spoke.", "Then left."], title="Study", author="Doyle", glossary=[{"src": "Watson", "ko": "왓슨"}], post=post)
    assert len(payloads) == 2
    assert payloads[0]["work"] == {"title": "Study", "author": "Doyle"} and payloads[0]["previous"] == []
    assert payloads[1]["glossary"] == [{"src": "Watson", "ko": "왓슨"}, {"src": "Holmes", "ko": "홈즈"}]
    assert payloads[1]["previous"] == [{"src": "Holmes spoke.", "ko": "KO1"}]
    assert res.glossary[-1] == {"src": "Holmes", "ko": "홈즈"}


def test_glossary_keeps_the_first_spelling():
    merged = gt.merge_glossary([{"src": "Holmes", "ko": "홈즈"}], [{"src": "Holmes", "ko": "홈스"}, {"src": "Lestrade", "ko": "레스트레이드"}])
    assert merged == [{"src": "Holmes", "ko": "홈즈"}, {"src": "Lestrade", "ko": "레스트레이드"}]


def test_missing_key_is_a_clear_error_and_no_request(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(gt.TranslationError, match="GEMINI_API_KEY"):
        gt.translate_lines(["Hello there."])


def test_request_sends_the_key_in_a_header_only(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET-KEY-123")
    import requests

    seen = {}

    class R:
        status_code = 200
        def json(self):
            return reply(["안녕"])

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, headers=headers)
        return R()

    monkeypatch.setattr(requests, "post", fake_post)
    assert gt.translate_lines(["Hello."]).lines == ["안녕"]
    assert "SECRET-KEY-123" not in seen["url"] and seen["headers"]["x-goog-api-key"] == "SECRET-KEY-123"


def test_store_serves_only_the_text_it_was_made_from(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "TRANSLATIONS_DIR", tmp_path)
    store.put("threads:a/b", 2, "Hello\nWorld", ["안녕", "세계"], [{"src": "World", "ko": "세계"}], model="m")
    assert store.get("threads:a/b", 2, "Hello\nWorld")["lines"] == ["안녕", "세계"]
    assert store.get("threads:a/b", 2, "Hello\nWorld!") is None       # the text changed since
    assert store.get("threads:a/b", 3, "Hello\nWorld") is None
    assert store.glossary("threads:a/b") == [{"src": "World", "ko": "세계"}]


def test_polish_works_on_korean_lines_with_the_editor_brief_and_keeps_the_lines():
    seen = []

    def post(payload):
        seen.append(payload)
        lines = sent_lines(payload)
        return reply([x.replace("그녀는", "하늘은") for x in lines])

    lines = ["그녀는 안경을 고쳐 썼다.", "", "“언니, 일어나요.”"]
    res = gt.polish_lines(lines, title="x", glossary=[{"src": "金天空", "ko": "김하늘"}], post=post)
    assert res.lines == ["하늘은 안경을 고쳐 썼다.", "", "“언니, 일어나요.”"]               # Korean lines ARE sent; the blank one is not
    assert sent_lines(seen[0]) == ["그녀는 안경을 고쳐 썼다.", "“언니, 일어나요.”"]
    assert seen[0]["systemInstruction"]["parts"][0]["text"] == gt.POLISH_INSTRUCTIONS
    assert "_instructions" not in seen[0]["contents"][0]["parts"][0]["text"]


def test_translation_instructions_are_unchanged_by_polishing():
    seen = []
    gt.translate_lines(["Hello there."], post=lambda p: seen.append(p) or reply(["안녕"]))
    assert seen[0]["systemInstruction"]["parts"][0]["text"] == gt._INSTRUCTIONS
