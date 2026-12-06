"""0단계: AI가 최근 패션 기사·블로그에서 '새로 뜨는 아이템' 후보를 찾는다.

고정 후보 22개만 순위 매기면 "겨울엔 어그" 같은 뻔한 결과만 나온다(12/02 회고).
그래서 네이버 뉴스·블로그 검색(API HUB)으로 최근 글을 모으고, Gemini 가 글에서 상품 키워드를 뽑는다.
AI 가 뽑은 후보는 그대로 쓰지 않고 다음 단계(쇼핑인사이트)에서 실제 검색 증가가 확인된 것만 남긴다.

- Gemini 구글 검색 연동은 무료 키에서 429 (2026-12-04 확인) → 네이버 뉴스·블로그 API 사용
- 뉴스·블로그 API 가 꺼져 있으면(401) Gemini 지식만으로 후보를 내고 '출처 없음'으로 표시
"""
import datetime as dt
import email.utils
import html
import json
import re
import urllib.parse

from . import collect, writer
from .util import http_json

CATS = {"의류": "50000000", "잡화": "50000001"}

SYSTEM = """너는 20대 패션 트렌드 리서처다. 주어진 최근 기사·블로그 글 목록에서
'요즘 새로 뜨거나 다시 뜨는 패션 아이템'을 찾아 네이버 쇼핑 검색어로 바꾼다.

규칙:
- keyword 는 사람들이 네이버 쇼핑에 실제로 칠 만한 짧은 상품 검색어(2~10자). 예: "레그워머", "퍼 숏패딩", "스웨이드 로퍼"
- 브랜드명만, 스타일 이름만(예: "발레코어", "올드머니"), 색 이름만은 안 된다. 스타일이면 그 스타일의 대표 상품으로 바꾼다.
- 반드시 글 내용에 근거가 있는 것만. 근거 글 번호(doc_ids)를 적는다. 지어내지 마라.
- category 는 "의류" 또는 "잡화"(신발·가방·모자·액세서리).
- reason 은 글에 나온 사실로 한 문장(40자 이내). 숫자·순위는 글에 있을 때만.
- 이미 아는 흔한 시즌 아이템보다 이번 시즌에 새로 언급되는 것을 우선한다.
- 최대 {n}개, JSON 배열만 출력:
[{"keyword": "...", "category": "의류", "reason": "...", "doc_ids": [1, 3]}]"""

SYSTEM_NO_DOCS = """너는 20대 패션 트렌드 리서처다. 지금 시즌에 한국 20대가 새로 찾기 시작할 만한
패션 아이템을 네이버 쇼핑 검색어(2~10자)로 제안한다. 브랜드명·스타일 이름만은 안 된다.
최대 {n}개, JSON 배열만 출력:
[{"keyword": "...", "category": "의류 또는 잡화", "reason": "한 문장", "doc_ids": []}]"""


def _clean(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def _doc_date(item):
    if item.get("pubDate"):  # 뉴스: RFC 822
        return email.utils.parsedate_to_datetime(item["pubDate"]).date()
    if item.get("postdate"):  # 블로그: YYYYMMDD
        return dt.datetime.strptime(item["postdate"], "%Y%m%d").date()
    return None


def fetch_docs(cfg, today):
    """뉴스·블로그 최근 글을 모은다. API 가 꺼져 있으면 ([], 오류문구)."""
    d = cfg["discover"]
    since = today - dt.timedelta(days=d["days"])
    docs, seen = [], set()
    for kind in ("news", "blog"):
        for query in d["queries"]:
            q = urllib.parse.urlencode({"query": query, "display": d["per_query"], "sort": "date"})
            url = collect.HUB + f"/search/v1/{kind}?{q}"
            try:
                res = http_json(url, collect._naver_headers())
            except RuntimeError as e:
                if "HTTP 401" in str(e):
                    return [], f"네이버 {kind} 검색 API 가 꺼져 있음 (API HUB 앱에서 활성화 필요)"
                raise
            for it in res.get("items", []):
                link = it.get("originallink") or it.get("link")
                day = _doc_date(it)
                if link in seen or (day and day < since):
                    continue
                seen.add(link)
                docs.append({"id": len(docs) + 1, "kind": "뉴스" if kind == "news" else "블로그",
                             "date": day.isoformat() if day else "", "title": _clean(it.get("title")),
                             "desc": _clean(it.get("description"))[:160], "link": link,
                             "source": urllib.parse.urlparse(link).netloc.replace("www.", "")})
    return docs, ""


def propose(cfg, today):
    """AI 후보 목록과 근거 글을 돌려준다: (proposals, docs, meta)."""
    n = cfg["discover"]["max_proposals"]
    docs, warn = fetch_docs(cfg, today)
    if docs:
        listing = "\n".join(f"[{d['id']}] ({d['kind']} {d['date']}) {d['title']} — {d['desc']}" for d in docs)
        system = SYSTEM.replace("{n}", str(n))
        prompt = f"오늘은 {today}. 최근 {cfg['discover']['days']}일 글 {len(docs)}개:\n{listing}"
    else:
        system = SYSTEM_NO_DOCS.replace("{n}", str(n))
        prompt = f"오늘은 {today}. 후보를 제안해."
    text, model = writer.call_gemini(system, prompt)
    raw = writer._parse(text)
    if isinstance(raw, dict):
        raw = next((v for v in raw.values() if isinstance(v, list)), [])

    by_id = {d["id"]: d for d in docs}
    proposals, seen = [], set()
    for p in raw:
        kw = re.sub(r"\s+", " ", str(p.get("keyword", ""))).strip()
        if not (2 <= len(kw) <= 12) or kw in seen:
            continue
        refs = [by_id[i] for i in p.get("doc_ids", []) if isinstance(i, int) and i in by_id]
        if docs and not refs:  # 근거 글이 없는 후보는 버린다 (지어낸 것일 수 있음)
            continue
        seen.add(kw)
        proposals.append({"keyword": kw, "category": CATS.get(p.get("category"), "50000000"),
                          "reason": str(p.get("reason", ""))[:60],
                          "sources": [{k: r[k] for k in ("kind", "date", "title", "source", "link")} for r in refs[:3]]})
    meta = {"model": model, "docs": len(docs), "warning": warn,
            "mode": "기사·블로그 근거" if docs else "AI 지식만 (출처 없음)"}
    return proposals[:n], docs, meta


def verify(proposals, trends, cfg):
    """쇼핑인사이트 결과로 AI 후보를 통과/탈락 판정한다."""
    by_kw = {t["keyword"]: t for t in trends}
    report = []
    for p in proposals:
        t = by_kw.get(p["keyword"])
        if not t or not any(t["series"]):
            verdict = "탈락: 쇼핑 검색 데이터 없음"
        elif t["growth"] is None:
            verdict = "탈락: 증가율 계산 불가"
        elif not collect.big_enough(t, cfg):
            size = (f"기준 '{t['anchor']}'의 {t['vs_anchor'] * 100:.0f}%" if t.get("vs_anchor") is not None
                    else f"지난주 지수 {t['series'][-1]:.1f}")
            verdict = f"탈락: 검색량이 너무 작음 ({size})"
        elif t["growth"] <= 0:
            verdict = f"탈락: 검색이 늘지 않음 ({t['growth']:.0f}%)"
        elif t["growth"] < cfg["discover"].get("min_growth", 20):
            verdict = f"보류: 증가가 작음 (▲{t['growth']:.0f}%)"
        else:
            verdict = f"통과: 검색 ▲{t['growth']:.0f}%"
        report.append(dict(p, verdict=verdict, growth=t["growth"] if t else None,
                           vs_anchor=t.get("vs_anchor") if t else None))
    return report
