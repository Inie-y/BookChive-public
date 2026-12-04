"""The two per-book rows that used to be the files metadata.json and output.txt, handled together.

A book folder that leaves library/ (trash, dirty/) takes both rows along as files; a permanent delete drops both.
One place, so a caller cannot move the facts and forget the text.
"""
from __future__ import annotations

from pathlib import Path

from core import book_body_store, book_meta_store


def stash(file_id: str, folder: Path) -> None:
    book_meta_store.stash_into(file_id, folder)
    book_body_store.stash_into(file_id, folder)


def take(file_id: str, folder: Path) -> None:
    book_meta_store.take_from(file_id, folder)
    book_body_store.take_from(file_id, folder)


def delete(file_id: str) -> None:
    book_meta_store.delete(file_id)
    book_body_store.delete(file_id)
