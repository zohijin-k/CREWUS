# 데이터/모델/의존성 사용 권한
- 영상 및 정답: 코드로 직접 생성한 고정 숫자판 MP4, 외부 방송/음원/선수 개인정보 없음. 공개 방송 다운로드, 권한 우회, 외부 영상 재배포 없음. 실제 경기 영상 권리는 미확보.
- 숫자 인식: OpenCV의 Hershey 글꼴 렌더 + 이미지 template matching, 외부 학습 모델 가중치 없음. 동일 생성 글꼴을 인식 template로 사용했으므로 강한 편향이 있다. OpenCV 자체 Apache-2.0, Python 패키징 MIT, wheel FFmpeg LGPL-2.1 등 제3자 구성 요소는 배포 전 검토. https://pypi.org/project/opencv-python-headless/
- Deep Agents 0.7.48 MIT: https://pypi.org/project/deepagents/ ; SDK API https://docs.langchain.com/oss/python/deepagents/overview ; approval https://docs.langchain.com/oss/python/deepagents/human-in-the-loop
- Qwen2.5-1.5B-Instruct Q4_K_M, Ollama `qwen2.5:1.5b`, digest prefix 65ec06548149, model blob sha256 183715c435899236895da3869489cc30ac241476b4971a20285b1a462818a5b4. Apache-2.0 확인: https://ollama.com/library/qwen2.5:1.5b 및 https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct. 다운로드 성공 및 로컬 모델 loader license 확인. 모델 파일 포함 재배포 안 함.
- 상용 API 키 없음: cloud model execution blocked. 서비스에 적용할 모델의 데이터 처리 조건/비용/약관은 미검증. 로컬 실험은 실제 선수 데이터 미사용.
- 참고 후보 clip_maker/Volleylitics, 공공 데이터: 코드/가중치/자료 권리 검증을 완료하지 않아 사용하지 않음.
- 설치 패키지 및 정확한 버전: ../../requirements.lock. 상용 배포 전 모든 transitive license 및 NOTICE 검토 필요.

## Phase 5 · 해커톤에서 추가된 항목 (2026-12-11 확인)
- 실제 경기 영상: [2017 대학배구리그] 170909 경남과기대vs인하대, 저작자 KUSF SPORT(한국대학스포츠협의회), Wikimedia Commons 게시본, **CC BY 3.0 Unported** (https://creativecommons.org/licenses/by/3.0/). 두 구간(각 10분)을 추출해 음성을 제거하고 재인코딩했다. 영상과 클립은 Git에 넣지 않고 외부에 공개하지 않는다. 분석은 팀 단위 점수판 표시에 한정하며 선수 개인 식별·개인정보 처리는 하지 않는다. 공개 시에는 저작자·출처·라이선스·수정 사실 표기와 제3자 권리(인격권 등) 검토가 따로 필요하다. 상세: [phase5-video/README.md](phase5-video/README.md).
- 권한을 확인하지 못한 다른 경기 영상(실업배구 중계 포함)은 내려받거나 분석하지 않았다. 실업배구 경기 영상은 확보하지 못했다.
- 점수판 OCR: Tesseract 5.5.4 (Apache-2.0), 공식 tessdata_fast `eng.traineddata` (Apache-2.0, SHA-256 `7d4322bd…70b2`를 실행 시 검사), tesserocr 2.13.0 (MIT). 모델 파일은 `.models/`에만 두고 재배포하지 않는다.
- 판단 모델: Ollama `qwen3:8b` (ID `500a1f067a9f`, Q4_K_M, 8.2B), `qwen3:4b`, `qwen3:4b-instruct`. Ollama가 표시하는 라이선스는 Apache-2.0. 모델 파일은 재배포하지 않는다. 모든 추론은 이 기기의 loopback 서버에서 실행했고 원격 전송은 없다.
- 원격 모델 API(Groq, Gemini 등): 키 없음, 호출 0건, 비용 0원. 약관·데이터 처리 조건은 실제 사용 전에 사용자가 확인해야 한다.
- LangSmith: 연결하지 않았다. 실행 기록은 로컬 구조화 기록이다.
- 시연 팀 데이터(수원특례시청, 포항시체육회 이름을 쓴 일정·선수·기록·지식)는 전부 **가상 시연 데이터**다. 실제 팀이 제공한 자료가 아니며 실제 선수 정보가 없다.
- 화면 점검용 브라우저: 이 기기에 설치된 Google Chrome을 headless로 실행(배포물에 포함하지 않음).
