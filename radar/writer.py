"""3단계: 수집한 숫자를 바탕으로 카드 문구·게시 문구를 AI가 작성한다.

가격·증가율 같은 숫자는 AI가 쓰지 않는다. 카드에는 코드가 API 값을 그대로 넣고,
AI는 헤드라인·설명·스타일링 팁·캡션 문장만 만든다 (숫자 지어내기 방지).
"""
import json
import os
import re
import time

from .util import http_json

SYSTEM = """너는 20대 패션 인스타그램 계정 '세일 레이더'의 에디터다.
데이터로 고른 이번 주 검색 급상승 아이템을 소개하는 캐러셀 문구를 쓴다.

규칙:
- 반말 아닌 친근한 해요체. 20대가 실제로 쓰는 말투, 과한 유행어·이모지 남발 금지.
- 가격, 퍼센트, 순위 등 숫자를 문구에 절대 쓰지 마라. 숫자는 카드에 따로 들어간다.
- 주어진 데이터에 없는 사실(브랜드 협업, 연예인 착용 등)을 지어내지 마라.
- 아이템마다 '종류'(의류 / 신발·잡화)가 주어진다. 종류가 섞여 있으면 표지·캡션에서 "아우터", "신발"처럼 한 종류로 묶지 말고 "아이템"이라고 쓴다.
- 아이템은 검색량이 '많은' 순이 아니라 검색이 '빠르게 늘어난' 순이다. "가장 많이 찾은", "1위" 같은 말 대신 "검색이 늘고 있는", "찾기 시작한"을 쓴다.
- 데이터는 네이버 쇼핑 '주간' 검색 추이다. "실시간", "오늘", "품절 임박", "역대급" 같은 표현을 쓰지 마라.
- 반드시 아래 JSON 형식만 출력한다.

{
  "cover_title": "표지 제목, 2줄, 줄바꿈은 \\n, 각 줄 12자 이내",
  "cover_sub": "표지 부제 1줄, 24자 이내",
  "items": [
    {"keyword": "입력 키워드 그대로",
     "headline": "아이템 한 줄 헤드라인, 18자 이내",
     "why": "왜 지금 찾는지 계절·코디 관점 1문장, 40자 이내",
     "tip": "스타일링 팁 1문장, 36자 이내"}
  ],
  "caption_intro": "인스타 캡션 첫 2~3문장 (훅 포함, 숫자 금지)",
  "hashtags": ["해시태그 8~12개, # 없이"]
}"""

LIMITS = {"headline": 18, "why": 40, "tip": 36}


def _prompt(items, week_label):
    rows = []
    for it in items:
        rows.append({
            "keyword": it["keyword"],
            "종류": "신발·잡화" if it.get("category") == "50000001" else "의류",
            "검색추세": "급상승" if it["growth"] >= 50 else "상승",
            "판매처수": it["offers"]["n"],
            "상품명예시": [p["title"] for p in it["offers"]["picks"]],
        })
        if it.get("reason"):  # AI 가 기사에서 찾은 아이템: 기사 근거를 why 에 쓰게 한다
            rows[-1]["기사근거"] = it["reason"]
    return (f"이번 주({week_label}) 20대 패션 검색 급상승 아이템 데이터:\n"
            + json.dumps(rows, ensure_ascii=False, indent=1)
            + "\n\n위 아이템 순서대로 items 를 채워 JSON 으로만 답해.")


# 10/16 테스트: gemini-2.5-flash 가 503(과부하)·120초 무응답 → 붐비지 않는 lite 를 기본으로.
# 10/18: gemini-2.5-flash-lite 가 404(새 사용자 사용 불가) → 버전 없는 '-latest' 이름을 먼저 쓰고,
# 모델이 없다(404)고 하면 다음 후보로 넘어간다.
# 12/04: gemini-2.5-flash 404(새 사용자 불가), 오류 메시지가 gemini-3.5-flash-lite 를 안내 → 후보에 추가.
GEMINI_MODELS = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-flash-latest"]


def call_gemini(system, prompt, temperature=0.7):
    """JSON 으로 답하게 Gemini 를 부른다. 모델이 없으면(404) 다음 후보로. (text, 'gemini:모델') 반환."""
    models = [os.environ["GEMINI_MODEL"]] if os.environ.get("GEMINI_MODEL") else GEMINI_MODELS
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": temperature}}
    for i, model in enumerate(models):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            res = _call_with_retry(lambda _: http_json(
                url, {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, body, timeout=90), None)
        except RuntimeError as e:
            if "HTTP 404" in str(e) and i < len(models) - 1:
                continue
            raise
        return res["candidates"][0]["content"]["parts"][0]["text"], f"gemini:{model}"


def _call_gemini(prompt):
    return call_gemini(SYSTEM, prompt)


def _call_claude(prompt):
    model = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
    body = {"model": model, "max_tokens": 2000, "system": SYSTEM,
            "messages": [{"role": "user", "content": prompt}]}
    res = http_json("https://api.anthropic.com/v1/messages",
                    {"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                     "anthropic-version": "2023-06-01"}, body, timeout=120)
    text = "".join(b.get("text", "") for b in res["content"] if b.get("type") == "text")
    return text, f"claude:{model}"


def pick_provider():
    forced = os.environ.get("LLM_PROVIDER", "").lower()
    if forced in ("gemini", "claude", "none"):
        return forced
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    return "none"


def _parse(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    return json.loads(text)


def _validate(copy, items):
    """형식·길이·숫자 금지 규칙 검사. 문제 목록을 돌려준다(빈 목록이면 통과)."""
    problems = []
    if len(copy.get("items", [])) != len(items):
        problems.append(f"items 개수 {len(copy.get('items', []))} != {len(items)}")
    for c in copy.get("items", []):
        for field, limit in LIMITS.items():
            value = c.get(field, "")
            if not value:
                problems.append(f"{c.get('keyword')}: {field} 비어 있음")
            elif len(value) > limit + 6:
                problems.append(f"{c.get('keyword')}: {field} {len(value)}자 (> {limit})")
            if re.search(r"\d+\s*(%|원|만원|퍼센트)", value):
                problems.append(f"{c.get('keyword')}: {field} 에 숫자 포함 '{value}'")
    # 표지·캡션까지 포함해 데이터와 맞지 않는 표현 검사 (10/18: "실시간 검색량" 발견)
    texts = [copy.get("cover_title", ""), copy.get("cover_sub", ""), copy.get("caption_intro", "")]
    texts += [c.get(f, "") for c in copy.get("items", []) for f in LIMITS]
    for word in BANNED:
        if any(word in t for t in texts):
            problems.append(f"데이터와 맞지 않는 표현 '{word}'")
    for name in ("cover_sub", "caption_intro"):
        if re.search(r"\d+\s*(%|원|만원|퍼센트)", copy.get(name, "")):
            problems.append(f"{name} 에 가격·% 포함")
    return problems


# 우리 데이터는 '증가율'이지 '검색량 순위'가 아니므로 "가장 많이 찾은" 류도 금지 (10/18)
BANNED = ["실시간", "품절 임박", "역대급", "오늘만", "가장 많이", "제일 많이", "1위", "판매량"]


def fallback_copy(items, week_label):
    """AI 키가 없을 때 쓰는 고정 문구 (파이프라인 테스트용)."""
    return {
        "cover_title": "이번 주 검색 급상승\n득템 리스트",
        "cover_sub": "검색 데이터로 고르고 최저가까지 비교했어요",
        "items": [{"keyword": it["keyword"],
                   "headline": f"지금 찾는 {it['keyword']}",
                   "why": "날이 쌀쌀해지면서 검색이 빠르게 늘고 있어요",
                   "tip": "기본 컬러부터 하나 들이면 활용도가 높아요"} for it in items],
        "caption_intro": "이번 주 20대가 검색하기 시작한 패션 아이템, 판매처별 가격까지 정리했어요.",
        "hashtags": ["세일레이더", "패션트렌드", "가을코디", "20대코디", "최저가", "득템", "데일리룩", "쇼핑추천"],
    }


def write_copy(items, week_label):
    """문구 작성. (copy, meta) 반환 — meta 에 사용 모델·재시도·검증 문제를 기록."""
    provider = pick_provider()
    if provider == "none":
        return fallback_copy(items, week_label), {"model": "fallback(no key)", "problems": []}

    call = _call_gemini if provider == "gemini" else _call_claude
    prompt = _prompt(items, week_label)
    problems = []
    model = provider
    for attempt in (1, 2):
        try:
            text, model = _call_with_retry(call, prompt)
        except Exception as e:  # 과부하·시간 초과가 계속되면 멈추지 말고 고정 문구로
            problems = [f"AI 호출 실패: {e}"[:200]]
            break
        try:
            copy = _parse(text)
        except json.JSONDecodeError as e:
            problems = [f"JSON 파싱 실패: {e}"]
            continue
        problems = _validate(copy, items)
        if not problems:
            return copy, {"model": model, "attempts": attempt, "problems": []}
        prompt += "\n\n이전 답의 문제: " + "; ".join(problems) + "\n고쳐서 다시 JSON 으로만 답해."
    # AI 실패 → 고정 문구로 대체하고 문제를 기록 (사람 확인 필요, 기록표에는 '부분 성공')
    return fallback_copy(items, week_label), {"model": model, "attempts": 2,
                                              "problems": problems, "fallback": True}


def _call_with_retry(call, prompt, waits=(3, 8)):
    """503·429·시간 초과는 잠시 기다렸다가 다시 시도한다 (최대 3번)."""
    for i in range(len(waits) + 1):
        try:
            return call(prompt)
        except Exception as e:
            busy = any(s in str(e) for s in ("HTTP 503", "HTTP 429", "timed out", "timeout"))
            if not busy or i == len(waits):
                raise
            time.sleep(waits[i])
