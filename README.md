# CREWUS (크루스)

CREW + US. **A new position. A better team.** · One app, one staff, your philosophy.

CREWUS는 기존 전문 스태프를 대신하는 도구가 아니라 새로운 AI 스태프 포지션이다. 감독의 철학, 코치진의 전문성, 선수별 경기력과 팀 운영 정보를 연결한다. 하나의 앱에서 하나의 Agent가 일한다. 브랜드 기본은 Full Dark 테마와 Power Blue `#00B4FF`이고, 고충실도 디자인은 별도 기획에서 정한다.

## 해커톤 제출 (2026 LangChain Personal Agent Hackathon) — 현재

[최종 보고서](docs/hackathon/report.md) · [제출 자료(설명서·영상 구성)](docs/hackathon/submission.md) · [계획](docs/hackathon/plan.md) · [ADR 0006](docs/adr/0006-hackathon-condition-checks-and-run-records.md) · [실제 영상 검증](docs/evaluation/phase5-video/README.md) · [라이선스](docs/evaluation/licenses.md)

감독·코치·선수가 **하나의 CREWUS Agent**와 일한다. Agent는 새 일정과 경기 변화를 보고, 이 감독의 철학에 비추어 지금 개입할지(개입·침묵·보류·검토)를 판단하고, 필요한 업무의 초안을 만든다. 선수에게 가는 것은 감독이 승인한 버전뿐이다. 모든 실행은 기록으로 남는다.

**데이터 구분 (반드시 읽을 것)**

| 구분 | 내용 |
|---|---|
| 가상 시연 데이터 | 팀(수원특례시청), 다음 상대(포항시체육회), 선수, 감독 철학·교훈, 코치 메모, 선수 기록·목표, 훈련. 실제 팀이 제공한 자료가 아니다 |
| 실측 | 권한을 확인한 대학배구 중계 녹화(KUSF SPORT, CC BY 3.0)의 **점수판 표시**(팀별 점수, 세트, 팀 이름, 변화 시각)와 근거 클립. 녹화 파일의 로컬 재생이며 라이브 카메라가 아니다 |
| 측정하지 않는 것 | 선수 식별, 기술 동작, 로테이션, 전술, 득점 원인, 랠리 종료 시각 |
| 모델 | 이 기기의 Ollama `qwen3:8b` (loopback). 원격 API 호출 0건, 비용 0원. LangSmith 미연결(실행 기록은 로컬 구조화 기록) |

**설치 (macOS ARM64, Python 3.14에서 검증)**

```sh
python3.14 -m venv .venv && .venv/bin/python -m pip install -r requirements.lock
# 점수판 OCR 모델 (공식 tessdata_fast, Apache-2.0) — 새 환경에서 한 번
mkdir -p .models/tesseract
curl --fail -L https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/eng.traineddata -o .models/tesseract/eng.traineddata
echo '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2  .models/tesseract/eng.traineddata' | shasum -a 256 -c
.venv/bin/python -m unittest discover -s tests          # 모델 없이 실행되는 회귀 테스트
```

**실행**

```sh
# 터미널 1 — 프로젝트 전용 로컬 모델 서버 (시스템 Ollama와 분리)
OLLAMA_HOST=127.0.0.1:11435 ollama serve
# 터미널 2
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen3:8b
# 앱: 선수별 준비 자료를 Deep Agent가 판단 (--team-agent). 기본 계약은 phase2-staff-v1 · crew-prep-v1
OLLAMA_HOST=127.0.0.1:11435 .venv/bin/python -m crewus.server --demo --model qwen3:8b --team-agent
#   선택 계약: --prompt-version phase8-staff-v8 (판단), --prep-contract crew-prep-v2 (준비 자료, 채택하지 않음)
# 심사 재현 7사례 + 시연 시나리오 A~D (실제 모델 실행, 실행 기록 생성). 검증 팩이 필요하다 → docs/evaluation/phase5-video/README.md 6절
OLLAMA_HOST=127.0.0.1:11435 .venv/bin/python -m scripts.hackathon_demo --contract phase8-staff-v8 --prep-contract crew-prep-v1 --out docs/hackathon/runs
# 그 실행이 남긴 상태로 화면 점검 (모델 호출 없음)
.venv/bin/python -m scripts.hackathon_ui --out docs/evaluation/hackathon-ui
# 판단 평가 (동결된 미공개 세트) 와 채점
OLLAMA_HOST=127.0.0.1:11435 .venv/bin/python -m scripts.phase2_eval --mode local --model qwen3:8b --prompt-version phase8-staff-v8 --set hackathon_d --out artifacts/hk-v8   # --set hackathon | hackathon_c | hackathon_d | phase5
.venv/bin/python -m scripts.phase5_criteria --run v8=artifacts/hk-v8 --out artifacts/hk-criteria.json
# 선수별 준비 자료 개인화 평가 (세트 a: 개발에 사용, 세트 b: 미공개)
OLLAMA_HOST=127.0.0.1:11435 .venv/bin/python -m scripts.hackathon_prep_eval --model qwen3:8b --contract crew-prep-v1 --set b --out artifacts/prep-v1-b
```

모델 평가는 한 번에 하나씩 돌린다. 같은 기기에서 여러 개를 동시에 돌리면 요청 시간 초과(120초)가 생긴다.

**알려진 한계** — 자세한 내용과 수치는 [최종 보고서](docs/hackathon/report.md)에 있다.

- 판단 정확도 목표 중 충족하지 못한 항목이 있으며 보고서에 그대로 적었다(미공개 세트에서 판단 필요 사례 73~91%, 비개입 처리는 모델 자체 56~67%, 서버 검증 후 81~95%). 재현 실행의 7사례 중 거절 교훈의 다음 판단 반영은 실패했다. 테스트 통과 수는 모델 판단 정확도가 아니다.
- 서버 기본 계약은 `phase2-staff-v1` 그대로다. 시연 명령은 `phase8-staff-v8`을 명시한다.
- 실시간 입력은 녹화 파일 재생으로만 검증했다. 카메라·네트워크 스트림은 검증하지 않았다.
- 실제 영상은 대학배구 한 경기, 한 방송 그래픽, 20분이다. 실업배구 영상은 확보하지 못했다.
- 화면은 headless Chrome의 모바일·태블릿·데스크톱 크기로 점검했다. 실제 기기와 보조 기술은 점검하지 않았다.
- 로컬 8B 모델은 판단 한 건에 수십 초가 걸린다.

## 화면 디자인 정리 (2026-12-13)

[디자인 토큰과 공통 컴포넌트](docs/product/design-system.md) · 점검 기록 `docs/evaluation/ui-refine/`

기능·API·권한·메뉴는 그대로 두고 화면만 정리했다. 1200px 격자, 4px 여백 단위, 28/20/16/14px 글자 체계, Staff Black·Surface `#242424`·Divider `#363636`·Power Blue 토큰을 쓴다. 스태프 홈은 다음 경기와 준비 현황, 선수 홈은 개인 기량 그래프를 맨 위에 둔다. 상태가 바뀌어도 요소의 위치와 크기가 변하지 않는다.

```sh
.venv/bin/python -m crewus.server --demo --port 8787                 # 로컬 미리보기 (모델 없이 화면 확인) → http://127.0.0.1:8787
.venv/bin/python -m scripts.ui_review --label after                  # 6개 화면 크기 × 3역할 화면 점검 → artifacts/ui-refine/after
.venv/bin/python -m scripts.ui_review --compare                      # artifacts/ui-refine/compare.html (전후 비교)
```

## Phase 4 (기록 보존)

[Phase 4 보고서](docs/phase4-report.md) · [ADR 0005](docs/adr/0005-phase4-analysis-engine-and-judgment.md)

- **독립 분석 엔진 (`crewus/analysis.py`):** 점수·세트 상태, 연속 득점과 실점, 경기 흐름, 기술별 기록, 이전 경기·본인 기록 대비 변화, 포지션·팀 합산을 모델 없이 계산한다. 모든 결과에 출처, 표본 수, 계산 기준, 데이터 버전, 미측정 항목이 붙는다.
- **판단 전용 Agent 계약 `phase4-staff-v4` (선택 사용):** 서버가 검증된 사실을 주고, 모델은 업무 필요성·중요도·감독 철학과의 관계·필요 직무만 판단한다. 운영 기본값은 `phase2-staff-v1`이며, 서버가 이 값을 명시적으로 기본 설정한다.
- **안전장치와 Agent 판단을 따로 집계:** 서버 안전장치가 막은 것과 Agent가 스스로 맞힌 것을 구분해 기록한다.
- **기량 그래프:** 선수 홈에는 개인 그래프, 감독·코치 홈에는 선수단 그래프. 기록이 바뀌면 다시 계산하고 재계산 기록을 남긴다. 종합 점수와 선수 순위는 없다.
- **선제적 루틴:** 훈련 결과가 다음 준비 자료에 반영된다. 브리핑은 미리 준비되고, 같은 질문과 같은 업무는 반복하지 않는다.
- **화면:** 선수 모바일, 스태프 모바일, 태블릿·데스크톱 컨트롤타워. 6개 메뉴와 브랜드 토큰은 그대로다.

```sh
.venv/bin/python -m crewus.server --demo                                   # 기본 계약(v1)
.venv/bin/python -m crewus.server --demo --prompt-version phase4-staff-v4  # 판단 전용 계약(선택)
.venv/bin/python -m scripts.phase4_e2e                                     # HTTP 수직 슬라이스 42개 점검
.venv/bin/python -m scripts.phase4_ui                                      # 실제 브라우저 화면 점검과 캡처
.venv/bin/python -m scripts.phase2_eval --mode local --model qwen3:8b --set phase4 --prompt-version phase4-staff-v4 --repeat 2 --out artifacts/p4
.venv/bin/python -m scripts.phase4_split --run v4=artifacts/p4 --out artifacts/p4-split.json   # --reverify v4=artifacts/p4: 저장된 출력에 현재 검증기만 다시 적용
.venv/bin/python -m unittest discover -s tests
```

## Phase 3 (기록 보존)

[Phase 3 보고서](docs/phase3-report.md) · [ADR 0004](docs/adr/0004-phase3-team-work-system.md)

- **6대 업무 영역:** 경기 준비, 실시간 경기 지원, 경기 사후 분석, 훈련 설계 및 관리, 선수 개인 매니징, 팀 운영 지원. 모두 한 Agent의 일이다.
- **선제적 루틴:** 일정, 기록, 영상, 피드백, 훈련 이벤트가 생기면 필요한 업무를 자동으로 예약한다. 같은 업무는 중복으로 만들지 않고, 재시작 후에도 이어서 처리한다.
- **선수 기량 엔진:** LLM 없이 기록에서 정확한 계산식으로 지표를 낸다. 측정되지 않은 값은 0으로 표시하지 않고, 정정 이력을 남기며, 종합 점수는 만들지 않는다.
- **Team Intelligence:** 감독·코치 지식(출처, 범위, 버전 포함), 승인된 목표, 상대 분석을 묶어 선수별 준비 자료를 만든다. 감독·코치 의견이 충돌하면 감독 검토를 요청한다.
- **화면:** 역할별 6개 메뉴(감독·코치: 홈, 선수단, 경기, 훈련, 일정, 스태프 / 선수: 홈, 내 기량, 경기, 훈련, 일정, 스태프). 모바일에는 주요 메뉴 4개와 전체 메뉴를 둔다.

```sh
.venv/bin/python -m crewus.server --demo          # 데모 시즌(합성 데이터, 가상 시간) 포함
.venv/bin/python scripts/phase3_e2e.py            # 경기 준비 → 승인 → 전달 → 후속까지 HTTP 검증
.venv/bin/python scripts/phase3_personalization.py
.venv/bin/python scripts/phase2_eval.py --mode local --model qwen3:8b --set phase3 --prompt-version phase3-staff-v3 --out artifacts/p3
.venv/bin/python -m unittest discover -s tests
```

## Phase 2 (기록 보존)

[Phase 2 보고서](docs/phase2-report.md) · [ADR 0003](docs/adr/0003-phase2-staff-contract.md) · [무료 API 키 설정](docs/free-api-setup.md) · [실제 영상 검증](docs/evaluation/phase2-video/README.md)

- 판단 계약 `phase2-staff-v1`: 관찰 조회 → 감독 철학 조회 → 필요한 직무만 선택한다(전력분석, 영상분석, 포지션 코칭 보조, 매니징, 통역). 직무별 결과물은 서버가 검증된 데이터로만 만든다.
- 개인화: 지속 선호와 수정·거절 교훈을 감독이 확인, 수정, 삭제할 수 있다. 다음 초안에 어떤 선호가 반영됐는지 표시된다. 일회성 지시는 해당 관찰에만 적용된다.
- 업무 완결 기록: `GET /api/issues/<id>/timeline`.

```sh
# 앱 (Phase 2 계약)
.venv/bin/python -m crewus.server --demo --mode local --model qwen3:8b --prompt-version phase2-staff-v1
# 모델 평가: 기존 7 + 미공개 19, 반복 실행
.venv/bin/python -m scripts.phase2_eval --mode local --model qwen3:4b-instruct --set all --repeat 3 --out artifacts/phase2-eval-4b
# 실제 모델 업무 루프 (합성 영상, 가상 감독/선수)
.venv/bin/python -m scripts.phase2_e2e --model qwen3:8b --out artifacts/phase2-e2e-8b
# 무료 원격 모델: docs/free-api-setup.md 순서대로 (키 → probe → 1건 → 전체)
.venv/bin/python -m scripts.phase2_provider_probe --provider groq
.venv/bin/python -m unittest discover -s tests
```

---

## Phase 1 (기록 보존)

**유료 API 결제 보류. 로컬 우선, 무료 API opt-in만.** [무료 모델 전략](docs/free-model-strategy.md) · [Phase 1 계획](docs/phase1-plan.md) · [Phase 1 보고서](docs/phase1-report.md) · [Workflow ADR](docs/adr/0002-phase1-workflow.md) · [Phase 0 보고서](docs/phase0-report.md).

## Phase 1 로컬 앱

검증한 환경: macOS ARM64 / Python 3.14.6. 프로젝트 내 가상환경과 모델 디렉터리를 사용한다.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip check
```

[오프라인 OCR 설정](docs/evaluation/phase1-video/README.md)의 공식 Tesseract 영문 가중치(SHA256 검증)를 `.models/tesseract`에 준비. Ollama 모델 파일도 프로젝트 안에만 보관한다. 아래 명령은 로컬 가중치를 내려받으며 API 결제 없이 실행한다.

```sh
# Terminal 1 — 별도 loopback model server
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS="$PWD/.models" ollama serve
# Terminal 2 — 모델 다운로드 및 앱 시작
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen3:4b-instruct  # 벤치마크 후보; 서비스 채택 확정 아님
.venv/bin/python -m crewus.server --demo --mode local --model qwen3:4b-instruct
```

브라우저에서 http://127.0.0.1:8787 접속. 감독 데모 → 선택적 1회 검토 의도 입력 → 통제 영상 재생 및 Agent 판단 → 검토 및 승인 → 수정/승인 → 별도 전달 → 로그아웃 및 선수 데모 → 수신/응답 → 감독 후속 관찰. 검증에 실패한 모델은 초안을 만들지 않으며 사유/도구 결과를 기록한다. 데모 로그인은 명시적 `--demo`로만, loopback 한정. 실제 인증 서비스, 외부 메시징 및 실제 선수 데이터 운영 아님. PWA shell만 캐시하고 API/영상 캐시 금지.

- 역할별 수신함, 기존 이슈, 승인·거절, 승인 버전/hash, 중복 전달 차단, 후속 관찰 및 감독 명시 선호를 SQLite에 보존.
- 서버 재시작으로 DB 유지. `--db artifacts/phase1.sqlite` 및 `--work-dir artifacts/phase1-work`가 기본값. 두 위치를 함께 보존해야 근거 클립이 유지됨.
- 영상의 `replay/synthetic/controlled_video` 표시는 실제 경기 인식을 뜻하지 않음. 카메라 권한 미해결. 사용자 권리 확인 후 [영상 CLI](docs/evaluation/phase1-video/README.md).
- `--pipeline` CLI는 생성된 실제 OCR 파이프라인+동일 경로의 clip을 DB에 ingest한다: `.venv/bin/python -m scripts.phase1_run --pipeline artifacts/run-phase1-video-final/pipeline.json --mode local`.

### 무료 모델 평가 및 교체

```sh
.venv/bin/python -m scripts.phase1_eval --mode local --model qwen3:4b-instruct --set all --out artifacts/phase1-qwen3-repro
.venv/bin/python -m unittest discover -s tests -v
node --check crewus/web/app.js
```

HTTP 통합 테스트는 localhost bind 권한 필요. 실제 모델의 별도 수직슬라이스 테스트는 `.venv/bin/python -m scripts.phase1_e2e --model qwen3:4b-instruct --out artifacts/phase1-e2e-repro`. `--prompt-version`으로 저장된 판단 계약 버전을 선택할 수 있다. 이는 모델을 모킹하지 않으며, 합성 계정의 명시적인 감독 검토를 테스트 동작으로 실행한다.

**실제 검토 workflow의 제한적 재현:** `qwen3:8b`는 엄격 모델 게이트는 미달했지만 실제 객관적 점수 trend 업무의 유효 초안을 생성하였다. `--prompt-version phase1-review-v3 --repair` 선택은 별도 평가 옵션(무효 결과에 실제 모델 한 번만 수정)이다. 모델 gate 통과를 의미하지 않는다. [초기 실행 및 감독 수정 후 전달 실제 기록](docs/evaluation/phase1-integration/actual-e2e-8b-objective-reviewed.json) 참고. 새로운 실제 실험을 재현하려면 `--initial-focus 'score trend review' --next-focus 'score gap review'`를 E2E 명령에 추가; 실제 출력이 유효 초안이지만 strict literal 테스트가 실패한 경우 원본 결과를 보존한 채 명시적 가상 감독 검토로 `--resume-review` 추가하여 실제 DB 초안을 수정·승인할 수 있다. 검증 실패를 모델 pass로 바꾸지 않는다.

동일 provider interface에서 `--mode gemini` 또는 `--mode groq`로 교체 가능. 사용자 선택은 현재 **로컬 우선**. Free 프로젝트/조직이 실제로 결제 미연결인지 확인한 후에만 `.env.example` 참고하여 `.env`에 키/모델과 `CREWUS_FREE_PROVIDER_CONFIRMED`를 설정; 키는 채팅·Git·프런트에 제공 금지. `local / gemini / groq` 외의 legacy paid cloud 경로 차단, 한도 초과/실패 시 paid/remote 자동 failover 금지. Free 티어에도 실제 선수 데이터 전송 금지.

`.env` 파일을 shell-source하지 않는다. 서버는 승인된 변수만 안전하게 읽는다. CLI benchmark는 키 없는 로컬 실행이 기본이며 원격 실행 전 쉘 환경에 직접 설정이 필요하다. 외부 LangSmith tracing 비활성화. 실제 실행 결과 파일은 `docs/evaluation/phase1-*`, 원시 재생 파일은 로컬 `artifacts/`.

---

## Phase 0 원본 재현 (기존 기록 보존)


CREW + US. 팀과 함께 일하고 성장하는 AI 전문 스태프. 제품명만 확정, 디자인 미정.

기획 원본은 변경하지 않았다. [제품 기준](AI_Staff_Product_Brief_v1.md) · [개발 기준](AI_Staff_Development_Agent_Phase0.md) · [Phase 0 보고](docs/phase0-report.md) · [ADR](docs/adr/0001-phase0-contract.md).

## Run (macOS ARM64/Python 3.14.6에서 검증)
```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip check
.venv/bin/python -m crewus.vision
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m crewus.agent --mode scripted --out artifacts/run-scripted
```
실제 모델 판정 실패 및 카메라 권한 차단은 [보고서](docs/phase0-report.md)에 남겼다. 위 영상 명령은 자체 제작 synthetic MP4를 프레임별로 실제 디코딩/인식한다. `fixtures/generated/labels.json`, `artifacts/run-video/{pipeline,evaluation}.json`, `clips/*.mp4`를 생성한다. Scripted는 SDK 도구 연결만 확인하며 모델 판단 정확도가 아니다.

### 권한 있는 영상 replay와 직접 촬영
현재 인식기는 640×360 고정 점수판 ROI, 흑백 두 자리 Hershey 숫자에만 유효하다. 외부 실제 영상 정확도 미검증. 점수판 위치 및 글꼴과 데이터 권한이 확인된 경우에만:
```sh
.venv/bin/python -m crewus.vision --replay /path/to/authorized.mp4 --content-kind consented --consent --out artifacts/run-consented
# 사용자 승인 및 피사체/촬영 범위 확인 후에만 실행
.venv/bin/python scripts/probe_camera.py --consent
.venv/bin/python -m crewus.vision --camera 0 --consent --out artifacts/run-camera
```
카메라 권한 거부 시 앱/터미널의 macOS 설정에서 사용자가 직접 허용해야 한다. 권한 우회 없음. 카메라 probe는 영상 저장/전송 없이 프레임 수만 확인한다. 카메라 라이브 처리 및 캡처 장비 성능은 검증되지 않았다.

### 실제 모델 검증 (선택)
로컬 Qwen 모델은 Apache-2.0, 모델 파일은 프로젝트 내 `.models/`에 저장되고 Git 제외(약 986MB). 서버는 loopback에만 노출한다. 기존 시스템 Ollama에 영향 없음.
```sh
# terminal 1
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS="$PWD/.models" ollama serve
# terminal 2
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen2.5:1.5b
.venv/bin/python -m crewus.agent --mode local --out artifacts/run-local
.venv/bin/python -m crewus.agent --mode local --compact --out artifacts/run-local-compact-v2
```
Phase 1의 사용자 결정에 따라 이 과거 Cloud(OpenAI) 경로는 현재 실행하지 않는다. Phase 0 원본 재현 설명에서 Cloud는 선택이었다. API 키/모델은 `.env.example`을 참고하여 로컬 셸 환경에만 설정한다. `.env`는 자동 로딩하지 않으며 키를 문서·프런트·로그에 기록하지 않는다. 키 입력은 예를 들어 zsh에서 공백 없이 `read -s 'OPENAI_API_KEY?API key: '` (화면에 표시되지 않음), `export OPENAI_API_KEY`, `export CREWUS_MODEL='사용 권한이 있는 tool-calling 모델 ID'`. `python -m crewus.agent --mode cloud --out artifacts/run-cloud`는 미설정 시 exit 2 및 blocked 기록. 검증 입력은 합성만.

## 결과 위치
- `artifacts/run-video`: 이벤트/분석/근거 ID/클립/정답 비교
- `artifacts/run-scripted`: SDK 연결 smoke 7 cases
- `artifacts/run-local`: 실제 로컬 모델 실행별 tool trace와 판정
- `artifacts/run-cloud/blocked.json`: API 키 누락
- `artifacts/tests.log`, `artifacts/camera-probe.json`: 테스트와 카메라 접근 기록
- `docs/evaluation/`: 공유 가능한 측정 기록(합성 데이터)

Phase 0에서는 네트워크 서비스, 완성 UI, 실제 선수 계정, 경기 인식 일반화, 실서비스 모델 또는 공공 연동을 만들지 않는다.
