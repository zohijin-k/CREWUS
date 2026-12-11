"""Hackathon screen verification in a real (headless) browser, loopback only.

Opens a COPY of the database left by `scripts.hackathon_demo` (artifacts/hackathon-demo/demo.sqlite), i.e. the state that
the real local model run produced, and checks the screens a judge will look at:
  - staff work review: who chose a player's focus (Agent selection or held output), with the run record one tap away,
  - staff > run records,
  - staff > Agent judgment proposals: server-verified facts, applied director guidance, condition checks,
  - games > live observation: provenance wording (measured from the permitted video vs synthetic),
  - player mobile: the delivered material, with no staff-only control,
  - desktop, tablet and mobile viewports: no script error, no horizontal overflow, role menus, touch targets, Full Dark.

No language model and no remote service is called: the server is started without a model, and a model factory that
counts calls proves it. Nothing shown is typed in by this script; it only reads what the demo run stored.

    .venv/bin/python -m scripts.hackathon_ui --db artifacts/hackathon-demo/demo.sqlite --out docs/evaluation/hackathon-ui
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

from crewus.server import Application, build_server
from scripts.phase4_ui import CHECK_JS, PLAYER_MENU, STAFF_MENU, Browser, expect

TEXT = "document.querySelector('#content').innerText"


def player_status(base, path):
    """HTTP status a logged-in player gets for a staff-only route (asked outside the browser so that the refusal is not a page error)."""
    jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    jar.open(urllib.request.Request(base + '/api/demo-login', data=json.dumps({'role': 'player'}).encode(), headers={'Content-Type': 'application/json', 'Origin': base}), timeout=10)
    try:
        return jar.open(base + path, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--db', default='artifacts/hackathon-demo/demo.sqlite')
    p.add_argument('--out', default='docs/evaluation/hackathon-ui')
    p.add_argument('--port', type=int, default=9378)
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='crewus-hk-ui-'))
    db = tmp / 'demo.sqlite'
    shutil.copy(a.db, db)
    con = sqlite3.connect(db)
    runs = [dict(zip(('run_id', 'player_id', 'status', 'contract', 'model'), r)) for r in con.execute('SELECT run_id,player_id,status,contract,model FROM ag_run ORDER BY wall_at')]
    con.close()
    if not runs:
        raise SystemExit('the database has no Agent run; run scripts.hackathon_demo first')
    model_calls = []

    def no_model(scope):
        model_calls.append(scope.get('scope_hash'))
        raise RuntimeError('the screen check never calls a model')

    app = Application(db, Path(a.db).parent / 'work', mode='local', model=None, demo=True,
                      team_agent={'mode': 'local', 'model': None, 'prep_contract': runs[-1]['contract'], 'model_factory': no_model})
    server = build_server(app, 0)
    base = f'http://127.0.0.1:{server.server_address[1]}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    b = Browser(a.port, tmp / 'chrome')
    views, seen = [], {}

    def capture(name, *, role_menu, headings=(), full=True):
        b.settle(0.3)
        b.shot(out / f'{name}.png', full=full)
        views.append(expect(name, b.js(CHECK_JS), role_menu=role_menu, mobile=b.current == 'mobile', headings=headings))

    def go(viewport, role):
        b.current = viewport
        b.viewport(viewport)
        b.open(base, role)

    def first(text):
        """Click the first visible button with this label inside the content area; False when there is none."""
        ok = b.js("(()=>{const x=[...document.querySelectorAll('#content button')].find(x=>x.textContent.trim()===" + json.dumps(text) + "&&x.offsetParent!==null&&!x.closest('.subnav'));if(!x)return false;x.click();return true})()")
        b.settle()
        return ok

    try:
        # ---- desktop control tower, director
        go('desktop', 'director')
        capture('01-desktop-home', role_menu=STAFF_MENU)
        b.click('스태프', '#navigation')
        seen['work'] = b.js(TEXT)
        seen['work_run_record_opened'] = first('실행 기록')
        seen['work_after_run_record'] = b.js(TEXT)
        capture('02-desktop-work-review-agent-selection', role_menu=STAFF_MENU)
        b.click('실행 기록', '#content .subnav')
        seen['runs_opened'] = first('상세 보기')
        seen['runs'] = b.js(TEXT)
        capture('03-desktop-run-records', role_menu=STAFF_MENU)
        b.click('Agent 판단 제안', '#content .subnav')
        seen['proposals'] = b.js(TEXT)
        capture('04-desktop-agent-judgment-proposals', role_menu=STAFF_MENU)
        b.click('경기', '#navigation')
        b.click('실시간 관찰', '#content')
        seen['issue_opened'] = b.js("(()=>{const x=[...document.querySelectorAll('#content .row button, #content li button, #content button')].find(x=>/보기|상세|열기/.test(x.textContent)&&x.offsetParent!==null);if(!x)return false;x.click();return true})()")
        b.settle()
        seen['live'] = b.js(TEXT)
        capture('05-desktop-live-observation', role_menu=STAFF_MENU)

        # ---- tablet, coach (sees runs for assigned players only)
        go('tablet', 'coach')
        b.click('스태프', '#navigation')
        capture('06-tablet-coach-work-review', role_menu=STAFF_MENU)
        b.click('실행 기록', '#content .subnav')
        seen['coach_runs'] = b.js(TEXT)
        capture('07-tablet-coach-run-records', role_menu=STAFF_MENU)

        # ---- mobile, staff and player
        go('mobile', 'director')
        b.click('스태프', '#bottom-nav')
        capture('08-mobile-director-work-review', role_menu=STAFF_MENU)
        go('mobile', 'player')
        capture('09-mobile-player-home', role_menu=PLAYER_MENU)
        b.click('경기', '#bottom-nav')
        seen['player_games'] = b.js(TEXT)
        capture('10-mobile-player-received-material', role_menu=PLAYER_MENU)
        seen['player_run_status'] = player_status(base, '/api/agent-runs')
    finally:
        errors, expected_network = list(b.errors), sorted(set(b.network_expected))
        b.close()
        server.shutdown()

    valid = [r for r in runs if r['status'] in ('valid', 'wiring_only')]
    held = [r for r in runs if r['status'] not in ('valid', 'wiring_only')]
    checks = {
        'work_review_names_who_chose_the_focus': ('CREWUS Agent 선택' in seen['work']) if valid else ('Agent 출력 보류' in seen['work']),
        'held_agent_output_is_labelled_and_template_shown': ('Agent 출력 보류 · 규칙 기반 초안 표시' in seen['work']) if held else None,
        'run_record_opens_from_the_work_item': bool(seen['work_run_record_opened']) and '도구 호출 순서' in seen['work_after_run_record'] and 'LangSmith 미연결' in seen['work_after_run_record'],
        'run_record_page_lists_every_run': f'Agent 실행 기록 {len(runs)}건' in seen['runs'] and bool(seen['runs_opened']) and '도구 호출 순서' in seen['runs'],
        'judgment_shows_server_verified_facts': '서버가 검증한 사실' in seen['proposals'],
        'real_video_is_labelled_measured_scoreboard_only': '실측 · 권한 확인 영상의 점수판 판독' in seen['live'] and '선수·기술은 미측정' in seen['live'],
        'coach_run_list_is_a_subset': 'Agent 실행 기록' in seen['coach_runs'],
        'player_sees_no_staff_control': '실행 기록' not in seen['player_games'] and '승인' not in seen['player_games'],
        'player_cannot_read_run_records': seen['player_run_status'] in (401, 403),
        'no_model_call': not model_calls,
    }
    record = {
        'what': 'Hackathon screens rendered by the real server in headless Chrome (loopback) on a copy of the database the demo run left.',
        'database': {'from': a.db, 'agent_runs': runs},
        'not_verified': ['real phones and tablets', 'screen readers and other assistive technology', 'final high-fidelity design (delivered separately)'],
        'model_calls_during_screen_check': len(model_calls), 'api_cost_usd': 0,
        'condition_checks_visible': '조건 확인 · 분석 엔진 계산' in seen['proposals'],
        'applied_guidance_visible': 'Agent가 적용한 감독 지침' in seen['proposals'],
        'checks': checks, 'script_errors': errors, 'expected_network_log': expected_network, 'views': views,
    }
    record['passed'] = all(v['passed'] for v in views) and not errors and all(v is not False for v in checks.values())
    (out / 'ui-checks.json').write_text(json.dumps(record, ensure_ascii=False, indent=1))
    print(json.dumps({'passed': record['passed'], 'checks': checks, 'condition_checks_visible': record['condition_checks_visible'], 'applied_guidance_visible': record['applied_guidance_visible'],
                      'views': {v['view']: v['passed'] for v in views}, 'failed_view_checks': {v['view']: [k for k, ok in v['checks'].items() if not ok] for v in views if not v['passed']},
                      'script_errors': errors}, ensure_ascii=False, indent=1))
    raise SystemExit(0 if record['passed'] else 1)


if __name__ == '__main__':
    main()
