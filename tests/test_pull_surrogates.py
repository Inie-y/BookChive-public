"""A phone string cut through an emoji (a lone surrogate) must not break the periodic pull."""
import cloudflare_sync as cf

LONE = "\ud835"  # first half of a math-letter pair, as left by JS String.slice


def test_scrub_replaces_lone_surrogates_everywhere():
    data = {"state": {"recentReads": [{"preview": "abc" + LONE}]}, "queue": [f"x{LONE}y"], "n": 3}
    out = cf.scrub_surrogates(data)
    assert out == {"state": {"recentReads": [{"preview": "abc�"}]}, "queue": ["x�y"], "n": 3}
    out["state"]["recentReads"][0]["preview"].encode("utf-8")  # encodable now


def test_scrub_keeps_real_characters():
    assert cf.scrub_surrogates("한글 𝔉𝔬𝔩 🙂") == "한글 𝔉𝔬𝔩 🙂"


def test_pull_with_lone_surrogate_still_marks_edits_applied(monkeypatch, tmp_path):
    posts = []
    saved = []
    pending = {
        "meta_edits": [{"book_id": "b1", "field": "rating"}],
        "state": {"recentReads": [{"preview": "x" + LONE}]},
    }
    monkeypatch.setattr(cf, "_load_pull_state", lambda: {})
    monkeypatch.setattr(cf, "_save_pull_state", saved.append)
    monkeypatch.setattr(cf, "_get", lambda path: pending)
    monkeypatch.setattr(cf, "_post", lambda path, payload: posts.append(payload) or {})
    monkeypatch.setattr(cf, "_apply_meta_edits", lambda edits: None)
    monkeypatch.setattr(cf, "_merge_state", lambda state: state["recentReads"][0]["preview"].encode("utf-8"))
    monkeypatch.setattr(cf, "_merge_annotations", lambda rows: None)

    result = cf.pull_phone_changes()

    assert result["ok"] is True
    assert posts and posts[0]["mark_meta_applied"] == [{"book_id": "b1", "field": "rating"}]
    assert saved and saved[0].get("state_hash")
