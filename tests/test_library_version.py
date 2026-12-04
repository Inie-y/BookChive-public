"""/api/library/version: the same while the library is unchanged, different as soon as a signature moves."""
import pytest
from flask import Flask

from api import library_cache as lc
from api.files import bp


@pytest.fixture()
def client(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app.test_client()


def _version(client):
    return client.get("/api/library/version").get_json()["version"]


def test_same_signatures_give_the_same_version(client, monkeypatch):
    monkeypatch.setattr(lc, "_library_index_signature", lambda: (1, 2))
    monkeypatch.setattr(lc, "_override_signature", lambda: (("a.json", 1, 1),))
    monkeypatch.setattr(lc, "_raw_text_signature", lambda: (3, 4))
    monkeypatch.setattr(lc, "_series_registry_signature", lambda: ())
    assert _version(client) == _version(client)
    assert len(_version(client)) == 16


@pytest.mark.parametrize("name,changed", [
    ("_library_index_signature", (9, 9)),
    ("_override_signature", (("a.json", 2, 1),)),            # a rating / star / comment was written
    ("_raw_text_signature", (3, 5)),                         # a file was added or removed
    ("_series_registry_signature", (("s.json", 1, 1),)),     # a series was changed
])
def test_any_changed_signature_changes_the_version(client, monkeypatch, name, changed):
    monkeypatch.setattr(lc, "_library_index_signature", lambda: (1, 2))
    monkeypatch.setattr(lc, "_override_signature", lambda: (("a.json", 1, 1),))
    monkeypatch.setattr(lc, "_raw_text_signature", lambda: (3, 4))
    monkeypatch.setattr(lc, "_series_registry_signature", lambda: ())
    before = _version(client)
    monkeypatch.setattr(lc, name, lambda: changed)
    assert _version(client) != before
