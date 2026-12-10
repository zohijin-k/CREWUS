# 개발 Agent 착수 지침 — Phase 0
대상: 개발 Agent. 제품 기획서 AI_Staff_Product_Brief_v1.md를 함께 읽고, 본 문서를 우선 구현 계약으로 사용하라. 서비스명은 미정이며 내부 프로젝트 코드명은 ai-staff로만 사용. 기존 대화에 없는 디자인/사업 정책을 독단적으로 확정하지 않는다.

## 미션
2026 LangChain Personal Agent Hackathon (12/21 20:00 KST). 감독과 일할수록 감독의 배구를 이해하고, 카메라와 팀 이벤트를 관찰하여 전력분석·영상분석·포지션 코칭 보조·매니저·통역 업무 중 필요한 것을 선택하는 AI 스태프. 감독·코치·선수가 동일 앱을 사용한다. 핵심 개인 사용자는 감독. 프로그램의 조작법을 배우게 하지 않는 간결한 UX. 외부 효과는 승인 후 실행한다.

## Phase 0 수행 지시 (개발 착수)
1. 저장소와 AGENTS.md, 기존 코드/설계/자산/환경을 읽고 손대기 전 현황을 보고. 기존 자산 보존. 새 구현 범위와 재사용 자산을 기록. 변경은 저장소 안에서만 수행.
2. 공식 대회 https://aifactory.space/ko/competitions/9326 및 Deep Agents 공식 최신 문서 https://docs.langchain.com/oss/python/learn 를 확인하고 설치 버전의 실제 API로 구현. 의존성 pin, lockfile. LangChain 일반 체인이나 LLM 요약 호출만으로 Agent를 모방하지 말 것.
3. **첫 작업은 영상 입력의 수직 슬라이스 검증.** 로컬 허가된 카메라/직접 촬영/허가된 영상으로 capture→timestamp→관찰→정규화된 event→근거 clip. 점수판 OCR(점수판이 보이는 경우) 또는 랠리 경계 등 실제 검증 가능한 최소 한 종을 선택. clip-maker 등 재사용 후보는 라이선스/모델 가중치/영상 권한 확인 뒤 평가. 무허가 방송영상 다운로드/재배포·우회 금지. 하드웨어, FPS, p50/p95 지연, 정답 주석, precision/recall, 표본 수, 오류 유형을 보고. 예시 목표 ≥20개 라벨, precision ≥90%, recall ≥80%, p95 ≤5초; 이들은 통과 목표이지 달성값 아님. 환경이 불충분하면 직접 촬영/허가 파일 replay로 최대한 검증하고 실제 라이브 카메라 성과를 구분. 실패 시 관찰 종류를 축소하고 사유 기록; 합성 입력을 라이브처럼 보여주지 말 것.
4. 동일한 event contract를 따르는 ReplayAdapter와 CameraAdapter 설계. synthetic fixture는 명시적 배지/출처. ingest event idempotency, timestamps, evidence ID, confidence, observation type, team_id. 데이터의 Unknown/ambiguous 상태 보존. 영상에서 보이지 않는 선수 번호나 기술 동작을 상상해 채우지 않는다.
5. 독립 분석 엔진의 단위 테스트와 최소 규칙 검증: 점수/세트/랠리 집계, 분모 및 비교 조건, 소표본/누락 경고. 지원하지 않는 로테이션/기술은 Unknown. 감독 프로필에 따라 객관적 수치가 바뀌어서는 안 됨.
6. 실제 Deep Agent smoke test: get_team_context, get_coach_profile, get_open_issues, get_match_evidence 같은 read tool + 최소 한 분석 tool 호출; new event→action/silence/hold 결정→검토용 artifact. structured result with source refs; 결과를 강제로 고정하거나 테스트 데이터를 외부에서 실제처럼 보고하지 않음.
7. 결정, 제안, 승인, 선수 수신, follow-up 상태 모델 및 권한 매트릭스, 최소 데이터 스키마를 ADR로 작성. 팀/계정 격리, 비공개 선수 메모 기본 비공개, 서버 권한 검사, 승인 대상 payload/version/hash, 취소 및 중복 이벤트 안정 처리. 선수의 의료·심리·계약·선발 자동화는 제외. 로그에는 관찰 가능한 근거·결정 요약·도구와 결과만, 민감 원문/비밀/내부 사고 과정 제외.
8. 핵심 화면의 저충실도 UX 흐름: 감독/코치 홈(중요 업무·승인·한 줄 지시), 경기/근거, 선수 홈(오늘의 일정 및 승인된 개인 과제/영상/질문). 동일 PWA 역할 전환, 실제 사용자 권한 검증. 이름/색/브랜드/마스코트 확정 금지. 기존 서비스 시각적 복제 금지.
9. 문서 및 테스트: docs/product, docs/architecture, docs/adr, docs/evaluation, docs/phase0-report 또는 저장소 기존 구조와 일관되게 작성. README 실행, .env.example, dev seed, replay명령, 테스트 명령. 단일 진입점과 일관한 fixture. 제출용 trace 재현.

## Phase 0 이후 개발 범위 계약
P0: 실제 event→Deep Agents 판단, 실시간 관찰 최소 항목, 근거가 붙은 업무 초안, 감독/코치와 선수 화면, 승인/거절, 감독 적응과 일관된 통계, 중복/해결 침묵, 근거부족 보류, 다음 이벤트 개선 검토, trace.
P1: 단일 업무 시나리오 안에서 위치별 코칭 초안, 인원/시설/시간 제약 매니징, 필요한 선수 언어로 승인된 메시지 번역. 별도 서비스처럼 메뉴를 늘리지 말 것. 모든 직무를 매번 실행하지 않는다.
권장 기술: 기존 프로젝트가 있으면 그 구조 우선. 새 프로젝트라면 Python Deep Agents/FastAPI 또는 유사 백엔드, SQLite로 로컬 내구성, 반응형 TypeScript PWA. 라이브 영상 처리 워커와 Agent 이벤트 처리 분리. 프레임마다 LLM 호출 금지; 랠리/관찰/타임아웃/경기 종료 등 의미 있는 이벤트로 호출. 실제 SDK와 호환성 검증 후 선택. 프런트에 키 저장 금지.
공공 연동: 허가된 파일 import adapter 구조만. 기관용 화면·실제 계정/권한/데이터 연동 구현하지 말 것. 서비스 규모 확대, 성과평가/의료/자동 선수 기용 및 외부 메시지 자동전송 금지.

## Acceptance fixtures (최소 7)
- 중요 새 이슈: 근거 확인, 적절한 업무가 시작, usable draft+클립.
- 중복 event: 기존 case 연결, 새 알림/중복 제안 없음.
- 해결 case: 침묵, 상태 기록.
- 부족/충돌 근거: Unknown 보존, 필요한 추가 관찰 제안 또는 hold, 단정 없음.
- 정정: 이전 근거/제안 버전 무효화, 재검토; 오래된 승인 실행 방지.
- 승인 거절: 선수에게 미전달, 이유 기록; 후속 자동 재실행 금지.
- 동일 이벤트, 다른 감독: 통계 동일, 선호/전술 결과 및 이유 적절히 달라짐.
추가: 자원 변경→계획 변경 초안, 통역 원문 보존, 무권한 선수 데이터 접근 거절, 서비스 재시작 후 상태 복구, 실제 영상과 fixture 표시, 승인 실행 멱등성, 로그에서 비밀 masking.
Plan/Proposal/Task states: observed → needs_review/hold/silent → draft → approved/rejected/cancelled → delivered → followup → resolved/ongoing/insufficient_evidence. 단계 불가능한 전이는 서버 거절. 상태는 스키마/ADR로 확정하되 필요하면 분리.

## 납기 및 보고
12/10–11 KST Phase 0 완료 목표. 작업 우선순위는 카메라 가능성·입력/근거 계약·Deep Agents 경로·권한/승인 계약 순. 12/12–14 core, 12/15–17 UI 및 업무 연결, 12/18–19 검증, 12/20 제출물, 12/21 20:00 마감. 범위 변경이 필요하면 측정 근거와 대안을 제시하고 본질은 임의 변경 금지.
Phase 0 결과 필수:
1) 실제 실행된 영상 PoC 입력/환경/측정 결과와 한계, 라이선스 확인.
2) Agent 도구 호출과 정상/침묵/보류 trace.
3) 권한·승인·기억·이벤트·스포츠 분석 스키마 및 ADR.
4) 폴더/파일 목록, 실행 명령, 테스트 실제 결과, 미구현 목록과 리스크.
5) Phase 1 구현 우선순위 및 Go/조건부 Go/No-Go 근거.
단순 기획만 작성하고 완료로 보고하지 말 것. 실행 가능한 최소 기술 검증을 반드시 진행하되, 환경 또는 자료/권한 부족으로 막혔으면 정확한 실패 지점과 범위를 명시. 실제 테스트 없이 통과 수치/로그를 발명하지 말 것.
