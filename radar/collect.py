"""1~2단계: 네이버 데이터랩(검색 추이) + 네이버 쇼핑 검색(판매처별 가격) 수집."""
import datetime as dt
import html
import os
import re
import statistics
import urllib.parse

from .util import http_json

# 2026-07-31부터 검색·데이터랩 API는 NAVER API HUB(네이버 클라우드)로 이전됨.
# HUB 키(NAVER_HUB_ID/SECRET)가 있으면 HUB 를, 없으면 예전 개발자센터 키를 쓴다.
HUB = "https://naverapihub.apigw.ntruss.com"
LEGACY = "https://openapi.naver.com"
DATALAB_PATH = {"hub": "/shopping/v1/category/keywords",
                "legacy": "/v1/datalab/shopping/category/keywords"}
# 쇼핑 검색은 HUB 공식 문서 목록에 없음(2026-10 확인) — 경로를 .env 로 바꿀 수 있게 둠
SHOP_PATH = {"hub": "/search/v1/shop", "legacy": "/v1/search/shop.json"}
FASHION_CATS = ("패션의류", "패션잡화")


def _mode():
    if os.environ.get("NAVER_HUB_ID") and os.environ.get("NAVER_HUB_SECRET"):
        return "hub"
    if os.environ.get("NAVER_CLIENT_ID") and os.environ.get("NAVER_CLIENT_SECRET"):
        return "legacy"
    raise RuntimeError(".env 에 NAVER_HUB_ID / NAVER_HUB_SECRET 이 없습니다")


def _url(paths):
    mode = _mode()
    path = paths[mode]
    if paths is SHOP_PATH and mode == "hub":
        path = os.environ.get("NAVER_HUB_SHOP_PATH", path)
    return (HUB if mode == "hub" else LEGACY) + path


def _naver_headers():
    if _mode() == "hub":
        return {"X-NCP-APIGW-API-KEY-ID": os.environ["NAVER_HUB_ID"],
                "X-NCP-APIGW-API-KEY": os.environ["NAVER_HUB_SECRET"]}
    return {"X-Naver-Client-Id": os.environ["NAVER_CLIENT_ID"],
            "X-Naver-Client-Secret": os.environ["NAVER_CLIENT_SECRET"]}


def week_window(today, weeks):
    """지난 일요일까지 끝난 주 단위 구간 (진행 중인 이번 주는 제외)."""
    end = today - dt.timedelta(days=today.weekday() + 1)
    start = end - dt.timedelta(weeks=weeks) + dt.timedelta(days=1)
    return start, end


def growth_pct(series, base_weeks=3):
    """마지막 주 검색지수 vs 직전 base_weeks 주 평균 → 증가율(%)."""
    if len(series) < base_weeks + 1:
        return None
    base = statistics.mean(series[-base_weeks - 1:-1])
    if base == 0:
        return None
    return (series[-1] - base) / base * 100


def fetch_trends(cfg, today, candidates=None):
    """후보 키워드별 주간 검색지수를 받아 증가율을 계산한다.

    데이터랩은 한 번에 키워드 5개까지, 값은 '그 요청 안에서의 상대값'이라
    배치끼리 절대 비교는 못 한다. 그래서 각 키워드의 자기 자신 대비 증가율로 순위를 매긴다.
    candidates 를 주지 않으면 config 의 고정 후보를 쓴다.
    """
    start, end = week_window(today, cfg["weeks"])
    expected = [(start + dt.timedelta(weeks=i)).isoformat() for i in range(cfg["weeks"])]
    audience = cfg.get("audience", {})

    by_cat = {}
    for c in candidates or cfg["candidates"]:
        by_cat.setdefault(c["category"], []).append(c["keyword"])

    # 12/04: 묶음마다 기준 키워드(anchor)를 함께 넣는다. 그러면 '기준 대비 검색량'으로 묶음끼리 비교할 수 있다.
    # (전에는 큰 키워드와 같은 묶음에 들어간 작은 키워드가 '검색량 작음'으로 억울하게 탈락)
    anchors = cfg.get("anchors", {})
    trends, seen = [], set()
    for cat, keywords in by_cat.items():
        anchor = anchors.get(cat)
        others = [k for k in dict.fromkeys(keywords) if k != anchor]
        size = 4 if anchor else 5
        for i in range(0, len(others), size):
            batch = others[i:i + size] + ([anchor] if anchor else [])
            body = {
                "startDate": start.isoformat(), "endDate": end.isoformat(),
                "timeUnit": "week", "category": cat,
                "keyword": [{"name": k, "param": [k]} for k in batch],
            }
            for key in ("ages", "gender", "device"):
                if audience.get(key):
                    body[key] = audience[key]
            res = http_json(_url(DATALAB_PATH), _naver_headers(), body)
            rows = {}
            for r in res["results"]:
                by_period = {d["period"]: d["ratio"] for d in r["data"]}
                rows[r["title"]] = [by_period.get(p, 0.0) for p in expected]
            anchor_last = rows.get(anchor, [0])[-1] if anchor else 0
            for kw, series in rows.items():
                if kw in seen:  # 기준 키워드는 매 묶음에 들어가지만 한 번만 기록
                    continue
                seen.add(kw)
                trends.append({"keyword": kw, "category": cat, "periods": expected, "series": series,
                               "growth": growth_pct(series),
                               "vs_anchor": round(series[-1] / anchor_last, 3) if anchor_last else None,
                               "anchor": anchor})
    return trends, (start, end)


def big_enough(t, cfg):
    """검색량이 너무 작아 증가율이 착시일 수 있는 키워드를 거른다."""
    if t.get("vs_anchor") is not None:
        return t["vs_anchor"] >= cfg.get("min_vs_anchor", 0.05)
    return t["series"][-1] >= cfg["min_last_ratio"]


def norm_kw(kw):
    """'어그 부츠' 와 '어그부츠' 를 같은 아이템으로 본다."""
    return re.sub(r"\s+", "", kw or "")


def rank_trends(trends, cfg):
    # 12/06: ▲3% 같은 작은 증가는 '급상승'이 아니므로 뺀다 (config min_rank_growth, 기본 10%)
    floor = cfg.get("min_rank_growth", 10)
    ok = [t for t in trends if t["growth"] is not None and t["growth"] >= floor and big_enough(t, cfg)]
    ok.sort(key=lambda t: t["growth"], reverse=True)
    seen, out = set(), []
    for t in ok:  # 띄어쓰기만 다른 같은 아이템은 한 번만 (증가율 높은 쪽)
        k = norm_kw(t["keyword"])
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def fetch_offers(keyword, cfg):
    """네이버 쇼핑 검색 결과를 판매처·가격 목록으로 정리한다."""
    q = urllib.parse.urlencode({"query": keyword, "display": cfg["price_results"], "sort": "sim"})
    res = http_json(f"{_url(SHOP_PATH)}?{q}", _naver_headers())
    items = []
    for it in res.get("items", []):
        title = html.unescape(re.sub(r"<[^>]+>", "", it.get("title", "")))
        if any(w in title for w in cfg["exclude_words"]):
            continue
        if it.get("category1") not in FASHION_CATS:
            continue
        price = int(it.get("lprice") or 0)
        if price <= 0:
            continue
        items.append({"title": title, "price": price,
                      "mall": it.get("mallName") or "",
                      "brand": it.get("brand") or "",
                      "link": it.get("link"), "image": it.get("image")})
    return summarize_offers(keyword, items, cfg)


def summarize_offers(keyword, items, cfg):
    checked_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    if len(items) < cfg["min_offers"]:
        return {"keyword": keyword, "n": len(items), "picks": [], "checked_at": checked_at}
    median = int(statistics.median(i["price"] for i in items))
    # 중간가의 일정 비율 미만은 부속품·짝퉁·다른 상품일 가능성이 높아 제외
    floor = median * cfg["min_price_ratio"]
    picks, seen_malls = [], set()
    for it in sorted(items, key=lambda i: i["price"]):
        if it["price"] < floor or it["mall"] in seen_malls:
            continue
        picks.append(it)
        seen_malls.add(it["mall"])
        if len(picks) == cfg["picks_per_item"]:
            break
    lowest = picks[0]["price"] if picks else None
    save = round((median - lowest) / median * 100) if lowest else None
    return {"keyword": keyword, "n": len(items), "median": median,
            "lowest": lowest, "save_vs_median": save,
            "picks": picks, "checked_at": checked_at}
