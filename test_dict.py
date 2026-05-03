"""
Kobo Norwegian Dictionary Test Suite
Tests format validity and word coverage of dicthtml-no-no.zip.

Usage:
    python test_dict.py                           # test output/dicthtml-no-no.zip
    python test_dict.py path/to/dicthtml-no-no.zip
    python test_dict.py --reference path/to/dicthtml-no-no-noetym.zip  # also compare against reference

The reference dictionary (dicthtml-no-no-noetym.zip) is used to build a
coverage word list. If not supplied, a hardcoded set of common words is used.
"""

import argparse
import gzip
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"
WARN = "\033[33mWARN\033[0m"

failures = 0
warnings = 0


def ok(msg):
    print(f"  {PASS}  {msg}")


def fail(msg):
    global failures
    failures += 1
    print(f"  {FAIL}  {msg}")


def warn(msg):
    global warnings
    warnings += 1
    print(f"  {WARN}  {msg}")


def section(title):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


# ---------------------------------------------------------------------------
# Load dictionary
# ---------------------------------------------------------------------------

def load_dict(path: str) -> dict[str, str]:
    """Return {filename: decompressed_html} for all .html files in the zip."""
    result = {}
    with zipfile.ZipFile(path, "r") as z:
        for info in z.infolist():
            if info.filename.endswith(".html"):
                raw = z.read(info.filename)
                try:
                    result[info.filename] = gzip.decompress(raw).decode("utf-8")
                except Exception as e:
                    result[info.filename] = f"__DECOMPRESS_ERROR__: {e}"
    return result


def load_zip_files(path: str) -> list[str]:
    with zipfile.ZipFile(path, "r") as z:
        return z.namelist()


def read_zip_text(path: str, filename: str) -> str:
    with zipfile.ZipFile(path, "r") as z:
        return z.read(filename).decode("utf-8", errors="replace").strip()


def get_compression_type(path: str, filename: str) -> int:
    with zipfile.ZipFile(path, "r") as z:
        return z.getinfo(filename).compress_type


# ---------------------------------------------------------------------------
# Extract all anchor names from a loaded dict
# ---------------------------------------------------------------------------

def extract_anchors(pages: dict[str, str]) -> dict[str, set[str]]:
    """Return {prefix_file: {anchor_name, ...}}."""
    result = {}
    for filename, content in pages.items():
        if "__DECOMPRESS_ERROR__" in content:
            continue
        anchors = set(re.findall(r'<a name="([^"]+)"', content))
        result[filename] = anchors
    return result


def all_anchors(pages: dict[str, str]) -> set[str]:
    anchors = set()
    for s in extract_anchors(pages).values():
        anchors |= s
    return anchors


def extract_variants(pages: dict[str, str]) -> set[str]:
    variants = set()
    for content in pages.values():
        for v in re.findall(r'<variant name="([^"]+)"', content):
            variants.add(v)
    return variants


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_zip_structure(path: str, pages: dict[str, str]):
    section("1. ZIP STRUCTURE")
    files = load_zip_files(path)

    if "___count.txt" in files:
        ok("___count.txt present")
    else:
        fail("___count.txt missing")

    if "___snapshot.txt" in files:
        ok("___snapshot.txt present")
        snap = read_zip_text(path, "___snapshot.txt")
        if re.match(r"^\d{8}$", snap):
            ok(f"___snapshot.txt format valid ({snap})")
        else:
            fail(f"___snapshot.txt bad format: {snap!r}")
    else:
        fail("___snapshot.txt missing")

    html_files = [f for f in files if f.endswith(".html")]
    if html_files:
        ok(f"{len(html_files)} prefix .html files found")
    else:
        fail("No .html files found")

    bad_names = [f for f in html_files if not re.match(r"^[a-zæøå]{2}\.html$", f)]
    if bad_names:
        fail(f"{len(bad_names)} filenames with non-letter prefix chars: {bad_names[:5]}")
    else:
        ok("All prefix filenames are 2 lowercase letters (including æøå)")

    for f in html_files:
        ct = get_compression_type(path, f)
        if ct != 0:
            fail(f"{f} has zip compression type {ct} (must be 0/STORED — inner gzip handles compression)")
            break
    else:
        ok("All .html files stored uncompressed in zip (inner gzip is correct)")


def count_entries(pages: dict[str, str]) -> int:
    """Count <w> elements across all pages — matches what ___count.txt declares."""
    return sum(c.count("<w>") for c in pages.values())


def test_count_file(path: str, pages: dict[str, str]):
    section("2. ENTRY COUNT")
    files = load_zip_files(path)
    if "___count.txt" not in files:
        fail("___count.txt missing — skipping count check")
        return

    declared = int(read_zip_text(path, "___count.txt"))
    actual_entries = count_entries(pages)
    actual_anchors = len(all_anchors(pages))

    print(f"  Declared count  : {declared}")
    print(f"  <w> entries     : {actual_entries}")
    print(f"  Unique anchors  : {actual_anchors}  (higher when one entry has multiple lemmas)")

    if declared == actual_entries:
        ok("Declared count matches <w> entry count")
    elif abs(declared - actual_entries) / max(declared, actual_entries) < 0.05:
        warn(f"Count off by {abs(declared - actual_entries)} ({abs(declared-actual_entries)/declared*100:.1f}%) — within 5% tolerance")
    else:
        fail(f"Count mismatch: declared {declared}, actual <w> entries {actual_entries}")


def test_html_structure(pages: dict[str, str]):
    section("3. HTML ENTRY STRUCTURE")
    sample_entries = []
    for content in pages.values():
        entries = re.findall(r"<w>.*?</w>", content, re.DOTALL)
        sample_entries.extend(entries[:3])
        if len(sample_entries) >= 50:
            break

    # Every entry must have at least one <a name>
    missing_anchor = [e for e in sample_entries if not re.search(r'<a name="', e)]
    if missing_anchor:
        fail(f"{len(missing_anchor)}/50 sampled entries missing <a name>: {missing_anchor[0][:120]}")
    else:
        ok("All sampled entries have <a name> anchor")

    # Every entry must have <p>...</p>
    missing_p = [e for e in sample_entries if "<p>" not in e]
    if missing_p:
        fail(f"{len(missing_p)}/50 entries missing <p> tag")
    else:
        ok("All sampled entries have <p> tag")

    # Check for <b>headword</b>
    missing_bold = [e for e in sample_entries if not re.search(r"<b>[^<]+</b>", e)]
    if missing_bold:
        warn(f"{len(missing_bold)}/50 entries have no bold headword")
    else:
        ok("All sampled entries have bold headword")

    # Check that definitions exist in most entries
    has_defs = [e for e in sample_entries if "<ol>" in e]
    pct = len(has_defs) / len(sample_entries) * 100
    if pct >= 70:
        ok(f"{pct:.0f}% of sampled entries have definitions (<ol>)")
    else:
        warn(f"Only {pct:.0f}% of sampled entries have definitions")

    # Check <var> inflection blocks are well-formed
    all_content = "".join(pages.values())
    malformed_var = re.findall(r"<var>[^<]*[^/]>", all_content[:500000])
    if not malformed_var:
        ok("No malformed <var> blocks detected in sample")
    else:
        warn(f"Possible malformed <var> blocks found")

    # Check for unclosed tags that break Kobo parsing
    unclosed = re.findall(r"<w>[^<]*<w>", all_content[:500000])
    if unclosed:
        fail(f"Nested <w> tags found — will break Kobo parsing")
    else:
        ok("No nested <w> tags (structure is flat)")

    # Check for decompress errors
    errors = [k for k, v in pages.items() if "__DECOMPRESS_ERROR__" in v]
    if errors:
        fail(f"{len(errors)} files failed gzip decompression: {errors}")
    else:
        ok("All files gzip-decompress successfully")


def test_special_chars(pages: dict[str, str]):
    section("4. NORWEGIAN SPECIAL CHARACTERS (Æ Ø Å)")
    anchors = all_anchors(pages)

    # These should be headwords in any Norwegian dictionary
    special_char_words = ["ære", "øre", "åre", "ærlig", "øl", "ål", "æsj", "øst", "åpen"]
    found = [w for w in special_char_words if w in anchors]
    missing = [w for w in special_char_words if w not in anchors]

    if missing:
        fail(f"Special-char words missing: {missing}")
    else:
        ok(f"All {len(special_char_words)} special-char test words present")

    # Check they land in the right prefix files
    ae_file = "ær.html"
    oe_file = "ør.html"
    aa_file = "åp.html"
    page_map = {f: set(re.findall(r'<a name="([^"]+)"', c)) for f, c in pages.items()}

    for word, expected_file in [("ære", "ær.html"), ("øl", "øl.html"), ("åpen", "åp.html")]:
        if expected_file in page_map and word in page_map[expected_file]:
            ok(f'"{word}" found in correct file {expected_file}')
        elif word in anchors:
            actual = next((f for f, s in page_map.items() if word in s), "?")
            fail(f'"{word}" is in {actual}, expected {expected_file}')
        else:
            fail(f'"{word}" not found at all')


def test_inflection_lookup(pages: dict[str, str]):
    section("5. INFLECTION VARIANT LOOKUP")
    anchors = all_anchors(pages)
    variants = extract_variants(pages)
    lookupable = anchors | variants

    # Word → expected inflections that a reader might tap
    inflection_checks = [
        ("dag",    ["dagen", "dager", "dagene"]),
        ("svart",  ["svarte"]),
        ("skrive", ["skrev", "skrevet", "skriv"]),
        ("stor",   ["store", "større", "størst"]),
        ("god",    ["gode", "bedre", "best"]),
        ("barn",   ["barnet", "barn", "barna"]),
        ("hus",    ["huset", "hus", "husene"]),
    ]

    for headword, inflections in inflection_checks:
        missing_inflections = [inf for inf in inflections if inf not in lookupable]
        if missing_inflections:
            if headword not in anchors:
                fail(f'"{headword}" headword missing entirely')
            else:
                warn(f'"{headword}" present but inflections missing: {missing_inflections}')
        else:
            ok(f'"{headword}" + inflections all lookupable')


def is_common_word(word: str) -> bool:
    """Keep only lowercase-starting, non-morpheme entries.

    Excludes proper nouns (capitalised), acronyms (all-caps), and
    morphemes/affixes (starting with - or ') which vary between sources.
    """
    return bool(word) and word[0].islower()


def test_coverage_against_reference(pages: dict[str, str], reference_path: str):
    section("6. COVERAGE VS REFERENCE DICTIONARY")
    ref_pages = load_dict(reference_path)
    # Compare only lowercase common words — excludes proper nouns, acronyms,
    # and morphemes which legitimately differ between sources
    ref_anchors = {w for w in all_anchors(ref_pages) if is_common_word(w)}
    our_anchors = {w for w in all_anchors(pages) if is_common_word(w)}

    in_ref_not_ours = ref_anchors - our_anchors
    in_ours_not_ref = our_anchors - ref_anchors

    print(f"  Reference real-word entries : {len(ref_anchors)}")
    print(f"  Our real-word entries       : {len(our_anchors)}")
    print(f"  In ref, not ours            : {len(in_ref_not_ours)}")
    print(f"  In ours, not ref            : {len(in_ours_not_ref)}")

    pct_covered = (len(ref_anchors) - len(in_ref_not_ours)) / len(ref_anchors) * 100
    # Informational only — the two sources differ in scope (old spellings, phrases, etc.)
    # so low coverage is expected and not a failure.
    print(f"  Coverage        : {pct_covered:.1f}% of reference lowercase entries")
    if in_ref_not_ours:
        sample = sorted(in_ref_not_ours)[:10]
        print(f"  Sample not in ours (may be archaic/phrases): {sample}")

    if len(our_anchors) > len(ref_anchors):
        ok(f"Our dictionary has {len(in_ours_not_ref):,} more entries than reference (richer API source)")

    # Informational only — old spellings (aa/aaben), archaic words, and
    # dialectal forms in the reference won't be in modern Bokmaalsordboka.
    print("  (Coverage % is informational — sources have different scope)")


def test_common_words(pages: dict[str, str]):
    section("6. COMMON WORD COVERAGE")
    anchors = all_anchors(pages)
    variants = extract_variants(pages)
    lookupable = anchors | variants

    # High-frequency Norwegian words a reader is likely to tap
    common = [
        "og", "i", "jeg", "det", "er", "på", "en", "til", "av", "de",
        "som", "med", "han", "for", "ikke", "den", "har", "men", "om", "vi",
        "seg", "hun", "å", "ved", "fra", "eller", "var", "denne", "også", "etter",
        "dag", "tid", "år", "mann", "kvinne", "barn", "hus", "bil", "bok", "mat",
        "vann", "land", "by", "folk", "verden", "arbeid", "skole", "hjem", "vei", "sted",
        "god", "stor", "liten", "ny", "gammel", "ung", "høy", "lav", "lang", "kort",
        "gå", "se", "si", "ta", "gi", "komme", "bli", "ha", "gjøre", "ville",
        "svart", "hvit", "rød", "blå", "grønn", "gul", "brun", "grå", "rosa", "lilla",
        "en", "ei", "et", "ikke", "ja", "nei", "her", "der", "nå", "så",
    ]

    found = [w for w in common if w in lookupable]
    missing = [w for w in common if w not in lookupable]

    pct = len(found) / len(common) * 100
    if pct >= 95:
        ok(f"{pct:.0f}% of {len(common)} common words found ({len(missing)} missing)")
    elif pct >= 80:
        warn(f"{pct:.0f}% of common words found — missing: {missing}")
    else:
        fail(f"Only {pct:.0f}% of common words found — missing: {missing}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "dictionary",
        nargs="?",
        default="output/dicthtml-no-no.zip",
        help="Path to the dictionary zip to test",
    )
    parser.add_argument(
        "--reference",
        default=None,
        help="Path to a reference dictionary zip for coverage comparison",
    )
    args = parser.parse_args()

    dict_path = args.dictionary
    if not Path(dict_path).exists():
        print(f"Dictionary not found: {dict_path}", file=sys.stderr)
        sys.exit(1)

    print(f"\nTesting: {dict_path}")
    pages = load_dict(dict_path)

    test_zip_structure(dict_path, pages)
    test_count_file(dict_path, pages)
    test_html_structure(pages)
    test_special_chars(pages)
    test_inflection_lookup(pages)

    if args.reference:
        test_coverage_against_reference(pages, args.reference)
    test_common_words(pages)

    section("SUMMARY")
    total = failures + warnings
    if failures == 0 and warnings == 0:
        print(f"  {PASS}  All tests passed.")
    else:
        if failures:
            print(f"  {FAIL}  {failures} failure(s)")
        if warnings:
            print(f"  {WARN}  {warnings} warning(s)")
    print()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
