# cashpond-site — 머니 저수지 정적 사이트

`cashpond.kr`(티스토리 `nydds.tistory.com`)의 전편을 정적 HTML로 백업·이전한 저장소입니다.
Cloudflare Pages에 그대로 배포되며, 기존 `/entry/<slug>` URL을 100% 동일하게 서빙합니다.

## 구조

```
/                          홈 (최신순, 12편/페이지) · /page/N/
/entry/<slug>.html         글 본문 (요청 경로는 /entry/<slug>)
/category/<이름>/          카테고리 · /category/<이름>/page/N/
/tag/<이름>/               태그 · /tag/<이름>/page/N/
/search/?q=...             정적 검색 (assets/search-index.json)
/sitemap.xml  /rss.xml  /robots.txt  /ads.txt
404.html
```

- 게시물 URL은 티스토리와 동일한 `/entry/<slug>` 경로입니다. Cloudflare Pages가 `foo.html`을 `/foo`로 서빙합니다.
- `_redirects`: `/rss` → `/rss.xml`, `/search/*` → 검색 페이지, `/category` → `/category/`.
- 본문 이미지 중 `kakaocdn.net`/`daumcdn.net`(티스토리 CDN) 호스팅은 `assets/images/`로 내려받아 상대경로로 치환했습니다.
  Pexels·Google(`lh3.googleusercontent.com`)·Wikimedia·imgur 이미지는 원본 URL을 그대로 사용합니다.
- 애드센스: `<head>`의 자동 광고 로더(`ca-pub-9195074800454776`) + 수동 슬롯을 넣을 자리(`div.ad-slot`)가 있습니다.

## 빌드 재현

원본 백업/빌드 스크립트는 상위 워크스페이스의 `work/cashpond-backup/`에 있습니다.
(`crawl_list.py` → `fetch_posts.py` → `parse_posts.py` → `download_images.py` → `optimize_images.py` → `build_site.py`)

새 글을 올릴 때는 `entry/<slug>.html`을 추가하고 `sitemap.xml`·`rss.xml`·`assets/search-index.json`을 갱신합니다.
