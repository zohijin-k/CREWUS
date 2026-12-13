# CREWUS 컴포넌트·상태 목록 (디자인 인계용 현황)

> 2026-12-13 UI/UX 정리 이후 시각 규칙, 토큰, 공통 컴포넌트의 현재 기준은 [design-system.md](design-system.md)다. 이 문서는 정리 전(커밋 56ea4ed) 코드의 기록이며, 행 번호는 그 커밋 기준이다. 데이터·API·역할·메뉴 구조 설명은 지금도 맞다.

2026-12-11 작업 트리 기준. 이 문서는 **지금 코드에 있는 것**만 적는다. 레이아웃, 브랜드(Full Dark 기본, Power Blue `#00B4FF`, Staff Black), 역할별 6개 메뉴, 정보 구조는 고정이며 여기서 바꾸거나 다시 제안하지 않는다.

표기: `app.js`, `app.css`, `tokens.css`, `index.html`, `sw.js`는 모두 `crewus/web/` 아래 파일이고 뒤의 숫자는 행 번호다. 그 밖의 파일은 저장소 루트 기준 경로로 적는다.
주의: 이 문서를 쓰는 동안 `crewus/workflow.py`와 `crewus/judgment.py`가 작업 트리에서 수정되고 있었다. 두 파일의 행 번호는 밀릴 수 있으므로 함께 적은 함수 이름을 기준으로 찾는다. `crewus/web/` 파일은 그대로였다.
역할: 감(감독) · 코(코치) · 선(선수). 화면: PM(선수 모바일) · SM(감독·코치 모바일) · T(태블릿 컨트롤타워) · D(데스크톱 컨트롤타워).

---

## 1. 화면과 역할

### 1.1 네 화면과 전환 방식

화면 전환은 **CSS 미디어쿼리만** 쓴다. `app.js`에는 폭을 읽는 코드가 없고(`matchMedia`, `innerWidth`, `resize` 0건), 역할이나 화면을 나타내는 body 클래스도 없다. 역할은 메뉴와 페이지 함수만 바꾼다(`app.js:24` `isStaff()`, `app.js:21-22` `MENUS`, `app.js:124` 페이지 맵).

| 화면 | 역할 | 폭 조건 | 적용되는 규칙 | 점검 뷰포트 · 캡처 |
|---|---|---|---|---|
| PM 선수 모바일 | 선 | ≤700px | `#navigation` 숨김, `#bottom-nav` 고정 표시(`app.css:107-110`), `.split` 1단(`app.css:58`), 버튼 행 버튼 52px·카드 여백 축소(`app.css:133`), 헤더 축소(`app.css:57,134-135`) | 390×844 · 01~05, 16 |
| SM 감독·코치 모바일 | 감·코 | ≤700px | PM과 같은 CSS. `.tower`는 1단(`app.css:120`) | 390×844 · 06, 07 |
| T 태블릿 컨트롤타워 | 감·코 | ≥900px | `.tower` 2단 1:1(`app.css:129`), `.multiples` 2열(≥701px, `app.css:128`), 상단 탭 | 1024×768 · 08, 09 |
| D 데스크톱 컨트롤타워 | 감·코 | ≥1280px | `main` 최대 1360px, `.tower` 5:6·간격 56px, `.multiples` 3열(`app.css:131-132`) | 1440×900 · 10~15 |

- 뷰포트 정의: `scripts/phase4_ui.py:43`. 캡처: `docs/evaluation/phase4-ui/*.png`.
- "컨트롤타워" 2단 배치(`.tower`)를 쓰는 곳은 스태프 홈(`app.js:133`)과 선수단 그래프(`app.js:278`) 둘뿐이다. 목록–상세 2단(`.split`)은 선수단>선수(`app.js:244`)와 실시간 관찰(`app.js:438`)에서 쓴다.
- 지정 화면 밖의 조합도 같은 DOM으로 그려진다. 701~899px에서는 상단 탭 + `.tower` 1단이고, 선수 역할을 넓은 폭에서 열면 상단 탭 + 1단(차트 최대 680px, `app.css:114`)이다. 이 두 조합은 Phase 4 화면 점검의 뷰포트(`scripts/phase4_ui.py:43`)에 들어 있지 않다.

### 1.2 역할별 6개 메뉴

`app.js:21-22` `MENUS`, 렌더는 `buildNav()`(`app.js:113-120`).

| 메뉴(id) | 스태프(감·코) 페이지 함수 · 서브 탭 | 선수 페이지 함수 |
|---|---|---|
| 홈(`home`) | `staffHome()` `app.js:132` | `playerHome()` `app.js:145` |
| 선수단(`squad`) / 내 기량(`me`) | `squad()` `app.js:241` · 선수 / 선수단 그래프(`board()` `app.js:273`) | `myStats()` `app.js:294` |
| 경기(`games`) | `games()` `app.js:309` · 경기 일정·준비 / 실시간 관찰(`issues()` `app.js:433`) | `playerGames()` `app.js:331` |
| 훈련(`training`) | `training()` `app.js:339` | `playerTraining()` `app.js:348` |
| 일정(`schedule`) | `schedule()` `app.js:355` (공용) | 같은 함수 |
| 스태프(`staff`) | `staffPage()` `app.js:366` · 업무 검토 / 팀 지식 / Agent 판단 제안 / 감독 개인화(감독만, `app.js:367`) / 스태프 채팅 | `playerStaff()` → `chat()` `app.js:371` |

- ≥701px: 상단 탭 `#navigation`에 6개 모두 표시.
- ≤700px: 하단 `#bottom-nav`에 홈·경기·일정·스태프(`MOBILE_MAIN`, `app.js:23`) + `전체`. `전체`가 6개 메뉴 시트 `#all-menu`를 연다(`app.js:119`). 선수단/내 기량과 훈련은 모바일에서 시트로만 들어간다.

---

## 2. 컴포넌트 목록 (47개)

### 2.1 셸·내비게이션

| ID | 컴포넌트 | 렌더 위치 | 데이터 | 역할 | 화면 | 변형 |
|---|---|---|---|---|---|---|
| C01 | 헤더 | `index.html:14`, `initialize()` `app.js:107-112` | `GET /api/me` → `actor_id`, `role`, `team_id` (`#identity`) | 전체 | 전체 | 로그인 전(식별·로그아웃 숨김) / 후. ≤700px 높이 자동, `Phase 4` 표기 숨김(`app.css:57`). `#menu`(전체 메뉴) 버튼은 CSS에서 항상 숨김(`app.css:106`) |
| C02 | 역할 선택(로그인) | `index.html:16`, `showLogin()` `app.js:103-106` | `POST /api/demo-login {role}` | 로그인 전 | 전체 | 데모 버튼 7개 |
| C03 | 페이지 머리 | `.intro` `index.html:18`, `app.js:125,503` | 메뉴 이름 | 전체 | 전체 | 제목 + `새로고침` |
| C04 | 상단 주 메뉴 탭 | `#navigation`, `buildNav()` `app.js:113-118` | `MENUS` | 전체 | T·D | 선택 탭 `nav .active`(`app.css:30`) + `aria-current` |
| C05 | 하단 메뉴 | `#bottom-nav`, `app.js:118-119`, `app.css:109-110` | `MOBILE_MAIN` + `전체` | 전체 | PM·SM | 선택 `.active`(글자 색·굵기만 바뀜) |
| C06 | 전체 메뉴 시트 | `#all-menu`, `app.js:117`, `app.css:104-105` | `MENUS` | 전체 | PM·SM | 열림/닫힘(`hidden`). 선택 표시 없음 |
| C07 | 서브 내비 | `.subnav`, `subNav()` `app.js:121`, `app.css:63-65` | 호출부 배열(`app.js:242,310,367`) | 감·코 | SM·T·D | 선택 `.active` |
| C08 | 알림 영역 | `#notice` `index.html:20`, `notice()` `app.js:30`, `app.css:51` | 성공·안내·오류 문구 전부 | 전체 | 전체 | 한 가지 모양뿐 |
| C09 | 푸터 | `index.html:26`, `app.css:10,111` | 고정 문구 | 전체 | 전체 | — |
| C10 | 테마 전환 | `#theme`, `applyTheme()` `app.js:505-507` | `localStorage['crewus-theme']` | 전체 | 전체 | 다크(기본, `index.html:2`) / 라이트. 버튼 글자 `라이트 모드`/`다크 모드` |

### 2.2 공통 블록

| ID | 컴포넌트 | 렌더 위치 | 데이터 | 역할 | 화면 | 변형 |
|---|---|---|---|---|---|---|
| C11 | 섹션 블록 | `.block` + `h2`, `block()` `app.js:41` | 제목 | 전체 | 전체 | — |
| C12 | 요약 카드 | `article.card`, `summaryCard()` `app.js:53-63` | `summary.conclusion`, `summary.points[].text`(앞 3개만) | 전체 | 전체 | 호출부: 오늘의 결론(`app.js:134,147`), 먼저 볼 업무(`138`), 브리핑(`164-165`), 받은 자료(`237`), 업무(`395`), 채팅 답(`423`). 선택 `.card.selected`(`app.css:68`) |
| C13 | 상태 칩 | `span.state`, `chip()` `app.js:43` | 호출부 문자열 | 전체 | 전체 | 기본 / `.accent` / `.muted`(점선) / `.warn`(`app.css:36-37,73-74`). `originChip()` `app.js:51`, `roles()` `app.js:430` |
| C14 | 빈 상태 문구 | `p.empty`, `empty()` `app.js:46`, `app.css:53` | 호출부 문자열 | 전체 | 전체 | 글자만 |
| C15 | 버튼·버튼 행 | `btn()` `app.js:8`, `rowActions()` `app.js:42`, `app.css:17-24,125-126` | — | 전체 | 전체 | 기본 / `.primary` / `.danger` / `:disabled` |
| C16 | 폼 필드 | `input()`·`select()`·`checkbox()` `app.js:47-49`, `app.css:44-47` | — | 전체 | 전체 | textarea / input / select / checkbox |
| C17 | 접기 | `details.fold`, `app.css:75` | — | 전체 | 전체 | 제목 예: `자세히 보기`, `표로 보기`, `근거 기록·계산 기준`, `수정하기` |
| C18 | 원본 JSON 접기 | `details()` `app.js:50`, `pre.data` `app.css:48` | 객체 전체를 JSON으로 | 감·코 | SM·T·D | 사용처 `app.js:387,411,447,486`. `.fold` 클래스 없음 |
| C19 | 목록 행 | `.row`, `.row.compact`, `app.css:33,76` | — | 전체 | 전체 | 일반 / compact(루틴 목록 `app.js:361`) |
| C20 | 목록–상세 2단 | `.split` + `.detail`, `app.css:34-35,58` | — | 감·코 | SM(1단)·T·D | `app.js:244,438` |
| C21 | 표 | `table`, `app.css:80-82` | — | 전체 | 전체 | 차트 표(`app.js:96-97`), 근거 표(`205-208`), 입력 기록 표(`263-264`) |
| C22 | 표면 박스 | `.surface`, `app.css:49-50` | — | 감·코·선 | 전체 | `app.js:463,464,466,470` |

### 2.3 기량·그래프

| ID | 컴포넌트 | 렌더 위치 | 데이터(API · 필드) | 역할 | 화면 | 변형 |
|---|---|---|---|---|---|---|
| C23 | 꺾은선 차트 | `figure.chart`, `lineChart()` `app.js:67-100`, `app.css:84-101,114,118` | `series[].{name, ref, points[].{label,value,numerator,denominator,small_sample,status}}` | 전체 | 전체 | 1~3개 선(`.s1~.s3`), 참조선 점선(`.ref`), 범례는 선 2개 이상일 때, 툴팁, `표로 보기` 접기, 각주 |
| C24 | 검증된 사실 블록 | `.metric`, `factBlock()` `app.js:214-228` | `fact.{status,sample_size,sources,data_version,engine_version}`, `fact.value.{ko,total,series,change}`, `reference.{status,value}` (`crewus/analysis.py:533-547,549-588,591-606`) | 전체 | 전체 | 개인(본인 선 + 같은 포지션 합산선) / 팀 합산. 사용처 `app.js:174,175,256,278,298` |
| C25 | 변화 칩 | `changeChips()` `app.js:190-197` | `change.value.{latest,previous_match,own_baseline,trend}` (`crewus/analysis.py:483-515`) | 전체 | 전체 | 지난 경기 대비 / 이전 기록 대비 / 추세 |
| C26 | 근거 접기 | `evidenceFold()` `app.js:203-212`, `basisKo()` `app.js:198-202` | `fact.value.series[].{label,status,value,numerator,denominator,small_sample,evidence{record_ids,sources,videos},players}` | 전체 | 전체 | 개인(기록 줄·출처·영상) / 팀(기록 있는 선수 수) |
| C27 | 재계산 기록 접기 | `recalcNote()` `app.js:302-306` | `analysis.data_version`, `analysis.recalculations[].{computed_at,reason,data_version}` (`crewus/team4.py:90-92,124-125`) | 전체 | 전체 | 선수 상세·내 기량에만 붙음(`app.js:257,298`) |
| C28 | 구형 지표 블록 | `.metric`, `metricBlock()` `app.js:267-272` | `metrics[].{ko,status,value,numerator,denominator,formula,series,change}` | 감·코 | SM·T·D | `analysis`가 없을 때 대체(`app.js:256,298`), 업무 카드 세부(`app.js:383`) |
| C29 | 홈 기량 블록 | `homeGraph()` `app.js:171-178` | `GET /api/home` → `graph.{metric,reason,fact,reference,team,formula}` (`crewus/team4.py:292-316`) | 전체 | 전체 | 선수(`내 기량`) / 스태프(`선수단 기량`) |
| C30 | 선수단 그래프 | `board()` `app.js:273-293`, `.multiples .cell` `app.css:121-122` | `GET /api/squad` → `metrics[].{metric,ko,formula,team,positions,players[]}`, `data_version` (`crewus/team4.py:153-165`) | 감·코 | SM·T·D | 팀 합산 / 포지션 합산(3개 이하는 한 차트, 초과는 작은 차트 여러 개 `app.js:282-283`) / 선수별 작은 차트 |
| C31 | 선수단 목록·선수 상세 | `squad()` `app.js:241-250`, `playerDetail()` `app.js:251-266` | `GET /api/roster` → `players[].{actor_id,display_name,position,position_ko,focus_metric,focus_reason}`, `staff[]`; `GET /api/skills/{id}` → `display_name,position_ko,metrics,analysis,records[]` | 감·코 | SM·T·D | 선수 미선택 / 선택. `입력 기록과 정정 이력` 접기 |
| C32 | 목표 행·제안 폼 | `app.js:258-262`(스태프), `app.js:299`(선수) | `GET /api/goals` → `[].{goal_id,player_id,text,status}`; `POST goals`, `goals/decide` | 전체 | 전체 | 스태프: 칩 + 글 + (감독·proposed일 때) 승인/거절. 선수: 승인된 목표 글만 |

### 2.4 업무·승인

| ID | 컴포넌트 | 렌더 위치 | 데이터(API · 필드) | 역할 | 화면 | 변형 |
|---|---|---|---|---|---|---|
| C33 | 경기 브리핑 블록 | `briefingBlock()` `app.js:159-170` | `GET /api/home` → `briefing.{status,title,summary,state,prepared_at,work_id,personalization[],acknowledged,opponent,due_at}` (`crewus/team4.py:267-290`) | 전체 | 전체 | status별 6가지(3.6 참고) |
| C34 | 받은 자료 카드 | `deliveredCard()` `app.js:229-238` | `GET /api/home` → `pending[]`, `GET /api/team-inbox` → `[].{work_id,version,payload{title,summary,domain_ko,origin,routine,metrics,goals,usage_policy,translation},ack}`; `POST work/ack` | 선 | PM | 확인 전(메모 입력 + `확인했어요`) / 확인 후 |
| C35 | 업무 카드 + 검토·승인 컨트롤 | `workCard()` `app.js:378-396`, 묶음 `workList()` `app.js:372-377` | `GET /api/work` → `[].{work_id,version,payload_hash,state,audience,player_id,routine,payload{title,summary,domain_ko,capabilities,origin,generator,interpreter,focus,details}}`; `POST work/revise·review·deliver·revoke·outcome` | 감·코(승인·전달·승인 취소는 감독만 `app.js:392-393`) | SM·T·D | state별 컨트롤(3.5 참고) |
| C36 | 경기 목록·등록 폼 | `games()` `app.js:309-323`, `playerGames()` `app.js:331-336` | `GET /api/schedule` → `now`, `matches[].{match_id,opponent,status,starts_at,origin}`; `POST matches·matches/status·reschedule·cancel` | 전체(등록·진행 버튼은 감독만) | 전체 | 스태프 행(버튼 포함) / 선수 행(읽기) |
| C37 | 업무 연결 타임라인 | `matchTimeline()` `app.js:324-330`, `issueTimeline()` `app.js:455-457`, `.steps` `app.css:39-41` | `GET /api/matches/{id}/timeline` → `steps[],chain,connected,domains[]`; `GET /api/issues/{id}/timeline` → `steps[],loop_complete` | 감·코 | SM·T·D | 경기용(영역 칩 + 접힌 목록) / 이슈용(펼친 목록) |
| C38 | 훈련 일정·업무 | `training()` `app.js:339-347`, `playerTraining()` `app.js:348-352` | `GET /api/schedule` → `trainings[].{session_id,focus,status,starts_at}`; `GET /api/work`(routine 필터); 선수는 `GET /api/team-inbox` | 전체 | 전체 | 스태프(추가 폼 + 업무 카드) / 선수(과제 카드 + 일정 글) |
| C39 | 일정·루틴 목록 | `schedule()` `app.js:355-363` | `GET /api/schedule` → `now,origin,matches,trainings`, 스태프만 `jobs[].{state,label,due_at}`, `triggers[].{occurred_at,ko,origin}` (`crewus/team.py:276-286`) | 전체 | 전체 | 선수는 일정만, 스태프는 `CREWUS 업무 루틴` 블록 추가 |
| C40 | 팀 지식 | `knowledge()` `app.js:397-417` | `GET /api/knowledge` → `knowledge[]`, `conflicts[]`, `names`; `POST knowledge·knowledge/update·share·archive·conflicts/resolve`; `GET knowledge/{id}/history` | 감·코(충돌 해결은 감독만 `app.js:402`) | SM·T·D | 충돌 블록 / 목록 행 / 추가 폼 |
| C41 | 스태프 채팅 | `chat()` `app.js:418-425` | `GET /api/chat` → `[].{question,answer{summary,answer_source,analysis.data_version,forwarded_work_id}}`; `POST chat {question,forward}` → `repeated` | 전체 | 전체 | 선수만 `답이 없으면 코치에게 질문 전달` 체크 |

### 2.5 Agent 판단 (Phase 1·2 화면 유지)

| ID | 컴포넌트 | 렌더 위치 | 데이터(API · 필드) | 역할 | 화면 | 변형 |
|---|---|---|---|---|---|---|
| C42 | 점수판 관찰·이슈 목록/상세 | `issues()` `app.js:433-454`, `replay()` `app.js:431-432` | `GET /api/issues` → `[].{issue_id,state,agent_status}`; `GET /api/issues/{id}` → `state,provenance,agent_status,analytics.last_display_score,decisions[],evidence[]`; `POST replay·followup-replay·decide·followup` | 감·코(실행 버튼은 감독만) | SM·T·D | 미선택 / 선택. `agent_status` 3가지 표시(3.4) |
| C43 | Agent 판단 블록 | `judgmentBlock()` `app.js:469-474`, `.facts` `app.css:119` | `judgment.{facts[].{ko,cited,status},importance,coach_relation,coach_focus,limitation}` (`crewus/judgment.py:226-231` `public_facts()`, `513-520` `judgment_record()`) | 감·코 | SM·T·D | 이슈 상세(`app.js:445`), 제안 행(`app.js:467`) |
| C44 | Agent 판단 제안 행 | `proposals()` `app.js:475-488`, `addDraft()` `app.js:459-467` | `GET /api/proposals` → `[].{proposal_id,version,payload_hash,state,payload{draft,translation,provenance,work_package,applied_preferences,reason,judgment,evidence_refs}}`; `POST revise·review·deliver` | 감·코(승인·전달은 감독만) | SM·T·D | state별 컨트롤(3.5) |
| C45 | 근거 영상 | `evidenceVideo()` `app.js:429`, `video` `app.css:52` | `GET /api/evidence/{id}` (mp4, Range; `crewus/server.py:228-260`) | 감·코·선 | 전체 | — |
| C46 | 감독 개인화 | `profile()` `app.js:489-499` | `GET /api/profile` → `preferences[]`, `memory[]`, `tactical_philosophy`, `focus`, `feedback_style`, `intervention_preference`, `priority_metrics`; `POST profile·preferences·preferences/update·preferences/delete·memory/delete` | 감 | SM·T·D | 철학 폼 / 선호 행 / 이력 행 |
| C47 | 구형 수신 카드 | `legacyInboxCard()` `app.js:500-501` | `GET /api/inbox` → `[].{proposal_id,version,payload,feedback}`; `POST ack` | 선 | PM | 응답 전 / 응답 후. 홈의 `Agent 판단 과제` 블록(`app.js:155`) |

---

## 3. 데이터 상태

### 3.1 전역 처리 (모든 컴포넌트 공통)

| 상태 | 발생 조건 | 현재 표시 | 클래스 |
|---|---|---|---|
| 로딩 | `render()`가 `#content`를 비우고 API를 기다림(`app.js:123-126`) | 표시 없음. 내용 영역이 빈 채로 있음. 누른 버튼만 비활성(`app.js:36`) | `button:disabled` `opacity:.5`(`app.css:22`) |
| 긴 작업 안내 | 통제 영상 재생(`app.js:431`) | `영상 프레임을 읽고 있습니다. 실제 Agent 실행에는 시간이 걸릴 수 있습니다.` | `#notice` |
| 서버 오류 | 응답이 2xx가 아님(`app.js:33`) | 서버의 `error` 글 그대로, 없으면 `요청 실패`. 서버 글: 400 `요청을 검증할 수 없습니다: …`, 403 원문 또는 `권한이 없습니다.`, 404 `찾을 수 없습니다.`, 500 `작업 실패: {오류 종류}`(`crewus/server.py:412-422`) | `#notice`(오류 전용 클래스 없음) |
| 네트워크 오류 | `fetch` 실패 | 브라우저 오류 문장 그대로(`app.js:37`) | `#notice` |
| 권한 없음 | 403 | 서버 글 그대로. 한국어(`감독 권한이 필요합니다.` `crewus/server.py:123,387`)와 영어(`not authorized for this player` `crewus/team.py:601` 등)가 섞여 있음. 화면에서는 `isDirector()`·`isStaff()`로 버튼을 숨기는 방식이 기본 | `#notice` |
| 로그인 필요 | `GET /api/me` 실패(`app.js:108`) | 역할 선택 화면으로 이동 | — |
| 갱신(버전 폴링) | 5초마다 `GET /api/skills-version`, `view_version`(없으면 `data_version`)이 바뀜(`app.js:180-183`, `crewus/team4.py:167-194`) | 전체 다시 그림 + `기록이 갱신되어 그래프를 다시 계산했습니다.` | `#notice` |
| 수동 갱신 | `새로고침` 버튼(`app.js:503`) | 전체 다시 그림 | — |
| 오프라인 | `sw.js:3-9`가 셸 5개 파일만 캐시(네트워크 우선), API는 캐시 안 함 | 셸은 열리고 `/api/me`가 실패해 역할 선택 화면이 뜸 | 전용 표시 없음 |

폴링이 걸린 화면: 스태프 홈(`app.js:143`), 선수 홈(`156`), 선수단 그래프(`292`), 내 기량(`300`). 탭이 숨겨졌거나 요청 중이면 건너뛴다(`app.js:182`).

### 3.2 빈 상태 (모두 `p.empty`, `app.css:53`)

| 컴포넌트 | 조건 | 문구 | 위치 |
|---|---|---|---|
| C23 차트 | 값이 하나도 없음 | `측정된 기록이 없습니다.` | `app.js:71` |
| C29 홈 기량 | `graph` 없음 또는 `graph.metric` 없음 | `측정된 기록이 없습니다. 임의의 값으로 채우지 않습니다.` | `app.js:173` |
| 스태프 홈 먼저 볼 업무 | `top_work` 없음 / 브리핑뿐 | `검토 대기 업무가 없습니다.` / `브리핑 외에 먼저 볼 업무가 없습니다.` | `app.js:136-137` |
| 선수 홈 받은 자료 | 남은 자료 없음 | `브리핑 외에 새 자료가 없습니다.` / `확인할 새 자료가 없습니다.` | `app.js:152` |
| C33 브리핑 | `status` 없음·`no_match` / `not_scheduled` | `예정된 경기가 없습니다.` / `{상대}전 브리핑 일정이 아직 없습니다.` | `app.js:161,168` |
| C31 선수 상세 | 선수 미선택 | `선수를 고르면 기량 그래프와 목표를 볼 수 있습니다.` | `app.js:248` |
| C32 목표 | 0건 | `등록된 목표가 없습니다.`(스태프) / `승인된 목표가 없습니다.`(선수) | `app.js:260,299` |
| C30 선수별 추이 | 대상 선수 0명 | `이 지표를 쓰는 포지션의 선수가 없습니다.` | `app.js:286` |
| C36 선수 준비 자료 | 0건 | `승인되어 전달된 준비 자료가 아직 없습니다.` | `app.js:334` |
| C38 훈련 | 일정 0건 / 업무 0건 / 선수 과제 0건 / 선수 일정 0건 | `등록된 훈련이 없습니다.` / `경기가 끝나면 훈련 개선안이 자동으로 준비됩니다.` / `받은 훈련 과제가 없습니다.` / `예정된 훈련이 없습니다.` | `app.js:344,345,350,351` |
| C35 업무 묶음 | 묶음 0건 | `없습니다.` | `app.js:375` |
| C41 채팅 | 대화 0건 | `대화가 없습니다.` | `app.js:422` |
| C42 이슈 | 목록 0건 / 미선택 | `아직 기록된 이슈가 없습니다.` / `이슈를 선택하면 근거와 실행 기록을 확인할 수 있습니다.` | `app.js:439,452` |
| C44 제안 | 0건 | `검토 가능한 초안이 없습니다. Agent 판단이 검증을 통과하지 못하면 초안이 생성되지 않습니다.` | `app.js:476` |
| C46 개인화 | 선호 0건 / 이력 0건 | `저장된 지속 선호가 없습니다.` / `기록이 없습니다.` | `app.js:491,494` |

값이 없을 때 쓰는 대체 글(`p.empty` 아님): 카드 결론 `요약 없음`(`app.js:56`), 상태 `확인 중`(`app.js:14`), 비율 `—`(`app.js:27`), 초안 `초안 없음`(`app.js:459`), 출처 `출처 확인 필요`(`app.js:428`), 포지션 `포지션 미정`·중점 `측정된 하락 지표 없음`(`app.js:246`).

### 3.3 측정됨 · 표본 적음 · 측정 안 됨 · 비교 불가

기준: 시도 0회 = `unmeasured`, 10회 미만 = `small_sample`(`crewus/analysis.py:449-450`, `crewus/skills.py:45`).

| 컴포넌트 | 상태(조건) | 표시 | 클래스 | 위치 |
|---|---|---|---|---|
| C24 사실 블록 | 측정됨(`fact.status`가 `measured`·`small_sample`) | `{비율} ({분자}/{분모})` + 변화 칩 + 차트 + 근거 접기 | `.figure` | `app.js:216-226` |
| C24 | 표본 적음(`fact.status==='small_sample'`) | 칩 `표본 적음` | `.state.warn` | `app.js:217` |
| C24 | 측정 안 됨(`fact.status==='unmeasured'`) | 수치 자리에 `측정 안 됨` + `아직 기록이 없습니다. 임의의 값으로 채우지 않습니다.` (차트·근거 접기 없음) | `.figure` + `p.empty` | `app.js:216,219` |
| C24 | 같은 포지션 일부 경기 비표시(`reference.value.matches_withheld`) | `같은 포지션 합산은 그 경기에 기록이 있는 선수가 {n}명 이상인 경기만 보여 줍니다. {k}경기는 표시하지 않고 합계에도 넣지 않았습니다.` | `p.meta` | `app.js:224` |
| C24 | 같은 포지션 비교 불가(`reference.status==='insufficient'`) | `같은 포지션 비교는 기록이 있는 선수가 {n}명 이상일 때만 보여 줍니다(현재 {m}명). 개인 값은 비교에 나오지 않습니다.` | `p.meta` | `app.js:225` |
| C25 변화 칩 | 지난 경기 대비 | `지난 경기 대비 {±x.x%p} · 좋아짐/나빠짐/변화 없음`, 표본이 적으면 끝에 ` · 표본 적음` | 나빠짐이면 `.state.warn`, 아니면 기본 | `app.js:192` |
| C25 | 이전 기록 대비 | `{내/본인/팀} 이전 기록 {비율} 대비 {±x.x%p}` | 나빠짐이면 `.state.warn` | `app.js:193` |
| C25 | 비교 기록 없음(`own_baseline` 없음) | `비교할 이전 기록 없음` | `.state.muted` | `app.js:194` |
| C25 | 추세(`trend`가 rising·falling·mixed) | `3경기 연속 상승` / `3경기 연속 하락` / `오르내림` | `.state.muted` | `app.js:188,195` |
| C23 차트 | 표본 적은 점(`point.small_sample`) | 속이 빈 점. 툴팁 ` · 표본 적음`, 표 ` 표본 적음` | `.dot.hollow` | `app.js:81,91,97` |
| C23 | 측정 안 된 경기(`point.value==null`) | 선이 끊김. 툴팁·표 `측정 안 됨` | — | `app.js:79,91,97` |
| C23 | 인원 부족으로 비표시(`point.status==='withheld'`) | 선이 끊김. 툴팁·표 `표시 안 함(인원 부족)` | — | `app.js:91,97` |
| C23 | 각주(항상) | `속이 빈 점: 표본 10회 미만. 빈 구간: 측정 기록 없음.` | `p.meta` | `app.js:98` |
| C26 근거 접기 | 경기별 행 | 측정: `{비율} ({분자}/{분모})`(+` 표본 적음`), 근거 `기록 {n}줄 · {출처} · 영상 {라벨}` 또는 ` · 연결된 영상 없음`. 미측정: `측정 안 됨`, 근거 `기록 없음` | `td` | `app.js:207-208` |
| C30 선수별 칸 | 표본 적음 / 측정 안 됨 | 칩 `표본 적음` / 수치 자리 `측정 안 됨` + `기록 없음` | `.state.warn` / `.figure` + `p.empty` | `app.js:289-290` |
| C30 포지션 합산 | 인원 부족(`status==='insufficient'`) / 일부 경기 비표시 | `{포지션}: 기록이 있는 선수가 {m}명이라 합산 선을 만들지 않습니다(최소 {n}명).` / `{포지션}: {k}경기는 기록이 있는 선수가 {n}명 미만이라 표시하지 않았습니다.` | `p.meta` | `app.js:284-285` |
| C28 구형 지표 | 측정 안 됨 / 변화 | `측정 안 됨` / `좋아짐·나빠짐·변화 없음 {이전} → {최근}`(+` · 표본 적음`) | `.figure` / 칩(나빠짐 `.warn`) | `app.js:269-270` |
| C43 판단 블록 | 사실이 표본 적음(`facts[].status==='small_sample'`) | 칩 `표본 적음` | `.state.muted` | `app.js:471` |

### 3.4 충돌 · 근거 부족 · 서버 안전장치 보류와 Agent 판단

| 컴포넌트 | 상태(조건) | 표시 | 클래스 | 위치 |
|---|---|---|---|---|
| C42 이슈 목록 | 서버 안전장치 보류(`agent_status==='server_guard_hold'`, `_get_issue()` `crewus/workflow.py:796-799`) | 칩 `서버 안전장치 보류` | `.state.warn` | `app.js:440` |
| C42 이슈 상세 | 같음 | `근거가 검증되지 않았거나 이미 처리된 이슈라서 서버 안전장치가 보류했습니다. 모델을 호출하지 않았으며 Agent 판단이 아닙니다.` | `p.meta` | `app.js:443` |
| C42 이슈 목록 | 모델 검증 실패(`agent_status==='model_failed_safe_hold'`) | 칩 `모델 검증 실패 · 안전 보류` | `.state.warn` | `app.js:440` |
| C42 이슈 상세 | 같음 | `모델 판단이 검증을 통과하지 못했습니다. 허위 근거나 전달 없이 보류 중입니다. Agent 판단 결과가 아니라 서비스의 안전 보류입니다.` | `p.meta` | `app.js:442` |
| C42 이슈 상세 | Agent 판단 있음(`decisions` 마지막 항목) | 제목 `최근 Agent 판단 · {개입/침묵/판단 보류}` + 사유 + 직무 칩 + C43 | `h3`, `p.meta`, `.state.accent` | `app.js:445` |
| C43 판단 블록 | 서버 사실과 Agent 판단 분리 | 제목 `서버가 검증한 사실`, 설명 `점수·연속 득점·근거 상태는 독립 분석 엔진이 계산했습니다. Agent는 숫자를 만들지 않고 필요성·중요도·직무만 판단합니다.`, 인용한 사실에 칩 `Agent가 인용`, `Agent 판단 · 중요도 {높음/보통/낮음} · {감독 철학상 개입 필요/감독 철학상 개입 불필요/감독 선호에 해당 없음}`, `서버가 붙인 감독 중점: …`, 한계 문장(`crewus/judgment.py:44`) | `.surface`, `.state.accent`, `p.meta` | `app.js:470-474` |
| C37 이슈 타임라인 | 단계 이름 | `Agent 판단` / `검증 차단` / `서버 안전장치 보류` | `li.done` | `app.js:17,456` |
| C08 알림 | 재생 결과(`service_outcome`) | `처리 결과: 모델 판단이 검증을 통과하지 못해 안전하게 보류했습니다 (초안·전달 없음)` / `처리 결과: 서버 안전장치가 보류했습니다 (모델 호출 없음 · Agent 판단 아님)` | `#notice` | `app.js:432` |
| C35 업무 카드 | 규칙 기반 초안(`payload.generator`) | `작성: CREWUS 규칙 기반 초안 ({generator}) · 수치는 기록에서 계산` | `p.meta` | `app.js:382` |
| C42 이슈 | 근거 부족(이슈 `state==='insufficient_evidence'`) / 판단 보류(`hold`) | 칩 `근거 부족` / `판단 보류` | `.state` 기본 | `app.js:13,440-441` |
| C40 팀 지식 | 의견 충돌(`conflicts[].status==='open'`) | 블록 `감독·코치 의견 충돌 {n}건` + `충돌한 두 지식은 해결 전까지 선수 자료에서 빠집니다.` + 감독 버튼 `첫째 유지`/`둘째 유지`/`둘 다 유지` | `.block`, `p.meta` | `app.js:400-402` |
| C40 | 충돌 중인 지식(`in_open_conflict`) / 비공개 / 일회성 | 칩 `충돌 검토 중` / `비공개` / `일회성` | `.state.warn` / `.state.warn` / 기본 | `app.js:410` |
| C40 | 저장 직후 충돌 | `다른 의견과 충돌합니다. 감독 검토를 요청했습니다.` | `#notice` | `app.js:408` |
| C35 업무 카드 | 충돌 지식 제외(`details.excluded_open_conflicts`) | `검토 대기 중인 충돌 지식 {n}건은 제외했습니다.` | `p.meta` | `app.js:386` |

### 3.5 수명주기 상태

라벨은 `statusLabel`(`app.js:13`)에서 오고 **모두 같은 `.state` 기본 칩**으로 그린다. `pending_review`라는 별도 상태는 화면 데이터에 없고, `draft`의 라벨이 `검토 대기`다.

업무 카드 C35 (`crewus/team.py:40` `WORK_STATES`):

| state | 라벨 | 묶음(`app.js:374`) | 컨트롤 |
|---|---|---|---|
| `draft` | `검토 대기` | 검토 대기 | `수정하기` 접기 → `새 버전 저장`(`app.js:389-391`). 감독: `승인`(primary) / `거절` / `취소`(`app.js:392`) |
| `stale` | `재생성 필요` | 검토 대기 | `수정하기`만 |
| `approved` | `승인` | 승인됨 · 전달 대기 | `수정하기`. 감독: `선수에게 전달`(primary, 대상이 선수일 때) / `승인 취소`(`app.js:393`). `결과 기록` 선택 + `결과 저장`(`app.js:394`) |
| `delivered` | `전달 완료` | 전달·완료 | `결과 기록` |
| `acknowledged` | `선수 확인` | 전달·완료 | `결과 기록` |
| `completed` | `완료` | 전달·완료 | 없음 |
| `rejected` / `cancelled` | `거절` / `취소` | 거절·취소 | 없음 |

- 버전: 칩 `v{n}`(`.state.muted`, `app.js:380`). 홈에서 넘어온 카드: `.card.selected`(`app.js:395`).
- 전달 결과 알림(`app.js:393`): `승인된 버전을 전달했습니다.` / `이미 전달된 버전입니다.` / `승인 뒤 입력(기록·지식)이 바뀌어 새 초안을 만들었습니다. 다시 검토해 주세요.`
- 통역: `통역: {원어} → {대상어} · 감독 번역 포함` 또는 `감독 번역 필요 (전달 전)`(`app.js:381`).

그 밖의 수명주기:

| 대상 | 값 → 라벨 | 클래스 | 위치 |
|---|---|---|---|
| C33 브리핑(스태프, `status==='ready'`) | 칩 `미리 준비됨 · {시각}` + 업무 state 라벨, 버튼 `브리핑 검토` | `.state.accent` + 기본 | `app.js:164` |
| C33 브리핑(선수, `ready`) | 칩 `확인 필요` / `확인함`, 버튼 `준비 자료 열기` | `.state.accent` / 기본 | `app.js:165` |
| C33 브리핑(`scheduled`) | `{상대}전 브리핑은 {시각}에 자동으로 준비됩니다.` | `p` | `app.js:166` |
| C33 브리핑(`waiting_for_approval`) | `{상대}전 준비 자료는 감독 승인 후 도착합니다.` | `p` | `app.js:167` |
| C34 받은 자료 | 확인 전: `확인 메모 (선택)` + `확인했어요`. 확인 후: `확인 완료: {메모}` | 버튼 `.primary` / `p.meta` | `app.js:235-236` |
| C47 구형 수신 | 칩 `승인 및 전달됨`. 응답 후 `응답 완료: {글}` | 기본 / `p.meta` | `app.js:500` |
| C44 제안(`draft`) | `검토 대기` + 수정 필드 + `수정 저장 (새 버전)` + 감독 `승인`/`거절`/`취소` | 기본 | `app.js:479-483` |
| C44 제안(`approved`, 감독) | 스태프 업무: `승인된 스태프 업무입니다. 선수 전달 단계가 없습니다.` / 선수 업무: 버튼 `승인된 버전 선수 수신함에 전달` | `p.meta` / `.primary` | `app.js:485` |
| C42 이슈 state | `관찰됨`, `검토 대기`, `승인`, `거절`, `취소`, `전달 완료`, `후속 확인`, `후속 관찰됨`, `해결`, `진행 중`, `근거 부족`, `판단 보류`, `침묵` | 기본 | `app.js:13` |
| C36 경기 status | `예정` / `경기 중` / `종료` / `취소` | 기본 | `app.js:316,333` |
| C38 훈련 status | `예정` / `종료` | 기본 | `app.js:343,351` |
| C39 루틴 state | `대기` / `실행 중` / `완료` / `취소` / `실패` | 기본 | `app.js:361` |
| C32 목표 status | `승인` / `거절` (나머지는 3.7 참고) | 기본 | `app.js:259` |
| C31 입력 기록 | `active` → `유효`, 그 외 → `정정됨: {사유}` | `td` | `app.js:264` |
| 출처 칩 | `demo_replay` → `시연 데이터 · 가상 시간`, `operational` → `실제 운영 기록` | `.state.muted` | `app.js:51` |
| C41 채팅 답 출처 | `준비된 자료` / `저장된 분석` / `자료 없음`, `데이터 버전 {v}`, `코치에게 전달됨` | 기본 / `.muted` / `.accent` | `app.js:423` |

### 3.6 재계산 기록

| 컴포넌트 | 조건 | 표시 | 클래스 | 위치 |
|---|---|---|---|---|
| C27 | `analysis.recalculations[]` | 접기 제목 `재계산 기록 · 데이터 버전 {v}`. 행 `{시각} · {화면 조회/경기 기록 갱신/경기 종료/루틴} · 버전 {v}`. 끝 문장 `기록이 바뀌면 버전이 바뀌고 그래프를 다시 계산합니다. 같은 버전은 다시 계산하지 않습니다.` | `details.fold`, `p.meta` | `app.js:303-305` |
| C26 | 항상 | `표본 {n}회 · 출처 {…} · 데이터 버전 {v} · 엔진 {v}` | `p.meta` | `app.js:210` |
| C30 | 항상 | `선수 순서는 등록 순서이며 값에 따라 정렬하지 않습니다. 데이터 버전 {v}` | `p.meta` | `app.js:292` |
| C41 | 같은 질문 반복(`repeated`) | `같은 질문입니다. 기록이 바뀌지 않아 앞선 답을 그대로 보여 드립니다.` | `#notice` | `app.js:421` |

### 3.7 빠진 상태 (코드가 처리하지 않는 것)

**전역**

| # | 컴포넌트 → 상태 | 근거 |
|---|---|---|
| M1 | 모든 컴포넌트 → 로딩 | 로딩 표시 요소가 없다. `render()`가 내용을 비운 뒤 기다린다(`app.js:123-126`). 중간 API가 실패하면 그리다 만 내용이 남는다(예: `playerDetail()`이 사실 블록을 붙인 뒤 `goals`를 기다림, `app.js:256-258`) |
| M2 | C08 알림 → 오류·성공·안내 구분 | 한 가지 상자뿐이다(`app.js:30,37`, `app.css:51`). `--color-success-text`는 `app.css`에서 쓰이지 않는다 |
| M3 | C02 로그인 화면 → 오류 표시 | `#notice`가 숨겨진 `#workspace` 안에 있어(`index.html:17-20`, `app.js:104`) 로그인 실패 글이 보이지 않는다 |
| M4 | 첫 로드 → 서버 오류 | `initialize()`는 `/api/me`만 try로 감싼다(`app.js:107-112`). 첫 호출(`app.js:509`)에서 `render()`가 실패하면 알림 없이 빈 화면이 된다 |
| M5 | 세션 만료(401) → 로그인 화면 전환 | `/api/me` 외의 요청이 401이면 `로그인이 필요합니다.`(`crewus/server.py:356`)만 알림에 뜨고 화면은 그대로다(`app.js:37`) |
| M6 | 네트워크 오류 → 한국어 문구 | `fetch` 실패나 JSON이 아닌 응답은 브라우저 오류 문장이 그대로 나온다(`app.js:32-33,37`) |
| M7 | 오프라인 → 표시 | 오프라인 전용 문구나 표시가 없다. 로그인 화면이 뜨고(`app.js:108`) M3 때문에 실패 글도 보이지 않는다 |
| M8 | 권한 없음 → 전용 상태 | 403 원문을 알림에 넣을 뿐이다. 코치에게 보이지만 서버가 거절할 수 있는 컨트롤: 업무 카드 `수정하기`·`결과 저장`(`app.js:389,394` ↔ `crewus/team.py:571-576,600-601,754-755`) |
| M9 | 폴링 → 갱신 중·실패 표시 | 폴링 오류는 버린다(`app.js:182`). 갱신되면 전체를 다시 그려 열어 둔 접기와 입력 중인 글이 사라진다(`app.js:123`) |

**기량·그래프**

| # | 컴포넌트 → 상태 | 근거 |
|---|---|---|
| M10 | C31 선수 상세 → 버전 갱신 | 선수단>선수 화면은 `watch()`를 부르지 않는다(`app.js:241-250`). 업무 카드·받은 자료 안의 차트도 같다 |
| M11 | C30 선수단 그래프, C29 홈 기량 → 재계산 기록 | `GET /api/squad`가 `recalculations`를 주지만(`crewus/team4.py:164`) 화면은 데이터 버전 글만 쓴다(`app.js:292`). 홈 기량 블록에는 버전 표시도 없다(`app.js:171-178`) |
| M12 | C24 사실 블록 → 측정 안 됨 전용 클래스 | `측정 안 됨`이 측정값과 같은 `.figure`로 나온다(`app.js:216`). C30(`289`), C28(`269`)도 같다 |
| M13 | C25 변화 칩 → 이전 기록 대비의 표본 적음 | `own_baseline.small_sample`을 읽지 않는다(`app.js:193`, 값은 `crewus/analysis.py:475-480`) |
| M14 | C25 변화 칩 → 추세 `flat`·`insufficient` | `trendWord`에 없어 칩이 생기지 않는다(`app.js:188,195`, 값은 `metric_change()` `crewus/analysis.py:497,503,507`) |
| M15 | C28 구형 지표 → 누적값의 표본 적음 | 변화 칩에만 표시한다(`app.js:269-270`) |
| M16 | C34 받은 자료 → 측정 안 됨·표본 적음 | `status==='measured'`인 지표 2개만 차트로 그리고 나머지는 말없이 뺀다(`app.js:232`) |
| M17 | C45 근거 영상 → 로딩·오류 | `video` 요소뿐이다(`app.js:429`). 파일이 없으면 서버는 404 `근거를 찾을 수 없습니다.`를 주지만(`crewus/server.py:231-232,414-415`) 화면 처리가 없다 |

**Agent 판단·보류**

| # | 컴포넌트 → 상태 | 근거 |
|---|---|---|
| M18 | C43 판단 블록 → 사실의 충돌·근거 부족·측정 안 됨 | 칩은 `small_sample`만 만든다(`app.js:471`). 상태 값은 5가지다(`crewus/analysis.py:30`). 충돌은 `ko` 글 안의 ` · 판독 충돌`로만 드러난다(`fact_sheet()` `crewus/judgment.py:209`) |
| M19 | C42 이슈 상세 → 서버 보류의 사유와 사실 | 보류 기록에는 사유 글 `ko`와 `facts`가 저장되지만(`record_guard()` `crewus/workflow.py:575-576`, `pregate()` `crewus/judgment.py:234-243`) 화면은 두 사유를 합친 고정 문장만 쓴다(`app.js:443`). 사실은 원본 JSON 접기 안에만 있다(`app.js:447`) |
| M20 | C42 이슈 → `agent_status==='awaiting_decision'` | 값은 4가지인데(`_get_issue()` `crewus/workflow.py:799`) 화면은 2가지만 표시한다(`app.js:440-443`) |
| M21 | C42 이슈 상세 → 보류와 이전 판단의 구분 | `decisions`의 마지막 항목을 관찰(event) 구분 없이 `최근 Agent 판단`으로 보여 준다(`app.js:445`). 최신 관찰이 보류여도 이전 판단이 함께 나온다(`_get_issue()` `crewus/workflow.py:796-799`) |
| M22 | C08 알림 → 판단 성공 문구 | 성공하면 `처리 결과: ` 뒤에 `model_status` 원문(`valid`, `wiring_only` 등)이 붙는다(`app.js:432,449`, 값은 `crewus/decision.py:454`, `crewus/server.py:85,106`) |

**수명주기**

| # | 컴포넌트 → 상태 | 근거 |
|---|---|---|
| M23 | 모든 상태 칩 → 상태별 구분 | 검토 대기·승인·거절·전달 완료·실패가 모두 같은 `.state`다(`app.js:13-14,43`) |
| M24 | C44 제안 → `superseded` | 저장 계층이 쓰는 값인데(`correct_observation()` `crewus/workflow.py:483`) `statusLabel`에 없어 영어 원문이 칩에 나온다(`app.js:13,477`). 지금은 이 함수가 `crewus/server.py`의 경로에 연결돼 있지 않아 화면 조작만으로는 생기지 않는다 |
| M25 | C42 이슈 → `corrected` | 같음(`crewus/workflow.py:484`, `app.js:440-441`). 생기는 조건도 M24와 같다 |
| M26 | C32 목표 → `proposed`, `archived` | 라벨이 없어 원문이 나온다(`crewus/team.py:114`, `app.js:259`). `proposed`는 코치가 목표를 제안하면 바로 생긴다(`crewus/team.py:1149`). `archived`는 API(`goals/decide`)로만 만들 수 있고 화면에는 그 버튼이 없다 |
| M27 | C37 경기 타임라인 → 결과 값 | `done`, `partly_done` 등이 원문으로 붙는다(`app.js:327`, 값은 `crewus/team.py:1470`) |
| M28 | C35 업무 카드 → `stale` 안내 | 라벨 `재생성 필요`뿐이고 이유나 다음 행동 안내가 없다. 승인 버튼도 없다(`app.js:389-392`) |
| M29 | C35 업무 카드 → 누를 수 없는 컨트롤 | (a) 선수 대상 `approved` 업무에 `결과 저장`이 보이지만 서버는 전달 뒤에만 받는다(`app.js:394` ↔ `crewus/team.py:756-758`). (b) 지식 충돌 업무에 승인/거절/취소가 보이지만 서버는 400을 준다(`app.js:392` ↔ `crewus/team.py:633-634`) |
| M30 | C35 업무 카드 → 기록된 결과 | `completed` 카드가 결과 값(완료/일부/미완료)을 보여 주지 않는다. 목록 응답에 결과가 없다(`crewus/team.py:532-538`) |
| M31 | C35 업무 묶음 → 생략 표시 | 검토 대기 외 묶음은 6건만 그리고(`app.js:376`) 나머지가 있다는 표시가 없다 |

**빈 상태가 없는 목록**

| # | 컴포넌트 | 근거 |
|---|---|---|
| M32 | C36 경기 목록(스태프·선수) | `app.js:315,333` |
| M33 | C39 일정, 루틴, 이벤트 기록 | `app.js:358-362` |
| M34 | C31 선수단 목록, C40 팀 지식 목록 | `app.js:246,409-410` |
| M35 | C37 타임라인(단계 0건), C43 사실 목록(0건) | `app.js:327-329,456,471` |

**라벨 없이 원문이 나오는 값 (위 표 외)**

| 위치 | 원문 |
|---|---|
| C40 충돌 행 `app.js:401` | `stance` 값 `emphasize`/`avoid`/`limit` (입력 폼에는 `강조`/`피함`/`제한` 라벨이 있음, `app.js:406`) |
| C40 목록 `app.js:410` | `출처 {source}` |
| C31 입력 기록 표 `app.js:264` | `skill`, `outcome`, `source` |
| C01 헤더 `app.js:110` | `team_id`(예: `demo-team`) |
| C46 이력 `app.js:495`, C44 `app.js:463` | JSON 문자열 |

---

## 4. 디자인 토큰

### 4.1 테마별 색 토큰 (`tokens.css:7-58`)

| 토큰 | 다크 | 라이트 | `app.css` 사용 횟수 |
|---|---|---|---|
| `--brand-power-blue` | `#00B4FF` | (다크 값 상속) | 0 (점검 스크립트가 읽음) |
| `--color-sidebar` | `#141414` | `#F7F7F7` | 3 |
| `--color-bg` | `#181818` | `#FFFFFF` | 5 |
| `--color-surface` | `#222222` | `#F7F7F7` | 5 |
| `--color-divider` | `#303030` | `#EAEAEA` | 14 |
| `--color-border-strong` | `#757575` | `#858585` | 7 |
| `--color-text` | `#F5F5F5` | `#181818` | 8 |
| `--color-text-secondary` | `#A0A0A0` | `#737373` | 10 |
| `--color-text-secondary-on-surface` | `#A0A0A0` | `#696969` | 1 |
| `--color-accent` | `#00B4FF` | `#00B4FF` | 4 |
| `--color-accent-text` | `#00B4FF` | `#0075A8` | 4 |
| `--color-accent-border` | `#00B4FF` | `#0088C2` | 6 |
| `--color-on-accent` | `#141414` | `#141414` | 1 |
| `--color-danger-text` | `#F2555A` | `#C62828` | 3 |
| `--color-success-text` | `#3FB950` | `#1A7335` | 0 |
| `--chart-1` | `#00A6EB` | `#0088C2` | 3 |
| `--chart-2` | `#E76624` | `#F47230` | 3 |
| `--chart-3` | `#00A888` | `#00B894` | 3 |
| `--chart-grid` | `#303030` | `#EAEAEA` | 1 |

### 4.2 테마와 무관한 토큰 (`tokens.css:60-68`)

| 토큰 | 값 | 사용 |
|---|---|---|
| `--font-sans` | `system-ui, -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Noto Sans KR", "Segoe UI", sans-serif` | `app.css:2` |
| `--font-mono` | `ui-monospace, SFMono-Regular, Menlo, monospace` | `app.css:48` |
| `--radius-sm` / `--radius-md` | `4px` / `6px` | 4회 / 2회 |
| `--space-1`~`--space-8` | `4, 8, 12, 16, 24, 32px` | **0회** |
| `--shadow-none` | `none` | 0회 |

### 4.3 테스트에 고정된 값 (값을 바꾸면 테스트도 바꿔야 함)

| 고정 내용 | 위치 |
|---|---|
| 다크·라이트 주요 색 값 | `tests/test_tokens.py:32-42` |
| 대비 기준(본문 7:1, 강조 글·위험·성공 4.5:1, 경계·포커스 3:1) | `tests/test_tokens.py:44-56` |
| `app.css`에 gradient·box-shadow·text-shadow·glow 금지, 원시 hex는 `#000`만 | `tests/test_tokens.py:58-62` |
| `index.html`에 `data-theme="dark"`, `tokens.css`가 `app.css`보다 먼저 | `tests/test_tokens.py:63-65` |
| `tokens.css`에 `#00B4FF` 포함 | `tests/test_server.py:131-133` |
| 배경 `rgb(24, 24, 24)` / `rgb(255, 255, 255)`, `--brand-power-blue` = `#00B4FF` | `scripts/phase4_ui.py:220-221` |

### 4.4 토큰 밖 하드코딩

색:

| 값 | 위치 | 용도 |
|---|---|---|
| `#000` | `crewus/web/app.css:52` | 영상 뒤 배경 |
| `#141414` | `crewus/web/index.html:6` | `theme-color` 초기값 |
| `#141414`, `#FFFFFF` | `crewus/web/app.js:505` | 테마 전환 시 `theme-color` |
| `#181818`, `#141414` | `crewus/web/manifest.webmanifest:1` | PWA `background_color`, `theme_color` |

크기·수치(`crewus/web/app.css`, 숫자는 행):

| 종류 | 값과 위치 |
|---|---|
| 글자 크기 | 11px(88) · 12px(7, 10, 36, 48, 89) · 13px(8, 12, 98, 101, 134) · 14px(40, 46, 80, 84, 110) · 16px(2, 11) · 18px(112) · 19px(70) · 20px(5, 11, 61, 79, 133) · 22px(133) · 25px(57) · 30px(11) |
| 글자 굵기·행간·자간 | 500(7, 82) · 600(19, 30, 61, 65, 79, 89) · 700(5) / 1.55(2) · 1.25(11) · 1.4(70) / -.02em(5, 11) |
| 중단점 | 700px(57, 107, 133, 134) · 701px(128) · 900px(129) · 1280px(131) |
| 폭·높이 | `main` 1120px(9) → 1360px(131), 헤더 66px(4)·64px(57), 차트 680px(114), 툴팁 150px(98), 주 버튼 최소 폭 160px(126), 영상 360px(52), textarea 96px(45), `#identity` 30vw(135) |
| 터치 높이 | 44px(62, 75, 134) · 48px(125) · 52px(133) · 56px(110) · 40px(58, 뒤의 62에 덮여 효과 없음) |
| 여백 | `padding` 29곳, `margin` 31곳, `gap` 20곳이 모두 px 직접 값(`--space-*` 미사용) |
| 그 밖 | `z-index` 20(104)·30(109), 비활성 `opacity:.5`(22), 선 두께 1(86, 87, 96)·2(90, 91, 92), 점선 `6 4`(118), 포커스 `2px` + offset `2px`(23), 범례 점 10px·50%(99), 브랜드 표식 8px(6) |

수치(`crewus/web/app.js`):

| 값 | 위치 |
|---|---|
| 차트 크기 `W=560, H=200, L=44, R=96, T=12, B=28` | `app.js:69` |
| 점 반지름 `4.5` | `app.js:81` |
| 끝 라벨 최소 간격 `14`, 라벨 위치 보정 `+4`, `-6`, `-8`, `+8` | `app.js:75,77,84,85` |
| 툴팁 위치 `170`, `10`(인라인 `style.left`) | `app.js:92` |
| 축 범위 여유 `0.05`, `0.08` | `app.js:72` |
| 폴링 주기 `5000`ms | `app.js:182` |

---

## 5. 접근성·터치 기준

### 5.1 자동으로 확인되는 것

| 기준 | 확인 방식 | 위치 |
|---|---|---|
| 터치 높이 44px 이상 | `#content`, `#bottom-nav`, `#navigation` 안의 보이는 `button` 높이 최솟값 | `scripts/phase4_ui.py:191,198,217`. 기록된 최솟값 44~56px(`docs/evaluation/phase4-ui/ui-checks.json`) |
| 카드당 핵심 3개 이하 | `#content .card` 안 `.points li` 개수 | `scripts/phase4_ui.py:199,216`. 화면은 앞 3개만 그림(`app.js:58`). 서버는 3개·결론 90자·핵심 160자로 자름(`crewus/report.py:9-11,20`), 업무 생성 때 검사(`crewus/team.py:520-522`) |
| 가로 넘침 없음 | `scrollWidth - innerWidth == 0` | `scripts/phase4_ui.py:194,214` |
| 6개 메뉴, 모바일 하단 5개 | 메뉴 글자 배열 비교 | `scripts/phase4_ui.py:195-197,207-209,215` |
| 테마와 Power Blue | 배경색, 토큰 값 | `scripts/phase4_ui.py:220-221` |
| 색 대비 | 토큰 조합별 대비 계산 | `tests/test_tokens.py:44-56` |
| 판단 화면 문구 | `서버가 검증한 사실`, `Agent가 인용`, `서버 안전장치 보류` 포함 | `scripts/phase4_ui.py:333-334` |

점검 스크립트가 의존하는 것(디자인 적용 때 유지해야 통과):
- 선택자: `#content .card`, `.points li`, `figure.chart svg`, `.conclusion`, `#content h2`, `#content details.fold`, `#content .figure`, `#content .subnav`, `#notice`, `#navigation`, `#bottom-nav`, `#all-menu`(`scripts/phase4_ui.py:189-205,256-303`).
- 버튼 글자: `전체`, `내 기량`, `경기`, `스태프`, `선수단`, `선수단 그래프`, `선수`, `기량 보기`, `Agent 판단 제안`, `실시간 관찰`(`scripts/phase4_ui.py:256-293`).
- 전역 변수 `state.busy`(`scripts/phase4_ui.py:142`).

### 5.2 코드에 있는 것

| 항목 | 내용 | 위치 |
|---|---|---|
| 터치 높이 | `button` 44px, 버튼 행 48px(모바일 52px), 하단 메뉴 56px, `.fold>summary` 44px, 모바일 헤더 버튼 44px | `app.css:62,125,133,110,75,134` |
| 포커스 표시 | `button, textarea, input, select, a`의 `:focus-visible`에 2px 윤곽선 | `app.css:23` |
| 랜드마크 이름 | `주 메뉴`, `전체 메뉴`, `주요 메뉴` | `index.html:19,23,25` |
| 현재 메뉴 | 상단 탭에만 `aria-current="page"` | `app.js:116` |
| 알림 | `#notice`에 `role="status"`, `aria-live="polite"`. `#content`에도 `aria-live="polite"` | `index.html:20-21` |
| 차트 대체 | `svg`에 `role="img"` + `aria-label`, 같은 값을 `표로 보기` 표로 제공 | `app.js:74,96-97` |
| 폼 라벨 | 입력 요소를 `label` 안에 넣음 | `app.js:47-49` |
| 그 밖 | `html lang="ko"`, 브랜드 표식 `aria-hidden`, 테마 버튼 `aria-label`, `전체` 버튼 `aria-controls` | `index.html:2,14`, `app.js:119` |

### 5.3 코드에 없는 것 (확인된 사실)

- 포커스를 옮기거나 되돌리는 코드가 없다(`app.js`에 `.focus()` 0건). 메뉴를 누르면 탭 버튼을 새로 만든다(`app.js:114-118`).
- `aria-expanded`가 없다(`전체` 버튼, 시트). 시트에 Esc 닫기와 배경 닫기가 없다(`app.js:119,504`).
- 하단 메뉴·시트·서브 내비에는 현재 위치 속성이 없다(`app.js:117-118,121`).
- 차트 툴팁은 포인터 전용이다(`app.js:93`). 키보드로는 표를 쓴다.
- 44px 점검에서 빠지는 것: 헤더 버튼, `summary`, `select`·`input`·체크박스, 버튼 폭. `details()`로 만든 접기(C18)의 `summary`에는 최소 높이가 없다(`app.js:50`, `app.css:54`).
- `summary`에는 `:focus-visible` 규칙이 없다(`app.css:23`).
- 표에 `thead`·`scope`가 없다(`app.js:96,205,263`).
- 사유 입력 3곳이 브라우저 기본 `prompt()`다(`app.js:318,392,393`). 삭제·보관·취소에 확인 단계가 없다(`app.js:392,414,492,495`).
- 실제 휴대폰·태블릿·화면 낭독기로는 확인하지 않았다(`docs/evaluation/phase4-ui/ui-checks.json`의 `not_verified`, `docs/phase4-report.md` 7절 6항).

---

## 6. 디자인 적용 전 정리 권장 사항 (권장만, 구현 안 함)

우선순위 순.

| 순위 | 정리 내용 | 이유 | 위치 |
|---|---|---|---|
| 1 | 상태 칩에 상태별 식별자 부여(예: `data-state`) | 지금은 모든 수명주기 상태가 같은 `.state`라 상태별 스타일을 걸 곳이 없다(M23). `측정 안 됨`도 `.figure` 공용이다(M12) | `app.js:13-14,43,216,269,289` |
| 2 | 로딩·오류·오프라인을 그릴 자리 만들기 | 로딩 표시가 없고(M1), 알림이 한 종류이며(M2), 로그인 화면에서는 보이지 않는다(M3). 첫 로드 오류와 401 처리도 빠져 있다(M4, M5) | `app.js:30-38,107-112,122-127`, `index.html:17-21` |
| 3 | 라벨 빠진 값 채우기 | 영어 원문이 칩과 글에 나온다(M22, M24~M27, 3.7 마지막 표) | `app.js:13,264,327,401,410,432,449` |
| 4 | 지표 그리기 함수 하나로 합치기 | 같은 지표를 세 방식으로 그린다: `factBlock()`, `metricBlock()`, `deliveredCard()` 안의 직접 `lineChart()`. 표본 적음 표시도 `.warn`과 `.muted`로 갈린다 | `app.js:214,267,232,217,289,471` |
| 5 | 목록 항목 형태와 승인 컨트롤 합치기 | 업무는 `.card`(`summaryCard()`), 제안·이슈·지식·구형 수신은 `.row`다. 승인/거절/취소 버튼 묶음이 두 곳에 따로 있다 | `app.js:392-393,483-485,500-501` |
| 6 | 정적 파일 경로 열기 | 서버가 6개 파일만 내주고(`crewus/server.py:22-25`), CSP가 외부 글꼴·이미지·인라인 `<style>`을 막으며(`crewus/server.py:176`), 서비스 워커 캐시 목록도 고정이다(`sw.js:2-3`). 글꼴·아이콘·로고 파일을 넣으려면 세 곳을 함께 바꿔야 한다. 매니페스트에 아이콘이 없고 파비콘도 없다(`scripts/phase4_ui.py:123-124`) | 왼쪽 참고 |
| 7 | 하드코딩 값 토큰으로 옮기기 | 여백 80곳이 px 직접 값이고 `--space-*`는 쓰이지 않는다. 글자 크기 11단계, 중단점 4개, 차트 수치도 토큰이 없다. `theme-color`가 세 파일에 따로 있다 | 4.4 |
| 8 | 겹치거나 죽은 CSS 정리 | 같은 선택자를 두 번 정의: `.card`(67, 123), `.block`(66, 124), `.conclusion`(70, 112, 133), `button` 최소 높이(58, 62). 맞는 요소가 없는 규칙: `.bottom-nav .active`(65, 실제는 `#bottom-nav`), `.roles`(38), `.quiet`·`.role-label`(12). 항상 숨겨진 `#menu`(106). 규칙이 없는 클래스: `menu-item`(`app.js:117`), `timeline`(`app.js:325,455`). 요소 선택자 `nav`(27-30)가 상단 탭·하단 메뉴·시트 셋에 함께 걸린다 | `app.css` |
| 9 | 기본 `prompt()` 대체 | 사유 입력을 디자인할 수 없다. 거절은 입력 창을 취소해도 빈 사유로 전송된다(`app.js:392`, 서버는 빈 사유 허용 `crewus/team.py:623`) | `app.js:318,392,393` |
| 10 | 누를 수 없는 컨트롤 숨기기 | 서버가 거절할 버튼이 보인다(M8, M29) | `app.js:389,392,394` |
| 11 | 전체 다시 그리기 범위 줄이기 | 폴링 갱신 때 접기 상태와 입력 글이 사라진다(M9). 선수 상세는 갱신이 안 된다(M10) | `app.js:122-123,180-183` |
| 12 | 점검 스크립트 의존 목록 확인 | 5.1의 선택자·버튼 글자·`state.busy`를 바꾸면 `scripts/phase4_ui.py`도 함께 바꿔야 한다 | `scripts/phase4_ui.py:189-205` |

참고 문서: `docs/architecture/ux-flow.md`(저충실도 흐름), `docs/phase4-report.md` 2.5절·3.3절, `docs/evaluation/phase4-ui/ui-checks.json`.
