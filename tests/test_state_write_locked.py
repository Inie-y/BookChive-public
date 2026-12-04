"""A file another program holds for a moment (Windows: WinError 5) is written on a later try, not given up."""
from pathlib import Path

from core import library_store, overrides


def test_a_users_note_survives_a_briefly_locked_file(tmp_path, monkeypatch):
    monkeypatch.setattr(overrides, "OVERRIDES_DIR", tmp_path)
    monkeypatch.setattr(library_store.time, "sleep", lambda seconds: None)
    real, refused = Path.replace, []

    def locked_twice(self, target):
        if len(refused) < 2:
            refused.append(target)
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", locked_twice)
    overrides.save_override("b1", {"rating": 4})
    assert len(refused) == 2 and overrides.load_override("b1")["rating"] == 4
    assert [p.name for p in tmp_path.iterdir()] == ["b1.json"]                # no temporary file left
