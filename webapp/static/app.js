// StylePick(픽픽) 웹앱 — 조건 → 트렌드 → 판매처 가격 비교·승인 → 문구 검토 → 카드(PNG는 브라우저에서)
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const won = n => "₩ " + Number(n).toLocaleString("ko-KR");
const num = v => +String(v ?? "").replace(/[^\d]/g, "") || 0;
const H2I = location.origin + "/vendor/html-to-image.js";

const S = { status: null, run: null, rows: {}, sel: null, view: "trend", copy: null, limits: {}, banned: [], slides: [], caption: "", seq: 0, heroImg: false };

// ---------- 아이템 아이콘 (판매처 상품 사진 대신, 저작권 문제 없음) ----------
const ICONS = {
  jacket: '<path d="M24 14l-10 6-6 28h10l2-12v36h48V36l2 12h10l-6-28-10-6"/><path d="M24 14c4 6 8 8 16 8s12-2 16-8"/><path d="M40 22v50M35 34h-6M51 34h-6"/>',
  hood: '<path d="M26 22c0-10 6-16 14-16s14 6 14 16"/><path d="M26 22l-12 6-6 26h10l2-10v28h40V44l2 10h10l-6-26-12-6"/><path d="M30 24c2 6 6 8 10 8s8-2 10-8M40 32v40M32 44h16v10H32z"/>',
  coat: '<path d="M26 10l-12 8-6 52h12l2-36v38h36V34l2 36h12l-6-52-12-8"/><path d="M26 10l14 22 14-22M40 32v40M34 44h.1M34 56h.1M46 44h.1M46 56h.1"/>',
  pants: '<path d="M22 8h36l4 64H46l-6-40-6 40H18z"/><path d="M22 16h36M28 16v8M52 16v8M24 42h10M46 42h10"/>',
  skirt: '<path d="M26 10h28l12 60H14z"/><path d="M26 18h28M32 18l-6 52M40 18v52M48 18l6 52"/>',
  boots: '<path d="M22 8h22v40l20 8c4 2 6 6 6 10v4H14V8z"/><path d="M14 62h56M22 8c0 14 0 26 0 40M44 20H22"/>',
  sneakers: '<path d="M8 50c0-8 4-14 10-16l12-4 8 6 10 2 18 6c4 2 6 6 6 10v4H8z"/><path d="M8 58h64M26 34l4 8M34 36l3 7M42 38l2 6M14 50h58"/>',
  loafer: '<path d="M10 52c0-8 6-12 14-12h20l20 6c4 2 6 5 6 8v4H10z"/><path d="M10 58h60M30 40c4 6 10 6 14 0M34 46h8"/>',
  beanie: '<path d="M14 50c0-18 12-32 26-32s26 14 26 32"/><path d="M10 50h60v14H10zM40 18v-6M36 10h8M20 50v14M30 50v14M40 50v14M50 50v14M60 50v14"/>',
  scarf: '<path d="M18 14c8 6 36 6 44 0v12c-8 6-36 6-44 0z"/><path d="M46 30l4 40h-14l-2-38M38 62h10M38 70l-2 6M44 70l2 6"/>',
  bag: '<path d="M14 34h52l-6 36H20z"/><path d="M28 34c0-12 5-20 12-20s12 8 12 20M14 44h52"/>',
  item: '<path d="M18 22h44v48H18z"/><path d="M30 22c0-8 4-12 10-12s10 4 10 12"/>',
};
function iconKey(kw) {
  const rules = [[/후드|바람막이/, "hood"], [/코트|발마칸|롱패딩/, "coat"], [/자켓|재킷|패딩|집업|가디건|점퍼|블루종|플리스/, "jacket"],
    [/팬츠|데님|진|슬랙스|바지/, "pants"], [/스커트|치마/, "skirt"], [/부츠|어그/, "boots"], [/스니커즈|운동화/, "sneakers"],
    [/로퍼|구두|플랫/, "loafer"], [/비니|발라클라바|모자|캡/, "beanie"], [/머플러|목도리|레그워머|워머/, "scarf"], [/백|가방/, "bag"]];
  return (rules.find(([re]) => re.test(kw)) || [0, "item"])[1];
}
const icon = kw => `<svg viewBox="0 0 80 80">${ICONS[iconKey(kw)]}</svg>`;
const DOODLE_CROWN = '<svg viewBox="0 0 60 44"><path d="M6 36L4 8l14 14L30 4l12 18L56 8l-2 28z"/><path d="M8 42h44"/></svg>';
const DOODLE_STAR = '<svg viewBox="0 0 24 24"><path d="M12 2l2.6 6.9 7.4.3-5.8 4.6 2 7.2L12 16.9 5.8 21l2-7.2L2 9.2l7.4-.3z"/></svg>';

// ---------- 공통 ----------
function toast(msg, err = false, ms = 4200) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : "");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.add("hidden"), ms);
}
async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let data = {};
  try { data = await res.json(); } catch { /* 빈 응답 */ }
  if (!res.ok) throw new Error(data.error || `서버 오류 (${res.status})`);
  return data;
}
async function busy(btn, label, fn) {
  const old = btn.innerHTML;
  btn.disabled = true; btn.innerHTML = `<span class="spin"></span>${label}`;
  try { return await fn(); }
  catch (e) { toast(e.message, true, 8000); }
  finally { btn.disabled = false; btn.innerHTML = old; if (btn.id === "next") updateCta(); }
}
function chipGroup(el, multi = false) {
  el.addEventListener("click", e => {
    const b = e.target.closest(".chip"); if (!b) return;
    if (multi) { b.classList.toggle("on"); if (!el.querySelector(".on")) b.classList.add("on"); }
    else el.querySelectorAll(".chip").forEach(c => c.classList.toggle("on", c === b));
  });
}
const picked = el => [...el.querySelectorAll(".chip.on")].map(b => b.dataset.v);

function show(view) {
  S.view = view;
  for (const v of ["trend", "copy", "cards"]) $("#v-" + v).classList.toggle("hidden", v !== view);
  document.querySelectorAll("#nav button").forEach(b => b.classList.toggle("on", b.dataset.v === view || (view === "trend" && b.dataset.v === "trend")));
  if (view === "cards") fitFrames();
  updateCta();
  scrollTo({ top: 0, behavior: "smooth" });
}

function spark(series, w = 480, h = 110) {
  const top = Math.max(...series) || 1, n = series.length;
  const pts = series.map((v, i) => [8 + i * (w - 16) / (n - 1), h - 8 - (v / top) * (h - 22)]);
  const line = pts.map(p => p.map(x => x.toFixed(1)).join(",")).join(" ");
  const [lx, ly] = pts[pts.length - 1];
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="sg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#E3152E" stop-opacity=".55"/><stop offset="1" stop-color="#E3152E" stop-opacity="0"/></linearGradient></defs>
    <polygon points="8,${h} ${line} ${w - 8},${h}" fill="url(#sg)" stroke="none"/>
    <polyline points="${line}" stroke="#fff" stroke-width="3" vector-effect="non-scaling-stroke"/>
    <circle cx="${lx}" cy="${ly}" r="6" fill="#E3152E" stroke="#fff" stroke-width="2.5"/></svg>`;
}

// ---------- 시작 ----------
async function init() {
  chipGroup($("#ages"), true); chipGroup($("#gender")); chipGroup($("#top")); chipGroup($("#disc"));
  try { S.status = await api("/api/status"); }
  catch (e) { $("#mode").textContent = "서버 연결 실패"; toast(e.message, true); return; }
  const st = S.status, m = $("#mode");
  m.textContent = st.mode === "live" ? "LIVE DATA · 네이버" : "DEMO · 샘플 데이터";
  m.className = "mode " + st.mode;
  if (st.mode !== "live" || !st.gemini || !st.discover) $("#aiFg").classList.add("hidden");
  $("#ages").innerHTML = ["10", "20", "30", "40"].map(a =>
    `<button class="chip${st.defaults.ages.includes(a) ? " on" : ""}" data-v="${a}">${a}대</button>`).join("");
  $("#go").onclick = () => busy($("#go"), "검색 추이 받는 중…", findTrends);
  $("#next").onclick = () => {
    if (S.view === "trend") busy($("#next"), "AI가 문구 쓰는 중…", makeCopy);
    else if (S.view === "copy") busy($("#next"), "카드 만드는 중…", () => makeCards(false));
    else busy($("#next"), "PNG 만드는 중…", downloadZip);
  };
  $("#nav").onclick = e => {
    const b = e.target.closest("button"); if (!b || b.disabled) return;
    if (b.dataset.v === "compare") { show("trend"); $("#compare").scrollIntoView({ behavior: "smooth" }); }
    else show(b.dataset.v);
  };
  $("#capCopy").onclick = async () => { await navigator.clipboard.writeText(S.caption); toast("캡션을 복사했어요"); };
  addEventListener("resize", fitFrames);
  const img = new Image(); img.onload = () => { S.heroImg = true; }; img.src = "/img/hero.jpg";  // 목업에서 자른 모델 사진 (권리 있는 사진으로 바꿔도 됨)
}

// ---------- 트렌드 ----------
async function findTrends() {
  const r = await api("/api/trends", { ages: picked($("#ages")), gender: picked($("#gender"))[0] ?? "", top: +picked($("#top"))[0], discover: picked($("#disc"))[0] === "1" });
  S.run = r; S.rows = {}; S.sel = r.candidates[0].keyword;
  const [s, e] = r.data_range;
  $("#trendMeta").innerHTML = `<b>${esc(r.week)}</b> · ${esc(s)} ~ ${esc(e)} 검색 추이<br>후보 ${r.total}개 중 ${r.valid}개 계산`
    + (r.cached ? " · 오늘 조회 결과 재사용" : "") + (r.mock ? " · <b style='color:#FF9AA6'>SAMPLE</b>" : "")
    + (r.discover ? `<br>AI가 기사에서 찾은 후보 <b>${r.discover.proposed}개</b> 중 검색 데이터로 <b>${r.discover.passed}개</b> 통과
       <details class="disc"><summary>검증 결과 보기</summary><ul>${r.discover.report.map(x => `<li><b>${esc(x.keyword)}</b> ${esc(x.verdict)}</li>`).join("")}</ul></details>` : "")
    + (r.notes?.length ? `<br><span style="color:#FF9AA6">${r.notes.map(esc).join(" · ")}</span>` : "");
  for (const c of r.candidates) {
    S.rows[c.keyword] = [];
    const so = r.sample_offers?.[c.keyword];
    if (so) so.picks.forEach(p => addRow(c.keyword, { kind: "sample", on: true, mall: p.mall, title: p.title, price: p.price }));
  }
  document.querySelector('#nav [data-v="compare"]').disabled = false;
  document.querySelector('#nav [data-v="copy"]').disabled = true;
  document.querySelector('#nav [data-v="cards"]').disabled = true;
  renderTiles(); renderHero(); renderCompare(); show("trend");
}

function readyCount(kw) { return S.rows[kw].filter(r => r.on && String(r.mall).trim() && num(r.price) > 0).length; }

// 카테고리 예시 사진 (실제 상품 사진 아님 — 실제 상품은 Go to Store 링크에서 확인)
const PHOTO = [
  [/자켓|재킷|패딩|집업|가디건|점퍼|코트|후드|바람막이|플리스|블루종|아우터|베스트/, "jacket"],
  [/팬츠|데님|바지|청바지|슬랙스|조거|카고/, "pants"],
  [/스니커즈|운동화|러닝화/, "sneakers"],
  [/티셔츠|반팔|맨투맨|긴팔|니트|스웨트|셔츠|터틀넥/, "tee"],
  [/벨트/, "belt"],
];
function photo(kw) { const m = PHOTO.find(([re]) => re.test(kw)); return m ? `/img/${m[1]}.jpg` : ""; }

// 판매처 링크: 상품 링크가 있으면 그 상품 페이지로 바로, 없으면 그 쇼핑몰(없으면 네이버쇼핑) 검색 결과로
const MALLS = { "musinsa.com": "무신사", "29cm.co.kr": "29CM", "wconcept.co.kr": "W컨셉", "zigzag.kr": "지그재그", "a-bly.com": "에이블리",
  "kream.co.kr": "KREAM", "uniqlo.com": "유니클로", "zara.com": "자라", "hm.com": "H&M", "smartstore.naver.com": "네이버 스마트스토어",
  "brand.naver.com": "네이버 브랜드스토어", "ssg.com": "SSG", "lotteon.com": "롯데ON", "coupang.com": "쿠팡", "nike.com": "나이키", "adidas.co.kr": "아디다스",
  "hfashionmall.com": "H패션몰", "ssfshop.com": "SSF샵", "lfmall.co.kr": "LF몰", "topten10mall.com": "탑텐", "spao.com": "스파오", "8seconds.co.kr": "에잇세컨즈" };
function mallFromLink(link) {
  try { const h = new URL(link).hostname.replace(/^www\.|^m\./, ""); const k = Object.keys(MALLS).find(d => h === d || h.endsWith("." + d)); return k ? MALLS[k] : ""; }
  catch { return ""; }
}
function storeLink(r, kw) {
  const link = String(r.link || "").trim();
  if (/^https?:\/\/\S+$/.test(link)) return { href: link, label: "Go to Store →", direct: true };
  const m = String(r.mall || "").trim(), q = String(r.title || "").replace(/^샘플\s*/, "").trim() || kw;
  if (/무신사|musinsa/i.test(m)) return { href: "https://www.musinsa.com/search/goods?keyword=" + encodeURIComponent(q), label: "무신사에서 검색 →" };
  if (/29cm/i.test(m)) return { href: "https://www.29cm.co.kr/search?keyword=" + encodeURIComponent(q), label: "29CM에서 검색 →" };
  const query = /^샘플몰/.test(m) ? q : `${m} ${q}`.trim();
  return { href: "https://search.shopping.naver.com/search/all?query=" + encodeURIComponent(query), label: "네이버쇼핑 검색 →" };
}

function renderTiles() {
  const r = S.run, need = S.status.min_picks;
  $("#trends").innerHTML = r.candidates.map((c, i) => {
    const n = readyCount(c.keyword), ph = photo(c.keyword);
    return `<button class="tile${c.keyword === S.sel ? " on" : ""}${i >= r.top ? " reserve" : ""}${ph ? " has-ph" : ""}" data-kw="${esc(c.keyword)}" title="${i >= r.top ? "예비: 가격이 모자란 아이템 대신 들어가요" : ""}">
      ${ph ? `<img class="ph" src="${ph}" alt="" loading="lazy">` : `<span class="ic">${icon(c.keyword)}</span>`}
      <span class="rk">${i >= r.top ? "예비" : String(i + 1).padStart(2, "0")}</span>
      <span class="st${n >= need ? " ok" : ""}" title="가격을 넣은 판매처 수 (${need}곳 이상이면 카드에 들어가요)">${n >= need ? `✓ ${n}곳` : `판매처 ${n}/${need}`}</span>
      ${c.origin === "AI 발견" ? '<span class="aitag">AI 발견</span>' : ""}
      <span class="k">${esc(c.keyword)}</span><span class="g">▲ ${Math.round(c.growth)}%</span></button>`;
  }).join("");
  $("#trends").onclick = e => {
    const t = e.target.closest(".tile"); if (!t) return;
    S.sel = t.dataset.kw; renderTiles(); renderHero(); renderCompare();
    if (innerWidth < 1180) $("#compare").scrollIntoView({ behavior: "smooth" });
  };
  updateCta();
}

// 긴 아이템 이름은 글씨를 줄여 잘리지 않게 (공백 없는 '코듀로이팬츠' 등)
function kwSize(kw) {
  const longest = Math.max(...kw.split(/\s+/).map(w => [...w].length));
  if (longest <= 4) return "";
  const k = 4 / longest;
  return `font-size:clamp(30px,${(6.5 * k).toFixed(2)}vw,${Math.round(92 * k)}px)`;
}

function renderHero() {
  const c = S.run.candidates.find(x => x.keyword === S.sel);
  const cat = c.category === "50000001" ? "SHOES · ACC" : "CLOTHING";
  $("#hero").classList.toggle("img", S.heroImg);
  $("#hero").innerHTML = (S.heroImg ? '<img class="hero-img" src="/img/hero.jpg" alt="">' : "") + `
    <div class="hero">
      <span class="doodle d1">${DOODLE_CROWN}</span><span class="doodle d2">${DOODLE_STAR}</span>
      <p class="cat">${cat} · 20대 검색 급상승</p>
      <h2 class="kw" style="${kwSize(c.keyword)}">${esc(c.keyword)}</h2>
      ${S.heroImg ? "" : `<div class="bigic">${icon(c.keyword)}</div>`}
      ${S.heroImg ? '<p class="imgnote">이미지는 분위기 예시 · 실제 상품은 판매처 링크에서</p>' : ""}
      <span class="badge">검색 ▲ ${Math.round(c.growth)}%</span>
      <div class="chart"><div class="lb"><span>최근 ${c.series.length}주 검색 추이</span><span>네이버 데이터랩</span></div>${spark(c.series)}</div>
      ${c.reason ? `<div class="why"><b>${c.origin === "AI 발견" ? ((c.sources || []).length ? "AI가 기사에서 새로 발견" : "AI가 새로 제안 (기사 출처 없음, 검색 데이터로 검증)") : "기사에서도 언급"}</b> ${esc(c.reason)}
        ${(c.sources || []).map(x => `<a href="${esc(x.link)}" target="_blank" rel="noopener">${esc(x.source)} ${esc(x.date)} ↗</a>`).join("")}</div>` : ""}
      <p class="tagline">Street<br>Pick</p>
    </div>`;
}

// ---------- 가격 비교 ----------
function addRow(kw, o = {}) {
  S.rows[kw].push({ id: ++S.seq, kind: "me", on: true, mall: "", title: "", price: "", regular: "", link: "", memo: "", ...o });
}

function renderCompare() {
  const kw = S.sel, r = S.run, need = S.status.min_picks;
  const [naver, musinsa] = r.search_links[kw], hist = r.history[kw] || [], last = hist[hist.length - 1];
  const rows = S.rows[kw];
  const valid = rows.filter(x => x.on && num(x.price) > 0 && String(x.mall).trim());
  const best = valid.length ? Math.min(...valid.map(x => num(x.price))) : null;
  const n = valid.length;
  const order = [...rows].sort((a, b) => (num(a.price) || 1e12) - (num(b.price) || 1e12));
  $("#cmpBody").innerHTML = `
    <div class="cmp-head"><span class="k">${esc(kw)}</span>
      <span class="need${n >= need ? " ok" : ""}">${n >= need ? `${n}곳 · 카드에 들어감` : `판매처 ${n}/${need}곳`}</span></div>
    <div class="links">
      <a href="${esc(naver)}" target="_blank" rel="noopener">네이버 낮은가격순 ↗</a>
      <a href="${esc(musinsa)}" target="_blank" rel="noopener">무신사 검색 ↗</a>
      ${last ? `<button data-hist>지난 확인 가격 (${esc(last.checked_at.slice(5, 10))})</button>` : ""}
      ${S.status.ai_prices && !r.mock ? '<button class="ai" data-ai>AI 후보 찾기</button>'
        : '<span class="ai-off" title="AI가 판매처·가격을 찾는 기능은 Gemini 유료(결제 등록) 키에서만 돼요. 지금은 사람이 직접 넣어요">AI 가격 찾기 · 유료 키 필요</span>'}
    </div>
    <p class="sortby">Sort by: <b>Lowest Price</b></p>
    ${order.map(x => offerHtml(x, best, kw)).join("")}
    <button class="addrow" data-add>+ 판매처 추가</button>
    <p class="desc small"><b>Go to Store</b>는 상품 링크가 있으면 그 상품 페이지로 바로 가요(링크가 없으면 검색 결과). 사진은 카테고리 예시예요.<br>링크를 열어 가격을 확인하고 <b>체크한 판매처만</b> 카드에 들어가요. 쿠폰가·첫 구매가 말고 누구나 내는 가격을 적어 주세요.</p>`;
}

function offerHtml(r, best, kw) {
  const p = num(r.price), reg = num(r.regular);
  const pct = p && reg > p ? Math.round((reg - p) / reg * 100) : 0;
  const isBest = !!(r.on && p && p === best && String(r.mall).trim());
  const tag = { ai: '<span class="tag ai">AI 후보</span>', old: '<span class="tag old">지난 확인</span>', sample: '<span class="tag sample">샘플</span>', me: "" }[r.kind];
  const ph = photo(kw), lk = storeLink(r, kw);
  const thumb = `<div class="thumb">${ph ? `<img src="${ph}" alt="">` : icon(kw)}</div>`;
  const store = `<a class="store${lk.direct ? "" : " search"}" href="${esc(lk.href)}" target="_blank" rel="noopener">${lk.label}</a>`;
  const memo = r.memo ? `<div class="memo${r.check === "통과" ? " pass" : ""}">${esc(r.memo)}</div>` : "";
  if (!r.edit) return `<div class="offer card${isBest ? " best" : ""}${r.on ? "" : " off"}" data-id="${r.id}">
    <span class="bestbadge corner"${isBest ? "" : " hidden"}>BEST PRICE</span>
    <div class="ob">${thumb}
      <div class="info">
        <div class="row1"><input type="checkbox" class="use" data-f="on" ${r.on ? "checked" : ""} aria-label="이 판매처 사용">
          <b class="mallname">${esc(r.mall) || "쇼핑몰 이름 없음"}</b>${tag}</div>
        <div class="ttl">${esc(r.title) || "상품명 없음"}</div>
        <div class="pp">${reg > p && p ? `<s>${won(reg)}</s>` : ""}<span class="big">${p ? won(p) : "가격 미입력"}</span>
          <span class="pct${pct ? "" : " none"}">${pct ? pct + "% ↓" : "세일 없음"}</span></div>
      </div></div>
    <div class="acts">${store}<button class="ed" data-edit title="수정">✎ 수정</button><button class="x" data-del title="삭제">×</button></div>
    ${memo}</div>`;
  return `<div class="offer editing${isBest ? " best" : ""}${r.on ? "" : " off"}" data-id="${r.id}">
    <div class="row1"><input type="checkbox" class="use" data-f="on" ${r.on ? "checked" : ""} aria-label="이 판매처 사용">
      <input class="t mall" data-f="mall" value="${esc(r.mall)}" placeholder="쇼핑몰 이름">
      <span class="bestbadge"${isBest ? "" : " hidden"}>BEST PRICE</span>${tag}<button class="x" data-del title="삭제">×</button></div>
    <input class="t title" data-f="title" value="${esc(r.title)}" placeholder="상품명">
    <div class="prices">
      <div><label>판매가</label><input class="t p" data-f="price" inputmode="numeric" value="${p ? won(p) : ""}" placeholder="₩ 0"></div>
      <div><label>정가 (할인 전, 선택)</label><input class="t r" data-f="regular" inputmode="numeric" value="${reg ? won(reg) : ""}" placeholder="—"></div>
      <span class="pct${pct ? "" : " none"}">${pct ? pct + "% ↓" : "세일 없음"}</span></div>
    <div class="row3"><input class="link" data-f="link" value="${esc(r.link)}" placeholder="상품 페이지 링크 https:// (붙여 넣으면 Go to Store 가 그 상품으로 바로 가요)">
      <button class="done" data-done>완료</button></div>
    ${memo}</div>`;
}

// 입력할 때마다 상태만 고치고, 화면은 '그 자리에서' 갱신한다 (다시 그리면 커서가 사라짐)
$("#cmpBody").addEventListener("input", e => {
  const box = e.target.closest(".offer"); if (!box || !e.target.dataset.f) return;
  const row = S.rows[S.sel].find(x => x.id === +box.dataset.id), f = e.target.dataset.f;
  row[f] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
  if (row.kind === "old" && f !== "on") { row.kind = "me"; row.checked_at = ""; box.querySelector(".tag.old")?.remove(); }
  if (f === "link" && !String(row.mall).trim()) {
    const m = mallFromLink(row.link.trim()); if (m) { row.mall = m; const el = box.querySelector(".mall"); if (el) el.value = m; }
  }
  refreshCompare();
});
$("#cmpBody").addEventListener("change", e => {   // 가격 칸을 벗어나면 ₩ 형식으로 정리
  if (["price", "regular"].includes(e.target.dataset.f)) { const v = num(e.target.value); e.target.value = v ? won(v) : ""; }
});
function refreshCompare() {
  const rows = S.rows[S.sel], need = S.status.min_picks;
  const valid = rows.filter(x => x.on && num(x.price) > 0 && String(x.mall).trim());
  const best = valid.length ? Math.min(...valid.map(x => num(x.price))) : null;
  document.querySelectorAll("#cmpBody .offer").forEach(box => {
    const r = rows.find(x => x.id === +box.dataset.id); if (!r) return;
    const p = num(r.price), reg = num(r.regular), pct = p && reg > p ? Math.round((reg - p) / reg * 100) : 0;
    const isBest = !!(r.on && p && p === best && String(r.mall).trim());
    box.classList.toggle("best", isBest); box.classList.toggle("off", !r.on);
    box.querySelector(".bestbadge").hidden = !isBest;
    const el = box.querySelector(".pct"); el.textContent = pct ? pct + "% ↓" : "세일 없음"; el.classList.toggle("none", !pct);
  });
  const n = valid.length, h = $("#cmpBody .need");
  h.className = "need" + (n >= need ? " ok" : ""); h.textContent = n >= need ? `${n}곳 · 카드에 들어감` : `판매처 ${n}/${need}곳`;
  renderTiles();
}
$("#cmpBody").addEventListener("click", e => {
  const kw = S.sel;
  const ed = e.target.closest("[data-edit],[data-done]");
  if (ed) { const row = S.rows[kw].find(x => x.id === +ed.closest(".offer").dataset.id); row.edit = !!ed.dataset.edit || ed.hasAttribute("data-edit"); renderCompare();
    if (row.edit) $(`#cmpBody .offer[data-id="${row.id}"] .p`)?.focus(); return; }
  if (e.target.closest("[data-add]")) { addRow(kw, { edit: true }); renderCompare(); renderTiles(); $("#cmpBody .offer:last-of-type .mall")?.focus(); }
  if (e.target.closest("[data-del]")) {
    const id = +e.target.closest(".offer").dataset.id;
    S.rows[kw] = S.rows[kw].filter(x => x.id !== id); renderCompare(); renderTiles();
  }
  if (e.target.closest("[data-hist]")) {
    const h = S.run.history[kw].at(-1);
    h.picks.forEach(p => addRow(kw, { kind: "old", on: false, ...p, regular: p.regular || "", checked_at: h.checked_at,
      memo: `${h.checked_at} 에 확인한 가격이에요. 지금도 같은지 링크로 보고 체크하세요 (카드에 이 확인 시각이 적혀요).` }));
    renderCompare(); renderTiles();
  }
  const ai = e.target.closest("[data-ai]");
  if (ai) busy(ai, "찾는 중…", aiPrices);
});

async function aiPrices() {
  const res = await api("/api/ai-prices", { run_id: S.run.run_id });
  if (!res.found || (!res.available && /429|결제/.test(res.reason || ""))) {
    S.status.ai_prices = false; renderCompare();   // 오류 대신 회색 안내로 바꿈
    toast("AI 가격 찾기는 유료 키에서만 돼요. 판매처를 직접 추가해 주세요", false, 7000); return;
  }
  let n = 0;
  for (const [kw, e] of Object.entries(res.found)) {
    S.rows[kw] = S.rows[kw].filter(x => x.kind !== "ai");
    e.offers.forEach(o => {
      n++;
      addRow(kw, { kind: "ai", on: false, mall: o.mall, title: o.title, price: o.price, regular: o.regular || "", link: o.link,
        check: o.check, model: e.model, evidence: o.evidence, memo: `${o.check}: ${o.notes.join(" / ")}` });
    });
  }
  renderCompare(); renderTiles();
  toast(n ? `AI 후보 ${n}개를 넣었어요. 링크를 열어 확인하고 체크하세요.` : (res.reason || "후보가 없어요"), !n, 8000);
}

function updateCta() {
  const btn = $("#next"), msg = $("#readyMsg");
  if (!S.run) { btn.disabled = true; msg.textContent = "트렌드를 먼저 찾아 주세요"; return; }
  if (S.view === "trend") {
    const ready = S.run.candidates.filter(c => readyCount(c.keyword) >= S.status.min_picks).length;
    const use = Math.min(ready, S.run.top);
    msg.textContent = `카드에 들어갈 아이템 ${use}/${S.run.top}` + (use < S.run.top ? " · 예비 아이템으로 채워도 돼요" : "");
    btn.textContent = "문구 만들기 →"; btn.disabled = use === 0;
  } else if (S.view === "copy") {
    msg.textContent = "숫자·“실시간”·“1위” 같은 표현은 쓸 수 없어요"; btn.textContent = "카드 만들기 →"; btn.disabled = !S.copy;
  } else {
    msg.textContent = `PNG ${S.slides.length}장 + caption.txt`; btn.textContent = "모두 받기 (.zip) ↓"; btn.disabled = !S.slides.length;
  }
}

function rowsForServer() {
  const out = [];
  for (const [kw, rows] of Object.entries(S.rows)) rows.forEach((r, i) => {
    if (!String(r.mall).trim() && !num(r.price)) return;
    out.push({ "승인(O/X)": r.on ? "O" : "X", "아이템": kw, "순번": i + 1, "쇼핑몰": r.mall, "상품명": r.title,
      "판매가": String(num(r.price) || ""), "정가(선택)": String(num(r.regular) || ""), "상품링크": r.link,
      "AI 근거": r.kind === "ai" ? `AI ${r.model}: ${r.evidence || ""}` : "", "확인시각": r.kind === "old" ? r.checked_at : "" });
  });
  return out;
}

// ---------- 문구 ----------
async function makeCopy() {
  const res = await api("/api/copy", { run_id: S.run.run_id, rows: rowsForServer() });
  if (!res.ok) { toast(res.problems.join(" / "), true, 9000); return; }
  S.copy = res.copy; S.limits = res.limits; S.banned = res.banned;
  const fb = res.meta.fallback || res.meta.model.startsWith("fallback");
  $("#copyMeta").innerHTML = `문구: <b>${esc(res.meta.model)}</b>${fb ? " (AI 실패·키 없음 → 고정 문구. 직접 고쳐 주세요)" : ""}`
    + (res.problems.length ? `<br>가격 검사: ${res.problems.map(esc).join(" · ")}` : "")
    + `<br>카드 아이템: ${res.items.map(i => `${esc(i.keyword)}${i.sale ? "" : " (세일 없음)"}`).join(", ")}`;
  renderCopy();
  document.querySelector('#nav [data-v="copy"]').disabled = false;
  show("copy");
}
function field(path, label, value, limit, area = false) {
  const v = esc(value);
  return `<div class="cf" data-path="${path}" data-limit="${limit || ""}"><label><span>${label}</span><span class="cnt"></span></label>
    ${area ? `<textarea rows="${area}">${v}</textarea>` : `<input type="text" value="${v}">`}</div>`;
}
function renderCopy() {
  const c = S.copy, L = S.limits;
  $("#copyForm").innerHTML = `<div class="cform">
    <div class="cgroup"><h4>표지</h4>
      ${field("cover_title", "제목 (2줄, 줄마다 12자 이내)", c.cover_title.replace(/\\n/g, "\n"), 26, 2)}
      ${field("cover_sub", "부제", c.cover_sub, 24)}</div>
    ${c.items.map((it, i) => `<div class="cgroup"><h4>${String(i + 1).padStart(2, "0")} ${esc(it.keyword)}</h4>
      ${field(`items.${i}.headline`, "헤드라인", it.headline, L.headline)}
      ${field(`items.${i}.why`, "왜 지금", it.why, L.why)}
      ${field(`items.${i}.tip`, "스타일링 팁", it.tip, L.tip)}</div>`).join("")}
    <div class="cgroup"><h4>캡션</h4>
      ${field("caption_intro", "캡션 첫 문장", c.caption_intro, 0, 3)}
      ${field("hashtags", "해시태그 (띄어쓰기로 구분)", c.hashtags.join(" "), 0)}</div></div>`;
  $("#copyForm").oninput = e => { const f = e.target.closest(".cf"); if (f) checkField(f); };
  document.querySelectorAll(".cf").forEach(checkField);
  $("#copyProblems").classList.add("hidden");
}
function checkField(f) {
  const v = f.querySelector("input,textarea").value, isTitle = f.dataset.path === "cover_title";
  const lim = isTitle ? 12 : +f.dataset.limit, cnt = f.querySelector(".cnt");
  const len = isTitle ? Math.max(...v.split("\n").map(s => s.length)) : v.length;
  const hasNum = /\d+\s*(%|원|만원|퍼센트)/.test(v), ban = S.banned.find(b => v.includes(b));
  cnt.textContent = (lim ? `${len}/${lim}자` : `${v.length}자`) + (hasNum ? " · 숫자 금지" : "") + (ban ? ` · '${ban}' 금지` : "");
  cnt.classList.toggle("over", !!((lim && len > lim) || hasNum || ban));
  f.classList.toggle("bad", !!(hasNum || ban));
}
function collectCopy() {
  const c = structuredClone(S.copy);
  document.querySelectorAll(".cf").forEach(f => {
    const v = f.querySelector("input,textarea").value.trim(), p = f.dataset.path.split(".");
    if (p[0] === "items") c.items[+p[1]][p[2]] = v;
    else if (p[0] === "hashtags") c.hashtags = v.split(/[\s,#]+/).filter(Boolean);
    else c[p[0]] = v;
  });
  return c;
}

// ---------- 카드 ----------
async function makeCards(force) {
  const res = await api("/api/cards", { run_id: S.run.run_id, copy: collectCopy(), force });
  const box = $("#copyProblems");
  if (!res.ok) {
    box.innerHTML = `<b>문구 규칙에 걸린 곳이 있어요</b><ul>${res.problems.map(p => `<li>${esc(p)}</li>`).join("")}</ul>
      <button class="ghost" id="forceBtn">확인했어요, 그래도 만들기</button>`;
    box.classList.remove("hidden");
    $("#forceBtn").onclick = () => busy($("#forceBtn"), "카드 만드는 중…", () => makeCards(true));
    box.scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }
  box.classList.add("hidden");
  S.slides = res.slides; S.caption = res.caption;
  $("#zipNote").textContent = `카드 ${res.slides.length}장 (1080×1350) · 아이템 ${res.slides.length - 3}개 + 표지·요약·출처. PNG는 이 브라우저에서 만들어요.`;
  $("#caption").value = res.caption;
  $("#slides").innerHTML = res.slides.map((_, i) => `<div><div class="frame"><iframe title="카드 ${i + 1}" data-i="${i}"></iframe></div>
    <div class="dl"><span>${String(i + 1).padStart(2, "0")} / ${String(res.slides.length).padStart(2, "0")}</span>
    <button class="ghost" data-png="${i}">PNG ↓</button></div></div>`).join("");
  document.querySelectorAll("#slides iframe").forEach(f => {
    f.srcdoc = S.slides[+f.dataset.i].replace("</body>", `<script src="${H2I}"><\/script></body>`);
  });
  $("#slides").onclick = e => {
    const b = e.target.closest("[data-png]"); if (!b) return;
    busy(b, "", async () => { const i = +b.dataset.png; save(await slidePng(i), `stylepick_${String(i + 1).padStart(2, "0")}.png`); });
  };
  document.querySelector('#nav [data-v="cards"]').disabled = false;
  show("cards");
}
function fitFrames() {
  document.querySelectorAll(".frame").forEach(fr => { fr.querySelector("iframe").style.transform = `scale(${fr.clientWidth / 1080})`; });
}
async function slidePng(i) {
  const f = document.querySelector(`#slides iframe[data-i="${i}"]`);
  for (let t = 0; t < 100 && !(f.contentWindow?.htmlToImage && f.contentDocument.readyState === "complete"); t++)
    await new Promise(r => setTimeout(r, 100));
  const w = f.contentWindow;
  if (!w?.htmlToImage) throw new Error("PNG 도구를 불러오지 못했어요. 새로고침해 주세요");
  await w.document.fonts.ready;
  return w.htmlToImage.toPng(w.document.querySelector(".slide"), { width: 1080, height: 1350, pixelRatio: 1, cacheBust: true });
}
function save(href, name) {
  const a = document.createElement("a"); a.href = href; a.download = name; document.body.appendChild(a); a.click(); a.remove();
}
async function downloadZip() {
  const zip = new JSZip();
  for (let i = 0; i < S.slides.length; i++) {
    $("#zipNote").textContent = `PNG ${i + 1}/${S.slides.length} 만드는 중…`;
    zip.file(`stylepick_${String(i + 1).padStart(2, "0")}.png`, (await slidePng(i)).split(",")[1], { base64: true });
  }
  zip.file("caption.txt", S.caption);
  const href = URL.createObjectURL(await zip.generateAsync({ type: "blob" }));
  save(href, `stylepick_${S.run.run_id}.zip`);
  setTimeout(() => URL.revokeObjectURL(href), 5000);
  $("#zipNote").textContent = "다 받았어요. 인스타에 올리기 전에 가격을 한 번 더 확인하세요.";
}

init();
