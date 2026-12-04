"""The control panel's look: Vercel's Geist design -- white surfaces, hairline borders, near-black text, flat buttons
with 5px corners, one solid (primary) button, status as a small coloured dot.

ttk has no rounded corners of its own, so buttons and cards are nine-slice images drawn here with Pillow.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

BG = '#fafafa'                 # window
SURFACE = '#ffffff'            # cards, buttons
BORDER = '#eaeaea'
BORDER_HOVER = '#c9c9c9'
TEXT = '#171717'
TEXT_2 = '#666666'
TEXT_3 = '#8f8f8f'
HOVER = '#f2f2f2'
PRESSED = '#ebebeb'
DOT_RUNNING, DOT_FAILING, DOT_STOPPED = '#45a557', '#f5a623', '#d4d4d4'
TAG_COLORS = {'panel': '#666666', 'app': '#0070f3', 'sync-watch': '#8e4ec6', 'deploy': '#a35200', 'error': '#da2f35'}

_SIZE, _RADIUS, _SCALE_UP = 16, 5, 4


def _rounded(master: tk.Misc, scale: float, fill: str, edge: str, outside: str) -> tk.PhotoImage:
    """A rounded box with a 1px edge, drawn large and shrunk so the corners are smooth."""
    from PIL import Image, ImageDraw, ImageTk

    size, radius, line = round(_SIZE * scale), round(_RADIUS * scale), max(1, round(scale))
    big = Image.new('RGB', (size * _SCALE_UP, size * _SCALE_UP), outside)
    ImageDraw.Draw(big).rounded_rectangle(
        (0, 0, size * _SCALE_UP - 1, size * _SCALE_UP - 1), radius=radius * _SCALE_UP, fill=fill, outline=edge,
        width=line * _SCALE_UP)
    return ImageTk.PhotoImage(big.resize((size, size), Image.LANCZOS), master=master)


def apply_theme(root: tk.Tk, ui: tuple[str, int]) -> None:
    """Style every ttk widget of the panel. Call once, before building it."""
    scale = root.winfo_fpixels('1i') / 96
    edge = round((_RADIUS + 1) * scale)
    style = ttk.Style(root)
    style.theme_use('clam')                      # the one built-in theme that takes every colour
    root.configure(bg=BG)
    images: list[tk.PhotoImage] = []

    def box(fill: str, line: str, outside: str) -> tk.PhotoImage:
        images.append(_rounded(root, scale, fill, line, outside))
        return images[-1]

    def element(name: str, normal: tk.PhotoImage, *states: tuple[str, tk.PhotoImage]) -> None:
        style.element_create(name, 'image', normal, *states, border=edge, sticky='nsew')

    style.configure('.', font=ui, background=SURFACE, foreground=TEXT)
    style.configure('Window.TFrame', background=BG)
    style.configure('Muted.TLabel', foreground=TEXT_3, font=(ui[0], ui[1] - 1))
    style.configure('Name.TLabel', font=(ui[0], ui[1], 'bold'))
    style.configure('Value.TLabel', foreground=TEXT_2)
    style.configure('Line.TFrame', background=BORDER)

    element('Card.box', box(SURFACE, BORDER, BG))
    style.layout('Card.TFrame', [('Card.box', {'sticky': 'nsew'})])
    style.configure('Card.TFrame', background=BG)

    # secondary (default) and primary buttons; both sit on a card or on the window
    for name, outside in (('TButton', SURFACE), ('Bar.TButton', BG), ('Primary.TButton', BG)):
        primary = name == 'Primary.TButton'
        face, line = (TEXT, TEXT) if primary else (SURFACE, BORDER)
        element(
            f'{name}.box', box(face, line, outside),
            ('disabled', box(HOVER, BORDER, outside)),
            ('pressed', box('#404040', '#404040', outside) if primary else box(PRESSED, BORDER_HOVER, outside)),
            ('active', box('#383838', '#383838', outside) if primary else box(HOVER, BORDER_HOVER, outside)),
        )
        style.layout(name, [(f'{name}.box', {'sticky': 'nsew', 'children': [
            ('Button.padding', {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nsew'})]})]})])
        style.configure(name, padding=(round(2 * scale), 0), anchor='center', background=outside,
                        foreground=SURFACE if primary else TEXT)
        style.map(name, foreground=[('disabled', TEXT_3)], background=[])

    # a thin bar with no arrows
    style.layout('Log.Vertical.TScrollbar', [('Vertical.Scrollbar.trough', {'sticky': 'ns', 'children': [
        ('Vertical.Scrollbar.thumb', {'expand': '1', 'sticky': 'nsew'})]})])
    style.configure('Log.Vertical.TScrollbar', troughcolor=SURFACE, background=BORDER, bordercolor=SURFACE,
                    lightcolor=BORDER, darkcolor=BORDER, gripcount=0, width=round(8 * scale), arrowsize=round(8 * scale))
    style.map('Log.Vertical.TScrollbar', background=[('active', BORDER_HOVER)])

    root._panel_images = images                  # type: ignore[attr-defined]  # Tk drops an unreferenced image
