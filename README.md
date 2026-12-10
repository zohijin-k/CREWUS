# CREWUS (크루스) — Phase 0

CREW + US. 팀과 함께 일하고 성장하는 AI 전문 스태프. 제품명만 확정, 디자인 미정.

기획 원본은 변경하지 않았다. [제품 기준](AI_Staff_Product_Brief_v1.md) · [개발 기준](AI_Staff_Development_Agent_Phase0.md) · [Phase 0 보고](docs/phase0-report.md) · [ADR](docs/adr/0001-phase0-contract.md).

## Run (macOS ARM64/Python 3.14.6에서 검증)
```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip check
.venv/bin/python -m crewus.vision
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m crewus.agent --mode scripted --out artifacts/run-scripted
```
실제 모델 판정 실패 및 카메라 권한 차단은 [보고서](docs/phase0-report.md)에 남겼다. 위 영상 명령은 자체 제작 synthetic MP4를 프레임별로 실제 디코딩/인식한다. `fixtures/generated/labels.json`, `artifacts/run-video/{pipeline,evaluation}.json`, `clips/*.mp4`를 생성한다. Scripted는 SDK 도구 연결만 확인하며 모델 판단 정확도가 아니다.

### 권한 있는 영상 replay와 직접 촬영
현재 인식기는 640×360 고정 점수판 ROI, 흑백 두 자리 Hershey 숫자에만 유효하다. 외부 실제 영상 정확도 미검증. 점수판 위치 및 글꼴과 데이터 권한이 확인된 경우에만:
```sh
.venv/bin/python -m crewus.vision --replay /path/to/authorized.mp4 --content-kind consented --consent --out artifacts/run-consented
# 사용자 승인 및 피사체/촬영 범위 확인 후에만 실행
.venv/bin/python scripts/probe_camera.py --consent
.venv/bin/python -m crewus.vision --camera 0 --consent --out artifacts/run-camera
```
카메라 권한 거부 시 앱/터미널의 macOS 설정에서 사용자가 직접 허용해야 한다. 권한 우회 없음. 카메라 probe는 영상 저장/전송 없이 프레임 수만 확인한다. 카메라 라이브 처리 및 캡처 장비 성능은 검증되지 않았다.

### 실제 모델 검증 (선택)
로컬 Qwen 모델은 Apache-2.0, 모델 파일은 프로젝트 내 `.models/`에 저장되고 Git 제외(약 986MB). 서버는 loopback에만 노출한다. 기존 시스템 Ollama에 영향 없음.
```sh
# terminal 1
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_MODELS="$PWD/.models" ollama serve
# terminal 2
OLLAMA_HOST=127.0.0.1:11435 ollama pull qwen2.5:1.5b
.venv/bin/python -m crewus.agent --mode local --out artifacts/run-local
.venv/bin/python -m crewus.agent --mode local --compact --out artifacts/run-local-compact-v2
```
Cloud는 선택. API 키/모델은 `.env.example`을 참고하여 로컬 셸 환경에만 설정한다. `.env`는 자동 로딩하지 않으며 키를 문서·프런트·로그에 기록하지 않는다. 키 입력은 예를 들어 zsh에서 공백 없이 `read -s 'OPENAI_API_KEY?API key: '` (화면에 표시되지 않음), `export OPENAI_API_KEY`, `export CREWUS_MODEL='사용 권한이 있는 tool-calling 모델 ID'`. `python -m crewus.agent --mode cloud --out artifacts/run-cloud`는 미설정 시 exit 2 및 blocked 기록. 검증 입력은 합성만.

## 결과 위치
- `artifacts/run-video`: 이벤트/분석/근거 ID/클립/정답 비교
- `artifacts/run-scripted`: SDK 연결 smoke 7 cases
- `artifacts/run-local`: 실제 로컬 모델 실행별 tool trace와 판정
- `artifacts/run-cloud/blocked.json`: API 키 누락
- `artifacts/tests.log`, `artifacts/camera-probe.json`: 테스트와 카메라 접근 기록
- `docs/evaluation/`: 공유 가능한 측정 기록(합성 데이터)

Phase 0에서는 네트워크 서비스, 완성 UI, 실제 선수 계정, 경기 인식 일반화, 실서비스 모델 또는 공공 연동을 만들지 않는다.
