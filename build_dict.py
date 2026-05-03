"""
Norwegian Bokmål Kobo Dictionary Builder
Fetches all articles from ordbokapi.org (Bokmaalsordboka) and packages them
into a Kobo-compatible dicthtml zip file.

Usage:
    python build_dict.py            # fetch + build
    python build_dict.py --build    # build only (uses cached articles.json)
"""

import argparse
import gzip
import html
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile

import marisa_trie
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

API_URL = "https://api.ordbokapi.org/graphql"
CACHE_FILE = os.path.join(os.path.dirname(__file__), "cache", "articles.json")
CHECKED_IDS_FILE = os.path.join(os.path.dirname(__file__), "cache", "checked_ids.json")
OUTPUT_FILE = os.path.join(os.path.dirname(__file__), "output", "dicthtml-no-no.zip")
OUTPUT_FILE_NB = os.path.join(os.path.dirname(__file__), "output", "dicthtml-nb-nb.zip")

# Bokmaalsordboka article IDs appear to run from 1 to ~68000; scan to 70000.
MAX_ID = 70_000
CONCURRENCY = 10
RETRY_LIMIT = 3

ARTICLE_QUERY = """
{
  article(id: %d, dictionary: Bokmaalsordboka) {
    id
    wordClass
    gender
    lemmas {
      lemma
      paradigms {
        inflections {
          wordForm
        }
      }
    }
    definitions {
      content { textContent }
      subDefinitions {
        content { textContent }
      }
    }
  }
}
"""

GENDER_MAP = {
    "Hankjoenn": "m",
    "Hokjoenn": "f",
    "HankjoennHokjoenn": "mf",
    "Inkjekjoenn": "n",
}


# ---------------------------------------------------------------------------
# API fetch
# ---------------------------------------------------------------------------

def gql(query: str, retries: int = RETRY_LIMIT) -> dict:
    payload = json.dumps({"query": query}).encode()
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                API_URL,
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read())
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == retries - 1:
                raise
            time.sleep(0.5 * (attempt + 1))
    return {}


class _NullArticle:
    """Sentinel: server responded but returned null for this ID."""


_NULL = _NullArticle()


def fetch_article(article_id: int) -> dict | _NullArticle | None:
    """Return the article dict, _NULL (confirmed absent), or None (network error)."""
    try:
        result = gql(ARTICLE_QUERY % article_id)
        article = result.get("data", {}).get("article")
        return article if article is not None else _NULL
    except Exception:
        return None  # network/server error — caller should retry next run


SAVE_EVERY = 1_000  # write cache after every this many newly found articles


def fetch_all_articles() -> list[dict]:
    """Fetch all Bokmaalsordboka articles with incremental caching and resume support.

    Tracks two caches:
      articles.json    — articles that returned data (used to build the zip)
      checked_ids.json — every ID we successfully contacted the server for,
                         including confirmed-null ones. On resume, these are
                         skipped so only IDs that failed with network errors
                         are retried.
    """
    articles: list[dict] = []
    checked_ids: set[int] = set()

    if os.path.exists(CACHE_FILE):
        articles = load_cache()
    if os.path.exists(CHECKED_IDS_FILE):
        with open(CHECKED_IDS_FILE, encoding="utf-8") as f:
            checked_ids = set(json.load(f))
        print(f"  Resuming: {len(checked_ids)} IDs already confirmed, {len(articles)} articles cached")

    ids_to_fetch = [i for i in range(1, MAX_ID + 1) if i not in checked_ids]
    if not ids_to_fetch:
        print("  All IDs already checked.")
        return articles

    total = len(ids_to_fetch)
    done = 0
    new_articles_since_save = 0
    new_checked_since_save = 0

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        futures = {pool.submit(fetch_article, i): i for i in ids_to_fetch}
        for future in as_completed(futures):
            article_id = futures[future]
            done += 1
            result = future.result()

            if isinstance(result, dict):
                # Server returned an article — save it
                checked_ids.add(article_id)
                new_checked_since_save += 1
                articles.append(result)
                new_articles_since_save += 1
            elif isinstance(result, _NullArticle):
                # Server confirmed this ID doesn't exist — mark checked, skip next run
                checked_ids.add(article_id)
                new_checked_since_save += 1
            # else None → network error, leave unchecked so it's retried next run

            if new_articles_since_save >= SAVE_EVERY:
                save_cache(articles)
                save_checked_ids(checked_ids)
                new_articles_since_save = 0
                new_checked_since_save = 0
            elif new_checked_since_save >= SAVE_EVERY * 5:
                save_checked_ids(checked_ids)
                new_checked_since_save = 0

            if done % 500 == 0 or done == total:
                print(f"  {done}/{total} IDs checked, {len(articles)} articles found", flush=True)

    return articles


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------

def render_definition_text(content_blocks: list[dict]) -> str:
    """Join multiple content blocks for one definition into a single string."""
    parts = [html.escape(b["textContent"]) for b in content_blocks if b.get("textContent")]
    return "; ".join(parts)


def render_entry(article: dict) -> str:
    """Render one API article as a Kobo <w> entry string."""
    lemmas = article.get("lemmas") or []
    if not lemmas:
        return ""

    primary_lemma = lemmas[0]["lemma"]
    word_class = article.get("wordClass") or ""
    gender_key = article.get("gender")
    gender_str = GENDER_MAP.get(gender_key, "") if gender_key else ""

    # --- header line ---
    header = f"<b>{html.escape(primary_lemma)}</b>"
    if gender_str:
        header += f" <i>{gender_str}</i>."

    # Additional lemmas (e.g. "tredobbelt"/"tredobbel") get extra anchors so
    # both forms resolve on the device.
    anchors = "".join(
        f'<a name="{html.escape(lm["lemma"])}" />' for lm in lemmas
    )

    # --- definitions ---
    defs_html = ""
    definitions = article.get("definitions") or []
    if definitions:
        items = []
        for d in definitions:
            content = d.get("content") or []
            sub_defs = d.get("subDefinitions") or []
            def_text = render_definition_text(content)
            if not def_text:
                continue
            li = f"<li>{def_text}"
            if sub_defs:
                sub_items = []
                for sd in sub_defs:
                    sub_content = sd.get("content") or []
                    sub_text = render_definition_text(sub_content)
                    if sub_text:
                        sub_items.append(f"<li>{sub_text}</li>")
                if sub_items:
                    li += "<ol>" + "".join(sub_items) + "</ol>"
            li += "</li>"
            items.append(li)
        if items:
            defs_html = f"<ol>{''.join(items)}</ol>"

    # --- inflection variants ---
    seen_forms: set[str] = {primary_lemma}
    variant_tags = []
    for lm in lemmas:
        for paradigm in lm.get("paradigms") or []:
            for inflection in paradigm.get("inflections") or []:
                form = inflection.get("wordForm")
                if form and form not in seen_forms:
                    seen_forms.add(form)
                    variant_tags.append(f'<variant name="{html.escape(form)}"/>')

    variants_html = ""
    if variant_tags:
        variants_html = f"<var>{''.join(variant_tags)}</var>"

    # --- assemble ---
    # <a name> anchors must be INSIDE <p>, before the headword — Kobo requires this.
    word_class_line = f"<b>{html.escape(word_class)}</b>" if word_class else ""
    body = f"<p>{anchors}{header}"
    if word_class_line or defs_html:
        body += f"<br/><br/>{word_class_line}{defs_html}"
    body += f"</p>{variants_html}"

    return f"<w>{body}</w>"


# ---------------------------------------------------------------------------
# Prefix key (handles Norwegian special characters)
# ---------------------------------------------------------------------------

_VALID_PREFIX_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzæøå")


def prefix_key(lemma: str) -> str:
    """Return the 2-character lowercase prefix used as the filename key.

    Keeps only valid Norwegian letter characters so lemmas like '-svaret',
    'a4', or '.5' never produce filenames Kobo can't read.
    """
    letters = "".join(c for c in lemma.lower() if c in _VALID_PREFIX_CHARS)
    # Fall back to 'zz' for entries that have no usable letter characters
    return (letters + "zz")[:2] if letters else "zz"


# ---------------------------------------------------------------------------
# Build zip
# ---------------------------------------------------------------------------

def gzip_with_fname(data: bytes, filename: str) -> bytes:
    """Gzip-compress data with the FNAME field set in the header (FLG=0x08).
    Kobo requires the original filename embedded in the gzip header.
    mtime=0 for reproducible builds.
    """
    buf = io.BytesIO()
    with gzip.GzipFile(filename=filename, mode="wb", compresslevel=9, fileobj=buf, mtime=0) as f:
        f.write(data)
    return buf.getvalue()


def build_zip(articles: list[dict]) -> None:
    os.makedirs(os.path.dirname(OUTPUT_FILE), exist_ok=True)

    # Group rendered entries by prefix; simultaneously collect all lookupable forms
    buckets: dict[str, list[str]] = defaultdict(list)
    all_words: set[str] = set()
    total_entries = 0
    skipped = 0

    for article in articles:
        entry_html = render_entry(article)
        if not entry_html:
            skipped += 1
            continue
        lemmas = article.get("lemmas") or []
        key = prefix_key(lemmas[0]["lemma"]) if lemmas else "__"
        buckets[key].append(entry_html)
        total_entries += 1

        # Collect headwords and inflection forms for the words trie
        for lm in lemmas:
            if lm.get("lemma"):
                all_words.add(lm["lemma"])
            for paradigm in lm.get("paradigms") or []:
                for infl in paradigm.get("inflections") or []:
                    form = infl.get("wordForm")
                    if form:
                        all_words.add(form)

    print(f"  {total_entries} entries rendered, {skipped} skipped (no lemma/definitions)")
    print(f"  {len(all_words):,} unique lookupable forms for words trie")

    snapshot = date.today().strftime("%Y%m%d")
    words_trie = marisa_trie.Trie(all_words)

    def write_zip(path: str) -> None:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as zf:
            for prefix, entries in sorted(buckets.items()):
                filename = f"{prefix}.html"
                raw_html = "".join(entries).encode("utf-8")
                compressed = gzip_with_fname(raw_html, filename)
                zf.writestr(filename, compressed)

            zf.writestr("___count.txt", str(total_entries))
            zf.writestr("___snapshot.txt", snapshot)
            zf.writestr("words", words_trie.tobytes())

    write_zip(OUTPUT_FILE)
    size_kb = os.path.getsize(OUTPUT_FILE) // 1024
    print(f"  Written {OUTPUT_FILE} ({size_kb} KB, {len(buckets)} prefix files)")

    # Also write nb-nb variant — Kobo uses this filename when books are tagged 'nb'
    write_zip(OUTPUT_FILE_NB)
    size_kb_nb = os.path.getsize(OUTPUT_FILE_NB) // 1024
    print(f"  Written {OUTPUT_FILE_NB} ({size_kb_nb} KB)")


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------

def save_cache(articles: list[dict]) -> None:
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    tmp = CACHE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(articles, f, ensure_ascii=False)
    os.replace(tmp, CACHE_FILE)
    print(f"  Checkpoint: {len(articles)} articles saved to cache", flush=True)


def save_checked_ids(checked_ids: set[int]) -> None:
    os.makedirs(os.path.dirname(CHECKED_IDS_FILE), exist_ok=True)
    tmp = CHECKED_IDS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(checked_ids), f)
    os.replace(tmp, CHECKED_IDS_FILE)


def load_cache() -> list[dict]:
    with open(CACHE_FILE, encoding="utf-8") as f:
        articles = json.load(f)
    print(f"  Loaded {len(articles)} articles from cache")
    return articles


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--build",
        action="store_true",
        help="Skip fetching; use existing cache/articles.json",
    )
    args = parser.parse_args()

    if args.build:
        if not os.path.exists(CACHE_FILE):
            print(f"Cache file not found: {CACHE_FILE}", file=sys.stderr)
            sys.exit(1)
        articles = load_cache()
    else:
        print(f"Fetching articles 1–{MAX_ID} from ordbokapi.org …")
        articles = fetch_all_articles()
        print(f"  Fetch complete: {len(articles)} articles")
        save_cache(articles)  # final save to flush the last partial batch
        # checked_ids is saved inside fetch_all_articles; no final save needed
        # (the last partial batch of checked IDs is acceptable to re-check)

    print("Building dictionary zip …")
    build_zip(articles)
    print("Done.")


if __name__ == "__main__":
    main()
