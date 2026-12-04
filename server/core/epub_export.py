"""
BookChive TXT → EPUB 3 변환기.

외부 라이브러리 의존성 없이 Python 표준 zipfile로 구현.
EPUB 3 + NCX(EPUB 2 호환) 구조를 생성한다.
"""

import re
import uuid
import zipfile
import html as _html
from io import BytesIO
from datetime import datetime, timezone
from pathlib import Path

from core.archive_format import split_on_divider
from core.link_card import parse_marker

# ─── EPUB 고정 조각 ──────────────────────────────────────────────────────────

_CONTAINER_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

_CSS = """\
body {
  font-family: 'Noto Serif KR', Georgia, serif;
  font-size: 1rem;
  line-height: 1.9;
  color: #1a1a1a;
  margin: 1.5em 1.8em;
}
h1 { font-size: 1.4em; font-weight: bold; margin: 1.5em 0 0.8em; }
h2 { font-size: 1.15em; font-weight: bold; margin: 1.2em 0 0.6em; }
p  { margin: 0 0 0.8em; text-indent: 1em; }
p.no-indent { text-indent: 0; }
.divider { border: none; border-top: 1px solid #ccc; margin: 1.5em 0; }
"""


# ─── TXT 파싱 ────────────────────────────────────────────────────────────────

def _parse_txt(txt_path: Path) -> dict:
    """
    output/ TXT 파일을 파싱해 dict 반환.
    {title, author, adult, tags, chapters: [{title, body}]}
    """
    text = txt_path.read_text(encoding='utf-8', errors='replace')

    # YAML frontmatter 추출
    meta = {'title': txt_path.stem, 'author': '', 'adult': False, 'tags': []}
    fm_match = re.match(r'^---\s*\n(.*?\n)---\s*\n', text, re.DOTALL)
    if fm_match:
        fm_text = fm_match.group(1)
        for line in fm_text.splitlines():
            m = re.match(r'^(\w+):\s*"?(.*?)"?\s*$', line)
            if m:
                k, v = m.group(1), m.group(2)
                if k == 'title':
                    meta['title'] = v
                elif k == 'author':
                    meta['author'] = v
                elif k == 'adult':
                    meta['adult'] = v.lower() == 'true'
        text = text[fm_match.end():]

    # 구분선 기준 분할 → 섹션 목록
    sections = split_on_divider(text)

    # 첫 섹션은 메타 헤더 (작가/제목/목차 등) — 본문 아님
    body_sections = sections[1:] if len(sections) > 1 else sections

    chapters: list[dict] = []
    for sec in body_sections:
        sec = sec.strip()
        if not sec:
            continue
        lines = sec.splitlines()
        # 첫 줄이 "N. 챕터제목" 패턴이면 제목으로 분리
        title_line = ''
        body_lines = lines
        if lines and re.match(r'^\d+[\.\)]\s+', lines[0]):
            title_line = re.sub(r'^\d+[\.\)]\s+', '', lines[0]).strip()
            body_lines = lines[1:]
        elif lines:
            title_line = lines[0].strip()
            body_lines = lines[1:]

        chapters.append({
            'title': title_line or f'챕터 {len(chapters)+1}',
            'body': '\n'.join(body_lines).strip(),
        })

    if not chapters:
        chapters = [{'title': str(meta['title']), 'body': text.strip()}]

    meta['chapters'] = chapters
    return meta


# ─── EPUB 조각 생성 ───────────────────────────────────────────────────────────

def _esc(s: str) -> str:
    return _html.escape(str(s or ''), quote=True)


def _chapter_xhtml(ch_title: str, body: str) -> str:
    """챕터 본문을 XHTML로 변환. 빈 줄 = 문단 경계."""
    paras = re.split(r'\n{2,}', body)
    p_tags = []
    for para in paras:
        para = para.strip()
        if not para:
            continue
        # 마크다운 bold/italic → HTML
        para = re.sub(r'\*\*\*(.*?)\*\*\*', r'<strong><em>\1</em></strong>', para)
        para = re.sub(r'\*\*(.*?)\*\*', r'<strong>\1</strong>', para)
        para = re.sub(r'\*(.*?)\*', r'<em>\1</em>', para)
        # 삽화 마커 제거 (이미지 없이 텍스트만)
        para = re.sub(r'\[(?:image|삽화): https?://[^\]]+\]', '[image]', para)
        # a link card reads as its title and address
        card = parse_marker(para)
        if card:
            para = f"{card['title']}\n{card['url']}"
        # 줄바꿈을 <br/>로
        inner = '<br/>'.join(_esc(line) for line in para.splitlines())
        p_tags.append(f'  <p>{inner}</p>')

    body_html = '\n'.join(p_tags) if p_tags else '  <p></p>'
    return f"""\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ko">
<head>
  <meta charset="UTF-8"/>
  <title>{_esc(ch_title)}</title>
  <link rel="stylesheet" type="text/css" href="../style.css"/>
</head>
<body>
  <h2>{_esc(ch_title)}</h2>
{body_html}
</body>
</html>"""


def _content_opf(book_id: str, meta: dict, chapter_ids: list[str]) -> str:
    title = _esc(meta['title'])
    author = _esc(meta['author'] or 'Unknown')
    items = '\n    '.join(
        f'<item id="{cid}" href="chapters/{cid}.xhtml" media-type="application/xhtml+xml"/>'
        for cid in chapter_ids
    )
    spine = '\n    '.join(
        f'<itemref idref="{cid}"/>'
        for cid in chapter_ids
    )
    return f"""\
<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="uid">{book_id}</dc:identifier>
    <dc:title>{title}</dc:title>
    <dc:creator>{author}</dc:creator>
    <dc:language>ko</dc:language>
    <meta property="dcterms:modified">{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="css" href="style.css" media-type="text/css"/>
    {items}
  </manifest>
  <spine toc="ncx">
    {spine}
  </spine>
</package>"""


def _nav_xhtml(meta: dict, chapters: list[dict], chapter_ids: list[str]) -> str:
    title = _esc(meta['title'])
    items = '\n      '.join(
        f'<li><a href="chapters/{cid}.xhtml">{_esc(ch["title"])}</a></li>'
        for cid, ch in zip(chapter_ids, chapters)
    )
    return f"""\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="ko">
<head><meta charset="UTF-8"/><title>{title}</title></head>
<body>
  <nav epub:type="toc">
    <h1>목차</h1>
    <ol>
      {items}
    </ol>
  </nav>
</body>
</html>"""


def _toc_ncx(book_id: str, meta: dict, chapters: list[dict], chapter_ids: list[str]) -> str:
    title = _esc(meta['title'])
    nav_points = '\n  '.join(
        f'<navPoint id="{cid}" playOrder="{i+1}">'
        f'<navLabel><text>{_esc(ch["title"])}</text></navLabel>'
        f'<content src="chapters/{cid}.xhtml"/></navPoint>'
        for i, (cid, ch) in enumerate(zip(chapter_ids, chapters))
    )
    return f"""\
<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="{book_id}"/>
    <meta name="dtb:depth" content="1"/>
    <meta name="dtb:totalPageCount" content="0"/>
    <meta name="dtb:maxPageNumber" content="0"/>
  </head>
  <docTitle><text>{title}</text></docTitle>
  <navMap>
  {nav_points}
  </navMap>
</ncx>"""


# ─── 공개 API ─────────────────────────────────────────────────────────────────

def txt_to_epub(txt_path: Path) -> bytes:
    """
    TXT 파일을 EPUB 3 바이트로 변환해서 반환.
    외부 의존성 없이 zipfile만 사용.
    """
    txt_path = Path(txt_path)
    meta = _parse_txt(txt_path)
    chapters = meta['chapters']
    book_id = f'urn:uuid:{uuid.uuid4()}'
    chapter_ids = [f'ch_{i+1:03d}' for i in range(len(chapters))]

    buf = BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        # mimetype은 압축 없이, 반드시 첫 번째
        zf.writestr(zipfile.ZipInfo('mimetype'), 'application/epub+zip',
                    compress_type=zipfile.ZIP_STORED)
        zf.writestr('META-INF/container.xml', _CONTAINER_XML)
        zf.writestr('OEBPS/content.opf',
                    _content_opf(book_id, meta, chapter_ids))
        zf.writestr('OEBPS/nav.xhtml',
                    _nav_xhtml(meta, chapters, chapter_ids))
        zf.writestr('OEBPS/toc.ncx',
                    _toc_ncx(book_id, meta, chapters, chapter_ids))
        zf.writestr('OEBPS/style.css', _CSS)
        for cid, ch in zip(chapter_ids, chapters):
            zf.writestr(
                f'OEBPS/chapters/{cid}.xhtml',
                _chapter_xhtml(ch['title'], ch['body']),
            )

    return buf.getvalue()
