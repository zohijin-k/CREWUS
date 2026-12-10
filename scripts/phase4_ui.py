"""Phase 4 screen verification in a real (headless) browser, loopback only.

Starts the demo server on a temporary database, drives Chrome through the DevTools protocol and, for the
player mobile app, staff mobile app, tablet control tower and desktop control tower, records:
  - a screenshot,
  - machine checks: no script error, no horizontal overflow, the six role menus, at most three points per
    summary card, touch targets, graphs present, Full Dark default and Full Light,
  - live refresh: a record corrected over the API changes the open graph without a reload.

Data: synthetic demo season only. The one Agent-judgment screen uses a SCRIPTED model reply (contract
wiring, declared in the record); it shows how a phase4-staff-v4 judgment is displayed, never model quality.
No language model and no remote service is called. Chrome runs with background networking disabled.

    .venv/bin/python -m scripts.phase4_ui --out docs/evaluation/phase4-ui
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import tempfile
import threading
import time
import urllib.request
from hashlib import sha256
from pathlib import Path

from langchain_core.messages import AIMessage
from websockets.sync.client import connect

from crewus import judgment as J
from crewus.agent import ScriptedModel
from crewus.decision import decide
from crewus.domain import ScoreEvent, digest
from crewus.server import Application, build_server
from crewus.team import TeamOps
from crewus.workflow import Workflow

ROOT = Path(__file__).resolve().parents[1]
CLIP = ROOT / 'docs/evaluation/sample-evidence.mp4'
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
VIEWPORTS = {'mobile': (390, 844, 3, True), 'tablet': (1024, 768, 2, True), 'desktop': (1440, 900, 1, False)}


def seed(db: Path, work: Path) -> dict:
    """Bring the demo team to a state where every Phase 4 screen has something real to show."""
    app = Application(db, work, mode='local', model=None, demo=True, prompt_version=J.PHASE4_V4)
    wf = Workflow(db, allow_test_decisions=True)
    t = TeamOps(wf)
    d = wf.demo_login('director')
    t.register_video(d, '상대 C전 전체 영상(합성)', 'synthetic', '자체 제작 합성 영상', match_id='demo-match-3')
    t.run_due(d)
    t.advance_clock(d, 48)
    prep = next(w for w in t.list_work(d) if w['routine'] == 'player_prep' and w['player_id'] == 'player')
    t.review_work(d, prep['work_id'], prep['version'], prep['payload_hash'], 'approved', 'ok')
    t.deliver_work(d, prep['work_id'], prep['version'], prep['payload_hash'])

    def ingest(source, scorers):
        path = work / source
        path.mkdir(parents=True, exist_ok=True)
        events, evidence, home, away = [], [], 0, 0
        for i, c in enumerate('_' + scorers):
            if c != '_':
                home, away = (home + 1, away) if c == 'H' else (home, away + 1)
            ev = ScoreEvent('demo-team', 'demo-match-next', source, 'replay', 'synthetic', 1000 + i * 1000, home, away, 0.93, digest(['demo-team', source, 'clip', i]))
            clip = path / f'e{i}.mp4'
            clip.write_bytes(CLIP.read_bytes() + bytes([i]))
            events.append(ev.to_dict())
            evidence.append({'evidence_id': ev.evidence_id, 'first_ms': ev.timestamp_ms - 100, 'last_ms': ev.timestamp_ms + 100, 'file': clip.name,
                             'sha256': sha256(clip.read_bytes()).hexdigest()})
        return wf.ingest({'events': events, 'evidence': evidence, 'unknown_observations': []}, d, artifact_dir=path, our_side='home')['issue_id'], path

    issue, _ = ingest('ui-a', 'HHAAAA')
    context = wf.context(d, issue)
    reply = {'fact_refs': ['F4'], 'reason': 'The opponent run in F4 matters for this coach.', 'coach_relation': 'calls_for_action', 'importance': 'high',
             'decision': 'action', 'staff_roles': ['video_analyst'], 'applied_preference_refs': [], 'draft': '상대 연속 득점 구간의 클립 타임라인을 스태프 검토용으로 준비합니다.'}
    script = ScriptedModel(responses=[AIMessage(content='', tool_calls=[{'name': 'get_observation', 'args': {}, 'id': 'r1'}]),
                                      AIMessage(content='', tool_calls=[{'name': 'get_coach_context', 'args': {}, 'id': 'r2'}]),
                                      AIMessage(content='', tool_calls=[{'name': 'StaffJudgment', 'args': reply, 'id': 'r3'}]), AIMessage(content='done')])
    result = decide(context, prompt_version=J.PHASE4_V4, model_instance=script)
    result['context_hash'] = context['context_hash']
    applied = wf.apply_decision(d, issue, result)
    guarded, path = ingest('ui-b', 'HAAAA')
    (path / 'e5.mp4').write_bytes(b'tampered')                       # evidence no longer matches its hash -> the server guard holds, no model call
    guard = app.run_decision(wf, d, guarded)
    wf.close()
    return {'app': app, 'scripted_judgment_applied': bool(applied.get('applied')), 'scripted_model_status': result['model_status'],
            'guard_outcome': guard['service_outcome'], 'guard_model_usage': guard.get('usage')}


class Browser:
    def __init__(self, port: int, profile: Path):
        self.proc = subprocess.Popen([CHROME, '--headless=new', f'--remote-debugging-port={port}', f'--user-data-dir={profile}', '--no-first-run',
                                      '--no-default-browser-check', '--disable-background-networking', '--disable-component-update', '--disable-sync',
                                      '--disable-extensions', '--disable-default-apps', '--remote-allow-origins=*', '--hide-scrollbars', 'about:blank'],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        target = None
        for _ in range(100):
            try:
                pages = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/json/list', timeout=1).read())
                target = next(p for p in pages if p['type'] == 'page')
                break
            except Exception:
                time.sleep(0.2)
        if target is None:
            raise RuntimeError('browser did not start')
        self.ws = connect(target['webSocketDebuggerUrl'], max_size=64 * 1024 * 1024).__enter__()
        self.n, self.errors, self.network_expected = 0, [], []
        for method in ('Page.enable', 'Runtime.enable', 'Log.enable'):
            self.send(method)

    def send(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({'id': self.n, 'method': method, 'params': params}))
        while True:
            msg = json.loads(self.ws.recv(timeout=30))
            if msg.get('method') == 'Runtime.exceptionThrown':
                self.errors.append(msg['params']['exceptionDetails'].get('text', 'exception') + ' ' + str(msg['params']['exceptionDetails'].get('exception', {}).get('description', ''))[:200])
            elif msg.get('method') == 'Log.entryAdded' and msg['params']['entry']['level'] == 'error':
                entry = msg['params']['entry']
                url = entry.get('url', '')
                # Expected and harmless: the logged-out shell asks /api/me (401), and no favicon file is shipped (404).
                expected = (url.endswith('/api/me') and '401' in entry['text']) or (url.endswith('/favicon.ico') and '404' in entry['text'])
                (self.network_expected if expected else self.errors).append(entry['text'][:160] + ' ' + url.split('127.0.0.1')[-1][:60])
            elif msg.get('method') == 'Runtime.consoleAPICalled' and msg['params']['type'] == 'error':
                self.errors.append('console.error')
            if msg.get('id') == self.n:
                if 'error' in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get('result', {})

    def js(self, expression):
        out = self.send('Runtime.evaluate', expression=expression, awaitPromise=True, returnByValue=True)
        if out.get('exceptionDetails'):
            raise RuntimeError(str(out['exceptionDetails'])[:400])
        return out['result'].get('value')

    def settle(self, seconds=0.5):
        time.sleep(seconds)
        for _ in range(60):
            if self.js("typeof state==='undefined'?true:!state.busy"):
                break
            time.sleep(0.1)
        time.sleep(0.25)

    def viewport(self, name):
        w, h, scale, mobile = VIEWPORTS[name]
        self.send('Emulation.setDeviceMetricsOverride', width=w, height=h, deviceScaleFactor=scale, mobile=mobile)
        self.send('Emulation.setTouchEmulationEnabled', enabled=mobile)

    def open(self, base, role, theme='dark'):
        self.send('Page.navigate', url=base + '/')
        self.settle(0.8)
        self.js(f"localStorage.setItem('crewus-theme',{json.dumps(theme)});fetch('/api/logout',{{method:'POST',credentials:'same-origin',headers:{{'Content-Type':'application/json'}},body:'{{}}'}})"
                f".then(()=>fetch('/api/demo-login',{{method:'POST',credentials:'same-origin',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{role:{json.dumps(role)}}})}})).then(r=>r.ok)")
        self.send('Page.navigate', url=base + '/')
        self.settle(1.0)

    def click(self, text, scope='body'):
        ok = self.js(f"(()=>{{const b=[...document.querySelectorAll({json.dumps(scope + ' button')})].find(x=>x.textContent.trim()==={json.dumps(text)}&&x.offsetParent!==null);if(!b)return false;b.click();return true}})()")
        if not ok:
            raise RuntimeError(f'button not found: {text}')
        self.settle()

    def shot(self, path: Path, full=True):
        w, h, scale, mobile = VIEWPORTS[self.current]
        if full:   # grow the viewport to the page so fixed bars (the mobile bottom menu) sit where a person sees them: at the bottom
            height = min(max(h, int(self.send('Page.getLayoutMetrics')['cssContentSize']['height'])), 6000)
            self.send('Emulation.setDeviceMetricsOverride', width=w, height=height, deviceScaleFactor=scale, mobile=mobile)
            time.sleep(0.3)
            height = min(max(h, int(self.send('Page.getLayoutMetrics')['cssContentSize']['height'])), 6000)
        else:
            height = h
        data = self.send('Page.captureScreenshot', format='png', clip={'x': 0, 'y': 0, 'width': w, 'height': height, 'scale': 1}, captureBeyondViewport=True)['data']
        path.write_bytes(base64.b64decode(data))
        if full:
            self.send('Emulation.setDeviceMetricsOverride', width=w, height=h, deviceScaleFactor=scale, mobile=mobile)
            time.sleep(0.2)

    def close(self):
        try:
            self.ws.close()
        finally:
            self.proc.terminate()
            self.proc.wait(timeout=10)


CHECK_JS = """(()=>{
 const vis=x=>x.offsetParent!==null;
 const buttons=[...document.querySelectorAll('#content button, #bottom-nav button, #navigation button')].filter(vis);
 const cards=[...document.querySelectorAll('#content .card')];
 return {theme:document.documentElement.dataset.theme,
  overflow_px:Math.max(0,document.documentElement.scrollWidth-window.innerWidth),
  top_menu:[...document.querySelectorAll('#navigation button')].filter(vis).map(b=>b.textContent),
  bottom_menu:[...document.querySelectorAll('#bottom-nav button')].filter(vis).map(b=>b.textContent),
  all_menu:[...document.querySelectorAll('#all-menu button')].map(b=>b.textContent),
  min_button_height:buttons.length?Math.min(...buttons.map(b=>Math.round(b.getBoundingClientRect().height))):null,
  max_points_in_a_card:cards.length?Math.max(...cards.map(c=>c.querySelectorAll('.points li').length)):0,
  cards:cards.length,charts:document.querySelectorAll('#content figure.chart svg').length,
  conclusion:(document.querySelector('#content .conclusion')||{}).textContent||null,
  headings:[...document.querySelectorAll('#content h2')].map(h=>h.textContent),
  text_length:document.querySelector('#content').innerText.length,
  bg:getComputedStyle(document.body).backgroundColor,accent:getComputedStyle(document.documentElement).getPropertyValue('--brand-power-blue').trim()};
})()"""

STAFF_MENU = ['홈', '선수단', '경기', '훈련', '일정', '스태프']
PLAYER_MENU = ['홈', '내 기량', '경기', '훈련', '일정', '스태프']
MOBILE_MAIN = ['홈', '경기', '일정', '스태프', '전체']


def expect(view, checks, *, role_menu, mobile, charts=0, headings=(), theme='dark'):
    result = {
        'no_horizontal_overflow': checks['overflow_px'] == 0,
        'six_role_menus': checks['all_menu'] == role_menu and (checks['bottom_menu'] == MOBILE_MAIN if mobile else checks['top_menu'] == role_menu),
        'at_most_three_points_per_card': checks['max_points_in_a_card'] <= 3,
        'touch_targets_at_least_44px': checks['min_button_height'] is None or checks['min_button_height'] >= 44,
        'graphs_present': checks['charts'] >= charts,
        'expected_sections': all(any(h in x for x in checks['headings']) for h in headings),
        'theme': checks['theme'] == theme and checks['bg'] == ('rgb(24, 24, 24)' if theme == 'dark' else 'rgb(255, 255, 255)'),
        'power_blue_token': checks['accent'].upper() == '#00B4FF',
    }
    return {'view': view, 'passed': all(result.values()), 'checks': result, 'observed': checks}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', default='docs/evaluation/phase4-ui')
    p.add_argument('--port', type=int, default=9377)
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='crewus-ui-'))
    state = seed(tmp / 'ui.sqlite', tmp / 'work')
    server = build_server(state['app'], 0)
    base = f'http://127.0.0.1:{server.server_address[1]}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    b = Browser(a.port, tmp / 'chrome')
    views = []

    def capture(name, *, role_menu, charts=0, headings=(), theme='dark', full=True):
        mobile = b.current == 'mobile'
        b.settle(0.3)
        b.shot(out / f'{name}.png', full=full)
        views.append(expect(name, b.js(CHECK_JS), role_menu=role_menu, mobile=mobile, charts=charts, headings=headings, theme=theme))

    def go(viewport, role, theme='dark'):
        b.current = viewport
        b.viewport(viewport)
        b.open(base, role, theme)

    try:
        # ---- player mobile app
        go('mobile', 'player')
        capture('01-player-mobile-home', role_menu=PLAYER_MENU, charts=1, headings=('내 기량', '경기 브리핑', '받은 자료'))
        b.click('전체', '#bottom-nav')
        b.click('내 기량', '#all-menu')
        capture('02-player-mobile-my-skills', role_menu=PLAYER_MENU, charts=5)
        b.js("document.querySelector('#content details.fold').open=true")
        capture('03-player-mobile-evidence-open', role_menu=PLAYER_MENU, charts=5, full=False)
        b.click('경기', '#bottom-nav')
        capture('04-player-mobile-games', role_menu=PLAYER_MENU, headings=('내 경기 준비 자료',))
        go('mobile', 'player', 'light')
        capture('05-player-mobile-home-light', role_menu=PLAYER_MENU, charts=1, theme='light')

        # ---- staff mobile app
        go('mobile', 'coach')
        capture('06-staff-mobile-home', role_menu=STAFF_MENU, charts=1, headings=('경기 브리핑', '먼저 볼 업무', '선수단 기량'))
        b.click('스태프', '#bottom-nav')
        capture('07-staff-mobile-work', role_menu=STAFF_MENU)

        # ---- tablet control tower
        go('tablet', 'director')
        capture('08-tablet-tower-home', role_menu=STAFF_MENU, charts=1, headings=('경기 브리핑', '선수단 기량'))
        b.click('선수단', '#navigation')
        b.click('선수단 그래프', '#content')
        capture('09-tablet-tower-squad-graph', role_menu=STAFF_MENU, charts=4, headings=('선수단 기량 그래프', '포지션 합산', '선수별 추이'))

        # ---- desktop control tower
        go('desktop', 'director')
        capture('10-desktop-tower-home', role_menu=STAFF_MENU, charts=1, headings=('경기 브리핑', '선수단 기량'))
        b.click('선수단', '#navigation')
        b.click('선수단 그래프', '#content')
        capture('11-desktop-tower-squad-graph', role_menu=STAFF_MENU, charts=4, headings=('선수단 기량 그래프', '포지션 합산', '선수별 추이'))
        b.click('선수', '#content .subnav')
        b.click('기량 보기', '#content')
        capture('12-desktop-tower-player-detail', role_menu=STAFF_MENU, charts=5)
        b.click('스태프', '#navigation')
        b.click('Agent 판단 제안', '#content')
        capture('13-desktop-agent-judgment-verified-facts', role_menu=STAFF_MENU)
        judgment_text = b.js("document.querySelector('#content').innerText")
        b.click('경기', '#navigation')
        b.click('실시간 관찰', '#content')
        capture('14-desktop-server-guard-hold', role_menu=STAFF_MENU)
        guard_text = b.js("document.querySelector('#content').innerText")
        go('desktop', 'director', 'light')
        capture('15-desktop-tower-home-light', role_menu=STAFF_MENU, charts=1, theme='light')

        # ---- live refresh: correct a record over the API while the player's graph is open (no reload)
        go('mobile', 'player')
        b.click('전체', '#bottom-nav')
        b.click('내 기량', '#all-menu')
        before = b.js("document.querySelector('#content .figure').textContent")
        time.sleep(5.5)                                               # the open graph has read its first version
        jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

        def post(path, body):
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json', 'Origin': base})
            return json.loads(jar.open(req, timeout=10).read())
        post('/api/demo-login', {'role': 'director'})
        post('/api/stats/correct', {'record_id': 'demo-stat-0000', 'count': 10, 'reason': '집계 누락 2건 반영'})
        after = before
        for _ in range(40):
            time.sleep(0.5)
            after = b.js("(document.querySelector('#content .figure')||{}).textContent")
            if after != before:
                break
        b.settle(0.3)
        b.shot(out / '16-player-mobile-graph-after-live-update.png', full=False)
        live = {'figure_before': before, 'figure_after': after, 'updated_without_reload': after != before and after == '51.9% (40/77)',
                'notice': b.js("document.querySelector('#notice').textContent")}
    finally:
        errors, expected_network = list(b.errors), sorted(set(b.network_expected))
        b.close()
        server.shutdown()

    record = {
        'what': 'Phase 4 screens rendered by the real server in headless Chrome (loopback). Synthetic demo data only.',
        'not_verified': ['real phones and tablets', 'screen readers and other assistive technology', 'final high-fidelity design (delivered separately)'],
        'model_calls': 0, 'api_cost_usd': 0,
        'agent_judgment_screen': {'source': 'scripted model reply (contract wiring only, not model quality)', 'model_status': state['scripted_model_status'],
                                  'applied': state['scripted_judgment_applied'],
                                  'shows_server_verified_facts': '서버가 검증한 사실' in judgment_text and '상대 4점 연속' in judgment_text and 'Agent가 인용' in judgment_text},
        'server_guard_screen': {'service_outcome': state['guard_outcome'], 'model_usage': state['guard_model_usage'], 'labelled_as_guard_not_agent': '서버 안전장치 보류' in guard_text},
        'live_refresh': live, 'script_errors': errors, 'expected_network_log': expected_network, 'views': views,
        'passed': all(v['passed'] for v in views) and not errors and live['updated_without_reload'],
    }
    record['passed'] = bool(record['passed'] and record['agent_judgment_screen']['shows_server_verified_facts'] and record['server_guard_screen']['labelled_as_guard_not_agent'])
    (out / 'ui-checks.json').write_text(json.dumps(record, ensure_ascii=False, indent=1))
    print(json.dumps({'passed': record['passed'], 'views': {v['view']: v['passed'] for v in views}, 'failed_checks': {v['view']: [k for k, ok in v['checks'].items() if not ok] for v in views if not v['passed']},
                      'script_errors': errors, 'live_refresh': live, 'agent_judgment_screen': record['agent_judgment_screen'], 'server_guard_screen': record['server_guard_screen']},
                     ensure_ascii=False, indent=1))
    raise SystemExit(0 if record['passed'] else 1)


if __name__ == '__main__':
    main()
