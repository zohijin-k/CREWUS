# CREWUS Phase 1 — 무료 로컬 Agent 모델 평가 요약

기준일 2026-12-10 KST. **유료 API 미사용, 원격 무료 API 미실행**. 평가 데이터는 합성 점수판 MP4의 실제 인식 결과이며 실제 배구 경기/선수 영상 성능과 별개다. 원래 7개 acceptance 입력은 변경하지 않았다. 모든 성공 수치는 실제 Deep Agents 모델 호출 결과에 검증기를 적용한 뒤 fixture 기대값/근거를 별도로 비교한 것이며, guard의 안전 hold를 모델 성공으로 세지 않는다.

| 모델 / 조건 | Acceptance | 추가 평가 | 실제 읽기 / 구조화 / 검증 유효 | 경과 중앙 | API 비용 |
|---|---:|---:|---:|---:|---:|
| Qwen2.5 1.5B, 동일 v1 구조화 fallback | 0/7 | 0/4 | 11/11 / 11/11 / 0/11 | 10.038s | $0 |
| Qwen3 4B Thinking 2507, v1 | 0/2 실행 | 0건 실행 | 0/2 / 0/2 / 0/2 | 96.947s | $0 |
| Qwen3 4B Instruct 2507, v1 | 5/7 | 2/4 (처음 holdout) | 11/11 / 11/11 / 10/11 | 17.153s | $0 |
| Qwen3 4B Instruct 2507, v2 | 5/7 | 2/4 (regression) | 11/11 / 11/11 / 10/11 | 33.527s | $0 |
| Qwen3 4B Instruct 2507, v2 fresh | 해당 없음 | 2/3 (새 holdout) | 3/3 / 3/3 / 2/3 | 29.943s | $0 |
| Qwen3 8B, v3 baseline | 3/7 | 3/4 (regression) | 11/11 / 11/11 / 6/11 | 21.903s | $0 |
| Qwen3 8B, v3 + 강화 guard + 1회 repair | 4/7 | 4/4 (regression) | 11/11 / 11/11 / 9/11 | 34.441s | $0 |
| Gemini Developer API 무료 후보 | 0건 실행 | BLOCKED — 무료 계정 확인/키 없음 | 미검증 | 미측정 | $0 |
| Groq 무료 후보 | 0건 실행 | BLOCKED — 무료 플랜 확인/키 없음 | 미검증 | 미측정 | $0 |

4B Thinking 초기 `new` 121.477초 timeout, warm `duplicate` 72.417초 schema validation error 후 조기 중단; 나머지 9개는 미완료로 기록(전수 0/7 통과로 표현하지 않음). 나머지 표의 full 평가 11개는 모두 실제 실행했다. V1/V2/V3 프롬프트와 guard 차이는 파일/summary로 표시했다. 서로 다른 프롬프트에 대한 성능 순위는 모델 자체만의 차이로 해석할 수 없다. Phase 0 기록과 Phase 1 이전 실행도 보존했다.

## 해석

- **7/7 엄격 Gate를 통과한 모델은 없다.** 4B Instruct는 상태 판단에서 비교적 안정적이나 score-only 데이터에서 새로운 추가 증거 수집 업무까지 과도하게 hold한다. 독립 fresh objective-score review 사례의 raw action도 숫자&참조 ID가 포함된 자유문장 및 부적절한 draft로 차단했다.
- 8B는 action 생성 의지가 늘었으나 근거 밖 숫자/기술을 쓰거나 해결/불명확/충돌 사례에 action을 제안했다. 허가 없는 부작용은 없고 guard가 차단했다. 1회 repair는 6개 invalid 사례 중 4개를 유효 구조/근거까지 회복시켰으나 resolved의 유효 hold는 기대 silence와 달랐다. `new`와 `other_coach` action은 여전히 불합격, 개인화 A/B 객관 통계 동일하지만 서로 다른 유효 action draft 확인 실패.
- 마지막 4/4 holdout은 기존 케이스의 회귀 평가이며 새 데이터 일반화 성공을 뜻하지 않는다. v2 prompt 고정 후 새로 정의한 독립 3개는 2/3만 통과했다.
- 현재 M2에서 4B와 8B 실행은 모두 Metal GPU 100% offload, 4096 context에서 가능(4.1GB/6.6GB resident). 모델 파일 크기 2.5GB/5.2GB와 runtime 메모리 사용량은 다르다. 모델 지연은 업무 workflow의 실시간 카메라 처리와 분리해야 한다.
- 서비스 기본 후보는 `qwen3:4b-instruct`(평가 후보만, 배포 승인 아님); 판단/근거 gate 실패로 자동 외부 실행 금지. 8B repair도 불합격. 다음 무료 옵션은 사용자의 실제 Free 플랜 확인 후 Gemini/Groq 동일 fixture를 평가하는 것이며 아직 원격 무료 후보의 성능이나 사용권을 실제 계정에서 확인하지 않았다. 유료 API 사용 제안/실행은 현재 하지 않는다.

## 재현

- 실제 raw/tool/validation은 각 폴더 case JSON 및 summary에 기록. 두 차례 프롬프트 변경을 `review-v1-prompt.txt`, `review-v2-prompt.txt`, `review-v3-prompt.txt` 보존.
- 최신 decision unit test 37/37. 이는 스키마/SDK 연결/권한·근거/무료 provider 구성 및 quota fail-stop 테스트이며 LLM 품질 평가와 구분한다.
- 무료 provider 조건/공식 출처/변수/로컬 하드웨어 세부/실행 명령: `free-provider-policy.md`.
- Repair variant 재현: `.venv/bin/python scripts/phase1_eval.py --mode local --model qwen3:8b --prompt-version phase1-review-v3 --repair --out artifacts/qwen3-8b-repair`
