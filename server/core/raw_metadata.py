"""Raw/library metadata helpers for rebuild and recrawl orchestration."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from core.versions import CRAWL_VERSION, PIPELINE_VERSION
from core.utils import quote_yaml_value


@dataclass
class RawDocument:
    path: Path
    file_id: str
    text: str
    meta: dict


def _parse_scalar(value: str) -> str | int:
    value = str(value or "").strip()
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1]
    if re.fullmatch(r"-?\d+", value):
        try:
            return int(value)
        except Exception:
            return value
    return value


def split_front_matter(text: str) -> tuple[dict, str]:
    lines = str(text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, str(text or "")
    end = None
    for idx in range(1, min(len(lines), 300)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        return {}, str(text or "")
    meta = {}
    for raw in lines[1:end]:
        m = re.match(r"([A-Za-z0-9_]+):\s*(.*)$", raw)
        if m:
            meta[m.group(1)] = _parse_scalar(m.group(2))
    body = "\n".join(lines[end + 1 :])
    if str(text or "").endswith("\n"):
        body += "\n"
    return meta, body


def _front_matter(meta: dict) -> str:
    lines = ["---"]
    for key, value in meta.items():
        if isinstance(value, bool):
            rendered = "true" if value else "false"
        elif isinstance(value, int):
            rendered = str(value)
        elif isinstance(value, list):
            rendered = quote_yaml_value(json.dumps(value, ensure_ascii=False))
        else:
            rendered = quote_yaml_value(str(value or ""))
        lines.append(f"{key}: {rendered}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def _render_scalar(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return quote_yaml_value(json.dumps(value, ensure_ascii=False))
    return quote_yaml_value(str(value or ""))


# Fields whose value is a single, unboundedly-growing line (e.g. tweet_ids
# accumulates one entry per crawled tweet). New fields upserted later
# (assign_uuid's "uuid", etc.) must land BEFORE these instead of after them,
# so a prefix-limited header read never has to cross a huge line to reach a
# field that was actually written earlier in wall-clock time.
_HEAVY_TRAILING_FIELDS = {"tweet_ids"}


def _upsert_front_matter(text: str, updates: dict) -> str:
    raw_text = str(text or "")
    lines = raw_text.splitlines()
    if not lines or lines[0].strip() != "---":
        return _front_matter(updates) + "\n" + raw_text.lstrip("\n")

    end = None
    for idx in range(1, min(len(lines), 300)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        return _front_matter(updates) + "\n" + raw_text.lstrip("\n")

    header = list(lines[1:end])
    insert_at = len(header)
    for idx, line in enumerate(header):
        m = re.match(r"^([A-Za-z0-9_]+):", line)
        if m and m.group(1) in _HEAVY_TRAILING_FIELDS:
            insert_at = idx
            break
    for key, value in updates.items():
        rendered = f"{key}: {_render_scalar(value)}"
        replaced = False
        pattern = re.compile(rf"^{re.escape(str(key))}:\s*")
        for idx, line in enumerate(header):
            if pattern.match(line):
                header[idx] = rendered
                replaced = True
                break
        if not replaced:
            header.insert(insert_at, rendered)
            insert_at += 1

    body = "\n".join(lines[end + 1 :])
    if raw_text.endswith("\n"):
        body += "\n"
    # Keep one blank line after the closing ---.
    return "---\n" + "\n".join(header) + "\n---\n\n" + body.lstrip("\n")


def first_url(text: str) -> str:
    m = re.search(r"https?://\S+", str(text or ""))
    return m.group(0).rstrip(").,;]") if m else ""


def load_raw(path: Path) -> RawDocument:
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    meta, _body = split_front_matter(text)
    meta = dict(meta)
    # .thread.txt → stem이 "xxx.thread"가 되므로 .thread 접미사 제거
    _stem = path.stem
    if _stem.endswith('.thread'):
        _stem = _stem[:-len('.thread')]
    meta.setdefault("file_id", _stem)
    if not meta.get("source"):
        meta["source"] = first_url(text)
    if "crawl_version" not in meta:
        meta["crawl_version"] = 0
    fid = str(meta.get("file_id") or path.stem)
    # Warn early so unstable IDs are caught during any rebuild/recrawl run.
    try:
        from core.library_constants import is_stable_file_id
        if not is_stable_file_id(fid):
            import sys
            print(f"[WARN] unstable file_id detected: {fid!r} ({path.name})", file=sys.stderr)
    except Exception:
        pass
    return RawDocument(path=path, file_id=fid, text=text, meta=meta)


def ensure_raw_metadata(text: str, file_id: str, source: str = "", crawl_version: int = CRAWL_VERSION, series_id: str = "", published_at: str = "", subtitle: str = "", cover_url: str = "", series_name: str = "", gallery_id: str = "", gallery_type: str = "", gallery_name: str = "", uuid: str = "") -> str:
    meta, body = split_front_matter(text)
    meta = dict(meta)
    updates = {"file_id": str(file_id or meta.get("file_id") or "")}
    if source or not meta.get("source"):
        updates["source"] = source or meta.get("source") or first_url(text)
    updates["crawl_version"] = str(int(crawl_version))
    # Preserve an existing raw uuid across recrawls -- see devlogs/TODO.md
    # [Bug] raw 파일이 재크롤될 때마다 uuid: 프론트매터가 새로 생성돼
    # books.uuid와 어긋나는 문제 (2026-07-31). This function builds the raw
    # text from freshly-crawled items, which never carries a uuid of its own,
    # so the caller (crawl_helpers/raw_store.py::save_raw()) must look up the
    # previous on-disk uuid and pass it through here -- otherwise
    # core.identity.assign_uuid() finds no uuid in the freshly-written file
    # and mints a brand-new, disconnected one every single recrawl.
    if uuid:
        updates["uuid"] = str(uuid)
    if series_id:
        updates["series_id"] = str(series_id)
    if published_at:
        updates["published_at"] = str(published_at)
    if subtitle:
        updates["subtitle"] = str(subtitle)
    if cover_url:
        updates["cover_url"] = str(cover_url)
    if series_name:
        updates["series_name"] = str(series_name)
    if gallery_id:
        updates["gallery_id"] = str(gallery_id)
    if gallery_type:
        updates["gallery_type"] = str(gallery_type)
    if gallery_name:
        updates["gallery_name"] = str(gallery_name)
    return _upsert_front_matter(text, updates)


def load_library_meta(file_id: str) -> dict:
    from core import book_meta_store
    return book_meta_store.read(file_id) or {}


def needs_reprocess(raw_meta: dict, lib_meta: dict, force: bool = False) -> bool:
    if force:
        return True
    try:
        if int((raw_meta or {}).get("crawl_version") or 0) < CRAWL_VERSION:
            return True
    except Exception:
        return True
    try:
        if int((lib_meta or {}).get("pipeline_version") or 0) < PIPELINE_VERSION:
            return True
    except Exception:
        return True
    return False
