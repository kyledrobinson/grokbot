(()=>{
'use strict';
const D=JSON.parse(document.getElementById('gb-data').textContent),
TZ='America/Toronto',
ESPN='https://site.api.espn.com/apis/site/v2/sports/',
LP={nfl:'football/nfl',cfb:'football/college-football',nba:'basketball/nba',nhl:'hockey/nhl'},
$=id=>document.getElementById(id),
esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
F_YMD=new Intl.DateTimeFormat('en-CA',{timeZone:TZ,year:'numeric',month:'2-digit',day:'2-digit'}),
F_TIME=new Intl.DateTimeFormat('en-US',{timeZone:TZ,hour:'numeric',minute:'2-digit'}),
F_FULL=new Intl.DateTimeFormat('en-US',{timeZone:TZ,weekday:'short',month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}),
ymd=d=>F_YMD.format(d),
timeET=iso=>F_TIME.format(new Date(iso)),
chip=(t,k)=>'<span class="chip '+k+'">'+esc(t)+'</span>',
mins=iso=>(Date.now()-Date.parse(iso))/60000,
ageTxt=m=>m<1?'just now':m<90?Math.round(m)+' min old':m<2880?(m/60).toFixed(1)+' h old':Math.round(m/1440)+' days old',
C={max_age:D.c[0],agree:D.c[1],verdict_min:D.c[2],trusted_min:D.c[3],hurdle:D.c[4]},
words=s=>String(s).toLowerCase().replace(/[^a-z0-9 ]/g,' ').split(/\s+/).filter(Boolean),
tw=t=>{const w=words(t).filter(x=>x.length>=4&&x!=='state');return w.length?w:words(t)},
GAMES=(D.g||[]).map(x=>{const s=x[3],b=x[4];return{id:x[0],sport:x[1],start:x[2],startMs:Date.parse(x[2]),pa:x[5]||D.pa,sides:[{team:s[0],code:s[1],pm:s[2]},{team:s[3],code:s[4],pm:s[5]}],bet:b?{side:b[0],price:b[1],edge:b[2],ts:b[3]||D.pa}:null,_w0:tw(s[0]),_w1:tw(s[3])}}),
ageEls=[...document.querySelectorAll('[data-age]')],
ages=one=>{for(const el of(one?[one]:ageEls)){const m=mins(el.dataset.age),mx=+el.dataset.max,h=esc(el.dataset.prefix||'')+ageTxt(m)+' '+chip(m<=mx?'fresh':'stale',m<=mx?'good':'bad');if(el.innerHTML!==h)el.innerHTML=h}};
ages();setInterval(()=>ages(),60000);
const imp=a=>{a=String(a||'').toUpperCase();if(a==='EVEN')return .5;const n=parseFloat(a);return!isFinite(n)||!n?null:n<0?-n/(-n+100):100/(n+100)},
hit=(w,S)=>w.some(x=>S.has(x)),
rawEv=Object.create(null),liveLg=Object.create(null),failLg=Object.create(null),fKeys=Object.create(null),
gMatch=Object.create(null),tIds=new Set(),refs=Object.create(null);
let liveTs=null,interP=null;
for(const g of GAMES){const tr=document.querySelector('tr[data-game="'+g.id+'"]');if(tr)refs[g.id]={live:tr.querySelector('[data-live]'),verd:tr.querySelector('[data-verdict]'),picks:tr.querySelectorAll('.pick')}}
function normRaw(lg,e){
const c=e.competitions[0],cs=c.competitors,h=cs[0].homeAway==='home'?cs[0]:cs[1],a=h===cs[0]?cs[1]:cs[0],o=(c.odds||[])[0]||{},ml=o.moneyline||{},nm=t=>t.location+' '+t.displayName+' '+t.shortDisplayName+' '+t.abbreviation,an=nm(a.team),hn=nm(h.team),ms=Date.parse(e.date);
return{lg,id:e.id,t:e.date,ms,day:ymd(new Date(ms)),a:a.team.shortDisplayName||a.team.displayName,h:h.team.shortDisplayName||h.team.displayName,an,hn,line:o.details||'',ou:o.overUnder??'',mla:ml.away?.close?.odds||'',mlh:ml.home?.close?.odds||'',state:e.status.type.state,det:e.status.type.shortDetail,sa:a.score,sh:h.score,live:true};
}
function indexMatches(){
for(const k in gMatch)delete gMatch[k];tIds.clear();
for(const g of GAMES){const m=rawEv[g.sport];if(!m)continue;for(const id in m){const e=m[id];if(Math.abs(e.ms-g.startMs)>600000)continue;if(hit(g._w0,e.aw)&&hit(g._w1,e.hw)){gMatch[g.id]={e,side:[g.sides[0].team,g.sides[1].team]};tIds.add(e.id);break}if(hit(g._w1,e.aw)&&hit(g._w0,e.hw)){gMatch[g.id]={e,side:[g.sides[1].team,g.sides[0].team]};tIds.add(e.id);break}}}
}
function putRows(lg,rows){
const b=rawEv[lg]||(rawEv[lg]=Object.create(null));
for(const r of rows){if(!r.aw){r.aw=new Set(words(r.an));r.hw=new Set(words(r.hn))}const p=b[r.id];if(!p||(r.live&&!p.live))b[r.id]=r}
indexMatches();
}
function evaluate(done){
const n=Date.now(),bets=[],stB=[],cfB=[];let open=0;
for(const g of GAMES){
const rf=refs[g.id];if(!rf)continue;
const m=gMatch[g.id];let st=g.startMs<=n,cf=false,lt='<span class="muted">unavailable</span>';
if(m){const e=m.e,pa=imp(e.mla),ph=imp(e.mlh);if(e.state&&e.state!=='pre'&&e.state!=='unknown')st=true;const aP=pa&&ph?100*pa/(pa+ph):null,hP=aP==null?null:100-aP;lt=(esc(e.line)||'no line')+(aP!=null?' · '+esc(e.mla)+'/'+esc(e.mlh):'')+'<br><span class="muted">'+(e.live?'ESPN · '+timeET(liveTs||new Date().toISOString()):'snapshot '+timeET(D.st))+'</span>'+(e.live?'':' '+chip('stale','bad'));if(e.live&&aP!=null)for(const s of g.sides)if(Math.abs((m.side[0]===s.team?aP:hP)-s.pm)>C.agree)cf=true}
if(done||m)rf.live.innerHTML=lt;
if(!st)open++;
const b=g.bet;let v;
if(st){v=chip('STARTED','neutral');rf.picks.forEach(a=>{a.style.opacity=.4;a.title='Game has started: calls are rejected'})}
else if(b){if(mins(b.ts)>C.max_age){v=chip('BET '+b.side,'warn')+'<br>'+chip('price stale · unverified','bad');stB.push(g)}else if(cf){v=chip('BET '+b.side,'warn')+'<br>'+chip('conflicting odds · unverified','bad');cfB.push(g)}else{v=chip('BET '+b.side+' '+b.price+'¢','good');bets.push(g)}}
else v=chip('WAIT','neutral');
if(rf.verd.innerHTML!==v)rf.verd.innerHTML=v;
}
if(!GAMES.length)return;
const bx=$('cand');let big,txt;
if(bets.length){const p=bets[0].bet;big='BET (paper)';txt=esc(p.side)+' at '+p.price+'¢ · board edge '+(p.edge>0?'+':'')+p.edge.toFixed(1)+'¢'+(bets.length>1?' · '+(bets.length-1)+' more below':'');bx.className='cand go'}
else{big='NO QUALIFYING BET / WAIT';txt=!open?'No tracked game is still upcoming.':stB.length?'The board had a BET on '+esc(stB[0].bet.side)+', but its price is over '+C.max_age+' min old (unverified).':cfB.length?'The board had a BET on '+esc(cfB[0].bet.side)+', but live DraftKings odds differ by more than '+C.agree+'¢ (unverified).':'The board has no BET on any of '+open+' upcoming game'+(open===1?'':'s')+': none has an edge of '+C.hurdle+'¢ or more backed by a source with '+C.trusted_min+'+ graded picks.';bx.className='cand'}
$('cand-h').textContent=big;$('cand-t').innerHTML=txt;$('sp-big').textContent=big;$('sp-why').innerHTML=txt;$('sp-big').className='big '+(bets.length?'go':'wait');
}
const cGet=k=>{try{const s=sessionStorage.getItem(k)||localStorage.getItem(k);return s?JSON.parse(s):null}catch{return null}},
cSet=(k,v)=>{try{const s=JSON.stringify(v);sessionStorage.setItem(k,s);localStorage.setItem(k,s)}catch{}},
fetchJson=(u,ms)=>{let c,t;if(typeof AbortController!=='undefined'){c=new AbortController();t=setTimeout(()=>c.abort(),ms)}return fetch(u,c?{signal:c.signal}:void 0).then(r=>{clearTimeout(t);if(!r.ok)throw 0;return r.json()},e=>{clearTimeout(t);throw e})};
function fetchLeague(lg,dk,force){
const k=lg+':'+(dk||'def'),ck='gb:e1:'+k;
if(!force&&fKeys[k])return fKeys[k];
if(!force){
const hitC=cGet(ck),age=hitC?Date.now()-hitC.ts:1e9;
if(hitC&&age<300000){
liveLg[lg]=1;delete failLg[lg];liveTs=new Date(hitC.ts).toISOString();putRows(lg,hitC.rows);
if(age>=120000)fetchLeague(lg,dk,true).then(()=>{updateFreshnessUI();evaluate(true);GB.onData?.()});
return fKeys[k]=Promise.resolve(hitC.rows);
}
}
const q=lg==='cfb'?'?groups=80&limit=300'+(dk?'&dates='+dk.replace(/-/g,''):''):(dk?'?dates='+dk.replace(/-/g,''):'');
return fKeys[k]=fetchJson(ESPN+LP[lg]+'/scoreboard'+q,5000).then(j=>{const R=(j.events||[]).map(e=>normRaw(lg,e)),ts=Date.now();cSet(ck,{ts,rows:R});liveLg[lg]=1;delete failLg[lg];liveTs=new Date(ts).toISOString();putRows(lg,R);return R}).catch(()=>{failLg[lg]=1;return loadInteract().then(()=>GB.fallbackSnap?GB.fallbackSnap(lg):[])});
}
function updateFreshnessUI(){
const l=Object.keys(liveLg),f=Object.keys(failLg);
if(l.length){const ts=liveTs||new Date().toISOString();$('live-src').innerHTML='live'+(f.length?' ('+f.map(x=>x.toUpperCase()).join(', ')+' from snapshot)':'');$('live-ts').textContent=F_FULL.format(new Date(ts))+' ET';$('live-age').dataset.age=ts;$('sched-note').textContent='Eastern time · live, loaded '+timeET(ts)+' ET';ages($('live-age'))}
else{$('live-src').innerHTML='snapshot '+chip('live load failed','bad');$('sched-note').innerHTML='Eastern time · saved snapshot '+chip('stale','bad')}
}
function loadInteract(){return interP||(interP=new Promise((res,rej)=>{const s=document.createElement('script');s.src='site/interact.js';s.onload=()=>res(GB);s.onerror=rej;(document.head||document.body||document.documentElement).appendChild(s)}))}
const GB=window.__gb={D,C,GAMES,$,esc,chip,ymd,timeET,words,rawEv,putRows,getTrackedIds:()=>tIds,fetchLeague,updateFreshnessUI,evaluate,onData:null,loadInteract};
const up=$('upcoming'),bt=$('bettors'),sc=$('schedule'),tk=$('track');
if(up)up.addEventListener('click',e=>{const b=e.target?.closest?.('button.pick[data-k]');if(b){e.preventDefault();loadInteract().then(()=>GB.onPickClick?.(b))}});
if(bt){const tr=e=>loadInteract().then(()=>GB.onBettorEvt?.(e));['input','change','click'].forEach(ev=>bt.addEventListener(ev,tr))}
document.addEventListener('toggle',e=>{const d=e.target;if(d?.open&&d.dataset&&(d.dataset.inf||d.dataset.lazy||d.dataset.sb||d.dataset.track))loadInteract().then(()=>GB.onDetailsOpen?.(d))},true);
if(sc)sc.addEventListener('click',e=>{const b=e.target?.closest?.('button[data-v]');if(b)loadInteract().then(()=>GB.onSchedTab?.(b.dataset.v))});
if(typeof IntersectionObserver!=='undefined'){
const io=new IntersectionObserver(es=>{for(const x of es){if(!x.isIntersecting)continue;io.unobserve(x.target);loadInteract().then(()=>{if(x.target===sc)GB.initSched?.();else if(x.target===tk){const d=tk.querySelector('details[open][data-track]');if(d)GB.onDetailsOpen?.(d)}})}},{rootMargin:'300px'});
if(sc)io.observe(sc);if(tk)io.observe(tk);
}
evaluate(false);
const tBtn=$('theme-toggle');
if(tBtn){const syncT=()=>{const l=document.documentElement.dataset.theme==='light';tBtn.textContent=l?'☾ Dark':'☀ Light'};syncT();tBtn.addEventListener('click',()=>{const n=document.documentElement.dataset.theme==='light'?'dark':'light';document.documentElement.dataset.theme=n;try{localStorage.setItem('gb-theme',n)}catch{}syncT()})}
const jobs=[],seen=Object.create(null);
for(const g of GAMES){const lg=g.sport;if(lg==='nfl'||lg==='cfb'){if(!seen[lg]){seen[lg]=1;jobs.push(fetchLeague(lg,''))}}else{const dk=ymd(new Date(g.startMs)),k=lg+':'+dk;if(!seen[k]){seen[k]=1;jobs.push(fetchLeague(lg,dk))}}}
if(jobs.length)Promise.all(jobs).then(()=>{updateFreshnessUI();evaluate(true);GB.onData?.()});else evaluate(true);
})();
