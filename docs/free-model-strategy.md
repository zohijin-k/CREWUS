# CREWUS 무료 모델/개발 환경 전략
검토일: 2026-12-10 KST. 사용자 요청: 유료 API 결제 보류. 무료 한도 소진 시 중단, 유료 전환/자동 결제/타 제공자 자동 failover 없음.

## 1. 해커톤 참가 혜택
- [공식 대회](https://aifactory.space/ko/competitions/9326), [Luma](https://luma.com/qh5j0yhv), [공식 커뮤니티 안내](https://aifactory.page/en/community?event=langchain-personal-agent-hackathon-26h2), [사전설명회](https://aifactory.space/en/task/9328/overview) 확인. [공개 FAQ](https://aifactory.space/ko/competitions/9326/posts?top=faq)는 등록된 질문 없음, [공지](https://aifactory.space/ko/competitions/9326/posts/notice/265)는 사전설명회 링크 안내뿐. 공식 공고의 상금·크레딧은 추후 확정 안내, **참가자 전원에게 지급되는 모델 API 크레딧, 제공자, 금액, 유효기간이나 코드 공개 확인되지 않음**. 수상 크레딧과 개발 중 참가 크레딧은 다르다. 신청자 전용 공지/메일/오리엔테이션 Q&A는 접근하지 못했으므로 미확인.
- 주최측에 확인할 항목: 참가자용 제공자·모델·신청 절차·한도·만료일(12/21 제출까지 유효한가)·초과 과금 차단. 공식 문의 이메일 cs@aifactory.page. 문의 발송하지 않음.
- [LangSmith Developer](https://www.langchain.com/pricing)는 월 5천 base trace 포함, 이후 사용량 과금 가능; 모델 토큰 무료 보장 아님. 대회는 LangSmith 외 추적 가능한 실행 기록도 인정하므로 프로젝트 로컬 JSON/SQLite trace 사용, LangSmith 외부 tracing 꺼짐.

## 2. 무료 API 후보
| 후보 (모델 ID) | 공식 조건 | 판단 기능/상태 |
|---|---|---|
| Gemini 4 Hydrogen (`gemini-4-hydrogen`) | 공식 Standard Free 입력/출력 지원, 계정 한도 확인 | 후보; BLOCKED |
| Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`) | 입력/출력 Free Tier 0원, 활성 프로젝트/일부 검증, 개인별 정확 quota AI Studio | function calling, structured output 지원 후보. API 실측 BLOCKED (키/Free 프로젝트 미확인) |
| Gemini 3.1 Flash-Lite (`gemini-3.1-flash-lite`) | 동일 | 최신 대체 후보; BLOCKED |
| Gemini 3 Flash Preview (`gemini-3-flash-preview`) | Free 지원; Preview/legacy 한도는 계정에서 확인 | 대체 후보; BLOCKED |
| Groq GPT-OSS 20B/120B (`openai/gpt-oss-20b`, `openai/gpt-oss-120b`) | Free 공개 표 각 30 RPM, 1,000 RPD, 8,000 TPM, 200,000 TPD; 실제 조직 한도 확인 필요 | Local tool calling 및 strict JSON schema 지원; 두 기능 결합 방식 검증 필요. BLOCKED |
| Groq Qwen 3.8 27B (`qwen/qwen3.8-27b`) | 공시 Free 한도 동일 | 대체 후보; BLOCKED |

Gemini: [공식 가격](https://aistudio.google.com/docs/pricing), [무료/결제 계층](https://aistudio.google.com/docs/billing), [프로젝트별 rate limits](https://aistudio.google.com/docs/rate-limits), [AI Studio 활성 한도](https://aistudio.google.com/rate-limit), [한국 포함 지원 지역](https://aistudio.google.com/docs/available-regions). Free Tier 콘텐츠는 제품 개선에 활용될 수 있으므로 실제 선수 영상, 개인화/훈련 원문/개인정보 전송 금지. 유료로 업그레이드하지 않음.

Groq: [공식 한도](https://console.groq.com/docs/rate-limits), [계정 실제 limits](https://console.groq.com/settings/limits), [Free vs Developer billing](https://console.groq.com/docs/billing-faqs), [Tool Use](https://console.groq.com/docs/tool-use), [Structured Outputs](https://console.groq.com/docs/structured-outputs), [데이터 처리](https://console.groq.com/docs/your-data). 고객 콘텐츠 원칙상 비저장이나 기능 동작/서비스 보호 예외 및 이용 메타데이터 수집이 있으므로 합성 평가만. Free와 유료 Developer를 구분, 업그레이드 금지. 한도 초과 오류(429)에서 멈춘다.

[Deep Agents 공식 quickstart](https://docs.langchain.com/oss/python/deepagents/quickstart)는 tool-calling 모델 요구. [ChatGoogleGenerativeAI](https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai)와 [ChatGroq](https://docs.langchain.com/oss/python/integrations/chat/groq) 연동 문서 제공. 실제 지원 여부는 provider별 structured schema + read tool 호출 결과를 검증해야 하며, 문서상 지원을 acceptance 통과로 기록하지 않는다. 평가 조건 동일 fixture, tool trace, schema 정합, scoped refs, 객관 통계, 침묵/보류/개입, latency 및 사용 tokens 기록.

## 3. 현재 Mac 및 로컬 후보
실제 `system_profiler SPHardwareDataType` 및 `df` 결과: MacBook Air, Apple M2, CPU 8코어(4P+4E), 통합 메모리 16GB, macOS 26.6.2 arm64, 작업 볼륨 여유 70GiB. Phase0 Ollama Metal 가용 11.8GiB (그 시점의 값). 모델 크기는 다운로드/가중치 크기이며 런타임 메모리/지연과 같지 않음.

| 로컬 Ollama 모델 | 가중치 크기 | 판단 |
|---|---:|---|
| Qwen2.5 1.5B Q4_K_M | 986 MB | Phase 0 엄격 0/7, 미채택; 동일 Phase1 시험 비교 |
| [Qwen3 4B Q4_K_M](https://ollama.com/library/qwen3:4b) | 2.5 GB | 우선 실행 비교; Apache-2.0, tool calling 제공 |
| [Qwen3 4B Instruct](https://ollama.com/library/qwen3:4b-instruct) | 2.5 GB | thinking variant 지연 시 비추론 instruction 대체 후보, Apache-2.0 |
| [Qwen3 8B Q4_K_M](https://ollama.com/library/qwen3:8b) | 5.2 GB | 16GB Mac 현실적 상위 후보. 4B가 미달이면 추가 평가 우선, 다운로드/캐시/동시 실행 부하 관리 |
| [Qwen3 14B Q4_K_M](https://ollama.com/library/qwen3:14b) | 9.3 GB | 모델 파일만 9.3GB; 16GB에서 KV/OS/영상 처리 동시 부하 여유 부족 가능. 단일 짧은 실행 후보, 현재 기본값 아님 |

로컬 사용 API 비용 0원(컴퓨터 전력/리소스 제외). 로컬 가중치는 프로젝트의 `.models/`에서만 관리, Git 제외. 4B 모델 실제 평가 결과는 별도 model trace에 기록. 모델별 비교는 성공한 호출만이 아니라 실패/차단 case까지 포함한다. 8B/14B 실제 처리 지연 및 품질 미측정. [GPT-OSS 20B](https://ollama.com/library/gpt-oss:20b)의 로컬 가중치는 약 14GB로 16GB 통합 메모리에서 동시 영상/OS 부하를 고려하면 우선 제외한다.

## 4. 운영 가드와 선호 순위
- 기본 로컬. 실제 모델 교체는 명시적 mode/model 환경 변수만, 자동 fallback 없음. API에 연결된 무료 조직/프로젝트를 코드가 외부에서 확인할 수 없으므로 사용자가 결제 미연결을 확인한 후 별도 opt-in. paid OpenAI mode 차단.
- 외부 서비스에서 Free Tier가 변경/종료된 경우 호출 중지 및 사용자가 다시 확인. 원본 경기/선수 데이터 및 실제 팀 프로필은 cloud adapter 금지. Remote built-ins/search/tool billing/hosting 사용 금지.
- 우선 4B/4B Instruct → Free Groq 120B/20B 및 Gemini 비교(무료 키가 확보되면) → 8B 로컬 대체 → 14B는 하드웨어 여유 확인. 7/7 및 holdout, 실제 업무 완결성 확인 전 선정 확정하지 않는다.
- 실제 로컬 비교 결과: [모델 상세 평가](evaluation/phase1-model/summary.md) — 4B Instruct 5/7(가장 높은 기준 사례 성적), 8B 3/7, 8B 1회 실제 수정 4/7. 어떤 모델도 서비스 게이트 7/7이 아니므로 사용자 선택(로컬 우선)을 존중하되, 다음 선택은 실제 Free Gemini/Groq 계정 평가로 제안한다. 아직 무료 외부 모델을 평가하지 않아 유료 API 제안/결제하지 않는다.
- 현재 API 키 상태 확인: GEMINI_API_KEY, GOOGLE_API_KEY, GROQ_API_KEY, OPENAI_API_KEY 미설정. 원격 모델 비용/지연/정확도는 실측 불가. 유료 API를 사용하거나 제안할 근거는 아직 없다. 무료 후보가 실제 기준을 충족하지 못한 뒤에만 비용(실제 토큰 사용량×그 시점 단가)을 별도 산정하며 승인 전 사용하지 않는다.

## 주최측 확인용 문의 초안 (발송하지 않음)
안녕하세요. 2026 LangChain Personal Agent Hackathon 참가팀 CREWUS입니다. 참가팀 개발 기간에 사용할 수 있는 API/모델 크레딧 지원이 있는지, 지원 제공자와 신청 방법, 무료 한도 및 유효기간, 초과 과금 차단 방법을 확인 부탁드립니다. 수상 혜택과 별개인 참가 개발 지원 여부가 궁금합니다.

## Phase 2 재확인 (2026-12-10, 공식 문서)
- **Groq** ([models](https://console.groq.com/docs/models), [rate limits](https://console.groq.com/docs/rate-limits), [tool use](https://console.groq.com/docs/tool-use), [structured outputs](https://console.groq.com/docs/structured-outputs), [your data](https://console.groq.com/docs/your-data))
  - 모델: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`는 Production이고 `qwen/qwen3.8-27b`는 Preview(평가 전용)다.
  - Free 한도: 세 모델 모두 30 RPM / 1K RPD / 8K TPM / 200K TPD. 페이지 본문 문구와 데이터 표 이름이 달라 해석에 주의가 필요하므로, 실제 한도는 본인 콘솔에서 확인한다. 초과하면 429와 retry-after가 온다.
  - **tool use와 Structured Outputs는 동시에 사용할 수 없다.** CREWUS는 구조화 결과를 도구 호출로 받고(ToolStrategy), 보조 재시도에서만 도구 없이 json_schema를 쓰므로 이 제약과 호환된다. gpt-oss는 병렬 도구 호출을 지원하지 않는다.
  - 데이터: 기본은 비저장이나 장애 대응·남용 조사로 최대 30일 로그가 남을 수 있다. Zero Data Retention 설정이 있다. 학습 사용 여부는 문서에 명시되지 않았다(미확인).
  - 결제: 결제 수단을 등록하면 Developer 티어로 바뀐다. "Free는 카드가 필요 없다"는 명시 문구는 확인하지 못했다.
- **Gemini** (ai.google.dev 문서는 aistudio.google.com/docs로 이동했다. [pricing](https://aistudio.google.com/docs/pricing), [terms](https://aistudio.google.com/docs/terms), [structured output](https://aistudio.google.com/docs/structured-output))
  - 후보 4개 모두 Free Tier "Free of charge"이고 function calling과 structured outputs를 지원한다. 단 *도구와 구조화 출력의 결합*은 Preview다.
  - `gemini-3.1-flash-lite`는 2027-05-07 종료 예정이고 `gemini-3-flash-preview`는 Preview다. Free 수치 한도는 공개되지 않아 프로젝트별로 확인해야 한다.
  - **Free Tier 입력·응답은 제품 개선에 사용되고 사람이 검토할 수 있다.** 그래서 원격에는 합성 데이터만 보낸다(코드로 강제). 결제 계정이 없는 프로젝트는 유료 서비스가 아니다. 한국은 지원 지역이다.
- 키 상태(2026-12-10): `GROQ_API_KEY`, `GEMINI_API_KEY`, `CREWUS_FREE_PROVIDER_CONFIRMED` 모두 미설정. **원격 호출 0건, 비용 $0.** 설정 절차는 [free-api-setup.md](free-api-setup.md).
