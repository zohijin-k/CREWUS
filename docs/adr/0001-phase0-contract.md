# ADR 0001 — Phase 0 기술/권한 계약 (제안, 2026-12-10 KST)

## 결정
- 이름 CREWUS(크루스), 식별자 `crewus`; 로고/색/디자인 시스템 미정. 기존 MD는 원본 보존, 이름만 이 ADR로 supersede.
- Python 격리 환경 + Deep Agents SDK + OpenCV + SQLite. FastAPI/TypeScript PWA는 Phase 1 후보이며 현재 설치 및 채택 확정 아님. 비동기 카메라/분석/Agent 분리. 1 프레임마다 모델 호출 금지.
- 원본 영상 권한/보존 기간/팀 ID 확인 후 ingest. Frame → 관찰/품질 → ScoreEvent → Evidence clip. Replay와 Camera에서 동일 계약, `source_kind`(replay/camera)와 `content_kind`(synthetic/consented) 분리. media offset은 UTC wall clock이 아님. 이후 captured_at / received_at / version / correction_of 추가, VFR PTS 지원 필요.
- 스코어 관찰은 실제 점수 집계/랠리 경계/원인과 다름. 두 번 연속 동일 인식 후 변화 발행; 인식 불능은 Unknown. confidence는 template similarity이며 확률 아님. 공식 세트 번호가 없으면 세트/랠리/로테이션 Unknown. 별도 통계 엔진은 근거 분모/누락 표시, 감독 프로필을 인자로 받지 않음.
- Agent는 도구를 사용해 읽기와 검토용 초안만 작성. 사람의 승인과 DB 서비스만 선수 수신함에 전달 가능. 모델에게 승인 도구/권한 및 외부 메시지 도구 미제공. 현재 smoke에서 InMemorySaver 사용, 향후 durable checkpoint 필요. SQLite proposal/delivery 상태는 별도 실험으로 내구성 확인.

## 최소 스키마
| 엔터티 | 주요 필드/제약 |
|---|---|
| Team / Membership | team_id, actor_id, role, delegated_scope (추후), unique team+actor |
| CoachProfile / MemoryRevision | team+actor, explicit/preferred, inferred, evidence, confidence, reason, version, origin, amended_at, deleted_at; 명시는 우선, 추정은 정정 가능 |
| PlayerProfile | team+actor, language, approved goals; private note 별도 개인 scope; 의료/계약/심리 수집 제외 |
| Match / Event / Observation | team+match+source; event ID, media timestamp, confidence, source/content provenance, observation type, unknown, received_at, revision |
| Evidence | team + evidence_id, source_id, start/end, clip hash, retention/consent, link authorization |
| Issue / Task | team, issue key, source refs, status, version, owner, followup 조건; duplicate 연결 / resolved silence |
| Proposal / Approval | team+proposal, recipient, payload, payload hash, version, state; approval actor+decision+reason+same version/hash |
| Delivery / Feedback | unique team+proposal+version, recipient; recipient-only inbox 및 ack; 자동 경기력 개선 판정 금지 |
| Trace | event ID, case, tools, public evidence, decision/reason, execution result, provenance; no keys/private notes/internal reasoning |

## 서버 권한 매트릭스
| 행위 | 감독 | 코치 | 선수 | Agent |
|---|---|---|---|---|
| 팀 근거 열람 | 팀 내 | 위임 범위(Phase 1) | 승인된 본인 근거 | 팀 scope read-only |
| 초안 생성/수정 | 가능 | 위임 범위(Phase 1) | 불가 | 내부 초안만 |
| 승인/거절/취소 | 가능 | 명시적 위임 후(Phase 0 불가) | 불가 | 불가 |
| 선수 전달 | 승인 버전만 | 위임 후 | 불가 | 불가 |
| 받은 피드백/응답 | 팀 업무 범위 | 위임 범위 | 본인만 | 승인된 후속 관찰 |
| 개인 비공개 메모 | 기본 불가 | 기본 불가 | 본인만 | 기본 불가 |

Phase 0: Store의 멤버십 체크, proposal review/delivery/inbox/ack는 테스트됨. `get`/`seed_member`/`ingest`는 내부 전용 호출; 인증·권한 매핑 API 및 동시 사용자/트랜잭션 강화는 미구현. 가짜 actor 인자를 신뢰하는 공개 HTTP API는 제공하지 않는다.

## 전이
observed → action(draft) / silent / hold; 검토 draft → approved/rejected/cancelled → delivered → followup → resolved/ongoing/insufficient_evidence. 정정은 새 버전, 오래된 승인은 무효. Rejected는 자동 재실행 불가; 인간 명시 수정만 새 버전. DB에서는 draft 이후 일부 전이 검증; issue 상태 추적, 취소된 승인/정정된 전달 회수 정책, 동시 쓰기, 실제 인증은 추후.
