(function () {
  "use strict";

  /* mobile menu */
  var btn = document.querySelector(".menu-btn");
  var gnb = document.getElementById("gnb");
  if (btn && gnb) {
    btn.addEventListener("click", function () {
      var open = gnb.classList.toggle("open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  /* legacy home pagination: /?page=N -> /page/N/ */
  if (location.pathname === "/" || location.pathname === "/index.html") {
    var m = new URLSearchParams(location.search).get("page");
    if (m && /^\d+$/.test(m) && m !== "1") location.replace("/page/" + m + "/");
  }

  /* search page */
  var results = document.getElementById("results");
  if (!results) return;
  var status = document.getElementById("status");
  var input = document.getElementById("q");
  var p = location.pathname.replace(/^\/search\/?/, "").replace(/\/$/, "");
  var qs = new URLSearchParams(location.search).get("q");
  var query = (qs || (p ? decodeURIComponent(p) : "")).trim();
  if (input && query) input.value = query;

  var index = null;
  function load() {
    if (index) return Promise.resolve(index);
    return fetch("/assets/search-index.json").then(function (r) { return r.json(); }).then(function (d) { index = d; return d; });
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function render(list) {
    results.innerHTML = list.map(function (it) {
      return '<li class="card"><div class="card-body">' +
        '<a class="card-cat" href="/category/">' + esc(it.c) + "</a>" +
        '<h2 class="card-title"><a href="' + it.u + '">' + esc(it.t) + "</a></h2>" +
        '<p class="card-excerpt">' + esc(it.x.slice(0, 160)) + "…</p>" +
        '<p class="card-meta">' + esc(it.d) + "</p></div></li>";
    }).join("");
  }

  if (!query) {
    status.textContent = "검색어를 입력하면 제목과 본문에서 찾아드립니다.";
    load().then(function (d) { render(d.slice(0, 12)); });
    return;
  }

  status.textContent = "검색 중…";
  load().then(function (d) {
    var terms = query.toLowerCase().split(/\s+/).filter(Boolean);
    var scored = d.map(function (it) {
      var title = it.t.toLowerCase(), body = it.x.toLowerCase(), cat = it.c.toLowerCase();
      var s = 0;
      terms.forEach(function (t) {
        if (title.indexOf(t) >= 0) s += 10;
        if (cat.indexOf(t) >= 0) s += 3;
        if (body.indexOf(t) >= 0) s += 1;
      });
      return { it: it, s: s };
    }).filter(function (o) { return o.s > 0; }).sort(function (a, b) { return b.s - a.s; });
    status.textContent = "‘" + query + "’ 검색 결과 " + scored.length + "편";
    render(scored.slice(0, 50).map(function (o) { return o.it; }));
  }).catch(function () {
    status.textContent = "검색 색인을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.";
  });
})();
