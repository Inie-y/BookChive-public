"""Pairing names learned from tags, who accepts them, and how they fill the library rows."""
import json

import pytest

from core import library_index as li
from core import pairing_learn as pl


def book(i, author, *tags, **extra):
    return {"file_id": f"b{i}", "author": author, "tags": list(tags), **extra}


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "registered_spellings", lambda registry=None: {"정무"})
    monkeypatch.setattr(pl, "STATE_PATH", tmp_path / "learned.json")
    return pl.STATE_PATH


BOOKS = [book(1, "a", "갑을", "백합"), book(2, "b", "#을갑"), book(3, "c", "갑을"),
         book(4, "a", "병정"), book(5, "b", "병정병"), book(6, "a", "혼자", "자혼")]


def test_shape_and_author_count_decide(state):
    found = {c["key"]: c for c in pl.refresh(BOOKS)["candidates"]}
    assert found["갑을"]["forms"] == ["갑을", "을갑"] and found["갑을"]["authors"] == 3
    assert found["병정"]["authors"] == 2
    assert len(found) == 2                                    # a plain tag, and a swapped pair of one author, are not names
    assert pl.pairings_from_tags(["을갑", "병정", "백합", "정무"]) == ["을갑", "정무"]


def test_decisions_survive_a_refresh(state):
    pl.refresh(BOOKS)
    pl.decide("병정", "approved")
    pl.decide("갑을", "rejected")
    pl.refresh(BOOKS)
    assert pl.pairings_from_tags(["을갑", "병정"]) == ["병정"]
    with pytest.raises(KeyError):
        pl.decide("없음", "approved")


def test_filling_rows_leaves_stated_and_typed_pairings(state, tmp_path, monkeypatch):
    rows = [book(1, "a", "갑을", pairing=[]), book(2, "b", "을갑", pairing=["손수"]),
            book(3, "c", "갑을", pairing=[]), *BOOKS[3:]]
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"version": 6, "items": rows}), encoding="utf-8")
    monkeypatch.setattr(li, "INDEX_PATH", index)
    monkeypatch.setattr(li, "load_overrides_bulk", lambda ids: {"b3": {"pairing": []}})
    pl.refresh(BOOKS)
    read = lambda: {r["file_id"]: r.get("pairing") for r in json.loads(index.read_text(encoding="utf-8"))["items"]}
    assert li.fill_tag_pairings() == 1
    assert (read()["b1"], read()["b2"], read()["b3"]) == (["갑을"], ["손수"], [])
    pl.decide("갑을", "rejected")                             # dropping a name takes it off the rows it had filled
    assert li.fill_tag_pairings() == 1 and read()["b1"] == []
