# CREWUS — Phase 1 실행 및 검증 보고서
기준일 2026-12-10 KST / 프로젝트 `crewus`.

사용자 결정: Phase 0 조건부 Go 수용, CREWUS 본질 유지, **유료 API 결제 보류·로컬 우선**. P1 직무 기능 확장은 P0 품질 게이트 이전에는 진행하지 않는다. 이전 Phase 0 코드와 실행 결과는 초기 커밋 `d32be20`에 보존했다.

## 1. 구현 범위와 아키텍처
- 관찰: `vision_phase1.py`는 동일 Replay/Camera adapter와 ScoreEvent 계약, 수동 ROI, 실제 오프라인 Tesseract 숫자 OCR, 안정화/Unknown, 근거 MP4 클립과 해시. Phase 0 템플릿 인식 모듈도 보존.
- 판단: `decision.py`는 실제 Deep Agents SDK scoped read tool, ToolStrategy 구조화 결과, 실제 조회 후 provider-native schema retry(원판단/실패 별도 기록). 동일 provider interface의 local/Gemini/Groq, paid mode 차단, 자동 provider fallback 없음.
- 업무: durable SQLite `workflow.py`. team/actor/role을 서버 세션에서 결정, 증거 해시·독립 통계·scope/context hash 검사, 이벤트/이슈 중복 차단. Agent는 내부 초안까지만. 감독이 version+payload hash 승인한 동일 업무만 선수 수신함에 전달, 반복 전달 차단, 거절 및 정정 후 오래된 승인 무효. 서버 재시작 상태 보존.
- 개인화: 인증된 감독의 선택적 1회 복기/추가 근거 수집 요청은 관찰별 typed intent로 별도 저장하여 임의 메모나 지속 선호와 분리하고 모델의 판단 결과를 강제하지 않는다. 감독의 focus/tactical philosophy/priority metrics/feedback style/intervention preference. 버전 있는 explicit profile 및 수정 이력, 일회성 수정과 지속 선호 구분. 감독이 수정/삭제 가능; 추론 선호 자동 저장 없음.
- 로컬 앱: `server.py`와 `crewus/web/`. 단일 반응형 PWA shell, 역할별 컨트롤타워/선수 수신함, 관찰 및 근거, 검토/수정/승인/거절/전달, 후속 관찰 및 개인화. 라이트/다크 semantic token, 브랜드 색/로고 미확정. 실서비스 로그인 구현 아님, 명시적 localhost demo 계정만. 외부 메시지 발송 없음. Shell만 service-worker 캐시.
- 데이터 경계: 로컬 샘플 이외 사용자 실제 자료를 웹에 게시하거나 무료 API로 전송하지 않는다. 합성 렌더의 실제 프레임 OCR 및 합성 모델 fixture는 서로 다른 provenance이고, 둘 다 실제 경기 관찰을 주장하지 않는다. 선수에게는 승인된 recipient-specific clip만 제공.

실행 흐름:
```
실제 frame decode -> OCR -> ScoreEvent/Evidence -> independent analytics
  -> context (issue + coach/version + evidence/analytics) -> Deep Agents read tool + decision
  -> strict schema + refs/stats/integrity guard -> DB draft OR silence/hold OR invalid attempt
  -> 감독 수정/승인 exact hash/version -> 전달 -> 선수 확인 -> 후속 관찰 -> 결과/기억
```

세부 계약: [ADR 0002](adr/0002-phase1-workflow.md). 실행: [README](../README.md). 실제 모델 판단 실패를 hardcoded action으로 대체하지 않는다.

## 2. 무료 환경과 모델 정책
MacBook Air Apple M2(8코어), 통합 메모리 16GB, macOS arm64 26.6.2. 사용자 선택은 로컬 우선. Python 3.14.6, 기존 Deep Agents 0.7.48, LangChain 1.5.3, OpenCV 5.1.0.95; 새 `tesserocr==2.13.0` 및 공식 Apache-2.0 tessdata_fast eng 모델. `requirements.lock` 갱신, pip check 성공. 모델/키/DB/실행 파일은 Git 제외.

해커톤 공식 공고, Luma, 공지, 공개 FAQ에서 참가자 전용 모델 크레딧 배정 확인되지 않았다. LangSmith 무료 포함량은 모델 API 크레딧이 아니며 이후 과금 가능. Groq/Gemini Free 후보의 공식 이용조건 및 데이터 정책, 로컬 4B/8B/14B 평가 적합성은 [무료 모델 전략](free-model-strategy.md). 외부 키와 결제 미연결 확인 없으므로 remote blocked; 사용자 승인 없이 유료 결제나 자동 전환하지 않았다.

## 3. 영상 실측

| 구분 | 보정 영상 | 독립 렌더 holdout |
|---|---:|---:|
| 정답 라벨 | 7 | 25 |
| TP/FP/FN | 7/0/0 | 20/0/5 |
| 정밀도 | 100% | 100% |
| 재현율 | 100% | 80% |
| media 감지 지연 p50/p95 | 200/200ms | 200/600ms |
| 실제 디코딩 프레임 | 126 | 450 |
| Unknown 샘플 | 0 | 51 |
| 클립 생성/재디코딩/해시 검증 | 7 | 20 |

별도 글꼴 및 변형 피사체가 포함된 렌더 holdout이므로 Phase0 동일 글꼴 템플릿 검증보다 일반화에 가까우나 실제 경기 카메라 검증은 아님. holdout OCR 처리 p50/p95 3.40/4.80ms, 재실행 시 10.04/44.57ms로 시스템 부하 영향. media delay는 영상 offset 값으로 live 시간 측정과 구분. 5건 미검출과 51개 Unknown 보존. 실제 영상 및 독립 라벨, 사용자 카메라 권한 미확보로 live/consented performance **미검증**. macOS AVFoundation auth 상태 denied 재확인, 촬영 없음/권한 우회 없음. 사용자가 시스템 설정 → 개인정보 보호 및 보안 → 카메라의 호스트 앱 허용 후 재시작하거나, 권리가 확인된 실제 영상 및 라벨로 평가 가능.

[Phase 1 영상 상세 보고서 및 실행 데이터](evaluation/phase1-video/README.md), [holdout 실측](evaluation/phase1-video/holdout/evaluation.json), [원본 MP4](evaluation/phase1-video/holdout/holdout.mp4), [카메라 권한](evaluation/phase1-video/camera-authorization.json). 오프라인 OCR 기술 목표(통제 영상) 충족, 실제 경기 게이트 보류. 별도 업무용 통제 점수 run 영상에서 25개 라벨 중 TP23/FP0/FN2(100%/92%), 200/200ms media delay, 마지막 원정 4개 연속 관찰 전이를 계산(생성 정답은 6개 연속이지만 누락으로 4개만 확인됨). 독립 holdout과 구분하며 모델에게 정답 라벨을 전달하지 않는다. [업무용 실제 처리 기록](evaluation/phase1-integration/score-run/evaluation.json).

## 4. 개발 테스트
`python -m unittest discover -s tests -v` 최종 70/70 통과(로컬 모델 서버 종료 후 12.742s): Phase 0 10, workflow 13, 객관적 전이 계산 1, 실제/가드 OCR 7, model integrity/wiring 37, HTTP 2. 동시 다운로드/추론 부하하의 이전 61건 실행은 HTTP 30초 timeout으로 1건 오류를 기록([원문](evaluation/phase1-integration/load-timeout-tests.log)); 테스트 client timeout을 120초로 설정하고 최종 비동시 실행에서 재검증했다. 테스트 대역을 사용하는 실제 SDK 연결/HTTP test는 모델 판단 성공이 아니다. 역할/team isolation, 무승인 전달 차단, 정확한 버전, 정정, 승인 거절, 효과 멱등성, 동일 이벤트 재처리 및 재시작, profile revision 테스트 포함. [원문](evaluation/phase1-integration/tests.log). 브라우저 앱의 실제 시각 확인 시도는 browser access host unavailable로 차단; HTTP API 테스트와 JS syntax 검사는 실행했다.

## 5. 실제 모델 평가
동일 Phase 0 7개 fixture와 독립 holdout 4개를 유지했다. 모델 결과 형식, 실제 read tool, raw 판단 라벨, 근거·통계·초안 검증을 별도로 채점했다. 제안의 전술적 효과/기술 수행 단정은 허용하지 않았다. 무효 출력은 시스템이 차단하되 모델 성공으로 계산하지 않는다.

| 모델 / Prompt | 실제 read | 구조화 | 검증 유효 | acceptance | holdout | 소요 median |
|---|---:|---:|---:|---:|---:|---:|
| Qwen2.5 1.5B v1 | 11/11 | 11/11 | 0/11 | 0/7 | 0/4 | 10.038s |
| Qwen3 4B Thinking v1 | 0/2 | 0/2 | 0/2 | 0/2 실행, 5 미실행 | 미실행 | 96.947s |
| Qwen3 4B Instruct v1 | 11/11 | 11/11 | 10/11 | 5/7 | 2/4 | 17.153s |
| Qwen3 4B Instruct v2 | 11/11 | 11/11 | 10/11 | 5/7 | 2/4 (재사용 회귀) | 33.527s |
| Qwen3 4B Instruct v2 fresh | 3/3 | 3/3 | 2/3 | 해당 없음 | 2/3 신규 | 29.943s |
| Qwen3 8B v3 | 11/11 | 11/11 | 6/11 | 3/7 | 3/4 (회귀) | 21.903s |
| Qwen3 8B v3 + 한 번 실제 repair | 11/11 | 11/11 | 9/11 | 4/7 | 4/4 (회귀) | 34.441s |
| Gemini/Groq Free | 미실행 | 미실행 | 미실행 | BLOCKED | BLOCKED | 미측정 |

- Qwen3 4B Thinking 실제 variant Qwen3 4B Thinking 2507 (Q4_K_M), 첫 121.477s timeout, 두번째 72.417s structured output validation 실패. 9건 추가 미실행을 통과나 0점 실측으로 계산하지 않음.
- Qwen3 4B Instruct 2507 Q4_K_M는 실제 read와 구조화 출력 성능이 가장 뚜렷하게 개선되었으나 v1/v2 새 이슈와 다른 감독 action을 hold하여 판단 게이트 미달. v2 새로운 객관 점수 리뷰에서 action을 생성했으나 숫자·근거 표현 및 빈약한 초안으로 무효. 7/7을 달성하지 않았다. v1 input/output 25,368/2,317 tokens(11건); Qwen2.5 v1 30,527/2,294. 실제 유료 API 비용 $0. 다운로드/동시 OCR 등 시스템 부하가 달라 latency는 절대 성능 보장 아님.
- Qwen3 8B Q4_K_M은 Mac M2에서 실제 실행(100% Metal GPU offload, 가중치 매핑 약 4978MiB, KV 576MiB, compute 305MiB); 11건 전체 read/structured 성공, 하지만 이미 해결·근거 부족/상충 사례에 action을 제출하고 존재하지 않는 근거·검증되지 않은 숫자와 기술 주장 등으로 차단된 사례 발생. 4B Instruct보다 action 의지는 높으나 판단/근거 신뢰성은 낮아 서비스 후보 확정 불가. [8B 결과](evaluation/phase1-model/qwen3-8b-v3/summary.json).
- v3는 디렉터 요청 및 검토용 과제가 실제 기술 주장과 다르다는 도메인 의미를 더 짧게 설명한다. typed director intent를 scope에 제공하되 원래 7 fixture의 입력은 바꾸지 않는다. Prompt v1/v2/v3 원문을 별도 저장. 무효 구조화 결과에만 실제 모델의 1회 검증 오류 수정(repair, local-only)을 선택적으로 적용, 통과한 판단이 기대라벨과 다른 경우는 재시도하지 않는다. 모델 최초 raw/error와 수정 raw/error를 보존; 기존 guard 완화 없이 score-only 기술 관찰 주장 검사를 강화했다. [8B repair 결과](evaluation/phase1-model/qwen3-8b-v3-repair/summary.json): 6건 실제 수정 시도 중 4건 integrity 유효 회복, acceptance 4/7, 재사용 holdout 4/4. 새/다른 감독 두 action 무효, 해결은 valid hold라 오판. 7/7 미달.
- [Qwen2.5 동일 정책](evaluation/phase1-model/qwen25-1.5b-equal-policy/summary.json), [Thinking 부분 실행](evaluation/phase1-model/qwen3-4b/summary.json), [Instruct v1](evaluation/phase1-model/qwen3-4b-instruct/summary.json), [v2](evaluation/phase1-model/qwen3-4b-instruct-v2/summary.json), [v2 fresh](evaluation/phase1-model/qwen3-4b-instruct-v2-fresh/summary.json). 각 case JSON에 구조화 raw 답, tool trace 및 품질 오류 포함.
- [Gemini 차단](evaluation/phase1-model/gemini-free-policy-blocked/summary.json), [Groq 차단](evaluation/phase1-model/groq-free-policy-blocked/summary.json), [기존 paid cloud 차단](evaluation/phase1-model/cloud-free-policy-blocked/summary.json): 사용자 로컬 우선 선택, 원격 무료 계정/키 미확인, 0 calls, 비용 $0. 원격 quota/429 감지 시 native retry 및 추가 benchmark 요청을 중단하고 실제 실행/미실행을 partial로 기록; Groq 기본 case 간 20초 간격(계정 한도 별 확인).

### 실제 통합 시도
- [Instruct v2 E2E](evaluation/phase1-integration/actual-e2e-instruct-v2.json): 실제 통제 holdout OCR→이벤트 조회→Deep Agents valid HOLD→SQLite hold 상태 저장. 의미 있는 새 기술 근거가 없다는 모델 이유. 초안/승인/전달 미실행. 모델이 낸 판단을 대체하지 않음.
- [Instruct v3 E2E](evaluation/phase1-integration/actual-e2e-instruct-v3-score-run.json): 실제 통제 score-run OCR→observed scoring run + 인증된 감독의 명시 요청→실제 Deep Agents 구조화 결과→unverified_numeric_claim으로 fail-closed, 초안·승인·전달 없음. 없는 근거 또는 비검증 숫자 차단이 정상 작동. 인위적인 승인 실행/시연으로 바꾸지 않음.
- [8B v3 실제 객관적 검토 초기 실행](evaluation/phase1-integration/actual-e2e-8b-objective-initial.json): 인증된 가상 감독의 명시 focus `score trend review`, 실제 OCR 연속 표시점수 변화 및 typed 요청을 기반으로 45.081s의 유효 action, 5개 검증된 clip 참조·7개 객관 통계 항목 참조, 실제 SQLite 초안 생성. 실제 모델 draft에 'score trend'가 있었으나 설정 문구 'score trend review'의 완전 일치가 없어 엄격 personalization 검사는 실패, 원본을 보존.
- [동일 실제 초안 감독 수정·승인 및 후속 실행](evaluation/phase1-integration/actual-e2e-8b-objective-reviewed.json): 합성 사용자 역할의 명시적인 **테스트 감독** 수정(정확한 focus와 score-only 한계 추가)→버전 2 승인→실제 SQLite 선수 수신함에 전달 1건→선수 응답→새 통제 후속 영상 연결→감독 insufficient_evidence 기록→DB 재열기 후 상태/수신 1건 유지. 승인 전 전달 차단, 반복 전달 요청은 duplicate, 다른 선수 수신 0건. 이 단계는 모델 결과를 모킹하거나 미리 준비된 자료를 보여준 것이 아니라 **실제 모델 초안**을 가상 인간 검토자가 수정한 실제 실행이다. 실제 선수/외부 메시지/경기 성과 주장 없음.
- 같은 감독이 수정에서 지속 focus `score gap review`로 명시 변경, 다음 독립 합성 소스(동일 score trajectory, 다른 비점수 영상 제목)를 다시 OCR하고 **동일 객관 통계** 확인(근거 ID/출처는 다름). 두 번째 실제 모델 호출 37.678s, 유효 action, 검토 draft는 score trend에서 score gap transitions로 변경. 구조화 coach_focus 및 profile_version=3 기록. 다만 정확 literal focus 일치 검사도 두 번째 draft에서 실패해 strict 개인화 점수 **미확인**; 텍스트 차이/새 선호 조회와 품질 합격은 구분. 다음 proposal은 승인/전달하지 않음.
- 첫/후속 실제 e2e event 및 전체 clip hash가 [score-run](evaluation/phase1-integration/score-run/pipeline.json) 및 [calibration](evaluation/phase1-video/calibration/pipeline.json)의 보존 자료와 동일함을 확인. [다음 프로필용 원본/파이프라인](evaluation/phase1-integration/e2e-next-profile/pipeline.json)에도 실제 evidence clips 보존. 위 objective workflow의 전달 부분 실현 가능성이 확인됐으나 자율적으로 새 과제를 발견하는 일반화된 모델 7/7 또는 기획의 전술 개인화 성공으로 확대 해석 금지.
- 별도로 승인→전달→확인→followup→개인화 상태는 HTTP/SQLite 통합 테스트에서 wiring-only 모델 대역과 실제 영상 처리로 검증(실제 모델 품질 시험과 구분).

## 6. 파일 및 재현
추가/변경:
- `crewus/decision.py`, `crewus/workflow.py`, `crewus/analytics_phase1.py`, `crewus/vision_phase1.py`, `crewus/server.py`, `crewus/web/{index.html,app.css,app.js,manifest.webmanifest,sw.js}`
- `scripts/phase1_eval.py`, `scripts/phase1_video.py`, `scripts/phase1_run.py`, `scripts/phase1_e2e.py`
- `tests/test_decision.py`, `tests/test_workflow.py`, `tests/test_vision_phase1.py`, `tests/test_server.py`
- `docs/adr/0002-phase1-workflow.md`, `docs/free-model-strategy.md`, Phase 1 평가·보고 및 README/.env.example/lock.

실행 명령은 [README](../README.md). 현 상태의 샘플은 합성 영상과 가상 팀/사용자만 포함. 외부 승인 효과 없음. 원본 실제 영상 권리 확보 시 그 자료는 Git에 포함하지 말고 사용자 승인 범위 내 로컬로만 처리.

## 7. 종합 판정·미해결 블로커·다음 단계
**조건부 개발 Go / P0 전체 통과 및 Phase 2 기능 확장 No-Go.**
- 완료: 실제 프레임 OCR, 공통 이벤트 계약, 객관적 통계, SQLite 근거·권한/승인·메모리·후속 상태, 로컬 역할 앱, free-only provider adapter, 기존 코드 회귀, 8B actual objective action + 감독 수정 승인 + 전달/후속 완료.
- 미달: 같은 7개 strict acceptance 7/7을 만족하는 로컬 모델 없음. 작은 모델은 중요 과제 hold, 8B는 더 적극적이지만 허위/무효 참조·기술 단정/숫자 등 guard 위반 및 resolved silence 오판. 한 번 실제 모델 repair로 일부 회복해도 4/7. 객관적 E2E에서 실제 개인화된 다음 action 차이는 관측되었으나 strict draft literal 검증 미달. 실제 라이브/허가 영상 인식 성능, 상용 사용자 인증·실운영·외부 전달은 미검증. 브라우저 시각 점검은 host unavailable.
- 다음 무료 모델 후보: 참가 크레딧 공식 확인 또는 사용자 Free-only Gemini/Groq 계정이 준비되면 동일 7+새 holdout 평가. 현재 원격 0회 호출이며 유료 API가 필요하다는 결론을 내리지 않았다. Gemini/Groq Free 결과 확인 전 유료 구매 제안/실행하지 않는다. 4B Instruct는 로컬 참고 후보일 뿐 자동업무 서비스 승인 모델이 아님. 8B는 제한된 객관 검토/인간 승인 실험 후보.
- 권한 요청: 카메라 macOS 개인정보 권한 및 실제 사용권 확인된 영상/최소 20개 독립 주석 필요. 원본 실제 영상은 합성 자료와 별도 표기/로컬 보관, 모델 공급자 전송 금지. 훈련/경기 기술 관찰을 점수 전이로 대체하지 않는다.
- 실제 API 비용 **$0**, 무료/유료 원격 API 모두 실제 호출 0건. 로컬 전력·네트워크/디스크 사용은 존재. 4개 로컬 모델 파일 및 Tesseract 가중치 `.models/` (약 10GiB) 보존, Git 제외. 프로젝트 전용 Ollama 서버 및 앱 서버 종료; 기존 시스템 Ollama 변경 없음.
- Git 구현 커밋 `25172ce`, 원본 Phase0 `d32be20`. 최종 실측/추가 검증 기록은 이후 로컬 커밋의 `git log -1` 확인. 제출 마감 2026-12-21 20:00 KST.

기획 의도는 변경하지 않는다. CREWUS 핵심은 감독의 철학·맥락을 이해한 전문 업무와 승인까지의 실질적 완결성이다. 7/7 및 실제 영상 게이트 전에는 모든 직무로 확장하거나 실제 경기력 개선을 주장하지 않는다.
