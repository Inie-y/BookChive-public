"""A library book's text is in var/book_body.db: nothing outside core/book_text.py may open library/<id>/output.txt as a file.
(A file named output.txt that exists would be silently ignored by the gateway, so a new direct read would "work" in a test and fail on real data.)"""
import re
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "server"
ALLOWED = {"book_text.py", "book_body_store.py"}
DIRECT = re.compile(
    r"output_path\.(read_text|write_text|exists|stat|unlink|open|read_bytes|is_file)"
    r"|out_path\.(read_text|write_text|exists|stat|unlink)"
    r"|[\"']output\.txt[\"']\)\.(read_text|write_text|exists|stat|unlink|is_file)"
    r"|output_txt\.(exists|stat|read_text)"
    r"|shutil\.(copy2|move|copy)\([^)]*output_path"
    r"|glob\([\"'][^\"']*output\.txt"
)


def test_no_module_reads_or_writes_the_library_text_as_a_file():
    offenders = []
    for path in SERVER.rglob("*.py"):
        if path.name in ALLOWED or "__pycache__" in path.parts:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if not line.lstrip().startswith("#") and DIRECT.search(line):
                offenders.append(f"{path.relative_to(SERVER)}:{number}: {line.strip()[:100]}")
    assert offenders == [], "use core.book_text (read / exists / stat / write / delete) instead:\n" + "\n".join(offenders)
