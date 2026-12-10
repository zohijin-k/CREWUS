# Phase 1 무료 모델 정책 및 검증 방법 (2026-12-10 KST)

현재 사용자 지시: **유료 API 사용 보류, 로컬 우선**. Phase 1은 특정 모델 제공자에 종속되지 않는 `crewus.decision.decide(context, mode=..., model=...)`를 유지한다. 판단은 Deep Agents SDK 모델이 실제 읽기 도구를 사용한 뒤 구조화 출력으로 생성한다. 독립 검증은 근거·통계의 일치, 데이터 무결성, 업무 중복 금지, 승인 없는 효과 금지에만 적용한다. 불합격 모델의 안전 보류를 모델 판단 합격으로 세지 않는다.

## 후보/무료 한도

| 후보 | 공식 지원 및 조건 | 사용 판단 |
|---|---|---|
| Ollama Qwen3 4B Q4_K_M | 2.5 GB, Apache 2.0, 도구 호출 | 로컬 무료 실제 평가 |
| Ollama Qwen3 8B Q4_K_M | 5.2 GB, Apache 2.0, 도구 호출 | 16GB M2에서 여유를 확인 후 상위 후보; 현재 다운로드·실행하지 않음 |
| Ollama Qwen3 14B Q4_K_M | 9.3 GB, Apache 2.0 | OS/앱/KV cache/런타임 추가 메모리 고려 시 여유 적음; 실제 실행 미검증 |
| Ollama GPT-OSS 20B MXFP4 | 14 GB weight artifact, Apache 2.0 | 16GB 통합 메모리와 OCR/앱 동시 실행에는 권장하지 않음; 실제 실행 미검증 |
| Gemini Developer API `gemini-4-hydrogen` 및 Free Flash 후보 | 공식 Standard Free tier 입력/출력 무료, 실제 모델별·계정별 RPM/TPM/RPD는 AI Studio 확인, 무료 데이터는 제품 개선에 사용될 수 있음 | Native LangChain `ChatGoogleGenerativeAI` 4.6.0 설치 버전, `vertexai=False` / 표준 tier로 제한. 키·무료 프로젝트 확인 없어서 원격 추론 0회. **BLOCKED** |
| Groq `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` | Free Plan 표 기준 각 30 RPM / 1K RPD / 8K TPM / 200K TPD (조직별 실제 한도 별도). 도구 호출 및 JSON Schema 지원(도구와 강제 구조화 응답 동시 사용 제약) | 공식 OpenAI 호환 chat completions + 기존 LangChain wrapper. 키·무료 플랜 확인 없어서 원격 추론 0회. **BLOCKED** |

공식 출처: [Gemini pricing](https://aistudio.google.com/docs/pricing), [Gemini rate limits](https://aistudio.google.com/docs/rate-limits), [LangChain Gemini](https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai), [Groq limits](https://console.groq.com/docs/rate-limits), [Groq OpenAI compatibility](https://console.groq.com/docs/openai), [Groq tool use](https://console.groq.com/docs/tool-use/overview), [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs), [Ollama Qwen3 4B](https://ollama.com/library/qwen3:4b), [8B](https://ollama.com/library/qwen3:8b), [14B](https://ollama.com/library/qwen3:14b), [GPT-OSS 20B](https://ollama.com/library/gpt-oss:20b), [Qwen upstream license](https://huggingface.co/Qwen/Qwen3-4B).

## 원격 결제 방지

Phase 1 legacy `mode=cloud`는 키 설정과 관계 없이 `paid_api_disabled`로 차단한다. 실제 지도 영상/선수 정보 등 합성 입력으로 명확히 표시된 데이터가 아닌 경우 어떤 원격 모드도 사용하지 않는다. 원격 무료 API 설정은 다음 환경변수를 **사용자가 해당 제공자 계정에 결제가 연결되지 않은 무료 전용 플랜임을 확인한 뒤에만** 설정한다. 무료 계정인지 프로그램에서 확인할 수는 없으므로 결제 미설정 여부는 사용자가 콘솔에서 확인해야 한다. 자동 유료 전환, 제공자 자동 전환, OpenAI 키 자동 사용, 원격 클라우드 모델 태그는 사용하지 않는다.

- Gemini: `GEMINI_API_KEY`, `CREWUS_GEMINI_MODEL`(allowlist), `CREWUS_FREE_PROVIDER_CONFIRMED=gemini`.
- Groq: `GROQ_API_KEY`, `CREWUS_GROQ_MODEL`(allowlist), `CREWUS_FREE_PROVIDER_CONFIRMED=groq`.
- 동일 무료 제공자에서 스키마 결과가 누락된 경우, 첫 실제 SDK 도구 읽기 완료 확인 후 최대 한 번 provider-native schema retry를 허용한다. 통신/쿼터 실패 시 유료 모델 또는 타 제공자로 자동 이전하지 않는다. SDK 자체 재시도는 0.
- 키·프로젝트 상태·모델 접근권은 현재 미확보. Gemini/Groq `summary.json`은 BLOCKED 0건 실행·$0 기록이며 호환성이나 모델 성능 합격이 아님. 설치된 Gemini adapter와 Groq adapter 생성/구성 및 25개 unit/wiring 테스트는 네트워크 추론 없이 확인했다.

## 동일 fixture 실행

```sh
# 1. project-local Ollama server only; avoid paid cloud models.
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS="$PWD/.models" ollama serve
# 2. in a separate shell
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen3:4b-instruct
.venv/bin/python scripts/phase1_eval.py --mode local --model qwen3:4b-instruct --prompt-version phase1-review-v2 --out artifacts/qwen3-instruct-v2
```

기존 7개 acceptance + 별도 4개 holdout. 같은 합성 영상 실제 디코딩 결과를 사용한다. 선수/경기장 실촬영 영상이 아니다. 각 case JSON의 raw 모델 답, tool call/result, validation errors, 검증 후 effective decision, 실제 경과를 기록한다. API 비용 0은 로컬 호출 비용을 뜻하며 전력 및 장비 비용은 포함하지 않는다.

## 로컬 다운로드/실행 확인

- Ollama 0.11.10 프로젝트 전용 loopback 포트 `11435`; 기존 시스템 저장소 미변경. 전체 가중치 SHA256 확인 후 manifest 기록.
- `qwen3:4b` manifest 359d7dd4bcda의 실제 loader 모델명은 **Qwen3 4B Thinking 2507**. 2,497,280,480 bytes. Ollama ps에서 `4.1 GB`, 100% GPU, 4096 context; loader 기준 첫 cold start 32.66초, Metal weight 2375.92 MiB, KV 576MiB, compute 301.75MiB. 따라서 단순 weight 파일 크기와 메모리 사용량은 다르다.
- Qwen2.5 1.5B 재실행(`qwen25-1.5b-equal-policy`)은 같은 7 acceptance + 4 holdout과 같은 구조화 스키마/provider-native retry를 사용했다. 전체 11/11 실제 읽기 도구 성공 및 구조화 출력 존재, 그러나 **0/11 유효한 모델 출력, 0/7 acceptance, 0/4 holdout**. 중간 지연 10.038초, 최소 9.132초, 최대 14.757초, API $0. 1.5B 테스트 시작 이후 기본 가상 파일 삭제 도구명도 명시 제외 목록에 추가했다(1.5B 실제 호출 trace는 전 case에서 scoped `get_review_context`만 호출, 파일 도구 실행 기록 없음).
- Thinking 4B 실측은 첫 새 이슈 121.477초(OpenAITimeoutError + 구조화 응답 없음), 다음 warm duplicate 72.417초(StructuredOutputValidationError + 구조화 응답 없음). 도구 조회와 유효 구조 응답 모두 0/2이며 운영 지연 때문에 중단했다. 남은 5 acceptance + 4 holdout은 완료 결과 없음으로 별도 표시했다. 0/7을 전수 실행한 것으로 보지 않는다.
- 다음 동일 크기의 `qwen3:4b-instruct` (Instruct 2507, Q4_K_M, 2.5GB, Apache 2.0)를 별도 다운로드하여 동일 평가를 진행한다. 공식 모델 페이지: https://ollama.com/library/qwen3:4b-instruct .
- Instruct 4B 최초 v1 완전 평가 (`qwen3-4b-instruct/summary.json`): 동일 7 acceptance 5/7, 추가 4 holdout 2/4, SDK 실제 읽기·구조화 응답 각각 11/11, 검증 유효 10/11, 중간 지연 17.153초(13.385–38.055초), API $0. 새 확인 관찰에 필요한 추가 영상 검토 준비를 `hold`로 과도하게 보수적으로 판단했다(`new`, `other_coach`, `holdout_followup`); `holdout_conflict`는 hold 라벨이 맞아도 비활성 coach_focus 필드가 비어 있지 않아 실패. 루틴 변화(holdout_minor)는 silence 통과. V1 원문은 `review-v1-prompt.txt`로 보존했다.
- V2는 판단을 고정하지 않고 **확인된 관찰의 추가 근거 수집/검토 제안**과 **확인되지 않은 관찰의 보류**를 분명히 구분하며, 결과 스키마 비활성 필드의 literal empty 형식을 명시했다. 정확한 문구 `review-v2-prompt.txt`; `--prompt-version phase1-review-v1|phase1-review-v2`로 재현. 기존 11개 동일 fixture는 V2에는 regression으로 취급하고 새로운 3개 fresh holdout도 별도로 평가한다. 반복 튜닝이 과적합을 의미할 수 있으므로 실제 데이터·사용자 품질 검증은 여전히 필요하다.
- 현재 Instruct 모델 Ollama ps 실측: `0edcdef34593`, resident 4.1 GB, 100% GPU, context 4096. 16GB 통합 메모리 장비에 OCR/웹 앱과 함께 수행할 후보로 적합한 메모리 범위이나, 실제 부하에 따른 응답 지연은 별도 측정 필요.
- 무료 원격 비교를 이후 사용자가 승인하는 경우에도 계정별 quota 내에서만 실행한다. 현재 로컬 실제 usage를 참고하면 Instruct v1 11-case 합계 input 25,368 / output 2,317 (27,685 tokens), Qwen2.5 equal-policy 30,527 / 2,294 (32,821 tokens)였고 둘 다 11회 provider-native retry를 포함한다. Groq의 예시 8K TPM 조직 한도에서는 이러한 여러 호출을 연속 실행하면 한도를 넘을 수 있으므로 콘솔·응답 quota 확인 후 시간 간격을 두어야 한다. 로컬 tokenizer와 원격 모델 토큰 수는 같지 않아 비용·한도 추정값일 뿐이다. 실제 원격 호출은 0회.
- Instruct 4B v2 회귀 (`qwen3-4b-instruct-v2`): acceptance 5/7, 기존 holdout 2/4, read/structured 11/11, 유효 결과 10/11, 중앙 33.527초 (24.709–51.980초), API $0. `new`와 `other_coach`는 여전히 hold. `holdout_conflict`의 비활성 필드 형식은 개선되었지만 `holdout_minor`는 silence→hold 회귀. `holdout_followup`은 raw action이었으나 draft에 숫자가 포함된 `S3` alias를 쓰고 랠리 관련 표현을 넣어 무결성 검증에서 차단했다.
- V2 독립 fresh 3개 (`qwen3-4b-instruct-v2-fresh`), prompt 고정 이후 정의: 2/3 통과, read/structured 3/3, 유효 2/3, 중앙 29.943초(23.759–43.985초), API $0. 취소된 업무 silence/불명확 관찰 hold는 통과. 직접 score trend review를 요청한 새 확인 관찰은 raw action이었으나 숫자 점수와 ref를 free-text에 쓰고 draft가 `E1`뿐이라 실패했다. 무결성 guard 판정을 실제 모델의 성공으로 세지 않는다.
- V3 (`review-v3-prompt.txt`)은 임무 의미를 더 간결히 명시한다. `review_intent={kind:director_evidence_review, requested:true, authorized_role:director}`는 실제 인증된 감독의 요청이 있을 때만 Workflow가 생성하며 점수값으로 추론하거나 대리 입력하지 않는다. Director intent가 있어도 무조건 action으로 결정하지 않으며, hold/silence는 유효하다. V3 prompt는 fresh V2 결과 전에 이미 고정했다. 기존 7개 acceptance 입력은 수정하지 않았다.
- Qwen3 8B Q4_K_M (`500a1f067a9f`, 5.2GB artifact) V3 baseline (`qwen3-8b-v3`): acceptance 3/7, original holdout regression 3/4, read/structured 11/11, valid 6/11, 중앙 21.903초(10.613–31.473초), API $0. M2 Metal 37/37 layer offload, loader 5.68초, Metal mapped weight 4977.63MiB + KV 576MiB + compute 304.75MiB at 4096 context. 새/다른 감독 action은 숫자·근거 밖 스코어/기술 내용을 작성해 invalid, resolved/unknown/conflict까지 raw action을 잘못 제안했으나 lifecycle/evidence guard가 모두 차단했다. 8B가 더 적극적이라고 정확성이 높다고 보지 않는다.
- 별도 `--repair` variant는 실제 근거 읽기가 성공하고 **구조화된 모델 출력의 무결성 검증이 실패한 경우에만** 최대 한 번 실제 Deep Agents provider-native inference를 추가한다. 첫 raw와 오류, 교정 raw와 오류 모두 보존. model에 fixture expected label을 보내지 않으며 검증을 이미 통과한 틀린 판단은 재시도하지 않는다. 교정 후 기존 및 강화된 검증을 모두 적용한다. `score-only-claims-v2` guard는 현재 점수판 클립이 기술을 보여준다는 명시적 표현을 차단하고 추가 기술 영상 요청은 허용한다(완전한 의미 사실검증기는 아님). 숫자/무효 근거/통계를 느슨하게 허용하지 않는다. 원격 API에서는 repair를 실행하지 않는다.
- 8B 실제 `ollama ps`: resident 6.6GB, 100% GPU, 4096 context. 기존 4B instruct runner는 8B 검증 전 unload하고 모델 추론은 순차 실행했다.
- Quota fail-stop: Gemini/Groq에서 실제 또는 모의 429, RateLimit, ResourceExhausted를 식별하면 원문 provider error를 기록하지 않고 `remote_quota_exhausted`로 중단한다. 실제 조회가 앞서 성공했어도 native fallback을 시도하지 않으며 benchmark도 후속 case를 요청하지 않는다. `partial_quota_stop`에 실행된/전체/미완료 case를 분리한다. Groq default inter-case spacing 20초(`--case-spacing-seconds` 변경 가능); 계정별 token quota 초과 방지를 보장하지는 않으므로 실제 무료 quota/비결제 계정 확인 필수. 로컬 성능 측정은 pacing 없음. `free-policy-unit-tests.log` 최신 37/37(모의 quota fail-stop 포함), 실제 remote 요청 0회.
- 8B V3 + 강화 guard + bounded repair 최종: 4/7 acceptance, 4/4 기존 holdout 회귀, read/structured 11/11, valid9/11, repair attempted6/recovered4, 중앙34.441초(16.712–53.658초), $0. 새/다른 감독 action draft는 무결성 실패 지속, resolved는 repair 후 유효 hold로 바뀌어도 expected silence 미충족. 합격 gate로 보지 않는다. 전체 비교는 `summary.md`.
