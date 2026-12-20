#!/usr/bin/env python3
"""Publish one gate-passed prepared fragment as a static entry on cashpond.kr.

Fits the existing nydds/cashpond-site static structure (no new templates):
  entry/<slug>.html            flat file, same as the existing 232 posts
  index.html + page/2..N       12 cards per page, full cascade on insert
  category/<cat>/ + page/2..M  same cascade within the category
  rss.xml                      newest-first, capped at 30 items
  sitemap.xml                  new <url> + home/latest/category lastmod refresh
  build_latest.py              run at the end (also refreshes its TODAY stamp)
  build_search_index.py        run at the end: assets/search-index.json is
                               regenerated from entry/*.html on EVERY publish
                               and repair (2026-12-19; before this it was a
                               frozen Dec-4 snapshot, 232 of 259 posts)

Usage:
  python3 publish_entry.py --fragment <prepared.html> --slug <slug> \
      --title <title> --category <category> --hero <local.jpg> [--hero-name <name>]

  --repair (2026-12-16): replace an ALREADY-PUBLISHED entry in place —
  same slug/title/category required, datePublished + post-meta date +
  prev/next nav + related section preserved verbatim, dateModified
  bumped. Cards are replaced in place (no cascade insert), the RSS
  item (if still in the top 30) gets the new body with its original
  pubDate, sitemap entry lastmod is refreshed, latest.html rebuilt,
  search-index.json regenerated (repaired body must be searchable).
  Nothing is added: no new card, RSS item, or sitemap URL, so a repair
  can never masquerade as a new publish. Without --repair an existing
  slug still hard-fails (slug collision), exactly as before.

  --slug: file name without .html, e.g. 의료관리사-자격-및-인력-기준-실무-가이드
  --hero: local JPEG to copy into assets/images/ (md5[:16].jpg by default)
  --hero-name: override the assets file name (default: md5[:16] of the bytes + .jpg)

Prints a JSON summary on stdout. Exits non-zero on any inconsistency
(missing template piece, slug collision, >1 post-list in a page, new page
needed by the cascade, XML parse failure, ...). Run from the repo root.
"""
import argparse
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlparse
from xml.etree import ElementTree as ET

ROOT = Path(__file__).parent
KST = timezone(timedelta(hours=9))
SITE = "https://cashpond.kr"
ADS_CLIENT = "ca-pub-9195074800454776"
AUTHOR = "Money복사기"
PER_PAGE = 12
RSS_CAP = 30

CARD_RE = re.compile(r'<li class="card">.*?</li>', re.S)
UL_RE = re.compile(r'(<ul class="post-list">)(\s*)(.*?)(\s*)(</ul>)', re.S)
ITEM_RE = re.compile(r'  <item>.*?\n  </item>', re.S)
PAGINATION_RE = re.compile(r'<nav class="pagination"[^>]*>.*?</nav>', re.S)


def fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def excerpt_of(fragment, limit=200):
    m = re.search(r'<p[^>]*>(.*?)</p>', fragment, re.S)
    text = re.sub(r'<[^>]+>', '', m.group(1)) if m else ''
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) > limit:
        text = text[:limit] + '…'
    return text


_SCRIPT_STYLE_RE = re.compile(r'(<(?:script|style)\b[^>]*>.*?</(?:script|style)>)',
                              re.S | re.I)

# English writer-meta that must never reach a published entry (B90019 leak).
META_LEAK_MARKERS = ('Structure & Calculation Walkthrough',
                     'Structure &amp; Calculation Walkthrough',
                     'Optimization Tip:')


def amp_escape(fragment):
    # Bare & (only in the Pexels query string) -> &amp;; leave entities alone.
    # NEVER touch <script>/<style> bodies: escaping && to &amp;&amp; there is
    # a SyntaxError that kills the inline calculator (B90019/20/22, 2026-12-14).
    parts = _SCRIPT_STYLE_RE.split(fragment)
    for i, part in enumerate(parts):
        if i % 2 == 0:  # outside script/style
            parts[i] = re.sub(
                r'&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)',
                '&amp;', part)
    return ''.join(parts)


# Link-spam hard gate (2026-12-17, ORDER SURI-BENCHMARK-FIXES-20261217-01).
# The Dec-4 static rebuild imported Tistory bodies verbatim and shipped
# posts with 199-323 external anchors (one anchor per number), bypassing
# the draft-lane link gate. publish_entry is the choke point every KR
# publish/repair passes through, so the cap lives here too: >15 external
# anchors or >10 distinct external URLs refuses the publish. Citation
# anchors (data-cite="1") are exempt, matching link_sanitizer.
_LINK_SPAM_MAX_TOTAL = 15
_LINK_SPAM_MAX_UNIQUE = 10
_LINK_INTERNAL_SUBSTR = ("cashpond.kr", "blogspot.com", "nydds.tistory.com")
_ANCHOR_TAG_RE = re.compile(r"<a\b[^>]*>", re.IGNORECASE)
_HREF_ATTR_RE = re.compile(r'href\s*=\s*["\'](https?://[^"\']+)["\']',
                           re.IGNORECASE)


def link_spam_guard(fragment):
    """Fail closed on external-link spam in a publish fragment."""
    urls = []
    for tag in _ANCHOR_TAG_RE.findall(fragment):
        if 'data-cite="1"' in tag or "data-cite='1'" in tag:
            continue
        m = _HREF_ATTR_RE.search(tag)
        if not m:
            continue
        url = m.group(1)
        if any(dom in url.lower() for dom in _LINK_INTERNAL_SUBSTR):
            continue
        urls.append(url)
    if len(urls) > _LINK_SPAM_MAX_TOTAL or \
            len(set(urls)) > _LINK_SPAM_MAX_UNIQUE:
        fail(f"EXTERNAL_LINK_SPAM: external={len(urls)}/"
             f"{_LINK_SPAM_MAX_TOTAL} unique={len(set(urls))}/"
             f"{_LINK_SPAM_MAX_UNIQUE} — refusing to publish "
             f"(run link_sanitizer first)")
    return len(urls), len(set(urls))


def enc_url(path):
    return SITE + quote(path)


def card_html(slug_raw, title, category, hero_name, excerpt, date_ko):
    return (
        '<li class="card">\n'
        f'  <a class="card-thumb" href="/entry/{slug_raw}"><img src="/assets/images/{hero_name}" alt="" loading="lazy" width="480" height="320"/></a>\n'
        '  <div class="card-body">\n'
        f'    <a class="card-cat" href="/category/{category}/">{html.escape(category)}</a>\n'
        f'    <h2 class="card-title"><a href="/entry/{slug_raw}">{html.escape(title)}</a></h2>\n'
        f'    <p class="card-excerpt">{html.escape(excerpt)}</p>\n'
        f'    <p class="card-meta">{date_ko}</p>\n'
        '  </div>\n'
        '</li>'
    )


def cascade_insert(page_files, new_card, grow=False):
    """Insert new_card at the top of the first page, cascading 12/page.

    With grow=True a list that is already full gets extra page files cloned
    from its last page instead of aborting.
    """
    pages = []
    all_cards = [new_card]
    for p in page_files:
        text = p.read_text(encoding='utf-8')
        m = UL_RE.search(text)
        if not m:
            fail(f'no <ul class="post-list"> in {p}')
        if len(UL_RE.findall(text)) != 1:
            fail(f'multiple <ul class="post-list"> in {p}')
        all_cards.extend(CARD_RE.findall(m.group(3)))
        pages.append((p, text, m))
    needed = -(-len(all_cards) // PER_PAGE)
    if needed > len(pages) and not grow:
        fail(f'cascade needs a new page: {len(all_cards)} cards, {len(pages)} pages')
    while len(pages) < needed:
        new_path = grow_page(pages[-1][0], len(pages) + 1)
        text = new_path.read_text(encoding='utf-8')
        m = UL_RE.search(text)
        if not m:
            fail(f'grown page has no <ul class="post-list">: {new_path}')
        pages.append((new_path, text, m))
    for i, (p, text, m) in enumerate(pages):
        chunk = all_cards[i * PER_PAGE:(i + 1) * PER_PAGE]
        # keep the original whitespace around the list
        new_text = text[:m.start(2)] + m.group(2) + '\n'.join(chunk) + m.group(4) + text[m.end(4):]
        p.write_text(new_text, encoding='utf-8')
    return len(all_cards)


def grow_page(last_page, new_n):
    """Clone the last page of a list into page new_n with an empty post list.

    Page 1 lives at <list>/index.html (home root or category/<name>/);
    pages 2+ live at <list>/page/<n>/index.html. Growing from page 1
    (2026-12-20 fix: a category reaching its 13th post crashed here on
    int(category-name)) must create <list>/page/<new_n>/ and retitle.
    """
    src = last_page.read_text(encoding='utf-8')
    if last_page.parent.name.isdigit() and last_page.parent.parent.name == 'page':
        prev_n = int(last_page.parent.name)
        src = src.replace(f'— {prev_n}페이지', f'— {new_n}페이지')
        src = src.replace(f'/page/{prev_n}/', f'/page/{new_n}/')
        dest = last_page.parent.parent / str(new_n) / 'index.html'
    else:
        src = re.sub(r'(<title>[^<]*?)( — 머니 저수지)?</title>',
                     rf'\g<1> — {new_n}페이지</title>', src, count=1)
        dest = last_page.parent / 'page' / str(new_n) / 'index.html'
    src = UL_RE.sub(lambda m: m.group(1) + m.group(4) + m.group(5), src, count=1)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(src, encoding='utf-8')
    return dest


def pagination_html(cur, total, url_for):
    """The pagination nav for page cur of total. Same markup as build_site.py."""
    if total <= 1:
        return ''

    def link(n, label=None, cls=''):
        label = label or str(n)
        if n == cur:
            return f'<span class="pg current" aria-current="page">{label}</span>'
        return f'<a class="pg {cls}" href="{url_for(n)}">{label}</a>'

    parts = []
    if cur > 1:
        parts.append(link(cur - 1, '이전'))
    start = max(1, cur - 2)
    end = min(total, cur + 2)
    if start > 1:
        parts.append(link(1))
        if start > 2:
            parts.append('<span class="pg gap">…</span>')
    for n in range(start, end + 1):
        parts.append(link(n))
    if end < total:
        if end < total - 1:
            parts.append('<span class="pg gap">…</span>')
        parts.append(link(total))
    if cur < total:
        parts.append(link(cur + 1, '다음'))
    return '<nav class="pagination" aria-label="페이지 이동">' + ''.join(parts) + '</nav>'


def refresh_pagination(pages, url_for):
    """Rewrite every page's pagination nav so it matches its real position.

    url_for(n) is the URL of page n of this list (page 1 included), e.g.
    '/' -> '/page/2/' for home or '/category/X/' -> '/category/X/page/2/'.
    """
    total = len(pages)
    for i, p in enumerate(pages, 1):
        text = p.read_text(encoding='utf-8')
        nav = pagination_html(i, total, url_for)
        if not nav:
            if PAGINATION_RE.search(text):
                p.write_text(PAGINATION_RE.sub('', text, count=1), encoding='utf-8')
            continue
        if not PAGINATION_RE.search(text):
            # Page 1 of a list that just grew past one page has no nav
            # yet (2026-12-20 fix): insert it after the post list.
            m = UL_RE.search(text)
            if not m:
                fail(f'no pagination nav or post list in {p}')
            p.write_text(text[:m.end()] + '\n' + nav + text[m.end():],
                         encoding='utf-8')
            continue
        new_text = PAGINATION_RE.sub(lambda m: nav, text, count=1)
        if new_text != text:
            p.write_text(new_text, encoding='utf-8')


def home_url(n):
    return '/' if n == 1 else f'/page/{n}/'


def category_url(category, n):
    base = f'/category/{category}/'
    return base if n == 1 else f'{base}page/{n}/'


def page_chain(first, subdir):
    pages = [first]
    if subdir.is_dir():
        pages += sorted(
            (d / 'index.html' for d in subdir.iterdir() if d.is_dir() and d.name.isdigit()),
            key=lambda p: int(p.parent.name),
        )
    return [p for p in pages if p.exists()]


def _hero_refs(text):
    return re.findall(r'/assets/images/([A-Za-z0-9_.\-]+\.jpg)', text)


def hero_used_by_other_entry(root, hero_name, slug):
    """Slug of another entry already using this hero file, else None.

    EN-DEFENSE 2026-12-05 (NOTE PICKLE-SERVER-AUDIT-REPLY-20261205-01):
    the site itself is the hero registry — every published entry embeds
    its hero as /assets/images/<md5>.jpg, and the hero asset name IS its
    md5. A hero file referenced by two entries is the 2026-12-04
    duplicate-hero accident (Pexels 6693664 on two en.cashpond.kr posts)
    by definition. Same-slug re-publish is impossible (slug collision
    check runs first), so any hit here is a real clash.
    """
    entry_dir = Path(root) / 'entry'
    if not entry_dir.is_dir():
        return None
    for p in sorted(entry_dir.glob('*.html')):
        if p.stem == slug:
            continue
        try:
            text = p.read_text(encoding='utf-8')
        except OSError:
            continue
        if hero_name in _hero_refs(text):
            return p.stem
    return None


def run_search_index():
    """Regenerate assets/search-index.json from entry/*.html.

    The index froze at the Dec-4 snapshot (232 posts) because no publish
    path ever rewrote it; this is now part of both publish and repair so
    the frozen-snapshot failure cannot recur silently. Fail loudly: a
    publish whose search index did not move is not a finished publish.
    """
    r = subprocess.run([sys.executable, 'build_search_index.py'], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        fail('build_search_index.py failed')
    return r.stdout.strip()


def repair_main(args):
    """Replace an already-published entry in place (see module docstring).

    Fail-closed: every parse/validation runs BEFORE any file is written,
    so a rejected repair leaves the tree untouched. The caller
    (p2_publish_tick --repair) additionally whitelists the resulting
    git diff before committing, and rolls the tree back on any failure.
    """
    slug, title, category = args.slug, args.title, args.category
    entry_path = ROOT / 'entry' / f'{slug}.html'
    if not entry_path.exists():
        fail(f'repair target does not exist: {entry_path} '
             '(repair replaces, never creates)')
    old = entry_path.read_text(encoding='utf-8')

    def _need(pattern, what, flags=re.S):
        m = re.search(pattern, old, flags)
        if not m:
            fail(f'repair: {what} not found in existing {entry_path}')
        return m

    old_title = html.unescape(_need(
        r'<h1 class="post-title">(.*?)</h1>', 'post-title').group(1))
    if old_title != title:
        fail(f'repair title mismatch: existing {old_title!r} != --title {title!r}')
    old_cat = _need(r'<nav class="breadcrumb">.*?<a href="/category/(.*?)/">',
                    'breadcrumb category').group(1)
    if html.unescape(old_cat) != category:
        fail(f'repair category mismatch: existing {old_cat!r} != --category {category!r}')
    date_published = _need(r'"datePublished":\s*"([^"]+)"',
                           'datePublished').group(1)
    meta_m = _need(r'<time datetime="([^"]+)">([^<]+)</time>', 'post-meta time')
    meta_dt, date_ko = meta_m.group(1), meta_m.group(2)
    nav_html = _need(r'<nav class="post-nav">.*?</nav>', 'post-nav').group(0)
    related_html = _need(r'<section class="related">.*?</section>',
                         'related section').group(0)
    hero_old_m = re.search(
        r'property="og:image" content="[^"]*/assets/images/([^"]+)"', old)
    hero_old = hero_old_m.group(1) if hero_old_m else None

    now = datetime.now(KST)
    iso = now.strftime('%Y-%m-%dT%H:%M:%S+09:00')

    fragment_raw = Path(args.fragment).read_text(encoding='utf-8')
    _first_img = re.search(r'<img[^>]*src="([^"]+)"', fragment_raw)
    _first_src = (_first_img.group(1).replace('&amp;', '&')
                  if _first_img else None)
    hero_figure_omitted = bool(args.hero_src and _first_src
                               and args.hero_src == _first_src)
    fragment = amp_escape(fragment_raw)
    for _marker in META_LEAK_MARKERS:
        if _marker in fragment:
            fail(f'English meta leak in fragment: {_marker!r} — refusing to publish')
    link_spam_guard(fragment)
    excerpt = excerpt_of(fragment)
    if not excerpt:
        fail('could not extract an excerpt (no <p> in fragment)')

    hero_bytes = Path(args.hero).read_bytes()
    if hero_bytes[:3] != b'\xff\xd8\xff':
        fail('hero is not a JPEG')
    hero_name = args.hero_name or (hashlib.md5(hero_bytes).hexdigest()[:16] + '.jpg')
    # hero_used_by_other_entry already skips this slug, so reusing the
    # post's own hero is fine and any hit is a real cross-post clash.
    clash = hero_used_by_other_entry(ROOT, hero_name, slug)
    if clash:
        fail(f'hero already used by another post: {hero_name} in entry/{clash}.html')
    hero_dest = ROOT / 'assets' / 'images' / hero_name
    if hero_dest.exists() and hero_dest.read_bytes() != hero_bytes:
        fail(f'hero name collision with different bytes: {hero_dest}')

    index_text = (ROOT / 'index.html').read_text(encoding='utf-8')
    header = re.search(r'<header class="site-header">.*?</header>', index_text, re.S)
    footer = re.search(r'<footer class="site-footer">.*?</footer>', index_text, re.S)
    if not header or not footer:
        fail('header/footer not found in index.html')
    header, footer = header.group(0), footer.group(0)

    esc_title = html.escape(title, quote=True)
    json_ld = {
        '@context': 'https://schema.org',
        '@type': 'BlogPosting',
        'mainEntityOfPage': {'@type': 'WebPage', '@id': enc_url('/entry/' + slug)},
        'headline': title,
        'url': enc_url('/entry/' + slug),
        'datePublished': date_published,
        'dateModified': iso,
        'author': {'@type': 'Person', 'name': AUTHOR},
        'publisher': {'@type': 'Organization', 'name': '머니 저수지'},
        'articleSection': category,
        'image': f'{SITE}/assets/images/{hero_name}',
    }
    hero_figure = ('' if hero_figure_omitted else
                   f'<figure class="hero"><img src="/assets/images/{hero_name}" '
                   f'alt="{esc_title}" width="1200" height="630"/></figure>')
    # Template mirrors main()'s entry template; keep the two in sync.
    # Differences are exactly the preserved fields: datePublished,
    # post-meta datetime/date, post-nav, related section.
    entry_html = f'''<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{esc_title}</title>
<meta name="description" content="{html.escape(excerpt, quote=True)}"/>
<meta property="og:type" content="website"/>
<meta property="og:site_name" content="머니 저수지"/>
<meta property="og:title" content="{esc_title}"/>
<meta property="og:description" content="{html.escape(excerpt, quote=True)}"/>
<meta property="og:url" content="{enc_url('/entry/' + slug)}"/>
<meta property="og:image" content="{SITE}/assets/images/{hero_name}"/>
<meta name="twitter:card" content="summary_large_image"/>
<meta name="twitter:title" content="{esc_title}"/>
<meta name="twitter:description" content="{html.escape(excerpt, quote=True)}"/>
<meta name="twitter:image" content="{SITE}/assets/images/{hero_name}"/>
<link rel="icon" href="https://cashpond.kr/favicon.ico" sizes="any"/>
<link rel="icon" type="image/png" href="https://cashpond.kr/assets/favicon.png"/>
<link rel="canonical" href="{enc_url('/entry/' + slug)}"/>
<link rel="alternate" type="application/rss+xml" title="머니 저수지" href="/rss.xml"/>
<link rel="stylesheet" href="/assets/style.css"/>
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADS_CLIENT}" crossorigin="anonymous"></script>
<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>
</head>
<body class="single">
<a class="skip" href="#main">본문 바로가기</a>
{header}
<main id="main" class="wrap">
<article class="post">
  <nav class="breadcrumb"><a href="/">홈</a> › <a href="/category/{category}/">{html.escape(category)}</a></nav>
  <h1 class="post-title">{html.escape(title)}</h1>
  <p class="post-meta"><span class="by">{AUTHOR}</span><time datetime="{meta_dt}">{date_ko}</time></p>
  <div class="ad-slot" data-ad-label="post-top"><!-- AdSense manual slot: <ins class="adsbygoogle" style="display:block" data-ad-client="{ADS_CLIENT}" data-ad-slot="SLOT_ID" data-ad-format="auto" data-full-width-responsive="true"></ins><script>(adsbygoogle=window.adsbygoogle||[]).push({{}});</script> --></div>
  {hero_figure}
  <div class="entry-content">{fragment}</div>
  <div class="ad-slot" data-ad-label="post-bottom"><!-- AdSense manual slot: <ins class="adsbygoogle" style="display:block" data-ad-client="{ADS_CLIENT}" data-ad-slot="SLOT_ID" data-ad-format="auto" data-full-width-responsive="true"></ins><script>(adsbygoogle=window.adsbygoogle||[]).push({{}});</script> --></div>
  {nav_html}
  {related_html}
</article>
</main>
{footer}
<script src="/assets/app.js" defer></script>
</body>
</html>
'''

    # Cards in place: same position, new hero/excerpt, original date.
    card = card_html(slug, title, category, hero_name, excerpt, date_ko)
    card_writes = []  # (path, new_text)
    cards_replaced = {}
    for label, chain in (
            ('home', page_chain(ROOT / 'index.html', ROOT / 'page')),
            ('category', page_chain(ROOT / 'category' / category / 'index.html',
                                    ROOT / 'category' / category / 'page'))):
        n_chain = 0
        for p in chain:
            text = p.read_text(encoding='utf-8')
            hits = [c for c in CARD_RE.findall(text)
                    if f'href="/entry/{slug}"' in c]
            if not hits:
                continue
            new_text = text
            for hit in hits:
                new_text = new_text.replace(hit, card, 1)
                n_chain += 1
            card_writes.append((p, new_text))
        cards_replaced[label] = n_chain
        if n_chain == 0:
            fail(f'repair: no {label} card found for /entry/{slug} '
                 '(refusing partial repair)')

    # RSS: update the existing item's body in place, original pubDate
    # kept, channel dates untouched. Absent (aged out of top 30) ->
    # leave the feed alone; re-adding would bump it like a new post.
    rss_text = (ROOT / 'rss.xml').read_text(encoding='utf-8')
    rss_new, rss_updated = rss_text, False
    for it in ITEM_RE.findall(rss_text):
        link_m = re.search(r'<link>(.*?)</link>', it, re.S)
        if not link_m:
            continue
        if unquote(urlparse(html.unescape(link_m.group(1))).path) != '/entry/' + slug:
            continue
        new_it, n = re.subn(
            r'<description>.*?</description>',
            lambda m: f'<description>{html.escape(fragment_raw)}</description>',
            it, count=1, flags=re.S)
        if n != 1:
            fail('repair: RSS item has no <description> to replace')
        rss_new = rss_text.replace(it, new_it, 1)
        rss_updated = True
        break
    if rss_updated:
        ET.fromstring(rss_new.encode('utf-8'))

    # Sitemap: refresh this entry's lastmod only; never add a second URL.
    sm_text = (ROOT / 'sitemap.xml').read_text(encoding='utf-8')
    sm_new, n = re.subn(
        r'(<url><loc>' + re.escape(enc_url('/entry/' + slug)) +
        r'</loc>)<lastmod>[^<]*</lastmod>',
        r'\g<1>' + f'<lastmod>{iso}</lastmod>', sm_text, count=1)
    if n != 1:
        fail(f'repair: sitemap entry not found for /entry/{slug}')
    ET.fromstring(sm_new.encode('utf-8'))

    # All validation passed — now write.
    hero_dest.write_bytes(hero_bytes)
    entry_path.write_text(entry_html, encoding='utf-8')
    for p, new_text in card_writes:
        p.write_text(new_text, encoding='utf-8')
    if rss_updated:
        (ROOT / 'rss.xml').write_text(rss_new, encoding='utf-8')
    (ROOT / 'sitemap.xml').write_text(sm_new, encoding='utf-8')

    # latest.html embeds the newest cards; rebuild so a repaired card
    # does not go stale there. TODAY stamp is NOT touched (not a publish).
    r = subprocess.run([sys.executable, 'build_latest.py'], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        fail('build_latest.py failed')
    search_index = run_search_index()

    print(json.dumps({
        'repair': True,
        'entry': str(entry_path.relative_to(ROOT)),
        'url': enc_url('/entry/' + slug),
        'hero': f'assets/images/{hero_name}',
        'hero_old': f'assets/images/{hero_old}' if hero_old else None,
        'hero_figure': ('omitted (first body photo == hero-src)'
                        if hero_figure_omitted else 'emitted'),
        'datePublished': date_published,
        'dateModified': iso,
        'cards_replaced': cards_replaced,
        'rss_updated': rss_updated,
        'sitemap_lastmod': iso,
        'build_latest': r.stdout.strip(),
        'search_index': search_index,
    }, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fragment', required=True)
    ap.add_argument('--slug', required=True)
    ap.add_argument('--title', required=True)
    ap.add_argument('--category', required=True)
    ap.add_argument('--hero', required=True)
    ap.add_argument('--hero-name', default=None)
    ap.add_argument('--hero-src', default=None,
                    help='URL of the hero image as it appears in the fragment; '
                    'when it equals the fragment first <img> src, the top hero '
                    '<figure> is omitted (og:image stays) so the same photo '
                    'does not appear twice at the top')
    ap.add_argument('--repair', action='store_true',
                    help='replace an already-published entry in place '
                    '(same slug/title/category; dates/nav/related preserved)')
    args = ap.parse_args()

    slug = args.slug
    title = args.title
    category = args.category
    if '/' in slug or slug.endswith('.html'):
        fail('slug must be a plain file name without / or .html')
    if args.repair:
        repair_main(args)
        return
    entry_path = ROOT / 'entry' / f'{slug}.html'
    if entry_path.exists():
        fail(f'slug collision: {entry_path} already exists')

    now = datetime.now(KST)
    iso = now.strftime('%Y-%m-%dT%H:%M:%S+09:00')
    rfc = format_datetime(now)
    date_ko = f'{now.year}. {now.month}. {now.day}.'
    slug_enc = quote('/entry/' + slug)

    fragment_raw = Path(args.fragment).read_text(encoding='utf-8')
    # Part 2 (B638 D2): omit the top hero <figure> when the hero IS the
    # fragment's first photo — og:image / JSON-LD image stay untouched.
    _first_img = re.search(r'<img[^>]*src="([^"]+)"', fragment_raw)
    _first_src = (_first_img.group(1).replace('&amp;', '&')
                  if _first_img else None)
    hero_figure_omitted = bool(args.hero_src and _first_src
                               and args.hero_src == _first_src)
    fragment = amp_escape(fragment_raw)  # entry page only; RSS escapes the raw one
    for _marker in META_LEAK_MARKERS:
        if _marker in fragment:
            fail(f'English meta leak in fragment: {_marker!r} — refusing to publish')
    link_spam_guard(fragment)
    excerpt = excerpt_of(fragment)
    if not excerpt:
        fail('could not extract an excerpt (no <p> in fragment)')

    hero_bytes = Path(args.hero).read_bytes()
    if hero_bytes[:3] != b'\xff\xd8\xff':
        fail('hero is not a JPEG')
    hero_name = args.hero_name or (hashlib.md5(hero_bytes).hexdigest()[:16] + '.jpg')
    clash = hero_used_by_other_entry(ROOT, hero_name, slug)
    if clash:
        fail(f'hero already used by another post: {hero_name} in entry/{clash}.html')
    hero_dest = ROOT / 'assets' / 'images' / hero_name
    if hero_dest.exists() and hero_dest.read_bytes() != hero_bytes:
        fail(f'hero name collision with different bytes: {hero_dest}')
    hero_dest.write_bytes(hero_bytes)

    index_text = (ROOT / 'index.html').read_text(encoding='utf-8')
    header = re.search(r'<header class="site-header">.*?</header>', index_text, re.S)
    footer = re.search(r'<footer class="site-footer">.*?</footer>', index_text, re.S)
    if not header or not footer:
        fail('header/footer not found in index.html')
    header, footer = header.group(0), footer.group(0)

    # Newest existing posts from RSS (newest-first) for prev/related links.
    rss_text = (ROOT / 'rss.xml').read_text(encoding='utf-8')
    items = ITEM_RE.findall(rss_text)
    if not items:
        fail('no <item> in rss.xml')
    parsed = []
    for it in items:
        t = re.search(r'<title>(.*?)</title>', it, re.S).group(1)
        l = re.search(r'<link>(.*?)</link>', it, re.S).group(1)
        c = re.search(r'<category>(.*?)</category>', it, re.S)
        parsed.append({
            'title': html.unescape(t),
            'path': unquote(urlparse(html.unescape(l)).path),
            'category': html.unescape(c.group(1)) if c else '',
        })
    prev = parsed[0]
    related = [p for p in parsed if p['category'] == category][:4]
    related_source = 'rss'
    if len(related) < 4:
        # RSS is capped at 30 items: a category that fell out of the
        # window has older posts only on its listing page. Supplement
        # from those cards so the category can publish again
        # (2026-12-18 B90063 deadlock fix).
        cat_index = ROOT / 'category' / category / 'index.html'
        if cat_index.is_file():
            seen = {r['path'] for r in related}
            for card in CARD_RE.findall(cat_index.read_text(encoding='utf-8')):
                m = re.search(
                    r'<h2 class="card-title"><a href="([^"]+)">(.*?)</a></h2>',
                    card, re.S)
                if not m:
                    continue
                path = unquote(html.unescape(m.group(1)))
                if path in seen or path == f'/entry/{slug}':
                    continue
                seen.add(path)
                related.append({'title': html.unescape(m.group(2)),
                                'path': path, 'category': category})
                if len(related) >= 4:
                    break
            if related:
                related_source = 'rss+category-page'
    if related:
        related_heading = '같은 카테고리 글'
    else:
        # True first post in this category: link the latest posts
        # instead of failing the publish.
        related = parsed[:4]
        related_source = 'latest-fallback'
        related_heading = '함께 읽으면 좋은 글'

    esc_title = html.escape(title, quote=True)
    json_ld = {
        '@context': 'https://schema.org',
        '@type': 'BlogPosting',
        'mainEntityOfPage': {'@type': 'WebPage', '@id': enc_url('/entry/' + slug)},
        'headline': title,
        'url': enc_url('/entry/' + slug),
        'datePublished': iso,
        'dateModified': iso,
        'author': {'@type': 'Person', 'name': AUTHOR},
        'publisher': {'@type': 'Organization', 'name': '머니 저수지'},
        'articleSection': category,
        'image': f'{SITE}/assets/images/{hero_name}',
    }
    related_html = ''.join(
        f'<li><a href="{r["path"]}">{html.escape(r["title"])}</a></li>' for r in related
    )
    hero_figure = ('' if hero_figure_omitted else
                   f'<figure class="hero"><img src="/assets/images/{hero_name}" '
                   f'alt="{esc_title}" width="1200" height="630"/></figure>')
    entry_html = f'''<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{esc_title}</title>
<meta name="description" content="{html.escape(excerpt, quote=True)}"/>
<meta property="og:type" content="website"/>
<meta property="og:site_name" content="머니 저수지"/>
<meta property="og:title" content="{esc_title}"/>
<meta property="og:description" content="{html.escape(excerpt, quote=True)}"/>
<meta property="og:url" content="{enc_url('/entry/' + slug)}"/>
<meta property="og:image" content="{SITE}/assets/images/{hero_name}"/>
<meta name="twitter:card" content="summary_large_image"/>
<meta name="twitter:title" content="{esc_title}"/>
<meta name="twitter:description" content="{html.escape(excerpt, quote=True)}"/>
<meta name="twitter:image" content="{SITE}/assets/images/{hero_name}"/>
<link rel="icon" href="https://cashpond.kr/favicon.ico" sizes="any"/>
<link rel="icon" type="image/png" href="https://cashpond.kr/assets/favicon.png"/>
<link rel="canonical" href="{enc_url('/entry/' + slug)}"/>
<link rel="alternate" type="application/rss+xml" title="머니 저수지" href="/rss.xml"/>
<link rel="stylesheet" href="/assets/style.css"/>
<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={ADS_CLIENT}" crossorigin="anonymous"></script>
<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>
</head>
<body class="single">
<a class="skip" href="#main">본문 바로가기</a>
{header}
<main id="main" class="wrap">
<article class="post">
  <nav class="breadcrumb"><a href="/">홈</a> › <a href="/category/{category}/">{html.escape(category)}</a></nav>
  <h1 class="post-title">{html.escape(title)}</h1>
  <p class="post-meta"><span class="by">{AUTHOR}</span><time datetime="{iso}">{date_ko}</time></p>
  <div class="ad-slot" data-ad-label="post-top"><!-- AdSense manual slot: <ins class="adsbygoogle" style="display:block" data-ad-client="{ADS_CLIENT}" data-ad-slot="SLOT_ID" data-ad-format="auto" data-full-width-responsive="true"></ins><script>(adsbygoogle=window.adsbygoogle||[]).push({{}});</script> --></div>
  {hero_figure}
  <div class="entry-content">{fragment}</div>
  <div class="ad-slot" data-ad-label="post-bottom"><!-- AdSense manual slot: <ins class="adsbygoogle" style="display:block" data-ad-client="{ADS_CLIENT}" data-ad-slot="SLOT_ID" data-ad-format="auto" data-full-width-responsive="true"></ins><script>(adsbygoogle=window.adsbygoogle||[]).push({{}});</script> --></div>
  <nav class="post-nav"><a class="prev" href="{prev['path']}"><span>이전 글</span><strong>{html.escape(prev['title'])}</strong></a></nav>
  <section class="related"><h2>{related_heading}</h2><ul>{related_html}</ul></section>
</article>
</main>
{footer}
<script src="/assets/app.js" defer></script>
</body>
</html>
'''
    entry_path.write_text(entry_html, encoding='utf-8')

    # Prev post (was newest): add the forward link.
    prev_file = ROOT / prev['path'].lstrip('/')
    if prev_file.suffix != '.html':
        prev_file = ROOT / (prev['path'].lstrip('/') + '.html')
    prev_text = prev_file.read_text(encoding='utf-8')
    if 'class="next"' in prev_text:
        fail(f'prev post already has a next link: {prev_file}')
    nxt = (f'<a class="next" href="/entry/{slug}"><span>다음 글</span>'
           f'<strong>{html.escape(title)}</strong></a>')
    prev_text2, n = re.subn(r'(<nav class="post-nav">.*?)</nav>', r'\g<1>' + nxt + '</nav>',
                            prev_text, count=1, flags=re.S)
    if n != 1:
        fail(f'post-nav not found in prev post: {prev_file}')
    prev_file.write_text(prev_text2, encoding='utf-8')

    # Listings: home + category, 12/page cascade, pagination refreshed to match.
    card = card_html(slug, title, category, hero_name, excerpt, date_ko)
    home_pages = page_chain(ROOT / 'index.html', ROOT / 'page')
    home_total = cascade_insert(home_pages, card, grow=True)
    home_pages = page_chain(ROOT / 'index.html', ROOT / 'page')
    refresh_pagination(home_pages, home_url)
    cat_dir = ROOT / 'category' / category
    cat_pages = page_chain(cat_dir / 'index.html', cat_dir / 'page')
    if not cat_pages:
        # First-ever post in this category: bootstrap its listing
        # page from an existing category page (2026-12-18 fix).
        templates = sorted((ROOT / 'category').glob('*/index.html'))
        if not templates:
            fail('no category page template to bootstrap from')
        tmpl = templates[0]
        old_cat = tmpl.parent.name
        text = tmpl.read_text(encoding='utf-8')
        text = text.replace(quote(old_cat), quote(category))
        text = text.replace(old_cat, category)
        text = UL_RE.sub(lambda m: m.group(1) + m.group(4) + m.group(5),
                         text, count=1)
        text = re.sub(r'(<p class="list-sub">)글 \d+편(</p>)',
                      r'\g<1>글 1편\g<2>', text, count=1)
        cat_dir.mkdir(parents=True, exist_ok=True)
        (cat_dir / 'index.html').write_text(text, encoding='utf-8')
        cat_pages = page_chain(cat_dir / 'index.html', cat_dir / 'page')
    cat_total = cascade_insert(cat_pages, card, grow=True)
    cat_pages = page_chain(cat_dir / 'index.html', cat_dir / 'page')
    refresh_pagination(cat_pages, lambda n: category_url(category, n))

    # RSS: new item first, channel dates now, cap 30.
    new_item = (
        '  <item>\n'
        f'    <title>{html.escape(title)}</title>\n'
        f'    <link>{enc_url("/entry/" + slug)}</link>\n'
        f'    <guid isPermaLink="true">{enc_url("/entry/" + slug)}</guid>\n'
        f'    <description>{html.escape(fragment_raw)}</description>\n'
        f'    <category>{html.escape(category)}</category>\n'
        f'    <pubDate>{rfc}</pubDate>\n'
        '  </item>'
    )
    dropped = None
    if len(items) >= RSS_CAP:
        dropped_m = re.search(r'<title>(.*?)</title>', items[-1], re.S)
        dropped = html.unescape(dropped_m.group(1)) if dropped_m else items[-1][:60]
        items = items[:-1]
    rss_new = rss_text
    rss_new = re.sub(r'(<channel>\s*<title>[^<]*</title>\s*<link>[^<]*</link>\s*<description>.*?</description>\s*<language>ko</language>\s*)<pubDate>[^<]*</pubDate>',
                     r'\g<1>' + f'<pubDate>{rfc}</pubDate>', rss_new, count=1, flags=re.S)
    rss_new = re.sub(r'<lastBuildDate>[^<]*</lastBuildDate>',
                     f'<lastBuildDate>{rfc}</lastBuildDate>', rss_new, count=1)
    first_item_pos = rss_new.find(items[0])
    rss_new = rss_new[:first_item_pos] + new_item + '\n' + rss_new[first_item_pos:]
    if dropped is not None:
        # remove the old last item (now the 31st)
        all_items = ITEM_RE.findall(rss_new)
        rss_new = rss_new.replace(all_items[-1], '', 1)
    (ROOT / 'rss.xml').write_text(rss_new, encoding='utf-8')
    ET.fromstring(rss_new.encode('utf-8'))  # fail loudly on malformed XML

    # Sitemap: new entry url first among entries; refresh touched lastmods.
    sm_text = (ROOT / 'sitemap.xml').read_text(encoding='utf-8')
    new_url = f'<url><loc>{enc_url("/entry/" + slug)}</loc><lastmod>{iso}</lastmod></url>\n'
    m = re.search(r'<url><loc>https://cashpond\.kr/entry/', sm_text)
    if not m:
        fail('no entry <url> in sitemap.xml')
    sm_text = sm_text[:m.start()] + new_url + sm_text[m.start():]
    for loc in [SITE + '/', SITE + '/latest', SITE + '/category/' + quote(category) + '/']:
        sm_text = re.sub(
            r'(<url><loc>' + re.escape(loc) + r'</loc>)<lastmod>[^<]*</lastmod>',
            r'\g<1>' + f'<lastmod>{iso}</lastmod>', sm_text, count=1)
    (ROOT / 'sitemap.xml').write_text(sm_text, encoding='utf-8')
    ET.fromstring(sm_text.encode('utf-8'))

    # build_latest.py: refresh its TODAY stamp, then rebuild latest.html.
    bl = ROOT / 'build_latest.py'
    bl_text = bl.read_text(encoding='utf-8')
    bl_text2 = re.sub(r'TODAY = "\d{4}-\d{2}-\d{2}"',
                      f'TODAY = "{now.strftime("%Y-%m-%d")}"', bl_text, count=1)
    bl.write_text(bl_text2, encoding='utf-8')
    r = subprocess.run([sys.executable, 'build_latest.py'], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout)
        print(r.stderr, file=sys.stderr)
        fail('build_latest.py failed')
    search_index = run_search_index()

    print(json.dumps({
        'entry': str(entry_path.relative_to(ROOT)),
        'url': enc_url('/entry/' + slug),
        'hero': f'assets/images/{hero_name}',
        'hero_figure': ('omitted (first body photo == hero-src)'
                        if hero_figure_omitted else 'emitted'),
        'iso': iso,
        'rfc2822': rfc,
        'prev': prev['title'],
        'related': [x['title'] for x in related],
        'related_source': related_source,
        'home_cards': home_total,
        'category_cards': cat_total,
        'rss_items': len(ITEM_RE.findall(rss_new)),
        'rss_dropped': dropped,
        'sitemap_urls': sm_text.count('<url>'),
        'build_latest': r.stdout.strip(),
        'search_index': search_index,
    }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
