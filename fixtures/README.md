# 테스트 데이터
`python -m crewus.vision`은 제작자가 직접 만든 숫자 점수판 MP4(외부 저작물/선수 영상/음원 없음)와 별도 정답 타임스탬프 JSON을 `fixtures/generated`에 생성한다. 실영상 디코딩 및 프레임 인식을 검증하지만 경기 촬영 데이터는 아니며 synthetic/replay 표시를 유지한다. 0:0 baseline 포함 25개 label, 같은 포맷의 템플릿 기반 controlled test라 독립 경기 정확도를 주장할 수 없다. 재배포에 제3자 영상 권한이 필요하지 않다. consented footage는 권한 확인 후 로컬 경로로만 제공. 실제 경기/선수 영상은 저장소에 넣지 않는다.
