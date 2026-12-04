import json
import mimetypes
import re
import socket
import sys
import threading
import webbrowser
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

# Must run before any other import that might print() scraped/library
# content -- see core/console_encoding.py.
from core.console_encoding import ensure_utf8_console
from core import book_doc, book_meta_store, book_text, thread_edit, thread_quote, thread_translation, translation_provenance
ensure_utf8_console()

from core.settings import BASE_DIR, LIBRARY_DIR, RAW_DIR, WEB_READER_STATE_FILE, ensure_dirs
from core.tags import normalize_tag
from core.body_blocks import text_to_blocks
from core.adult_policy import front_matter_adult, is_postype_platform, resolve_chapter_adult
from core.utils import read_text_safely, strip_yaml_quotes


WEB_DIR = BASE_DIR / "web_reader"
STATE_FILE = WEB_READER_STATE_FILE
DEFAULT_PORT = 8765


@dataclass
class WebChapter:
    index: int
    title: str
    body: str
    tags: tuple = ()
    adult: bool = False
    date: str = ''
    tweet_id: str = ''
    blocks: list = field(default_factory=list)
    original: str = ''        # the text as written, when `body` is a translation of it

    def __post_init__(self):
        if not self.blocks and self.body:
            self.blocks = text_to_blocks(self.body)


# Single source for these 4 markers lives in core.thread_format (see
# [Cleaning P3] for why the block-boundary/field-extraction *logic* stays
# split between the two parsers -- only the regex constants themselves are
# shared here, aliased to the names this file's code already uses).
from core.thread_format import (
    _TWEET_ID_LINE_RE,
    _TWEET_DATE_LINE_RE,
    _IMAGE_RE as _TWEET_IMAGE_RE,
    _GIF_RE as _TWEET_GIF_RE,
)


def _parse_tweet_block(raw_lines: list[str], seq: int) -> 'WebChapter':
    """공통 블록 파서: 날짜/ID 추출 후 나머지는 body로.

    이미지/움짤은 텍스트보다 항상 뒤에 붙인다 (Twitter 규칙).
    2개 이상은 [gallery: url1|url2|...] 포맷으로 묶어서 그리드 렌더링.
    """
    date = ''
    status_id = ''
    translation, raw_lines = thread_translation.take(raw_lines)
    quote: dict | None = None
    body_lines: list[str] = []
    media: list[tuple[str, str]] = []  # (type, url_or_spec)
    for line in raw_lines:
        ti = _TWEET_ID_LINE_RE.match(line)
        if ti and not status_id:
            status_id = ti.group(1).strip(); continue
        dm = _TWEET_DATE_LINE_RE.match(line)
        if dm and not date:
            date = dm.group(1).strip(); continue
        img_m = _TWEET_IMAGE_RE.match(line)
        if img_m:
            media.append(('image', img_m.group(1).strip()))
            continue
        gif_m = _TWEET_GIF_RE.match(line)
        if gif_m:
            media.append(('gif', gif_m.group(1).strip()))
            continue
        if (found := thread_quote.parse(line)):
            quote = found; continue
        body_lines.append(line)

    # 텍스트 본문 먼저
    body_text = normalize_reader_body('\n'.join(body_lines))

    # gif poster URL과 중복인 image 항목 제거 (크롤러가 thumbnail을 image로도 저장하는 경우)
    gif_posters = {ispec.split('|')[0].split('?')[0] for itype, ispec in media if itype == 'gif'}
    media = [(itype, ispec) for itype, ispec in media
             if not (itype == 'image' and ispec.split('?')[0] in gif_posters)]

    # 이미지는 텍스트 뒤에 붙임
    if media:
        if len(media) == 1:
            itype, ispec = media[0]
            media_line = f'[gif: {ispec}]' if itype == 'gif' else f'[image: {ispec}]'
        else:
            # 2장 이상: 갤러리 포맷 (gif는 poster URL만 추출)
            urls = []
            for itype, ispec in media:
                if itype == 'gif':
                    urls.append(ispec.split('|')[0])  # poster
                else:
                    urls.append(ispec)
            media_line = f'[gallery: {"||".join(urls)}]'
    else:
        media_line = ''

    def whole(words: str, translated: bool) -> str:
        """The post as one text: its words, its media, then the post it quotes."""
        card = thread_quote.shown(quote, translated) if quote else ''
        return '\n\n'.join(part for part in (words, media_line, card) if part).strip()

    original = ''
    body = whole(body_text, False)
    if translation or (quote and quote.get('translation')):     # read in the user's language; as written stays beside it
        words = normalize_reader_body(translation['text']) if translation else body_text
        original, body = body, whole(words, True)
    return WebChapter(
        index=seq,
        title='',
        body=body,
        tags=(),
        adult=False,
        date=date,
        tweet_id=status_id or str(seq + 1),
        original=original,
    )


def _parse_thread_txt(text: str, limit: int | None = None) -> 'list[WebChapter]':
    """Parse .thread.txt into WebChapter list. 구형(━━ N ━━)과 신형(빈 줄 구분) 모두 지원.
    `limit`: stop after that many tweets (the list card only needs the first; parsing all of a long thread is the cost).

    Block-boundary detection is shared with core.thread_format.parse_thread_file()
    via split_thread_blocks() -- see [Cleaning P3] in DEVLOG.md. Only the
    per-block field extraction (_parse_tweet_block, below) stays local, since
    it folds media back into the display body text, which parse_thread_file()
    does not need.
    """
    from core.thread_format import split_thread_blocks

    eq_pos = text.find('═')
    body_section = text[text.find('\n', eq_pos):].strip() if eq_pos >= 0 else text

    chapters: list[WebChapter] = []
    for block_lines in split_thread_blocks(body_section):
        ch = _parse_tweet_block(block_lines, len(chapters))
        if ch.body or ch.date:
            chapters.append(ch)
            if limit is not None and len(chapters) >= limit:
                break

    return chapters


_ALIGN_TAG_RE = re.compile(r'\[align:[a-z]+\]', re.IGNORECASE)

def normalize_reader_body(body):
    text = str(body or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""
    text = _ALIGN_TAG_RE.sub('', text)

    lines = text.splitlines()
    longest = max((len(line) for line in lines), default=0)
    if longest < 900:
        return text

    normalized = []
    for line in lines:
        raw = line.strip()
        if len(raw) < 900:
            normalized.append(raw)
            continue

        raw = re.sub(r"\s+", " ", raw)
        raw = re.sub(r"([.!?。？！…]+[\"'”’」』)]*)\s+(?=[“\"'‘「『(]*[가-힣A-Za-z0-9])", r"\1\n", raw)
        raw = re.sub(r"([\"”])\s+(?=[“\"])", r"\1\n", raw)
        raw = re.sub(r"\s+(\[[^\]\n]{1,80}\])", r"\n\1", raw)
        raw = re.sub(r"(\[[^\]\n]{1,80}\])\s+", r"\1\n", raw)
        normalized.extend(part.strip() for part in raw.splitlines() if part.strip())

    return "\n".join(normalized).strip()


def parse_front_matter_metadata(text):
    """Parse a YAML-ish front-matter block delimited by leading/trailing "---".

    Best-effort: if the closing "---" isn't found within the text given (the
    text was truncated by a caller, or is simply malformed), this still
    returns whatever key:value lines parsed cleanly before the cutoff rather
    than discarding the whole block. A prior all-or-nothing version turned
    "one field's value ran long" into "every field vanished" — see DEVLOG
    Session 190 / tests/test_front_matter_partial_parse.py for the real
    incident this caused (68% of Twitter thread files silently lost their
    entire header when a caller pre-truncated to 600 characters).
    """
    lines = str(text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    limit = min(len(lines), 260)
    end = None
    for idx in range(1, limit):
        if lines[idx].strip() == "---":
            end = idx
            break
    body_lines = lines[1:end] if end is not None else lines[1:limit]

    meta = {}
    current_list = None
    current_object = None
    for raw in body_lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.startswith("  - ") and current_list:
            meta.setdefault(current_list, []).append(strip_yaml_quotes(raw[4:].strip()))
            continue
        if raw.startswith("  ") and current_object:
            m_child = re.match(r"\s+([A-Za-z0-9_]+):\s*(.*)$", raw)
            if m_child:
                meta.setdefault(current_object, {})[m_child.group(1)] = strip_yaml_quotes(m_child.group(2))
            continue
        current_list = None
        current_object = None
        m = re.match(r"([A-Za-z0-9_]+):\s*(.*)$", raw)
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if value == "":
            # 'fandom' is collected as a list here but flattened to a
            # comma-joined string below -- it is a scalar string everywhere
            # downstream (see core/text_parse.py's matching copy), so a real
            # multi-line `fandom:` block must not leak a list out.
            if key in ("tags", "candidate_tags", "pairing", "chapters", "fandom"):
                current_list = key
                meta.setdefault(key, [])
            else:
                current_object = key
                meta.setdefault(key, {})
        elif value == "{}":
            meta[key] = {}          # an empty inline mapping (platform_raw: {}), not the 2-character string "{}"
        elif value == "[]":
            meta[key] = []
        else:
            meta[key] = strip_yaml_quotes(value)
    if isinstance(meta.get("fandom"), list):
        meta["fandom"] = ", ".join(x for x in meta["fandom"] if x)
    return meta


def _parse_tag_line(text, limit):
    tags = []
    seen = set()
    for raw in str(text or "").splitlines()[:limit]:
        m = re.match(r"^\s*(?:태그|tags?)\s*[:：]\s*(.*)$", raw, flags=re.IGNORECASE)
        if not m:
            continue
        for tag in re.split(r"[\s,，#]+", m.group(1).strip()):
            tag = normalize_tag(tag)
            if not tag:
                continue
            key = tag.casefold()
            if key in seen:
                continue
            seen.add(key)
            tags.append(tag)
    return tuple(tags)


def parse_tags_from_header(text):
    return _parse_tag_line(text, 60)


def parse_field_from_header(text, names):
    name_pat = "|".join(re.escape(name) for name in names)
    for raw in str(text or "").splitlines()[:60]:
        m = re.match(rf"^\s*(?:{name_pat})\s*[:：]\s*(.*)$", raw, flags=re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return ""


def parse_inline_tags(text):
    return _parse_tag_line(text, 12)


def safe_book_path(book_id):
    name = unquote(str(book_id or ""))
    if not name:
        return None

    library_root = LIBRARY_DIR.resolve()
    library_candidates = []
    if "/" in name or "\\" in name:
        try:
            from core.library_resolver import resolve_storage_entity

            entity = resolve_storage_entity(name)
            if entity:
                library_candidates.append(entity.output_path.resolve())
                library_candidates.append(entity.raw_path.resolve())
        except Exception:
            pass
    if "/" not in name and "\\" not in name:
        library_candidates.append((LIBRARY_DIR / name / "output.txt").resolve())
        library_candidates.append((LIBRARY_DIR / name / "raw.txt").resolve())
    for candidate in library_candidates:
        try:
            if library_root in candidate.parents and candidate.suffix.lower() == ".txt" and book_text.exists(candidate):
                return candidate
        except OSError:
            continue

    # thread.txt 파일은 raw/ 에서 찾는다
    if name.endswith('.thread.txt'):
        raw_path = (RAW_DIR / name).resolve()
        if RAW_DIR.resolve() in raw_path.parents and raw_path.exists():
            return raw_path
        return None

    # file_id 형태 (확장자 없음): .thread.txt 먼저 시도
    thread_path = (RAW_DIR / f'{name}.thread.txt').resolve()
    if RAW_DIR.resolve() in thread_path.parents and thread_path.exists():
        return thread_path

    path = (RAW_DIR / name).resolve()
    output_root = RAW_DIR.resolve()
    if output_root not in path.parents or path.suffix.lower() != ".txt" or not path.exists():
        return None
    return path


def _resolve_author_title(front: dict, header: str, path: Path) -> tuple[str, str]:
    author = front.get("author") or parse_field_from_header(header, ("작가", "author", "writer", "w."))
    title = front.get("title") or parse_field_from_header(header, ("제목", "title"))
    if not author:
        m = re.match(r"^\[([^\]]+)\]", path.stem)
        author = m.group(1).strip() if m else "Unknown"
    if not title:
        title = path.stem
    return author, title


def _resolve_header_tags(front: dict, header: str) -> tuple[tuple, tuple]:
    tags = tuple(normalize_tag(tag) for tag in (front.get("tags") or []) if normalize_tag(tag))
    candidate_tags = tuple(normalize_tag(tag) for tag in (front.get("candidate_tags") or []) if normalize_tag(tag))
    if not tags:
        tags = parse_tags_from_header(header)
    return tags, candidate_tags


def _resolve_thread_identity_fields(path: Path, front: dict, header: str, author: str) -> tuple[str, str, str]:
    """Returns (author, author_avatar, display_name). `author` may come back
    cleaned via clean_thread_display_name() -- only for a .thread.txt path;
    author_avatar/display_name stay empty for a non-thread path."""
    author_avatar = front.get("author_avatar") or ""
    display_name = ""
    if str(path).endswith(".thread.txt"):
        if not author_avatar:
            author_avatar = parse_field_from_header(header, ("author_avatar", "아바타")) or ""
        from core.thread_format import clean_thread_display_name
        display_name = clean_thread_display_name(
            front.get("display_name")
            or parse_field_from_header(header, ("display_name", "display name", "표시이름"))
            or ""
        )
        author = clean_thread_display_name(author)
    return author, author_avatar, display_name


def _resolve_fandom_pairing(front: dict) -> tuple[str, list]:
    fandom = front.get("fandom") or ""
    if isinstance(fandom, list):
        fandom = fandom[0] if fandom else ""
    raw_pairing = front.get("pairing") or []
    if isinstance(raw_pairing, str):
        s = raw_pairing.strip()
        if s.startswith('['):
            try:
                raw_pairing = json.loads(s)
            except Exception:
                raw_pairing = [p.strip().strip('"\'') for p in s.strip('[]').split(',') if p.strip()]
        else:
            raw_pairing = [p.strip().strip('"\'') for p in s.split(',') if p.strip()]
    pairing = [str(p).strip().strip('"\'') for p in raw_pairing if str(p).strip()]
    return fandom, pairing


def _apply_thread_result_fields(result: dict, path: Path) -> None:
    result["source_type"] = "twitter_thread"
    result["content_type"] = "thread"
    result["contentKind"] = "thread"
    if path.parent.resolve() == RAW_DIR.resolve():
        result["imageBase"] = "raw"


def _resolve_series_fields(result: dict, front: dict, title: str) -> None:
    """series_id/series_name from YAML front matter as-is; series_title is
    the clean display title (pairing suffix stripped from the episode
    title); subtitle prefers the YAML value (series suffix like 外), falling
    back to whatever the title/subtitle coupling split produced."""
    result["series_id"] = str(front.get("series_id") or "").strip()
    yaml_series_name = str(front.get("series_name") or "").strip()
    yaml_subtitle = str(front.get("subtitle") or "").strip()
    result["series_name"] = yaml_series_name
    result["subtitle"] = yaml_subtitle
    try:
        from core.title_split import split_title_subtitle
        from core.library_index import _get_subtitle_registry
        _series_title, _coupling_sub = split_title_subtitle(title, _get_subtitle_registry())
    except Exception:
        _series_title, _coupling_sub = title, ""
    result["series_title"] = _series_title
    if not yaml_subtitle and _coupling_sub:
        result["subtitle"] = _coupling_sub


def parse_book_header(path):
    stat = book_text.stat(path)
    header = book_text.read_doc(path).header
    front = parse_front_matter_metadata(header)
    author, title = _resolve_author_title(front, header, path)
    tags, candidate_tags = _resolve_header_tags(front, header)
    author, author_avatar, display_name = _resolve_thread_identity_fields(path, front, header, author)
    fandom, pairing = _resolve_fandom_pairing(front)
    is_thread = str(path).endswith('.thread.txt')
    result = {
        "id": path.name,
        "fileName": path.name,
        "author": author,
        "title": title,
        "adult": str(front.get("adult", "false")).strip().lower() not in ("false", "0", "", "no", "none"),
        "tags": list(tags),
        "candidateTags": list(candidate_tags),
        "fandom": fandom,
        "pairing": list(pairing),
        "authorAvatar": author_avatar,
        "displayName": display_name,
        "cover": front.get("cover") or "",
        "modified": int(stat.st_mtime),
        "modifiedNs": int(stat.st_mtime_ns),
        "size": int(stat.st_size),
    }
    if is_thread:
        _apply_thread_result_fields(result, path)
    _resolve_series_fields(result, front, title)
    result.update(translation_provenance.reader_fields(front))
    return result


_POSTYPE_SPLIT_TITLE_RE = re.compile(
    r"^\s*(?:\d+(?:[^\d\s.]{1,3})?\.\s*)?(.+?)\s*\((\d+)\s*/\s*(\d+)\)\s*$"
)


def _is_postype_text(text: str, header: str) -> bool:
    front = parse_front_matter_metadata(header)
    source = front.get("source") if isinstance(front.get("source"), dict) else {}
    fields = [
        front.get("source_type"),
        front.get("source_url"),
        front.get("url"),
        source.get("platform") if isinstance(source, dict) else "",
        source.get("url") if isinstance(source, dict) else "",
        parse_field_from_header(header, ("출처", "source_type", "source")),
        parse_field_from_header(header, ("링크", "link", "url", "source_url")),
    ]
    haystack = "\n".join(str(x or "") for x in fields)
    if not haystack.strip():
        haystack = str(text or "")[:2000]
    return is_postype_platform(haystack)


def _postype_collapsed_split_chapter(parts: list[str], header_tags: tuple, adult: bool = False) -> WebChapter | None:
    """Collapse archive-size Postype splits like Title (1/4) back into one article.

    `adult` is the file's stored Postype verdict (core.adult_policy); the body
    is never scored here."""
    section_parts = parts[1:]
    if len(section_parts) <= 1:
        return None

    parsed = []
    for part in section_parts:
        lines = part.splitlines()
        if not lines:
            return None
        heading = lines[0].strip()
        match = _POSTYPE_SPLIT_TITLE_RE.match(heading)
        if not match:
            return None
        title, seq, total = match.group(1).strip(), int(match.group(2)), int(match.group(3))
        body = "\n".join(lines[1:]).strip()
        parsed.append((title, seq, total, body))

    titles = {title.casefold() for title, _, _, _ in parsed}
    totals = {total for _, _, total, _ in parsed}
    seqs = sorted(seq for _, seq, _, _ in parsed)
    if len(titles) != 1 or totals != {len(parsed)} or seqs != list(range(1, len(parsed) + 1)):
        return None

    title = parsed[0][0]
    body = normalize_reader_body("\n\n".join(body for _, _, _, body in parsed if body).strip())
    tags = tuple(dict.fromkeys(header_tags + parse_inline_tags(body)))
    return WebChapter(0, title, body, tags, adult)


_TWEET_DIVIDER = thread_edit.BETWEEN_POSTS

_AUTHOR_HANDLE_RE = re.compile(r'^author_handle:\s*"?([^"\n]+)"?', re.MULTILINE)
_AUTHOR_RE        = re.compile(r'^author:\s*"?([^"\n]+)"?', re.MULTILINE)


def _thread_author_handle(path: Path) -> str:
    """Return the stable machine-id (Twitter handle) from a .thread.txt file."""
    try:
        head = path.read_text(encoding='utf-8', errors='replace')[:400]
        m = _AUTHOR_HANDLE_RE.search(head) or _AUTHOR_RE.search(head)
        if m:
            return m.group(1).strip()
    except Exception:
        pass
    return path.stem.replace('.thread', '')


_SNOWFLAKE_RE = re.compile(r'^\d{15,}$')

def _is_snowflake(tid: str) -> bool:
    return bool(tid and _SNOWFLAKE_RE.match(tid))

def _sort_tweet_chapters_by_id(chapters: 'list[WebChapter]') -> 'list[WebChapter]':
    """Sort tweet chapters by snowflake tweet_id if the majority have valid IDs."""
    valid = [ch for ch in chapters if _is_snowflake(ch.tweet_id)]
    if len(valid) < len(chapters) * 0.5:
        return chapters
    return sorted(chapters, key=lambda ch: int(ch.tweet_id) if _is_snowflake(ch.tweet_id) else float('inf'))

_ROOT_TWEET_ID_RE = re.compile(r'root_tweet_id:\s*"?(\d+)"?')

def _root_tweet_id_from_file(path: Path) -> int:
    """Read root_tweet_id from YAML header for chronological file sorting."""
    try:
        head = read_text_safely(path)[:600]
        m = _ROOT_TWEET_ID_RE.search(head)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return 0


_TWEET_IDS_LINE_RE = re.compile(r'^tweet_ids:\s*\[(.*?)\]', re.MULTILINE)


def _file_tweet_ids(path: Path) -> 'set[str]':
    """Read the tweet_ids front-matter list without parsing tweet bodies.

    Reads the full file, not a fixed slice -- tweet_ids is a single,
    unboundedly-growing line (one entry per crawled tweet, see
    core/raw_metadata.py's _HEAVY_TRAILING_FIELDS) so a character cap would
    silently cut it off before the closing ']' on any long-running thread.
    """
    try:
        text = read_text_safely(path)
        m = _TWEET_IDS_LINE_RE.search(text)
        if not m:
            return set()
        return {tid.strip() for tid in m.group(1).split(',') if tid.strip()}
    except Exception:
        return set()


def _group_overlapping_thread_files(paths: 'list[Path]') -> 'list[list[Path]]':
    """Group thread files whose tweet_ids overlap into one reading unit.

    A later crawl of the same author can re-capture part of a thread already
    saved by an earlier crawl -- two files, overlapping tweet_ids. Without
    grouping, parse_thread_collection() used to turn each file into its own
    chapter and the reader showed the overlapping tweets twice.

    Union-find (not a single greedy pass) because overlap can be transitive:
    file A overlaps B, B overlaps C, but A and C may share no tweet_id
    directly -- all three must still end up in one group.

    `paths` is assumed pre-sorted ascending by root_tweet_id; group order in
    the result preserves that (each group appears at the position of its
    earliest-occurring file) so callers don't need to re-sort chapters.
    """
    id_sets = [_file_tweet_ids(p) for p in paths]
    n = len(paths)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        if not id_sets[i]:
            continue
        for j in range(i + 1, n):
            if id_sets[i] & id_sets[j]:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj

    ordered_roots: list[int] = []
    members: dict[int, list[Path]] = {}
    for i, path in enumerate(paths):
        root = find(i)
        if root not in members:
            members[root] = []
            ordered_roots.append(root)
        members[root].append(path)
    return [members[r] for r in ordered_roots]


@dataclass
class ThreadGroup:
    """One reading unit: a cluster of .thread.txt files sharing overlapping
    tweet_ids (see _group_overlapping_thread_files). root_id is the earliest
    member's root_tweet_id -- stable across re-crawls, since a later crawl
    only adds files, never changes which one was posted first -- and is what
    makes threads:{handle}:{root_id} a per-THREAD book_id instead of the old
    per-AUTHOR threads:{handle} id that aggregated every thread together."""
    handle: str
    root_id: str
    paths: 'list[Path]'  # ascending root_tweet_id order


def thread_book_id(handle: str, root_id: str) -> str:
    return f'threads:{handle}:{root_id}'


def parse_thread_book_id(book_id: str) -> 'tuple[str, str] | None':
    """Split a threads:{handle}:{root_id} id into (handle, root_id).

    Returns None for anything that isn't the per-thread scheme -- including
    the retired bare threads:{handle} aggregate id, which no longer resolves
    to a single book now that each thread is its own entry."""
    if not book_id.startswith('threads:'):
        return None
    rest = book_id[len('threads:'):]
    handle, sep, root_id = rest.partition(':')
    if not sep or not handle or not root_id:
        return None
    return handle, root_id


def list_thread_groups(raw_paths: 'list[Path] | None' = None) -> 'list[ThreadGroup]':
    """Single source of truth for "what are the distinct threads on disk".

    Previously api/library_cache.py and core/library_search.py each grouped
    raw/*.thread.txt by author handle independently (two copies of the same
    loop) and could silently disagree about what a "thread" is. Both now
    call this instead.
    """
    if raw_paths is None:
        raw_paths = list(RAW_DIR.glob('*.thread.txt'))
    by_handle: dict[str, list[Path]] = {}
    for p in raw_paths:
        if not p.name.endswith('.thread.txt'):
            continue
        by_handle.setdefault(_thread_author_handle(p), []).append(p)
    groups: list[ThreadGroup] = []
    for handle, paths in by_handle.items():
        matched = sorted(paths, key=_root_tweet_id_from_file)
        for group in _group_overlapping_thread_files(matched):
            root_id = str(_root_tweet_id_from_file(group[0]))
            groups.append(ThreadGroup(handle=handle, root_id=root_id, paths=group))
    return groups


def find_thread_group(handle: str, root_id: str) -> 'ThreadGroup | None':
    for group in list_thread_groups():
        if group.handle == handle and group.root_id == root_id:
            return group
    return None


def resolve_thread_group(book_id: str) -> 'ThreadGroup | None':
    """parse_thread_book_id() + find_thread_group() in one call -- the same
    two-line pattern api_annotations()/reader_book()/_trash_thread() each
    already had their own copy of, now with a fourth caller (tweet delete)
    about to join them."""
    parsed = parse_thread_book_id(book_id)
    return find_thread_group(*parsed) if parsed else None


def parse_single_thread(group: 'ThreadGroup') -> 'WebChapter | None':
    """Parse one thread cluster into its single merged, deduped WebChapter.

    Replaces the retired parse_thread_collection(handle), which aggregated
    every thread by an author into one book with one chapter per thread --
    each thread is now its own book with exactly one chapter (itself)."""
    return _merge_thread_group_to_chapter(group.paths, 0)


def thread_header_for_group(group: 'ThreadGroup', chapter: 'WebChapter | None' = None) -> dict:
    """Book-metadata dict for ONE thread.

    Replaces the retired thread_collection_header(handle), which built one
    book covering every thread by an author -- title now comes from the
    thread's own front matter (via the merged chapter, already the single
    source of truth for title fallback order) instead of a generic
    "{author} 썰타래" collection label, since each book is one real story now.
    """
    from core.thread_format import clean_thread_display_name

    matched = group.paths
    newest = matched[-1]
    head = read_text_safely(newest)
    front = parse_front_matter_metadata(head)
    display_name = clean_thread_display_name(
        front.get('display_name')
        or parse_field_from_header(head, ('표시이름', 'display name', 'display_name'))
        or group.handle
    )
    author_avatar = front.get('author_avatar') or parse_field_from_header(head, ('author_avatar',)) or ''
    modified = max(int(p.stat().st_mtime) for p in matched)
    if chapter is None:
        chapter = parse_single_thread(group)
    title = (chapter.title if chapter else '') or group.handle
    book_id = thread_book_id(group.handle, group.root_id)
    # Same tweet_ids-union signal api/library_cache.py._get_thread_meta()
    # uses for its list-view tweetCount -- keeps list and detail views
    # agreeing on the same number instead of two independent counts.
    tweet_count = len(set().union(*(_file_tweet_ids(p) for p in matched))) or len(matched)
    from core.thread_tweet_stats import root_stats_from_text
    root_stats = root_stats_from_text(head, group.root_id)
    return {
        'id': book_id,
        'file_id': book_id,
        'fileName': book_id,
        'sourceUrl': f'https://x.com/{group.handle}/status/{group.root_id}',
        'author': display_name,
        'displayName': display_name,
        'authorHandle': group.handle,
        'title': title,
        'tweetCount': tweet_count,
        'tags': [],
        'adult': bool(chapter.adult) if chapter else False,
        'authorAvatar': author_avatar,
        'contentKind': 'thread',
        'source_type': 'twitter_thread',
        'content_type': 'thread',
        'modified': modified,
        'views': root_stats.get('view', 0),
        'likeCount': root_stats.get('like', 0),
    }


def _merge_thread_to_chapter(path: Path, index: int) -> 'WebChapter | None':
    """Parse a single .thread.txt file and merge all its tweets into one WebChapter.

    Thin single-file wrapper kept for parse_book() (viewing one thread file
    directly) -- a group of one behaves identically to the old per-file logic.
    """
    return _merge_thread_group_to_chapter([path], index)


def _collect_thread_chapters_by_tweet_id(paths: 'list[Path]') -> 'tuple[dict[str, WebChapter], list[str], str, str]':
    """Parse+dedup tweet chapters across a thread group's files.

    Extracted out of _merge_thread_group_to_chapter() so
    ordered_tweet_ids_for_group() can share the exact same dedup logic --
    two independent copies of "how do we dedup a thread group's tweets" is
    the same bug class this codebase has hit before (see list_thread_groups()
    docstring), and tweet-delete resolving a *different* order than the
    reader displays would silently delete the wrong tweet.

    Returns (by_tweet_id, order, thread_title, date). `paths` must be
    pre-sorted ascending by root_tweet_id (a lone file is just a group of
    one). For a tweet_id present in more than one file, the LATER file's
    copy wins -- it's the fresher re-crawl.
    """
    by_tweet_id: dict[str, WebChapter] = {}
    order: list[str] = []
    thread_title = ''
    date = ''
    for path in paths:
        text = read_text_safely(path)
        tweet_chapters = _parse_thread_txt(text)
        if not tweet_chapters:
            continue
        header_text = book_doc.from_text(text).header
        front = parse_front_matter_metadata(header_text)
        if not thread_title:
            thread_title = (
                front.get('title')
                or parse_field_from_header(header_text, ('title', '제목'))
                or path.stem
            )
        if not date:
            date = front.get('date') or parse_field_from_header(header_text, ('날짜', 'date')) or ''
        for ch in tweet_chapters:
            if ch.tweet_id not in by_tweet_id:
                order.append(ch.tweet_id)
            by_tweet_id[ch.tweet_id] = ch  # later file in paths wins on a duplicate tweet_id
    return by_tweet_id, order, thread_title, date


def ordered_tweet_ids_for_group(paths: 'list[Path]') -> 'list[str]':
    """The exact tweet_id order/subset _merge_thread_group_to_chapter() ends
    up displaying (post-dedup, post-snowflake-sort, post-empty-body-filter)
    -- this is what a frontend tweetIdx position actually refers to, so
    tweet-delete resolves tweetIdx -> tweet_id through this instead of
    recomputing order independently."""
    by_tweet_id, order, _, _ = _collect_thread_chapters_by_tweet_id(paths)
    if not by_tweet_id:
        return []
    tweet_chapters = _sort_tweet_chapters_by_id([by_tweet_id[tid] for tid in order])
    return [ch.tweet_id for ch in tweet_chapters if ch.body]


def _merge_thread_group_to_chapter(paths: 'list[Path]', index: int) -> 'WebChapter | None':
    """Parse 1+ .thread.txt files sharing overlapping tweet_ids and merge into
    ONE WebChapter, deduped by tweet_id.

    `paths` must be pre-sorted ascending by root_tweet_id (a lone file is
    just a group of one). For a tweet_id present in more than one file, the
    LATER file's copy wins -- it's the fresher re-crawl.
    """
    by_tweet_id, order, thread_title, date = _collect_thread_chapters_by_tweet_id(paths)

    if not by_tweet_id:
        return None

    tweet_chapters = _sort_tweet_chapters_by_id([by_tweet_id[tid] for tid in order])
    bodies = [ch for ch in tweet_chapters if ch.body]
    # First tweet's date/tweet_id are already carried by WebChapter.date/
    # .tweet_id (there's no divider before tweet 0 to attach an inline marker
    # to) -- only later tweets need markers so this info survives the merge
    # instead of being silently dropped. tweet_id marker is the eventual
    # stable replacement key for bookmarks/highlights/notes (currently keyed
    # by tweetIdx, a positional index that shifts on tweet delete -- see
    # DEVLOG [UX] tweetIdx-is-positional-not-stable P1). Frontend parsing of
    # this marker is a separate, not-yet-done step.
    def joined(text_of) -> str:
        parts = []
        for i, ch in enumerate(bodies):
            marker = ''
            if i:
                marker = f'[tweet_id: {ch.tweet_id}]\n' if ch.tweet_id else ''
                if ch.date:
                    marker += f'[tweet_date: {ch.date}]\n'
            parts.append(f'{marker}{text_of(ch)}')
        return _TWEET_DIVIDER.join(parts)

    merged_body = joined(lambda ch: ch.body)
    original = joined(lambda ch: ch.original or ch.body) if any(ch.original for ch in bodies) else ''
    adult = any(ch.adult for ch in tweet_chapters)
    tags = tweet_chapters[0].tags if tweet_chapters else ()
    first_tweet_id = bodies[0].tweet_id if bodies else ''
    return WebChapter(index, thread_title, merged_body, tags, adult, date=date, tweet_id=first_tweet_id, original=original)


def parse_book(path):
    if str(path).endswith('.thread.txt'):
        ch = _merge_thread_to_chapter(path, 0)
        return [ch] if ch else []
    doc = book_text.read_doc(path)
    text = book_doc.to_text(doc)
    sections = [chapter.section.strip() for chapter in doc.chapters]
    header = doc.header.strip()
    parts = [header, *sections]
    header_tags = parse_tags_from_header(header)
    # The verdict the Library UI shows comes from here (book_metadata rolls
    # chapter.adult up into metadata.json/index.json). Postype: the stored
    # platform verdict only; other platforms keep the per-chapter heuristic.
    postype = _is_postype_text(text, header)
    stored_adult = front_matter_adult(header)
    if sections and postype:
        collapsed = _postype_collapsed_split_chapter(parts, header_tags, adult=bool(stored_adult))
        if collapsed:
            return [collapsed]
    if not sections:
        body = normalize_reader_body(text.strip())
        title = path.stem
        adult = resolve_chapter_adult(stored=stored_adult)
        return [WebChapter(0, title, body, header_tags, adult)]

    chapters = []
    for part in sections:
        lines = part.splitlines()
        title_line = lines[0].strip()
        m = re.match(r"^\d+(?:[^\d\s.]{1,3})?\.\s*(.+)$", title_line)
        if m:
            title = m.group(1).strip()
            body_lines = lines[1:]
        elif len(title_line) <= 80:
            title = title_line
            body_lines = lines[1:]
        else:
            # too long for a chapter heading (a sentence or paragraph): a placeholder title, and the line stays in the
            # body. Mirrors the length guard core/general_web_parser.py uses.
            title = f"{path.stem} {len(chapters) + 1}"
            body_lines = lines
        body = normalize_reader_body("\n".join(body_lines).strip() or part)
        chapter_tags = tuple(dict.fromkeys(header_tags + parse_inline_tags(body)))
        adult = resolve_chapter_adult(stored=stored_adult)
        chapters.append(WebChapter(len(chapters), title, body, chapter_tags, adult))
    return chapters


def _chapter_body_from_output(path: Path, index: int) -> str:
    chapters = parse_book(path)
    if 0 <= index < len(chapters):
        return chapters[index].body
    return ""


def _inline_text(inlines) -> str:
    parts = []
    for node in inlines or []:
        if isinstance(node, str):
            parts.append(node)
        elif isinstance(node, dict):
            parts.append(str(node.get("text") or node.get("url") or ""))
    return "".join(parts)


def _blocks_plain_text(blocks) -> str:
    lines = []
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind in ("para", "bubble"):
            lines.append(_inline_text(block.get("inlines")))
        elif kind in ("yt", "yt-card"):
            lines.append(str(block.get("url") or ""))
        elif kind == "image":
            lines.append(f"[image: {block.get('url') or ''}]")
        elif kind == "gap":
            lines.append("")
        elif kind == "hr":
            lines.append("---")
    return "\n\n".join(line for line in lines if line is not None).strip()


def _member_chapter_count(file_id: str) -> int:
    """Lightweight chapter count for one series member -- same preference
    order load_book_detail() already uses for the requested book itself
    (metadata.json's stored chapters list, else parse_book() on the file)."""
    member_path = safe_book_path(file_id)
    if not member_path:
        return 0
    chapters = (book_meta_store.read(member_path.parent.name) or {}).get("chapters")
    if isinstance(chapters, list) and chapters:
        return len(chapters)
    try:
        return len(parse_book(member_path))
    except Exception:
        return 0


def _series_membership_payload(book_id: str) -> dict | None:
    """Resolve `book_id`'s core.series_registry membership (if any) into a
    frontend-friendly payload: {id, title, members: [{file_id,
    chapter_count, published_at}, ...]}, ordered the same as the registry's
    own sources list (published_at ascending). devlogs/TODO.md "retire
    physical series merging" sub-item ② -- this is the API surface that TODO
    found missing entirely (no caller of series_registry existed for the
    frontend before this).

    Skips a source whose file_id no longer resolves to a real library entry
    -- confirmed real case (2026-08-27): a registry entry can go stale when
    its members later get physically absorbed into ONE of themselves via
    the OLD consolidated.flag merge system (moved to dirty/, never removed
    from the registry's own sources list). Without this filter, a stale
    member surfaced as a phantom "N화" placeholder with 0 views/chapters --
    confirmed via a real 12-source registry entry where 11 of 12 were
    already merged into the 12th's own consolidated.flag canonical. Also
    filtered through core.file_state.filter_browsable_sources() (2026-08-28)
    -- the shared check, in addition to the safe_book_path() liveness check
    above (kept as-is: a file removed via core.trash_ops has no file_state
    record at all and still needs this check to be excluded)."""
    if not book_id:
        return None
    from core.series_registry import find_series_for_file, MIN_SERIES_SOURCES
    from core.file_state import filter_browsable_sources

    series = find_series_for_file(book_id)
    if not series:
        return None

    sources = filter_browsable_sources(series.get("sources") or [], is_live=safe_book_path)
    members = []
    for source in sources:
        member_id = source.get("file_id")
        members.append({
            "file_id": member_id,
            "chapter_count": _member_chapter_count(member_id),
            "published_at": source.get("published_at") or "",
        })
    if len(members) < MIN_SERIES_SOURCES:
        return None  # a "series" of 1 registered member isn't a series worth surfacing

    return {"id": series.get("id"), "title": series.get("title") or "", "members": members}


def _reparsed_chapters(path: Path) -> list[dict]:
    """Re-parse chapters fresh from raw text -- the fallback shape used
    whenever no usable metadata.json chapter data exists (missing file,
    unreadable file, or a stored chapters list that produced nothing)."""
    return [asdict(chapter) for chapter in parse_book(path)]


def _book_detail_result(meta: dict, chapters: list, series_payload: dict | None) -> dict:
    """Shared {"book", "chapters", "series"} envelope -- every
    load_book_detail() return point builds exactly this shape. A new
    top-level field only needs adding here once instead of at each return
    point separately (see devlogs/DEVLOG-2026-08.md, 2026-08-25 session --
    a new field added to 3 of the 4 return points, the 4th missed, is the
    exact bug class this helper closes off)."""
    return {"book": meta, "chapters": chapters, "series": series_payload}


def _first(*values):
    """First truthy value among `values`; if none are truthy, the LAST
    value verbatim (not a fixed default) -- mirrors Python's own chained
    `a or b or c` semantics exactly, just without each `or` counting as a
    separate branch for cyclomatic-complexity purposes. Used below to
    collapse 20 near-identical `book_meta.get(x) or meta.get(y) or z`
    lines into ordinary function calls."""
    result = None
    for v in values:
        result = v
        if v:
            return v
    return result


def _apply_stored_book_metadata(meta: dict, book_meta: dict) -> None:
    """Overlay metadata.json's stored `book` block onto the header-parsed
    meta dict, preferring the stored value but falling back to the header
    parse for any field metadata.json doesn't carry. Mutates meta in place.

    Several fields read a DIFFERENT key name from each source (metadata.json's
    on-disk snake_case vs. the reader API's own camelCase) -- author_avatar/
    authorAvatar, char_count/charCount, image_count/imageCount -- and
    content_type/contentKind both read the SAME book_meta key but diverge on
    their meta fallback key and default. Preserved exactly; see
    tests/test_apply_stored_book_metadata.py for each quirk pinned individually."""
    meta.update({
        "id": _first(book_meta.get("id"), meta.get("id")),
        "title": _first(book_meta.get("title"), meta.get("title")),
        "subtitle": _first(book_meta.get("subtitle"), meta.get("subtitle")),
        "author": _first(book_meta.get("author"), meta.get("author")),
        "author_handle": _first(book_meta.get("author_handle"), meta.get("author_handle"), ""),
        "author_url": _first(book_meta.get("author_url"), meta.get("author_url"), ""),
        "author_bio": _first(book_meta.get("author_bio"), meta.get("author_bio"), ""),
        "authorAvatar": _first(book_meta.get("author_avatar"), meta.get("authorAvatar"), ""),
        "cover": _first(book_meta.get("cover"), meta.get("cover"), ""),
        "source_type": _first(book_meta.get("source_type"), meta.get("source_type"), ""),
        "source_url": _first(book_meta.get("source_url"), meta.get("source_url"), ""),
        "series_id": _first(book_meta.get("series_id"), meta.get("series_id"), ""),
        "series_name": _first(book_meta.get("series_name"), meta.get("series_name"), ""),
        "fandom": _first(book_meta.get("fandom"), meta.get("fandom"), ""),
        "pairing": _first(book_meta.get("pairing"), meta.get("pairing"), []),
        "tags": _first(book_meta.get("tags"), meta.get("tags"), []),
        "content_type": _first(book_meta.get("content_type"), meta.get("content_type"), ""),
        "contentKind": _first(book_meta.get("content_type"), meta.get("contentKind"), "text"),
        "charCount": _first(book_meta.get("char_count"), meta.get("charCount"), 0),
        "imageCount": _first(book_meta.get("image_count"), meta.get("imageCount"), 0),
    })


def _resolve_stored_chapter_body(path: Path, idx: int, row: dict, blocks: list) -> str:
    body = row.get("body")
    if body is None:
        body = _blocks_plain_text(blocks) if blocks else ""
    if not body:
        body = _chapter_body_from_output(path, idx)
    return body or ""


def _blocks_from_output(path: Path) -> dict[int, list]:
    """Chapter blocks computed from output.txt (core.book_metadata.chapter_blocks_for). metadata.json no longer stores them;
    an entry written before that still has them and never reaches this."""
    from core.book_metadata import chapter_blocks_for

    try:
        return chapter_blocks_for(path, parse_book(path))
    except (OSError, ValueError) as exc:
        print(f"[reader] could not compute the blocks of {path.parent.name}: {exc}")
        return {}


def _stored_chapters_to_reader_format(path: Path, stored_chapters: list, tags: tuple) -> list[dict]:
    chapters_out = []
    computed: dict[int, list] | None = None
    for idx, row in enumerate(stored_chapters or []):
        if not isinstance(row, dict):
            continue
        raw_blocks = row.get("blocks")
        if isinstance(raw_blocks, list):
            blocks: list = raw_blocks
        else:
            if computed is None:
                computed = _blocks_from_output(path)
            blocks = computed.get(int(row.get("order") or idx + 1), [])
        chapters_out.append({
            "index": idx,
            "title": row.get("title") or f"chapter {idx + 1}",
            "body": _resolve_stored_chapter_body(path, idx, row, blocks),
            "tags": tags,
            "adult": bool(row.get("adult")),
            "date": row.get("published_at") or "",
            "tweet_id": "",
            "blocks": blocks,
        })
    return chapters_out


def load_book_detail(path: Path, book_id: str | None = None) -> dict:
    """Return reader API payload, preferring library metadata blocks when present.

    `book_id` is the caller's own already-resolved id (the /api/book route's
    query param) -- used only for the series_registry lookup below, since
    `meta["id"]` (from parse_book_header()) is the raw filename ("output.txt"),
    not the library folder name/file_id, unless metadata.json overrides it.
    Falls back to the parent folder name when not given, matching list_books()'s
    convention, so the 2 existing test callers that omit it keep working."""
    resolved_book_id = book_id or path.parent.name
    series_payload = _series_membership_payload(resolved_book_id)
    meta = parse_book_header(path)
    stored = book_meta_store.read(path.parent.name)
    if stored is None:
        return _book_detail_result(meta, _reparsed_chapters(path), series_payload)

    book_meta = stored.get("book") if isinstance(stored.get("book"), dict) else {}
    if book_meta:
        _apply_stored_book_metadata(meta, book_meta)

    chapters_out = _stored_chapters_to_reader_format(path, stored.get("chapters") or [], tuple(meta.get("tags") or ()))

    if chapters_out:
        meta["chapterCount"] = len(chapters_out)
        meta["adult"] = bool(meta.get("adult") or any(ch.get("adult") for ch in chapters_out))
        return _book_detail_result(meta, chapters_out, series_payload)

    return _book_detail_result(meta, _reparsed_chapters(path), series_payload)


def list_books():
    ensure_dirs()
    books = []
    paths = []
    if LIBRARY_DIR.exists():
        has_text = book_text.library_ids()
        for root in sorted((p for p in LIBRARY_DIR.iterdir() if p.is_dir()), key=lambda p: p.name.casefold()):
            path = root / "output.txt"
            if root.name not in has_text:
                path = root / "raw.txt"
            if path.exists() or root.name in has_text:
                paths.append(path)
    paths.extend(sorted(RAW_DIR.glob("*.txt"), key=lambda p: p.name.casefold()))
    for path in paths:
        try:
            meta = parse_book_header(path)
            chapters = parse_book(path)
            if path.parent.parent.resolve() == LIBRARY_DIR.resolve():
                meta["id"] = path.parent.name
                meta["fileName"] = path.name
                meta["path"] = str(path)
            meta["chapterCount"] = len(chapters)
            meta["adult"] = bool(meta.get("adult") or any(ch.adult for ch in chapters))
            books.append(meta)
        except Exception:
            continue
    return books


def load_state():
    default = {
        "readChapters": {},
        "annotations": {},
        "current": None,
        "recentReads": [],
        # Reader/library UI settings (theme, font, pageMode, etc.) -- one
        # opaque blob the frontend owns the shape of (design/hooks/useTweaks.ts),
        # not individual top-level fields here. The old top-level "fontScale"/
        # "theme" defaults were never actually written by any caller (the
        # frontend never read or sent them -- see DEVLOG [Reader Settings P0]),
        # so there's no legacy data to migrate.
        "tweaks": {},
    }
    if not STATE_FILE.exists():
        return default
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return default
    if isinstance(data, dict):
        default.update(data)
    if not isinstance(default.get("readChapters"), dict):
        default["readChapters"] = {}
    if not isinstance(default.get("annotations"), dict):
        default["annotations"] = {}
    if not isinstance(default.get("recentReads"), list):
        default["recentReads"] = []
    if not isinstance(default.get("tweaks"), dict):
        default["tweaks"] = {}
    if isinstance(default.get("current"), dict):
        cur = default["current"]
        if "book_id" not in cur and cur.get("id"):
            cur["book_id"] = cur.get("id")
        if "chapter" not in cur and "chapterIndex" in cur:
            cur["chapter"] = cur.get("chapterIndex")
    return default


def save_state(data):
    current = load_state()
    if isinstance(data, dict):
        current.update(data)
    from core.library_store import write_text_atomic
    write_text_atomic(STATE_FILE, json.dumps(current, ensure_ascii=False, indent=2))
    return current


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


class MobileReaderHandler(BaseHTTPRequestHandler):
    server_version = "TextArchiveMobileReader/1.0"

    def log_message(self, fmt, *args):
        return

    def send_bytes(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store" if content_type.startswith("application/json") else "public, max-age=60")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, status=200):
        self.send_bytes(status, json_bytes(data), "application/json; charset=utf-8")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path == "/api/books":
                self.send_json({"books": list_books()})
                return
            if path == "/api/book":
                book_id = (query.get("id") or [""])[0]
                book_path = safe_book_path(book_id)
                if not book_path:
                    self.send_json({"error": "book not found"}, status=404)
                    return
                self.send_json(load_book_detail(book_path, book_id=book_id))
                return
            if path == "/api/state":
                self.send_json(load_state())
                return
            self.serve_static(path)
        except Exception as exc:
            self.send_json({"error": str(exc)}, status=500)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/state":
            self.send_json({"error": "not found"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = self.rfile.read(length).decode("utf-8") if length else "{}"
            data = json.loads(payload)
            self.send_json(save_state(data))
        except Exception as exc:
            self.send_json({"error": str(exc)}, status=400)

    def serve_static(self, request_path):
        if request_path in ("", "/"):
            request_path = "/index.html"
        rel = request_path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        web_root = WEB_DIR.resolve()
        if web_root not in target.parents and target != web_root:
            self.send_json({"error": "not found"}, status=404)
            return
        if not target.exists() or target.is_dir():
            target = WEB_DIR / "index.html"
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix == ".webmanifest":
            content_type = "application/manifest+json; charset=utf-8"
        elif target.suffix in (".html", ".css", ".js"):
            content_type += "; charset=utf-8"
        self.send_bytes(200, target.read_bytes(), content_type)


def local_ip():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        try:
            sock.close()
        except Exception:
            pass


def parse_port(argv):
    if "--port" in argv:
        idx = argv.index("--port")
        if idx + 1 < len(argv):
            return int(argv[idx + 1])
    return DEFAULT_PORT


def main():
    port = parse_port(sys.argv[1:])
    server = ThreadingHTTPServer(("0.0.0.0", port), MobileReaderHandler)
    url = f"http://127.0.0.1:{port}/"
    lan_url = f"http://{local_ip()}:{port}/"
    print("모바일 웹 리더 실행 중")
    print(f"PC: {url}")
    print(f"모바일 같은 Wi-Fi: {lan_url}")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
