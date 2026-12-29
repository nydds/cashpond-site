#!/usr/bin/env python3
"""Ping IndexNow (Bing/Yandex/Seznam/Naver etc.) for cashpond.kr URLs.

The repo root holds the IndexNow domain-ownership file `<32-hex-key>.txt`
(served statically by Cloudflare Pages, 0 Function invocations because
_routes.json does not route `/*.txt` to Functions). This script finds that
key file, reads the latest post URLs from rss.xml, and submits them to
https://api.indexnow.org/indexnow.

Usage (from the repo root):

    python3 ping_indexnow.py --dry-run --max 5     # print JSON payload only
    python3 ping_indexnow.py --wait-key 120 --max 10
    python3 ping_indexnow.py --url https://cashpond.kr/entry/... --url ...

Standalone: pure stdlib, does not import or touch publish_entry.py.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "cashpond.kr"
SITE_PREFIX = "https://cashpond.kr/"
ENDPOINT = "https://api.indexnow.org/indexnow"
RSS_PATH = ROOT / "rss.xml"
TIMEOUT = 15
KEY_RE = re.compile(r"^[0-9a-f]{32}$")
KEY_FILE_RE = re.compile(r"^([0-9a-f]{32})\.txt$")


def find_key(explicit_key=None):
    """Return (key, key_path). Detect the single 32-hex `<key>.txt` at root."""
    if explicit_key:
        key = explicit_key.strip().lower()
        if key.endswith(".txt"):
            key = key[:-4]
        if not KEY_RE.fullmatch(key):
            raise SystemExit(f"error: --key must be 32 lowercase hex chars, got {explicit_key!r}")
        path = ROOT / f"{key}.txt"
    else:
        candidates = sorted(
            p for p in ROOT.iterdir()
            if p.is_file() and KEY_FILE_RE.fullmatch(p.name)
        )
        if not candidates:
            raise SystemExit(
                "error: no 32-hex IndexNow key file (<key>.txt) found at repo root; "
                "pass --key to create/use one explicitly"
            )
        if len(candidates) > 1:
            names = ", ".join(p.name for p in candidates)
            raise SystemExit(f"error: multiple IndexNow key files at repo root ({names}); pass --key")
        path = candidates[0]
        key = path.stem

    if not path.exists():
        raise SystemExit(f"error: key file not found: {path.name}")
    content = path.read_text(encoding="utf-8").strip()
    if content != key:
        raise SystemExit(
            f"error: key file {path.name} content ({content!r}) does not match filename stem ({key!r})"
        )
    return key, path


def rss_urls(max_urls):
    """Return up to max_urls unique https://cashpond.kr/ <item><link> URLs from rss.xml."""
    if not RSS_PATH.exists():
        raise SystemExit(f"error: rss.xml not found at {RSS_PATH}")
    try:
        tree = ET.parse(RSS_PATH)
    except ET.ParseError as exc:
        raise SystemExit(f"error: could not parse rss.xml: {exc}")
    urls = []
    seen = set()
    for item in tree.getroot().findall(".//item"):
        link_el = item.find("link")
        if link_el is None or not (link_el.text or "").strip():
            continue
        url = link_el.text.strip()
        if not url.startswith(SITE_PREFIX):
            continue
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
        if max_urls and len(urls) >= max_urls:
            break
    return urls


def explicit_urls(values):
    """Normalize explicit --url values; keep only cashpond.kr https URLs, dedupe in order."""
    urls = []
    seen = set()
    for raw in values or []:
        url = raw.strip()
        if not url:
            continue
        if not url.startswith(SITE_PREFIX):
            print(f"warning: skipping non-{SITE_PREFIX} URL: {url}", file=sys.stderr)
            continue
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
    return urls


def wait_for_key(key, key_location, seconds):
    """Poll key_location until HTTP 200 body equals the key, or timeout."""
    if seconds <= 0:
        return True
    deadline = time.monotonic() + seconds
    attempt = 0
    while True:
        attempt += 1
        sep = "&" if "?" in key_location else "?"
        poll_url = f"{key_location}{sep}nocache={int(time.time() * 1000)}"
        req = urllib.request.Request(
            poll_url,
            headers={"Cache-Control": "no-cache", "User-Agent": "cashpond-indexnow-ping/1.0"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                body = resp.read().decode("utf-8", errors="replace").strip()
                if resp.status == 200 and body == key:
                    print(f"key live: {key_location} (HTTP 200, attempt {attempt})")
                    return True
                print(
                    f"wait-key attempt {attempt}: HTTP {resp.status}, body mismatch "
                    f"({len(body)} chars)",
                    file=sys.stderr,
                )
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
            print(f"wait-key attempt {attempt}: {exc}", file=sys.stderr)
        if time.monotonic() >= deadline:
            print(
                f"error: key not live at {key_location} after {seconds}s wait",
                file=sys.stderr,
            )
            return False
        time.sleep(min(5.0, max(0.0, deadline - time.monotonic())))


def submit(payload):
    """POST payload JSON to IndexNow. Returns True on HTTP 200/202."""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=data,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "cashpond-indexnow-ping/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            status = resp.status
            body = resp.read().decode("utf-8", errors="replace").strip()
    except urllib.error.HTTPError as exc:
        status = exc.code
        body = exc.read().decode("utf-8", errors="replace").strip()
    except (urllib.error.URLError, OSError) as exc:
        print(f"IndexNow request failed: {exc}")
        return False
    print(f"IndexNow HTTP {status}")
    if body:
        print(body)
    if status in (200, 202):
        print(f"OK: submitted {len(payload['urlList'])} URL(s) to IndexNow")
        return True
    print(f"error: IndexNow returned HTTP {status} (expected 200 or 202)")
    return False


def main():
    ap = argparse.ArgumentParser(description="Ping IndexNow for cashpond.kr URLs from rss.xml")
    ap.add_argument("--key", help="32-char hex IndexNow key (default: auto-detect <key>.txt at repo root)")
    ap.add_argument("--max", type=int, default=10, help="max URLs to take from rss.xml (default: 10)")
    ap.add_argument("--url", action="append", help="explicit https://cashpond.kr/ URL (repeatable; overrides rss.xml)")
    ap.add_argument("--dry-run", action="store_true", help="print the JSON payload without sending HTTP requests")
    ap.add_argument(
        "--wait-key",
        type=float,
        default=0,
        metavar="SECONDS",
        help="poll https://cashpond.kr/<key>.txt until it serves the key (default: 0, skip)",
    )
    args = ap.parse_args()

    if args.max is not None and args.max < 0:
        ap.error("--max must be >= 0")

    key, key_path = find_key(args.key)
    key_location = f"https://cashpond.kr/{key_path.name}"

    if args.url:
        urls = explicit_urls(args.url)
    else:
        urls = rss_urls(args.max)
    if not urls:
        raise SystemExit("error: no URLs to submit")

    payload = {
        "host": HOST,
        "key": key,
        "keyLocation": key_location,
        "urlList": urls,
    }

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.wait_key > 0:
        if not wait_for_key(key, key_location, args.wait_key):
            return 1

    return 0 if submit(payload) else 1


if __name__ == "__main__":
    sys.exit(main())
