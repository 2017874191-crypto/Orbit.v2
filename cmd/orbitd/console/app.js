'use strict';
const el = id => document.getElementById(id);
const put = (id, value) => { el(id).textContent = value; };
const node = (tag, text, style = '') => {
  const n = document.createElement(tag);
  n.textContent = text;
  n.className = style;
  return n;
};
const labels = {
  accepted:'已接收', dispatching:'派发中', running:'执行中', completed:'正常结束',
  interrupted:'执行中断', failed:'执行失败', unknown:'结果未知', cancelled:'已取消', reply:'收到回复',
  read_file:'读取文件', edit_file:'编辑文件', write_file:'写入文件', find:'查找文件',
  list_dir:'查看目录', grep:'搜索内容', exec:'执行命令'
};
const clock = iso => new Date(iso).toLocaleTimeString('zh-CN',{hour12:false});
let token = sessionStorage.getItem('orbit.view') || '';
let current = '', tasks = [], events = [], review, nextPage = false, version = 0;
let busy = false, rendered = '', listSnapshot = '';
const hashID = () => location.hash.slice(1).match(/^[a-f0-9]{32}$/)?.[0] || '';
async function get(path) {
  const response = await fetch('/console/api/turns' + path, {
    headers:{Authorization:'Bearer '+token}, signal:AbortSignal.timeout(8000),redirect:'error'
  });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
function disconnect() {
  version++;
  sessionStorage.removeItem('orbit.view');
  current = token = '';
  events = tasks = [];
  review = null;
  el('layout').hidden = el('logout').hidden = true;
  el('login').hidden = false;
  put('connection','未连接');
  el('tasks').replaceChildren();
  document.querySelector('article').hidden = true;
}
function select(id) {
  version++;
  current = id;
  rendered = '';
  listSnapshot = '';
  events = [];
  review = null;
  document.querySelector('article').hidden = true;
  el('empty').hidden = false;
  put('empty',id ? '正在读取任务…' : '等待终端提交任务');
  el('copy').textContent = '复制任务 ID';
  document.querySelector('main').scrollTop = 0;
}
function renderList() {
  const q = el('search').value.trim().toLowerCase();
  const items = tasks.filter(t => [t.turn_id,t.workspace,t.prompt].join(' ').toLowerCase().includes(q));
  el('tasks').replaceChildren(...items.map(t => {
    const b = node('button','',t.turn_id===current ? 'selected':'');
    b.append(node('span',t.prompt),node('small',t.workspace+' · '+t.turn_id.slice(0,8)+' · '+labels[t.status]));
    b.onclick = () => { location.hash = t.turn_id; };
    return b;
  }));
  if (!items.length) put('tasks', q ? '已加载任务中没有匹配项' : '暂无任务');
  el('more').hidden = !nextPage;
}
function renderEvents() {
  const rows = [];
  const calls = new Map();
  for (const e of events) {
    const data = e.data || {};
    if(e.kind==='tool' && data.phase==='complete' && calls.has(data.call_id)){
      const row = calls.get(data.call_id);
      row.end = data;
      calls.delete(data.call_id);
      continue;
    }
    const row = {e};
    if(e.kind==='tool' && data.phase==='start') calls.set(data.call_id,row);
    rows.push(row);
  }
  el('timeline').replaceChildren(...rows.reverse().map(({e,end})=>{
    const data = e.data || {};
    const name = e.kind==='tool' ? data.name : e.kind;
    const item = node('li', labels[name] || name);
    let note = clock(e.observed_at);
    if (e.kind==='tool') {
      note+=' · '+(end ? (end.failed?'失败':'完成') : '已开始，等待回执');
      if (end?.duration_ms!=null) note+=' · '+Math.round(end.duration_ms)+' ms';
    }
    if(end?.failed) item.className='bad tool-failed';
    if(['unknown','failed'].includes(e.kind)) item.className='bad';
    if(data.reason) note+=' · '+data.reason;
    item.append(node('small',note));
    return item;
  }));
}
function renderReview(value) {
  el('review').hidden = !value;
  if (!value) return;
  put('filename',value.target);
  put('before',value.before);
  put('after',value.after);
  el('after').className=value.exit===0?'good':'bad';
  put('digest',new Date(value.recorded).toLocaleString()+'\nSHA-256  '+value.digest);
  el('patch').replaceChildren(...value.patch.split('\n').map(line=>{
    const style = line.startsWith('@@')?'hunk':line.startsWith('+')?'add':line.startsWith('-')?'del':'';
    return node('span',line || ' ',style);
  }));
  el('download').disabled = !value.patch;
  if(!value.patch) put('patch','目标文件没有变化');
}
function render(t) {
  el('empty').hidden = true;
  document.querySelector('article').hidden = false;
  put('workspace',t.workspace+'  /  '+t.turn_id);
  put('title',t.prompt.split('\n')[0].slice(0,64));
  put('prompt',t.prompt);
  el('request').hidden = t.prompt===el('title').textContent;
  const last = events.at(-1)?.data || {};
  const delivery = last.delivery;
  const status = delivery?.execution || t.status;
  const active=['accepted','dispatching','running'].includes(t.status);
  el('progress').hidden=!active;
  if(active) {
    const event=events.at(-1);
    const name=event?.kind==='tool' ? last.name : event?.kind || t.status;
    const phase=last.phase==='start'?'进行中':last.phase==='complete'?(last.failed?'失败':'完成'):'';
    put('latest',(labels[name] || name)+' '+phase);
    put('elapsed',event ? '更新于 '+clock(event.observed_at)+' · 任务尚未结束' : '等待执行记录');
  }
  const verdict = delivery?.artifact?.verdict;
  put('status',labels[status] || status);
  el('verdict').hidden=!verdict || verdict==='unchecked';
  put('verdict','运行时文件校验   '+({passed:'通过',failed:'未通过',error:'检查异常'})[verdict]);
  el('verdict').className=verdict==='passed'?'good':'bad';
  put('calls',(last.tool_calls ?? events.filter(e=>e.kind==='tool' && e.data.phase==='start').length)+' 次');
  const failures=events.filter(e=>e.kind==='tool' && e.data.failed && e.data.phase==='complete');
  el('failures').hidden=!failures.length;
  put('failures',failures.length+' 次工具调用失败，查看记录 ↓');
  put('tokens',last.usage?.total_tokens?.toLocaleString() ?? '—');
  review=t.review;
  put('retest',review ? (review.exit===0?'通过':'未通过'):'暂无记录');
  el('retest').className=review ? (review.exit===0?'good':'bad'):'';
  const notices={
    unknown:'任务可能已经改动文件。请先核对最后一次工具调用与实际文件，再决定是否重新提交。',
    failed:'执行失败，请检查工具记录和本机 Worker 日志。',
    interrupted:'运行提前结束，请结合实际产物检查剩余工作。',
    cancelled:'任务已取消。已完成的写入仍需核对。'
  };
  const notice=notices[status] || (t.cancel_requested && t.status!=='completed' ? '正在请求取消' : '');
  el('notice').hidden=!notice;
  put('notice',notice);
  put('answer',events.filter(e=>e.kind==='reply').map(e=>e.data.text).join('\n') || '暂无回复');
  put('raw',JSON.stringify(last,null,2));
  renderReview(review);
  renderEvents();
}
async function refresh(more=false) {
  if(!token || busy) return;
  busy=true;
  const epoch=version;
  try {
    const page=await get(more?'?before='+tasks.at(-1).cursor:'');
    if(epoch!==version) return;
    if(more || tasks.length<=50) nextPage=page.length===50;
    tasks=more ? tasks.concat(page) : [...new Map([...tasks,...page].map(t=>[t.turn_id,t])).values()].sort((a,b)=>b.cursor-a.cursor);
    sessionStorage.setItem('orbit.view',token);
    el('layout').hidden=el('logout').hidden=false;
    el('login').hidden=true;
    put('connection','已连接 · 只读');
    if (!current) current=hashID() || tasks[0]?.turn_id || '';
    const listKey=JSON.stringify(tasks);
    if(listKey!==listSnapshot) {
      renderList();
      listSnapshot=listKey;
    }
    if (!current) return;
    const t=await get('/'+current);
    if(epoch!==version) return;
    let batch;
    do {
      batch=await get('/'+current+'/events?after='+(events.at(-1)?.seq||0));
      if(epoch!==version) return;
      events.push(...batch);
    } while(batch.length===200);
    const key=[current,t.status,t.cancel_requested,events.at(-1)?.seq,t.review?.recorded].join('/');
    if (key!==rendered) {
      render(t);
      rendered=key;
    }
  } catch(err) {
    if(epoch!==version) return;
    if(err.message==='401') { disconnect(); put('error','只读密钥无效'); }
    else if(err.message==='404') {put('empty','找不到这个任务，请从列表选择。');}
    else {put('connection','连接中断，正在重试');put('error','无法连接本机服务');}
  } finally {
    busy=false;
    if(epoch!==version && token) refresh();
  }
}
el('login').onsubmit=e=>{
  e.preventDefault();
  version++;
  token=el('key').value.trim();
  el('key').value='';
  refresh();
};
el('logout').onclick=()=>{disconnect();location.reload();};
el('search').oninput=renderList;
el('refresh').onclick=()=>refresh();
el('failures').onclick=()=>document.querySelector('.tool-failed')?.scrollIntoView({block:'center'});
el('more').onclick=()=>refresh(true);
el('copy').onclick=async()=>{
  try{await navigator.clipboard.writeText(current);put('copy','已复制');}
  catch{put('copy','请选中左侧编号复制');}
};
el('download').onclick=()=>{
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([review.patch],{type:'text/plain'}));
  link.download=current+'.patch';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),1000);
};
window.onhashchange=()=>{select(hashID());refresh();};
setInterval(()=>{if(!document.hidden)refresh();},2500);
refresh();
