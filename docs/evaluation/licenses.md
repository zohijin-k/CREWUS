# 데이터/모델/의존성 사용 권한
- 영상 및 정답: 코드로 직접 생성한 고정 숫자판 MP4, 외부 방송/음원/선수 개인정보 없음. 공개 방송 다운로드, 권한 우회, 외부 영상 재배포 없음. 실제 경기 영상 권리는 미확보.
- 숫자 인식: OpenCV의 Hershey 글꼴 렌더 + 이미지 template matching, 외부 학습 모델 가중치 없음. 동일 생성 글꼴을 인식 template로 사용했으므로 강한 편향이 있다. OpenCV 자체 Apache-2.0, Python 패키징 MIT, wheel FFmpeg LGPL-2.1 등 제3자 구성 요소는 배포 전 검토. https://pypi.org/project/opencv-python-headless/
- Deep Agents 0.7.48 MIT: https://pypi.org/project/deepagents/ ; SDK API https://docs.langchain.com/oss/python/deepagents/overview ; approval https://docs.langchain.com/oss/python/deepagents/human-in-the-loop
- Qwen2.5-1.5B-Instruct Q4_K_M, Ollama `qwen2.5:1.5b`, digest prefix 65ec06548149, model blob sha256 183715c435899236895da3869489cc30ac241476b4971a20285b1a462818a5b4. Apache-2.0 확인: https://ollama.com/library/qwen2.5:1.5b 및 https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct. 다운로드 성공 및 로컬 모델 loader license 확인. 모델 파일 포함 재배포 안 함.
- 상용 API 키 없음: cloud model execution blocked. 서비스에 적용할 모델의 데이터 처리 조건/비용/약관은 미검증. 로컬 실험은 실제 선수 데이터 미사용.
- 참고 후보 clip_maker/Volleylitics, 공공 데이터: 코드/가중치/자료 권리 검증을 완료하지 않아 사용하지 않음.
- 설치 패키지 및 정확한 버전: ../../requirements.lock. 상용 배포 전 모든 transitive license 및 NOTICE 검토 필요.
