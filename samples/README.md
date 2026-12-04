# Sample library

A small library of freely redistributable material, so a fresh clone has something to look at: three Sherlock Holmes stories
(a series), a web news article, a thread, and a few highlights, notes, ratings and comments. Sources and licenses:
[SOURCES.md](SOURCES.md).

```powershell
python server/scripts/install_samples.py --dry-run   # list what would be copied
python server/scripts/install_samples.py             # copy into data/ and build only these files
python server/app.py                                 # then open http://127.0.0.1:8764
```

Files that already exist in `data/` are never overwritten (use `--force` to replace the sample files). The install builds only
the sample files, not your whole library.

| What you will see | File |
|---|---|
| A series of three stories (Library: one card with "+2 more"; open it for previous / next) | `raw/manual_*.txt` + `series/custom_sample-sherlock-holmes.json` |
| A web page saved from a URL, with the source link | `raw/web_nsw_dcceew_researchers_discover__d0b6afc7.txt` |
| A thread (Thread filter; one tweet per block) | `raw/tw_1000000000000000001.thread.txt` |
| Highlights with notes (Notes page), a rating and a one-line comment | `overrides/*.json` |

Tags such as `단행본` ("single volume") or `완결` ("finished") are added by the app itself.

Layout: `raw/` is what an import writes (the source of truth), `overrides/` is what you add on top (highlights, notes, ratings),
`series/` records a group of files that read as one series. Delete the sample books from the app (Trash) when you are done.
