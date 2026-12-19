#!/usr/bin/env python3
"""Tests for build_search_index.py (search-index freeze regression, 2026-12-19).

Run from the repo root: python3 test_search_index.py
"""
import json
import tempfile
from pathlib import Path

import build_search_index as bsi

ENTRY = """<!DOCTYPE html><html lang="ko"><head>
<script type="application/ld+json">{{"@context": "https://schema.org",
"@type": "BlogPosting", "headline": "{title}",
"datePublished": "{published}", "articleSection": "{cat}"}}</script>
</head><body><article class="post">
<h1 class="post-title">{title}</h1>
<p class="post-meta"><span class="by">Money복사기</span><time datetime="{published}">{disp}</time></p>
<div class="entry-content"><h2>{title}</h2><p>{body}</p>
<div class="calc"><script>var secret = "SCRIPTLEAK";</script><p>계산기 안내</p></div>
</div>
<nav class="post-nav"></nav></article></body></html>"""


def make_site(root, posts):
    (root / "entry").mkdir(parents=True)
    (root / "assets").mkdir()
    for slug, title, published, disp in posts:
        (root / "entry" / (slug + ".html")).write_text(
            ENTRY.format(title=title, published=published, disp=disp,
                         cat="세금·연말정산·절세", body=title + " 본문입니다."),
            encoding="utf-8")


def main():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        make_site(root, [
            ("old-post", "옛 글", "2026-12-04T10:00:00+09:00", "2026. 12. 4."),
            ("2026-gift-tax-deduction-calculator", "증여세 계산 2026",
             "2026-12-19T21:58:17+09:00", "2026. 12. 19."),
        ])
        items, changed = bsi.write_index(root)
        assert changed and len(items) == 2, items
        # newest first, schema intact, script body excluded
        assert items[0]["u"] == "/entry/2026-gift-tax-deduction-calculator"
        assert items[0]["t"] == "증여세 계산 2026"
        assert items[0]["c"] == "세금·연말정산·절세"
        assert items[0]["d"] == "2026. 12. 19."
        assert "SCRIPTLEAK" not in items[0]["x"]
        assert "계산기 안내" in items[0]["x"]
        assert bsi.check_index(root) == []
        # idempotent: second write is a no-op
        _, changed2 = bsi.write_index(root)
        assert changed2 is False
        # frozen snapshot (new post dropped) must be caught
        frozen = [it for it in items if "gift-tax" not in it["u"]]
        bsi.out_path(root).write_text(bsi.render(frozen), encoding="utf-8")
        problems = bsi.check_index(root)
        assert problems and "stale" in problems[0], problems
        assert any("gift-tax" in p for p in problems), problems
        # repaired body without re-indexing must be caught too
        bsi.write_index(root)
        p = root / "entry" / "old-post.html"
        p.write_text(p.read_text(encoding="utf-8").replace(
            "옛 글 본문입니다.", "수선된 본문입니다."), encoding="utf-8")
        assert bsi.check_index(root), "repair without re-index not caught"
    print("test_search_index PASS")


if __name__ == "__main__":
    main()
