#!/usr/bin/env python3
"""Static checks for the cashpond.kr build: pagination and internal links.

Run from the repo root, before committing/deploying:

    python3 check_site.py            # pagination + internal link scan
    python3 check_site.py --pagination-only

Exit code 0 = every check passed. Non-zero = the listed defects.

Pagination defects always fail the run. Broken internal links are reported as
warnings (pre-existing content debt) and only fail with --strict-links.
Article date defects are always reported and only fail with --strict-links.

What it checks
1. Pagination (every page that renders a <nav class="pagination">):
   - every page-number/prev/next href resolves to a page file that exists
   - the href points at the page its label says it points at
     (label "2" on the home list must land on /page/2/, not on /)
   - the current page is rendered as <span>, never as a link to itself
   - prev/next step exactly one page in the right direction
2. Internal links: every href="/..." in the built HTML resolves to a file.
3. Search index: assets/search-index.json exactly matches entry/*.html
   (build_search_index.check_index). A stale/frozen index fails the run —
   it shipped frozen at 232/259 posts from Dec 4 to Dec 19, 2026 because
   nothing checked it.
"""
import argparse
import json
from datetime import datetime
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).parent
NAV_RE = re.compile(r'<nav class="pagination"[^>]*>(.*?)</nav>', re.S)
LINK_RE = re.compile(r'<a class="pg[^"]*"\s+href="([^"]*)"[^>]*>(.*?)</a>', re.S)
CUR_RE = re.compile(r'<span class="pg current"[^>]*>(.*?)</span>', re.S)
HREF_RE = re.compile(r'href="([^"]*)"')
JSONLD_RE = re.compile(
    r'<script\b(?=[^>]*\btype\s*=\s*["\']application/ld\+json["\'])[^>]*>(.*?)</script\s*>',
    re.I | re.S)

# A list page -> the URL path its page 1 lives at, and the path pattern for page N.
LISTS = []


def discover_lists():
    """(page_file, list_base_url, n) for every list page in the build."""
    out = []

    def add(base_url, directory):
        first = directory / 'index.html'
        if not first.exists():
            return
        out.append((first, base_url, 1))
        pdir = directory / 'page'
        if pdir.is_dir():
            for d in pdir.iterdir():
                if d.is_dir() and d.name.isdigit() and (d / 'index.html').exists():
                    out.append((d / 'index.html', base_url, int(d.name)))

    add('/', ROOT)
    for sub in ('category', 'tag'):
        base = ROOT / sub
        if not base.is_dir():
            continue
        for d in sorted(base.iterdir()):
            if d.is_dir() and (d / 'index.html').exists():
                add(f'/{sub}/{d.name}/', d)
    return out


def expected_href(url_path, n):
    """The href that page n of this list must be reachable at."""
    if n == 1:
        return url_path
    m = re.match(r'^(.*/)page/\d+/$', url_path)
    if m:
        return f'{m.group(1)}page/{n}/'
    return f'{url_path}page/{n}/'


def resolve(href, base_url):
    """Map an href onto the file that would serve it."""
    path = unquote(urlparse(href).path)
    if not path.startswith('/'):
        return None
    p = ROOT / path.lstrip('/')
    if path.endswith('/'):
        return p / 'index.html'
    if p.is_file():
        return p
    if (p.with_suffix('.html')).is_file():
        return p.with_suffix('.html')
    if (p / 'index.html').is_file():
        return p / 'index.html'
    return None


def check_pagination():
    problems = []
    lists = discover_lists()
    checked = 0
    for page_file, list_base, n in lists:
        text = page_file.read_text(encoding='utf-8')
        m = NAV_RE.search(text)
        if not m:
            continue
        checked += 1
        rel = page_file.relative_to(ROOT)
        # total pages in this list
        pdir = (ROOT / list_base.strip('/')) if list_base != '/' else ROOT
        total = 1
        if (pdir / 'page').is_dir():
            total = 1 + sum(
                1 for d in (pdir / 'page').iterdir()
                if d.is_dir() and d.name.isdigit() and (d / 'index.html').exists()
            )
        currents = CUR_RE.findall(m.group(1))
        if len(currents) != 1 or currents[0].strip() != str(n):
            problems.append(f'{rel}: current marker is {currents!r}, expected ["{n}"]')
        links = LINK_RE.findall(m.group(1))
        for href, label in links:
            label = re.sub(r'<[^>]+>', '', label).strip()
            target = resolve(href, list_base)
            if target is None or not target.exists():
                problems.append(f'{rel}: "{label}" -> {href} does not resolve to a file')
                continue
            # Which page number does that file represent?
            tf = target.relative_to(ROOT).as_posix()
            if label == '이전':
                want = n - 1
                if want < 1:
                    problems.append(f'{rel}: "이전" on page 1')
                    continue
            elif label == '다음':
                want = n + 1
                if want > total:
                    problems.append(f'{rel}: "다음" on last page ({total})')
                    continue
            elif label.isdigit():
                want = int(label)
                if want == n:
                    problems.append(f'{rel}: page {want} is linked to itself')
                    continue
            else:
                continue
            exp = expected_href(list_base, want)
            if unquote(href) != unquote(exp):
                problems.append(
                    f'{rel}: "{label}" -> {unquote(href)}, expected {unquote(exp)}')
        # page 1 must not be linked by its own label either
    return checked, problems


def check_internal_links():
    problems = []
    files = [ROOT / 'index.html']
    for sub in ('page', 'category', 'tag', 'entry'):
        base = ROOT / sub
        if base.is_dir():
            files += sorted(base.rglob('index.html')) if sub != 'entry' else sorted(base.glob('*.html'))
    checked = 0
    for f in files:
        if not f.exists():
            continue
        text = f.read_text(encoding='utf-8')
        for href in set(HREF_RE.findall(text)):
            parsed = urlparse(href)
            own = parsed.netloc.lower() in ('cashpond.kr', 'www.cashpond.kr')
            if not ((href.startswith('/') and not href.startswith('//'))
                    or (parsed.scheme in ('http', 'https') and own)
                    or (href.startswith('//') and own)):
                continue
            checked += 1
            target = resolve(href, '/')
            if target is None or not target.is_file():
                problems.append(f'{f.relative_to(ROOT)}: broken href {href}')
    return checked, problems


def check_article_dates():
    checked, problems = 0, []
    entry = ROOT / 'entry'
    if not entry.is_dir():
        return checked, problems
    for f in sorted(entry.glob('*.html')):
        for raw in JSONLD_RE.findall(f.read_text(encoding='utf-8')):
            try:
                pending = [json.loads(raw)]
            except json.JSONDecodeError as exc:
                problems.append(f'{f.relative_to(ROOT)}: invalid JSON-LD ({exc.msg})')
                continue
            while pending:
                node = pending.pop()
                if isinstance(node, list):
                    pending.extend(node)
                elif isinstance(node, dict):
                    types = node.get('@type', [])
                    types = [types] if isinstance(types, str) else types
                    if isinstance(types, list) and any(
                            t in ('Article', 'BlogPosting') for t in types):
                        checked += 1
                        published = node.get('datePublished')
                        valid = False
                        if isinstance(published, str) and published.strip():
                            try:
                                datetime.fromisoformat(
                                    published.strip().replace('Z', '+00:00'))
                                valid = True
                            except ValueError:
                                valid = False
                        if not valid:
                            problems.append(
                                f'{f.relative_to(ROOT)}: {types!r} missing/invalid datePublished {published!r}')
                    pending.extend(node.values())
    return checked, problems


def check_search_index():
    import build_search_index
    return build_search_index.check_index(ROOT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pagination-only', action='store_true')
    ap.add_argument('--strict-links', action='store_true')
    args = ap.parse_args()
    n_pages, pag_problems = check_pagination()
    print(f'pagination: {n_pages} list pages checked, {len(pag_problems)} problem(s)')
    for p in pag_problems:
        print('  FAIL', p)
    link_problems = []
    if not args.pagination_only:
        n_links, link_problems = check_internal_links()
        level = 'problem(s)' if args.strict_links else 'warning(s)'
        print(f'internal links: {n_links} hrefs checked, {len(link_problems)} {level}')
        for p in link_problems[:40]:
            print('  WARN' if not args.strict_links else '  FAIL', p)
    n_articles, date_problems = check_article_dates()
    level = 'problem(s)' if args.strict_links else 'warning(s)'
    print(f'JSON-LD dates: {n_articles} articles checked, {len(date_problems)} {level}')
    for p in date_problems[:40]:
        print('  WARN' if not args.strict_links else '  FAIL', p)
    search_problems = []
    if not args.pagination_only:
        search_problems = check_search_index()
        print(f'search-index: {len(search_problems)} problem(s)')
        for p in search_problems:
            print('  FAIL', p)
    if (pag_problems or search_problems or
            (args.strict_links and (link_problems or date_problems))):
        return 1
    print('OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
