"use strict";
const $=id=>document.getElementById(id);
const node=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x};
const btn=(label,fn,primary=false)=>{const b=node('button',label,primary?'primary':'');b.type='button';b.onclick=()=>perform(fn,b);return b};
const state={identity:null,tab:'issues',selected:null,busy:false};
const labels={director:'감독',coach:'코치',player:'선수',player2:'선수 2',other_director:'다른 팀 감독'};
const statusLabel={observed:'관찰됨',draft:'검토 대기',approved:'승인',rejected:'거절',cancelled:'취소',delivered:'전달 완료',followup:'후속 확인',followup_observed:'후속 관찰됨',resolved:'해결',ongoing:'진행 중',insufficient_evidence:'근거 부족',hold:'판단 보류',silent:'침묵',silence:'침묵',action:'개입'};
const status=s=>statusLabel[s]||s||'확인 중';
const clear=x=>x.replaceChildren();
function notice(t){$('notice').textContent=t||''}
async function api(path,body){
 const response=await fetch('/api/'+path,{method:body===undefined?'GET':'POST',credentials:'same-origin',headers:body===undefined?{}:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body),cache:'no-store'});
 const data=await response.json();if(!response.ok)throw Error(data.error||'요청 실패');return data;
}
async function perform(fn,button){
 if(state.busy)return;state.busy=true;if(button)button.disabled=true;notice('');
 try{await fn()}catch(e){notice(e.message||String(e))}finally{state.busy=false;if(button)button.disabled=false}
}
function sub(head,text){const x=node('div');x.append(node('h3',head),node('p',text,'meta'));return x}
function details(parent,title,data){const d=node('details');d.append(node('summary',title),node('pre',JSON.stringify(data,null,2),'data'));parent.append(d)}
function block(title){const section=node('section',null,'row');section.append(node('h2',title));return section}
function rowActions(...buttons){const x=node('div',null,'button-row');x.append(...buttons);return x}
function input(parent,label,v=''){const l=node('label',label),t=node('textarea');t.value=v||'';l.append(t);parent.append(l);return t}
function showLogin(){
 $('login').hidden=false;$('workspace').hidden=true;$('logout').hidden=true;$('identity').textContent='';
 clear($('roles'));['director','coach','player','player2','other_director'].forEach(role=>$('roles').append(btn(labels[role]+' 데모',async()=>{await api('demo-login',{role});await initialize()})));
}
async function initialize(){
 try{state.identity=await api('me');}
 catch(e){showLogin();return}
 $('login').hidden=true;$('workspace').hidden=false;$('logout').hidden=false;
 const r=state.identity.role;$('identity').textContent=(labels[r]||r)+' · '+state.identity.team_id;
 $('role-label').textContent=(labels[r]||r)+' 업무 공간';$('title').textContent=r==='player'?'내 업무':'팀 컨트롤타워';
 $('subtitle').textContent=r==='player'?'승인된 개인 과제와 근거를 확인하고 응답합니다.':'관찰된 변화, 근거, 검토 및 승인 대기 업무를 관리합니다.';
 state.tab=r==='player'?'inbox':'issues';state.selected=null;buildNav();await render();
}
function buildNav(){const n=$('navigation');clear(n);const items=state.identity.role==='player'?[['inbox','내 과제']]:[['issues','관찰 및 이슈'],['proposals','검토 및 승인'],['profile','감독 개인화']];for(const [id,label] of items){if(id==='profile'&&state.identity.role!=='director')continue;const b=btn(label,async()=>{state.tab=id;state.selected=null;buildNav();await render()});b.classList.toggle('active',state.tab===id);n.append(b)}}
async function render(){clear($('content'));if(state.tab==='issues')await issues();else if(state.tab==='proposals')await proposals();else if(state.tab==='profile')await profile();else await inbox()}
function provenanceText(p){if(!p)return '출처 확인 필요';if(p.content_kind==='synthetic')return p.input_kind==='controlled_video'?'통제 렌더 영상 · 실제 경기 아님':'합성 입력 · 실제 경기 아님';if(p.content_kind==='consented')return '운영자 권한 확인 영상 · 독립 경기 인증 미완료';return '출처 확인 필요'}
function evidenceVideo(parent,id){const v=node('video');v.controls=true;v.preload='metadata';v.src='/api/evidence/'+encodeURIComponent(id);parent.append(node('p','근거 '+id.slice(0,12)+'…','meta'),v)}
async function replay(followup=null,observationNotes="",reviewRequested=false){notice('영상 프레임을 읽고 있습니다. 실제 Agent 실행에는 시간이 걸릴 수 있습니다.');const d=await api(followup?'followup-replay':'replay',followup?{issue_id:followup}:{observation_notes:observationNotes,review_requested:reviewRequested});notice('처리 결과: '+(d.status||d.decision||'완료')+(d.warning?' · '+d.warning:''));state.selected=d.issue_id||followup;await render()}
async function issues(){
 const list=await api('issues');let top=block('경기 관찰');
 top.append(node('p','자체 제작 통제 영상에서 점수판을 실제 디코딩합니다. 경기·선수 인식 성능을 시연하지 않습니다.','meta'));
 if(state.identity.role==='director'){const note=input(top,'감독의 일회성 관찰 목적 (선택)');const review=node('input');review.type='checkbox';const label=node('label',' 이 관찰을 복기·추가 근거 수집 과제로 검토 요청 (선택)');label.prepend(review);top.append(label,rowActions(btn('통제 영상 재생 및 Agent 판단',()=>replay(null,note.value,review.checked),true)));}
 $('content').append(top);
 const split=node('div',null,'split');const left=node('section'),right=node('section',null,'detail');left.append(node('h2','관찰된 이슈'));
 if(!list.length)left.append(node('p','아직 기록된 이슈가 없습니다.','empty'));
 for(const i of list){const r=node('div',null,'row');r.append(node('span',status(i.state||i.status),'state'),node('p','이슈 '+(i.issue_id||'').slice(0,12),'meta'),btn('상세 보기',async()=>{state.selected=i.issue_id;await render()}));left.append(r)}
 if(state.selected){const i=await api('issues/'+encodeURIComponent(state.selected));right.append(node('h2','이슈 상세'),node('span',status(i.state||i.status),'state'),node('span',provenanceText(i.provenance),'state'),node('p',i.issue_id,'meta'));
  const score=i.analytics?.last_display_score;if(Array.isArray(score))right.append(node('h3','관찰된 표시 점수 '+score.join(' : ')),node('p','공식 경기 스코어 또는 기술·전술의 원인을 의미하지 않습니다.','meta'));
  const trans=i.analytics?.observed_single_point_transitions;if(trans)right.append(node('p','비교 가능한 단일 점수 전이 '+trans.denominator+'건 · 홈 '+trans.home+' / 원정 '+trans.away,'meta'));
  const decision=i.decisions?.at(-1);if(decision)right.append(sub('최근 Agent 판단 · '+status(decision.decision),decision.reason||''));
  const attempt=i.attempts?.at(-1);if(attempt)right.append(sub('검증되지 않은 실행','모델 결과가 무효이거나 실패하여 초안으로 연결되지 않았습니다. '+(attempt.validation_errors||[]).join(', ')));
  if(i.analytics?.warnings?.length)right.append(node('p',i.analytics.warnings.join(' · '),'meta'));
  details(right,'관찰 · 객관적 통계 · Agent 실행 기록',i);
  const ev=i.evidence||i.evidence_refs||i.observations?.at(-1)?.evidence_refs||[];for(const e of ev.slice(-3)){const id=typeof e==='string'?e:e.evidence_id;if(id)evidenceVideo(right,id)}
  if(state.identity.role==='director'&&['observed','followup_observed'].includes(i.state))right.append(rowActions(btn('Agent 판단 다시 요청',async()=>{const d=await api('decide',{issue_id:i.issue_id});notice(d.status||d.decision||'판단 기록됨');await render()})));
  if(state.identity.role==='director'&&['delivered','followup','ongoing','insufficient_evidence'].includes(i.state))right.append(rowActions(btn('후속 통제 영상 관찰',()=>replay(i.issue_id))));
  if(state.identity.role==='director'&&i.state==='followup_observed'){const t=input(right,'후속 확인 메모');for(const [s,l] of [['ongoing','진행 중'],['resolved','해결'],['insufficient_evidence','근거 부족']])right.append(btn(l,async()=>{await api('followup',{issue_id:i.issue_id,outcome:s,notes:t.value});await render()}))}
 }else right.append(node('p','이슈를 선택하면 근거와 실행 기록을 확인할 수 있습니다.','empty'));
 split.append(left,right);$('content').append(split);
}
function payloadOf(p){return p.payload||{}}
function addDraft(parent,p){const d=payloadOf(p);parent.append(node('p',d.draft||p.draft||'초안 없음'));if(d.provenance)parent.append(node('span',provenanceText(d.provenance),'state'));if(d.reason)parent.append(node('p','검토 근거: '+d.reason,'meta'));for(const id of (d.evidence_refs||[]))evidenceVideo(parent,id)}
async function proposals(){
 const list=await api('proposals');const section=block('업무 초안');if(!list.length)section.append(node('p','검토 가능한 초안이 없습니다. Agent 판단이 승인 기준에 못 미치면 전달 가능한 초안이 생성되지 않습니다.','empty'));
 for(const p of list){const r=node('div',null,'row');r.append(node('span',status(p.state),'state'),node('p','업무 '+(p.proposal_id||'').slice(0,12)+' · v'+p.version,'meta'));addDraft(r,p);
  const base={proposal_id:p.proposal_id,version:p.version,payload_hash:p.payload_hash};
  if(p.state==='draft'){const t=input(r,'초안 수정',payloadOf(p).draft),why=input(r,'수정 사유'),pref=state.identity.role==='director'?input(r,'지속 선호로 저장할 피드백 방식 (선택)'):null;r.append(rowActions(btn('수정 저장',async()=>{await api('revise',{...base,draft:t.value,reason:why.value,persistent_preference:pref?.value?{feedback_style:pref.value}:null});await render()})));
   if(state.identity.role==='director')r.append(rowActions(...['approved','rejected','cancelled'].map(s=>btn(status(s),async()=>{await api('review',{...base,decision:s,reason:why.value});await render()},s==='approved'))))}
  if(p.state==='approved'&&state.identity.role==='director')r.append(btn('승인된 버전 선수 수신함에 전달',async()=>{await api('deliver',base);await render()},true));
  details(r,'버전 및 무결성 기록',p);section.append(r)}
 $('content').append(section)
}
async function profile(){
 const p=await api('profile');const section=block('감독 철학 및 명시 선호');section.append(node('p','일회성 수정과 지속적으로 적용할 선호를 구분합니다. 개인화는 객관 통계에 영향을 주지 않습니다.','meta'));details(section,'현재 프로필 및 변경 이력',p);
 const current=p.profile||p;
 const fields={};for(const [k,label] of [['tactical_philosophy','전술 철학'],['focus','중요한 관찰 지표'],['feedback_style','피드백 방식'],['intervention_preference','개입 선호']])fields[k]=input(section,label,typeof current[k]==='string'?current[k]:'');
 const priority=input(section,'중요 지표 (한 줄에 한 개)',Array.isArray(current.priority_metrics)?current.priority_metrics.join('\n'):'');const why=input(section,'변경 사유');section.append(btn('지속 선호 저장',async()=>{await api('profile',{changes:{...Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value||null])),priority_metrics:priority.value.split('\n').map(s=>s.trim()).filter(Boolean)},reason:why.value});await render()},true));$('content').append(section)
}
async function inbox(){
 const list=await api('inbox');const section=block('승인된 개인 과제');if(!list.length)section.append(node('p','받은 업무가 없습니다.','empty'));for(const p of list){const r=node('div',null,'row');r.append(node('span','승인 및 전달됨','state'),node('p','업무 '+(p.proposal_id||'').slice(0,12),'meta'));addDraft(r,p);if(p.feedback){r.append(node('p','응답 완료: '+(p.feedback.response?.message||'확인'),'meta'));section.append(r);continue;}const t=input(r,'확인 및 질문');r.append(btn('확인 응답 보내기',async()=>{await api('ack',{proposal_id:p.proposal_id,version:p.version,response:t.value||'확인했습니다.'});await render()},true));section.append(r)}$('content').append(section)
}
$('refresh').onclick=()=>perform(render);$('logout').onclick=()=>perform(async()=>{await api('logout',{});state.identity=null;showLogin()});
$('theme').onclick=()=>{const r=document.documentElement;const cur=r.dataset.theme|| (matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');r.dataset.theme=cur==='dark'?'light':'dark';localStorage.setItem('crewus-theme',r.dataset.theme)};
if(localStorage.getItem('crewus-theme'))document.documentElement.dataset.theme=localStorage.getItem('crewus-theme');
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
initialize();
