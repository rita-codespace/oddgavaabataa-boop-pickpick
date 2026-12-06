"""3단계 업그레이드 B: AI가 판매처·가격 후보를 찾고 → 코드가 검사 → 사람은 승인(O)만.

네이버 쇼핑 검색 API가 없어서(2026-10) 가격을 사람이 다 찾아 적었는데, 아이템당 3~5분이 걸렸다.
이제 Gemini 가 Google 검색(grounding)으로 상품 페이지를 찾아 후보를 적고,
코드가 판매처·가격 형식·링크(페이지에 그 가격이 실제로 있는지)를 검사해 가격표에 미리 채운다.
사람은 링크를 눌러 보고 맞으면 승인 칸에 O 만 적는다.

AI가 찾은 가격은 틀릴 수 있다(옛 가격, 쿠폰가, 다른 상품). 그래서 승인(O) 없는 AI 후보는 카드에 절대 들어가지 않는다.
"""
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request

from .util import http_json

# 알고 있는 국내 패션 판매처 (도메인 → 표시 이름). 목록에 없으면 버리지 않고 '모르는 판매처'로 표시.
KNOWN_MALLS = {
    "musinsa.com": "무신사", "29cm.co.kr": "29CM", "wconcept.co.kr": "W컨셉", "zigzag.kr": "지그재그",
    "a-bly.com": "에이블리", "kream.co.kr": "KREAM", "ssfshop.com": "SSF샵", "lfmall.co.kr": "LF몰",
    "thehandsome.com": "더한섬닷컴", "hfashionmall.com": "H패션몰", "ssg.com": "SSG", "lotteon.com": "롯데ON",
    "coupang.com": "쿠팡", "11st.co.kr": "11번가", "gmarket.co.kr": "G마켓", "auction.co.kr": "옥션",
    "smartstore.naver.com": "네이버 스마트스토어", "brand.naver.com": "네이버 브랜드스토어",
    "shopping.naver.com": "네이버쇼핑", "uniqlo.com": "유니클로", "gu-global.com": "GU", "zara.com": "자라",
    "hm.com": "H&M", "spao.com": "스파오", "topten10mall.com": "탑텐", "cos.com": "COS",
    "nike.com": "나이키", "adidas.co.kr": "아디다스", "newbalance.co.kr": "뉴발란스", "drmartens.co.kr": "닥터마틴",
    "ugg.com": "UGG", "kolonmall.com": "코오롱몰", "gsshop.com": "GS샵", "cjonstyle.com": "CJ온스타일",
    "hmall.com": "현대Hmall", "shinsegaev.com": "신세계V", "8seconds.co.kr": "에잇세컨즈",
}
MIN_PRICE, MAX_PRICE = 3_000, 3_000_000

SYSTEM = """너는 한국 온라인 패션 쇼핑몰의 가격을 조사하는 조사원이다. Google 검색으로 실제 상품 페이지를 찾는다.

규칙:
- 검색 결과에서 직접 확인한 상품만 적는다. 못 찾았으면 빈 목록을 돌려준다. 가격을 추측하거나 지어내지 마라.
- 판매처(쇼핑몰)가 서로 다른 상품을 고른다. 같은 쇼핑몰은 1개만.
- 가격은 누구나 내는 일반 판매가. 첫 구매가·신규회원가·쿠폰 적용가·카드 할인가·앱 전용가는 쓰지 마라.
- 정가(regular)는 페이지에 할인 전 가격이 함께 보일 때만 적고, 아니면 null.
- url 은 검색 결과 목록이 아니라 상품 상세 페이지 주소.
- 키즈·중고·렌탈·해외직구·액세서리 부속품은 제외.
- 반드시 아래 JSON 만 출력한다 (설명 문장, 코드블록 표시 없이).

{"offers": [{"mall": "쇼핑몰 이름", "title": "상품명", "price": 49900, "regular": 69000 또는 null,
             "url": "https://...", "evidence": "가격을 본 곳 한 줄 (예: 무신사 상품 페이지 판매가)"}]}"""


def _prompt(keyword, kind, n):
    return (f"'{keyword}' ({kind}, 20대가 찾는 아이템)을 지금 한국 온라인 쇼핑몰에서 파는 상품을 찾아줘.\n"
            f"판매처가 서로 다른 상품 {n}개까지, 가성비·중간·프리미엄 가격대가 섞이면 좋아. JSON 만.")


GEMINI_MODELS = ["gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]  # 12/04: 2.5-flash 는 새 사용자 404


def _call_gemini_search(prompt):
    """Google 검색 grounding 을 켠 Gemini 호출. (텍스트, 검색 출처 목록, 모델) 반환.

    검색 도구를 켜면 responseMimeType=JSON 을 같이 쓸 수 없어 프롬프트로 JSON 을 요구하고 직접 파싱한다.
    """
    models = [os.environ["GEMINI_SEARCH_MODEL"]] if os.environ.get("GEMINI_SEARCH_MODEL") else GEMINI_MODELS
    body = {"systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"temperature": 0.1}}
    for i, model in enumerate(models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            res = http_json(url, {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, body, timeout=90)
        except RuntimeError as e:
            if any(s in str(e) for s in ("HTTP 404", "HTTP 400")) and i < len(models) - 1:
                continue  # 모델 이름이 없거나 검색 도구를 지원하지 않으면 다음 후보
            raise
        cand = res["candidates"][0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
        chunks = cand.get("groundingMetadata", {}).get("groundingChunks", [])
        sources = [c["web"].get("title", "") for c in chunks if c.get("web")]
        return text, sources, f"gemini:{model}+google_search"


def _parse(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)  # 앞뒤에 설명이 붙어 와도 JSON 부분만
    data = json.loads(m.group(0) if m else text)
    return data.get("offers", []) if isinstance(data, dict) else data


def _won(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    digits = re.sub(r"[^\d]", "", str(value))
    return int(digits) if digits else None


def mall_of(url):
    host = (urllib.parse.urlparse(url or "").hostname or "").lower()
    for domain, name in KNOWN_MALLS.items():
        if host == domain or host.endswith("." + domain):
            return domain, name
    return host, None


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")


def resolve_redirect(url, timeout=12):
    """Google 검색 답에 상품 주소 대신 vertexaisearch 전달 링크가 오면 실제 판매처 주소로 바꾼다."""
    if "vertexaisearch.cloud.google.com" not in url:
        return url
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.geturl()
    except Exception:
        return url


def check_link(url, price, timeout=12):
    """상품 페이지를 열어 그 가격이 페이지에 있는지 본다. (상태, 설명) 반환.

    상태: ok(페이지에 가격 있음) / no_price(열리지만 가격 못 찾음, 앱·로그인 화면일 수 있음) / fail(안 열림)
    """
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read(3_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return "fail", f"링크 열기 실패 HTTP {e.code}"
    except Exception as e:
        return "fail", f"링크 열기 실패 ({type(e).__name__})"
    if re.search(rf"(?<!\d){price:,}(?!\d)|(?<![\d,]){price}(?![\d,])", html):
        return "ok", "페이지에 이 가격 있음"
    return "no_price", "페이지는 열리지만 이 가격을 못 찾음"


def validate(keyword, raw_offers, cfg, link_check=True):
    """AI 후보를 검사한다. 통과·의심 후보 모두 돌려주되 '자동 검사' 메모를 붙인다. 형식이 틀린 건 버린다."""
    exclude = cfg.get("exclude_words", [])
    kept, dropped, seen_malls = [], [], set()
    for o in raw_offers:
        title = str(o.get("title") or "").strip()
        url = str(o.get("url") or "").strip()
        price, regular = _won(o.get("price")), _won(o.get("regular"))
        if not price or not (MIN_PRICE <= price <= MAX_PRICE):
            dropped.append(f"{title or '?'}: 가격 형식 이상({o.get('price')})")
            continue
        if not url.startswith(("http://", "https://")):
            dropped.append(f"{title or '?'}: 링크 없음")
            continue
        if link_check:
            url = resolve_redirect(url)
        if any(w in title for w in exclude):
            dropped.append(f"{title}: 제외 단어 포함")
            continue
        domain, known = mall_of(url)
        if domain in seen_malls:
            dropped.append(f"{title}: 같은 판매처 중복({domain})")
            continue
        seen_malls.add(domain)
        notes = []
        if not known:
            notes.append(f"모르는 판매처({domain})")
        if regular and regular < price:
            notes.append("정가<판매가라 정가 지움")
            regular = None
        elif regular == price:
            regular = None
        if regular and (regular - price) / regular > 0.8:
            notes.append("할인 80% 넘음, 의심")
        kept.append({"mall": known or str(o.get("mall") or domain).strip(), "title": title or keyword,
                     "price": price, "regular": regular, "link": url,
                     "evidence": str(o.get("evidence") or "").strip(), "notes": notes})

    if len(kept) >= 3:  # 다른 후보보다 지나치게 싼 것은 키즈·부속품일 가능성
        med = statistics.median(k["price"] for k in kept)
        for k in kept:
            if k["price"] < med * cfg.get("min_price_ratio", 0.35):
                k["notes"].append("다른 후보보다 너무 쌈, 다른 상품일 수 있음")
    for k in kept:
        if link_check:
            status, msg = check_link(k["link"], k["price"])
            k["link_status"] = status
            k["notes"].insert(0, msg)
        else:
            k["link_status"] = "skip"
            k["notes"].insert(0, "링크 검사 안 함")
        if not k["regular"]:
            k["notes"].append("세일 없음(정가 정보 없음)")
        k["check"] = "통과" if k["link_status"] == "ok" and not any(
            "의심" in n or "모르는" in n or "너무 쌈" in n for n in k["notes"]) else "직접 확인"
    # 링크까지 확인된 것 → 의심 표시 없는 것 → 싼 순
    kept.sort(key=lambda k: (k["check"] != "통과", any("의심" in n or "너무 쌈" in n for n in k["notes"]), k["price"]))
    return kept, dropped


def find_offers(candidates, cfg, per_item=4, link_check=True, call=None, log=print):
    """아이템마다 AI 가격 후보를 찾는다. {keyword: {"offers": [...], "dropped": [...], "sources": [...], ...}}."""
    call = call or _call_gemini_search
    result, quota_out = {}, False
    for c in candidates:
        kw = c["keyword"]
        kind = "신발·잡화" if c.get("category") == "50000001" else "의류"
        t0 = time.time()
        entry = {"offers": [], "dropped": [], "sources": [], "model": "", "error": ""}
        if quota_out:  # 12/04 확인: 무료 키는 Google 검색 연동이 429 → 나머지 아이템도 시도하지 않음
            entry["error"] = "AI 가격 찾기 건너뜀(Gemini 검색 한도 없음: 결제 등록 필요)"
            result[kw] = entry
            continue
        for attempt in (1, 2):
            try:
                text, sources, model = call(_prompt(kw, kind, per_item))
                entry.update(sources=sources, model=model)
                offers, dropped = validate(kw, _parse(text), cfg, link_check)
                entry.update(offers=offers, dropped=dropped, error="")
                break
            except (json.JSONDecodeError, KeyError, IndexError, AttributeError) as e:
                entry["error"] = f"AI가 후보를 못 찾음(답 형식 오류 {type(e).__name__})"
            except Exception as e:
                entry["error"] = f"AI 호출 실패: {e}"[:200]
                if not any(s in str(e) for s in ("HTTP 503", "HTTP 429", "timed out")):
                    break
                time.sleep(5)
        if "HTTP 429" in entry["error"]:
            quota_out = True
            entry["error"] = "AI 가격 찾기 실패(Gemini 검색 429: 무료 키는 검색 연동 불가, 결제 등록 필요)"
        entry["seconds"] = round(time.time() - t0, 1)
        ok = sum(1 for o in entry["offers"] if o["check"] == "통과")
        log(f"   {kw}: 후보 {len(entry['offers'])}개 (자동 검사 통과 {ok}), 버림 {len(entry['dropped'])}"
            + (f" ⚠ {entry['error']}" if entry["error"] else "") + f" [{entry['seconds']}초]")
        result[kw] = entry
    return result
