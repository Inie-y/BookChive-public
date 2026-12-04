# Moving the library to another computer

The code comes from git; the data (`data/`, ignored by git) comes from `server/scripts/transfer_data.py`. The script needs only
Python's standard library, so it runs on a fresh clone before `pip install`.

## What is carried, what is not

| Carried by default | Left out (rebuilt or not worth carrying) |
|---|---|
| `raw/` (the source of truth), `dirty/`, `overrides/` (ratings, highlights, notes), `series/`, `translations/`, `trash/`, custom pictures, the pictures of the books (`library/<id>/images`: a rebuild does not bring them back), the state JSON files, `var/settings.json` and the other small state files of `var/`, a consistent snapshot of `bookchive.db` | the rest of `library/`, `var/book_meta.db` and `var/book_body.db` (the book facts and the processed text; all rebuilt from raw, or carried together with `--with-library`), `var/library.db` (the search index, rebuilt), `chrome_profile/` (log in again), `backup/`, caches, logs |

`--with-library`, `--with-search-db`, `--with-chrome-profile` add the left-out parts. `.env` (tokens, keys) is never put into the archive;
`--include-env` writes a plain copy next to it, which you must move over a safe channel and delete afterwards.

## On the old computer

1. Stop `app.py` and `sync-watch` (the script warns if the app still answers on port 8764).
2. `git push` everything first: git carries the code, not the data.
3. See what would go: `python server/scripts/transfer_data.py export`
4. Write it: `python server/scripts/transfer_data.py export --apply` creates `bookchive-transfer-<date>/` next to the repo with
   `bookchive-data-<date>.zip` and `MANIFEST.json`.
5. Copy that folder (USB stick, external drive, network share) and check the copy: `python server/scripts/transfer_data.py verify <zip>`.

## On the new computer

1. `git clone` the repository, `pip install -r requirements.txt`, `npm install`.
2. Put `.env` in place.
3. See what would be written: `python server/scripts/transfer_data.py restore <zip>`
4. Write it: `python server/scripts/transfer_data.py restore <zip> --apply`. Files that already exist are left alone (`--force` replaces them);
   every file is checked against the manifest and gets its old modification time back.
5. Rebuild what was left out: `python server/manage.py rebuild-all` (the library), then the search index
   (`python server/manage.py sync-index`). Both take a while.
6. Compare the counts (`raw/*.txt`, `overrides/*.json`, books in the library) with the old computer and open a few books.

**Do not start `sync-watch` or `sync-mobile` on the new computer until the counts match.** The sync tells the cloud which books exist
and prunes the rest: a partly restored library would delete the cloud rows of the books it does not have. Stop the old computer's
`sync-watch` too once the move is finished: two computers must not write to the same cloud.
