"""A <br> inside a paragraph starts a new paragraph block: the reader's paragraphs do not show newlines.

core.html_render marks each <br> with BR; this pass turns the marks into separate `para` blocks (two in a row = a
`gap`) and into plain newlines everywhere else (bubbles and quote headers keep their lines as text).
"""
from __future__ import annotations

from typing import Any

BR = ' '


def _text_of(node: Any) -> str:
    return node if isinstance(node, str) else str(node.get('text') or '')


def _lines(inlines: list) -> list[list]:
    lines: list[list] = [[]]
    for node in inlines:
        if not isinstance(node, str) and (not isinstance(node, dict) or 'url' in node):
            lines[-1].append(node)
            continue
        for n, part in enumerate(_text_of(node).split(BR)):
            if n:
                lines.append([])
            if part:
                lines[-1].append(part if isinstance(node, str) else {**node, 'text': part})
    return lines


def _newlines(inlines: list) -> list:
    out: list = []
    for node in inlines:
        if isinstance(node, str):
            out.append(node.replace(BR, '\n'))
        elif isinstance(node, dict) and 'text' in node:
            out.append({**node, 'text': str(node['text']).replace(BR, '\n')})
        else:
            out.append(node)
    return out


def _split_para(block: dict) -> list[dict]:
    result: list[dict] = []
    blank = False
    for line in _lines(block['inlines']):
        # Only the test strips: the saved line keeps its leading indent (non-breaking spaces).
        if not ''.join(_text_of(n) for n in line).strip():
            blank = True
            continue
        if blank and result:                       # a blank line between two lines of the same paragraph
            result.append({'type': 'gap'})
        blank = False
        result.append({**block, 'inlines': line})
    return result


def split_br_paragraphs(blocks: list) -> list:
    out: list = []
    for block in blocks:
        if block.get('type') == 'para' and any(BR in _text_of(n) for n in block.get('inlines') or []
                                               if isinstance(n, (str, dict))):
            out.extend(_split_para(block))
            continue
        block = dict(block)
        for key in ('inlines', 'header'):
            if isinstance(block.get(key), list):
                block[key] = _newlines(block[key])
        if isinstance(block.get('blocks'), list):
            block['blocks'] = split_br_paragraphs(block['blocks'])
        if isinstance(block.get('items'), list):
            block['items'] = [{**i, 'inlines': _newlines(i['inlines'])} if isinstance(i, dict) and 'inlines' in i else i
                              for i in block['items']]
        out.append(block)
    return out
