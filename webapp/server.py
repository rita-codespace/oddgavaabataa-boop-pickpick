"""픽픽 세일 레이더 웹앱 서버 (Python 표준 라이브러리만 사용, 설치 불필요).

  python webapp/server.py            # http://localhost:8000
  PORT=10000 python webapp/server.py  # 배포 서버(Render 등)는 PORT 환경변수를 줌

흐름(화면): ① 조건 고르기 → 트렌드 찾기 → ② 가격 승인(AI 후보 O / 직접 입력 / 최근 확인 가격)
           → ③ 문구 검토(AI 초안을 사람이 고침) → ④ 카드 7장·캡션 다운로드(PNG 는 브라우저에서 만듦)

키(NAVER_HUB_ID/SECRET, GEMINI_API_KEY)는 서버 환경변수(.env)에만 있고 브라우저로 보내지 않는다.
네이버 키가 없으면 '데모 모드'(샘플 데이터, 카드에 SAMPLE 표시)로 동작한다.
"""
import csv
import datetime as dt
import json
import os
import pathlib
import re
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 배포 서버(Render)는 UTC 라 캡션·카드의 '확인 시각'이 9시간 틀렸다 → 한국 시간으로 고정.
# 'KST-9' 는 시간대 데이터 파일 없이도 되는 POSIX 표기 (한국은 서머타임 없음). Windows 는 원래 한국 시간이라 건드리지 않음.
if hasattr(time, "tzset"):
    os.environ["TZ"] = "KST-9"
    time.tzset()

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import run  # noqa: E402  (week_label, build_caption, mock_offers, LOG_COLUMNS 재사용)
from radar import collect, finder, prices, render, writer  # noqa: E402
from radar.util import load_config, load_env  # noqa: E402

STATIC = pathlib.Path(__file__).resolve().parent / "static"
RUNS = ROOT / "output" / "web"
HISTORY = ROOT / "webapp" / "price_history.json"  # 사람이 확인·승인한 가격 기록 (주별 가격 변동용)
LOG_PATH = ROOT / "logs" / os.environ.get("WEB_LOG", "web_log.csv")
LOCK = threading.Lock()
RATE = {}  # ip → [시각...]  공개 주소라 API 한도(네이버·Gemini) 보호
RATE_LIMIT = int(os.environ.get("RATE_LIMIT_PER_HOUR", "20"))
TREND_CACHE = {}  # (날짜, 연령, 성별) → 결과. 같은 날 같은 조건이면 네이버 API 를 다시 부르지 않음


def has_naver():
    return bool(os.environ.get("NAVER_HUB_ID") and os.environ.get("NAVER_HUB_SECRET"))


def has_gemini():
    return bool(os.environ.get("GEMINI_API_KEY"))


SEARCH_BLOCKED = {"reason": ""}   # 한 번 429 가 나면 서버가 켜져 있는 동안 버튼을 끈다


def has_gemini_search():
    """AI 가격 찾기(Gemini + Google 검색)는 결제 등록한 키에서만 된다. 결제했으면 Render 에 GEMINI_SEARCH=on."""
    return has_gemini() and os.environ.get("GEMINI_SEARCH", "").lower() in ("on", "1", "true") \
        and not SEARCH_BLOCKED["reason"]


def log_run(row):
    """웹앱 실행도 테스트 기록표와 같은 칸으로 남긴다 (logs/web_log.csv)."""
    with LOCK:
        LOG_PATH.parent.mkdir(exist_ok=True)
        new = not LOG_PATH.exists()
        n = 1
        if not new:
            with open(LOG_PATH, encoding="utf-8-sig") as f:
                n = sum(1 for _ in csv.reader(f))
        with open(LOG_PATH, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if new:
                w.writerow(run.LOG_COLUMNS)
            w.writerow([n] + [row.get(c, "") for c in run.LOG_COLUMNS[1:]])


def load_history():
    if HISTORY.exists():
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    return {}


def save_history(items):
    """카드에 들어간(사람이 승인한) 가격을 키워드별로 쌓는다. 같은 확인 시각은 한 번만."""
    with LOCK:
        hist = load_history()
        for it in items:
            o = it["offers"]
            entries = hist.setdefault(it["keyword"], [])
            if any(e["checked_at"] == o["checked_at"] for e in entries):
                continue
            entries.append({"checked_at": o["checked_at"], "lowest": o["lowest"],
                            "picks": [{k: p.get(k) for k in ("mall", "title", "price", "regular", "link")}
                                      for p in o["picks"]]})
            entries.sort(key=lambda e: e["checked_at"])
        HISTORY.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")


def rate_ok(ip):
    now = time.time()
    with LOCK:
        hits = [t for t in RATE.get(ip, []) if now - t < 3600]
        if len(hits) >= RATE_LIMIT:
            RATE[ip] = hits
            return False
        RATE[ip] = hits + [now]
        return True


def run_dir(run_id):
    if not re.fullmatch(r"[\w-]{6,60}", run_id or ""):
        raise ValueError("잘못된 실행 번호")
    d = RUNS / run_id
    if not (d / "trends.json").exists():
        raise ValueError("실행 기록이 없습니다. 트렌드 찾기부터 다시 해 주세요 (서버가 재시작되면 지워질 수 있어요)")
    return d


# ---------------- API ----------------

def api_status(_body, _ip):
    cfg = load_config()
    return {"mode": "live" if has_naver() else "demo", "gemini": has_gemini(), "ai_prices": has_gemini_search(),
            "discover": bool(cfg.get("discover", {}).get("enabled")),
            "defaults": {"ages": cfg["audience"]["ages"], "gender": cfg["audience"]["gender"],
                         "top": cfg["top_n"], "weeks": cfg["weeks"]},
            "candidates": [c["keyword"] for c in cfg["candidates"]],
            "min_picks": cfg["min_picks"]}


def api_trends(body, ip):
    """① 검색 추이 수집 → 상승 아이템 선정. 결과에 '최근 확인 가격'도 붙여 준다."""
    cfg = load_config()
    ages = [a for a in body.get("ages", cfg["audience"]["ages"]) if a in ("10", "20", "30", "40", "50", "60")]
    gender = body.get("gender", "") if body.get("gender") in ("f", "m", "") else ""
    top = max(2, min(int(body.get("top") or cfg["top_n"]), 5))
    cfg["audience"]["ages"], cfg["audience"]["gender"] = ages or ["20"], gender
    demo = not has_naver()
    use_ai = bool(body.get("discover", True)) and not demo and has_gemini() and cfg.get("discover", {}).get("enabled")
    today = dt.date.today()
    key = (today.isoformat(), tuple(cfg["audience"]["ages"]), gender, demo, use_ai)
    run_id = dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    out = RUNS / run_id
    out.mkdir(parents=True)
    notes = []
    t0 = time.time()
    log = {"날짜": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "실행자": "웹앱",
           "어느 단계": "1~2 검색 추이 수집→상승 아이템 선정 (웹앱)",
           "어느 도구": "웹앱 + 샘플 데이터" if demo else "웹앱 + NAVER API HUB 쇼핑인사이트",
           "넣은 것": f"연령 {','.join(cfg['audience']['ages'])}, 성별 {gender or '전체'}, top {top}"}
    try:
        report = None
        if key in TREND_CACHE:
            trends, data_range, report = TREND_CACHE[key]
            cached = True
        else:
            if not rate_ok(ip):
                raise PermissionError(f"한 시간에 {RATE_LIMIT}번까지만 새로 조회할 수 있어요. 잠시 뒤 다시 시도해 주세요")
            if demo:
                mock = json.loads((ROOT / "sample_data" / "mock.json").read_text(encoding="utf-8"))
                trends = [dict(t, growth=collect.growth_pct(t["series"])) for t in mock["trends"]]
                data_range = collect.week_window(today, cfg["weeks"])
            else:
                # ⓪ (업그레이드 A) 네이버 뉴스·블로그 → Gemini 후보 → 쇼핑인사이트로 검증
                cands, proposals = cfg["candidates"], []
                if use_ai:
                    cands, proposals = run.stage_discover(cfg, today, out, notes)
                trends, data_range = collect.fetch_trends(cfg, today, cands)
                if proposals:
                    run.finish_discover(proposals, trends, cfg, out)
                    report = json.loads((out / "discover.json").read_text(encoding="utf-8"))
            TREND_CACHE[key] = (trends, data_range, report)
            cached = False
        ranked = collect.rank_trends(trends, cfg)
        if report and cfg.get("discover", {}).get("prefer_discovered"):
            ranked.sort(key=lambda t: (t.get("origin") != "AI 발견", -t["growth"]))
        if not ranked:
            raise RuntimeError("증가율을 계산할 수 있는 키워드가 없습니다")
        candidates = ranked[:top + run.EXTRA_CANDIDATES]
        state = {"run_date": today.isoformat(), "week": run.week_label(today),
                 "data_range": [str(d) for d in data_range], "mock": demo, "top": top,
                 "audience": cfg["audience"], "candidates": candidates}
        (out / "trends.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        hist = load_history()
        result = dict(state, run_id=run_id, cached=cached, valid=len(ranked), total=len(trends), notes=notes,
                      discover={"proposed": report["proposed"], "passed": report["passed"],
                                "report": [{k: r.get(k) for k in ("keyword", "verdict", "reason")} for r in report["report"]]}
                      if report else None,
                      history={c["keyword"]: hist.get(c["keyword"], [])[-3:] for c in candidates},
                      search_links={c["keyword"]: prices.search_links(c["keyword"]) for c in candidates},
                      sample_offers=run.mock_offers(state, cfg) if demo else {})
        if use_ai:
            log["어느 도구"] = "웹앱 + 네이버 뉴스·블로그 + Gemini + NAVER API HUB 쇼핑인사이트"
        log.update({"문제·메모": " | ".join(notes)[:300],
                    "나온 것": (f"AI 후보 {report['proposed']}개 중 통과 {report['passed']}개 / " if report else "")
                    + ", ".join(f"{c['keyword']} ▲{c['growth']:.0f}%" for c in candidates)
                    + (" (오늘 조회 결과 재사용)" if cached else ""),
                    "성공/실패": "성공", "산출물": f"output/web/{run_id}/trends.json"})
        return result
    except Exception as e:
        log.update({"성공/실패": "실패", "문제·메모": f"{type(e).__name__}: {e}"[:300]})
        raise
    finally:
        log["소요(초)"] = round(time.time() - t0, 1)
        log_run(log)


def api_ai_prices(body, ip):
    """③ AI 가격 후보 (업그레이드 B). Gemini 검색 연동이 안 되면(무료 키 429) 이유를 돌려준다."""
    out = run_dir(body.get("run_id"))
    state = json.loads((out / "trends.json").read_text(encoding="utf-8"))
    if state["mock"] or not has_gemini_search():
        return {"available": False, "blocked": True,
                "reason": "AI 가격 찾기는 Gemini 유료(결제 등록) 키에서만 돼요. 판매처를 직접 추가해 주세요"}
    if not rate_ok(ip):
        raise PermissionError("요청이 너무 많아요. 잠시 뒤 다시 시도해 주세요")
    cfg = load_config()
    found = finder.find_offers(state["candidates"], cfg, per_item=cfg.get("ai_offers_per_item", 4))
    (out / "ai_prices.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    errors = {e["error"] for e in found.values() if e["error"]}
    if any("429" in x or "결제" in x for x in errors):
        SEARCH_BLOCKED["reason"] = "; ".join(sorted(errors))
    return {"available": any(e["offers"] for e in found.values()), "found": found,
            "reason": "; ".join(sorted(errors))}


def _items(out, state, rows, cfg):
    checked_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    if state["mock"] and not rows:
        offers, problems = run.mock_offers(state, cfg), []
    else:
        offers, problems = prices.check_rows(rows, [c["keyword"] for c in state["candidates"]],
                                             cfg["min_picks"], checked_at)
        # '최근 확인 가격'을 불러와 쓴 줄이 있으면, 카드의 확인 시각은 그중 가장 오래된 것으로 (지금 확인한 척 하지 않음)
        for kw, o in offers.items():
            olds = [r["확인시각"] for r in rows if r.get("아이템") == kw and r.get("확인시각")
                    and (r.get("승인(O/X)") or "").upper() not in prices.REJECT]
            if olds:
                o["checked_at"] = min(olds)
    items = [dict(c, offers=offers[c["keyword"]]) for c in state["candidates"] if c["keyword"] in offers]
    return items[:state["top"]], problems


def api_copy(body, _ip):
    """가격표 검사 → AI 문구 초안. 사람이 화면에서 고친 뒤 /api/cards 로 카드를 만든다."""
    out = run_dir(body.get("run_id"))
    state = json.loads((out / "trends.json").read_text(encoding="utf-8"))
    cfg = load_config()
    rows = body.get("rows") or []
    (out / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    t0 = time.time()
    log = {"날짜": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "실행자": "웹앱",
           "어느 단계": "3~4 가격 검사→AI 문구 (웹앱)", "어느 도구": "웹앱 + Gemini API",
           "넣은 것": f"가격 {len(rows)}줄 (output/web/{out.name}/rows.json)"}
    try:
        items, problems = _items(out, state, rows, cfg)
        if not items:
            return {"ok": False, "problems": problems or ["가격이 입력·승인된 아이템이 없습니다"]}
        copy, meta = writer.write_copy(items, state["week"])
        (out / "copy_ai.json").write_text(json.dumps(dict(meta=meta, copy=copy), ensure_ascii=False, indent=1),
                                          encoding="utf-8")
        log.update({"나온 것": f"아이템 {len(items)}개, 문구 {meta['model']}",
                    "성공/실패": "성공" if not meta.get("fallback") else "부분 성공",
                    "산출물": f"output/web/{out.name}/copy_ai.json",
                    "문제·메모": " | ".join(problems + meta.get("problems", []))[:300]})
        return {"ok": True, "problems": problems, "copy": copy, "meta": meta,
                "items": [{"keyword": it["keyword"], "lowest": it["offers"]["lowest"], "n": it["offers"]["n"],
                           "sale": it["offers"]["sale"]} for it in items],
                "limits": writer.LIMITS, "banned": writer.BANNED}
    except Exception as e:
        log.update({"성공/실패": "실패", "문제·메모": f"{type(e).__name__}: {e}"[:300]})
        raise
    finally:
        log["소요(초)"] = round(time.time() - t0, 1)
        log_run(log)


def api_cards(body, _ip):
    """사람이 검토한 문구로 카드 HTML 7장 + 캡션. PNG 는 브라우저가 만든다(서버에 Edge 없음)."""
    out = run_dir(body.get("run_id"))
    state = json.loads((out / "trends.json").read_text(encoding="utf-8"))
    cfg = load_config()
    rows = json.loads((out / "rows.json").read_text(encoding="utf-8")) if (out / "rows.json").exists() else []
    t0 = time.time()
    log = {"날짜": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "실행자": "웹앱",
           "어느 단계": "5~6 사람 검토 문구→카드→저장 (웹앱)", "어느 도구": "웹앱 + 브라우저 PNG",
           "넣은 것": f"검토한 문구 (output/web/{out.name}/copy_human.json)"}
    try:
        items, problems = _items(out, state, rows, cfg)
        copy = body.get("copy") or {}
        if not isinstance(copy.get("hashtags"), list):
            copy["hashtags"] = [h for h in re.split(r"[\s,#]+", str(copy.get("hashtags", ""))) if h]
        check = writer._validate(copy, items)
        (out / "copy_human.json").write_text(json.dumps(dict(problems=check, copy=copy), ensure_ascii=False,
                                                        indent=1), encoding="utf-8")
        if check and not body.get("force"):
            return {"ok": False, "problems": check}
        checked_at = max(it["offers"]["checked_at"] for it in items)
        slides = render.build_slides({"week_label": state["week"], "items": items, "copy": copy,
                                      "sample": state["mock"], "checked_at": checked_at,
                                      "data_range": state["data_range"]})
        caption = run.build_caption(copy, items, checked_at, state["mock"])
        (out / "caption.txt").write_text(caption, encoding="utf-8")
        (out / "data.json").write_text(json.dumps(dict(state, copy=copy, items=items), ensure_ascii=False,
                                                  indent=1), encoding="utf-8")
        if not state["mock"]:
            save_history(items)
        log.update({"나온 것": f"카드 {len(slides)}장, " + ", ".join(
            f"{it['keyword']} 최저 {it['offers']['lowest']:,}원" for it in items),
                    "성공/실패": "성공", "산출물": f"output/web/{out.name} (caption.txt, data.json)",
                    "문제·메모": " | ".join(problems + check)[:300]})
        return {"ok": True, "slides": slides, "caption": caption, "problems": problems + check,
                "run_id": out.name}
    except Exception as e:
        log.update({"성공/실패": "실패", "문제·메모": f"{type(e).__name__}: {e}"[:300]})
        raise
    finally:
        log["소요(초)"] = round(time.time() - t0, 1)
        log_run(log)


ROUTES = {"/api/status": api_status, "/api/trends": api_trends, "/api/ai-prices": api_ai_prices,
          "/api/copy": api_copy, "/api/cards": api_cards}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml"}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, data, ctype="application/json; charset=utf-8"):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _ip(self):
        return (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/status":
            return self._send(200, api_status({}, self._ip()))
        if path == "/healthz":
            return self._send(200, {"ok": True})
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (STATIC / name).resolve()
        if STATIC not in f.parents or not f.is_file():
            return self._send(404, {"error": "없는 페이지"})
        self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

    def do_POST(self):
        fn = ROUTES.get(self.path.split("?")[0])
        if not fn:
            return self._send(404, {"error": "없는 API"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 1_000_000:
                return self._send(413, {"error": "요청이 너무 큽니다"})
            body = json.loads(self.rfile.read(size) or b"{}")
            self._send(200, fn(body, self._ip()))
        except (ValueError, PermissionError) as e:
            self._send(400 if isinstance(e, ValueError) else 429, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            msg = str(e)
            for k in ("NAVER_HUB_ID", "NAVER_HUB_SECRET", "GEMINI_API_KEY"):  # 혹시라도 키가 오류문에 섞이면 가림
                if os.environ.get(k):
                    msg = msg.replace(os.environ[k], "***")
            self._send(500, {"error": f"{type(e).__name__}: {msg}"[:400]})

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (dt.datetime.now().strftime("%H:%M:%S"), fmt % args))


def main():
    load_env()
    port = int(os.environ.get("PORT", "8000"))
    RUNS.mkdir(parents=True, exist_ok=True)
    print(f"픽픽 웹앱: http://localhost:{port}  (모드: {'실제 데이터' if has_naver() else '데모(샘플 데이터)'},"
          f" Gemini {'있음' if has_gemini() else '없음 → 고정 문구'})")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
