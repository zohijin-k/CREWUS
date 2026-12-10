"""Synthetic demo season for the loopback demo team (Phase 3). Fictional opponents and pseudonymous
players; every number below is invented test data, labelled `demo_fixture` wherever it is stored.
Nothing here is a real match, team or athlete."""

FINAL_MATCHES = (('demo-match-1', '상대 A', 21), ('demo-match-2', '상대 B', 14), ('demo-match-3', '상대 C', 7))
NEXT_MATCH = ('상대 D', 3)  # opponent, days ahead of the virtual clock start

_LINES = {
    # player: {match: {skill: {outcome: count}}}
    'player': {  # 선수 A, OH: reception drops in the latest match
        'demo-match-1': {'reception': {'perfect': 8, 'positive': 7, 'ok': 5, 'negative': 3, 'error': 2},
                         'attack': {'kill': 10, 'in_play': 8, 'error': 3, 'blocked': 2}, 'serve': {'ace': 1, 'in_play': 14, 'error': 2}},
        'demo-match-2': {'reception': {'perfect': 7, 'positive': 7, 'ok': 6, 'negative': 3, 'error': 2},
                         'attack': {'kill': 11, 'in_play': 7, 'error': 2, 'blocked': 2}, 'serve': {'ace': 0, 'in_play': 15, 'error': 3}},
        'demo-match-3': {'reception': {'perfect': 4, 'positive': 5, 'ok': 7, 'negative': 5, 'error': 4},
                         'attack': {'kill': 10, 'in_play': 8, 'error': 3, 'blocked': 1}, 'serve': {'ace': 1, 'in_play': 13, 'error': 2}},
    },
    'player2': {  # 선수 B, OH: attack efficiency drops in the latest match
        'demo-match-1': {'reception': {'perfect': 6, 'positive': 6, 'ok': 5, 'negative': 2, 'error': 1},
                         'attack': {'kill': 13, 'in_play': 6, 'error': 2, 'blocked': 1}, 'serve': {'ace': 2, 'in_play': 12, 'error': 3}},
        'demo-match-2': {'reception': {'perfect': 6, 'positive': 7, 'ok': 4, 'negative': 2, 'error': 1},
                         'attack': {'kill': 12, 'in_play': 7, 'error': 2, 'blocked': 2}, 'serve': {'ace': 1, 'in_play': 14, 'error': 2}},
        'demo-match-3': {'reception': {'perfect': 7, 'positive': 6, 'ok': 4, 'negative': 2, 'error': 1},
                         'attack': {'kill': 8, 'in_play': 7, 'error': 5, 'blocked': 4}, 'serve': {'ace': 2, 'in_play': 12, 'error': 4}},
    },
    'player3': {  # 선수 C, L: stable
        'demo-match-1': {'reception': {'perfect': 9, 'positive': 6, 'ok': 3, 'negative': 1, 'error': 1}, 'dig': {'success': 12, 'error': 3}},
        'demo-match-2': {'reception': {'perfect': 8, 'positive': 7, 'ok': 3, 'negative': 1, 'error': 1}, 'dig': {'success': 13, 'error': 2}},
        'demo-match-3': {'reception': {'perfect': 9, 'positive': 7, 'ok': 2, 'negative': 1, 'error': 1}, 'dig': {'success': 14, 'error': 2}},
    },
}
STAT_LINES = tuple((player, match, skill, outcome, count)
                   for player, matches in _LINES.items() for match, skills in matches.items()
                   for skill, outcomes in skills.items() for outcome, count in outcomes.items())

KNOWLEDGE = (
    {'author_id': 'director', 'author_role': 'director', 'kind': 'philosophy', 'scope_type': 'team', 'scope_id': 'team', 'persistence': 'standing',
     'visibility': 'team_staff', 'topic': 'reception', 'stance': 'emphasize', 'text': '리시브가 흔들리면 서브 공략보다 첫 패스 안정에 먼저 집중한다.'},
    {'author_id': 'director', 'author_role': 'director', 'kind': 'team_principle', 'scope_type': 'team', 'scope_id': 'team', 'persistence': 'standing',
     'visibility': 'team_staff', 'text': '경기 전 자료는 한 화면, 핵심 세 가지로 전달한다.'},
    {'author_id': 'coach', 'author_role': 'coach', 'kind': 'coaching_method', 'scope_type': 'position', 'scope_id': 'OH', 'persistence': 'standing',
     'visibility': 'team_staff', 'topic': 'reception', 'stance': 'emphasize', 'text': 'OH 리시브: 서버가 토스하는 순간 무게중심을 낮추고 첫 발을 공 쪽으로 뗀다.'},
    {'author_id': 'coach', 'author_role': 'coach', 'kind': 'player_note', 'scope_type': 'player', 'scope_id': 'player', 'persistence': 'standing',
     'visibility': 'team_staff', 'topic': 'reception', 'stance': 'emphasize', 'text': '선수 A는 플로터 서브에 반응이 늦다. 준비 자세를 반 박자 빨리 잡는다.'},
    {'author_id': 'coach2', 'author_role': 'coach', 'kind': 'player_note', 'scope_type': 'player', 'scope_id': 'player2', 'persistence': 'standing',
     'visibility': 'team_staff', 'topic': 'attack', 'stance': 'emphasize', 'text': '선수 B는 블로커 손을 보고 터치아웃과 연타를 섞는다. 강타만 고집하지 않는다.'},
    {'author_id': 'director', 'author_role': 'director', 'kind': 'opponent_note', 'scope_type': 'opponent', 'scope_id': '상대 D', 'persistence': 'standing',
     'visibility': 'team_staff', 'text': '상대 D는 짧은 플로터 서브로 OH 앞 공간을 노린다.'},
    {'author_id': 'coach', 'author_role': 'coach', 'kind': 'player_note', 'scope_type': 'player', 'scope_id': 'player', 'persistence': 'standing',
     'visibility': 'private', 'text': '개인 면담 메모(비공개): 최근 자신감이 떨어졌다고 말함.'},
)
GOALS = ({'player_id': 'player', 'metric': 'reception_positive_rate', 'text': '리시브 효율 55% 이상 회복', 'proposed_by': 'coach'},)
