#!/usr/bin/env python3
"""Build latest.html — 최신 글 5편 + 계산기 3개 허브.

Source: index.html (header/footer/head + the newest card blocks, which are already
in RSS order) and calc.cashpond.kr's calc-index.json descriptions.
Run from the repo root: python3 build_latest.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).parent
TODAY = "2026-12-08"

CALC = "https://calc.cashpond.kr"

CALCS = [
    {
        "id": "kr-midpay-installment-2026",
        "title": "종합소득세 중간예납 분납 계산기",
        "hook": "중간예납 세액을 넣으면 분납 가능액과 11월 30일까지 한 번에 내야 하는 금액을 나눠 보여줍니다.",
    },
    {
        "id": "kr-hf-loan-repayment-2026",
        "title": "주택금융공사 대출 상환 계산기",
        "hook": "대출 잔액·금리·기간·상환 방식을 넣으면 월 상환액과 총 이자를 원리금균등·원금균등으로 비교해 줍니다.",
    },
    {
        "id": "kr-vehicle-acquisition-tax-2026",
        "title": "자동차 취득세 감면 계산기",
        "hook": "장애인·국가유공자 면제, 다자녀 감면, 15% 최소납부제를 한 번에 계산합니다.",
    },
]


def main() -> None:
    index = (ROOT / "index.html").read_text(encoding="utf-8")

    head = index.split("</head>")[0]
    header = re.search(r'<header class="site-header">.*?</header>', index, re.S).group(0)
    footer = re.search(r'<footer class="site-footer">.*?</footer>', index, re.S).group(0)

    cards = re.findall(r'<li class="card">.*?</li>', index, re.S)
    if len(cards) < 5:
        raise SystemExit(f"only {len(cards)} cards found in index.html")
    latest_cards = cards[:5]

    title = "최신 글·계산기 — 머니 저수지"
    desc = ("새로 올라온 글 다섯 편과 지금 바로 쓸 수 있는 계산기 세 개를 한 화면에 모았습니다. "
            "한국·미국 세금, 대출, 지원금 계산기를 숫자와 출처로 확인하세요.")
    url = "https://cashpond.kr/latest"

    head = head.replace("<title>머니 저수지</title>", f"<title>{title}</title>", 1)
    head = re.sub(r'<meta name="description" content="[^"]*"/>',
                  f'<meta name="description" content="{desc}"/>', head, count=1)
    head = re.sub(r'<meta property="og:title" content="[^"]*"/>',
                  f'<meta property="og:title" content="{title}"/>', head, count=1)
    head = re.sub(r'<meta property="og:description" content="[^"]*"/>',
                  f'<meta property="og:description" content="{desc}"/>', head, count=1)
    head = re.sub(r'<meta property="og:url" content="[^"]*"/>',
                  f'<meta property="og:url" content="{url}"/>', head, count=1)
    head = re.sub(r'<link rel="canonical" href="[^"]*"/>',
                  f'<link rel="canonical" href="{url}"/>', head, count=1)

    calc_cards = "\n".join(
        f'''<li class="card">
  <div class="card-body">
    <a class="card-cat" href="{CALC}/">계산기</a>
    <h2 class="card-title"><a href="{CALC}/c/{c["id"]}/">{c["title"]}</a></h2>
    <p class="card-excerpt">{c["hook"]}</p>
    <p class="card-meta">바로 계산 →</p>
  </div>
</li>''' for c in CALCS
    )

    body = f'''{head}</head>
<body class="latest">
<a class="skip" href="#main">본문 바로가기</a>
{header}
<main id="main" class="wrap">
<div class="list-head">
  <h1>최신 글과 계산기</h1>
  <p class="list-sub">새로 올라온 글 다섯 편과 바로 쓸 수 있는 계산기 세 개입니다. 업데이트 {TODAY}</p>
</div>

<section aria-labelledby="latest-posts">
  <h2 id="latest-posts">최신 글 5편</h2>
  <ul class="post-list" id="latest-posts-list">
{chr(10).join(latest_cards)}
  </ul>
  <p class="list-sub"><a href="/">전체 글 보기 →</a></p>
</section>

<section aria-labelledby="latest-calcs">
  <h2 id="latest-calcs">바로 쓰는 계산기 3개</h2>
  <ul class="post-list">
{calc_cards}
  </ul>
  <p class="list-sub"><a href="{CALC}/">계산기 전체 37개 보기 →</a> (정책·세금·사업 계산기, 별도 사이트)</p>
</section>
</main>
{footer}
<script src="/assets/app.js" defer></script>
<script>
/* 최신 글 5편을 /rss.xml로 새로고침 — 발행이 며칠 지나도 이 페이지가 낡지 않게.
   서버에 렌더된 위 카드는 JS가 없거나 RSS가 비었을 때 그대로 남는다. */
(function () {{
  var list = document.getElementById("latest-posts-list");
  if (!list || !window.fetch || !window.DOMParser) return;
  fetch("/rss.xml", {{ cache: "no-store" }}).then(function (r) {{ return r.text(); }}).then(function (t) {{
    var doc = new DOMParser().parseFromString(t, "text/xml");
    var items = Array.prototype.slice.call(doc.querySelectorAll("item")).slice(0, 5);
    if (items.length < 5) return;
    var newest = items[0].querySelector("link").textContent;
    var first = list.querySelector(".card-title a");
    var path = function (u) {{ try {{ return new URL(u, location.origin).pathname; }} catch (e) {{ return u; }} }};
    if (first && path(first.href) === path(newest)) return;
    // 재구성 시에도 기존 카드의 대표 이미지는 경로로 매칭해 재사용한다
    var thumbByPath = {{}};
    Array.prototype.forEach.call(list.querySelectorAll(".card"), function (c) {{
      var a = c.querySelector(".card-title a");
      var t = c.querySelector(".card-thumb img");
      if (a && t) thumbByPath[path(a.href)] = t.getAttribute("src");
    }});
    var frag = document.createDocumentFragment();
    items.forEach(function (it) {{
      var link = it.querySelector("link").textContent;
      var title = it.querySelector("title").textContent;
      var catEl = it.querySelector("category");
      var pdEl = it.querySelector("pubDate");
      var pd = pdEl ? new Date(pdEl.textContent) : null;
      var holder = document.createElement("div");
      var d = it.querySelector("description");
      holder.innerHTML = d ? d.textContent : "";
      var text = (holder.textContent || "").replace(/\s+/g, " ").trim();
      var img = holder.querySelector("img");
      var src = img ? img.getAttribute("src") || "" : "";
      if (!src && thumbByPath[path(link)]) src = thumbByPath[path(link)];
      if (src.indexOf("//") === 0) src = "https:" + src;
      var li = document.createElement("li");
      li.className = "card";
      if (src) {{
        var a1 = document.createElement("a");
        a1.className = "card-thumb";
        a1.href = link;
        var im = document.createElement("img");
        im.src = src; im.alt = ""; im.loading = "lazy"; im.width = 480; im.height = 320;
        a1.appendChild(im); li.appendChild(a1);
      }}
      var body = document.createElement("div");
      body.className = "card-body";
      if (catEl && catEl.textContent) {{
        var ac = document.createElement("a");
        ac.className = "card-cat";
        ac.href = "/category/" + encodeURIComponent(catEl.textContent) + "/";
        ac.textContent = catEl.textContent;
        body.appendChild(ac);
      }}
      var h2 = document.createElement("h2");
      h2.className = "card-title";
      var a2 = document.createElement("a");
      a2.href = link; a2.textContent = title;
      h2.appendChild(a2); body.appendChild(h2);
      if (text) {{
        var p = document.createElement("p");
        p.className = "card-excerpt";
        p.textContent = text.length > 140 ? text.slice(0, 140) + "…" : text;
        body.appendChild(p);
      }}
      if (pd && !isNaN(pd)) {{
        var pm = document.createElement("p");
        pm.className = "card-meta";
        pm.textContent = pd.toLocaleDateString("ko-KR", {{ timeZone: "Asia/Seoul", year: "numeric", month: "numeric", day: "numeric" }});
        body.appendChild(pm);
      }}
      li.appendChild(body); frag.appendChild(li);
    }});
    list.innerHTML = "";
    list.appendChild(frag);
  }}).catch(function () {{}});
}})();
</script>
</body>
</html>
'''
    (ROOT / "latest.html").write_text(body, encoding="utf-8")
    print("wrote latest.html", len(body), "chars")


if __name__ == "__main__":
    main()
