# 무료 외부 모델(Groq · Gemini) 키 설정 — 사용자 작업 안내

확인일 2026-12-10. 아래 사실은 모두 공식 문서에서 확인했다. 계정마다 실제 한도가 다를 수 있으므로 반드시 본인 콘솔에서 다시 확인한다. 결제 수단은 등록하지 않는다. 한도를 넘으면 CREWUS는 429 응답에서 멈추며, 유료 모델이나 다른 제공자로 자동 전환하지 않는다.

## 1. Groq (GPT-OSS 우선)

1. https://console.groq.com 에 가입한다. **결제 수단은 추가하지 않는다.** 결제 수단을 추가하면 유료 Developer 티어로 전환된다([billing FAQ](https://console.groq.com/docs/billing-faqs)).
2. 키 발급: https://console.groq.com/keys
3. 본인 조직의 실제 한도 확인: https://console.groq.com/settings/limits
   - 공개 Free 표([rate limits](https://console.groq.com/docs/rate-limits)): `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` 모두 30 RPM / 1K RPD / 8K TPM / 200K TPD.
4. 선택 사항: https://console.groq.com/settings/data-controls 에서 Zero Data Retention을 켠다. 기본값은 비저장이지만 장애 대응과 남용 조사 목적으로 최대 30일 로그가 남을 수 있다([your data](https://console.groq.com/docs/your-data)).
5. 기능 제약: Groq는 tool use와 Structured Outputs(`response_format`)를 동시에 쓸 수 없다. CREWUS는 구조화 결과를 도구 호출로 받기 때문에 이 제약과 호환된다. 공식 문서의 Preview 표시: `qwen/qwen3.8-27b`.

## 2. Gemini API (Google AI Studio)

1. 키 발급: https://aistudio.google.com/apikey. **결제(billing)가 연결되지 않은** 프로젝트를 사용한다. 결제 계정이 연결된 프로젝트는 유료 서비스로 취급된다([terms](https://aistudio.google.com/docs/terms)).
2. 프로젝트별 한도 확인: https://aistudio.google.com/rate-limit. Free 수치는 공개 페이지에 없고 프로젝트마다 표시된다.
3. Free 티어에서는 입력과 응답이 Google 제품 개선에 사용되고 사람이 검토할 수 있다. 그래서 CREWUS는 원격 모드에서 **합성 데이터만** 보내도록 코드로 강제한다(`cloud_consent_not_established`).
4. 무료 후보(공식 가격표 기준 Free of charge): `gemini-3.5-flash-lite`, `gemini-4-hydrogen`, `gemini-3.1-flash-lite`(2027-05-07 종료 예정), `gemini-3-flash-preview`(Preview). 한국은 지원 지역이다.

## 3. `.env` 설정 (프로젝트 루트, Git 제외)

키를 채팅, 문서, 커밋에 붙여넣지 않는다. 터미널에서 직접 파일을 만든다.

```sh
cp .env.example .env
chmod 600 .env
open -e .env   # 또는 원하는 편집기
```

`.env`에는 사용할 제공자 **하나만** 확인 표시한다.

```
# Groq를 평가할 때
CREWUS_FREE_PROVIDER_CONFIRMED=groq
GROQ_API_KEY=<console.groq.com/keys 에서 받은 키>
CREWUS_GROQ_MODEL=openai/gpt-oss-120b

# Gemini를 평가할 때 (위 groq 줄 대신)
CREWUS_FREE_PROVIDER_CONFIRMED=gemini
GEMINI_API_KEY=<aistudio.google.com/apikey 에서 받은 키>
CREWUS_GEMINI_MODEL=gemini-3.5-flash-lite
```

`CREWUS_FREE_PROVIDER_CONFIRMED`는 "이 계정에 결제가 연결되어 있지 않음을 내가 직접 확인했다"는 뜻이다. 이 값이 없으면 원격 호출 자체가 차단된다. `.env`는 shell에서 source하지 않는다. CREWUS가 허용된 변수 이름만 읽는다.

## 4. 실행 순서 (토큰을 쓰지 않는 확인부터)

```sh
# 1) 키가 보이는 모델 목록만 조회(프롬프트 전송 0, 토큰 0)
.venv/bin/python -m scripts.phase2_provider_probe --provider groq
# 2) 1건만 시험
.venv/bin/python -m scripts.phase2_eval --mode groq --model openai/gpt-oss-20b --case new --out artifacts/phase2-groq-probe
# 3) 전체 1회 (기존 7 + 신규 19, 약 26회 호출; Groq는 사례 간 45초 간격)
.venv/bin/python -m scripts.phase2_eval --mode groq --model openai/gpt-oss-120b --set all --repeat 1 --out artifacts/phase2-eval-groq-120b
```

예상 사용량: 사례당 모델 요청이 3회 안팎(관찰 조회, 감독 맥락 조회, 결정)이다. Groq Free의 8K TPM과 200K TPD를 고려하면 하루에 전체 1회 정도가 현실적이다. 반복 실행은 날을 나눈다. 모든 호출은 `usage.jsonl`에 토큰 수와 실패 유형만 남긴다(프롬프트, 응답, 키는 남기지 않음). 429가 오면 그 자리에서 평가를 중단하고 `partial` 상태로 기록한다.

## 5. 현재 상태 (2026-12-11, 해커톤 브랜치)

- 이 저장소에는 `.env`가 없고 원격 모델 키도 없다. **원격 모델(Groq, Gemini) 평가는 한 번도 실행하지 않았다.** 보고서의 모든 모델 결과는 로컬 Ollama(`qwen3:8b` 등)에서 나왔고 API 비용은 0원이다.
- 새 평가 세트도 같은 명령으로 돌릴 수 있다: `--set phase5`, `--set hackathon`, 계약은 `--prompt-version phase5-staff-v5` 또는 `phase6-staff-v6`.
- 원격으로 보낼 수 있는 것은 합성 사례와 점수판 판독 결과(팀 단위 점수 숫자, 시각)뿐이다. 영상 프레임, 근거 클립, 실제 선수 정보는 보내지 않는다. 평가 사례에는 실제 선수 이름이나 개인정보가 없다.
- 키를 등록해 원격 평가를 실행하는 것은 사용자가 직접 결정하고 수행하는 작업이다. CREWUS는 키가 없으면 원격 호출을 하지 않고, 유료 모델로 자동 전환하지 않는다.
