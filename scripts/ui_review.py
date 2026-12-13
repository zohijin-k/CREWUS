"""Whole-service screen review at six widths, for before/after comparison of the UI refinement.

Starts the real server on a seeded demo database (the same seed as scripts.phase4_ui: synthetic demo season, one scripted
Agent judgment, one server-guard hold; no language model, no remote call), drives headless Chrome over the DevTools
protocol and, for every main screen of the director, coach and player, at 360, 390, 768, 1024, 1440 and 1920 px:
  - saves a full-page screenshot under <out>/<label>/<viewport>/<screen>.png (same names for before and after),
  - measures: horizontal overflow, overlapping controls, touch targets under 44 px, text under 14 px, heading sizes,
    content width and centring, letter spacing on Korean text and on figures.
Then it runs interaction checks: tab and sub-tab selection, hover/active states, refresh, approval, rejection and a
live record update, and records whether anything on the page moved or changed size.

    # before: serve the web files of a given commit
    git archive HEAD crewus/web | tar -x -C /tmp/before && .venv/bin/python -m scripts.ui_review --web /tmp/before/crewus/web --label before
    .venv/bin/python -m scripts.ui_review --label after
    .venv/bin/python -m scripts.ui_review --compare     # writes <out>/compare.html
"""
from __future__ import annotations

import argparse
import html
import json
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import crewus.server as S
from scripts import phase4_ui as P4

VIEWPORTS = {'m360': (360, 780, 2, True), 'm390': (390, 844, 2, True), 't768': (768, 1024, 1, True),
             't1024': (1024, 768, 1, True), 'd1440': (1440, 900, 1, False), 'd1920': (1920, 1080, 1, False)}
P4.VIEWPORTS.update(VIEWPORTS)

# (screen name, role, [(button label, scope), ...]) — scopes name the menu a person would use at that width.
def screens(mobile: bool):
    top = '#bottom-nav' if mobile else '#navigation'

    def menu(label, in_bottom):
        if not mobile:
            return [(label, '#navigation')]
        return [(label, '#bottom-nav')] if in_bottom else [('전체', '#bottom-nav'), (label, '#all-menu')]
    return [
        ('director-01-home', 'director', []),
        ('director-02-squad-player', 'director', menu('선수단', False) + [('기량 보기', '#content')]),
        ('director-03-squad-graph', 'director', menu('선수단', False) + [('선수단 그래프', '#content')]),
        ('director-04-games', 'director', menu('경기', True)),
        ('director-05-live', 'director', menu('경기', True) + [('실시간 관찰', '#content'), ('상세 보기', '#content')]),
        ('director-06-training', 'director', menu('훈련', False)),
        ('director-07-schedule', 'director', menu('일정', True)),
        ('director-08-work-review', 'director', menu('스태프', True)),
        ('director-09-knowledge', 'director', menu('스태프', True) + [('팀 지식', '#content')]),
        ('director-10-proposals', 'director', menu('스태프', True) + [('Agent 판단 제안', '#content')]),
        ('director-11-profile', 'director', menu('스태프', True) + [('감독 개인화', '#content')]),
        ('director-12-chat', 'director', menu('스태프', True) + [('스태프 채팅', '#content')]),
        ('coach-01-home', 'coach', []),
        ('coach-02-work-review', 'coach', menu('스태프', True)),
        ('coach-03-squad-graph', 'coach', menu('선수단', False) + [('선수단 그래프', '#content')]),
        ('player-01-home', 'player', []),
        ('player-02-my-skills', 'player', menu('내 기량', False)),
        ('player-03-games', 'player', menu('경기', True)),
        ('player-04-training', 'player', menu('훈련', False)),
        ('player-05-schedule', 'player', menu('일정', True)),
        ('player-06-staff', 'player', menu('스태프', True)),
    ]


MEASURE_JS = r"""(()=>{
 const vis=e=>{if(!e.isConnected||e.closest('[hidden]'))return false;const r=e.getBoundingClientRect();if(r.width<=0||r.height<=0)return false;const s=getComputedStyle(e);return s.visibility!=='hidden'&&s.display!=='none'&&!e.closest('details:not([open]) > :not(summary)')};
 const fixed=e=>{for(let x=e;x;x=x.parentElement){if(getComputedStyle(x).position==='fixed')return true}return false};
 const name=e=>(e.tagName.toLowerCase()+(e.id?'#'+e.id:'')+' "'+(e.textContent||e.value||'').trim().slice(0,24)+'"');
 const ctrls=[...document.querySelectorAll('button, select, input:not([type=hidden]):not([type=checkbox]):not([type=radio]), summary, label.inline')].filter(vis);
 const small=ctrls.filter(e=>{const r=e.getBoundingClientRect();return r.height<43.5||(!e.matches('input,select,label')&&r.width<43.5)}).map(e=>{const r=e.getBoundingClientRect();return name(e)+' '+Math.round(r.width)+'x'+Math.round(r.height)});
 const flow=ctrls.filter(e=>!fixed(e));const overlaps=[];
 for(let i=0;i<flow.length;i++)for(let j=i+1;j<flow.length;j++){const a=flow[i],b=flow[j];if(a.contains(b)||b.contains(a))continue;
  const p=a.getBoundingClientRect(),q=b.getBoundingClientRect();const w=Math.min(p.right,q.right)-Math.max(p.left,q.left),h=Math.min(p.bottom,q.bottom)-Math.max(p.top,q.top);
  if(w>1&&h>1)overlaps.push(name(a)+' × '+name(b))}
 const tiny=[];const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;
 while((n=walker.nextNode())){const t=n.textContent.trim();if(!t)continue;const el=n.parentElement;if(!el||el.closest('svg,script,style,option')||!vis(el))continue;
  const fs=parseFloat(getComputedStyle(el).fontSize);if(fs<13.5)tiny.push(Math.round(fs)+'px "'+t.slice(0,30)+'"')}
 const svgText=[...document.querySelectorAll('#content svg text')].filter(e=>e.getBoundingClientRect().height>0&&!e.closest('details:not([open])')).map(e=>e.getBoundingClientRect().height);
 const font=e=>e?{size:getComputedStyle(e).fontSize,weight:getComputedStyle(e).fontWeight,letterSpacing:getComputedStyle(e).letterSpacing}:null;
 const hangul=/[가-힯]/;let koEl=null,numEl=document.querySelector('#content .figure');
 const w2=document.createTreeWalker(document.querySelector('#content')||document.body,NodeFilter.SHOW_TEXT);while((n=w2.nextNode())){if(hangul.test(n.textContent)&&n.parentElement&&!n.parentElement.closest('svg')){koEl=n.parentElement;break}}
 const latinRun=[...document.querySelectorAll('#content *')].find(e=>e.children.length===0&&/^[\d.%()/:+−\- ]+$/.test(e.textContent.trim())&&e.textContent.trim().length>1&&!e.closest('svg'));
 const box=(document.querySelector('#workspace:not([hidden])')||document.querySelector('#login:not([hidden])'));const br=box?box.getBoundingClientRect():null;
 const vw=document.documentElement.clientWidth;
 return {overflow_px:Math.max(0,document.documentElement.scrollWidth-vw),small_targets:small,overlaps:overlaps.slice(0,20),overlap_count:overlaps.length,
  tiny_text:tiny.slice(0,20),tiny_text_count:tiny.length,svg_text_min_px:svgText.length?Math.round(Math.min(...svgText)*10)/10:null,
  title:font(document.querySelector('#title:not(:empty)')||document.querySelector('#login h1')),h2:font(document.querySelector('#content h2')),h3:font(document.querySelector('#content h3')),
  body_text:font(document.querySelector('#content p:not(.meta):not(.empty)')),ko_text:font(koEl),ko_sample:koEl?koEl.textContent.slice(0,20):null,figure:font(numEl),number_only:font(latinRun),number_sample:latinRun?latinRun.textContent.trim():null,
  content:{width:br?Math.round(br.width):null,left:br?Math.round(br.left):null,right_gap:br?Math.round(vw-br.right):null},
  cards:document.querySelectorAll('#content .card').length,charts:document.querySelectorAll('#content figure.chart svg').length,
  primary_buttons:[...document.querySelectorAll('#content .primary')].filter(vis).length,
  headings:[...document.querySelectorAll('#content h2')].filter(vis).map(h=>h.textContent),
  theme:document.documentElement.dataset.theme,bg:getComputedStyle(document.body).backgroundColor};
})()"""

RECTS_JS = r"""((sel)=>[...document.querySelectorAll(sel)].filter(e=>e.offsetParent!==null).map(e=>{const r=e.getBoundingClientRect();return [Math.round(r.left*10)/10,Math.round((r.top+scrollY)*10)/10,Math.round(r.width*10)/10,Math.round(r.height*10)/10]}))"""


class Review(P4.Browser):
    def rects(self, sel):
        return self.js(f"{RECTS_JS}({json.dumps(sel)})")

    def forced(self, sel, states):
        """Rect of the first visible element matching sel, with the given pseudo states forced on (CSS.forcePseudoState)."""
        self.send('DOM.enable')
        self.send('CSS.enable')
        root = self.send('DOM.getDocument', depth=-1)['root']['nodeId']
        ids = self.send('DOM.querySelectorAll', nodeId=root, selector=sel)['nodeIds']
        if not ids:
            return None
        before = self.rects(sel)[:1]
        self.send('CSS.forcePseudoState', nodeId=ids[0], forcedPseudoClasses=states)
        time.sleep(0.15)
        after = self.rects(sel)[:1]
        self.send('CSS.forcePseudoState', nodeId=ids[0], forcedPseudoClasses=[])
        return {'selector': sel, 'states': states, 'before': before, 'after': after, 'stable': before == after}


def run(a):
    if a.web:
        S.WEB = Path(a.web).resolve()
    out = Path(a.out) / a.label
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='crewus-review-'))
    seeded = P4.seed(tmp / 'ui.sqlite', tmp / 'work')
    server = S.build_server(seeded['app'], 0)
    base = f'http://127.0.0.1:{server.server_address[1]}'
    threading.Thread(target=server.serve_forever, daemon=True).start()
    b = Review(a.port, tmp / 'chrome')
    views, flows, failures = [], {}, []

    def go(vp, role, theme='dark'):
        b.current = vp
        b.viewport(vp)
        b.open(base, role, theme)

    def capture(vp, name):
        b.settle(0.25)
        m = b.js(MEASURE_JS)
        (out / vp).mkdir(exist_ok=True)
        b.shot(out / vp / f'{name}.png', full=True)
        views.append({'viewport': vp, 'screen': name, **m})

    try:
        for vp in (a.viewports or list(VIEWPORTS)):
            mobile = VIEWPORTS[vp][0] <= 700
            go(vp, 'director')
            b.js("fetch('/api/logout',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}'})")
            b.send('Page.navigate', url=base + '/')
            b.settle(0.8)
            capture(vp, 'login')
            role = None
            for name, r, steps in screens(mobile):
                if r != role:
                    go(vp, r)
                    role = r
                else:
                    b.send('Page.navigate', url=base + '/')
                    b.settle(0.8)
                try:
                    for label, scope in steps:
                        b.click(label, scope)
                except RuntimeError as e:
                    failures.append(f'{vp} {name}: {e}')
                    continue
                capture(vp, name)
            for r, name in (('director', 'director-01-home-light'), ('player', 'player-01-home-light')):
                go(vp, r, 'light')
                capture(vp, name)

        # ---------- interaction stability (tablet 1024 for staff, 390 for player) ----------
        go('t1024', 'director')
        tabs = '#navigation button'
        before = b.rects(tabs)
        b.click('선수단', '#navigation')
        flows['tab_select'] = {'stable': before == b.rects(tabs), 'before': before, 'after': b.rects(tabs)}
        b.click('스태프', '#navigation')
        sub = '#content .subnav button'
        s0 = b.rects(sub)
        b.click('팀 지식', '#content')
        s1 = b.rects(sub)
        b.click('업무 검토', '#content')
        flows['subtab_select'] = {'stable': s0 == s1 == b.rects(sub), 'before': s0, 'after': s1}
        flows['hover_active'] = [b.forced(sel, st) for sel, st in (('#navigation button:not(.active)', ['hover']), ('#navigation button:not(.active)', ['active']),
                                                                    ('#content .subnav button:not(.active)', ['hover']), ('#content .primary', ['hover']),
                                                                    ('#content .primary', ['active']), ('#content button:not(.primary)', ['hover']),
                                                                    ('#content .primary', ['focus-visible']))]
        anchor = '#title, #navigation, #content > *:first-child'
        r0 = b.rects(anchor)
        b.js("scrollTo(0,0)")
        b.click('새로고침', 'body')
        flows['refresh'] = {'stable': r0 == b.rects(anchor), 'before': r0, 'after': b.rects(anchor)}
        b.js("window.prompt=()=>'화면 점검 사유'")
        head = '#title, #navigation, #content .subnav button'

        def decide(label):
            r1 = b.rects(head)
            y = b.js("scrollY")
            ok = b.js("(()=>{const x=[...document.querySelectorAll('#content button')].find(x=>x.textContent.trim()===" + json.dumps(label) + "&&x.offsetParent!==null);if(!x)return false;x.scrollIntoView({block:'center'});x.click();return true})()")
            b.settle(0.8)
            return {'clicked': ok, 'stable': ok and r1 == b.rects(head), 'scroll_before': y, 'scroll_after': b.js('scrollY'),
                    'notice': b.js("(document.querySelector('#notice')||{}).textContent||''")}
        flows['approve'] = decide('승인')
        flows['reject'] = decide('거절')
        # live update while the player's graph is open (no reload): the page must not jump
        go('m390', 'player')
        b.click('전체', '#bottom-nav')
        b.click('내 기량', '#all-menu')
        before_fig = b.js("(document.querySelector('#content .figure')||{}).textContent")
        r2 = b.rects('#title, #bottom-nav button')
        time.sleep(5.5)
        jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

        def post(path, body):
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json', 'Origin': base})
            return json.loads(jar.open(req, timeout=10).read())
        post('/api/demo-login', {'role': 'director'})
        post('/api/stats/correct', {'record_id': 'demo-stat-0000', 'count': 10, 'reason': '집계 누락 2건 반영'})
        after_fig = before_fig
        for _ in range(40):
            time.sleep(0.5)
            after_fig = b.js("(document.querySelector('#content .figure')||{}).textContent")
            if after_fig != before_fig:
                break
        b.settle(0.3)
        flows['live_update'] = {'updated': after_fig != before_fig, 'figure_before': before_fig, 'figure_after': after_fig,
                                'stable': r2 == b.rects('#title, #bottom-nav button'), 'notice': b.js("(document.querySelector('#notice')||{}).textContent||''")}
        (out / 'flows').mkdir(exist_ok=True)
        b.shot(out / 'flows' / 'player-live-update-m390.png', full=False)
    finally:
        errors = list(b.errors)
        b.close()
        server.shutdown()

    def ok(v):
        return {'no_horizontal_overflow': v['overflow_px'] == 0, 'no_overlapping_controls': v['overlap_count'] == 0,
                'touch_targets_44': not v['small_targets'], 'no_text_under_14px': v['tiny_text_count'] == 0}
    for v in views:
        v['checks'] = ok(v)
        v['passed'] = all(v['checks'].values())
    summary = {
        'label': a.label, 'web': str(S.WEB), 'views': len(views), 'views_passed': sum(v['passed'] for v in views),
        'failed_by_check': {k: sorted(f"{v['viewport']}/{v['screen']}" for v in views if not v['checks'][k]) for k in ok(views[0]).keys()} if views else {},
        'flows': {k: (v['stable'] if isinstance(v, dict) else all(x and x['stable'] for x in v)) for k, v in flows.items()},
        'navigation_failures': failures, 'script_errors': errors,
    }
    (out / 'ui-review.json').write_text(json.dumps({'summary': summary, 'flows': flows, 'views': views}, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def compare(a):
    root = Path(a.out)
    rows = []
    for vp in VIEWPORTS:
        names = sorted({p.stem for side in ('before', 'after') for p in (root / side / vp).glob('*.png')})
        for n in names:
            rows.append((vp, n))
    parts = ['<!doctype html><meta charset="utf-8"><title>CREWUS UI 전후 비교</title><style>body{margin:0;background:#181818;color:#F5F5F5;font:16px system-ui,sans-serif}'
             'header{position:sticky;top:0;background:#181818;padding:12px 24px;border-bottom:1px solid #363636;z-index:2}select,button{font:inherit;min-height:44px}'
             'section{padding:24px;border-bottom:1px solid #363636}h2{font-size:18px;margin:0 0 12px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:start}'
             'figure{margin:0}figcaption{color:#A0A0A0;font-size:14px;margin:0 0 8px}img{max-width:100%;border:1px solid #363636;display:block}</style>'
             '<header><label>화면 크기 <select id="vp" onchange="f()"><option value="">전체</option>'
             + ''.join(f'<option>{vp}</option>' for vp in VIEWPORTS) + '</select></label></header>']
    for vp, n in rows:
        cells = ''.join(f'<figure><figcaption>{side}</figcaption>' + (f'<img loading="lazy" src="{side}/{vp}/{html.escape(n)}.png">' if (root / side / vp / f'{n}.png').exists() else '<p>없음</p>') + '</figure>' for side in ('before', 'after'))
        parts.append(f'<section data-vp="{vp}"><h2>{vp} · {html.escape(n)}</h2><div class="pair">{cells}</div></section>')
    parts.append("<script>function f(){const v=document.getElementById('vp').value;for(const s of document.querySelectorAll('section'))s.hidden=v&&s.dataset.vp!==v}</script>")
    (root / 'compare.html').write_text('\n'.join(parts))
    print(root / 'compare.html', len(rows), 'pairs')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--web', help='serve the web files from this directory instead of crewus/web')
    p.add_argument('--label', default='after')
    p.add_argument('--out', default='artifacts/ui-refine')
    p.add_argument('--port', type=int, default=9391)
    p.add_argument('--viewports', nargs='*', choices=list(VIEWPORTS))
    p.add_argument('--compare', action='store_true')
    a = p.parse_args()
    compare(a) if a.compare else run(a)


if __name__ == '__main__':
    main()
