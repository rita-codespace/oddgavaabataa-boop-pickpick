"""3단계(사람): 가격 입력표.

네이버 쇼핑 검색 API가 API HUB 로 옮겨지지 않아(2026-10 확인) 가격은 사람이 확인한다.
에이전트가 아이템별 검색 링크가 담긴 표를 만들고 → 사람이 판매처·가격(·정가)을 적고
→ 에이전트가 그 표를 검사해 카드에 넣는다.

업그레이드 B(2026-12): AI(finder.py)가 찾은 후보를 표에 미리 채운다. 사람은 링크를 보고
맞으면 '승인' 칸에 O 만 적는다. AI 후보는 O 가 없으면 카드에 들어가지 않는다.
사람이 빈 줄에 직접 적은 가격은 예전처럼 그대로 쓴다(X 를 적으면 제외).
"""
import csv
import datetime as dt
import re
import urllib.parse

COLUMNS = ["승인(O/X)", "아이템", "순번", "쇼핑몰", "상품명", "판매가", "정가(선택)", "상품링크",
           "자동 검사", "AI 근거", "참고: 네이버쇼핑 낮은가격순", "참고: 무신사 검색"]
APPROVE = {"O", "○", "Y", "YES", "예", "ㅇ", "0"}  # 엑셀에서 O 대신 0 을 치는 실수도 승인으로 받음
REJECT = {"X", "×", "N", "NO", "아니오"}
AI_MARK = "AI"  # 'AI 근거' 칸이 이 글자로 시작하면 AI 가 채운 줄


def search_links(keyword):
    q = urllib.parse.quote(keyword)
    return (f"https://search.shopping.naver.com/search/all?query={q}&sort=price_asc",
            f"https://www.musinsa.com/search/goods?keyword={q}")


def write_sheet(path, items, rows_per_item=3, found=None):
    """가격표를 만든다. found(finder.find_offers 결과)가 있으면 AI 후보를 미리 채우고 빈 줄 1개를 더 둔다."""
    found = found or {}
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for it in items:
            naver, musinsa = search_links(it["keyword"])
            entry = found.get(it["keyword"]) or {}
            rows = []
            for o in entry.get("offers", []):
                rows.append(["", it["keyword"], 0, o["mall"], o["title"], o["price"], o["regular"] or "",
                             o["link"], f"{o['check']}: " + " / ".join(o["notes"]),
                             f"{AI_MARK} {entry.get('model', '')}: {o['evidence']}"])
            if entry.get("error"):
                rows.append(["", it["keyword"], 0, "", "", "", "", "", entry["error"] + ", 직접 찾아 적기", ""])
            blanks = max(1, rows_per_item - len(entry.get("offers", []))) if found else rows_per_item
            rows += [["", it["keyword"], 0, "", "", "", "", "", "", ""] for _ in range(blanks)]
            for n, r in enumerate(rows, 1):
                r[2] = n
                w.writerow(r + [naver if n == 1 else "", musinsa if n == 1 else ""])


def _won(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else None


def read_sheet(path, keywords, min_picks):
    """채운 표를 읽어 아이템별 가격 요약을 만든다. (offers_by_keyword, problems) 반환."""
    # 엑셀이 "CSV (쉼표로 분리)"로 저장하면 UTF-8 이 아니라 CP949 가 되므로 둘 다 받는다
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949")
    checked_at = dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    return check_rows(list(csv.DictReader(text.splitlines())), keywords, min_picks, checked_at)


def check_rows(row_list, keywords, min_picks, checked_at):
    """가격표 줄(dict: 승인(O/X)·아이템·순번·쇼핑몰·상품명·판매가·정가(선택)·상품링크·AI 근거)을 검사한다.
    엑셀 가격표(read_sheet)와 웹앱이 같이 쓴다. (offers_by_keyword, problems) 반환."""
    rows = {}
    for r in row_list:
        rows.setdefault((r.get("아이템") or "").strip(), []).append(r)
    offers, problems = {}, []
    for kw in keywords:
        picks, waiting = [], 0
        for r in rows.get(kw, []):
            mall, price = (r.get("쇼핑몰") or "").strip(), _won(str(r.get("판매가") or ""))
            if not mall and not price:
                continue  # 빈 줄
            mark = (r.get("승인(O/X)") or "").strip().upper()
            by_ai = (r.get("AI 근거") or "").strip().startswith(AI_MARK)
            if mark in REJECT:
                continue
            if by_ai and mark not in APPROVE:
                waiting += 1  # AI 후보는 사람이 O 를 적어야만 쓴다
                continue
            if not mall or not price:
                problems.append(f"{kw} {r['순번']}번 줄: 쇼핑몰과 판매가를 둘 다 적어야 함")
                continue
            regular = _won(str(r.get("정가(선택)") or ""))
            if regular and regular < price:
                problems.append(f"{kw} {r['순번']}번 줄: 정가({regular:,})가 판매가({price:,})보다 낮음")
                regular = None
            picks.append({"mall": mall, "title": (r.get("상품명") or "").strip() or kw,
                          "price": price, "regular": regular,
                          "discount": round((regular - price) / regular * 100) if regular else None,
                          "link": (r.get("상품링크") or "").strip(),
                          "source": "AI 후보 + 사람 승인" if by_ai else "사람 입력"})
        if len(picks) < min_picks:
            extra = f", AI 후보 {waiting}개는 승인(O) 없음" if waiting else ""
            problems.append(f"{kw}: 가격이 {len(picks)}곳만 입력·승인됨 (최소 {min_picks}곳{extra}) → 카드에서 제외")
            continue
        offers[kw] = summarize(kw, picks, checked_at)
    return offers, problems


def summarize(keyword, picks, checked_at):
    picks = sorted(picks, key=lambda p: p["price"])
    low, high = picks[0]["price"], picks[-1]["price"]
    return {"keyword": keyword, "n": len(picks), "picks": picks,
            "lowest": low, "highest": high,
            "gap_pct": round((high - low) / high * 100) if high > low else 0,
            "best_discount": max((p.get("discount") or 0) for p in picks) or None,
            "sale": any(p.get("discount") for p in picks),  # False 면 '세일 없음' — 가격대 비교 카드
            "checked_at": checked_at}
