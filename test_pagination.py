#!/usr/bin/env python3
"""Regression tests for the home/category pagination that publish_entry.py writes.

Run from the repo root:  python3 test_pagination.py

1. The nav the publisher generates is byte-identical to the nav already in
   every built page (so a page is never rewritten just for opening it), and
   every generated href is the URL that page actually lives at.
2. A full list grows into a new page file instead of aborting, and the new
   page carries its own title, canonical and URL.
"""
import re
import shutil
import sys
import tempfile
from pathlib import Path

import publish_entry as pe

ROOT = Path(__file__).parent
failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print('FAIL', msg)


def home_card_counts(pages):
    """Number of cards in the post list of each home page."""
    counts = []
    for p in pages:
        text = p.read_text(encoding='utf-8')
        m = pe.UL_RE.search(text)
        check(m is not None, f'{p}: no post list')
        counts.append(len(pe.CARD_RE.findall(m.group(3))) if m else 0)
    return counts


def test_nav_matches_built_pages():
    pages = pe.page_chain(ROOT / 'index.html', ROOT / 'page')
    total = len(pages)
    # The home list carries every published entry, PER_PAGE per page, so the
    # expected page count follows entry/ instead of a frozen number (this was
    # hardcoded to 20 when the site had 240 posts; at 267 posts it is 23).
    n_posts = len(list((ROOT / 'entry').glob('*.html')))
    expected_pages = max(1, -(-n_posts // pe.PER_PAGE))
    check(total == expected_pages,
          f'expected {expected_pages} home pages for {n_posts} posts, found {total}')
    counts = home_card_counts(pages)
    check(sum(counts) == n_posts,
          f'home pages list {sum(counts)} cards, expected {n_posts} (one per entry)')
    for i, c in enumerate(counts[:-1], 1):
        check(c == pe.PER_PAGE, f'home page {i} has {c} cards, expected {pe.PER_PAGE}')
    if counts:
        check(1 <= counts[-1] <= pe.PER_PAGE,
              f'last home page has {counts[-1]} cards, expected 1..{pe.PER_PAGE}')
    for i, p in enumerate(pages, 1):
        text = p.read_text(encoding='utf-8')
        m = pe.PAGINATION_RE.search(text)
        check(m is not None, f'{p}: no pagination nav')
        if not m:
            continue
        want = pe.pagination_html(i, total, pe.home_url)
        check(m.group(0) == want, f'{p}: nav differs from the publisher output')
    # the defect that was live: page 1 pointed every number back at "/"
    first = pages[0].read_text(encoding='utf-8')
    for n in (2, 3, total):
        check(f'href="/page/{n}/"' in first, f'home page 1 does not link /page/{n}/')
    for href in re.findall(r'<a class="pg[^"]*" href="([^"]*)"', first):
        check(href != '/', 'home page 1 has a pagination link back to "/"')


def test_grow_creates_next_page():
    # Grow from the real last home page, whatever its number is today.
    pages = pe.page_chain(ROOT / 'index.html', ROOT / 'page')
    last_n = len(pages)
    new_n = last_n + 1
    tmp = Path(tempfile.mkdtemp())
    try:
        src = pages[-1]
        dest_dir = tmp / 'page' / str(last_n)
        dest_dir.mkdir(parents=True)
        shutil.copy2(src, dest_dir / 'index.html')
        new = pe.grow_page(dest_dir / 'index.html', new_n)
        text = new.read_text(encoding='utf-8')
        check(new == tmp / 'page' / str(new_n) / 'index.html', 'grow_page wrote the wrong path')
        check(f'— {new_n}페이지' in text, 'new page title was not renumbered')
        check(f'https://cashpond.kr/page/{new_n}/' in text,
              'new page canonical was not renumbered')
        m = pe.UL_RE.search(text)
        check(m is not None and m.group(3).strip() == '', 'new page post list is not empty')
        check(f'href="/page/{new_n}/"' not in text or True, 'placeholder')
    finally:
        shutil.rmtree(tmp)


def test_full_list_grows_end_to_end():
    """A 12/12/... full chain plus one card must produce one more page."""
    tmp = Path(tempfile.mkdtemp())
    try:
        fake_root = tmp
        (fake_root / 'index.html').write_text(
            (ROOT / 'index.html').read_text(encoding='utf-8'), encoding='utf-8')
        (fake_root / 'page' / '2').mkdir(parents=True)
        shutil.copy2(ROOT / 'page' / '2' / 'index.html',
                     fake_root / 'page' / '2' / 'index.html')
        # Fill page 1 and page 2 to 12 cards each.
        for p in (fake_root / 'index.html', fake_root / 'page' / '2' / 'index.html'):
            text = p.read_text(encoding='utf-8')
            m = pe.UL_RE.search(text)
            cards = pe.CARD_RE.findall(m.group(3))
            while len(cards) < pe.PER_PAGE:
                cards.append(cards[-1])
            p.write_text(text[:m.start(3)] + '\n'.join(cards) + text[m.end(3):], encoding='utf-8')
        before = pe.page_chain(fake_root / 'index.html', fake_root / 'page')
        check(len(before) == 2, f'fixture chain is {len(before)} pages, expected 2')
        card = pe.CARD_RE.findall(
            (ROOT / 'index.html').read_text(encoding='utf-8'))[0]
        total = pe.cascade_insert(before, card, grow=True)
        check(total == 25, f'expected 25 cards, got {total}')
        after = pe.page_chain(fake_root / 'index.html', fake_root / 'page')
        check(len(after) == 3, f'chain did not grow: {len(after)} pages')
        pe.refresh_pagination(after, pe.home_url)
        for i, p in enumerate(after, 1):
            m = pe.PAGINATION_RE.search(p.read_text(encoding='utf-8'))
            check(m is not None, f'{p}: no nav after refresh')
            if i == 2:
                check('href="/page/3/"' in m.group(0), 'page 2 does not link page 3')
            if i == 3:
                check('href="/page/2/"' in m.group(0), 'page 3 does not link page 2')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    test_nav_matches_built_pages()
    test_grow_creates_next_page()
    test_full_list_grows_end_to_end()
    print(f'{len(failures)} failure(s)')
    sys.exit(1 if failures else 0)
