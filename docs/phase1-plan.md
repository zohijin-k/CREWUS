# CREWUS Phase 1 실행 계획 (2026-12-10 KST)
- 기준: 초기 커밋 `d32be20`, 기획 원본, Phase 0 보고서 및 ADR 0001. 기존 결과 보존. 브랜드 시각 요소 미확정.
- 목표: P0 신뢰성·완결성을 검증한 최소 구현. P1 전 직무 기능 확장은 P0 게이트 전 미착수.

## 독립 작업
1. 영상: macOS AVFoundation 카메라 권한 확인·사용자 승인 요청, 기존 ScoreEvent 계약 유지, ROI 기반 일반 OCR 및 독립 통제 영상 평가, 실제 허가 영상/주석 입력 경로.
2. Agent: 강화된 모델 검토, 실제 Deep Agents SDK + structured result, scoped evidence/table validation, Phase 0 동일 7 fixture 및 별도 holdout, 실패를 모델 결과로 유지하고 guard와 분리. 로컬 모델과 외부 모델의 라이선스/비용/지연 구분.
3. Workflow: SQLite 팀/역할/서버 발행 인증, issue/event/evidence dedup, 상태+버전 승인, 재시작 내구성, 선수 제한 수신함과 후속 관찰, explicit/one-shot 기억.
4. 통합: loopback 전용 low-fidelity responsive PWA, 단일 실제 영상 replay→Agent→업무→사람 승인→선수 수신→followup 경로. 서버에 키만 유지, 합성/실제 provenance 표시, 실제 경기 성능 및 production auth 주장 금지.

## 필수 블로커
- 허가 영상/주석 또는 실제 촬영 가능한 카메라. 시스템 설정 권한 요청을 사용자에게 전달. 자동 우회 없음.
- 외부 모델 사용 권한/API 키는 사용자에게 요청, 채팅/로그/Git 저장 금지. 키 없이 로컬 모델 실험 진행. 외부 실제 데이터 전송은 별도 동의 필요.
- 7/7 엄격 판단과 holdout 품질, actual camera/consented video 측정, 승인 안전이 충족되기 전 Phase 2 unconditional Go 금지.
