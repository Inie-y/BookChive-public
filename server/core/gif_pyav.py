"""Animated GIF -> H.264 MP4 through PyAV (the ffmpeg libraries ship inside the `av` wheel).

Why this exists: core/image_store.py used to transcode only when an ffmpeg *binary* was on PATH.
Most machines (this PC included) have none, so every animated GIF stayed a raw 10-30 MB file that
the Worker proxy and the phone then choked on. PyAV needs no separate install, so the transcode
now works everywhere `pip install -r requirements.txt` ran.

Measured 2026-11-14 on real library gifs: 15.7 MB -> 0.2-0.8 MB (92-99% smaller), 0.3-3 s each.
"""

from __future__ import annotations

import logging
import os
from fractions import Fraction
from pathlib import Path

try:
    import av
    from PIL import Image

    AVAILABLE = True
except ImportError:  # optional dependency: callers fall back to ffmpeg / a static image
    AVAILABLE = False

_log = logging.getLogger(__name__)

MAX_DIMENSION = 1200       # same cap core/image_store.py applies to stills
_CRF = "28"                # visually clean for gif-style content; lower = bigger file
_MIN_DELAY_MS = 20         # browsers play GIF frame delays <= 10 ms as 100 ms
_DEFAULT_DELAY_MS = 100
_MAX_REPEAT = 250          # a "pause" frame of 5 s at 50 fps; caps pathological multi-minute delays


def _target_size(width: int, height: int) -> tuple[int, int]:
    """Even width/height (yuv420p needs it), shrunk so the longer side <= MAX_DIMENSION."""
    scale = min(1.0, MAX_DIMENSION / max(width, height))
    even_w = int(width * scale) // 2 * 2
    even_h = int(height * scale) // 2 * 2
    return even_w, even_h


def _normalize_delays(delays_ms: list[int]) -> list[int]:
    return [d if d > 10 else _DEFAULT_DELAY_MS for d in delays_ms]


def _tick_ms(delays_ms: list[int]) -> int:
    """Length of one output frame slot: the shortest real delay, never below 20 ms."""
    return max(_MIN_DELAY_MS, min(delays_ms)) if delays_ms else _DEFAULT_DELAY_MS


def _repeats(delay_ms: int, tick_ms: int) -> int:
    """How many output slots a frame of `delay_ms` fills (constant frame rate, so a frame that
    shows for 3 ticks is encoded 3 times -- repeated frames cost almost nothing in H.264).

    A plain constant rate from the median delay made clips with varying delays play too fast
    (20 frames x 40 ms came out 0.56 s instead of 0.8 s)."""
    return min(_MAX_REPEAT, max(1, round(delay_ms / tick_ms)))


def transcode_gif_to_mp4(gif_path: Path, mp4_dest: Path) -> bool:
    """Write mp4_dest from gif_path. True on success.

    Failure (no PyAV, unreadable gif, encoder error) returns False with a logged warning and no
    partial file left behind: the output is written to a sibling temp name and renamed on success.
    """
    if not AVAILABLE:
        return False
    tmp = mp4_dest.with_name(mp4_dest.stem + ".part.mp4")
    try:
        with Image.open(gif_path) as img:
            frame_count = int(getattr(img, "n_frames", 1))
            raw_delays = []
            for index in range(frame_count):
                img.seek(index)
                raw_delays.append(int(img.info.get("duration") or 0))
            delays = _normalize_delays(raw_delays)
            tick = _tick_ms(delays)
            width, height = _target_size(*img.size)
            if width < 2 or height < 2:
                return False

            container = av.open(str(tmp), "w", format="mp4", options={"movflags": "faststart"})
            try:
                stream = container.add_stream("libx264", rate=Fraction(1000, tick))
                stream.width = width
                stream.height = height
                stream.pix_fmt = "yuv420p"
                stream.options = {"crf": _CRF, "preset": "medium"}
                for index in range(frame_count):
                    img.seek(index)
                    # mp4 has no alpha: flatten transparency onto white instead of black fringes.
                    rgba = img.convert("RGBA")
                    flat = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)
                    rgb = flat.convert("RGB")
                    if rgb.size != (width, height):
                        rgb = rgb.resize((width, height), Image.Resampling.LANCZOS)
                    for _ in range(_repeats(delays[index], tick)):
                        for packet in stream.encode(av.VideoFrame.from_image(rgb)):
                            container.mux(packet)
                for packet in stream.encode():
                    container.mux(packet)
            finally:
                container.close()
        os.replace(tmp, mp4_dest)
        return True
    except Exception as exc:  # noqa: BLE001 -- observable: logged, caller falls back
        _log.warning("gif->mp4 (PyAV) failed for %s: %s: %s", gif_path.name, type(exc).__name__, exc)
        return False
    finally:
        tmp.unlink(missing_ok=True)
