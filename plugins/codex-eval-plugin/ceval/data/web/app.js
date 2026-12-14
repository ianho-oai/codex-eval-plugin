'use strict';
const $ = id => document.getElementById(id);
const metrics = {
  average_score:'Average score · %',
  cost_per_success_usd:'Cost per verified success · USD',
  cost_usd:'Task cost · USD', latency_seconds:'Task latency · s',
  input_tokens:'Total input tokens', output_tokens:'Output tokens', cache_read_tokens:'Cache read tokens'
};
let data = null;
let experimentSelection='',loadGeneration=0,pendingLoads=0;
const modelSelections=new Map(),taskSelections=new Map();
const mutedMedians=new Set();
const medianKey=r=>JSON.stringify([r.provider,r.model,r.grouping==='model'?'*':r.effort||'default']);
const taskKey=r=>JSON.stringify(r.task_set_id?[r.experiment_id,r.task_set_id,r.task_id,r.difficulty]:[r.task_id,r.difficulty]);
function taskLabel(task){
  const matches=new Set((data.averages||data.rows).filter(r=>r.task_id===task.task_id).map(taskKey));
  return matches.size>1&&task.task_set_name?`${task.task_id} · ${task.task_set_name}`:task.task_id;
}
const modelLabel=r=>r.grouping==='model'?r.model:`${r.model} · ${r.effort||'default'}`;
const modelKey=r=>JSON.stringify([r.provider,r.model]);
const defined = x => typeof x === 'number' && Number.isFinite(x);
const aggregateMetric = key => ['average_score','cost_per_success_usd'].includes(key);
const currencyMetric = key => ['cost_usd','cost_per_success_usd'].includes(key);
const money = x => defined(x) ? '$'+x.toFixed(4) : 'Unavailable';
const num = x => defined(x) ? new Intl.NumberFormat('en',{maximumFractionDigits:1}).format(x) : '—';
function el(tag,text,className){const e=document.createElement(tag); if(text !== undefined)e.textContent=text;if(className)e.className=className;return e;}
function option(select,value,label){const o=el('option',label);o.value=value;select.append(o);}
for(const [key,label] of Object.entries(metrics)){option($('x'),key,label);option($('y'),key,label);}
$('x').value='cost_usd';$('y').value='latency_seconds';
const viewDefaults={x:'cost_usd',y:'latency_seconds',labels:true,'median-focus':false,'median-scores':true,'log-x':true,'log-y':true,'median-score':0,'median-grouping':'model-effort'};
function syncScore(){
  const value=$('median-score').value;
  $('median-score-value').textContent=`${value}%`;
  $('median-score').setAttribute('aria-valuetext',`${value} percent`);
}
function restoreView(){
  const params=new URL(location.href).searchParams;
  experimentSelection=params.get('experiment')||'';
  let view={};
  try{const parsed=JSON.parse(new URL(location.href).searchParams.get('view'));if(parsed&&parsed.v===1)view=parsed;}catch{/* Invalid links use the normal defaults. */}
  for(const [id,fallback] of Object.entries(viewDefaults)){
    const value=['x','y'].includes(id)&&['copilot_usage_value_usd','copilot_ai_credits'].includes(view[id])?'cost_usd':view[id];
    if(typeof fallback==='boolean')$(id).checked=typeof value==='boolean'?value:fallback;
    else if(id==='median-score')$(id).value=Number.isInteger(value)&&value>=0&&value<=100?value:fallback;
    else if(id==='median-grouping')$(id).value=['model-effort','model'].includes(value)?value:fallback;
    else $(id).value=Object.hasOwn(metrics,value)?value:fallback;
  }
  const keys=(value,...sizes)=>Array.isArray(value)?value.filter(key=>{
    if(typeof key!=='string')return false;
    try{const parts=JSON.parse(key);return Array.isArray(parts)&&sizes.includes(parts.length)&&parts.every(part=>typeof part==='string');}catch{return false;}
  }):[];
  taskSelections.clear();modelSelections.clear();mutedMedians.clear();
  for(const key of keys(view.omitTasks,2,4))taskSelections.set(key,false);
  for(const key of keys(view.omitModels,2))modelSelections.set(key,false);
  for(const key of keys(view.mutedMedians,3))mutedMedians.add(key);
  syncScore();
  // Rebuild controls even when only selections changed, not the available data.
  $('task-options').replaceChildren();$('model-options').replaceChildren();
  if(data){buildScopes();buildModels();buildTasks();render();}
}
function saveView(){
  const view={v:1};
  for(const [id,fallback] of Object.entries(viewDefaults)){
    const value=typeof fallback==='boolean'?$(id).checked:typeof fallback==='number'?Number($(id).value):$(id).value;
    // Keep the selected X metric explicit in copied and reloaded views.
    if(id==='x'||value!==fallback)view[id]=value;
  }
  for(const [name,keys] of [
    ['omitTasks',[...taskSelections].filter(([,selected])=>!selected).map(([key])=>key)],
    ['omitModels',[...modelSelections].filter(([,selected])=>!selected).map(([key])=>key)],
    ['mutedMedians',[...mutedMedians]]
  ])if(keys.length)view[name]=keys.sort();
  const url=new URL(location.href);
  if(experimentSelection)url.searchParams.set('experiment',experimentSelection);else url.searchParams.delete('experiment');
  // Old task-set links must not retain an invisible restriction.
  url.searchParams.delete('task_set');
  if(Object.keys(view).length>1)url.searchParams.set('view',JSON.stringify(view));else url.searchParams.delete('view');
  if(url.href!==location.href)history.replaceState(null,'',url);
}
restoreView();
window.addEventListener('popstate',()=>{data=null;restoreView();load();});
function filtered(rows=data.averages||data.rows){return rows.filter(r=>taskSelections.get(taskKey(r))&&modelSelections.get(modelKey(r)));}
const colors={codex:'#339cff',claude:'#eaa582',copilot:'#a78bfa'};
const pointColor=r=>(r.successes??r.completion)>0?(colors[r.provider]||'#ccc'):'#a3a3a3';
const resultLabel=r=>r.attempts!==undefined?`${r.status==='pending'?'Pending':r.completion===1?'Pass':'Fail'} · ${r.successes}/${r.attempts} passed${r.attempts<r.expected_attempts?`, ${r.attempts}/${r.expected_attempts} run`:''}`:(r.completion===1?'Pass':'Fail');
function hideDetails(){ $('tooltip').hidden=true; }
function details(r,dot){
  const popup=$('tooltip');popup.replaceChildren();popup.style.setProperty('--point-color',pointColor(r));
  const list=el('dl');
  const formatMetric=key=>currencyMetric(key)?money(r[key]):num(r[key])+(key==='latency_seconds'?' s':key==='average_score'?'%':'');
  const metricLabel=key=>currencyMetric(key)&&r.provider==='copilot'?metrics[key]+' (usage value)':metrics[key];
  const derivedAxes=[$('x').value,$('y').value].some(aggregateMetric);
  const fields=r.median?[['Model',r.model],['Summary',`${derivedAxes?'Grouped outcomes; other metrics use medians':'Median'} of ${r.point_count} task/configuration averages`],['Tasks',String(r.task_count)],['Results',medianStatusLabel(r)],['Reasoning effort',r.grouping==='model'?`Pooled: ${r.efforts.join(', ')}`:r.effort],[metricLabel($('x').value),formatMetric($('x').value)],[metricLabel($('y').value),formatMetric($('y').value)]]:
    [['Model',modelLabel(r)],['Task',r.task_id],['Difficulty',r.difficulty||'Unavailable'],['Result',resultLabel(r)],r.provider==='copilot'?['Usage value (not invoice)',money(r.copilot_usage_value_usd)]:['Average cost',money(r.cost_usd)],['Average latency',defined(r.latency_seconds)?num(r.latency_seconds)+' s':'Unavailable']];
  if(r.task_set_name)fields.splice(1,0,['Task set',r.task_set_name]);
  for(const [label,value] of fields){
    list.append(el('dt',label),el('dd',value,label==='Model'?'model':undefined));
  }
  popup.append(list);popup.hidden=false;
  const anchor=dot.getBoundingClientRect(),wrap=$('plot').parentElement.getBoundingClientRect();
  const fixed=getComputedStyle(popup).position==='fixed',bounds=fixed?{left:0,top:0,width:innerWidth,height:innerHeight}:wrap;
  let left=anchor.right-bounds.left+14,top=anchor.top-bounds.top-popup.offsetHeight/2;
  if(left+popup.offsetWidth>bounds.width-8)left=anchor.left-bounds.left-popup.offsetWidth-14;
  popup.style.left=Math.max(8,Math.min(left,bounds.width-popup.offsetWidth-8))+'px';
  popup.style.top=Math.max(8,Math.min(top,bounds.height-popup.offsetHeight-8))+'px';
}
function svg(tag,attrs={},text){const e=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const[k,v]of Object.entries(attrs))e.setAttribute(k,v);if(text!==undefined)e.textContent=text;return e;}
function plot(rows,showMedians){
  rows=chartCostRows(rows);
  hideDetails();const root=$('plot');root.replaceChildren();const x=$('x').value,y=$('y').value;
  const scoreX=x==='average_score',scoreY=y==='average_score',scoreAxis=scoreX||scoreY;
  const aggregateAxis=aggregateMetric(x)||aggregateMetric(y);
  const successCostAxis=x==='cost_per_success_usd'||y==='cost_per_success_usd';
  const logX=$('log-x').checked,logY=$('log-y').checked;
  const measured=rows.filter(r=>(aggregateMetric(x)||defined(r[x]))&&(aggregateMetric(y)||defined(r[y])));
  const focus=showMedians&&$('median-focus').checked;
  const minimumScore=Number($('median-score').value);
  const byModel=$('median-grouping').value==='model';
  const medians=focus?modelMedians(rows,x,y,$('median-grouping').value).filter(r=>medianMeetsScore(r,minimumScore)):[];
  root.classList.toggle('median-focus',focus);
  const points=aggregateAxis?[]:measured.filter(r=>(!logX||r[x]>0)&&(!logY||r[y]>0));
  const scoredMedians=medians.filter(r=>defined(r[x])&&defined(r[y]));
  const medianPoints=scoredMedians.filter(r=>(!logX||r[x]>0)&&(!logY||r[y]>0));
  const omitted=aggregateAxis?0:measured.length-points.length;
  const unavailableGroups=medians.length-scoredMedians.length;
  const omittedMedians=scoredMedians.length-medianPoints.length;
  const noMedians=focus&&!medians.length;
  const missing=rows.length-measured.length;
  const costAxis=currencyMetric(x)||currencyMetric(y);
  const billingNote=costAxis?[
    rows.some(r=>r.provider==='codex'&&!r.simulation)&&!data.run.simulation&&data.dashboard_pricing?'Codex cost is recalculated from ceval/data/rates.json on each refresh; original run costs are preserved.':'',
    rows.some(r=>r.provider==='copilot')?'Copilot shows native dollar usage value.':'',
    rows.some(r=>r.provider==='claude')?'Claude shows its reported dollar cost.':'',
    'Displayed costs are not verified invoice charges.'
  ].filter(Boolean).join(' '):'';
  const groupingNote=focus&&byModel?'Effort levels are pooled within each provider and model.':'';
  $('plot-note').hidden=!(aggregateAxis||missing||omitted||omittedMedians||unavailableGroups||noMedians||billingNote||groupingNote);
  const notes=[
    ['Average score',scoreAxis?'Passed / completed runs across selected tasks; higher is better. Pending runs are excluded.':''],
    ['Cost per verified success',successCostAxis? 'Total completed-run cost, including failures, / verified passes in the selected group; lower is better. Pending runs are excluded. Zero successes or missing costs are unavailable. This is an observed ratio, not a predicted retry cost.':''],
    ['Grouping',groupingNote],
    ['Other metrics',aggregateAxis?'Task cost, latency and token axes use medians of measured task/configuration averages.':''],
    ['Cost basis',billingNote],
    ['Unavailable',unavailableGroups?`${unavailableGroups} group${unavailableGroups===1?' is':'s are'} unavailable for these axes.`:''],
    ['Missing measurements',missing?`${missing} task point${missing===1?'':'s'} have missing measurements for these axes.`:''],
    ['Pass-rate filter',noMedians?`No groups meet the ${minimumScore}% minimum pass rate.`:''],
    ['Log scale',omitted||omittedMedians?`${omitted} task point${omitted===1?'':'s'} and ${omittedMedians} group${omittedMedians===1?'':'s'} with zero or negative values cannot appear on a logarithmic axis.`:'']
  ];
  $('plot-note').replaceChildren(...notes.filter(([,text])=>text).map(([label,text])=>{
    const item=el('li');item.append(el('strong',label+': '),document.createTextNode(text));return item;
  }));
  if(!points.length&&!medianPoints.length){root.append(svg('text',{x:600,y:260,'text-anchor':'middle',class:'empty'},measured.length&&omitted?'Log scales require positive values.':'No measured points for these filters and axes.'));return;}
  const scale = (key,log) => {
    if(key==='average_score')return {ticks:[0,20,40,60,80,100],step:20,position:value=>value/100};
    const values=[...points,...medianPoints].map(r=>r[key]);
    if(log){
      const low=Math.floor(Math.log10(Math.min(...values))),high=Math.max(low+1,Math.ceil(Math.log10(Math.max(...values))));
      const stride=Math.max(1,Math.ceil((high-low)/6)),ticks=[];
      for(let power=low;power<=high;power+=stride)ticks.push(10**power);
      if(ticks.at(-1)!==10**high)ticks.push(10**high);
      return {ticks,step:null,position:value=>(Math.log10(value)-low)/(high-low)};
    }
    const peak=Math.max(...values,0),raw=(peak||1)*1.1/5;
    const magnitude=10**Math.floor(Math.log10(raw)),fraction=raw/magnitude;
    let step=([1,2,5,10].find(n=>n>=fraction)||10)*magnitude;
    if(key.endsWith('_tokens'))step=Math.max(1,step);
    const count=Math.max(1,Math.ceil(peak*1.1/step)),max=count*step;
    return {step,ticks:Array.from({length:count+1},(_,i)=>i*step),position:value=>value/max};
  };
  const sx=scale(x,logX),sy=scale(y,logY);
  const tick = (key,value,step) => {
    if(key==='average_score')return value+'%';
    const decimals=Math.max(0,-Math.floor(Math.log10(step||value||1)));
    const formatted=value!==0&&(Math.abs(value)<.00001||Math.abs(value)>=1e8)?value.toExponential(0):new Intl.NumberFormat('en',{maximumFractionDigits:Math.min(8,decimals)}).format(value);
    return currencyMetric(key)?'$'+formatted:formatted;
  };
  const left=120,right=1160,top=30,bottom=485;
  for(const value of sx.ticks){
    const a=left+(right-left)*sx.position(value);
    root.append(svg('line',{x1:a,x2:a,y1:top,y2:bottom,class:'grid'}),svg('text',{x:a,y:bottom+30,'text-anchor':'middle',class:'tick'},tick(x,value,sx.step)));
  }
  for(const value of sy.ticks){
    const b=bottom-(bottom-top)*sy.position(value);
    root.append(svg('line',{x1:left,x2:right,y1:b,y2:b,class:'grid'}),svg('text',{x:left-14,y:b+6,'text-anchor':'end',class:'tick'},tick(y,value,sy.step)));
  }
  const axisLabel=(key,log)=>key==='average_score'?'Average score · % (higher is better)':key==='cost_per_success_usd'?'Cost per verified success · USD (lower is better)'+(log?' · log':''):(aggregateAxis?'Median ':'Average ')+metrics[key].toLowerCase()+(log?' · log':'');
  root.append(svg('text',{x:630,y:545,'text-anchor':'middle',class:'axis-label'},axisLabel(x,logX)),svg('text',{transform:'translate(20 260) rotate(-90)','text-anchor':'middle',class:'axis-label'},axisLabel(y,logY)));
  const labelLayer=svg('g',{class:'task-label-layer'}),pointLayer=svg('g',{class:'task-point-layer'}),medianLayer=svg('g',{class:'median-layer'});root.append(labelLayer,pointLayer,medianLayer);
  for(const r of [...points,...medianPoints]){
    const px=left+sx.position(r[x])*(right-left),py=bottom-sy.position(r[y])*(bottom-top),color=pointColor(r);
    const label=modelLabel(r),size=focus?13:9;
    const medianGroup=r.median?svg('g',{class:'median-mark'}):null;
    if(medianGroup)medianLayer.append(medianGroup);
    if($('labels').checked)(medianGroup||labelLayer).append(svg('text',{x:px+(r.median?size+7:12),y:py+4,fill:color,class:r.median?'model-label median-label':'model-label'},label));
    const shape=r.median?{d:`M ${px} ${py-size} L ${px+size} ${py} L ${px} ${py+size} L ${px-size} ${py} Z`}:{cx:px,cy:py,r:7};
    const dot=svg(r.median?'path':'circle',{...shape,fill:color,class:r.median?'point median-point':'point',tabindex:0,role:'button','aria-label':r.median?`${modelLabel(r)}, ${aggregateAxis?'summary':'median'} of ${r.point_count} task/configuration averages, ${medianStatusLabel(r)}`:`${modelLabel(r)}, ${r.task_id}, ${r.difficulty}, ${resultLabel(r)}`,'aria-describedby':'tooltip'});
    dot.addEventListener('pointerenter',()=>details(r,dot));dot.addEventListener('pointerleave',()=>{if(document.activeElement!==dot)hideDetails();});
    dot.addEventListener('focus',()=>details(r,dot));dot.addEventListener('blur',hideDetails);
    const syncMuted=()=>{const muted=mutedMedians.has(medianKey(r));medianGroup.classList.toggle('median-muted',muted);dot.setAttribute('aria-pressed',String(muted));};
    const activate=()=>{
      if(r.median){const key=medianKey(r);if(mutedMedians.has(key))mutedMedians.delete(key);else mutedMedians.add(key);syncMuted();saveView();}
      details(r,dot);
    };
    dot.addEventListener('click',activate);
    dot.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();activate();}if(e.key==='Escape')hideDetails();});
    (medianGroup||pointLayer).append(dot);
    if(medianGroup)syncMuted();
    if(r.median&&$('median-scores').checked){
      const cy=py-size-10,radius=7;
      const badge=svg('g',{class:'median-status','aria-hidden':'true','pointer-events':'none'});
      const fraction=r.attempts>0?Math.max(0,Math.min(1,r.successes/r.attempts)):0;
      badge.append(svg('circle',{cx:px,cy,r:radius,fill:!r.attempts?'#a3a3a3':fraction===1?'#48c78e':'#ef6b73'}));
      if(fraction>0&&fraction<1){
        const angle=2*Math.PI*fraction,endX=px+radius*Math.sin(angle),endY=cy-radius*Math.cos(angle);
        badge.append(svg('path',{d:`M ${px} ${cy} L ${px} ${cy-radius} A ${radius} ${radius} 0 ${fraction>.5?1:0} 1 ${endX} ${endY} Z`,fill:'#48c78e'}));
      }
      badge.append(svg('circle',{cx:px,cy,r:radius,fill:'none',stroke:'#171717','stroke-width':1}));
      medianGroup.append(badge);
    }
  }
}
function bulkControls(container,selections,update,unit){
  const controls=[];
  function add(parent,choices,title,before){
    const label=el('label',undefined,'model-option bulk-option'),input=el('input');input.type='checkbox';
    label.append(input,el('span',title));parent.insertBefore(label,before);
    controls.push({input,choices});
    input.addEventListener('change',()=>{for(const choice of choices){choice.checked=input.checked;selections.set(choice.value,input.checked);}update();sync();render();});
  }
  function sync(){for(const {input,choices} of controls){const count=choices.filter(c=>c.checked).length;input.checked=count===choices.length&&count>0;input.indeterminate=count>0&&count<choices.length;}}
  const choices=[...container.querySelectorAll('input.choice')];
  add(container,choices,`Select all ${unit}`,container.firstChild);
  for(const group of container.querySelectorAll('fieldset'))add(group,[...group.querySelectorAll('input.choice')],`Select all ${group.querySelector('legend').textContent} ${unit}`,group.querySelector('legend').nextSibling);
  for(const choice of choices)choice.addEventListener('change',sync);
  sync();
}
function modelSummary(){
  const boxes=[...$('model-options').querySelectorAll('input.choice')],count=boxes.filter(b=>b.checked).length;
  $('models-summary').textContent=count===0?'No models':count===boxes.length?'All models':`${count} model${count===1?'':'s'}`;
}
function buildModels(){
  const models=[...new Map((data.averages||data.rows).map(r=>[modelKey(r),{provider:r.provider,model:r.model}])).values()].sort((a,b)=>(a.provider==='codex'?-1:1)-(b.provider==='codex'?-1:1)||a.provider.localeCompare(b.provider)||a.model.localeCompare(b.model));
  const keys=models.map(modelKey),current=[...$('model-options').querySelectorAll('input.choice')].map(b=>b.value);
  if(!keys.length){$('model-options').replaceChildren();modelSummary();return;}
  if(JSON.stringify(keys)===JSON.stringify(current))return;
  $('model-options').replaceChildren();
  for(const provider of [...new Set(models.map(m=>m.provider))]){
    const group=el('fieldset'),legend=el('legend',({codex:'Codex',claude:'Claude Code',copilot:'GitHub Copilot'})[provider]||provider);legend.style.color=colors[provider]||'#aaa';group.dataset.provider=provider;group.append(legend);
    for(const model of models.filter(m=>m.provider===provider)){
      const key=modelKey(model);if(!modelSelections.has(key))modelSelections.set(key,true);
      const label=el('label',undefined,'model-option'),input=el('input');input.type='checkbox';input.className='choice';input.value=key;input.checked=modelSelections.get(key);input.style.accentColor=colors[provider]||'#aaa';
      input.addEventListener('change',()=>{modelSelections.set(key,input.checked);modelSummary();render();});
      label.append(input,el('span',model.model));group.append(label);
    }
    $('model-options').append(group);
  }
  modelSummary();bulkControls($('model-options'),modelSelections,modelSummary,'models');
}
function buildTasks(){
  const rank={basic:-1,easy:0,medium:1,hard:2,harder:3,'harder-1':4,'harder-2':5};
  const tasks=[...new Map((data.averages||data.rows).map(r=>[taskKey(r),r])).values()].sort((a,b)=>(rank[a.difficulty]??4)-(rank[b.difficulty]??4)||a.task_id.localeCompare(b.task_id));
  const keys=tasks.map(taskKey),current=[...$('task-options').querySelectorAll('input.choice')].map(b=>b.value);
  if(!keys.length){$('task-options').replaceChildren();$('tasks-summary').textContent='No tasks';return;}
  if(JSON.stringify(keys)===JSON.stringify(current))return;
  $('task-options').replaceChildren();
  const summary=()=>{const boxes=[...$('task-options').querySelectorAll('input.choice')],count=boxes.filter(b=>b.checked).length;$('tasks-summary').textContent=count===0?'No tasks':count===boxes.length?'All tasks':`${count} task${count===1?'':'s'}`;};
  for(const difficulty of [...new Set(tasks.map(t=>t.difficulty))]){
    const group=el('fieldset');group.append(el('legend',difficulty?difficulty[0].toUpperCase()+difficulty.slice(1):'Unspecified'));
    for(const task of tasks.filter(t=>t.difficulty===difficulty)){
      const key=taskKey(task);if(!taskSelections.has(key))taskSelections.set(key,true);
      const label=el('label',undefined,'model-option'),input=el('input');input.type='checkbox';input.className='choice';input.value=key;input.checked=taskSelections.get(key);
      input.addEventListener('change',()=>{taskSelections.set(key,input.checked);summary();render();});
      label.append(input,el('span',taskLabel(task)));group.append(label);
    }
    $('task-options').append(group);
  }
  summary();bulkControls($('task-options'),taskSelections,summary,'tasks');
}
function taskTable(rows){
  const body=$('task-summaries');body.replaceChildren();
  const visible=new Set(rows.map(r=>JSON.stringify([r.source_run||'',taskKey(r)]))),seen=new Set();
  const tasks=(data.tasks||[]).filter(t=>visible.has(JSON.stringify([t.source_run||'',taskKey(t)])));
  for(const task of tasks.sort((a,b)=>a.task_id.localeCompare(b.task_id))){
    const key=JSON.stringify([task.task_set_id,task.task_id,task.difficulty,task.use_case,task.human_summary]);if(seen.has(key))continue;seen.add(key);
    const row=el('tr');for(const value of [taskLabel(task),task.human_summary||'A workflow summary was not recorded for this task.',task.difficulty||'Not recorded',task.use_case||'Not recorded'])row.append(el('td',value));body.append(row);
  }
  if(!seen.size){const row=el('tr'),cell=el('td','No tasks selected.');cell.colSpan=4;row.append(cell);body.append(row);}
}
function render(){
  if(!data)return;
  const unavailable=(data.unavailable_runs||[]),simulated=data.run.simulation||data.rows.some(r=>r.simulation);
  $('banner').hidden=!simulated&&!unavailable.length;
  $('banner').textContent=simulated?'Demo data — synthetic interface fixtures.':unavailable.length?`${unavailable.length} registered run(s) unavailable or awaiting results in this selection. This view is partial; unavailable runs are excluded from displayed totals.`:'';
  $('run-issues').hidden=!unavailable.length;
  $('run-issue-list').replaceChildren(...unavailable.map(r=>el('li',`${r.task_set_name}: ${r.source_run} — ${r.diagnostic}`)));
  const scoreX=$('x').value==='average_score',scoreY=$('y').value==='average_score',scoreAxis=scoreX||scoreY;
  const aggregateAxis=[$('x').value,$('y').value].some(aggregateMetric);
  if(aggregateAxis)$('median-focus').checked=true;
  if(scoreX)$('log-x').checked=false;
  if(scoreY)$('log-y').checked=false;
  $('median-focus').disabled=aggregateAxis;$('log-x').disabled=scoreX;$('log-y').disabled=scoreY;
  $('median-control').title=aggregateAxis?'Outcome metrics require grouped mode.':'';
  saveView();
  const csv=new URL('/results.csv',location.origin);
  if(experimentSelection)csv.searchParams.set('experiment',experimentSelection);
  const selection={};
  for(const [name,selections] of [['omitTasks',taskSelections],['omitModels',modelSelections]]){
    const omitted=[...selections].filter(([,selected])=>!selected).map(([key])=>key);
    if(omitted.length)selection[name]=omitted;
  }
  if(Object.keys(selection).length)csv.searchParams.set('selection',JSON.stringify(selection));
  document.querySelector('a.export').href=csv.pathname+csv.search;
  const showMedians=aggregateAxis||$('task-options').querySelectorAll('input.choice:checked').length>1;
  const focus=showMedians&&$('median-focus').checked;
  $('median-control').hidden=!showMedians;$('median-legend').hidden=!focus;$('task-legend').hidden=focus;
  $('median-score-control').hidden=!focus;
  $('median-grouping-control').hidden=!focus;
  const summaryLabel=[$('x').value,$('y').value].includes('cost_per_success_usd')?'summary':'median';
  $('median-caption').textContent=$('median-grouping').value==='model'?`Model ${summaryLabel} · efforts pooled`:`Model × effort ${summaryLabel}`;
  $('median-scores-control').hidden=!focus;
  $('median-scores-legend').hidden=!$('median-scores').checked;
  const rows=filtered();plot(rows,showMedians);taskTable(filtered(data.rows));
}
function buildScopes(){
  document.querySelector('h1').textContent=data?.experiment?.name||'Workflow evaluation';
}
async function load(){
  const generation=++loadGeneration;
  pendingLoads++;
  if(!data){
    $('banner').hidden=false;$('banner').textContent='Loading experiment results…';
    document.querySelector('a.export').removeAttribute('href');
  }
  try{
    const listing=await fetch('/api/experiments');if(!listing.ok)throw new Error(`Experiment listing failed (${listing.status})`);
    const {experiments}=await listing.json();if(generation!==loadGeneration)return;
    $('experiment-control').hidden=!experiments.length;
    $('experiment').replaceChildren();
    for(const e of experiments)option($('experiment'),e.id,e.name);
    if(!experimentSelection&&experiments.length)experimentSelection=experiments[0].id;
    if(experimentSelection&&!experiments.some(e=>e.id===experimentSelection))option($('experiment'),experimentSelection,'Unavailable experiment');
    $('experiment').value=experimentSelection;
    const r=await fetch('/api/results'+(experimentSelection?'?experiment='+encodeURIComponent(experimentSelection):''));
    if(!r.ok)throw new Error(`Results request failed (${r.status})`);
    const next=await r.json();if(generation!==loadGeneration)return;
    const unchanged=data&&JSON.stringify(data)===JSON.stringify(next);data=next;
    if(unchanged)return;
    buildScopes();buildModels();buildTasks();
    render();
  }catch(e){if(generation!==loadGeneration)return;data=null;document.querySelector('a.export').removeAttribute('href');$('plot').replaceChildren();$('task-summaries').replaceChildren();$('run-issues').hidden=true;$('banner').hidden=false;$('banner').textContent=e.message;}
  finally{pendingLoads--;}
}
$('experiment').addEventListener('change',()=>{
  experimentSelection=$('experiment').value;data=null;
  taskSelections.clear();modelSelections.clear();mutedMedians.clear();$('task-options').replaceChildren();$('model-options').replaceChildren();
  $('task-summaries').replaceChildren();$('run-issues').hidden=true;
  document.querySelector('h1').textContent=$('experiment').selectedOptions[0].textContent;
  $('tasks-summary').textContent='Loading tasks…';$('models-summary').textContent='Loading models…';
  $('plot').replaceChildren();saveView();load();
});
for(const id of ['x','y','labels','median-focus','median-scores','median-grouping','log-x','log-y'])$(id).addEventListener('change',render);
$('median-score').addEventListener('input',()=>{
  syncScore();
  render();
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){hideDetails();$('models-menu').open=false;$('tasks-menu').open=false;}});
window.addEventListener('resize',hideDetails);document.addEventListener('pointerdown',e=>{if(!e.target.closest('.point'))hideDetails();if(!e.target.closest('#models-menu'))$('models-menu').open=false;if(!e.target.closest('#tasks-menu'))$('tasks-menu').open=false;});
// A slow response must finish before polling again, or every refresh invalidates it.
load();setInterval(()=>{if(!pendingLoads)load();},15000);
