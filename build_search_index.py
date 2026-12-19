#!/usr/bin/env python3
"""Regenerate assets/search-index.json from entry/*.html (the source of truth).

Why this exists (2026-12-19): the Dec-4 static rebuild shipped
search-index.json as a one-off snapshot (232 posts) and no generator was
ever wired into the publish path. publish_entry.py updated entry/cards/
rss/sitemap/latest on every publish and repair, but never the search
index, so it froze at 2026-12-04 while the site grew to 259 posts.
Site search (/search/, assets/app.js) and score_validator's Korean
keyword->post matching both read this file, so both silently missed
every post published after Dec 4.

This script is the canonical generator. publish_entry.py runs it at the
end of every publish AND every repair (the choke point all KR
publishes pass through); check_site.py verifies the committed index
matches entry/*.html so a stale snapshot fails the pre-deploy check
instead of shipping.

Item schema (unchanged, consumed by assets/app.js):
  {"u": "/entry/<slug>", "t": title, "c": category,
   "d": "2026. 12. 19.", "x": first 4000 chars of body text}
Sorted newest-first by datePublished.

Usage:
  python3 build_search_index.py           # regenerate in place
  python3 build_search_index.py --check   # exit 1 if the file is stale
"""
import argparse
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).parent
BODY_CHARS = 4000


class _EntryContentText(HTMLParser):
    """Text of <div class="entry-content">, script/style excluded.

    Calculators are inline <script> inside entry-content; their code
    must not pollute the search text. Nested divs are depth-tracked.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0          # >0 while inside entry-content
        self.skip = 0           # >0 while inside script/style
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if self.depth == 0:
            if tag == "div" and "entry-content" in dict(attrs).get("class", "").split():
                self.depth = 1
            return
        if tag == "div":
            self.depth += 1
        elif tag in ("script", "style"):
            self.skip += 1

    def handle_endtag(self, tag):
        if self.depth == 0:
            return
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        elif tag == "div":
            self.depth -= 1

    def handle_data(self, data):
        if self.depth > 0 and not self.skip:
            self.parts.append(data)


def _clean(text):
    return re.sub(r"\s+", " ", html.unescape(text or "")).strip()


def _json_ld(text):
    for m in re.finditer(
            r'<script type="application/ld\+json">(.*?)</script>', text, re.S):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "BlogPosting":
            return data
    return {}


def parse_entry(path):
    """One entry/*.html -> (datePublished, index item). Fails loudly."""
    text = path.read_text(encoding="utf-8")
    ld = _json_ld(text)
    title_m = re.search(r'<h1 class="post-title">(.*?)</h1>', text, re.S)
    title = _clean(re.sub(r"<[^>]+>", "", title_m.group(1))) if title_m \
        else _clean(ld.get("headline"))
    category = _clean(ld.get("articleSection"))
    published = (ld.get("datePublished") or "").strip()
    date_m = re.search(r'<time datetime="[^"]*">([^<]*)</time>', text)
    date_disp = _clean(date_m.group(1)) if date_m else ""
    if not date_disp and re.match(r"\d{4}-\d{2}-\d{2}", published):
        y, mo, d = published[:10].split("-")
        date_disp = "%s. %d. %d." % (y, int(mo), int(d))
    parser = _EntryContentText()
    parser.feed(text)
    body = _clean(" ".join(parser.parts))
    missing = [name for name, val in
               (("title", title), ("category", category),
                ("datePublished", published), ("date", date_disp),
                ("body", body)) if not val]
    if missing:
        raise ValueError("%s: missing %s" % (path.name, ",".join(missing)))
    item = {"u": "/entry/" + path.stem, "t": title, "c": category,
            "d": date_disp, "x": body[:BODY_CHARS]}
    return published, item


def build_index(root=ROOT):
    """All entry/*.html -> index items, newest first. No file writes."""
    entry_dir = Path(root) / "entry"
    paths = sorted(entry_dir.glob("*.html"))
    if not paths:
        raise ValueError("no entry/*.html under %s" % entry_dir)
    rows = [parse_entry(p) for p in paths]
    slugs = [it["u"] for _, it in rows]
    if len(set(slugs)) != len(slugs):
        raise ValueError("duplicate entry slugs in %s" % entry_dir)
    rows.sort(key=lambda r: (r[0], r[1]["u"]), reverse=True)
    return [it for _, it in rows]


def render(items):
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))


def out_path(root=ROOT):
    return Path(root) / "assets" / "search-index.json"


def write_index(root=ROOT):
    items = build_index(root)
    text = render(items)
    dest = out_path(root)
    changed = not dest.exists() or dest.read_text(encoding="utf-8") != text
    if changed:
        tmp = dest.with_suffix(".json.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(dest)
    return items, changed


def check_index(root=ROOT):
    """Problems list: [] means the committed index matches entry/*.html."""
    dest = out_path(root)
    if not dest.exists():
        return ["assets/search-index.json missing"]
    try:
        current = json.loads(dest.read_text(encoding="utf-8"))
    except ValueError as e:
        return ["assets/search-index.json is not valid JSON: %s" % e]
    want = build_index(root)
    if current == want:
        return []
    cur_u = [it.get("u") for it in current] if isinstance(current, list) else []
    want_u = [it["u"] for it in want]
    problems = ["assets/search-index.json stale: %d items, entry/*.html "
                "has %d (run build_search_index.py)"
                % (len(cur_u), len(want_u))]
    missing = [u for u in want_u if u not in set(cur_u)]
    extra = [u for u in cur_u if u not in set(want_u)]
    if missing:
        problems.append("  missing from index: %s" % ", ".join(missing[:5]))
    if extra:
        problems.append("  in index but no entry file: %s" % ", ".join(extra[:5]))
    if not missing and not extra:
        problems.append("  same slugs, content/order differs (repaired or "
                        "edited posts not re-indexed)")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true",
                    help="verify only; exit 1 if stale")
    args = ap.parse_args()
    if args.check:
        problems = check_index()
        for p in problems:
            print("FAIL", p)
        if problems:
            return 1
        print("search-index OK: %d entries" % len(build_index()))
        return 0
    items, changed = write_index()
    print(json.dumps({
        "search_index_entries": len(items),
        "newest": {"u": items[0]["u"], "t": items[0]["t"],
                   "d": items[0]["d"]},
        "bytes": len(render(items).encode("utf-8")),
        "changed": changed,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
