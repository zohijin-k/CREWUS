# ADR 0002 — Phase 1 내구성 있는 업무 계약

- 일자: 2026-12-10 KST
- 상태: 구현 및 wiring 검증 완료, 실제 모델 품질 및 실경기 영상 측정은 별도 게이트
- 원칙: Phase 0 구현/기록 및 ADR 0001 유지, 무료 우선·공급자 교체 가능한 실제 Deep Agents 사용. 결정론적 워크플로는 판단을 대신하지 않는다.
- 범위: `crewus/workflow.py`, `tests/test_workflow.py`; 서버는 loopback 데모에 한정한다.

## 데이터 및 권한

- `wf_*` SQLite 테이블을 새로 만들고 기존 Phase 0 테이블/파일을 수정하지 않는다. 외래 키, 복합 팀 소유 키, 쓰기 트랜잭션 `BEGIN IMMEDIATE` 및 WAL을 사용한다.
- 토큰(랜덤 32-byte URL-safe)은 서버 고정 membership을 조회한다. DB에는 SHA-256 hash 및 만료 정보만 기록한다. `demo_login(role)`은 신뢰된 loopback 데모 모드에서만 호출해야 하며 매번 새 8시간 세션을 발급한다. 로그아웃 시 `revoke`로 해당 세션 삭제. 이 데모에는 실제 인증 시스템이나 외부 사용자를 위한 회원가입이 없다.
- 감독/코치가 소속 팀 영상·이슈/초안 조회 및 초안 수정 가능 (세분화된 코치 위임은 향후). 감독만 승인·거절·취소·전달·프로필 변경·최종 후속 결과 기록 가능. 선수는 자신에게 전달 완료된 업무 및 그 승인된 근거만 읽고 응답할 수 있다. 클라이언트가 전달한 팀/actor/role을 권한 근거로 사용하지 않는다.
- 기존 `ScoreEvent`로 재구성하여 event identity와 팀 검증, 같은 batch 내 중복·혼합 출처·동일시점 모순 거부. `analyze`로 통계 재계산 (클라이언트 supplied analytics 불신). 랠리/선수/로테이션 등은 Unknown 유지.
- 근거 MP4의 상대 경로를 서버 지정 artifact 디렉토리에 제한한다. score timestamp가 근거 범위에 있는지, SHA256이 파일과 동일한지 확인하고 전달·열람 시 다시 검증한다. 근거 ID 없는/없어진/변조된 파일에 대한 업무 전달 불가.
- provenance: 원본 `source_kind`(camera/replay), `content_kind`(synthetic/consented), source 및 match ID, `input_kind`(controlled_video/consented_video), `is_real_match_verified=False`. 합성 점수 전이는 실제 디코딩에 기반하더라도 경기 인식 성능이 아니다. 합성 이벤트 fixture는 평가 모듈 내에 명시되며 이 DB의 영상 근거 역할을 하지 않는다. 입력에 권한이 있다는 사실과 경기 현장 정확도 검증은 별개다.

## Agent 연결

`context(token, issue_id)`는 최신 관찰·근거·독립 통계·명시 프로필·이슈 상태를 조회하고 `context_hash`를 계산한다. 서버는 이 context를 실제 Deep Agents `decide`에 전달한다. 에이전트에는 승인/전달/파일 변경 도구가 없다. 실제 모델 결과의 context hash와 scoped evidence/stat references, 서버 산출 통계값, SDK 조회 호출·응답 ID 및 scope를 확인한 뒤에만 업무를 내부에 기록한다. 일반 텍스트가 임의 통계/선수 정보를 만들어내지 않는지 추가 검증은 결정 모듈 담당이다.

`apply_decision`은 `model_status=valid` 및 빈 validation errors만 받아들인다. 판단의 적절성은 별도 acceptance 평가로 검증한다. 모델이 중요한 사건인지 판단하지 못했다고 해서 규칙이 대신 action을 생성하지 않는다. invalid/blocked 결과는 실패 기록으로 보존하고 이슈/승인/선수 inbox를 변경하지 않는다. 테스트에서만 명시적으로 `allow_test_decisions=True` 및 `wiring_only` 상태를 허용한다. 이 결과는 모델 품질 성공이 아니다. Trace에는 도구 이름/호출 ID와 제한된 결과(객관 통계, 근거, scope, 프로필 버전)만 저장하며 시스템 숨은 추론, 임의 모델 원문, 키, 개인 프로필 설명을 저장하지 않는다.

## 상태와 추적

| 단계 | Guard 및 결과 |
|---|---|
| 관찰 → issue | 최초 이벤트를 issue ID로 연결; 동일 이벤트 재입력 시 기존 issue 반환 |
| issue → action / silence / hold | 실제 모델 검증 결과를 1 observation 1 decision으로 기록; action만 draft; hold/silence는 전달 없음 |
| draft → 수정 | version↑, payload hash 변경, 구 승인 실행 차단; rejected/cancelled/delivered는 수정으로 재개 불가 |
| draft → approved/rejected/cancelled | 감독 인증과 현행 version/hash 필요 |
| approved → delivered | 최신 정확 승인·근거 유효성 재검사; 고유 키로 at-most-once 전달 |
| delivered → followup | 대상 선수만 응답; 동일 응답 중복 허용하되 추가 row 없음 |
| followup → followup_observed | 명시적인 새 관찰과 동일 issue 연결; 재입력은 중복 |
| followup_observed → resolved/ongoing/insufficient_evidence | 감독이 근거와 메모에 기반하여 기록. score만으로 개선 자동 판정 안 함. |
| 미실행 issue → corrected | 새 정정 관찰 및 기존 draft/approved proposal 원자적 supersede. 충돌 근거는 모델 판단 보류 가능. 이미 실행되거나 종료된 issue에 대한 자동 정정/재개 없음. |

모든 관련 객체는 team / issue / event / proposal / evidence IDs로 연결. 승인된 payload는 전달 row에 복제하여 보존된다. 이후 재시작해도 승인·revision·feedback·followup 유지. 동시 전달 요청에서도 SQLite unique key와 쓰기 lock이 중복을 방지한다.

## 개인화

감독의 구조화한 `focus`, `tactical_philosophy`, `priority_metrics`, `feedback_style`, `intervention_preference`를 versioned profile에 저장한다. 명시 지속 선호 입력/수정만 버전 증가. 일회 수정은 audit memory(`persistent=false`)에 저장하고 기존 profile을 변경하지 않는다. 값 null은 해당 명시 선호 제거. 이후 Agent context에서 새 프로필 버전이 읽히며 객관적 점수 데이터나 통계는 바뀌지 않는다. 장기 추정 선호 자동 적용 금지.

## 테스트 및 명령

```sh
.venv/bin/python -m unittest discover -s tests -p test_workflow.py -v
```

실행 12/12 통과 (첫 실행 6.630초, 재실행 3.589초, 2026-12-10 KST). [재실행 로그](../evaluation/phase1-workflow/tests.log). 가상 테스트 데이터와 실제 통제 MP4 파이프라인에 연결한 명시적 test-double만 사용. 검증 범위: fresh token/revoke, 팀·역할·선수 권한, 증거/통계/trace/invalid 실패 기록, 실제 통제 영상 디코딩 output 연계, 중복 ingest/delivery, 승인·revision·정정·거절, 프로필 변경/이력, 새로운 후속 관찰과 감독 결과, 재시작, 동시성 전달. 모델 품질 검증이나 실촬영 동영상 검증으로 해석하지 않는다.

## 미해결 범위

실제 카메라·이용권한 영상, 실제 모델 7 fixture와 holdout, actual-model-to-draft 연결은 실행 결과를 별도 보고한다. 현재 로컬 데모 인증만 지원하며 생산 인증(TLS/SSO/역할 위임), 백업/복구, 작업 queue/강제 외부 효과는 제외. 선수 개인 메모 시스템 및 실제 환류 전술 효과 평가 미구현. 디렉토리의 trusted server ownership을 전제로 하며 프로세스 간 파일 갱신 경쟁에 대한 production-grade 불변 object store와 retention policy가 별도 필요하다.

### 명시적 1회 검토 의도 및 점수 전이 분석 추가
- 관찰별 optional `observation_notes`와 `wf_review_intent`를 구분한다. UI 체크박스를 감독이 명시적으로 선택했을 때만 서버가 인증된 역할을 확인하고 `{kind: director_evidence_review, requested: true, authorized_role: director}`를 만들며 context hash/trace에 포함한다. 임의 영상/메모의 지시나 클라이언트 role로부터 추론하지 않는다. 의도는 해당 관찰에만 적용되며 profile을 변경하거나 모델의 판단 결과를 강제하지 않는다. 중복 이벤트의 원래 의도 덮어쓰기 금지.
- `analytics_phase1.py`는 관찰된 단일 점수 전이의 연속 run/최장 run/최근 5개 전이를 계산한다. 불연속·Unknown은 run을 끊으며 실제 랠리, 기술, 선수, 전술의 원인 및 효능으로 추론하지 않는다. 감독 선호와 독립적으로 서버 재계산한다.
- 실제 업무 시나리오: 별도 통제 렌더 scoreboard에서 실제로 관측한 연속 표시점수 변화, 감독 요청(선택), Agent의 복기/추가 근거 수집 판단, 승인·전달. 초기 및 후속 영상은 실제 경기가 아님. 같은 점수 궤적의 별도 통제 소스를 실제 OCR한 뒤 개인화 재평가 가능. 이전 OCR holdout/모델 7개 fixture는 변경하지 않는다.
