# Norwegian Bokmål Dictionary for Kobo

A high-quality Norwegian Bokmål dictionary for Kobo e-readers, built from
[Bokmålsordboka](https://ordbokene.no/) — the official Norwegian dictionary
maintained by the University of Bergen and the Norwegian Language Council.

## Download

Get the latest release from the [Releases page](../../releases/latest).

## Stats

| | |
|---|---|
| Headwords | 51,691 |
| Lookupable forms (inflections) | 237,374 |
| Source | Bokmålsordboka via [ordbokapi.org](https://ordbokapi.org) |
| Last built | 2026-05-03 |

Tapping an inflected form like *gikk* or *husene* will resolve to the correct
headword entry (*gå*, *hus*).

## Installation

1. Connect your Kobo via USB
2. Open the Kobo drive and navigate to `.kobo/dict/`
   (enable "show hidden files" if you can't see the `.kobo` folder)
3. Copy the zip file(s) into that folder:
   - `dicthtml-nb-nb.zip` → for books tagged **nb** (Norwegian Bokmål) — most common
   - `dicthtml-no-no.zip` → for books tagged **no** (Norwegian)
   - If unsure, copy both
4. Eject and unplug — tap any word in a Norwegian book to look it up

## Why is this better than existing Kobo Norwegian dictionaries?

Previous community dictionaries for Kobo Norwegian had around 18,000–20,000
entries and no inflection support. This one has:

- **51,691 headwords** from the authoritative official source
- **237,374 inflection forms** — every conjugation and declension is lookupable
- Definitions with sub-definitions
- Gender labels (m/f/n) and word class

## Building from source

```bash
pip install marisa-trie
python build_dict.py --build   # uses cached articles (fast)
python build_dict.py           # re-fetches everything from the API (~70k requests)
```

Output is written to `output/dicthtml-nb-nb.zip` and `output/dicthtml-no-no.zip`.

## License

Dictionary data © Universitetet i Bergen / Språkrådet, published under
[NLOD (Norsk lisens for offentlige data)](https://data.norge.no/nlod/en/).
Build scripts in this repository are released under MIT.
