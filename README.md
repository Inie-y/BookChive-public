# BookChive

A personal reading library. Import your own text files, read them in a clean reader, search them, highlight and take notes,
and keep everything on your own machine.

This copy has **no web crawler**: it does not fetch or parse pages from other sites. (A picture that an imported text
links to can still be downloaded to show it.)

Licensed under the [MIT License](LICENSE). The bundled fonts are under the SIL Open Font License 1.1
([notes](public/fonts/FONTS.md)).

## Quick start

```powershell
pip install -r requirements.txt
npm install
copy .env.example .env
python server/app.py
```

Open `http://127.0.0.1:8764`. To look around first, run `python server/scripts/install_samples.py` for a small sample
library ([sources](samples/SOURCES.md)). Add your own texts in Management > Import.

## Read on your phone (optional)

Deploy the Worker in `server/cloudflare/` to **your own** Cloudflare account and put **your own** Cloudflare Access policy
in front of it. Steps: [server/cloudflare/README.md](server/cloudflare/README.md). Nothing is hosted for you, and cloning
this repo gives access to nobody's data.

## More

- [Reference](docs/REFERENCE.md): layout, configuration, tests, frontend, save format, sync
- [Security](SECURITY.md)

## Legal

For **personal use only**. Content is stored on your own machine and is not redistributed. Import only text you have the
right to keep. Authors and publishers retain copyright over their works.
