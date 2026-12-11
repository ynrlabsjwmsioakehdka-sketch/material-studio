(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const active = new Set(['queued', 'searching', 'waiting_user', 'downloading']);
  const labels = {queued:'等待执行',searching:'正在搜索',waiting_user:'等待你操作',ready:'待选择',downloading:'正在下载',completed:'已完成',partial:'部分完成',failed:'执行失败',cancelled:'已停止',interrupted:'待恢复'};
  const itemLabels = {discovered:'待下载',found:'待下载',resolving:'解析中',downloading:'下载中',done:'已保存',failed:'失败，可重试',interrupted:'待恢复'};
  const local = {plan:null, job:null, selected:new Set(), timer:null, busy:false, renderKey:'', loading:false};
  const saved = (key, value) => { try { if (value === undefined) return localStorage.getItem(key); localStorage.setItem(key, value); } catch {} return null; };
  const node = (tag, className, text) => { const n=document.createElement(tag); if(className)n.className=className; if(text !== undefined)n.textContent=String(text); return n; };
  const validUrl = value => { try { const u=new URL(value); return ['http:','https:'].includes(u.protocol)?u.href:null; } catch {return null;} };
  async function request(path, data) {
    const response = await fetch(path, data === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}).catch(() => {throw new Error('本地服务未连接，请重新启动素材台后重试。');});
    const body = await response.json();
    if (!response.ok || body.success === false) throw new Error(body.error || '操作未完成');
    return body;
  }
  function message(text, error=false) { $('collectionMessage').textContent=text; $('collectionMessage').classList.toggle('error',error); }
  function mode(value) {
    document.body.dataset.view=value;
    $('collectionMode').classList.toggle('active',value==='collect');
    $('manualMode').classList.toggle('active',value!=='collect');
    $('collectionMode').setAttribute('aria-pressed',String(value==='collect'));
    $('manualMode').setAttribute('aria-pressed',String(value!=='collect'));
  }
  function providerHint() {
    const provider=$('collectionProvider').value;
    $('collectionProviderHint').textContent=provider==='ego'?'使用 Ego 中已有的抖音登录状态。搜索在独立任务空间进行，遇到验证可随时接管。':provider==='deepseek'?'公开网页检索可能无法覆盖全部站内作品；获取链接后将使用 Ego 解析。':'备用应用浏览器使用独立登录状态，首次使用可能需要登录抖音。';
  }
  async function prepare() {
    if(local.busy)return;
    local.busy=true; $('collectionPlanBtn').disabled=true; message('正在整理采集条件…');
    try {
      const data=await request('/api/collect/plan',{text:$('collectionInput').value,provider:$('collectionProvider').value || 'ego',limit:5});
      local.plan=data.plan;
      $('collectionPlan').hidden=false;
      $('collectionPlanType').textContent=data.plan.input_type==='links'?'作品链接':'关键词搜索';
      $('collectionQueryFields').hidden=data.plan.input_type==='links';
      $('collectionLinks').hidden=data.plan.input_type!=='links';
      $('collectionLinks').replaceChildren(...data.plan.links.map(url=>node('p','',url)));
      $('collectionQuery').value=data.plan.query;
      $('collectionLimit').value=data.plan.limit;
      $('collectionStartBtn').textContent=data.plan.input_type==='links'?'导入作品链接 →':'开始搜索 →';
      $('collectionWarnings').replaceChildren(...data.plan.warnings.map(w=>node('li','',w)));
      $('collectionWarnings').hidden=!data.plan.warnings.length;
      message('请确认搜索词、数量和保存目录。');
      $('collectionPlan').scrollIntoView({behavior:'smooth',block:'nearest'});
    } catch(error) { message(error.message,true); }
    finally {local.busy=false; $('collectionPlanBtn').disabled=false;}
  }
  async function start() {
    if(!local.plan||local.busy)return;
    local.busy=true; $('collectionStartBtn').disabled=true;
    try {
      const plan={...local.plan};
      if(plan.input_type==='search')Object.assign(plan,{query:$('collectionQuery').value.trim(),limit:Number($('collectionLimit').value),provider:$('collectionProvider').value});
      const output=$('collectionOutputDir').value.trim();
      const {job}=await request('/api/collect/jobs',{plan,output_dir:output});
      saved('collectionOutputDir',output);
      local.selected.clear(); setJob(job); await history(); message('采集任务已创建。');
    } catch(error){message(error.message,true);}
    finally {local.busy=false; $('collectionStartBtn').disabled=false;}
  }
  function setJob(job) {
    if(local.job?.id!==job.id){local.selected.clear();local.renderKey='';}
    local.job=job; saved('collectionJobId',job.id); render(); schedule();
  }
  function selection() {
    const eligible=(local.job?.candidates||[]).filter(c=>c.status!=='done');
    const disabled=active.has(local.job?.status)||local.busy;
    $('collectionDownloadBtn').disabled=disabled||!local.selected.size;
    $('collectionDownloadBtn').textContent=`下载选中作品${local.selected.size?'（'+local.selected.size+'）':''}`;
    $('collectionSelectAll').disabled=disabled||!eligible.length;
    $('collectionSelectAll').checked=!!eligible.length&&eligible.every(c=>local.selected.has(c.id));
    $('collectionSelectAll').indeterminate=local.selected.size>0&&!$('collectionSelectAll').checked;
  }
  function renderCandidates(job) {
    const key=JSON.stringify([job.id,active.has(job.status),job.candidates]);
    if(key===local.renderKey){selection();return;}
    local.renderKey=key;
    const rows=job.candidates.map(candidate=>{
      const card=node('article','collection-candidate');
      const checkbox=node('input'); checkbox.type='checkbox'; checkbox.setAttribute('aria-label','选择 '+candidate.title); checkbox.checked=local.selected.has(candidate.id); checkbox.disabled=active.has(job.status)||candidate.status==='done';
      if(candidate.status==='done'){local.selected.delete(candidate.id);checkbox.checked=false;}
      checkbox.addEventListener('change',()=>{checkbox.checked?local.selected.add(candidate.id):local.selected.delete(candidate.id);selection();});
      card.append(checkbox);
      const cover=validUrl(candidate.cover);
      if(cover){const image=node('img','collection-candidate-cover');image.alt='';image.loading='lazy';image.referrerPolicy='no-referrer';image.src=cover;image.onerror=()=>image.replaceWith(node('div','collection-candidate-cover collection-candidate-placeholder','↗'));card.append(image);}
      else card.append(node('div','collection-candidate-cover collection-candidate-placeholder','↗'));
      const content=node('div'); content.append(node('h3','',candidate.title||'待解析作品'),node('p','collection-candidate-byline',`${candidate.author||'作者待解析'} · ${candidate.source==='deepseek'?'公开搜索':candidate.source==='input'?'输入链接':'抖音站内'} · ${candidate.work_id}`));
      const bottom=node('div','collection-candidate-bottom'); const status=node('span','collection-candidate-status',itemLabels[candidate.status]||candidate.status);status.dataset.status=candidate.status;bottom.append(status);
      const url=validUrl(candidate.url);if(url){const link=node('a','','查看原作品 ↗');link.href=url;link.target='_blank';link.rel='noopener noreferrer';bottom.append(link);}
      (candidate.files||[]).forEach((file,index)=>{
        if(!/\.(mp4|webm|mov|m4v|png|jpe?g|webp)$/i.test(file))return;
        const link=node('a','',/\.(mp4|webm|mov|m4v)$/i.test(file)?'播放已下载视频':'查看图片');
        link.href=`/api/collect/jobs/${encodeURIComponent(job.id)}/media/${encodeURIComponent(candidate.id)}/${index}`;link.target='_blank';link.rel='noopener';bottom.append(link);
      });
      content.append(bottom);
      if(candidate.error)content.append(node('p','collection-candidate-error',candidate.error));
      if(candidate.files?.length){const list=node('ul','collection-candidate-files');candidate.files.forEach(file=>list.append(node('li','',file)));content.append(list);}
      card.append(content);return card;
    });
    $('collectionCandidates').replaceChildren(...rows); selection();
  }
  function render() {
    const job=local.job;if(!job)return;
    $('collectionJob').hidden=false;
    $('collectionJobTitle').textContent=job.plan.query||'链接采集';
    $('collectionJobStatus').textContent=labels[job.status]||job.status;
    $('collectionJobStatus').dataset.status=job.status;
    $('collectionJobMessage').textContent=job.message||'';
    $('collectionHandoff').hidden=job.status!=='waiting_user';
    $('collectionRetryBtn').hidden=!['failed','partial','interrupted','cancelled'].includes(job.status);
    $('collectionCancelBtn').hidden=!active.has(job.status);
    $('collectionCancelBtn').disabled=!!job.cancel_requested;
    $('collectionFolderBtn').hidden=!job.candidates.some(c=>c.files?.length);
    $('collectionJobError').hidden=!job.error;
    $('collectionJobError').textContent=job.error||'';
    const done=job.candidates.filter(c=>c.status==='done').length;
    $('collectionJobCount').textContent=`${job.candidates.length} 个候选 · ${done} 个已保存`;
    $('collectionSelection').hidden=!job.candidates.length;
    $('collectionJobEmpty').hidden=!!job.candidates.length;
    $('collectionJobEmpty').querySelector('p').textContent=active.has(job.status)?'正在处理，结果会自动更新。':'尚无可下载的候选作品，请查看任务说明。';
    const step=job.status==='searching'||job.status==='waiting_user'?'search':job.status==='ready'?'choose':job.plan&&job.candidates.length?'save':'input';
    document.querySelectorAll('[data-collect-step]').forEach(item=>item.classList.toggle('active',item.dataset.collectStep===step));
    renderCandidates(job);
  }
  function schedule(){clearTimeout(local.timer);if(active.has(local.job?.status))local.timer=setTimeout(poll,1500);}
  async function poll(){if(!local.job)return;try{const {job}=await request('/api/collect/jobs/'+local.job.id);setJob(job);if(!active.has(job.status))await history();}catch(error){message(error.message,true);local.timer=setTimeout(poll,5000);}}
  async function action(name, data={}) {
    if(!local.job||local.busy)return;local.busy=true;selection();
    try{const {job}=await request(`/api/collect/jobs/${local.job.id}/${name}`,data);setJob(job);await history();}
    catch(error){message(error.message,true);}finally{local.busy=false;selection();}
  }
  async function history() {
    const {jobs}=await request('/api/collect/jobs');
    $('collectionHistory').replaceChildren(...jobs.slice(0,12).map(job=>{
      const button=node('button','collection-history-item');button.type='button';button.setAttribute('aria-current',String(job.id===local.job?.id));
      button.append(node('strong','',job.plan.query||'链接采集'));
      const small=node('small');small.append(node('span','',labels[job.status]||job.status),node('span','',new Date(job.created_at*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})));button.append(small);
      button.addEventListener('click',()=>setJob(job));return button;
    }));
    if(!jobs.length)$('collectionHistory').append(node('p','collection-history-empty','还没有采集任务。'));
    return jobs;
  }
  $('collectionMode').addEventListener('click',()=>mode('collect'));
  $('manualMode').addEventListener('click',()=>mode('manual'));
  $('platformNav').addEventListener('click',event=>{if(event.target.closest('[data-platform-id]'))mode('manual');});
  $('collectionPlanBtn').addEventListener('click',prepare);
  $('collectionInput').addEventListener('keydown',event=>{if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)){event.preventDefault();prepare();}});
  document.querySelectorAll('[data-collect-example]').forEach(button=>button.addEventListener('click',()=>{$('collectionInput').value=button.dataset.collectExample;$('collectionInput').focus();}));
  $('collectionProvider').addEventListener('change',providerHint);
  $('collectionStartBtn').addEventListener('click',start);
  $('collectionResumeBtn').addEventListener('click',()=>action('resume'));
  $('collectionRetryBtn').addEventListener('click',()=>action('resume'));
  $('collectionCancelBtn').addEventListener('click',()=>action('cancel'));
  $('collectionDownloadBtn').addEventListener('click',()=>action('download',{candidate_ids:[...local.selected]}));
  $('collectionSelectAll').addEventListener('change',event=>{
    local.selected.clear();if(event.target.checked)(local.job?.candidates||[]).filter(c=>c.status!=='done').forEach(c=>local.selected.add(c.id));local.renderKey='';render();
  });
  $('collectionFolderBtn').addEventListener('click',()=>request('/api/open-folder',{path:local.job.output_dir}).catch(error=>message(error.message,true)));
  $('collectionRefreshBtn').addEventListener('click',()=>history().catch(error=>message(error.message,true)));
  async function init() {
    try {
      const caps=await request('/api/collect/capabilities');
      $('collectionProvider').replaceChildren(...caps.providers.map(provider=>{const option=node('option','',provider.label+(provider.available?'':'（未配置）'));option.value=provider.id;option.disabled=!provider.available;return option;}));
      $('collectionProvider').value=caps.providers.find(p=>p.id==='ego'&&p.available)?.id||caps.providers.find(p=>p.available)?.id||'browser';providerHint();
      const dir=saved('collectionOutputDir')||(await request('/api/default-output-dir')).output_dir;$('collectionOutputDir').value=dir;
      const jobs=await history();const previous=jobs.find(job=>job.id===saved('collectionJobId'))||jobs[0];if(previous)setJob(previous);
    }catch(error){message(error.message,true);}
  }
  init();
})();
