"""Load the repo's .env into os.environ, once, for any process that needs it.

app.py, manage.py and crawl.py each loaded .env themselves; the Chrome native
host (scripts/native_host.py) did not, so CF_SYNC_TOKEN was empty there and its
"push the captured book to the phone" step silently did nothing (bug
2026-10-13). Anything that reads a secret at import time should call this first.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def load_env(path: Path | str | None = None) -> None:
    """Populate os.environ from `path` (default: $BOOKCHIVE_ENV_FILE, else
    <repo>/.env). Never overrides a variable that is already set, and a missing
    file or missing python-dotenv is not an error."""
    env_file = Path(path or os.environ.get("BOOKCHIVE_ENV_FILE") or REPO_ROOT / ".env")
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    if env_file.exists():
        load_dotenv(env_file, override=False)
