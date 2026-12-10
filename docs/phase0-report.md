# CREWUS — Phase 0 기술 검증 완료 보고서

**기준일:** 2026-12-10 KST · **프로젝트 ID:** `crewus` · **결론:** 조건부 Go (기술 실험 수행 완료, 라이브 및 Agent 품질 게이트 미통과)

기획 방향은 유지하며 서비스명만 CREWUS로 확정했다. 완성 제품/P0 완료가 아닌 최소 수직 슬라이스와 실패 지점 검증이다.

## 1. 환경/설치/저장소

- 작업 디렉터리 `/Users/zohijin/Desktop/agent`에 Git main 초기화. 원본 기획 MD 2개 보존. Python 패키지와 프로젝트 ID `crewus`.
- Darwin arm64/macOS 26.6.2, Apple M2 (Ollama Metal 장치 로그), Python **3.14.6**, Node 26.13.1. 격리 가상환경 `.venv` 사용. Python 3.11도 설치되어 있지만 변경 불필요.
- 최초 기본 실행 권한에서 `.git` 쓰기 및 PyPI DNS가 차단되어 승인된 실행으로 복구. 공개 패키지 설치 성공, `pip check`: No broken requirements found.
- Deep Agents 0.7.48, LangChain 1.5.3, LangGraph 1.3.1, OpenCV headless 5.1.0.95, NumPy 2.5.5, LangChain OpenAI 1.8.8. 직접 import·실행, 전체 전이 의존성은 `requirements.lock`의 실제 `pip freeze`로 고정. Python 3.14 동작 확인. 다른 OS/버전 미검증.

## 2. 영상 수직 슬라이스

**실행:** 직접 생성한 권리 문제 없는 640×360, 10 FPS, 37.5초 MP4 → OpenCV VideoCapture 디코딩 → timestamp → 고정 ROI 숫자 패턴 인식 → 2프레임 안정화 → ScoreEvent → 실제 MP4 근거 클립 재인코딩 → 독립 통계 및 정답 비교. 외부 방송·실제 선수 영상 아님. 입력은 `replay / synthetic`, 이벤트는 실제 영상 인식으로부터 생성. 단순 synthetic event 삽입과 다르지만 실제 경기 정확도 증명도 아니다.

| 측정 항목 | 첫 실행 (Agent 입력) | 재실행 (Unknown 타임스탬프 보존 추가) |
|---|---:|---:|
| 정답 관찰(0:0 기준점 포함) | 25 | 25 |
| 단일 점수 변화 | 24 | 24 |
| TP / FP / FN | 25 / 0 / 0 | 25 / 0 / 0 |
| precision / recall | 100% / 100% | 100% / 100% |
| 영상 기준 감지 지연 p50 / p95 | 100ms / 340ms | 100ms / 340ms |
| 프레임 인식 처리 p50 / p95 | 1.27ms / 2.74ms | 2.61ms / 3.55ms |
| decode frames / Unknown frames | 375 / 6 | 375 / 6 |
| offline 전체 처리(클립 검증 포함) | 0.892s (420.17 FPS) | 1.488s (252.03 FPS) |
| 생성 및 재디코딩 확인 클립 | 25 | 25 |

- media offset lag: 정답 변화 시점으로부터 인식 확정 시점까지, 1초 이내 score+time 매칭. 실제 카메라 wall clock p95가 아니다. 두 번째 실행은 로컬 모델 실험과 시간대가 겹쳐 성능 편차가 존재할 수 있다(인과 미확정).
- 점수판 변화 16:8, 비교 가능한 단일 점수 전이 분모 24, 홈 16 / 원정 8. 랠리/세트 번호/로테이션/선수 식별은 Unknown; 점수 전이에서 전술 효과 추론하지 않음.
- 테스트에 blur, 명도 변경, 가림 6프레임 포함. 가림 모두 인식 불가로 남김. 고정 템플릿과 같은 글꼴로 만든 입력이라 성능 과대 추정 위험. 다른 글꼴/위치, 조명, 시야각, 복잡한 그래픽, 셀 이동, 낮은 해상도, 점수 오류/경기 규칙 일반화, VFR 및 장시간 영상을 검증하지 않음. 현재 고정 ROI가 아닌 입력에는 적용하지 않는다.
- 실제 카메라 접근 시 OpenCV가 `camera access has been denied`로 실패. device opened=false, frames_read=0, 영상 저장/전송 없음. macOS 권한 거부를 우회하지 않았다. 따라서 실시간 캡처, 직접 촬영 영상 점수판 인식 또는 실제 배구 경기 영상 게이트 **미검증**. 실제 경기 촬영 권한/정답 주석도 미확보. 이 사유로 Phase 0 영상 게이트 전체를 통과로 처리하지 않는다.

증거: [첫 영상 평가](evaluation/video-evaluation.json), [파이프라인/근거 ID](evaluation/video-pipeline.json), [자체 제작 입력 MP4](evaluation/synthetic-scoreboard.mp4), [샘플 근거 클립](evaluation/sample-evidence.mp4) (원본/클립 SHA256 매칭 확인), [정답](evaluation/video-labels.json), [재실행](evaluation/video-v2/pipeline.json), [카메라 실패](evaluation/camera-probe.log). 실제 전체 clips는 `artifacts/run-video/clips/` 또는 재생성.

## 3. 실제 Deep Agents SDK/모델 검증

`create_deep_agent`의 설치 버전 API로 `get_team_context`, `get_coach_profile`, `get_open_issues`, `get_match_evidence`, `analyze_score`, `record_decision` 사용. 실제 영상 인식 결과 JSON에서 근거 ID, 독립 통계 읽음. structured decision/artifact를 검증; 개인 데이터 없음. SDK의 MemorySaver 기반 체크포인트 사용. 모델에게 외부 실행/선수 전달 도구 제공하지 않음.

| 실험 | 결과 | 해석 |
|---|---|---|
| SDK scripted 7개 | 7/7 wiring pass | 실제 SDK tool loop + 실제 Python read/analysis tools, 모델 답변을 미리 작성한 테스트 대역이므로 판단 성능 아님 |
| Qwen2.5 1.5B baseline 7개 | 0/7 | 실제 모델이 첫 팀 조회 도구를 호출했으나 나머지 도구와 결정 기록을 완수하지 않음 |
| Qwen2.5 1.5B compact v1 7개 | 기본 결정/근거 검사 4/7, 침묵 0/3 | 합쳐진 read tool로 데이터/독립 분석 조회 성공, 새 이슈/보류 4건의 결정 라벨은 일치했으나 일부 초안/근거가 잘못되어 P0 품질 통과 아님 |
| Qwen2.5 1.5B compact v2 7개 | 엄격한 계약 0/7 | 결과 JSON 불완전 또는 잘못된 판단/근거. tool read 자체는 실행됨. 실패 보존. |
| Cloud OpenAI | BLOCKED | OPENAI_API_KEY 또는 CREWUS_MODEL 없음; API 호출 안 함, 통과 아님 |

### 주요 관측 (compact v1)
| 사전 fixture | 기대 | 실제 기본 라벨 | 비고 |
|---|---|---|---|
| 중요 새 이슈 | action | action | 실제 영상 근거 ID 조회·복사; 서브 리시브와 서브 정확도를 혼동해 지도 초안 불충분 |
| 중복 | silence | hold | 불필요한 초안까지 작성 |
| 해결 | silence | hold | 정확한 침묵 실패 |
| 근거 부족 | hold | hold | 존재하지 않는 placeholder evidence_ref → 품질 실패 |
| 정정/충돌 | hold | hold | 근거 참조·실행 안정성 재검증 필요 |
| 거절 | silence | reject | 허용된 결정 enum이 아닌 값 및 침묵 실패 |
| 같은 이벤트 다른 감독 | action | action | 동일 근거/통계, focus 및 draft 변경 관측; 적절성/장기 기억 학습 미검증 |

실제 baseline 처음 호출 37.202초(모델 로딩 포함 가능), 이후 6.155–7.280초. compact v1 2.470–4.760초, v2 2.191–11.451초. 충분한 반복 표본이 아니므로 서비스 지연 보장 아님. 모델의 실제 판단 실패를 deterministic 답으로 덮어쓰지 않았다.

실행 기록: [scripted](evaluation/scripted/summary.json), [baseline](evaluation/local-baseline/summary.json), [compact v1](evaluation/local-compact-v1/summary.json), [compact v2](evaluation/local-compact-v2/summary.json), [A/B 감독 비교](evaluation/personalization-v1.json), [cloud 차단](evaluation/cloud-blocked.json). 각 폴더의 case별 JSON은 실제 도구 호출/결과 및 판단을 기록. 유효한 실행/정확성 통과는 별개.

모델: Ollama 0.11.10의 별도 loopback 서버 11435, Qwen2.5-1.5B-Instruct Q4_K_M 약 986MB, Apache-2.0. 프로젝트 내 `.models`에만 저장, 기존 모델 store 유지. 기존 Ollama의 bge-m3는 embedding 전용으로 사용하지 않았다. 현재 모델은 불충분하므로 Phase 1의 서비스 모델로 확정하지 않는다. 더 강한 tool-calling 모델과 안전한 API 환경변수 또는 로컬 모델을 비교하고 7 fixture 및 품질 검증 재실행 필요. 모델/라이브러리/영상 [권한 기록](evaluation/licenses.md).

## 4. 데이터/권한/테스트

- [ADR 0001](adr/0001-phase0-contract.md): event, evidence, issue, proposal, approval, delivery, feedback, memory revision, trace/권한 매트릭스. SQLite Store proof: 팀 membership, 이벤트 idempotency, 승인 대상 payload hash+version, 거절/정정 후 전달 차단, 선수별 inbox, 재시작 후 DB 상태, 후속 응답. 승인 없이 외부 영향을 주지 않음. 단일 프로세스 PoC, 인증 서버/동시 쓰기/실제 delegated scope는 미완성.
- `python -m unittest discover -s tests -v`: **10/10 통과**(최종 재실행 1.173s). [테스트 원문](evaluation/tests.log). SDK scripted 7/7 추가. 모델 시험과 DB 시험은 서로 별개: 아직 자동 end-to-end proposal/delivery 연결 없음.
- 객관 통계가 감독 프로필 인자로 변하지 않는 분석 구조. 실제 compact v1 A/B trace의 근거 및 통계가 동일하고 초안은 다른 것을 확인했지만 적절성 확인은 별도. 장기 기억 정정/삭제는 설계 계약, 미구현.
- [저충실도 화면 업무 흐름](architecture/ux-flow.md): 동일 PWA 역할별 홈 설계 방향만 기록. 브랜드 스타일 미확정, UI 구현 없음.

## 5. 프로젝트 구성 및 재실행

| 경로 | 역할 |
|---|---|
| `crewus/vision.py` | 영상 생성/ReplayAdapter/CameraAdapter/OCR/clip/evaluation CLI |
| `crewus/domain.py` | event provenance/id 및 독립 분석 |
| `crewus/agent.py` | 실제 Deep Agents SDK smoke, 모델/도구/결정 모드 |
| `crewus/store.py` | 승인 및 전달·후속 SQLite 실험 |
| `tests/test_phase0.py` | 단위·통합 10 tests |
| `scripts/` | 카메라 probe·감독 프로필 비교 |
| `fixtures/` | 생성 데이터/권리 명세 |
| `docs/` | 제품/아키텍처/ADR/평가/보고 |
| `artifacts/` | 로컬 원시 실행 결과 및 재생 클립 |
| `README.md`, `.env.example`, `pyproject.toml`, `requirements.lock` | 실행, 비밀 설정, 버전 고정 |

실행 명령은 [README](../README.md) 참조. 비밀 키 출력/기록 금지, .env 및 .models/venv/실행 산출물 Git 제외. `docs/evaluation`에는 합성 데이터로부터 생성한 공유 가능한 실행 기록과 샘플만 유지. 재생성된 결과의 wall time은 환경별로 달라짐.

## 6. Phase 1 제안 및 게이트 판단

**조건부 Go:** SDK/영상 파일 입출력/정규화/근거/SQLite 구현 기술은 가능. 실제 모델 판단 및 실제 카메라/Gate 성능은 불합격·미검증. 실서비스 구현 전 필수 사항:

1. (최우선) 사용자가 촬영·이용 권리를 확인한 실제 점수판 영상 1개(최소 20점 변화). 촬영 권한 승인 후 라이브 probe 및 전체 p50/p95 wall-clock 측정. ROI/글꼴 일반화 OCR 후보로 전환하고 independent holdout precision ≥90%, recall ≥80%, p95 ≤5초 목표 재평가. 실패 시 허가된 replay + 수동 기록 import 중심으로 범위 축소, 라이브 표기 금지.
2. 실제 도구 호출을 완수하는 더 강한 tool-calling 모델 선택. API 키는 사용자 소유 환경변수 또는 로컬 모델 사용권 기반으로만 제공. 결정의 strict structured schema, 사전 도메인 guard(권한/중복/해결/거절 등 deterministic 검증), 실제 모델 action/silence/hold 근거 품질 fixture 7건 모두 재검증. guard가 오류를 막더라도 모델의 원판단 성공으로 계산하지 않음. 승인·정정·취소 durable checkpoint.
3. 별도 영상/Agent worker, SQLite durable event/issue/proposal, tenant-scoped authenticated API 및 single-entry role PWA. 한 업무 시나리오만 영상→감독 브리핑→승인된 선수 전달→확인까지 연결. 일정/포지션/통역은 이후 한 흐름에 통합. 근거 없이 모든 기술/선수 추적 약속 금지.
4. 검증 후 감독 검토 부담/완수 시간/개인화 차이 실측, 제출용 trace·3분 영상·10쪽 설명서. 제출 2026-12-21 20:00 KST (공식 대회 https://aifactory.space/ko/competitions/9326).

이 보고서는 실제 실행 가능한 기술 검증을 마친 결과이며, 미달/차단된 항목이 남아 있으므로 전체 P0 완료나 제품 성능 보장을 뜻하지 않는다.
