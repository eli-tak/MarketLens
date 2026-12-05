if(!window.DEMO){document.body.innerHTML='<p style="padding:20px;font-family:sans-serif">js/data.js is missing. Run: python src\\export_demo_data.py</p>';throw new Error('demo data missing');}
const D=window.DEMO;
const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const NAMES={AAPL:'Apple',MSFT:'Microsoft',GOOGL:'Alphabet',AMZN:'Amazon',META:'Meta',NVDA:'NVIDIA',TSLA:'Tesla'};
const TICKERS=Object.keys(NAMES), YEARS=[2018,2019,2020,2021,2022,2023,2024,2025];
const BASE=[['revenue','Revenue'],['net_income','Net income'],['operating_income','Operating income'],['total_assets','Total assets'],['total_liabilities','Total liabilities'],['stockholders_equity',"Stockholders' equity"],['cash','Cash'],['eps_basic','EPS basic (USD)'],['eps_diluted','EPS diluted (USD)'],['shares_outstanding','Shares (millions)']];
const CALC=[['net_margin','Net margin %'],['operating_margin','Operating margin %'],['revenue_growth','Revenue growth %'],['liabilities_to_assets','Liabilities to assets %']];
const PAL=['#2f6fa8','#2f8a68','#c0792b','#8a5aa8','#c04f5f','#4a9aa8','#6b7a8a'];
const INK='#1f2a37',LINE='#c3ccd7';

/* ---- the "server": answers every request from js/data.js (no network, no math) ---- */
const norm=s=>String(s).toLowerCase().replace(/\s+/g,' ').trim();
function route(path,opts){
  const [p,qs]=path.split('?'),q=new URLSearchParams(qs||'');
  if(p.startsWith('/financials/')){
    const f=D.financials[p.split('/')[2].toUpperCase()];
    if(!f)throw new Error('Unknown ticker');
    return f;
  }
  if(p==='/compare'){
    const ts=q.get('tickers').split(','),ms=q.get('metrics').split(','),C=D.compare;
    const i0=C.years.indexOf(+q.get('from')),i1=C.years.indexOf(+q.get('to'));
    const out={years:C.years.slice(i0,i1+1),companies:{},metrics:ms.map(m=>C.metrics.find(x=>x.key===m)),series:{}};
    ts.forEach(t=>{out.companies[t]=C.companies[t];});
    ms.forEach(m=>{out.series[m]={};ts.forEach(t=>{out.series[m][t]=C.series[m][t].slice(i0,i1+1);});});
    return out;
  }
  if(p==='/rankings'){
    const y=q.get('year'),m=q.get('metric')||'revenue',table=D.rankings[y];
    const ranking=table.map(r=>({ticker:r.ticker,company:r.company,value:r.values[m].value,rank:r.values[m].rank}))
      .sort((a,b)=>((a.rank==null)-(b.rank==null))||((a.rank||0)-(b.rank||0)));
    return {year:+y,metric:D.metrics.find(x=>x.key===m),ranking,metrics:D.metrics,table};
  }
  if(p==='/ask'){
    const asked=JSON.parse(opts.body).question,rec=D.recorded.find(r=>norm(r.question)===norm(asked));
    if(!rec)throw new Error('This demo has recorded answers only. Click one of the example questions. Free questions work in the full app.');
    return rec.response;
  }
  throw new Error('Not available in the demo: '+p);
}
async function api(path,opts){return route(path,opts);}

function layout(extra){return Object.assign({margin:{l:58,r:10,t:8,b:36},paper_bgcolor:'rgba(0,0,0,0)',plot_bgcolor:'rgba(0,0,0,0)',font:{color:INK,size:12},xaxis:{type:'category',gridcolor:LINE},yaxis:{gridcolor:LINE,zerolinecolor:LINE},legend:{orientation:'h',y:-0.22}},extra||{});}
function plot(id,data,extra){Plotly.react(id,data,layout(extra),{displayModeBar:false,responsive:true});}
const num=(v,d=1)=>v==null?'N/A':Number(v).toLocaleString('en-US',{maximumFractionDigits:d});
const mil=v=>v==null?'N/A':num(v/1e6,0);
const bil=v=>v==null?'N/A':'$'+num(v/1e9,1)+'B';
/* fixed number of decimals, so 201 is shown as 201.0 */
const fix=(v,d)=>Number(v).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
function fmtVal(v,unit){if(v==null)return 'N/A';if(unit==='%')return fix(v,2)+'%';if(unit==='USD per share')return fix(v,2);if(unit==='USD billions')return fix(v,1);return fix(v,0);}
const SHORT_UNIT={'USD billions':'$B','USD per share':'$/share','millions of shares':'M shares','%':'%'};
const shortLabel=l=>l.replace(' (year over year)','').replace("Stockholders' equity",'Equity').replace('Shares outstanding','Shares');
function opts(sel,items,val){sel.innerHTML=items.map(([v,t])=>`<option value="${esc(v)}">${esc(t)}</option>`).join('');if(val!=null)sel.value=val;}
function warnBox(el,list){const w=[...new Set(list.filter(Boolean))];el.innerHTML=w.map(t=>`<p class="warn">Warning: ${esc(t)}</p>`).join('');}

function plotMetric(id,j,m,type){
  const ts=Object.keys(j.companies);
  if(j.mode==='bar_companies'){
    plot(id,[{x:ts.map(t=>NAMES[t]||t),y:ts.map(t=>j.series[m.key][t][0]),type:'bar',marker:{color:ts.map(t=>PAL[TICKERS.indexOf(t)])}}],{showlegend:false});
    return;
  }
  const data=ts.map(t=>{
    const c=PAL[TICKERS.indexOf(t)],y=j.series[m.key][t],name=NAMES[t]||t;
    return type==='bar'
      ?{x:j.years,y,name,type:'bar',marker:{color:c}}
      :{x:j.years,y,name,type:'scatter',mode:'lines+markers',line:{color:c,width:2.5}};
  });
  plot(id,data,{barmode:'group'});
}
function seriesTable(j){
  const ts=Object.keys(j.companies);
  let h='<table><thead><tr><th>Company, FY</th>'+j.metrics.map(m=>`<th>${esc(m.label)}<br><span class="muted">${esc(m.unit)}</span></th>`).join('')+'</tr></thead><tbody>';
  ts.forEach(t=>j.years.forEach((y,i)=>{
    h+=`<tr><td>${esc(NAMES[t]||t)} ${y}</td>`+j.metrics.map(m=>`<td>${fmtVal(j.series[m.key][t][i],m.unit)}</td>`).join('')+'</tr>';
  }));
  return h+'</tbody></table>';
}

/* ---------------- Dashboard ---------------- */
async function loadDashboard(){
  const t=$('#dCo').value;
  try{
    const j=await api('/financials/'+t), rows=j.rows, last=rows[rows.length-1], prev=rows[rows.length-2];
    const yoy=k=>{if(!prev||!prev[k]||last[k]==null)return '';const p=(last[k]/prev[k]-1)*100;return `<span class="${p>=0?'up':'down'}">${p>=0?'+':''}${num(p,1)}% vs FY${prev.fiscal_year}</span>`;};
    $('#dCards').innerHTML=[['revenue','Revenue'],['net_income','Net income'],['total_assets','Total assets'],['cash','Cash']]
      .map(([k,l])=>`<div class="card"><div class="muted">${l}, FY${last.fiscal_year}</div><div class="v">${bil(last[k])}</div><div class="muted">${yoy(k)}</div></div>`).join('');
    const yrs=rows.map(r=>r.fiscal_year);
    plot('dRev',[{x:yrs,y:rows.map(r=>r.revenue==null?null:r.revenue/1e9),type:'bar',marker:{color:'#2f6fa8'}}]);
    plot('dNi',[{x:yrs,y:rows.map(r=>r.net_income==null?null:r.net_income/1e9),type:'scatter',mode:'lines+markers',line:{color:'#2f8a68',width:3}}]);
    const cols=['revenue','net_income','operating_income','total_assets','total_liabilities','stockholders_equity','cash'];
    $('#dTable').innerHTML='<table><thead><tr><th>FY</th>'+['Revenue','Net income','Op. income','Assets','Liabilities','Equity','Cash','EPS basic','EPS diluted','Shares'].map(h=>`<th>${h}</th>`).join('')+'</tr></thead><tbody>'
      +rows.map(r=>`<tr><td>${r.fiscal_year}</td>`+cols.map(c=>`<td>${mil(r[c])}</td>`).join('')+`<td>${r.eps_basic==null?'N/A':Number(r.eps_basic).toFixed(2)}</td><td>${r.eps_diluted==null?'N/A':Number(r.eps_diluted).toFixed(2)}</td><td>${mil(r.shares_outstanding)}</td></tr>`).join('')+'</tbody></table>';
  }catch(e){$('#dCards').innerHTML=`<div class="panel err">${esc(e.message)}</div>`;}
}
function initDashboard(){opts($('#dCo'),TICKERS.map(t=>[t,`${NAMES[t]} (${t})`]),'AAPL');$('#dCo').onchange=loadDashboard;loadDashboard();}

/* ---------------- AI Assistant (recorded answers) ---------------- */
let busy=false,chartN=0;
const SAMPLES=D.recorded.map(r=>r.question);
function addLog(html,cls){const d=document.createElement('div');d.className=cls;d.innerHTML=html;$('#log').appendChild(d);d.scrollIntoView({block:'nearest'});return d;}
function chartBlock(c){
  let h='<div class="chartbox">';
  c.metrics.forEach(m=>{m._id='ac-'+(++chartN);h+=`<h3>${esc(m.label)} (${esc(m.unit)})</h3><div class="chart" id="${m._id}"></div>`;});
  h+='</div>';
  const w=[...new Set(c.metrics.map(m=>m.warning).filter(Boolean))];
  h+=w.map(t=>`<p class="warn">Warning: ${esc(t)}</p>`).join('');
  h+=`<details open><summary>Values used</summary><div class="tw">${seriesTable(c)}</div></details>`;
  return h;
}
function drawChart(c){c.metrics.forEach(m=>plotMetric(m._id,c,m,'line'));}
function renderAnswer(j){
  const rows=(j.rows||[]).slice(0,12);
  let h=`<div class="text">${esc(j.answer)}</div>`;
  if(j.chart)h+=chartBlock(j.chart);
  if(j.chart&&j.notes&&j.notes.length)h+='<ul class="notes">'+j.notes.map(n=>`<li>${esc(n)}</li>`).join('')+'</ul>';
  if(j.quality_problems&&j.quality_problems.length)h+=`<p class="warn">Check this answer: ${esc(j.quality_problems.join('; '))}</p>`;
  if(rows.length){
    h+=`<details open><summary>Financial data used (USD millions; EPS in USD; shares in millions)</summary><div class="tw"><table><thead><tr><th>Row</th><th>Revenue</th><th>Net income</th><th>Assets</th><th>Equity</th><th>EPS diluted</th><th>Shares</th></tr></thead><tbody>`
     +rows.map(r=>`<tr><td>${esc(r.ticker)} FY${r.fiscal_year}</td><td>${mil(r.revenue)}</td><td>${mil(r.net_income)}</td><td>${mil(r.total_assets)}</td><td>${mil(r.stockholders_equity)}</td><td>${r.eps_diluted==null?'N/A':Number(r.eps_diluted).toFixed(2)}</td><td>${mil(r.shares_outstanding)}</td></tr>`).join('')
     +`</tbody></table></div>${j.rows.length>12?`<p class="muted">${j.rows.length-12} more rows were sent to the model.</p>`:''}`;
    if(j.changes&&j.changes.length)h+='<ul class="notes">'+j.changes.slice(0,6).map(c=>`<li>${esc(c)}</li>`).join('')+'</ul>';
    h+='</details>';
  }
  if(j.passages&&j.passages.length)h+=`<details><summary>Passages from the 10-K (${j.passages.length})</summary>`+j.passages.map(p=>`<div class="pas"><b>[${esc(p.ref)}] ${esc(p.ticker)} FY${p.fiscal_year} ${esc(p.section)}</b> (score ${p.score})\n${esc(p.text)}</div>`).join('')+'</details>';
  if(j.sources&&j.sources.length)h+='<details><summary>Sources</summary><ul class="notes">'+j.sources.slice(0,8).map(s=>`<li><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.label)}</a></li>`).join('')+'</ul></details>';
  h+=`<p class="muted">Recorded answer (${esc(D.model)}, ${esc(D.generated)}).</p>`;
  return h;
}
async function sendQ(q){
  q=q.trim();if(busy||q.length<3)return;
  busy=true;$('#askBtn').disabled=true;
  addLog(esc(q),'q');
  const wait=addLog('Loading the recorded answer...','a muted');
  try{
    const j=await api('/ask',{method:'POST',body:JSON.stringify({question:q})});
    wait.className='a';wait.innerHTML=renderAnswer(j);
    if(j.chart)drawChart(j.chart);
  }catch(e){wait.className='a err';wait.textContent=e.message;}
  finally{busy=false;$('#askBtn').disabled=false;}
}
function initAssistant(){
  $('#samples').innerHTML=SAMPLES.map((s,i)=>`<button type="button" class="alt" data-i="${i}">${esc(s)}</button>`).join('');
  $('#samples').onclick=e=>{const b=e.target.closest('button');if(b)sendQ(SAMPLES[+b.dataset.i]);};
  $('#askForm').onsubmit=e=>{e.preventDefault();const q=$('#qIn').value;$('#qIn').value='';sendQ(q);};
}

/* ---------------- Compare ---------------- */
function checks(el,items,sel){el.innerHTML=items.map(([v,t])=>`<label><input type="checkbox" value="${v}" ${sel.includes(v)?'checked':''}>${esc(t)}</label>`).join('');}
const picked=el=>[...el.querySelectorAll('input:checked')].map(i=>i.value);
async function runCompare(){
  const ts=picked($('#cCos')),ms=[...picked($('#cBase')),...picked($('#cCalc'))];
  const y0=+$('#cFrom').value,y1=+$('#cTo').value;
  if(!ts.length||!ms.length||y0>y1){$('#cMsg').textContent='Pick at least one company and one feature, and make From <= To.';return;}
  $('#cMsg').textContent='Loading...';
  try{
    const q=new URLSearchParams({tickers:ts.join(','),metrics:ms.join(','),from:y0,to:y1});
    const j=await api('/compare?'+q);
    $('#cMsg').textContent='';
    warnBox($('#cWarn'),j.metrics.map(m=>m.warning&&`${m.label}: ${m.warning}`));
    $('#cCharts').innerHTML=j.metrics.map(m=>`<div class="panel"><h3>${esc(m.label)} (${esc(m.unit)})</h3><div class="chart" id="cc-${m.key}"></div></div>`).join('');
    const type=$('#cType').value;
    j.metrics.forEach(m=>plotMetric('cc-'+m.key,j,m,type));
    $('#cTable').innerHTML=seriesTable(j);
  }catch(e){$('#cMsg').textContent=e.message;}
}
function initCompare(){
  checks($('#cCos'),TICKERS.map(t=>[t,NAMES[t]]),['AAPL','MSFT','GOOGL']);
  checks($('#cBase'),BASE,['revenue']);checks($('#cCalc'),CALC,['net_margin']);
  opts($('#cFrom'),YEARS.map(y=>[y,y]),2020);opts($('#cTo'),YEARS.map(y=>[y,y]),2025);
  $('#cGo').onclick=runCompare;runCompare();
}

/* ---------------- Rankings (compact table) ---------------- */
async function loadRankings(){
  try{
    const j=await api(`/rankings?year=${$('#rYear').value}&metric=${$('#rMetric').value}`);
    const m=j.metric,unit=m.unit;
    $('#rTitle').textContent=`${m.label} (${unit}), FY${j.year}`;
    warnBox($('#rWarn'),[m.warning&&`${m.label}: ${m.warning}`]);
    const have=j.ranking.filter(r=>r.value!=null);
    plot('rChart',[{type:'bar',orientation:'h',x:have.map(r=>r.value),y:have.map(r=>NAMES[r.ticker]),marker:{color:'#2f6fa8'},text:have.map(r=>fmtVal(r.value,unit)),textposition:'auto'}],{yaxis:{autorange:'reversed',type:'category'},xaxis:{gridcolor:LINE},margin:{l:90,r:20,t:8,b:30}});
    let h='<table class="rank-table"><thead><tr><th>Company</th>'
      +j.metrics.map(x=>`<th title="${esc(x.label+' ('+x.unit+')')}">${esc(shortLabel(x.label))}<br><span class="muted">${esc(SHORT_UNIT[x.unit]||x.unit)}</span></th>`).join('')
      +'</tr></thead><tbody>';
    j.table.forEach(r=>{
      h+=`<tr><td>${esc(NAMES[r.ticker])}</td>`+j.metrics.map(x=>{
        const c=r.values[x.key];
        if(c.value==null)return '<td>N/A</td>';
        const a=0.5-(c.rank-1)*0.07;
        return `<td style="background:rgba(47,111,168,${Math.max(a,0.04).toFixed(2)})"><div class="v">${fmtVal(c.value,x.unit)}</div><div class="rk">#${c.rank}</div></td>`;
      }).join('')+'</tr>';
    });
    $('#rTable').innerHTML=h+'</tbody></table>';
  }catch(e){$('#rTitle').textContent=e.message;}
}
function initRankings(){
  opts($('#rYear'),YEARS.map(y=>[y,y]),2025);
  opts($('#rMetric'),[...BASE,...CALC].map(([k,l])=>[k,l]),'revenue');
  $('#rYear').onchange=loadRankings;$('#rMetric').onchange=loadRankings;loadRankings();
}

/* ---------------- router ---------------- */
const INIT={dashboard:initDashboard,assistant:initAssistant,compare:initCompare,rankings:initRankings},done={};
function route_page(){
  const h=(location.hash||'#dashboard').slice(1),p=INIT[h]?h:'dashboard';
  document.querySelectorAll('.page').forEach(s=>s.hidden=s.id!==p);
  document.querySelectorAll('nav a').forEach(a=>a.getAttribute('href')==='#'+p?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current'));
  if(!done[p]){done[p]=true;INIT[p]();}
  else document.querySelectorAll('#'+p+' .chart').forEach(c=>{try{Plotly.Plots.resize(c);}catch(e){}});
}
window.addEventListener('hashchange',route_page);
route_page();