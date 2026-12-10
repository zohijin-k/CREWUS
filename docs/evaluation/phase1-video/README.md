# CREWUS Phase 1 P0-1 — 영상 관찰 기술 검증 (무료 로컬)

기준일 2026-12-10 KST. **실제 경기 / 실제 촬영 검증은 보류**, 별개의 합성 렌더 영상 OCR 실측 완료. 경기/선수/랠리/전술 판독 서비스라고 해석하지 않는다. Phase0 소스·산출물과 공통 `ScoreEvent`는 그대로 유지했다.

## 구현 및 권한

- `crewus/vision_phase1.py` : 수동 정규화 ROI (홈/어웨이 스코어), 문자 OCR, 인식 실패/가림을 unknown으로 보존, 2개 연속 샘플의 일치 이후에만 변화 발행, 타임스탬프 기준 증거 클립 + SHA256 및 재디코딩 검증. Phase0 ReplayAdapter/CameraAdapter 재사용.
- `scripts/phase1_video.py` : 보정용 영상, 독립 새 렌더 holdout, 권한 확인 replay/camera, 기존 렌더 replay, 수동 주석 평가 CLI. 숫자 인식만, 선수/세트/로테이션/기술 동작 추론 금지.
- `vision_bridge.swift` : AVFoundation 카메라 권한 조회 전용 모드와 후보 Apple Vision OCR. SDK 빌드 및 정적 권한 조회는 성공했지만 이 런타임에서 OCR API 오류 및 별도로 허용된 통제 픽셀 진단에서 숫자 ROI 실패가 있어 OCR 기본값으로 채택하지 않았다.
- 2026-12-10 14:05 KST AVFoundation authorizationStatus(.video) = `denied` ([실측](camera-authorization.json)). 장치 개방/녹화/전송은 하지 않음. Phase0 OpenCV 접근 실패와 일치. 원인이 사용자/호스트 애플리케이션의 macOS 개인정보 권한 거부인 것은 확인했으나, 정확히 어떤 호스트 항목을 사용자 설정에서 허용해야 하는지는 시스템 설정 화면 확인 필요. OS 권한 우회/reset/임의 변경 없음.

**권한 해제는 사용자만 진행:** Apple 메뉴 → 시스템 설정 → 개인정보 보호 및 보안 → 카메라 → 실제 실행하는 앱(터미널/호스트 앱)에 대해서만 접근 허용. 그 앱을 종료 후 다시 열고 권한 조회 재실행. 해당 앱이 목록에 없거나 여전히 거부되는 경우 직접 촬영 및 사용 권한이 있는 점수판 영상 파일로 진행한다. [Apple 공식 카메라 접근 안내](https://support.apple.com/guide/mac-help/control-access-to-your-camera-mchlf6d108da/mac). 카메라 접근 허용은 영상 데이터 처리·보관에 대한 피사체/권리자 동의와 별개다. 실제 데이터는 외부 API로 전송하지 않는다.

## 무료 OCR 버전, 라이선스, 재현

본 환경에서 **tesserocr 2.13.0** (MIT), Tesseract **5.5.4**, Leptonica **1.87.0**, Pillow **13.0.0**이 실제 import/실행됨. Tesseract LSTM OCR에 공식 [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast)의 `eng.traineddata` 사용(약 4.1 MB, Apache-2.0; [라이선스 원문](TESSDATA_LICENSE.txt)), [tesserocr 릴리스](https://github.com/sirfz/tesserocr/releases/tag/v2.13.0). 프로젝트 로컬 `.models/tesseract/`에만 보관. 공개 패키지와 모델 다운로드 외 모든 OCR 프레임 처리 오프라인, 유료 사용 없음. OCR 모델의 SHA256을 실행 시 검사하며 불일치는 실패 처리한다.

```sh
# 설치 및 모델이 없는 신규 환경에서만
.venv/bin/python -m pip install tesserocr==2.13.0
mkdir -p .models/tesseract
curl --fail -L https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/eng.traineddata -o .models/tesseract/eng.traineddata
curl --fail -L https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/LICENSE -o .models/tesseract/LICENSE
echo '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2  .models/tesseract/eng.traineddata' | shasum -a 256 -c

# 별개 독립 렌더 영상, 정답은 평가에서만 접근
.venv/bin/python -m scripts.phase1_video --calibration --out artifacts/run-phase1-calibration
.venv/bin/python -m scripts.phase1_video --holdout --out artifacts/run-phase1-video
# 기 저장 동일 렌더 자산 그대로 테스트: 합성 표시 유지
.venv/bin/python -m scripts.phase1_video --controlled-replay docs/evaluation/phase1-video/holdout/holdout.mp4 --home-roi 0.145,0.075,0.22,0.216 --away-roi 0.635,0.075,0.22,0.216 --labels docs/evaluation/phase1-video/holdout/labels.json --out artifacts/run-phase1-render-replay
.venv/bin/python -m unittest discover -s tests -p test_vision_phase1.py -v
.venv/bin/python -m scripts.phase1_video --camera-status --out artifacts/run-phase1-camera-status
```

실제 source가 허가되면 **영상에서 직접 스코어 위치를 확인해 ROI**를 지정하고, 아래 명령의 경로/ROI를 실제 값으로 교체한다(아래 ROI는 예시일 뿐 실경기에서 검증 안 됨). 수동 독립 주석 파일 형식: `[{"timestamp_ms":0,"home":0,"away":0}, ...]`; 시간 오름차순, 실제 스코어 변경 시점 주석. 카메라에서는 허용 상태/피사체 동의 확인 후 최대 300초(기본 20초) 처리. **카메라 촬영 권한을 높이거나 자동 획득하는 코드 없음.**

```sh
.venv/bin/python -m scripts.phase1_video --replay /path/to/authorized.mp4 --consent \
  --home-roi 0.1,0.1,0.2,0.15 --away-roi 0.7,0.1,0.2,0.15 \
  --labels /path/to/annotations.json --out artifacts/run-phase1-authorized
.venv/bin/python -m scripts.phase1_video --camera 0 --consent --seconds 20 \
  --home-roi 0.1,0.1,0.2,0.15 --away-roi 0.7,0.1,0.2,0.15 \
  --out artifacts/run-phase1-camera
```

## 실측 (2026-12-10)

Apple M2/macOS, Python 3.14.6, 864×480, 10 FPS, 200ms 샘플 간격. Phase0 동일 폰트 템플릿 검증과 달리, OCR 훈련 모델은 외부 공식 가중치이며 시험 숫자는 별도 Pillow 폰트 렌더. 보정 Arial Bold (밝은 문자/어두운 배경), 별개 holdout Georgia Bold (어두운 문자/밝은 배경), 별도 점수 시퀀스와 약한 원근, blur, 밝기 변화, 고의 가림 포함. 초기 진단에서 SINGLE_WORD + 숫자 whitelist가 낮은 confidence로 전부 실패(7/7 FN 및 25/25 FN; 당시 렌더는 Times New Roman Bold/다른 시퀀스). [실패 결과](diagnostics/) 보존. 이 후 단일 행 인식+숫자 문자열 사후 검증으로 바꾸고 **Georgia Bold 새 holdout** 결과를 사용했다. 완전히 독립된 실제 경기 도메인 시험은 아님.

| 항목 | 보정 | 새 holdout |
|---|---:|---:|
| 실제 디코딩 프레임 / 샘플 |126 / 63|450 / 225|
| 주석 관찰 수 (초기 스코어 포함) |7|25|
| TP/FP/FN |7 / 0 / 0|20 / 0 / 5|
| Precision / Recall |100% / 100%|100% / 80%|
| 샘플 Unknown |0|51|
| 미디어 감지 지연 p50 / p95 |200 / 200 ms|200 / 600 ms|
| OCR 처리 p50 / p95 |2.67 / 3.88 ms|3.40 / 4.80 ms|
| 유효 이벤트 프레임 처리 p50 / p95 |6.83 / 7.76 ms|8.97 / 11.73 ms|
| 전체 오프라인 처리 |0.309s|1.102s|
| 근거 클립 재디코딩/해시 확인 |7|20|

정답 시점 이후 1.5초 창 내 동일 점수쌍 1:1 매칭. 25건 중 초기 스코어 1건 포함; 5건 미검출은 홈이 0 또는 4일 때의 특정 글자 인식 불능. 가림 6샘플, 비숫자/범위 밖 45샘플로 총 51샘플을 unknown으로 남겼다. 잘못된 점수/선수·기술 동작 자동 추론 없음. 이벤트가 miss된 경우 analytics는 단일점수 전이만 카운트하고 불연속 구간 기록.

- [보정 평가](calibration/evaluation.json), [holdout 평가](holdout/evaluation.json) (미검출/오류/시간/매칭 원문)
- [holdout 원본](holdout/holdout.mp4), [별도 정답 주석](holdout/labels.json), [파이프라인](holdout/pipeline.json), [근거 클립](holdout/clips/) (20개 전체와 연결되는 digest)
- 동일 저장 MP4를 독립 재실행한 [repeat 실측](repeat/metrics.json): TP20/FP0/FN5 및 200/600ms 미디어 감지 지연 그대로, 동시 작업 환경에서 OCR p50/p95 10.04/44.57ms·전체 4.902s(처리 시간은 시스템 부하에 따라 변동).
- [테스트 기록](tests.log): 7/7 통과 (실제 OCR 및 영상 처리 통합 테스트 포함; fake camera는 권한 가드 wiring test만)
- 본 성능은 로컬 합성 영상 배치 처리의 결과이고 실제 live wall-clock end-to-end 지연은 **미측정**. 실제 피사체, 경기 영상의 폰트 혼용/가변 화면/관중 가림/흔들림/조명/실전 FPS/VFR는 미검증. 보정/holdout의 속도 및 인식률로 실제 성능을 주장하지 않는다.

## 입력 provenance와 범위

공통 이벤트 `source_kind=replay|camera`, `content_kind=synthetic|consented`, 추가 파이프라인 측정 `input_kind=controlled_video|authorized_video|authorized_live_camera`. 수동으로 권리가 확인된 실전 영상도 영상 출처에 대한 운영자 진술이며 독립 검증을 자동 대체하지 않는다. 이 모듈은 합성 이벤트를 생성/실제 영상으로 위장하지 않는다: 렌더 fixture조차 실프레임 OCR 후 이벤트를 발행한다. 별도 acceptance fixture/simulation event는 학습·모델 입력 조건으로만 기록해야 한다. 비디오가 없는 경우 근거 영상 생성/실제 인식 성공으로 처리하지 않는다.

## P0-1 게이트

**렌더 holdout 기술 검증 성공(부분 Go), 실제 경기/직접 촬영 성능 게이트 보류.** 실제 검증을 위해 사용자에게 카메라 권한·피사체/영상 처리 동의 및 권한이 확보된 점수판 영상, 최소 20개 독립 라벨이 필요하다. 원본·클립 보관 권리 및 접근 통제 확인 후 실제 영상 정밀도/재현율·라이브 지연을 별도로 측정해야 한다. 현 단계에서 영상 알고리즘을 제한된 스코어 관찰로 유지하되 CREWUS의 전체 제품을 스코어 분석으로 축소하지 않는다.
