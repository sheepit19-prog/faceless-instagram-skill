#!/usr/bin/env python3
"""
clean.py - mechanical clean-up of a caption, plus flags for a human to read.

The flag-only companion to humanize.py. humanize.py also swaps stock words for
plain ones; clean.py never changes wording, because rewriting a factual caption
can add a claim that is not in the source. Use it when the facts matter more
than the polish.

FIXED automatically (nothing a reader would notice except the dash):
  1. Invisible characters: zero-width spaces and joiners, BOM, soft hyphen,
     Unicode tag characters, bidi marks; non-breaking and narrow spaces become
     ordinary spaces. Kept on purpose: a zero-width joiner between two emoji
     (family emoji), skin-tone modifiers, and the tag sequences of the
     England, Scotland and Wales flags.
  2. Typography: em dash to comma, en dash to hyphen, curly quotes to straight,
     ellipsis character to three dots. Bullets and arrows are left alone.

FLAGGED only, never rewritten:
  3. Stock words and phrases from slop.json ("delve", "follow for more" ...).
  4. Structural tells ("It's not just X, it's Y", hashtag walls, emoji lists ...).

slop.json is English; text in other languages (Turkish, for one) gets steps 1
and 2 only, which work on any script.

Usage
  python3 clean.py caption.txt                 # cleaned text to stdout, report to stderr
  python3 clean.py caption.txt -o out.txt
  python3 clean.py caption.txt --check         # report only, exit 1 if anything found
  python3 clean.py --selftest
"""

import argparse
import json
import os
import re
import sys
import unicodedata

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.stdin.reconfigure(encoding="utf-8")

LEX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slop.json")
ZWJ = "‍"


def _is_emoji(ch):
    return unicodedata.category(ch) == "So" or ch == "️"


def _cp_pattern(spec):
    if "-" in spec:
        a, b = (int(x[2:], 16) for x in spec.split("-"))
        return "[" + re.escape(chr(a)) + "-" + re.escape(chr(b)) + "]"
    return re.escape(chr(int(spec[2:], 16)))


SUBFLAG_RE = re.compile("\U0001F3F4[\U000E0020-\U000E007E]+\U000E007F")  # Scotland, Wales, England


def fix_invisible(text, lex):
    flags = SUBFLAG_RE.findall(text)          # their tag characters are not smuggling
    text = SUBFLAG_RE.sub("\x01", text)
    text, hits = _fix_invisible(text, lex)
    for f in flags:
        text = text.replace("\x01", f, 1)
    return text, hits


def _fix_invisible(text, lex):
    # Keep a ZWJ that glues two emoji together; drop every other one.
    text = re.sub(ZWJ, lambda m: ZWJ if (
        0 < m.start() < len(m.string) - 1
        and _is_emoji(m.string[m.start() - 1]) and _is_emoji(m.string[m.start() + 1])
    ) else "\x00", text)
    hits = []
    stray = text.count("\x00")
    text = text.replace("\x00", "")
    if stray:
        hits.append(f"{stray}x U+200D zero width joiner (not between emoji) -> delete")
    for e in lex["invisible"]:
        if e["cp"] == "U+200D":
            continue
        pat = _cp_pattern(e["cp"])
        n = len(re.findall(pat, text))
        if n:
            hits.append(f"{n}x {e['cp']} {e['name']} -> {e['action']}")
            text = re.sub(pat, "" if e["action"] == "delete" else " ", text)
    other = [c for c in text if unicodedata.category(c) == "Cf" and c != ZWJ]
    if other:
        hits.append(f"{len(other)}x other invisible format character -> delete")
        text = "".join(c for c in text if c == ZWJ or unicodedata.category(c) != "Cf")
    return text, hits


def fix_typography(text, lex):
    hits = []
    for e in lex["typographic"]:
        ch = e["from"]
        if ch in "·•→":          # bullets and arrows are a style choice, leave them
            continue
        n = text.count(ch)
        if not n:
            continue
        hits.append(f"{n}x {ch} {e['name']} -> {e['to'].strip() or 'space'}")
        if ch == "—":
            # [ \t] not \s: a dash that opens a line must not eat the newline.
            text = re.sub(r"[ \t]*—[ \t]*", ", ", text)
        elif ch == "–":
            text = re.sub(r"[ \t]*–[ \t]*(?=\d)", "-", text)
            text = re.sub(r"[ \t]+–[ \t]+", ", ", text)
            text = text.replace("–", "-")
        else:
            text = text.replace(ch, e["to"])
    text = re.sub(r",[ \t]*([,.;:!?])", r"\1", text)
    text = re.sub(r",[ \t]*\n", "\n", text)
    text = re.sub(r"(?m)^,[ \t]*", "", text)
    return text, hits


def flag_words(text, lex):
    flags = []
    for e in sorted(lex["phrases"] + lex["words"], key=lambda e: -len(e["find"])):
        pat = re.compile(r"\b" + re.escape(e["find"]).replace(r"\ ", r"\s+") + r"\b", re.I)
        n = len(pat.findall(text))
        if n:
            text = pat.sub(" ", text)  # local copy: "delve into" is not counted again as "delve"
            alt = e["replace"] or "(cut it)"
            flags.append(f"{n}x \"{e['find']}\"  maybe: {alt}")
    return flags


def flag_structures(text, lex):
    flags = []
    for s in lex["structures"]:
        try:
            n = len(re.findall(s["regex"], text, re.MULTILINE))
        except re.error:
            continue
        if n:
            flags.append(f"{n}x {s['name']}: {s['fix']}")
    return flags


def run(text, lex):
    text, inv = fix_invisible(text, lex)
    text, typo = fix_typography(text, lex)
    return text, {"fixed": inv + typo, "words": flag_words(text, lex),
                  "structures": flag_structures(text, lex)}


def report(r, out=sys.stderr):
    print("\nCLEAN", file=out)
    for title, key in (("Fixed", "fixed"), ("Stock words (flag only)", "words"),
                       ("Structures (flag only)", "structures")):
        if r[key]:
            print(f"\n  {title}", file=out)
            for line in r[key]:
                print(f"    {line}", file=out)
    if not any(r.values()):
        print("  clean", file=out)
    print("", file=out)


def main():
    ap = argparse.ArgumentParser(description="Clean invisible characters and dashes, flag stock phrasing.")
    ap.add_argument("input", nargs="?", default="-")
    ap.add_argument("-o", "--out")
    ap.add_argument("--check", action="store_true", help="report only, do not print the text")
    args = ap.parse_args()
    raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
    lex = json.load(open(LEX, encoding="utf-8"))
    clean, r = run(raw, lex)
    if args.out:
        open(args.out, "w", encoding="utf-8").write(clean)
    elif not args.check:
        sys.stdout.write(clean)
    report(r)
    sys.exit(1 if any(r.values()) else 0)


def _selftest():
    lex = json.load(open(LEX, encoding="utf-8"))
    family = "👨‍👩‍👧"
    t, r = run(f"A​test — here’s it now. {family} Follow for more", lex)
    assert "​" not in t and " " not in t, t
    assert "—" not in t and "here's" in t, t
    assert family in t, "emoji ZWJ must survive"
    assert any("follow for more" in w.lower() for w in r["words"]), r
    assert "Follow for more" in t, "flags must not rewrite"
    t, r = run("Şu iş — ğüşıöç tamam.", lex)
    assert t == "Şu iş, ğüşıöç tamam.", t
    t, r = run("line one\n— delve into it", lex)
    assert t == "line one\ndelve into it", repr(t)
    assert len(r["words"]) == 1, r["words"]
    scot, tone = "\U0001F3F4\U000E0067\U000E0062\U000E0073\U000E0063\U000E0074\U000E007F", "👍🏽"
    t, r = run(f"{scot} {tone} x\U000E0041y", lex)
    assert scot in t and tone in t and "xy" in t, repr(t)
    print("selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        _selftest()
    else:
        main()
