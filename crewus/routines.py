"""Proactive routines: which work the single CREWUS agent starts on which event or schedule.

Pure definitions. The durable scheduler lives in `crewus.team` (SQLite jobs with unique
dedupe keys, leases for restart recovery, cancellation). Six work domains are areas of ONE
agent's job; they are not separate agents or chatbots.
"""
from __future__ import annotations

DOMAINS = {
    'match_prep': '경기 준비',
    'live_support': '실시간 경기 지원',
    'post_match': '경기 사후 분석',
    'training': '훈련 설계 및 관리',
    'player_management': '선수 개인 매니징',
    'team_operations': '팀 운영 지원',
}

# routine -> (domain, capabilities used, Korean label)
ROUTINES = {
    'opponent_check': ('match_prep', ['performance_analyst'], '상대 자료 확인'),
    'prematch_brief': ('match_prep', ['performance_analyst', 'team_manager'], '감독 경기 전 브리핑'),
    'player_prep': ('match_prep', ['performance_analyst', 'position_coach_assistant'], '선수별 준비 자료'),
    'live_window': ('live_support', ['video_analyst', 'performance_analyst'], '경기 중 변화 근거 준비'),
    'postmatch_review': ('post_match', ['performance_analyst'], '경기 사후 분석'),
    'training_plan': ('training', ['position_coach_assistant', 'team_manager'], '다음 훈련 개선안'),
    'training_task': ('training', ['position_coach_assistant'], '선수 훈련 과제'),
    'task_check': ('player_management', ['team_manager'], '훈련 과제 결과 확인'),
    'skill_refresh': ('player_management', ['performance_analyst'], '선수 기량 갱신'),
    'prep_review': ('player_management', ['position_coach_assistant'], '코치 피드백 반영 재검토'),
    'video_intake': ('post_match', ['video_analyst'], '영상 분석 시작'),
    'schedule_change': ('team_operations', ['team_manager'], '일정 변경 영향 확인'),
    'knowledge_conflict': ('team_operations', ['team_manager'], '감독·코치 지식 충돌 검토'),
    'player_question': ('player_management', ['position_coach_assistant'], '선수 질문 전달'),
    'outcome_followup': ('player_management', ['position_coach_assistant', 'team_manager'], '훈련 결과 반영'),
}

HOUR = 3600.0
# trigger kind -> list of (routine, anchor, offset seconds). anchor 'now' = trigger time, 'start' = match start.
TRIGGERS = {
    # Order matters for equal due times: player material is prepared before the director brief summarizes it.
    'match_scheduled': [('opponent_check', 'now', 0), ('player_prep', 'start', -24 * HOUR), ('prematch_brief', 'start', -24 * HOUR),
                        ('live_window', 'start', 0)],
    'match_rescheduled': [('schedule_change', 'now', 0), ('opponent_check', 'now', 0), ('player_prep', 'start', -24 * HOUR), ('prematch_brief', 'start', -24 * HOUR),
                          ('live_window', 'start', 0)],
    'match_cancelled': [('schedule_change', 'now', 0)],
    'match_started': [('live_window', 'now', 0)],
    # A final match changes the records behind other matches' preparation, so preps are re-checked too.
    'match_ended': [('postmatch_review', 'now', 0), ('training_plan', 'now', 0), ('skill_refresh', 'now', 0)],
    'stats_updated': [('skill_refresh', 'now', 0)],
    'video_registered': [('video_intake', 'now', 0)],
    'coach_feedback_changed': [('prep_review', 'now', 0)],
    'training_ended': [('task_check', 'now', 0)],
    # A coach-recorded result feeds the next preparation and, when unfinished, one follow-up item.
    'work_outcome_recorded': [('outcome_followup', 'now', 0)],
}
TRIGGER_KO = {'match_scheduled': '경기 일정 등록', 'match_rescheduled': '경기 일정 변경', 'match_cancelled': '경기 취소',
              'match_started': '경기 시작', 'match_ended': '경기 종료', 'stats_updated': '경기 기록 갱신', 'video_registered': '영상 등록',
              'coach_feedback_changed': '코치 피드백 변경', 'training_ended': '훈련 종료', 'work_outcome_recorded': '훈련 결과 기록'}
LEASE_SECONDS = 300.0
MAX_ATTEMPTS = 3


def planned_jobs(kind: str, *, now: float, match_start: float | None) -> list[tuple[str, float]]:
    """(routine, due_at) for a trigger. A due time already in the past runs at the next tick."""
    if kind not in TRIGGERS:
        raise ValueError('unknown trigger kind')
    out = []
    for routine, anchor, offset in TRIGGERS[kind]:
        if anchor == 'start' and match_start is None:
            raise ValueError('match start required')
        base = now if anchor == 'now' else match_start
        out.append((routine, max(now, base + offset) if anchor == 'start' else base + offset))
    return out
