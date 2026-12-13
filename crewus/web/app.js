"use strict";
/* CREWUS app shell. Six role menus over one server, one agent. Visual rules and components: docs/product/design-system.md.
   Layout stability: a page is built off-screen and swapped in at once; notices are a fixed bar; state never changes size. */
const $=id=>document.getElementById(id);
const node=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x};
const svgNode=(tag,attrs)=>{const x=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [k,v] of Object.entries(attrs||{}))x.setAttribute(k,v);return x};
const btn=(label,fn,kind='')=>{const b=node('button',label,kind);b.type='button';b.onclick=()=>perform(fn,b);return b};
const clear=x=>x.replaceChildren();
const state={identity:null,tab:'home',sub:null,selected:null,player:null,match:null,busy:false,boardMetric:'attack_efficiency',timer:null,root:null};
/** The element the current page is being built into (off-screen until render() swaps it in). */
const C=()=>state.root||$('content');
const labels={director:'감독',coach:'리시브·수비 코치',coach2:'공격 코치',player:'선수 A',player2:'선수 B',player3:'선수 C',other_director:'다른 팀 감독'};
const roleWord={director:'감독',coach:'코치',player:'선수'};
const statusLabel={observed:'관찰됨',draft:'검토 대기',approved:'승인',rejected:'거절',cancelled:'취소',delivered:'전달 완료',acknowledged:'선수 확인',completed:'완료',stale:'재생성 필요',followup:'후속 확인',followup_observed:'후속 관찰됨',resolved:'해결',ongoing:'진행 중',insufficient_evidence:'근거 부족',hold:'판단 보류',silent:'침묵',silence:'침묵',action:'개입',scheduled:'예정',live:'경기 중',final:'종료',ended:'종료',pending:'대기',running:'실행 중',done:'완료',failed:'실패',open:'검토 필요',proposed:'제안됨'};
const status=s=>statusLabel[s]||s||'확인 중';
/* Status chip tone: needs action (accent), problem (warn), finished (done), otherwise neutral. The word is always shown. */
const stateTone=s=>['draft','stale','open','observed','followup_observed','proposed','live'].includes(s)?'accent':['rejected','cancelled','failed'].includes(s)?'warn':['delivered','acknowledged','completed','done','resolved','final','ended'].includes(s)?'done':'';
const roleLabel={performance_analyst:'전력분석',video_analyst:'영상분석',position_coach_assistant:'포지션 코칭 보조',team_manager:'매니징',interpreter:'통역'};
const sourceLabel={explicit:'감독 직접 입력',revision_lesson:'초안 수정 교훈',rejection_lesson:'거절 교훈'};
const stageLabel={observation:'관찰',agent_decision:'Agent 판단',agent_attempt_blocked:'검증 차단',server_guard:'서버 안전장치 보류',proposal_version:'초안 버전',director_review:'감독 검토',delivered_to_player:'선수 전달',player_response:'선수 응답',followup_outcome:'후속 결과',
 trigger:'이벤트',job:'루틴',work_version:'업무 버전',review:'검토',delivered:'선수 전달',outcome:'결과 기록'};
const kindLabel={philosophy:'감독 철학',coaching_method:'지도 방식',player_note:'선수 메모',team_principle:'팀 원칙',opponent_note:'상대 분석'};
const scopeLabel={team:'팀 전체',position:'포지션',player:'선수',opponent:'상대 팀',match:'이번 경기'};
const MENUS={staff:[['home','홈'],['squad','선수단'],['games','경기'],['training','훈련'],['schedule','일정'],['staff','스태프']],
 player:[['home','홈'],['me','내 기량'],['games','경기'],['training','훈련'],['schedule','일정'],['staff','스태프']]};
const MOBILE_MAIN=['home','games','schedule','staff'];
const isStaff=()=>state.identity&&state.identity.role!=='player';
const isDirector=()=>state.identity&&state.identity.role==='director';
const kst=ts=>new Date(ts*1000).toLocaleString('ko-KR',{timeZone:'Asia/Seoul',month:'numeric',day:'numeric',weekday:'short',hour:'2-digit',minute:'2-digit'});
const pct=v=>v==null?'—':(v*100).toFixed(1)+'%';
const originText=o=>o==='demo_replay'?'시연 데이터 · 가상 시간':o==='operational'?'실제 운영 기록':null;
/* One id per rendered form: a double click or retry returns the first result instead of creating twice. */
const rid=()=>(crypto.randomUUID?crypto.randomUUID():String(Date.now())+Math.random().toString(16).slice(2));

/* ---------- Korean letter spacing: 0.05em on Hangul runs only; Latin, digits and figures keep 0 ---------- */
const HANGUL=/[ᄀ-ᇿ㄰-㆏가-힣]+(?:[  ]+[ᄀ-ᇿ㄰-㆏가-힣]+)*/g;
const KO_SKIP='script,style,svg,textarea,select,option,pre,code,.ko,.figure,.score,.stat-value';
function koWrap(t){
 const p=t.parentElement;if(!p||p.closest(KO_SKIP))return;const s=t.data;const found=[...s.matchAll(HANGUL)];if(!found.length)return;
 const f=document.createDocumentFragment();let i=0;
 for(const m of found){if(m.index>i)f.append(s.slice(i,m.index));f.append(node('span',m[0],'ko'));i=m.index+m[0].length}
 if(i<s.length)f.append(s.slice(i));t.replaceWith(f);
}
function koSpace(root){
 if(root.nodeType===3)return koWrap(root);
 if(root.nodeType!==1||root.closest(KO_SKIP))return;
 const w=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);const list=[];while(w.nextNode())list.push(w.currentNode);list.forEach(koWrap);
}
new MutationObserver(ms=>{for(const m of ms){if(m.type==='characterData')koSpace(m.target);else for(const n of m.addedNodes)koSpace(n)}})
 .observe(document.body,{childList:true,subtree:true,characterData:true});
koSpace(document.body);

/* ---------- notices, busy state, requests ---------- */
/** kind: info | done | error. Shown in a fixed bar so the page never moves; the label says what kind it is. */
function notice(t,kind='info'){
 const n=$('notice');clear(n);if(!t)return;
 const box=node('div',null,'note '+kind);box.append(node('span',{info:'안내',done:'완료',error:'오류'}[kind]||'안내','note-label'),node('span',t,'note-text'));
 const x=node('button','닫기');x.type='button';x.onclick=()=>clear(n);box.append(x);n.append(box);
}
const done=t=>notice(t,'done');
function setBusy(on){state.busy=on;$('busy').hidden=!on;$('content').setAttribute('aria-busy',on?'true':'false')}
async function api(path,body){
 const response=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',credentials:'same-origin',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),cache:'no-store'});
 const data=await response.json();if(!response.ok)throw Error(data.error||'요청 실패');return data;
}
async function perform(fn,button){
 if(state.busy)return;setBusy(true);if(button)button.disabled=true;notice('');
 try{await fn()}catch(e){notice(e.message||String(e),'error')}finally{setBusy(false);if(button)button.disabled=false}
}

/* ---------- common components ---------- */
function block(title,action){const s=node('section',null,'block');if(title&&action){const h=node('div',null,'section-head');h.append(node('h2',title),action);s.append(h)}else if(title)s.append(node('h2',title));return s}
function rowActions(...buttons){const x=node('div',null,'button-row');x.append(...buttons.filter(Boolean));return x}
function chip(text,cls=''){return node('span',text,'state '+cls)}
function stateChip(s){return chip(status(s),stateTone(s))}
const put=(parent,...items)=>{parent.append(...items.filter(Boolean));return parent};
const metricKo={reception_perfect_rate:'리시브 정확률',reception_positive_rate:'리시브 효율',reception_error_rate:'리시브 범실률',attack_kill_rate:'공격 성공률',attack_efficiency:'공격 효율',serve_ace_rate:'서브 에이스율',serve_error_rate:'서브 범실률',block_point_rate:'블로킹 득점률',dig_success_rate:'디그 성공률'};
function empty(text){return node('p',text,'empty')}
function input(parent,label,v='',multi=true){const l=node('label',label),t=node(multi?'textarea':'input');t.value=v||'';l.append(t);parent.append(l);return t}
function select(parent,label,options,value){const l=node('label',label),s=node('select');for(const [v,t] of options){const o=node('option',t);o.value=v;if(v===value)o.selected=true;s.append(o)}l.append(s);parent.append(l);return s}
function checkbox(parent,label){const l=node('label',null,'inline'),c=node('input');c.type='checkbox';l.append(c,node('span',label.trim()));parent.append(l);return c}
function fold(title,open=false){const d=node('details',null,'fold');d.append(node('summary',title));d.open=open;return d}
function details(parent,title,data){const d=fold(title);d.append(node('pre',JSON.stringify(data,null,2),'data'));parent.append(d);return d}
/** Meta line: one status chip (optional) then plain facts joined by ' · '. Replaces rows of badges. */
function metaLine(chips,parts){const x=node('div',null,'meta-line chips');for(const c of [].concat(chips||[]))if(c)x.append(c);const t=(parts||[]).filter(Boolean).join(' · ');if(t)x.append(node('span',t));return x}
/** List row: title + meta on the left, actions on the right (stacked on mobile). */
function listRow({title,chips,meta,body,actions,selected}){
 const r=node('div',null,'row'+(selected?' selected':''));const main=node('div',null,'row-main');
 if(title)main.append(node('div',title,'row-title'));if(chips||meta)main.append(metaLine(chips,meta));for(const b of [].concat(body||[]))if(b)main.append(b);
 r.append(main);if(actions)r.append(actions);return r;
}
/** Summary card: conclusion first, at most three points, everything else folded. */
function summaryCard(s,opts={}){
 const card=node('article',null,'card');
 const head=node('div',null,'card-head');if(opts.title)head.append(node('p',opts.title,'meta'));
 head.append(node('h3',s?.conclusion||'요약 없음','conclusion'));card.append(head);
 const chips=(opts.chips||[]).filter(Boolean);if(chips.length||opts.meta?.length)card.append(metaLine(chips,opts.meta));
 const ol=node('ol',null,'points');for(const p of (s?.points||[]).slice(0,3))ol.append(node('li',p.text));if(ol.childNodes.length)card.append(ol);
 if(opts.body)card.append(opts.body);
 if(opts.details&&opts.details.childNodes.length){const d=fold(opts.detailsTitle||'자세히 보기');d.append(opts.details);card.append(d)}
 if(opts.actions)card.append(opts.actions);
 return card;
}
function table(headers,rows){const w=node('div',null,'table-wrap'),t=node('table');const hr=node('tr');for(const h of headers)hr.append(node('th',h));t.append(hr);
 for(const row of rows){const r=node('tr');for(const v of row)r.append(node('td',String(v)));t.append(r)}w.append(t);return w}
function figure(value,num,den,cls=''){const f=node('span',null,'figure '+cls);if(value==null){f.textContent='측정 안 됨';return f}f.append(node('span',pct(value),'big'),' ',node('span','('+num+'/'+den+')','frac'));return f}

/* Line chart: one metric over matches, drawn at the width it is shown at (text stays 13-14px on every screen).
   Fixed colour slots, 2px lines, 9px markers, gaps for unmeasured matches, end labels, crosshair tooltip and a table view. */
const charts=window.ResizeObserver?new ResizeObserver(es=>{for(const e of es){const w=Math.round(e.contentRect.width);if(w>0&&Math.abs(w-(e.target._w||0))>4)e.target._draw(w)}}):null;
/* A chart inside a closed fold gets its real width only when the fold opens. */
document.addEventListener('toggle',e=>{if(!e.target.open)return;for(const p of e.target.querySelectorAll('.plot')){const w=Math.round(p.getBoundingClientRect().width);if(w>0&&Math.abs(w-(p._w||0))>4)p._draw(w)}},true);
function lineChart(series,{title,format=pct}={}){
 const wrap=node('figure',null,'chart');if(title)wrap.append(node('figcaption',title));
 const xs=series[0]?.points.map(p=>p.label)||[];
 const vals=series.flatMap(s=>s.points.map(p=>p.value)).filter(v=>v!=null);
 if(!vals.length){wrap.append(empty('측정된 기록이 없습니다.'));return wrap}
 let lo=Math.min(0,...vals),hi=Math.max(...vals);if(hi-lo<0.05)hi=lo+0.05;const pad=(hi-lo)*0.08;lo=Math.max(-1,lo-(lo<0?pad:0));hi=hi+pad;
 const plot=node('div',null,'plot');const tip=node('div',null,'tooltip');tip.hidden=true;
 const valueText=p=>p.value==null?(p.status==='withheld'?'표시 안 함(인원 부족)':'측정 안 됨'):format(p.value)+' ('+p.numerator+'/'+p.denominator+')'+(p.small_sample?' · 표본 적음':'');
 plot._draw=W=>{
  plot._w=W;const H=W<480?184:208,L=52,T=12,B=32;
  const endText=s=>(series.length>1?(s.short||s.name)+' ':'')+format([...s.points].reverse().find(p=>p.value!=null)?.value);
  const R=Math.min(Math.round(W*0.38),12+Math.max(...series.map(s=>endText(s).length))*8.5);
  const x=i=>L+(xs.length<2?(W-L-R)/2:i*(W-L-R)/(xs.length-1)),y=v=>T+(hi-v)*(H-T-B)/(hi-lo);
  const svg=svgNode('svg',{viewBox:`0 0 ${W} ${H}`,width:W,height:H,role:'img','aria-label':(title||'기량 추이')+' 그래프. 아래 표에서 같은 값을 확인할 수 있습니다.'});
  for(const t of [lo,(lo+hi)/2,hi]){svg.append(svgNode('line',{x1:L,x2:W-R,y1:y(t),y2:y(t),class:'grid'}));const lab=svgNode('text',{x:L-8,y:y(t)+4,class:'axis','text-anchor':'end'});lab.textContent=format(t);svg.append(lab)}
  if(lo<0&&hi>0)svg.append(svgNode('line',{x1:L,x2:W-R,y1:y(0),y2:y(0),class:'zero'}));
  const step=Math.max(1,Math.ceil(xs.length*64/Math.max(1,W-L-R)));
  xs.forEach((l,i)=>{if(i%step&&i!==xs.length-1)return;const t=svgNode('text',{x:x(i),y:H-10,class:'axis','text-anchor':xs.length>1&&i===0?'start':xs.length>1&&i===xs.length-1?'end':'middle'});t.textContent=l;svg.append(t)});
  const ends=[];
  series.forEach((s,si)=>{let d='';s.points.forEach((p,i)=>{if(p.value==null){d+=' ';return}d+=(d.endsWith(' ')||!d?'M':'L')+x(i)+' '+y(p.value)});
   svg.append(svgNode('path',{d:d.trim(),class:'series s'+(si+1)+(s.ref?' ref':'')}));
   s.points.forEach((p,i)=>{if(p.value!=null)svg.append(svgNode('circle',{cx:x(i),cy:y(p.value),r:4.5,class:'dot s'+(si+1)+(p.small_sample?' hollow':'')}))});
   const last=[...s.points].reverse().find(p=>p.value!=null);if(last)ends.push({y:y(last.value),text:endText(s)});
  });
  ends.sort((a,b)=>a.y-b.y);for(let i=1;i<ends.length;i++)if(ends[i].y-ends[i-1].y<16)ends[i].y=ends[i-1].y+16;
  for(const e of ends){const t=svgNode('text',{x:W-R+8,y:e.y+5,class:'end-label'});t.textContent=e.text;svg.append(t)}
  const cross=svgNode('line',{y1:T,y2:H-B,class:'crosshair',visibility:'hidden'});svg.append(cross);
  const hit=svgNode('rect',{x:L-10,y:0,width:Math.max(0,W-L-R+20),height:H,class:'hit'});svg.append(hit);
  const show=evt=>{const box=svg.getBoundingClientRect();const px=(evt.clientX-box.left)*W/box.width;let i=xs.length<2?0:Math.round((px-L)/((W-L-R)/(xs.length-1)));i=Math.max(0,Math.min(xs.length-1,i));
   cross.setAttribute('x1',x(i));cross.setAttribute('x2',x(i));cross.setAttribute('visibility','visible');clear(tip);tip.append(node('strong',xs[i]));
   series.forEach((s,si)=>{const line=node('div');line.append(node('span',null,'swatch s'+(si+1)+(s.ref?' ref':'')),document.createTextNode((series.length>1?s.name+' · ':'')+valueText(s.points[i])));tip.append(line)});
   tip.hidden=false;tip.style.left=Math.min(box.width-180,Math.max(0,(x(i)/W)*box.width+10))+'px'};
  hit.addEventListener('pointermove',show);hit.addEventListener('pointerleave',()=>{tip.hidden=true;cross.setAttribute('visibility','hidden')});
  plot.replaceChildren(svg,tip);
 };
 plot._draw(560);charts?.observe(plot);wrap.append(plot);
 if(series.length>1){const lg=node('div',null,'legend');series.forEach((s,i)=>{const it=node('span');it.append(node('span',null,'swatch s'+(i+1)+(s.ref?' ref':'')),document.createTextNode(s.name));lg.append(it)});wrap.append(lg)}
 const tv=fold('표로 보기');tv.append(table(['경기',...series.map(s=>s.name||'값')],xs.map((l,i)=>[l,...series.map(s=>valueText(s.points[i]))])));wrap.append(tv);
 const pts=series.flatMap(s=>s.points);const notes=[pts.some(p=>p.small_sample)?'속이 빈 점: 표본 10회 미만':null,pts.some(p=>p.value==null)?'빈 구간: 측정 기록 없음':null].filter(Boolean);
 if(notes.length)wrap.append(node('p',notes.join(' · '),'chart-note'));
 return wrap;
}

/* ---------- shell ---------- */
function showLogin(){
 $('login').hidden=false;$('workspace').hidden=true;$('logout').hidden=true;$('identity').textContent='';$('menu').hidden=true;clear($('bottom-nav'));$('all-menu').hidden=true;
 const roles=$('roles');clear(roles);
 for(const [title,list] of [['감독·코치',['director','coach','coach2']],['선수',['player','player2','player3']],['다른 팀',['other_director']]]){
  const g=node('div',null,'role-group');g.append(node('h2',title));const b=node('div',null,'role-buttons');
  for(const role of list)b.append(btn(labels[role],async()=>{await api('demo-login',{role});await initialize()}));g.append(b);roles.append(g)}
}
async function initialize(){
 try{state.identity=await api('me')}catch(e){showLogin();return}
 $('login').hidden=true;$('workspace').hidden=false;$('logout').hidden=false;$('menu').hidden=false;
 const r=state.identity.role;$('identity').replaceChildren(node('span',labels[state.identity.actor_id]||roleWord[r]||r),node('span',' · '+state.identity.team_id,'wide'));
 state.tab='home';state.sub=null;state.selected=null;buildNav();
 setBusy(true);try{await render()}finally{setBusy(false)}
}
function buildNav(){
 const items=MENUS[isStaff()?'staff':'player'];const top=$('navigation'),bottom=$('bottom-nav'),sheet=$('all-menu');clear(top);clear(bottom);clear(sheet);
 const go=id=>async()=>{state.tab=id;state.sub=null;state.selected=null;$('all-menu').hidden=true;buildNav();await render();scrollTo(0,0)};
 const mark=(b,id)=>{b.classList.toggle('active',state.tab===id);if(state.tab===id)b.setAttribute('aria-current','page');return b};
 for(const [id,label] of items){top.append(mark(btn(label,go(id)),id));sheet.append(mark(btn(label,go(id),'menu-item'),id));
  if(MOBILE_MAIN.includes(id))bottom.append(mark(btn(label,go(id)),id))}
 const all=btn('전체',async()=>{$('all-menu').hidden=!$('all-menu').hidden;all.setAttribute('aria-expanded',String(!$('all-menu').hidden))});
 all.setAttribute('aria-controls','all-menu');all.setAttribute('aria-expanded','false');if(!MOBILE_MAIN.includes(state.tab))all.classList.add('active');bottom.append(all);
}
function subNav(items){const n=node('div',null,'subnav');n.setAttribute('role','group');for(const [id,label] of items){const b=btn(label,async()=>{state.sub=id;state.selected=null;await render()});b.classList.toggle('active',state.sub===id);b.setAttribute('aria-pressed',String(state.sub===id));n.append(b)}C().append(n)}
async function render(){
 notice('');clearInterval(state.timer);state.timer=null;charts?.disconnect();
 const pages=isStaff()?{home:staffHome,squad,games,training,schedule,staff:staffPage}:{home:playerHome,me:myStats,games:playerGames,training:playerTraining,schedule,staff:playerStaff};
 $('title').textContent=(MENUS[isStaff()?'staff':'player'].find(m=>m[0]===state.tab)||[0,''])[1];
 const live=$('content'),next=node('div');state.root=next;
 if(!live.childNodes.length)live.append(node('p','불러오는 중입니다.','loading'));
 try{await pages[state.tab]()}
 catch(e){clear(next);const box=node('div',null,'empty');box.append(node('p','화면을 불러오지 못했습니다. '+(e.message||String(e))),rowActions(btn('다시 시도',render)));next.append(box)}
 finally{if(state.root===next){live.replaceChildren(...next.childNodes);state.root=null}}
}

/* ---------- home ---------- */
const openWork=id=>async()=>{state.tab='staff';state.sub='work';state.selected=id;buildNav();await render();document.querySelector('#content .card.selected')?.scrollIntoView({block:'start'})};
const openTab=(tab,sub=null)=>async()=>{state.tab=tab;state.sub=sub;state.selected=null;buildNav();await render();scrollTo(0,0)};
const dday=(now,at)=>{const d=Math.floor((at+32400)/86400)-Math.floor((now+32400)/86400);return d<=0?'오늘':'D-'+d};
/** The first thing staff see: the next match, how far preparation is, and the one action that moves it on. */
function matchBand(h){
 const band=node('section',null,'match-band');const m=h.next_match,b=h.briefing,n=h.counts||{};const head=node('div');
 if(!m){head.append(node('p','다음 경기','band-label'),node('h2','예정된 경기 없음'),node('p',isDirector()?'경기 메뉴에서 일정을 등록하면 준비 업무가 자동으로 예약됩니다.':'감독이 경기 일정을 등록하면 준비 업무가 시작됩니다.','when-line'));
  band.append(head,rowActions(btn('경기 일정 보기',openTab('games'))));}
 else{const live=m.status==='live';head.append(node('p',live?'경기 중':'다음 경기 · '+dday(h.now,m.starts_at),'band-label'),node('h2',m.opponent+'전'),node('p',kst(m.starts_at)+(originText(h.origin)?' · '+originText(h.origin):''),'when-line'));
  const act=live?btn('실시간 관찰',openTab('games','live'),'primary'):b?.status==='ready'&&b.work_id?btn('브리핑 검토',openWork(b.work_id),'primary'):btn('경기 준비 보기',openTab('games'));
  band.append(head,rowActions(act));}
 const stats=node('div',null,'stat-row');
 for(const [label,v,key] of [['검토 대기 업무',n.drafts,true],['승인 후 미전달',n.approved_undelivered],['지식 충돌',n.conflicts],['관찰 이슈',n.open_issues]]){
  if(v==null)continue;const s=node('div',null,'stat');s.append(node('div',label,'stat-label'),node('div',String(v),'stat-value'+(key&&v>0?' key':'')));stats.append(s)}
 if(stats.childNodes.length)band.append(stats);
 return band;
}
async function staffHome(){
 const h=await api('home');const c=C();c.append(matchBand(h));
 const grid=node('div',null,'tower');const main=node('div'),side=node('div');
 main.append(briefingBlock(h.briefing));
 const top=block('먼저 볼 업무',btn('업무 검토 전체',openTab('staff','work'),'link-button'));
 const rest=(h.top_work||[]).filter(w=>w.work_id!==h.briefing?.work_id);
 if(!h.top_work?.length)top.append(empty('검토 대기 업무가 없습니다.'));else if(!rest.length)top.append(empty('브리핑 외에 먼저 볼 업무가 없습니다.'));
 const list=node('div',null,'list');for(const w of rest)list.append(listRow({title:w.summary?.conclusion||w.title,chips:stateChip(w.state),meta:[w.title,w.player_id?labels[w.player_id]||w.player_id:null],actions:rowActions(btn('검토하기',openWork(w.work_id)))}));
 if(rest.length)top.append(list);main.append(top);
 side.append(homeGraph(h.graph));
 const ops=block('운영 도구');ops.append(node('p','일정·기록이 바뀌면 루틴이 자동으로 실행됩니다. 지금 바로 확인할 때만 누릅니다.','meta'));
 ops.append(rowActions(btn('업무 루틴 실행',async()=>{const r=await api('routines/run',{});await render();done('실행한 루틴 '+r.ran.length+'건')}),
  isDirector()&&h.origin==='demo_replay'?btn('가상 시간 +24시간',async()=>{const r=await api('clock/advance',{hours:24});await render();done('가상 시간 이동 · 실행한 루틴 '+r.ran.length+'건')}):null));
 side.append(ops);grid.append(main,side);c.append(grid);watch('skills-version');
}
async function playerHome(){
 const h=await api('home');const inbox=await api('team-inbox');const c=C();
 const meta=[h.pending.length?'확인할 자료 '+h.pending.length+'건':'새로 받은 자료 없음',h.next_match?'다음 경기 '+h.next_match.opponent+' · '+dday(h.now,h.next_match.starts_at):null,originText(h.origin)];
 c.append(node('p',meta.filter(Boolean).join(' · '),'meta-line'));
 c.append(homeGraph(h.graph));
 const mine=h.pending.find(i=>i.work_id===h.briefing?.work_id);
 if(mine){const b=block('경기 브리핑');b.append(deliveredCard(mine,true));c.append(b)}else c.append(briefingBlock(h.briefing));
 const tasks=inbox.filter(i=>i.payload.routine==='training_task'&&!i.ack);const t=block('오늘의 훈련 과제');
 if(!tasks.length)t.append(empty('확인할 훈련 과제가 없습니다.'));
 else{const list=node('div',null,'list');for(const i of tasks.slice(0,3))list.append(listRow({title:i.payload.summary?.conclusion||i.payload.title,meta:[i.payload.title],actions:rowActions(btn('훈련 과제 보기',openTab('training')))}));t.append(list)}
 c.append(t);
 const others=h.pending.filter(i=>i!==mine&&i.payload.routine!=='training_task');
 const list=block('받은 자료');if(!others.length)list.append(empty(mine?'브리핑 외에 새 자료가 없습니다.':'확인할 새 자료가 없습니다.'));
 for(const item of others)list.append(deliveredCard(item));
 c.append(list);
 const old=await api('inbox');if(old.length){const b=block('Agent 판단 과제');for(const p of old)b.append(legacyInboxCard(p));c.append(b)}
 watch('skills-version');
}
/* The briefing is prepared by a routine before anyone asks; home only shows it. */
function briefingBlock(b){
 const s=block('경기 브리핑');
 if(!b||b.status==='no_match'){s.append(empty('예정된 경기가 없습니다.'));return s}
 if(b.status==='ready'&&isStaff()){const det=node('div');
  for(const g of b.personalization||[])if(g.compared)det.append(node('p',g.position+' '+g.players.length+'명 · 준비 자료 '+(g.all_different?'서로 다름':'같은 내용 있음')+' — '+g.players.map(x=>(labels[x.player_id]||x.player_id)+' '+(metricKo[x.focus_metric]||'기본 점검')).join(', '),'meta'));
  s.append(summaryCard(b.summary,{title:b.title,chips:[stateChip(b.state)],meta:['미리 준비됨 '+kst(b.prepared_at)],details:det,detailsTitle:'같은 포지션 자료 차이'}));return s}
 if(b.status==='ready'){s.append(summaryCard(b.summary,{title:b.title,chips:[chip(b.acknowledged?'확인함':'확인 필요',b.acknowledged?'done':'accent')],actions:rowActions(btn('준비 자료 열기',openTab('games')))}));return s}
 if(b.status==='scheduled')s.append(empty(b.opponent+'전 브리핑은 '+kst(b.due_at)+'에 자동으로 준비됩니다.'));
 else if(b.status==='waiting_for_approval')s.append(empty(b.opponent+'전 준비 자료는 감독 확인 후 도착합니다.'));
 else s.append(empty(b.opponent+'전 브리핑 일정이 아직 없습니다.'));
 return s;
}
function homeGraph(g){
 const mine=!isStaff();const b=block(mine?'내 기량':'선수단 기량');
 if(!g||!g.metric){b.append(empty('측정된 기록이 없습니다. 임의의 값으로 채우지 않습니다.'));return b}
 if(mine)b.append(factBlock({fact:g.fact,reference:g.reference},{own:'내',name:'내 기록',note:g.reason==='focus_metric'?'지금 집중하는 지표입니다.':'처음 측정된 지표입니다.'}));
 else b.append(factBlock({fact:g.team},{own:'팀',name:'팀 합산',formula:g.formula,note:g.reason==='largest_team_decline'?'지난 경기에서 팀 합산이 가장 크게 내려간 지표입니다. 선수 순위가 아닙니다.':'처음 측정된 지표입니다. 선수 순위가 아닙니다.'}));
 b.append(rowActions(btn(mine?'내 기량 전체 보기':'선수단 그래프 보기',mine?openTab('me'):openTab('squad','board'))));
 return b;
}
/* Open graphs re-read themselves when the version of the records behind them changes. */
function watch(path){
 clearInterval(state.timer);let seen=null;
 state.timer=setInterval(async()=>{if(document.hidden||state.busy)return;try{const r=await api(path);const v=r.view_version??r.data_version;if(seen===null){seen=v;return}if(v!==seen){await render();notice('기록이 갱신되어 그래프를 다시 계산했습니다.')}}catch(e){}},5000);
}

/* ---------- analysis-engine facts (source, sample, basis, version, unmeasured) ---------- */
const srcKo={demo_fixture:'시연 기록',manual:'직접 입력',verified_file:'검증 파일',records:'집계 기록'};
const dirWord={better:'좋아짐',worse:'나빠짐',flat:'변화 없음'};
const trendWord={rising:'3경기 연속 상승',falling:'3경기 연속 하락',mixed:'오르내림'};
const pp=d=>(d>0?'+':d<0?'−':'±')+Math.abs(d*100).toFixed(1)+'%p';
function changeChips(ch,own){
 const out=[];if(!ch||!ch.latest)return out;
 if(ch.previous_match)out.push(chip('지난 경기 대비 '+pp(ch.previous_match.delta)+' · '+dirWord[ch.previous_match.direction]+(ch.previous_match.small_sample?' · 표본 적음':''),ch.previous_match.direction==='worse'?'warn':''));
 if(ch.own_baseline)out.push(chip(own+' 이전 기록 '+pct(ch.own_baseline.value)+' 대비 '+pp(ch.own_baseline.delta),ch.own_baseline.direction==='worse'?'warn':''));
 else out.push(chip('비교할 이전 기록 없음','muted'));
 if(trendWord[ch.trend])out.push(chip(trendWord[ch.trend],'muted'));
 return out;
}
function basisKo(f,formula){
 const how=formula?'계산식 '+formula+' · ':'';
 if(f.fact==='team_metric')return how+'기록이 있는 선수 전원의 횟수를 합산합니다(비율 평균 아님). 기록 없는 선수는 빠집니다. 팀 종합 점수는 만들지 않습니다.';
 return how+'유효한 집계 기록만 씁니다. 10회 미만은 표본 적음, 기록이 없으면 측정 안 됨으로 둡니다. 종합 능력과 선수 간 순서는 측정하지 않습니다.';
}
function evidenceFold(f,formula){
 const d=fold('근거 기록·계산 기준');const v=f.value;
 const rows=v.series.map(pt=>{const e=pt.evidence;
  const why=pt.status!=='measured'?'기록 없음':e?('기록 '+e.record_ids.length+'줄 · '+e.sources.map(x=>srcKo[x]||x).join(', ')+(e.videos.length?' · 영상 '+e.videos.map(x=>x.label).join(', '):' · 연결된 영상 없음')):('기록이 있는 선수 '+pt.players+'명');
  return [pt.label,pt.status==='measured'?pct(pt.value)+' ('+pt.numerator+'/'+pt.denominator+')'+(pt.small_sample?' 표본 적음':''):'측정 안 됨',why]});
 d.append(table(['경기','값','근거'],rows),node('p',basisKo(f,formula),'meta'),node('p','변화는 횟수의 단순 차이입니다. 상대 전력, 역할 변화, 통계적 유의성은 반영하지 않습니다.','meta'),
  node('p','표본 '+f.sample_size+'회 · 출처 '+f.sources.map(x=>srcKo[x]||x).join(', ')+' · 데이터 버전 '+f.data_version+' · 엔진 '+f.engine_version,'meta'));
 return d;
}
/** One metric as a verified fact: name, key figure, change, own line (+ pooled same-position line when allowed), evidence folded. */
function factBlock(m,{own='내',name='내 기록',formula=null,note=null}={}){
 const f=m.fact,v=f.value;const box=node('div',null,'metric');const head=node('div',null,'metric-head');
 head.append(node('span',v.ko,'metric-name'),f.status==='unmeasured'?figure(null):figure(v.total.value,v.total.numerator,v.total.denominator));
 if(f.status==='small_sample')head.append(chip('표본 적음','warn'));
 box.append(head);
 if(f.status==='unmeasured'){box.append(empty('아직 기록이 없습니다. 임의의 값으로 채우지 않습니다.'));return box}
 const chips=node('div',null,'chips');for(const c of changeChips(v.change.value,own))chips.append(c);box.append(chips);
 if(note)box.append(node('p',note,'meta'));
 const series=[{name,short:name,points:v.series}];const r=m.reference;
 if(r&&(r.status==='measured'||r.status==='small_sample'))series.push({name:'같은 포지션 합산('+r.value.players+'명)',short:'포지션',points:r.value.series,ref:true});
 box.append(lineChart(series));
 if(r&&r.value?.matches_withheld)box.append(node('p','같은 포지션 합산은 기록이 있는 선수가 '+r.value.min_players+'명 이상인 경기만 보여 줍니다. '+r.value.matches_withheld+'경기는 표시하지 않고 합계에도 넣지 않았습니다.','meta'));
 const ev=evidenceFold(f,formula);
 if(r&&r.status==='insufficient')ev.append(node('p','같은 포지션 비교는 기록이 있는 선수가 '+r.value.min_players+'명 이상일 때만 보여 줍니다(현재 '+r.value.players+'명).','meta'));
 box.append(ev);
 return box;
}
function deliveredCard(item,main=false){
 const p=item.payload;const body=node('div');
 if(p.translation)body.append(node('p','번역 ('+p.translation.language+'): '+p.translation.text));
 const det=node('div');if(p.metrics){for(const m of p.metrics.filter(m=>m.status==='measured').slice(0,2))det.append(lineChart([{name:m.ko,points:m.series}],{title:m.ko}))}
 if(p.goals?.length)det.append(node('p','승인된 목표: '+p.goals.map(g=>g.text).join(', '),'meta'));if(p.usage_policy)det.append(node('p','기록은 성장 피드백용입니다. 선수 기용·계약·징계 평가에 쓰지 않습니다.','meta'));
 let actions=null;
 if(item.ack)body.append(node('p','확인 완료: '+(item.ack.response?.message||''),'meta'));
 else{const t=input(body,'확인 메모 (선택)','',false);actions=rowActions(btn('확인했어요',async()=>{await api('work/ack',{work_id:item.work_id,version:item.version,message:t.value});await render();done('확인했습니다.')},main?'primary':''))}
 return summaryCard(p.summary,{title:p.title,chips:[item.ack?chip('확인함','done'):chip('확인 필요','accent')],meta:[p.domain_ko,originText(p.origin)],body,details:det,detailsTitle:'근거 기록 보기',actions});
}

/* ---------- squad & stats ---------- */
async function squad(){
 if(!state.sub)state.sub='players';subNav([['players','선수'],['board','선수단 그래프']]);
 if(state.sub==='board')return board();
 const r=await api('roster');const c=C();const split=node('div',null,'split');const left=node('section'),right=node('section',null,'detail');
 left.append(node('h2','선수단'));const list=node('div',null,'list');
 for(const p of r.players){const focus=p.focus_metric?'중점 '+(metricKo[p.focus_metric]||p.focus_metric)+(p.focus_reason==='approved_goal'?' (승인 목표)':p.focus_reason==='unfinished_training_task'?' (지난 훈련 과제)':' (최근 하락)'):'측정된 하락 지표 없음';
  list.append(listRow({title:p.display_name,meta:[p.position_ko||p.position||'포지션 미정',focus],selected:state.player===p.actor_id,actions:rowActions(btn('기량 보기',async()=>{state.player=p.actor_id;await render()}))}))}
 left.append(list);
 const st=node('div',null,'block');st.style.marginTop='var(--space-8)';st.append(node('h3','스태프'));for(const s of r.staff)st.append(node('p',s.display_name+(s.assigned.length?' · 담당 '+s.assigned.map(a=>labels[a]||a).join(', '):''),'meta'));left.append(st);
 if(state.player)await playerDetail(right,state.player);else right.append(empty('선수를 고르면 기량 그래프와 목표를 볼 수 있습니다.'));
 split.append(left,right);c.append(split);
}
async function playerDetail(parent,pid){
 /* note: deliver may answer {regenerated:true} when inputs changed after approval */
 const rep=await api('skills/'+encodeURIComponent(pid));parent.append(node('h2',rep.display_name+' · '+rep.position_ko));
 parent.append(node('p','같은 기록은 누가 보더라도 같은 값입니다. 종합 점수와 순위는 만들지 않습니다.','meta'));
 const formulas=Object.fromEntries(rep.metrics.map(m=>[m.metric,m.formula]));
 if(rep.analysis)for(const m of rep.analysis.metrics)parent.append(factBlock(m,{own:'본인',name:rep.display_name,formula:formulas[m.metric]}));else for(const m of rep.metrics)parent.append(metricBlock(m));
 if(rep.analysis)parent.append(recalcNote(rep.analysis));
 const goals=(await api('goals')).filter(g=>g.player_id===pid);const gb=node('div',null,'block');gb.style.marginTop='var(--space-8)';gb.append(node('h3','목표'));
 const gl=node('div',null,'list');
 for(const g of goals)gl.append(listRow({title:g.text,chips:stateChip(g.status),actions:isDirector()&&g.status==='proposed'?rowActions(btn('승인',async()=>{await api('goals/decide',{goal_id:g.goal_id,decision:'approved'});await render();done('목표를 승인했습니다.')},'primary'),btn('거절',async()=>{await api('goals/decide',{goal_id:g.goal_id,decision:'rejected'});await render();done('목표를 거절했습니다.')})):null}));
 if(goals.length)gb.append(gl);else gb.append(empty('등록된 목표가 없습니다.'));
 const gf=fold('목표 제안하기');const gt=input(gf,'목표 (코치 제안은 감독 승인 후 적용)','',false);const gm=select(gf,'연결 지표',[['','없음'],...rep.metrics.map(m=>[m.metric,m.ko])],'');
 const req=rid();gf.append(rowActions(btn('목표 제안',async()=>{await api('goals',{player_id:pid,text:gt.value,metric:gm.value||null,request_id:req});await render();done('목표를 제안했습니다.')})));gb.append(gf);parent.append(gb);
 if(rep.records){const d=fold('입력 기록과 정정 이력');d.append(table(['경기','기술','결과','횟수','출처','상태'],rep.records.map(x=>[x.match_id,x.skill,x.outcome,x.count,x.source,x.status==='active'?'유효':'정정됨: '+(x.correction_reason||'')])));parent.append(d)}
}
function metricBlock(m){
 const box=node('div',null,'metric');const head=node('div',null,'metric-head');
 head.append(node('span',m.ko,'metric-name'),m.status==='measured'?figure(m.value,m.numerator,m.denominator,'sm'):figure(null));
 const c=m.change;if(c?.status==='compared')head.append(chip((c.direction==='better'?'좋아짐 ':c.direction==='worse'?'나빠짐 ':'변화 없음 ')+pct(c.previous.value)+' → '+pct(c.latest.value)+(c.small_sample?' · 표본 적음':''),c.direction==='worse'?'warn':''));
 box.append(head);box.append(node('p','계산식: '+m.formula,'meta'));if(m.status==='measured')box.append(lineChart([{name:m.ko,points:m.series}]));return box;
}
async function board(){
 const c=C();const b=await api('squad');
 const s=block('선수단 기량 그래프');const sel=select(s,'지표',b.metrics.map(m=>[m.metric,m.ko]),state.boardMetric);sel.onchange=()=>perform(async()=>{state.boardMetric=sel.value;await render()});
 const m=b.metrics.find(x=>x.metric===state.boardMetric)||b.metrics[0];
 s.append(node('p','순위가 아니라 합산 추이와 각자의 추이입니다. 선수 기용·계약·징계에 쓰지 않습니다.','meta'));
 s.append(factBlock({fact:m.team},{own:'팀',name:'팀 합산',formula:m.formula}));const wide=node('div',null,'tower');wide.append(s);c.append(wide);
 const pos=Object.entries(m.positions);
 if(pos.length){const ps=block('포지션 합산');const shown=pos.filter(([,r])=>r.status==='measured'||r.status==='small_sample');
  /* Up to three lines share one chart (the palette has three validated slots); more positions get one small chart each, on the same order, so no position is dropped. */
  if(shown.length&&shown.length<=3)ps.append(lineChart(shown.map(([k,r])=>({name:k+' 합산('+r.value.players+'명)',short:k,points:r.value.series})),{title:m.ko+(shown.length===1?' · '+shown[0][0]+' 합산('+shown[0][1].value.players+'명)':'')}));
  else if(shown.length){const g=node('div',null,'multiples');for(const [k,r] of shown){const cell=node('div',null,'cell');cell.append(lineChart([{name:k+' 합산',points:r.value.series}],{title:k+' 합산('+r.value.players+'명)'}));g.append(cell)}ps.append(g)}
  if(!shown.length)ps.append(empty('합산 선을 만들 만큼 기록이 있는 포지션이 없습니다.'));
  for(const [k,r] of shown)if(r.value.matches_withheld)ps.append(node('p',k+': '+r.value.matches_withheld+'경기는 기록이 있는 선수가 '+r.value.min_players+'명 미만이라 표시하지 않았습니다.','meta'));
  for(const [k,r] of pos)if(r.status==='insufficient')ps.append(node('p',k+': 기록이 있는 선수가 '+r.value.players+'명이라 합산 선을 만들지 않습니다(최소 '+r.value.min_players+'명).','meta'));wide.append(ps)}
 const pl=block('선수별 추이');if(!m.players.length)pl.append(empty('이 지표를 쓰는 포지션의 선수가 없습니다.'));
 const grid=node('div',null,'multiples');
 for(const row of m.players){const cell=node('div',null,'cell');const head=node('div',null,'metric-head');
  head.append(node('span',row.display_name+' · '+row.position,'metric-name'),row.status==='unmeasured'?figure(null):figure(row.total.value,row.total.numerator,row.total.denominator,'sm'));if(row.status==='small_sample')head.append(chip('표본 적음','warn'));
  cell.append(head);if(row.status==='unmeasured')cell.append(empty('기록 없음'));else cell.append(lineChart([{name:row.display_name,points:row.series}]));
  cell.append(rowActions(btn('근거 보기',async()=>{state.sub='players';state.player=row.player_id;await render();scrollTo(0,0)})));grid.append(cell)}
 pl.append(grid,node('p','선수 순서는 등록 순서이며 값에 따라 정렬하지 않습니다. 데이터 버전 '+b.data_version,'meta'));c.append(pl);watch('skills-version');
}
async function myStats(){
 const rep=await api('skills');const c=C();const s=block(rep.display_name+' · '+rep.position_ko);
 s.append(node('p','내 기록만 보입니다. 기록은 성장 피드백용이며 기용·계약·징계 평가에 쓰지 않습니다.','meta'));
 const formulas=Object.fromEntries(rep.metrics.map(m=>[m.metric,m.formula]));
 if(rep.analysis){for(const m of rep.analysis.metrics)s.append(factBlock(m,{own:'내',name:'내 기록',formula:formulas[m.metric]}));s.append(recalcNote(rep.analysis))}else for(const m of rep.metrics)s.append(metricBlock(m));
 const goals=await api('goals');const g=block('승인된 목표');if(!goals.length)g.append(empty('승인된 목표가 없습니다.'));const gl=node('div',null,'list');for(const x of goals)gl.append(listRow({title:x.text}));if(goals.length)g.append(gl);c.append(s,g);
 watch('skills-version');
}
function recalcNote(a){
 const d=fold('재계산 기록 · 데이터 버전 '+a.data_version);const why={on_demand:'화면 조회',stats_updated:'경기 기록 갱신',match_ended:'경기 종료',routine:'루틴'};
 for(const h of a.recalculations||[])d.append(node('p',kst(h.computed_at)+' · '+(why[h.reason]||h.reason)+' · 버전 '+h.data_version,'meta'));
 d.append(node('p','기록이 바뀌면 버전이 바뀌고 그래프를 다시 계산합니다. 같은 버전은 다시 계산하지 않습니다.','meta'));return d;
}

/* ---------- games ---------- */
async function games(){
 if(!state.sub)state.sub='matches';subNav([['matches','경기 일정·준비'],['live','실시간 관찰']]);
 if(state.sub==='live')return issues();
 const sc=await api('schedule');const c=C();
 const upcoming=sc.matches.filter(m=>['scheduled','live'].includes(m.status)).sort((a,b)=>a.starts_at-b.starts_at);
 const past=sc.matches.filter(m=>!['scheduled','live'].includes(m.status)).sort((a,b)=>b.starts_at-a.starts_at);
 const matchRow=async m=>{
  const acts=[btn('업무 연결 보기',async()=>{state.match=state.match===m.match_id?null:m.match_id;await render()})];
  if(isDirector()&&m.status==='scheduled')acts.push(btn('경기 시작',async()=>{await api('matches/status',{match_id:m.match_id,status:'live'});await render();done('경기를 시작했습니다.')}),btn('하루 미루기',async()=>{await api('matches/reschedule',{match_id:m.match_id,starts_at:m.starts_at+86400});await render();done('경기를 하루 미뤘습니다.')}),btn('취소',async()=>{const why=prompt('취소 사유');if(why){await api('matches/cancel',{match_id:m.match_id,reason:why});await render();done('경기를 취소했습니다.')}},'danger'));
  if(isDirector()&&m.status==='live')acts.push(btn('경기 종료',async()=>{await api('matches/status',{match_id:m.match_id,status:'final'});await render();done('사후 분석과 훈련 개선안이 예약되었습니다.')},'primary'));
  const r=listRow({title:m.opponent+'전',chips:stateChip(m.status),meta:[kst(m.starts_at),m.status==='scheduled'?dday(sc.now,m.starts_at):null,originText(m.origin)],actions:rowActions(...acts),selected:state.match===m.match_id});
  if(state.match===m.match_id){const t=await api('matches/'+encodeURIComponent(m.match_id)+'/timeline');const tl=matchTimeline(t);tl.classList.add('full');r.append(tl)}
  return r};
 const up=block('다가오는 경기');const ul=node('div',null,'list');for(const m of upcoming)ul.append(await matchRow(m));if(upcoming.length)up.append(ul);else up.append(empty('예정된 경기가 없습니다.'));
 if(isDirector()){const f=fold('새 경기 등록',!upcoming.length);const form=node('div',null,'form');const opp=input(form,'상대 팀','',false);const days=select(form,'경기까지',[['1','1일 뒤'],['2','2일 뒤'],['3','3일 뒤'],['5','5일 뒤'],['7','7일 뒤']],'3');
  const req=rid();form.append(rowActions(btn('등록하고 준비 시작',async()=>{const r=await api('matches',{opponent:opp.value,starts_at:sc.now+Number(days.value)*86400,request_id:req});await render();r.duplicate?notice('이미 등록된 경기입니다.'):done('등록했습니다. 상대 자료 확인과 선수별 준비가 자동으로 예약됩니다.')},'primary')));f.append(form);up.append(f)}
 c.append(up);
 const pb=block('지난 경기');const pl=node('div',null,'list');for(const m of past)pl.append(await matchRow(m));if(past.length)pb.append(pl);else pb.append(empty('지난 경기가 없습니다.'));c.append(pb);
}
function matchTimeline(t){
 const box=node('section',null,'timeline');const n=Object.values(t.chain).filter(Boolean).length;
 box.append(node('h3','업무 연결 · '+(t.connected?'경기 준비부터 후속 결과까지 연결됨':'진행 '+n+'/'+Object.keys(t.chain).length)));
 const ol=node('ol',null,'steps');for(const s of t.steps){const li=node('li',null,'done');let text=kst(s.at)+' · '+(stageLabel[s.stage]||s.stage);if(s.ko)text+=' · '+s.ko;if(s.label)text+=' · '+s.label+' ('+status(s.state)+')';if(s.routine&&!s.label)text+=' · '+s.routine;if(s.player_id)text+=' · '+(labels[s.player_id]||s.player_id);if(s.version)text+=' v'+s.version;if(s.decision)text+=' · '+status(s.decision);if(s.outcome)text+=' · '+s.outcome;li.textContent=text;ol.append(li)}
 if(t.domains){box.append(node('p',t.domains.map(x=>x.ko+' '+x.work_items+'건').join(' · '),'meta'))}
 const d=fold('전체 기록 '+t.steps.length+'건');d.append(ol);box.append(d);return box;
}
async function playerGames(){
 const sc=await api('schedule');const inbox=await api('team-inbox');const c=C();
 const prep=block('내 경기 준비 자료');const mine=inbox.filter(i=>i.payload.routine==='player_prep');if(!mine.length)prep.append(empty('전달된 준비 자료가 아직 없습니다.'));mine.forEach((i,n)=>prep.append(deliveredCard(i,n===0)));
 const list=block('경기');const ul=node('div',null,'list');for(const m of [...sc.matches].sort((a,b)=>b.starts_at-a.starts_at))ul.append(listRow({title:m.opponent+'전',chips:stateChip(m.status),meta:[kst(m.starts_at)]}));
 if(sc.matches.length)list.append(ul);else list.append(empty('등록된 경기가 없습니다.'));
 c.append(prep,list);
}

/* ---------- training ---------- */
async function training(){
 const sc=await api('schedule');const c=C();
 const f=block('훈련 일정');const ul=node('div',null,'list');
 for(const t of sc.trainings)ul.append(listRow({title:t.focus,chips:stateChip(t.status),meta:[kst(t.starts_at)],actions:t.status==='scheduled'?rowActions(btn('훈련 종료 · 과제 확인 시작',async()=>{await api('trainings/end',{session_id:t.session_id});await api('routines/run',{});await render();done('훈련을 종료했습니다. 과제 확인이 시작됩니다.')})):null}));
 if(sc.trainings.length)f.append(ul);else f.append(empty('등록된 훈련이 없습니다.'));
 const add=fold('훈련 추가',!sc.trainings.length);const form=node('div',null,'form');const focus=input(form,'훈련 중점','',false);
 const req=rid();form.append(rowActions(btn('내일 훈련 추가',async()=>{await api('trainings',{starts_at:sc.now+86400,ends_at:sc.now+86400+7200,focus:focus.value,request_id:req});await render();done('내일 훈련을 추가했습니다.')})));add.append(form);f.append(add);c.append(f);
 const work=(await api('work')).filter(w=>['training_plan','training_task','task_check'].includes(w.routine));const b=block('훈련 업무');if(!work.length)b.append(empty('경기가 끝나면 훈련 개선안이 자동으로 준비됩니다.'));
 for(const w of work)b.append(workCard(w));c.append(b);
}
async function playerTraining(){
 const sc=await api('schedule');const inbox=await api('team-inbox');const c=C();
 const b=block('내 훈련 과제');const mine=inbox.filter(i=>i.payload.routine==='training_task');if(!mine.length)b.append(empty('받은 훈련 과제가 없습니다.'));mine.forEach((i,n)=>b.append(deliveredCard(i,n===0&&!i.ack)));
 const t=block('훈련 일정');const ul=node('div',null,'list');for(const x of sc.trainings)ul.append(listRow({title:x.focus,chips:stateChip(x.status),meta:[kst(x.starts_at)]}));
 if(sc.trainings.length)t.append(ul);else t.append(empty('예정된 훈련이 없습니다.'));c.append(b,t);
}

/* ---------- schedule (team operations) ---------- */
async function schedule(){
 const sc=await api('schedule');const c=C();
 const rows=[...sc.matches.map(m=>({at:m.starts_at,title:m.opponent+'전',kind:'경기',s:m.status})),...sc.trainings.map(t=>({at:t.starts_at,title:t.focus,kind:'훈련',s:t.status}))].sort((a,b)=>a.at-b.at);
 const next=rows.filter(r=>r.at>=sc.now),before=rows.filter(r=>r.at<sc.now).reverse();
 const top=block('다가오는 일정');top.append(node('p','현재 '+(sc.origin==='demo_replay'?'가상 시간 ':'')+kst(sc.now),'meta'));
 const ul=node('div',null,'list');for(const r of next)ul.append(listRow({title:r.kind+' · '+r.title,chips:stateChip(r.s),meta:[kst(r.at),dday(sc.now,r.at)]}));
 if(next.length)top.append(ul);else top.append(empty('예정된 일정이 없습니다.'));c.append(top);
 if(sc.jobs){const pending=sc.jobs.filter(x=>x.state==='pending'),running=sc.jobs.filter(x=>x.state==='running');
  const j=block('CREWUS 업무 루틴');j.append(node('p','일정·기록·피드백이 바뀌면 필요한 업무가 자동으로 예약됩니다. 같은 일은 두 번 만들지 않습니다.','meta'));
  const stats=node('div',null,'stat-row');for(const [label,v] of [['대기',pending.length],['실행 중',running.length],['전체',sc.jobs.length]]){const s=node('div',null,'stat');s.append(node('div',label,'stat-label'),node('div',String(v),'stat-value'));stats.append(s)}j.append(stats);
  const jl=node('div',null,'list');jl.style.marginTop='var(--space-6)';for(const x of [...pending,...running,...sc.jobs.filter(x=>!['pending','running'].includes(x.state)).reverse()].slice(0,20))jl.append(listRow({title:x.label,chips:stateChip(x.state),meta:[kst(x.due_at)]}));j.append(jl);
  const d=fold('이벤트 기록');for(const t of sc.triggers.slice().reverse().slice(0,20))d.append(node('p',kst(t.occurred_at)+' · '+t.ko+(t.origin==='demo_replay'?' · 시연':''),'meta'));j.append(d);c.append(j)}
 if(before.length){const p=block('지난 일정');const pl=node('div',null,'list');for(const r of before.slice(0,10))pl.append(listRow({title:r.kind+' · '+r.title,chips:stateChip(r.s),meta:[kst(r.at)]}));p.append(pl);c.append(p)}
}

/* ---------- staff (work review, knowledge, agent proposals, personalization, chat) ---------- */
async function staffPage(){
 const items=[['work','업무 검토'],['knowledge','팀 지식'],['proposals','Agent 판단 제안'],['runs','실행 기록'],['chat','스태프 채팅']];if(isDirector())items.splice(3,0,['profile','감독 개인화']);
 if(!state.sub)state.sub='work';subNav(items);
 if(state.sub==='work')return workList();if(state.sub==='knowledge')return knowledge();if(state.sub==='proposals')return proposals();if(state.sub==='runs')return runs();if(state.sub==='profile')return profile();return chat();
}
async function playerStaff(){return chat()}
async function workList(){
 const list=await api('work');const c=C();
 const groups=[['검토 대기',w=>w.state==='draft'||w.state==='stale'],['승인됨 · 전달 대기',w=>w.state==='approved'],['전달·완료',w=>['delivered','acknowledged','completed'].includes(w.state)],['거절·취소',w=>['rejected','cancelled'].includes(w.state)]];
 for(const [title,f] of groups){const items=list.filter(f);const b=block(title+' '+items.length+'건');if(!items.length)b.append(empty('없습니다.'));
  const show=title==='검토 대기'?items:items.slice(0,6);
  /* One emphasised action per screen: the opened item, else the first item waiting for review. */
  const lead=title==='검토 대기'?(show.find(w=>w.work_id===state.selected)||show[0]):null;for(const w of show)b.append(workCard(w,w===lead));
  if(items.length>show.length)b.append(node('p','최근 '+show.length+'건만 표시합니다.','meta'));c.append(b)}
}
function workCard(w,lead=true){
 const p=w.payload;const base={work_id:w.work_id,version:w.version,payload_hash:w.payload_hash};
 const meta=[p.domain_ko,w.player_id?labels[w.player_id]||w.player_id:null,(p.capabilities||[]).map(r=>roleLabel[r]||r).join(', ')||null,'v'+w.version,originText(p.origin)];
 const body=node('div');if(p.interpreter)body.append(node('p','통역: '+p.interpreter.source_language+' → '+p.interpreter.target_language+' · '+(p.interpreter.translation?'감독 번역 포함':'감독 번역 필요 (전달 전)'),'meta'));
 if(p.agent)body.append(agentPrepBlock(p.agent));
 else if(p.generator)body.append(node('p','작성: CREWUS 규칙 기반 초안 · 수치는 기록에서 계산','meta'));
 const det=node('div');if(p.details?.metrics){for(const m of p.details.metrics.filter(m=>m.metric===p.focus?.metric))det.append(metricBlock(m))}
 if(p.details?.knowledge_used?.length){det.append(node('h4','사용한 팀 지식'));for(const k of p.details.knowledge_used)det.append(node('p','['+(kindLabel[k.kind]||k.kind)+' · '+(labels[k.author_id]||k.author_id)+' · v'+k.version+'] '+k.text,'meta'))}
 if(p.details?.synthesis?.length){const layer={record:'경기 기록',goal:'승인된 목표',training_outcome:'훈련 결과',director:'감독 지식',coach:'코치 지식'};det.prepend(node('h4','이 자료에 쓰인 출처'),node('p',[...new Set(p.details.synthesis.map(x=>x.layer))].map(k=>layer[k]||k).join(' · ')))}
 if(p.details?.excluded_open_conflicts)det.append(node('p','검토 대기 중인 충돌 지식 '+p.details.excluded_open_conflicts+'건은 제외했습니다.','meta'));
 if(p.generator)det.append(node('p','초안 생성기 '+p.generator,'meta'));
 details(det,'원본 데이터',{...p,details:undefined});
 const acts=node('div');
 if(isDirector()&&w.state==='draft')acts.append(rowActions(btn('승인',async()=>{await api('work/review',{...base,decision:'approved'});await render();done('승인했습니다.')},lead?'primary':''),btn('거절',async()=>{await api('work/review',{...base,decision:'rejected',reason:prompt('거절 사유')||''});await render();done('거절했습니다. 사유는 다음 초안에 반영됩니다.')}),btn('취소',async()=>{await api('work/review',{...base,decision:'cancelled'});await render();done('업무를 취소했습니다.')})));
 if(isDirector()&&w.state==='approved'){const row=[];if(w.audience==='player')row.push(btn('선수에게 전달',async()=>{const r=await api('work/deliver',base);await render();r.regenerated?notice('승인 뒤 입력(기록·지식)이 바뀌어 새 초안을 만들었습니다. 다시 검토해 주세요.'):r.duplicate?notice('이미 전달된 버전입니다.'):done('승인된 버전을 전달했습니다.')},'primary'));row.push(btn('승인 취소',async()=>{const why=prompt('승인 취소 사유');if(why){await api('work/revoke',{...base,reason:why});await render();done('승인을 취소했습니다.')}}));acts.append(rowActions(...row))}
 if(['draft','approved','stale'].includes(w.state)){const ed=fold('수정하기');const ct=input(ed,'결론',p.summary.conclusion,false);const pts=input(ed,'핵심 (한 줄에 하나, 최대 3개)',p.summary.points.map(x=>x.text).join('\n'));
  const tr=p.interpreter&&isDirector()?input(ed,'번역 ('+p.interpreter.target_language+')',p.interpreter.translation||''):null;const why=input(ed,'수정 사유','',false);
  ed.append(rowActions(btn('새 버전 저장',async()=>{await api('work/revise',{...base,conclusion:ct.value,points:pts.value.split('\n').map(s=>s.trim()).filter(Boolean),translation:tr&&tr.value?tr.value:null,reason:why.value});await render();done('새 버전을 저장했습니다.')})));acts.append(ed)}
 if(['approved','delivered','acknowledged'].includes(w.state)&&w.audience!=='director'){const of=fold('결과 기록하기');const o=select(of,'결과',[['done','완료'],['partly_done','일부'],['not_done','미완료'],['no_longer_needed','필요 없어짐']],'done');const n=input(of,'결과 메모','',false);of.append(rowActions(btn('결과 저장',async()=>{await api('work/outcome',{work_id:w.work_id,outcome:o.value,notes:n.value});await render();done('결과를 저장했습니다.')})));acts.append(of)}
 const card=summaryCard(p.summary,{title:p.title,chips:[stateChip(w.state)],meta,body,details:det,actions:acts});if(state.selected===w.work_id)card.classList.add('selected');return card;
}
async function knowledge(){
 const data=await api('knowledge');const c=C();const names={...labels,...data.names};
 const open=data.conflicts.filter(x=>x.status==='open');
 if(open.length){const b=block('감독·코치 의견 충돌 '+open.length+'건');b.append(node('p','충돌한 두 지식은 해결 전까지 선수 자료에서 빠집니다.','meta'));const byId=Object.fromEntries(data.knowledge.map(k=>[k.knowledge_id,k]));
  const ul=node('div',null,'list');
  for(const x of open){const body=[x.a_id,x.b_id].map(id=>byId[id]).filter(Boolean).map(k=>node('p',(names[k.author_id]||k.author_id)+' ('+k.stance+'): '+k.text));
   ul.append(listRow({chips:chip('검토 필요','accent'),body,actions:isDirector()?rowActions(btn('첫째 유지',async()=>{await api('conflicts/resolve',{conflict_id:x.conflict_id,keep:x.a_id});await render();done('충돌을 정리했습니다.')}),btn('둘째 유지',async()=>{await api('conflicts/resolve',{conflict_id:x.conflict_id,keep:x.b_id});await render();done('충돌을 정리했습니다.')}),btn('둘 다 유지',async()=>{await api('conflicts/resolve',{conflict_id:x.conflict_id,keep:'both'});await render();done('충돌을 정리했습니다.')})):null}))}
  b.append(ul);c.append(b)}
 const active=data.knowledge.filter(k=>k.status==='active');
 const f=fold('지식 추가');const form=node('div',null,'form');const kind=select(form,'종류',Object.entries(kindLabel).filter(([k])=>isDirector()||!['philosophy','team_principle'].includes(k)),'coaching_method');
 const scope=select(form,'적용 범위',Object.entries(scopeLabel),'team');const sid=input(form,'범위 대상 (포지션 OH/OP/MB/S/L, 선수 ID, 상대 팀 이름, 경기 ID)','',false);
 const topic=select(form,'주제 (충돌 확인용, 선택)',[['','없음'],['reception','리시브'],['attack','공격'],['serve','서브'],['block','블로킹'],['dig','디그'],['workload','훈련량'],['communication','소통']],'');
 const stance=select(form,'방향',[['emphasize','강조'],['avoid','피함'],['limit','제한']],'emphasize');const text=input(form,'내용');
 const once=checkbox(form,'이번 경기에만 적용 (일회성 지시)');const priv=checkbox(form,'비공개 메모 (나만 보기, 자료에 쓰지 않음)');
 const req=rid();form.append(rowActions(btn('저장',async()=>{const r=await api('knowledge',{request_id:req,kind:kind.value,text:text.value,scope_type:scope.value,scope_id:scope.value==='team'?'team':sid.value,persistence:once.checked?'one_time':'standing',visibility:priv.checked?'private':'team_staff',topic:topic.value||null,stance:topic.value?stance.value:null});await render();r.conflicts.length?notice('다른 의견과 충돌합니다. 감독 검토를 요청했습니다.'):done('저장했습니다. 관련 선수 자료가 다시 검토됩니다.')},'primary')));f.append(form);
 const list=block('팀 지식 '+active.length+'건');list.append(f);const ul=node('div',null,'list');
 for(const k of active){const mine=k.author_id===state.identity.actor_id;
  const chips=[k.visibility==='private'?chip('비공개','warn'):null,k.persistence==='one_time'?chip('일회성'):null,k.in_open_conflict?chip('충돌 검토 중','warn'):null];
  const acts=[];const r=listRow({title:k.text,chips,meta:[kindLabel[k.kind]||k.kind,scopeLabel[k.scope_type]+(k.scope_type==='team'?'':' · '+(labels[k.scope_id]||k.scope_id)),names[k.author_id]||k.author_id,'v'+k.version,kst(k.updated_at),'출처 '+k.source]});
  acts.push(btn('변경 이력',async()=>{const h=await api('knowledge/'+encodeURIComponent(k.knowledge_id)+'/history');r.querySelector(':scope > details.history')?.remove();const d=details(r,'변경 이력',h);d.classList.add('history');d.open=true}));
  if(mine&&k.visibility==='private')acts.push(btn('팀에 공유',async()=>{await api('knowledge/share',{knowledge_id:k.knowledge_id});await render();done('팀에 공유했습니다.')}));
  if(mine||(isDirector()&&k.visibility==='team_staff'))acts.push(btn('보관',async()=>{await api('knowledge/archive',{knowledge_id:k.knowledge_id});await render();done('보관했습니다.')}));
  r.append(rowActions(...acts));
  if(mine){const ed=fold('수정');const t=input(ed,'내용',k.text);ed.append(rowActions(btn('저장',async()=>{await api('knowledge/update',{knowledge_id:k.knowledge_id,text:t.value});await render();done('수정했습니다.')})));r.append(ed)}
  ul.append(r)}
 if(active.length)list.append(ul);else list.append(empty('등록된 팀 지식이 없습니다.'));
 c.append(list);
}
async function chat(){
 const c=C();const b=block('스태프에게 묻기');b.append(node('p','준비·승인된 자료와 저장된 분석에서 먼저 답합니다. 대화는 나만 봅니다.','meta'));
 const form=node('div',null,'form');const q=input(form,'질문','',false);const fwd=state.identity.role==='player'?checkbox(form,'답이 없으면 코치에게 질문 전달'):null;
 form.append(rowActions(btn('묻기',async()=>{const r=await api('chat',{question:q.value,forward:!!fwd?.checked});await render();if(r.repeated)notice('같은 질문입니다. 기록이 바뀌지 않아 앞선 답을 그대로 보여 드립니다.')},'primary')));b.append(form);c.append(b);
 const hist=await api('chat');const h=block('최근 대화');if(!hist.length)h.append(empty('대화가 없습니다.'));
 for(const x of hist)h.append(summaryCard(x.answer.summary,{title:'질문: '+x.question,chips:[chip({prepared_material:'준비된 자료',skill_engine:'저장된 분석',analysis_engine:'저장된 분석',none:'자료 없음'}[x.answer.answer_source]||x.answer.answer_source,x.answer.answer_source==='none'?'muted':''),x.answer.forwarded_work_id?chip('코치에게 전달됨','accent'):null],meta:[x.answer.analysis?'데이터 버전 '+x.answer.analysis.data_version:null]}));
 c.append(h);
}

/* ---------- Phase 1/2 screens kept: live score observation loop, agent proposals, director personalization ---------- */
function provenanceText(p){if(!p)return '출처 확인 필요';if(p.content_kind==='synthetic')return p.input_kind==='controlled_video'?'합성 · 통제 렌더 영상 · 실제 경기 아님':'합성 입력 · 실제 경기 아님';if(p.content_kind==='consented')return '실측 · 권한 확인 영상의 점수판 판독 (녹화 재생) · 선수·기술은 미측정';return '출처 확인 필요'}
function evidenceVideo(parent,id){const v=node('video');v.controls=true;v.preload='metadata';v.src='/api/evidence/'+encodeURIComponent(id);parent.append(node('p','근거 영상 '+id.slice(0,12),'meta'),v)}
function roles(list){return node('p','필요 직무: '+list.map(r=>roleLabel[r]||r).join(', '),'meta')}
async function replay(followup=null,observationNotes='',reviewRequested=false,ourSide=null){notice('영상 프레임을 읽고 있습니다. 실제 Agent 실행에는 시간이 걸릴 수 있습니다.');const d=await api(followup?'followup-replay':'replay',followup?{issue_id:followup}:{observation_notes:observationNotes,review_requested:reviewRequested,our_side:ourSide});
 const outcome=d.service_outcome==='safe_hold_model_validation_failed'?'모델 판단이 검증을 통과하지 못해 안전하게 보류했습니다 (초안·전달 없음)':String(d.service_outcome||'').startsWith('server_guard_')?'서버 안전장치가 보류했습니다 (모델 호출 없음 · Agent 판단 아님)':(d.status||d.decision||'완료');state.selected=d.issue_id||followup;await render();notice('처리 결과: '+outcome+(d.warning?' · '+d.warning:''))}
async function issues(){
 const list=await api('issues');const c=C();
 if(isDirector()){const top=block('점수판 관찰');top.append(node('p','자체 제작 통제 영상에서 점수판을 실제로 읽습니다. 경기·선수 인식 성능은 시연하지 않습니다.','meta'));
  const form=node('div',null,'form');const note=input(form,'이번 관찰에만 적용할 일회성 지시 (선택)');const side=select(form,'우리 팀 위치',[['','미지정'],['home','홈 (점수판 왼쪽)'],['away','원정 (점수판 오른쪽)']],'');const review=checkbox(form,'이 관찰을 복기·추가 근거 수집 과제로 검토 요청 (선택)');
  form.append(rowActions(btn('통제 영상 재생 및 Agent 판단',()=>replay(null,note.value,review.checked,side.value||null),'primary')));top.append(form);c.append(top)}
 else c.append(node('p','자체 제작 통제 영상에서 점수판을 실제로 읽은 관찰입니다. 실행은 감독만 할 수 있습니다.','meta'));
 const split=node('div',null,'split');const left=node('section'),right=node('section',null,'detail');left.append(node('h2','관찰된 이슈'));
 if(!list.length)left.append(empty('아직 기록된 이슈가 없습니다.'));
 const ul=node('div',null,'list');
 for(const i of list)ul.append(listRow({title:'이슈 '+(i.issue_id||'').slice(0,12),chips:[stateChip(i.state),i.agent_status==='model_failed_safe_hold'?chip('모델 검증 실패 · 안전 보류','warn'):null,i.agent_status==='server_guard_hold'?chip('서버 안전장치 보류','warn'):null],selected:state.selected===i.issue_id,actions:rowActions(btn('상세 보기',async()=>{state.selected=i.issue_id;await render()}))}));
 if(list.length)left.append(ul);
 if(state.selected){const i=await api('issues/'+encodeURIComponent(state.selected));right.append(node('h2','이슈 상세'),metaLine([stateChip(i.state)],[provenanceText(i.provenance)]));
  if(i.agent_status==='model_failed_safe_hold')right.append(node('p','모델 판단이 검증을 통과하지 못했습니다. 허위 근거나 전달 없이 보류 중입니다. Agent 판단 결과가 아니라 서비스의 안전 보류입니다.','meta'));
  if(i.agent_status==='server_guard_hold')right.append(node('p','근거가 검증되지 않았거나 이미 처리된 이슈라서 서버 안전장치가 보류했습니다. 모델을 호출하지 않았으며 Agent 판단이 아닙니다.','meta'));
  const score=i.analytics?.last_display_score;if(Array.isArray(score)){const s=node('div',null,'stat');s.append(node('div','관찰된 표시 점수','stat-label'),node('div',score.join(' : '),'score'),node('p','공식 경기 스코어 또는 기술·전술의 원인을 의미하지 않습니다.','meta'));right.append(s)}
  const decision=i.decisions?.at(-1);if(decision){right.append(node('h3','최근 Agent 판단 · '+status(decision.decision)),node('p',decision.reason||'','meta'));if(decision.staff_roles?.length)right.append(roles(decision.staff_roles));judgmentBlock(right,decision.judgment)}
  const acts=[btn('업무 완결 기록',async()=>{const t=await api('issues/'+encodeURIComponent(i.issue_id)+'/timeline');issueTimeline(right,t)})];
  if(isDirector()&&['observed','followup_observed'].includes(i.state))acts.push(btn('Agent 판단 다시 요청',async()=>{const d=await api('decide',{issue_id:i.issue_id});await render();notice(d.service_outcome==='safe_hold_model_validation_failed'?'모델 검증 실패 · 안전 보류':(d.status||d.decision||'판단 기록됨'))}));
  if(isDirector()&&['delivered','followup','ongoing','insufficient_evidence'].includes(i.state))acts.push(btn('후속 통제 영상 관찰',()=>replay(i.issue_id)));
  right.append(rowActions(...acts));
  if(isDirector()&&i.state==='followup_observed'){const t=input(right,'후속 확인 메모');right.append(rowActions(...[['ongoing','진행 중'],['resolved','해결'],['insufficient_evidence','근거 부족']].map(([s,l])=>btn(l,async()=>{await api('followup',{issue_id:i.issue_id,outcome:s,notes:t.value});await render();done('후속 결과를 기록했습니다.')}))))}
  const ev=i.evidence||[];const ids=ev.slice(-3).map(e=>typeof e==='string'?e:e.evidence_id).filter(Boolean);if(ids.length){const f=fold('근거 영상 '+ids.length+'개',true);for(const id of ids)evidenceVideo(f,id);right.append(f)}
  details(right,'관찰 · 객관적 통계 · Agent 실행 기록',i);
 }else right.append(empty('이슈를 선택하면 근거와 실행 기록을 확인할 수 있습니다.'));
 split.append(left,right);c.append(split);
}
function issueTimeline(parent,t){parent.querySelector('.timeline')?.remove();const box=node('section',null,'timeline');box.append(node('h3','업무 완결 기록 · '+(t.loop_complete?'관찰부터 후속 결과까지 완결':'진행 중')));const ol=node('ol',null,'steps');
 for(const s of t.steps){const li=node('li',null,'done');let text=stageLabel[s.stage]||s.stage;if(s.decision)text+=' · '+status(s.decision);if(s.version)text+=' · v'+s.version;if(s.staff_roles?.length)text+=' · '+s.staff_roles.map(r=>roleLabel[r]||r).join(', ');if(s.outcome)text+=' · '+status(s.outcome);if(s.reason)text+=' · 사유: '+s.reason;li.textContent=text;ol.append(li)}
 box.append(ol);parent.append(box)}
function payloadOf(p){return p.payload||{}}
function addDraft(parent,p){const d=payloadOf(p);parent.append(node('p',d.draft||p.draft||'초안 없음','full'));
 if(d.translation)parent.append(node('p','번역 ('+d.translation.language+'): '+d.translation.text,'full'));
 if(d.provenance)parent.append(node('p',provenanceText(d.provenance),'meta full'));
 const pkg=d.work_package;if(pkg){parent.append(node('p',(pkg.roles?.length?'필요 직무: '+pkg.roles.map(r=>roleLabel[r]||r).join(', ')+' · ':'')+(pkg.audience==='player'?'승인 후 선수 수신함으로 전달되는 업무':'스태프 업무 · 선수에게 전달하지 않음'),'meta full'));
  const sec=pkg.sections||{};if(sec.performance_analyst){const f=fold('전력분석 · 검증된 통계 원본');f.append(node('pre',JSON.stringify(sec.performance_analyst.statistics,null,1),'data'));parent.append(f)}
  if(sec.video_analyst){const box=node('div',null,'surface');box.append(node('h3','영상분석 · 클립 타임라인'));for(const c of sec.video_analyst.clips)box.append(node('p',(c.first_ms/1000).toFixed(1)+'s–'+(c.last_ms/1000).toFixed(1)+'s · 표시 점수 '+c.display_score.join(' : '),'meta'));parent.append(box)}
  if(sec.interpreter)parent.append(node('p','통역: '+sec.interpreter.source_language+' → '+sec.interpreter.target_language+' · '+(sec.interpreter.translation?'감독 제공 번역 포함':'감독 번역 필요 (전달 전 승인 대상)'),'meta full'))}
 if(d.applied_preferences?.length){const box=node('div',null,'surface');box.append(node('h3','이번 초안에 반영된 감독 선호·이전 수정'));for(const a of d.applied_preferences)box.append(node('p','['+(sourceLabel[a.source]||a.source)+'] '+a.text,'meta'));parent.append(box)}
 if(d.reason)parent.append(node('p','검토 근거: '+d.reason,'meta full'));judgmentBlock(parent,d.judgment);if(d.evidence_refs?.length){const f=fold('근거 영상 '+d.evidence_refs.length+'개');for(const id of d.evidence_refs)evidenceVideo(f,id);parent.append(f)}}
/* phase4-staff-v4: the server states the facts; the Agent only judges. Shown apart so the two are never confused. */
function judgmentBlock(parent,j){
 if(!j)return;const box=node('div',null,'surface');box.append(node('h3','서버가 검증한 사실'),node('p','점수·연속 득점·근거 상태는 독립 분석 엔진이 계산했습니다. Agent는 숫자를 만들지 않고 필요성·중요도·직무만 판단합니다.','meta'));
 const ul=node('ul',null,'facts');for(const f of j.facts||[]){const li=node('li',f.ko+' ');if(f.cited)li.append(chip('Agent가 인용','accent'));if(f.status==='small_sample')li.append(chip('표본 적음','muted'));ul.append(li)}box.append(ul);
 const imp={high:'높음',medium:'보통',low:'낮음'},rel={calls_for_action:'감독 철학상 개입 필요',calls_for_no_action:'감독 철학상 개입 불필요',not_addressed:'감독 선호에 해당 없음'};
 box.append(node('p','Agent 판단 · 중요도 '+(imp[j.importance]||j.importance)+' · '+(rel[j.coach_relation]||j.coach_relation),'meta'));
 if(j.guidance?.length){box.append(node('h4','Agent가 적용한 감독 지침'));for(const g of j.guidance){const row=node('p',null,'meta');row.append(chip(g.bearing==='supports'?'개입 근거':'개입 반대',g.bearing==='supports'?'accent':'muted'),document.createTextNode(' ['+(guidanceKind[g.kind]||g.kind)+'] '+g.text));box.append(row)}}
 if(j.condition_checks?.length){box.append(node('h4','조건 확인 · 분석 엔진 계산'));for(const c of j.condition_checks){if(c.bearing==='not_a_condition'||c.bearing==='closed')continue;const row=node('p',null,'meta');row.append(chip(c.met?'충족':'미충족',c.met?'accent':'muted'),document.createTextNode(' '+(quantityKo[c.quantity]||c.quantity)+' '+c.value_now+' (기준 '+c.comparison+' '+c.value+') · 지침 '+c.ref+(saysKo[c.guidance_says]?' · Agent가 읽은 뜻: '+saysKo[c.guidance_says]:'')));box.append(row)}}
 if(j.coach_focus)box.append(node('p','서버가 붙인 감독 중점: '+j.coach_focus,'meta'));if(j.limitation)box.append(node('p',j.limitation,'meta'));parent.append(box)}
const guidanceKind={focus:'중점',tactical_philosophy:'전술 철학',intervention_preference:'개입 기준',priority_metrics:'우선 지표',feedback_style:'피드백 방식',standing_preference:'감독 직접 입력',revision_lesson:'초안 수정 교훈',rejection_lesson:'거절 교훈',one_time_instruction:'일회성 지시'};
const saysKo={task_when_true:'참이면 과제',task_only_when_true:'참일 때만 과제',no_task_when_true:'참이면 과제 없음'};
const quantityKo={opponent_points_in_a_row_now:'상대 현재 연속 득점',our_points_in_a_row_now:'우리 팀 현재 연속 득점',points_in_a_row_now_by_either_team:'현재 연속 득점',opponent_lead_in_points:'상대 리드',our_lead_in_points:'우리 팀 리드',opponent_total_score:'상대 점수',our_total_score:'우리 팀 점수',highest_total_score:'높은 쪽 점수'};
/* Per-player preparation: who chose the focus. The text and numbers are always composed by the server from verified records. */
function agentPrepBlock(a){
 const box=node('div');
 if(a.status==='valid'){box.append(metaLine([chip('CREWUS Agent 선택','accent')],[a.contract]));box.append(node('p','초점과 지침은 Agent가 골랐고, 문장과 수치는 서버가 검증된 기록에서 구성했습니다.','meta'));if(a.reason)box.append(node('p','선택 이유: '+a.reason,'meta'))}
 else{box.append(metaLine([chip('Agent 출력 보류 · 규칙 기반 초안 표시','warn')]));box.append(node('p','Agent 출력이 무결성 검사를 통과하지 못해 사용하지 않았습니다. 아래는 규칙 기반 초안입니다.','meta'))}
 if(a.run_id&&isStaff())box.append(rowActions(btn('실행 기록',async()=>{const r=await api('agent-runs/'+encodeURIComponent(a.run_id));box.querySelector(':scope > details')?.remove();box.append(runFold(r))})));
 return box}
function runFold(r){
 const rec=r.record||{};const f=fold('실행 기록 '+r.run_id,true);
 f.append(node('p','모델 '+r.model+' · 계약 '+r.contract+' · '+(r.elapsed_seconds??'—')+'초 · 상태 '+(r.status==='valid'?'유효':'보류')+' · 로컬 구조화 기록 (LangSmith 미연결)','meta'));
 const calls=(rec.trace||[]).filter(t=>t.tool);if(calls.length){const ol=node('ol',null,'steps');for(const t of calls){const li=node('li',t.tool+(t.args&&Object.keys(t.args).length?' '+JSON.stringify(t.args):''),'done');ol.append(li)}f.append(node('h4','도구 호출 순서'),ol)}
 if(rec.review_attempted)f.append(node('p','무결성 재검토 1회: '+(rec.review_findings||[]).join(', '),'meta'));
 if(rec.validation_errors?.length)f.append(node('p','검증 오류: '+rec.validation_errors.join(', '),'meta'));
 details(f,'전체 기록',rec);return f}
async function runs(){
 const list=await api('agent-runs');const b=block('Agent 실행 기록 '+list.length+'건');
 b.append(node('p','선수별 준비 자료를 만들 때 Agent가 읽은 자료, 도구 호출, 선택과 검증 결과입니다. 이 기기 안에만 저장됩니다.','meta'));
 if(!list.length)b.append(empty('아직 실행 기록이 없습니다. 서버를 --team-agent 로 실행하면 기록됩니다.'));
 const ul=node('div',null,'list');
 for(const r of list.slice().reverse()){const ok=r.status==='valid'||r.status==='wiring_only';const row=listRow({title:labels[r.player_id]||r.player_id||'',chips:chip(ok?'유효':'보류',ok?'done':'warn'),meta:[r.contract,r.model,(r.elapsed_seconds??'—')+'초']});
  row.append(rowActions(btn('상세 보기',async()=>{const d=await api('agent-runs/'+encodeURIComponent(r.run_id));row.querySelector(':scope > details')?.remove();row.append(runFold(d))})));ul.append(row)}
 if(list.length)b.append(ul);C().append(b)}
async function proposals(){
 const list=await api('proposals');const section=block('Agent 판단 제안 (점수판 관찰)');if(!list.length)section.append(empty('검토 가능한 초안이 없습니다. Agent 판단이 검증을 통과하지 못하면 초안이 생성되지 않습니다.'));
 for(const p of list){const card=node('article',null,'card');card.append(metaLine([stateChip(p.state)],['업무 '+(p.proposal_id||'').slice(0,12),'v'+p.version]));addDraft(card,p);
  const base={proposal_id:p.proposal_id,version:p.version,payload_hash:p.payload_hash};
  if(p.state==='draft'){const acts=[];if(isDirector())acts.push(btn('승인',async()=>{await api('review',{...base,decision:'approved',reason:why.value});await render();done('승인했습니다.')},'primary'),btn('거절',async()=>{await api('review',{...base,decision:'rejected',reason:why.value,remember_reason:!!keep?.checked});await render();done('거절했습니다.')}),btn('취소',async()=>{await api('review',{...base,decision:'cancelled',reason:why.value});await render();done('취소했습니다.')}));
   const ed=fold('초안 수정·사유 입력');const t=input(ed,'초안 수정',payloadOf(p).draft),why=input(ed,'수정 또는 거절 사유');
   const interp=payloadOf(p).work_package?.sections?.interpreter;const tr=interp?input(ed,'통역 ('+interp.target_language+') · 선수에게 전달될 번역',interp.translation||''):null;
   const keep=isDirector()?checkbox(ed,'이 사유를 다음 업무에도 적용 (지속 선호로 저장)'):null;
   ed.append(rowActions(btn('수정 저장 (새 버전)',async()=>{await api('revise',{...base,draft:t.value,reason:why.value,remember_reason:!!keep?.checked,translation:tr&&tr.value?tr.value:null});await render();done('새 버전을 저장했습니다.')})));
   if(acts.length)card.append(rowActions(...acts));card.append(ed)}
  const audience=payloadOf(p).work_package?.audience;
  if(p.state==='approved'&&isDirector()){if(audience==='staff')card.append(node('p','승인된 스태프 업무입니다. 선수 전달 단계가 없습니다.','meta'));else card.append(rowActions(btn('승인된 버전 선수 수신함에 전달',async()=>{await api('deliver',base);await render();done('선수 수신함에 전달했습니다.')},'primary')))}
  details(card,'버전 및 무결성 기록',p);section.append(card)}
 C().append(section)
}
async function profile(){
 const p=await api('profile');const section=block('감독 철학 및 명시 선호');section.append(node('p','직접 입력하거나 저장을 선택한 내용만 씁니다. 일회성 지시는 해당 관찰에만 적용되고, 개인화는 객관 통계를 바꾸지 않습니다. Agent는 감독 성향을 추론해 저장하지 않습니다.','meta'));
 const prefs=block('지속 선호 및 수정·거절 교훈');if(!p.preferences?.length)prefs.append(empty('저장된 지속 선호가 없습니다.'));
 const pl=node('div',null,'list');
 for(const x of p.preferences||[]){const r=listRow({chips:chip(sourceLabel[x.source]||x.source)});const t=input(r,'내용',x.text);r.append(rowActions(btn('수정 저장',async()=>{await api('preferences/update',{preference_id:x.preference_id,text:t.value});await render();done('수정했습니다.')}),btn('삭제',async()=>{await api('preferences/delete',{preference_id:x.preference_id});await render();done('삭제했습니다.')},'danger')));pl.append(r)}
 if(p.preferences?.length)prefs.append(pl);
 const af=fold('새 지속 선호 추가');const add=input(af,'내용');af.append(rowActions(btn('추가',async()=>{await api('preferences',{text:add.value});await render();done('추가했습니다.')})));prefs.append(af);
 const hist=block('개인화 변경 이력');if(!p.memory?.length)hist.append(empty('기록이 없습니다.'));
 const hl=node('div',null,'list');for(const m of p.memory||[])hl.append(listRow({chips:chip(m.persistent?'지속':'일회성'),body:node('p',JSON.stringify(m.changes)+(m.reason?' · 사유: '+m.reason:''),'meta'),actions:rowActions(btn('이력 삭제',async()=>{await api('memory/delete',{memory_id:m.id});await render();done('이력을 삭제했습니다.')}))}));if(p.memory?.length)hist.append(hl);
 const form=node('div',null,'form');const fields={};for(const [k,label] of [['tactical_philosophy','전술 철학'],['focus','중요한 관찰 지표'],['feedback_style','피드백 방식'],['intervention_preference','개입 선호']])fields[k]=input(form,label,typeof p[k]==='string'?p[k]:'');
 const priority=input(form,'중요 지표 (한 줄에 한 개)',Array.isArray(p.priority_metrics)?p.priority_metrics.join('\n'):'');const why=input(form,'변경 사유');form.append(rowActions(btn('철학 저장',async()=>{await api('profile',{changes:{...Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value||null])),priority_metrics:priority.value.split('\n').map(s=>s.trim()).filter(Boolean)},reason:why.value});await render();done('저장했습니다.')},'primary')));
 section.append(form);C().append(section,prefs,hist)
}
function legacyInboxCard(p){const r=node('article',null,'card');r.append(metaLine([chip('승인 및 전달됨','done')]));addDraft(r,p);if(p.feedback){r.append(node('p','응답 완료: '+(p.feedback.response?.message||'확인'),'meta'));return r}
 const t=input(r,'확인 및 질문');r.append(rowActions(btn('확인 응답 보내기',async()=>{await api('ack',{proposal_id:p.proposal_id,version:p.version,response:t.value||'확인했습니다.'});await render();done('응답을 보냈습니다.')})));return r}

$('refresh').onclick=()=>perform(render);$('logout').onclick=()=>perform(async()=>{await api('logout',{});state.identity=null;showLogin()});
$('menu').onclick=()=>{$('all-menu').hidden=!$('all-menu').hidden};
function applyTheme(t){document.documentElement.dataset.theme=t;$('theme').replaceChildren(node('span',t==='dark'?'라이트':'다크'),node('span',' 모드','wide'));document.querySelector('meta[name=theme-color]')?.setAttribute('content',t==='dark'?'#141414':'#FFFFFF')}
$('theme').onclick=()=>{const t=document.documentElement.dataset.theme==='dark'?'light':'dark';applyTheme(t);localStorage.setItem('crewus-theme',t)};
applyTheme(localStorage.getItem('crewus-theme')==='light'?'light':'dark');
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
initialize();
