"""The stored facts of a book must not carry a copy of the body: the chapter blocks are derived data, computed when a chapter is read."""
import json

import pytest

import mobile_reader as mr
from core import book_meta_store as store
from core import book_metadata as bm
from core.body_blocks import text_to_blocks

DIVIDER = "─" * 40

RICH_BLOCKS = [
    {"type": "box", "blocks": [{"type": "para", "inlines": ["Notice line one."]}, {"type": "para", "inlines": ["Notice line two."]}]},
    {"type": "para", "inlines": ["First paragraph of the story."]},
    {"type": "para", "inlines": ["Second paragraph of the story."]},
    {"type": "image", "url": "https://example.test/pic.png"},
]
RICH_BODY = "[박스]\nNotice line one.\nNotice line two.\n[/박스]\nFirst paragraph of the story.\nSecond paragraph of the story.\n[삽화: https://example.test/pic.png]"


def _output(title: str, body: str, blocks: list | None = None) -> str:
    front = ['---', f'title: "{title}"', 'author: "Tester"', 'platform_adult: false']
    if blocks is not None:
        front.append("body_blocks: " + json.dumps(json.dumps(blocks, ensure_ascii=False), ensure_ascii=False))
    front.append('---')
    return "\n".join(front) + f"\n\n작가: Tester\n제목: {title}\n출처: postype\n\n[목차]\n1. {title}\n\n{DIVIDER}\n\n1. {title}\n\n{body}\n\n{DIVIDER}\n"


@pytest.fixture()
def book(tmp_path, monkeypatch):
    monkeypatch.setattr(mr, "_series_membership_payload", lambda book_id: None)          # the registry is not what is tested
    monkeypatch.setattr(bm.first_added, "get", lambda file_id: 0)
    monkeypatch.setattr(store, "_db_path", lambda: tmp_path / "book_meta.db")

    def make(name: str, text: str):
        folder = tmp_path / name
        folder.mkdir()
        path = folder / "output.txt"
        path.write_text(text, encoding="utf-8")
        bm.write_book_metadata(path)
        return path

    return make


def _strip_blocks(path):
    data = store.read(path.parent.name)
    for row in data["chapters"]:
        row.pop("blocks", None)
    store.write(path.parent.name, data)


def test_stored_facts_do_not_hold_the_body_in_any_form(book):
    body = "\n".join(f"Paragraph number {i} of a long chapter, with enough words to matter." for i in range(80))
    path = book("plain", _output("Long", body))
    data = store.read("plain")
    assert data["chapters"] and all("blocks" not in row and "body" not in row for row in data["chapters"])
    assert len(json.dumps(data, ensure_ascii=False).encode("utf-8")) < 0.25 * path.stat().st_size      # derived data stays small next to the text


def test_formatted_blocks_still_reach_the_reader_when_metadata_has_none(book):
    path = book("rich", _output("Rich", RICH_BODY, RICH_BLOCKS))
    _strip_blocks(path)
    chapters = mr.load_book_detail(path, "rich")["chapters"]
    assert chapters[0]["blocks"] == RICH_BLOCKS                       # the box and the picture come from body_blocks in output.txt


def test_a_chapter_without_body_blocks_gets_the_blocks_of_its_text(book):
    body = "One line.\n\nAnother line with **bold** words."
    path = book("plain2", _output("Plain", body))
    _strip_blocks(path)
    chapter = mr.load_book_detail(path, "plain2")["chapters"][0]
    expected = text_to_blocks(mr.parse_book(path)[0].body)            # the body as parsed from output.txt, as the builder saw it
    assert chapter["blocks"] == expected and expected


def test_old_metadata_with_stored_blocks_reads_the_same_as_the_new_shape(book):
    path = book("legacy", _output("Rich", RICH_BODY, RICH_BLOCKS))
    stripped_payload = (_strip_blocks(path), mr.load_book_detail(path, "legacy"))[1]
    legacy = store.read("legacy")
    legacy["chapters"][0]["blocks"] = RICH_BLOCKS                      # what every existing library entry still has
    store.write("legacy", legacy)
    assert mr.load_book_detail(path, "legacy")["chapters"] == stripped_payload["chapters"]
