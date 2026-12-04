"""The control panel's fonts: Geist and Geist Mono (server/assets/fonts/, SIL Open Font License), loaded for this
process only -- nothing is installed on the PC. Tk reads TrueType, not the web app's woff2 files.
"""
from __future__ import annotations

import os
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parent.parent / 'assets' / 'fonts'
_FR_PRIVATE = 0x10


def load_panel_fonts(folder: Path = FONT_DIR) -> int:
    """Make the .ttf files in `folder` usable by this process; call before the first window. Returns how many loaded
    (0 off Windows: the panel then uses its fallback fonts)."""
    if os.name != 'nt':
        return 0
    import ctypes

    return sum(1 for path in sorted(folder.glob('*.ttf'))
               if ctypes.windll.gdi32.AddFontResourceExW(str(path), _FR_PRIVATE, 0))
