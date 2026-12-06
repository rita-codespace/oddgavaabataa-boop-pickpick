"""패션 세일 레이더 에이전트 실행.

  python run.py                         # 1차: 트렌드 수집 → 아이템 선정 → AI 가격 후보 검색·검사 → 가격표(prices.csv)
  (사람) output/<실행폴더>/prices.csv 를 엑셀로 열어 AI 후보 링크를 보고 맞으면 '승인' 칸에 O (없으면 직접 입력)
  python run.py --no-ai-prices          # AI 가격 후보 없이 빈 가격표만 (예전 방식)
  python run.py --find "어그 부츠"        # AI 가격 후보 찾기만 시험 (네이버 API 없이, output/<시각>_find/)
  python run.py --resume output/<실행폴더>  # 2차: 가격표 검사 → AI 문구 → 카드 PNG → 저장
  python run.py --mock                  # 샘플 데이터로 1·2차를 한 번에 시험 (카드에 SAMPLE 표시)

흐름: ① 데이터랩(API HUB) 검색 추이 → ② 상승 아이템 선정 → ③ AI 가격 후보(Gemini+Google 검색)·코드 검사 → (사람) 승인
      → ④ AI 문구 작성·검증 → ⑤ 카드 PNG 렌더링 → ⑥ 저장 + 테스트 기록 → ⑦ (사람) 검토·게시
"""
import argparse
import csv
import datetime as dt
import json
import os
import pathlib
import sys
import time
import traceback

from radar import collect, discover, finder, prices, render, writer
from radar.util import ROOT, load_config, load_env

import os
# 팀 테스트 기록은 test_log.csv. Claude 시험 실행은 RADAR_LOG 로 다른 파일에 남긴다.
LOG_PATH = ROOT / "logs" / os.environ.get("RADAR_LOG", "test_log.csv")
# 팀슬랙 테스트 기록표 칸 순서에 맞춤 (점검표 번호·다음에 바꿀 것은 사람이 채움)
LOG_COLUMNS = ["번호", "날짜", "실행자", "어느 단계", "어느 도구", "넣은 것", "나온 것", "성공/실패",
               "점검표 번호", "다음에 바꿀 것", "소요(초)", "산출물", "문제·메모"]
EXTRA_CANDIDATES = 2  # 가격을 못 찾는 아이템에 대비해 예비 아이템을 더 넣어 둔다


def week_label(day):
    monday = day - dt.timedelta(days=day.weekday())
    sunday = monday + dt.timedelta(days=6)
    return f"{monday:%m.%d}–{sunday:%m.%d}"


def append_log(row):
    LOG_PATH.parent.mkdir(exist_ok=True)
    new = not LOG_PATH.exists()
    n = 1
    if not new:
        with open(LOG_PATH, encoding="utf-8-sig") as f:
            n = sum(1 for _ in csv.reader(f))
    with open(LOG_PATH, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LOG_COLUMNS)
        w.writerow([n] + [row.get(c, "") for c in LOG_COLUMNS[1:]])


def rel(path):
    return pathlib.Path(path).resolve().relative_to(ROOT).as_posix()


# ---------- 1차: 트렌드 → 아이템 선정 → 가격 입력표 ----------

def stage_trends(cfg, args, out_dir, log, notes):
    today = dt.date.today()
    if args.mock:
        mock = json.loads((ROOT / "sample_data" / "mock.json").read_text(encoding="utf-8"))
        trends = [dict(t, growth=collect.growth_pct(t["series"])) for t in mock["trends"]]
        data_range = collect.week_window(today, cfg["weeks"])
    else:
        candidates, proposals = cfg["candidates"], []
        if cfg.get("discover", {}).get("enabled") and not args.no_discover:
            candidates, proposals = stage_discover(cfg, today, out_dir, notes)
        trends, data_range = collect.fetch_trends(cfg, today, candidates)
        if proposals:
            finish_discover(proposals, trends, cfg, out_dir)
    aud = cfg["audience"]
    log["넣은 것"] = (f"후보 {len(trends)}개, top {args.top or cfg['top_n']}, 연령 {','.join(aud.get('ages') or ['전체'])}, "
                   f"성별 {aud.get('gender') or '전체'}, {cfg['weeks']}주")

    ranked = collect.rank_trends(trends, cfg)
    if cfg.get("discover", {}).get("prefer_discovered"):
        # 뻔한 시즌템보다 AI 가 기사에서 찾고 데이터로 검증된 '새 아이템'을 앞에 둔다
        ranked.sort(key=lambda t: (t.get("origin") != "AI 발견", -t["growth"]))
    print(f"   키워드 {len(trends)}개 중 유효 {len(ranked)}개")
    if not ranked:
        raise RuntimeError("증가율을 계산할 수 있는 키워드가 없습니다")
    candidates = ranked[:(args.top or cfg["top_n"]) + EXTRA_CANDIDATES]
    for t in candidates:
        tag = " [AI 발견]" if t.get("origin") == "AI 발견" else ""
        print(f"   ▲{t['growth']:5.0f}%  {t['keyword']}{tag}")
    log["나온 것"] = f"유효 {len(ranked)}개, " + ", ".join(f"{t['keyword']} ▲{t['growth']:.0f}%" for t in candidates)


    state = {"run_date": today.isoformat(), "week": week_label(today),
             "data_range": [str(d) for d in data_range], "mock": args.mock,
             "candidates": candidates,
             "all_trends": sorted(trends, key=lambda t: t["growth"] if t["growth"] is not None else -999,
                                  reverse=True)}
    (out_dir / "trends.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    found = stage_ai_prices(cfg, args, out_dir, candidates, log, notes)
    prices.write_sheet(out_dir / "prices.csv", candidates, found=found)
    return state


def stage_discover(cfg, today, out_dir, notes):
    """⓪ AI 후보 찾기: 기사·블로그 → Gemini → 후보. 고정 후보에 없는 것만 더한다."""
    print("⓪ AI 후보 찾기 (네이버 뉴스·블로그 → Gemini) ...")
    try:
        proposals, docs, meta = discover.propose(cfg, today)
    except Exception as e:  # 후보 찾기가 실패해도 고정 후보로 계속 간다
        notes.append(f"AI 후보 찾기 실패 → 고정 후보만 사용: {e}"[:200])
        print("   ⚠ 실패, 고정 후보만 사용:", str(e)[:150])
        return cfg["candidates"], []
    if meta["warning"]:
        notes.append(meta["warning"])
        print("   ⚠", meta["warning"])
    print(f"   글 {meta['docs']}개 → 후보 {len(proposals)}개 ({meta['mode']}, {meta['model']})")
    (out_dir / "discover_docs.json").write_text(json.dumps(docs, ensure_ascii=False, indent=1), encoding="utf-8")
    known = {collect.norm_kw(c["keyword"]) for c in cfg["candidates"]}
    added, seen = [], set(known)
    for p in proposals:  # 기본 목록·서로 간에 띄어쓰기만 다른 중복은 빼기
        k = collect.norm_kw(p["keyword"])
        if k not in seen:
            seen.add(k)
            added.append({"keyword": p["keyword"], "category": p["category"]})
    for p in proposals:
        p["mode"] = meta["mode"]
    return cfg["candidates"] + added, proposals


def finish_discover(proposals, trends, cfg, out_dir):
    """AI 후보를 쇼핑인사이트로 검증하고, 통과한 것에 근거(기사)를 붙인다."""
    report = discover.verify(proposals, trends, cfg)
    by_kw = {r["keyword"]: r for r in report}
    known = {collect.norm_kw(c["keyword"]) for c in cfg["candidates"]}
    for t in trends:
        r = by_kw.get(t["keyword"])
        if r and r["verdict"].startswith("통과"):
            # 기본 목록에 이미 있던 키워드는 '새로 발견'이 아니므로 구분한다
            origin = "AI 추천(기본 목록에도 있음)" if collect.norm_kw(t["keyword"]) in known else "AI 발견"
            t.update(origin=origin, reason=r["reason"], sources=r["sources"])
    passed = sum(r["verdict"].startswith("통과") for r in report)
    print(f"   AI 후보 {len(report)}개 중 데이터 검증 통과 {passed}개")
    for r in report:
        print(f"     {r['keyword']:<12} {r['verdict']}")
    (out_dir / "discover.json").write_text(json.dumps(
        {"proposed": len(report), "passed": passed, "report": report}, ensure_ascii=False, indent=1),
        encoding="utf-8")


def stage_ai_prices(cfg, args, out_dir, candidates, log, notes):
    """업그레이드 B: AI 가 판매처·가격 후보를 찾고 코드가 검사. 결과는 ai_prices.json 과 가격표에 들어간다."""
    if args.mock or args.no_ai_prices:
        return None
    if not os.environ.get("GEMINI_API_KEY"):
        notes.append("GEMINI_API_KEY 없음 → AI 가격 후보 없이 빈 가격표")
        return None
    print("③ AI 가격 후보 찾기 (Gemini + Google 검색) → 코드 검사 ...")
    found = finder.find_offers(candidates, cfg, per_item=cfg.get("ai_offers_per_item", 4),
                               link_check=not args.no_link_check)
    (out_dir / "ai_prices.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(len(e["offers"]) for e in found.values())
    passed = sum(1 for e in found.values() for o in e["offers"] if o["check"] == "통과")
    log["어느 도구"] = "Python + 네이버 뉴스·블로그 검색 + Gemini + NAVER API HUB 쇼핑인사이트 + Gemini(구글 검색) 가격 후보"
    log["나온 것"] = log.get("나온 것", "") + f" / AI 가격 후보 {total}개(자동 검사 통과 {passed})"
    for kw, e in found.items():
        if e["error"]:
            notes.append(f"{kw}: {e['error']}")
    return found


def mock_offers(state, cfg):
    """샘플 모드: mock.json 상품 중 판매처별 최저가 3곳을 가격표 대신 사용."""
    mock = json.loads((ROOT / "sample_data" / "mock.json").read_text(encoding="utf-8"))
    offers = {}
    for c in state["candidates"]:
        items = mock["offers"].get(c["keyword"])
        if not items:
            continue
        picks = collect.summarize_offers(c["keyword"], items, cfg)["picks"]
        if len(picks) >= cfg["min_picks"]:
            offers[c["keyword"]] = prices.summarize(
                c["keyword"], [dict(p, regular=None, discount=None) for p in picks],
                dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    return offers


# ---------- 2차: 가격표 → 문구 → 카드 ----------

def stage_cards(cfg, args, out_dir, state, offers, log, notes):
    top_n = args.top or cfg["top_n"]
    items = [dict(c, offers=offers[c["keyword"]]) for c in state["candidates"] if c["keyword"] in offers]
    if args.sale_first:  # 세일 있는 아이템을 앞으로 (같은 조건이면 검색 증가율 순서 유지)
        items.sort(key=lambda it: not it["offers"].get("sale"))
    items = items[:top_n]
    if not items:
        raise RuntimeError("가격이 입력된 아이템이 없습니다 (prices.csv 확인)")
    if len(items) < top_n:
        notes.append(f"아이템 {len(items)}/{top_n}개만 카드로 만듦")
    for it in items:
        o = it["offers"]
        print(f"   {it['keyword']}: 최저 {o['lowest']:,}원 ({o['picks'][0]['mall']}), {o['n']}곳"
              + ("" if o.get("sale") else "  · 세일 없음(가격대 비교)"))

    if args.copy:
        # 7단계 사람 검토: 사람이 고친 문구 파일(copy_*.json)로 AI 없이 카드만 다시 만든다
        print("④ 사람이 고친 문구 사용 ...", args.copy)
        saved = json.loads((ROOT / args.copy).read_text(encoding="utf-8"))
        copy = saved.get("copy", saved)
        meta = {"model": "사람 수정 (" + pathlib.Path(args.copy).name + ")", "problems": writer._validate(copy, items)}
    else:
        print("④ AI 문구 작성 ...")
        copy, meta = writer.write_copy(items, state["week"])
    print(f"   모델 {meta['model']}, 문제 {meta['problems'] or '없음'}")
    if meta.get("problems"):
        notes.append("AI 문구 실패→고정 문구 대체: " + "; ".join(meta["problems"])[:200])
    # 실행마다 AI 문구를 따로 남겨 다음 실행과 비교할 수 있게 한다
    stamp = dt.datetime.now().strftime("%H%M%S")
    (out_dir / f"copy_{stamp}.json").write_text(
        json.dumps(dict(meta=meta, copy=copy), ensure_ascii=False, indent=1), encoding="utf-8")

    print("⑤ 카드 렌더링 ...")
    checked_at = max(it["offers"]["checked_at"] for it in items)
    slides = render.build_slides({
        "week_label": state["week"], "items": items, "copy": copy, "sample": state["mock"],
        "checked_at": checked_at, "data_range": state["data_range"]})
    pngs = render.render(slides, out_dir)

    log["나온 것"] = (f"PNG {len(pngs)}장, 문구 {meta['model']}, "
                   + ", ".join(f"{it['keyword']} 최저 {it['offers']['lowest']:,}원" for it in items))
    (out_dir / "caption.txt").write_text(build_caption(copy, items, checked_at, state["mock"]), encoding="utf-8")
    (out_dir / "data.json").write_text(json.dumps(
        dict(state, llm=meta, copy=copy, items=items), ensure_ascii=False, indent=1), encoding="utf-8")
    return pngs, items, meta


def build_caption(copy, items, checked_at, sample):
    lines = []
    if sample:
        lines.append("[SAMPLE — 샘플 데이터로 만든 시험 게시물, 실제 가격 아님]\n")
    lines.append(copy["caption_intro"].strip())
    lines.append("")
    for i, it in enumerate(items, 1):
        o = it["offers"]
        best = o["picks"][0]
        deal = f", 정가 대비 −{best['discount']}%" if best.get("discount") else ""
        lines.append(f"{i}. {it['keyword']} — 최저 {o['lowest']:,}원 ({best['mall']}{deal}) · 검색 ▲{round(it['growth'])}%")
    lines.append("")
    lines.append(f"📌 가격은 {checked_at} 기준 판매처 페이지에서 확인했어요. 판매처 사정으로 바뀔 수 있어요.")
    lines.append("💾 저장해두고 결제 전에 다시 비교해 보세요!")
    lines.append("")
    lines.append(" ".join("#" + h.lstrip("#").replace(" ", "") for h in copy["hashtags"]))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="샘플 데이터로 1·2차 한 번에 실행")
    ap.add_argument("--resume", help="가격표를 채운 실행 폴더 (예: output/20261015_090000)")
    ap.add_argument("--copy", help="--resume 과 함께: 사람이 고친 문구 파일(copy_*.json)로 AI 없이 카드 다시 만들기")
    ap.add_argument("--top", type=int, help="카드로 만들 아이템 수 (기본 config.top_n)")
    ap.add_argument("--ages", help="대상 연령 (예: 20 / 20,30)")
    ap.add_argument("--gender", choices=["f", "m"], help="대상 성별 (f/m, 없으면 전체)")
    ap.add_argument("--weeks", type=int, help="검색 추이 기간(주), 기본 config.weeks")
    ap.add_argument("--no-discover", action="store_true", help="AI 후보 찾기 없이 고정 후보만 사용")
    ap.add_argument("--find", help="이 키워드(쉼표로 여러 개)의 AI 가격 후보 찾기만 시험")
    ap.add_argument("--no-ai-prices", action="store_true", help="AI 가격 후보 없이 빈 가격표만 만들기")
    ap.add_argument("--no-link-check", action="store_true", help="AI 후보의 상품 페이지 열어보기(링크 검사) 생략")
    ap.add_argument("--sale-first", action="store_true", help="--resume: 세일 있는 아이템을 카드 앞쪽에")
    ap.add_argument("--tester", default="", help="테스트 기록표의 실행자 이름")
    ap.add_argument("--note", default="", help="테스트 기록표 메모")
    args = ap.parse_args()

    load_env()
    cfg = load_config()
    if args.ages:
        cfg["audience"]["ages"] = [a.strip() for a in args.ages.split(",")]
    if args.gender:
        cfg["audience"]["gender"] = args.gender
    if args.weeks:
        cfg["weeks"] = args.weeks
    log = {"날짜": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "실행자": args.tester}
    notes = [args.note] if args.note else []
    t0 = time.time()
    step = "시작"
    try:
        if args.find:
            out_dir = ROOT / "output" / (dt.datetime.now().strftime("%Y%m%d_%H%M%S") + "_find")
            out_dir.mkdir(parents=True)
            kws = [k.strip() for k in args.find.split(",") if k.strip()]
            cats = {c["keyword"]: c["category"] for c in cfg["candidates"]}
            cands = [{"keyword": k, "category": cats.get(k, "50000000")} for k in kws]
            log["넣은 것"] = f"키워드 {', '.join(kws)}"
            step = "③ AI 가격 후보 찾기·검사"
            if not os.environ.get("GEMINI_API_KEY"):
                raise RuntimeError(".env 에 GEMINI_API_KEY 가 없습니다")
            found = stage_ai_prices(cfg, args, out_dir, cands, log, notes)
            prices.write_sheet(out_dir / "prices.csv", cands, found=found)
            for kw, e in found.items():
                for o in e["offers"]:
                    print(f"   [{o['check']}] {kw} | {o['mall']} {o['price']:,}원"
                          + (f" (정가 {o['regular']:,})" if o["regular"] else "") + f" | {o['link']}")
                    print(f"        {' / '.join(o['notes'])}")
                for d in e["dropped"]:
                    print(f"   [버림] {kw} | {d}")
            log.update({"어느 단계": step, "성공/실패": "성공" if any(e["offers"] for e in found.values()) else "실패",
                        "산출물": f"{rel(out_dir)}/prices.csv"})
            print(f"\n완료: {out_dir}/prices.csv (링크를 눌러 가격이 맞는지 직접 확인해 보세요)")
        elif args.resume:
            out_dir = (ROOT / args.resume).resolve()
            state = json.loads((out_dir / "trends.json").read_text(encoding="utf-8"))
            log["넣은 것"] = f"사람이 채운 가격표 {rel(out_dir)}/prices.csv"
            log["어느 도구"] = "Python + 엑셀 가격표(AI 후보 승인) + Gemini API + Edge"
            step = "③ 가격표 검사"
            print(step, "...")
            offers, problems = prices.read_sheet(out_dir / "prices.csv",
                                                 [c["keyword"] for c in state["candidates"]], cfg["min_picks"])
            for p in problems:
                print("   ⚠", p)
            notes += problems
            step = "④~⑥ 문구·카드·저장"
            pngs, items, meta = stage_cards(cfg, args, out_dir, state, offers, log, notes)
            full = len(items) == (args.top or cfg["top_n"]) and not meta.get("fallback")
            log.update({"어느 단계": "3~6 가격표 검사→문구→카드→저장",
                        "성공/실패": "성공" if full else "부분 성공",
                        "산출물": f"{rel(out_dir)} (PNG {len(pngs)}장)"})
            print(f"\n완료: {out_dir}\n→ 사람 확인: 카드·caption.txt 를 보고 data.json 의 상품링크로 가격을 다시 확인한 뒤 게시")
        else:
            run_id = dt.datetime.now().strftime("%Y%m%d_%H%M%S") + ("_mock" if args.mock else "")
            out_dir = ROOT / "output" / run_id
            out_dir.mkdir(parents=True)
            step = "①~② 트렌드 수집·선정"
            print(step, "...")
            state = stage_trends(cfg, args, out_dir, log, notes)
            if args.mock:
                step = "④~⑥ 문구·카드·저장"
                pngs, items, _ = stage_cards(cfg, args, out_dir, state, mock_offers(state, cfg), log, notes)
                log.update({"어느 단계": "1~6 전체 (샘플 데이터)", "어느 도구": "Python + 샘플 데이터 + Edge",
                            "성공/실패": "성공", "산출물": f"{rel(out_dir)} (PNG {len(pngs)}장)"})
                print(f"\n완료: {out_dir}")
            else:
                log.setdefault("어느 도구", "Python + 네이버 뉴스·블로그 검색 + Gemini + NAVER API HUB 쇼핑인사이트")
                log.update({"어느 단계": "0~3 AI 후보 찾기→검색 추이 수집→상승 아이템 선정→AI 가격 후보·검사 (+가격표 생성)",
                            "성공/실패": "성공", "산출물": f"{rel(out_dir)}/prices.csv"})
                print(f"\n1차 완료: {out_dir}")
                print("→ 사람: prices.csv 를 엑셀로 열어 AI 후보의 상품링크를 눌러 보고, 가격이 맞으면 '승인(O/X)' 칸에 O")
                print("        (아이템마다 2곳 이상. '직접 확인' 표시는 특히 꼼꼼히. 후보가 모자라면 빈 줄에 직접 입력)")
                print(f"→ 그다음: python run.py --resume {rel(out_dir)}")
    except Exception as e:
        log.update({"어느 단계": step, "성공/실패": "실패"})
        notes.append(f"{type(e).__name__}: {e}"[:300])
        traceback.print_exc()
    finally:
        log["소요(초)"] = round(time.time() - t0, 1)
        log["문제·메모"] = " | ".join(n for n in notes if n)
        append_log(log)
    return 0 if log.get("성공/실패", "").startswith(("성공", "부분")) else 1


if __name__ == "__main__":
    sys.exit(main())
