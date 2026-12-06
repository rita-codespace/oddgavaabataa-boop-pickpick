# 픽픽 — 패션 세일 레이더 에이전트

한양대 디지털마케팅전략 2026 Fall 조 과제. 조원: 어드가바(oddgavaa bataa), 알탄(purevjav Altan). 조 이름 「픽픽」.
20대가 검색하기 시작한 패션 아이템을 네이버 쇼핑인사이트로 고르고, 사람이 확인한 판매처 가격으로 인스타 캐러셀(1080×1350 PNG 7장)과 게시 문구를 만든다.

## 마감·평가
- **2026-10-19(월)**: 에이전트 완성 + 실제 데이터로 만든 산출물 최소 1개 제출 (샘플 데이터 결과물은 인정 안 됨)
- 제출 경로: 팀슬랙(lab-slack.onrender.com, 워크스페이스 Under_DM_2026Fall) 조 설계서 + 조 구글 드라이브 폴더 → 「작업 올리기」
- 설계서: 10개 항목, 단계 7개, 기능 목록, 대화창 실행 기록, 테스트 기록 20줄 이상(조 합계)
- 교수 원칙: 채팅창 복사가 아니라 파일·코드가 생기는 실행만 인정. 테스트 기록은 실제로 실행한 것만.
- 이후: 웹앱 배포 + RITA(rita.ai.kr) 등록, 코드는 github.com/rita-codespace

## 실행
```
python run.py                                   # 1차: ⓪ AI 후보 찾기 → 트렌드 수집 → 상위 6개(4+예비2) → AI 가격 후보 → output/<시각>/prices.csv
(사람) prices.csv 의 AI 후보 링크를 보고 맞으면 '승인(O/X)' 칸에 O (모자라면 빈 줄에 직접 입력)
python run.py --find "어그 부츠"                 # AI 가격 후보 찾기만 시험
python run.py --no-ai-prices --no-discover      # 예전 방식(고정 후보 + 빈 가격표)
python webapp/server.py                         # 웹앱 http://localhost:8000
python run.py --resume output/<시각>            # 2차: 가격표 검사 → AI 문구 → PNG 7장·caption.txt·data.json
python run.py --mock                            # 샘플 데이터로 전체 시험 (카드에 SAMPLE 표시)
옵션: --top N --ages 20,30 --gender f|m --weeks N --tester 이름 --note "메모"
```
설치 불필요: Python 3 표준 라이브러리 + Windows 기본 Microsoft Edge(헤드리스 PNG 렌더링).
키는 `.env`(NAVER_HUB_ID, NAVER_HUB_SECRET, GEMINI_API_KEY). `.env` 는 절대 공유·업로드·출력 금지.

## 구조
- `radar/collect.py` — NAVER API HUB 쇼핑인사이트 호출(`naverapihub.apigw.ntruss.com/shopping/v1/category/keywords`, 헤더 X-NCP-APIGW-API-KEY-ID/KEY), 증가율 = 지난주 ÷ 직전 3주 평균
- `radar/finder.py` — (업그레이드 B) Gemini + Google 검색 grounding 으로 판매처·가격·링크 후보 → 코드 검사 → '통과'/'직접 확인'. 무료 키는 429 → 첫 아이템에서 멈추고 빈 가격표로 진행
- `webapp/` — (업그레이드 D) 웹앱. `webapp/배포_방법.md` 참고
- `radar/prices.py` — 가격 입력표 생성(네이버쇼핑 낮은가격순·무신사 검색 링크)·검사(빈칸, 정가<판매가, 2곳 미만)·할인율/가격차 계산
- `radar/writer.py` — Gemini(또는 Claude) API로 문구 작성. 숫자 금지·글자 수 검사, 실패 시 1회 재요청 → 고정 문구
- `radar/render.py` — HTML 카드 템플릿 → Edge 헤드리스 PNG
- `run.py` — 단계 연결, `logs/test_log.csv` 에 팀슬랙 테스트 기록표와 같은 칸 순서로 1줄 자동 기록
- `config.json` — 후보 키워드 22개, 대상(20대), 기준값

## 중요한 결정 (바꾸기 전에 이유 확인)
- 2026-07-31부터 네이버 검색·데이터랩 API는 developers.naver.com 이 아니라 ncloud.com **NAVER API HUB** 에서만 신청 가능. 앱 이름 `pickpick`, 쇼핑인사이트 연결됨(월 30,000회 무료).
- API HUB에 **쇼핑 검색 API 없음** → 가격 자동 수집 불가 → 사람이 가격표 입력 + 에이전트 검사로 설계 변경.
- 카드 비중: 가격 70 / 트렌드 30. AI는 숫자를 쓰지 않는다(가격·증가율은 코드가 원자료 그대로 넣음).
- 판매처 상품 이미지는 저작권 문제로 카드에 넣지 않음.

## 현재 상태 (2026-10-18)
- 10/16 학교 PC에서 한 작업(테스트 20줄의 실제 실행)은 파일이 유실됨. 팀슬랙 테스트 기록은 그 실행 기록이며, 그 "다음에 바꿀 것"을 10/18 코드에 다시 반영함.
- 제출용 최종 결과물: `output/20261018_135829` (실제 가격표, Gemini `gemini-flash-lite-latest` 문구, caption 의 "장바구니" 표현은 7단계 사람 검토로 수정). 제출 묶음: `제출_구글드라이브용/`.
- 10/18 완료: 29CM 가격은 첫 구매가라 일반가 278,000원으로 수정, 표지·캡션은 `--copy copy_사람수정.json` 으로 사람 수정. 팀슬랙 설계서(미작성 0, 테스트 28줄, 실행 기록 4건, ⑨ 최종 카드, ⑩ 인스타 3개) 정리. 드라이브 조 폴더(링크 공개 뷰어)에 `제출_구글드라이브용` 업로드 확인(.env 없음).
- 남음: 팀슬랙 「수업 게시판」 제출함이 아직 0개(교수가 열면 「작업 올리기」). 중간고사 개인 과제는 사용자가 나중에 하기로 함.
- Gemini 모델 이름은 자주 바뀜: `gemini-2.5-flash-lite` 는 10/18 기준 404. writer.py 는 404 면 다음 후보로 넘어감.
- `logs/claude_시험기록_*.csv` 는 Claude가 시험으로 돌린 기록이라 팀슬랙 테스트 기록에 쓰지 않는다. Claude 시험 실행은 `RADAR_LOG=claude_시험기록_12월.csv` 로 돌린다.

## 12/04 업그레이드 (진행 중) — "지금까지는 약하다" 회고 후
- A 완료: ⓪ AI 후보 찾기 `radar/discover.py` — 네이버 뉴스·블로그 최근 21일 글 → Gemini 가 상품 키워드 추출(근거 글 번호 필수) → 쇼핑인사이트로 검증(통과/보류/탈락 + 이유) → `discover.json`. `--no-discover` 로 끄기.
- 묶음마다 기준 키워드(의류 '가디건', 잡화 '머플러')를 넣어 '기준 대비 검색량'(vs_anchor ≥ 5%)으로 작은 키워드 착시를 거름.
- 확인 사실(12/04): Gemini 구글 검색 연동·이미지 생성 모두 무료 키에서 429(유료 필요). 일반 호출은 됨. API HUB `/search/v1/shop` 은 404(쇼핑 검색 없음 재확인). `/search/v1/news`·`blog` 는 있으나 pickpick 앱에서 미활성(401) → 사용자가 콘솔에서 켜야 함. 켜기 전엔 'AI 지식만(출처 없음)' 모드로 동작.
- 남음: C 코디 이미지(무료 이미지 API 또는 Gemini 유료), 배포·RITA, 인스타 게시, 발표.

## 최종 단계 (2026-12-02 ~ 12-04)
- 남은 필수: **웹앱 배포 + RITA 등록**, **GitHub(rita-codespace)에 코드**, 처음 공지 기준 **실제 인스타 게시 + 조회수 평가**, 설계서 ②와 맞게 **매주 월요일 자동 실행**. 최종 마감일·발표 날짜는 아직 모름(교수 최종 공지 확인 필요).
- 12/02 어드가바 세션의 자체 평가 "약하다": ① 세일이 거의 없음(어그 부츠 두 판매처 같은 가격, 할인은 바시티뿐) ② 정해 둔 22개 안에서 순위만 매겨 트렌드를 "발견"하지 않음 ③ 옷이 안 보이는 카드 ④ AI는 문구만 씀 ⑤ 터미널 전용.
- 업그레이드 후보(추천 순서 A → C → D, B는 A와 함께): **A** Gemini 웹 검색으로 후보 15~20개 → 쇼핑인사이트로 검증된 것만 카드 / **B** AI가 판매처·가격·링크 후보 수집, 사람은 승인만 / **C** AI 생성 코디 이미지 / **D** 웹앱(트렌드 찾기 → 가격 승인 → 카드 다운로드, PNG는 브라우저에서) / E 릴스 영상. 방향 전환 제안: "세일 레이더" → "이번 주 뜨는 템 + 가격대별 추천(가성비/중간/프리미엄)". 아직 결정 안 함.
- 설계서 댓글 피드백(반영 계획): 김결 — 최저가 대신 가격대 표시, 작년 같은 주 대비, 카테고리별 선정 / 이준민 — 주별 가격 변동 표시, 해외직구는 한계로 명시.
- 발표 슬라이드 13장(한국어, 발표자 노트 포함): https://claude.ai/artifact/RBzgNVvGhRxzxeSoZn5AXa — 원본 파일은 `../발표자료_slides/project/`. 피드백 슬라이드 상태 칸은 `[계획]` 자리표시. 업그레이드를 하면 슬라이드도 고쳐야 함.
- 팀슬랙 테스트 기록은 28줄(성공 20, 실패 8). 이 폴더 `logs/test_log.csv` 에는 15줄만 있음(10/16 학교 PC 기록 유실).
- 12/02 어드가바 Claude 대화 기록이 지워져 이 폴더를 통째로 공유함(`00_작업대화기록/` 에 원본 대화 내보내기).

## 업그레이드 B 진행 (2026-12-04)
- 구현 완료: `radar/finder.py`, `prices.py`(승인 칸·AI 근거 칸, AI 줄은 O 없으면 안 씀, X 는 제외, 사람이 쓴 줄은 그대로), `run.py`(`--find`, `--no-ai-prices`, `--no-link-check`, `--sale-first`), `config.json` 의 `ai_offers_per_item`.
- 시험: 가짜 AI 답으로 검사·가격표·승인 읽기(CP949 저장 포함), `--mock` 전체 흐름은 Claude 컨테이너에서 확인. **실제 Gemini 검색·링크 검사는 아직 안 돌려 봄**(컨테이너에서 키 주입 불가, 쇼핑몰 접속 차단) → PC에서 `python run.py --find "어그 부츠"` 로 첫 시험 필요.
- 세일 없음: 정가 없는 후보는 '세일 없음' 표시, offers 에 `sale` 값. 카드는 원래대로 가격차를 보여 줌. `--sale-first` 면 세일 있는 아이템을 앞으로.
- 12/04 어드가바 세션 결과: Gemini+Google 검색 연동·이미지 생성은 무료 키 429(결제 필요), API HUB 쇼핑 검색 404, 뉴스·블로그 검색은 앱에서 꺼져 있음. 어드가바 쪽은 업그레이드 A(뉴스·블로그 → AI 키워드 후보 → 쇼핑인사이트 검증, 코듀로이 팬츠 ▲122%)를 구현함 → 12/04 저녁 이 폴더(pickpick_합친코드)에서 A + B + D 를 하나로 합침. 429 면 첫 아이템에서 멈추고 빈 가격표로 계속 진행.
- 원칙 유지: AI가 찾은 가격도 사람이 링크로 확인하고 O 를 적어야 카드에 들어감(가격 지어내기 방지).

## 웹앱 D (2026-12-04 시작)
- `webapp/server.py`(표준 라이브러리 HTTP 서버) + `webapp/static/`(index.html, app.js, app.css, vendor/ html-to-image·jszip MIT). 실행 `python webapp/server.py` → :8000. 배포 `render.yaml`(Render 무료), 방법 `webapp/배포_방법.md`.
- 흐름: 조건(연령·성별·아이템 수) → 트렌드 → 가격 승인(체크한 줄만, AI 후보·직접 입력·최근 확인 가격 불러오기) → AI 문구 검토(글자 수·숫자·금지어 실시간 검사, 위반 시 경고 후 '그래도 만들기') → 카드 7장 미리보기 + PNG/zip(브라우저에서 생성) + 캡션.
- 네이버 키 없으면 데모 모드(샘플·SAMPLE 표시). 웹 실행 기록은 `logs/web_log.csv`(팀 테스트 기록과 분리). 승인된 가격은 `webapp/price_history.json` 에 쌓임(10/18 최종 가격으로 시작) → 이준민 피드백 '주별 가격 변동'의 바탕.
- 불러온 지난 가격을 쓰면 카드의 확인 시각은 그중 가장 오래된 시각(지금 확인한 척 안 함).
- `prices.check_rows()` 로 엑셀 가격표와 웹앱이 같은 검사 사용. writer 고정 문구에 금지어 '가장 많이'가 있던 버그 수정.
- 12/04 디자인 변경: 사용자가 준 StylePick 목업(검정·빨강 스트리트, Kaushan Script·Permanent Marker 글꼴) 스타일로 다시 만듦. 왼쪽 메뉴(트렌드/가격 비교/문구/카드), 위쪽 조건 바, 아이템 타일(상품 사진 대신 선 아이콘), 가운데 큰 키워드+추이, 오른쪽 'Style Compare' 판매처 카드(BEST PRICE·할인율·Go to Store). 목업의 'Real-time' 문구는 사실이 아니라 안 씀. `webapp/static/hero.jpg` 를 넣으면 가운데 배경 사진으로 씀(권리 있는 사진만). 브랜드명 StylePick 은 목업 따라 임시. 인스타 카드(render.py)는 아직 예전 크림·라임 디자인.
- 시험: Claude 컨테이너에서 데모 모드로 Playwright 전체 흐름(PNG 7장 1080×1350 zip, 모바일 390px) 확인. 실제 키·배포는 아직.

- 합친 뒤(12/04): 웹앱 트렌드 단계에서도 ⓪ AI 후보 찾기(A) 사용(라이브 모드 + Gemini 키 + 위쪽 'AI 새 아이템: 찾기'). 'AI 발견' 표시, 기사 근거·링크, 검증 결과(통과/보류/탈락) 표시. finder 모델 목록에서 404 나는 2.5-flash 제거. 가격 칸 입력 중 화면을 다시 그려 커서가 사라지던 문제 수정.

- 12/05 목업 사진 버전: `webapp/static/img/`(사용자 목업 이미지에서 자른 모델 hero.jpg, 카테고리 예시 jacket/tee/pants/sneakers/belt.jpg — 실제 상품 사진 아님, 로고 있는 비니·가방은 뺌). 타일·가운데·판매처 카드에 사용. 판매처 카드는 보기 모드(사진·MALL·BEST PRICE·₩가격·할인율·Go to Store) + ✎ 수정 모드. **Go to Store**: 상품 링크가 있으면 그 상품 페이지로 바로, 없으면 무신사/29CM/네이버쇼핑 검색 결과(라벨로 구분). 링크를 붙이면 도메인으로 쇼핑몰 이름 자동 입력.

## 12/06 배포·점검 반영
- 배포: https://pickpick-sale-radar.onrender.com (Render 무료, GitHub purevjavaltan071-debug/pickpick main 에 push 하면 자동 배포). 키는 Render Environment 에만.
- 점검 결과 반영: 서버 시간 KST 고정(server.py, 'KST-9'), 인스타 카드(render.py)를 StylePick 검정·빨강으로 통일, 카드 장수 실제 표시, AI 가격 찾기는 `GEMINI_SEARCH=on`(결제 키)일 때만 버튼·아니면 "유료 키 필요" 회색 안내, 긴 아이템명 글씨 자동 축소(웹·카드), 순위는 증가율 10% 이상(`min_rank_growth`), 띄어쓰기만 다른 중복 제거(`collect.norm_kw`), 타일 숫자에 "판매처 n/2" 표기, 이미지 출처 표기(화면 왼쪽 아래·README).
- 남음(계정 주인): ncloud API HUB pickpick 앱에서 검색 > 뉴스·블로그 체크 → 그 전엔 AI 후보가 기사 출처 없이 나옴("AI가 새로 제안"으로 표시).

## 참고 문서
- `설계서_초안.md`, `설계서_수정할곳.md` — 팀슬랙 설계서 칸별 붙여넣기 글
- `테스트_계획.md` — 테스트 20개 명령
- 공유 페이지: https://claude.ai/artifact/3XMLmEAyUkEAHJij1MFt8e
- 참고 원본: https://www.sabrina.dev/p/if-canva-and-n8n-had-a-baby
