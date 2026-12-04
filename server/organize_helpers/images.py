"""Illustration-marker cleanup for raw/, split out of organize.py.

Handles prune-dead-images (remove [illustration: images/...] markers whose
local file no longer exists). download-images has no organize.py-specific
wrapper -- it's a direct call to core.image_store.batch_download_all(), so
there was nothing to move for it. Same split as crawl.py/crawl_helpers: pure
file transform plus its own I/O, no CLI dispatch here.
"""
from pathlib import Path
import re as _re

from core.output import backup_existing_file
from core.settings import BASE_DIR, RAW_DIR


_ILLUST_DEAD_RE = _re.compile(r'\[(?:image|삽화): (images/[^\]]+)\]')


def run_prune_dead_images(dry: bool = False) -> None:
    """output/ + input/ 파일에서 로컬에 없는 [삽화: images/...] 마커를 제거한다.

    URL 마커([삽화: https://...])는 건드리지 않는다.
    마커 제거 후 줄 전체가 공백만 남으면 그 줄도 제거한다.
    """
    changed = skipped = total_removed = 0
    for scan_dir in (RAW_DIR,):
        for p in sorted(Path(scan_dir).glob('*.txt')):
            try:
                raw = p.read_text(encoding='utf-8')
            except Exception:
                skipped += 1
                continue

            dead_in_file = 0
            new_lines = []
            for line in raw.splitlines():
                new_line = line
                for m in _ILLUST_DEAD_RE.finditer(line):
                    img_path = BASE_DIR / m.group(1)
                    if not img_path.exists():
                        new_line = new_line.replace(m.group(0), '', 1)
                        dead_in_file += 1
                if new_line.strip():
                    new_lines.append(new_line)
                elif line.strip():
                    # 원래 내용 있던 줄인데 마커만 제거되어 빈 줄이 됨 → 제거
                    pass
                else:
                    new_lines.append(line)  # 원래부터 빈 줄은 유지

            if dead_in_file == 0:
                skipped += 1
                continue

            total_removed += dead_in_file
            changed += 1
            print(f'  {p.name}: 마커 {dead_in_file}개 제거')
            if not dry:
                backup_existing_file(p)
                p.write_text('\n'.join(new_lines), encoding='utf-8')

    suffix = ' (dry-run)' if dry else ''
    print(f'\n  {changed}개 파일 수정{suffix} / 마커 {total_removed}개 제거 / {skipped}개 해당 없음')
