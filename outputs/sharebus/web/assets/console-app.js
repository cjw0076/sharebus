(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const stateNames = {idle:'대기 중',running:'작업 중',queued:'전달 대기',awaiting_native_reply:'답변 대기',completed:'완료',needs_human:'확인 필요',waiting_for_user:'답변 필요',waiting_user:'답변 필요',paused:'일시정지',stopped:'중지됨',failed:'실패',interrupted:'중단됨',input_received:'답변 접수',expired:'기한 만료',cancelled:'취소됨'};
  const art = {codex:'codex',claude:'claude',antigravity:'gemini',gemini:'gemini'};
  let data, selected = '', pending, lastReceipt, reply, online = false, sending = false, saving = false, refreshing = false, timer;
  let optionSignature = '', memberSignature = '';
  let pages = [], pageCount = 1, feedBusy = false, renderedFeed = '', storageKey;
  let launchToken = new URLSearchParams(location.hash.slice(1)).get('token');
  if (launchToken !== null) history.replaceState(null, '', location.pathname + location.search);
  async function api(path, payload) {
    const options = {credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(12000)};
    if (payload !== undefined) Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Sharebus-Request':'1'},body:JSON.stringify(payload)});
    const response = await fetch(path, options);
    if (!response.ok) throw Object.assign(new Error('Sharebus request failed'),{status:response.status});
    return response.json();
  }
  function remember() {
    if (!storageKey) return;
    try {sessionStorage.setItem(storageKey, JSON.stringify({pending,job:lastReceipt?.job_id}));} catch {}
  }
  function message(id, value) {
    el(id).textContent = value;
    el(id).hidden = !value;
  }
  function nameOf(agent) { return agent?.label || agent?.provider || '에이전트'; }
  function displayName(agent) {
    let name = nameOf(agent);
    if (agent.role) name += ' · ' + agent.role;
    if (data.agents.filter(item=>nameOf(item)===nameOf(agent) && item.role===agent.role).length > 1) name += ' (' + agent.id.slice(0,8) + ')';
    return name;
  }
  function ready(agent) {return Boolean(agent?.direct_prompt_available);}
  function controls() {
    const blocked = !online || sending || Boolean(pending) || data?.paused;
    el('target').disabled = blocked || Boolean(reply);
    el('body').disabled = blocked || !(reply || selected);
    el('send').disabled = el('body').disabled || !el('body').value.trim() || (!reply && !ready(data?.agents.find(a=>a.id===selected)));
    el('roots').disabled = !online || saving || data?.direct_prompt_supported===false || !data || typeof data.agent_roots_enabled!=='boolean';
    el('retry').hidden = !pending || sending;
    el('retry').disabled = !online;
  }
  function paintTeam() {
    const agents = data.agents;
    const choices = agents.filter(ready);
    if (!selected && !el('body').value && !pending) selected = choices[0]?.id || '';
    const options = choices.map(agent=>new Option(displayName(agent),agent.id));
    const current = reply?.agentId || selected;
    if (!options.some(o=>o.value===current)) options.unshift(new Option(current ? displayName(agents.find(a=>a.id===current) || {label:'연결 확인 필요'}) : '연결할 에이전트 없음',current));
    const choicesKey = JSON.stringify(options.map(o=>[o.value,o.text]));
    if (choicesKey!==optionSignature) {el('target').replaceChildren(...options);optionSignature=choicesKey;}
    el('target').value = current;
    el('count').textContent = agents.length;
    const members = agents.map(agent=>{
      const row = document.createElement('button'); row.type='button'; row.className='member';
      row.disabled = !ready(agent) || !online || sending || Boolean(reply || pending);
      row.setAttribute('aria-pressed',String(agent.id===current));
      if (art[agent.provider]) { const img=document.createElement('img'); img.src='/assets/characters/sharebus-'+art[agent.provider]+'.svg'; img.alt=''; row.append(img); }
      else {const icon=document.createElement('span');icon.className='app-icon';icon.setAttribute('aria-hidden','true');icon.textContent=nameOf(agent).trim().slice(0,1);row.append(icon);}
      const details=document.createElement('span'), title=document.createElement('strong'), status=document.createElement('small');
      title.textContent=displayName(agent);
      status.textContent=agent.state==='idle' && !ready(agent) ? '직접 전달 대기' : stateNames[agent.state] || '연결 확인 필요';
      if(agent.mode==='wrapped_app') status.textContent='연결된 앱 · '+status.textContent;
      details.append(title,status);row.append(details);
      row.addEventListener('click',()=>{selected=agent.id;paintTeam();el('body').focus();});
      return row;
    });
    if (!members.length) {const p=document.createElement('p');p.className='empty';p.textContent='아직 연결된 동료가 없어요.';members.push(p);}
    const membersKey=JSON.stringify(agents.map(a=>[a.id,displayName(a),a.provider,a.mode,a.state,ready(a),a.id===current,online,sending,Boolean(reply || pending)]));
    if(membersKey!==memberSignature){el('agents').replaceChildren(...members);memberSignature=membersKey;}
    if (!saving) el('roots').checked=data.agent_roots_enabled===true;
    el('hint').textContent = data.paused ? '작업실이 일시정지됐어요.' : !choices.length && !reply ? '앱 연결 상태를 확인해 주세요.' : 'Ctrl + Enter';
    el('hint').dataset.shortcut=String(el('hint').textContent==='Ctrl + Enter');
    controls();
  }
  function startReply(context) {
    if (pending || sending || !online || el('body').value.trim() && !confirm('작성 중인 내용을 질문의 답변으로 사용할까요?')) return;
    reply=context; message('replyContext',nameOf(data.agents.find(a=>a.id===reply.agentId))+'의 질문에 답변'); el('cancelReply').hidden=false;
    paintTeam(); el('body').focus();
  }
  function clearReply() {reply=null;message('replyContext','');el('cancelReply').hidden=true;}
  async function feed() {
    if (feedBusy) return; feedBusy=true;
    try {
      const next=[]; let before;
      for(let i=0;i<pageCount;i++){
        const page=await api('/api/human-view'+(before?'?before='+encodeURIComponent(before):''));
        next.push(page);before=page.next_before;if (!before) break;
      }
      pages=next;
      const messages=pages.flatMap(p=>p.messages);
      const signature=JSON.stringify(messages);
      if(signature!==renderedFeed){
        window.SharebusHumanView.render(el('humanOutputs'),messages,{onReply:startReply});
        renderedFeed=signature;
      }
      el('older').hidden=!before;
      message('feedEmpty',el('humanOutputs').childElementCount?'':'아직 도착한 답변이 없어요.');
    } catch(error){if(error.status===401) throw error; message('feedEmpty','답변을 불러오지 못했어요. 연결을 확인해 주세요.');} finally{feedBusy=false;}
  }
  let boardBusy=false;
  async function loadBoard() {
    if (boardBusy || !online || !el('orchestration').open) return;
    boardBusy=true;
    try{
      const board=await api('/api/orchestration');
      if(el('orchestration').open) window.renderOrchestration(el('orchestration-list'),board);
    }catch{if(el('orchestration').open) el('orchestration-list').textContent='작업 현황을 불러오지 못했어요.';}
    finally{boardBusy=false;}
  }
  el('orchestration').addEventListener('toggle',loadBoard);
  function paintReceipt(receipt) {
    lastReceipt=receipt; remember();
    const target=data?.agents.find(a=>a.id===receipt.target);
    message('receipt',nameOf(target)+' · '+(stateNames[receipt.state] || '상태 확인 필요'));
  }
  async function refresh() {
    if (refreshing) return; refreshing=true;clearTimeout(timer);
    try {
      data=await api('/api/state');online=true;
      const key='sharebus:console:'+data.workspace.id;
      if (storageKey!==key){
        storageKey=key;let saved={};try{saved=JSON.parse(sessionStorage.getItem(key)||'{}');}catch{}
        pending=saved?.pending || null; lastReceipt=saved?.job?{job_id:saved.job}:null;
        if (pending){selected=pending.target;el('body').value=pending.body;message('warning','이전 요청의 접수 여부를 다시 확인해 주세요.');}
      }
      el('workspace').textContent=data.workspace.path.split(/[\\/]/).filter(Boolean).pop() || '작업실';
      el('network').textContent=data.paused?'일시정지':'연결됨';el('network').dataset.state='online';
      if(el('auth').open)el('auth').close();
      paintTeam();
      await Promise.all([feed(),loadBoard()]);
      if (lastReceipt?.job_id && !sending) {
        const id=lastReceipt.job_id;
        try {const receipt=await api('/api/prompt/'+encodeURIComponent(id));if(lastReceipt?.job_id===id)paintReceipt(receipt);} catch(error){if(error.status===401)throw error; if(lastReceipt?.job_id===id)message('receipt','작업 상태를 확인하지 못했어요.');}
      }
    } catch(error) {
      online=false;el('network').textContent='연결 확인 필요';delete el('network').dataset.state;
      if (error.status===401 && !el('auth').open) el('auth').showModal();
      controls();
    } finally {refreshing=false;timer=setTimeout(refresh,document.hidden?16000:3500);}
  }
  async function dispatch() {
    if (!pending || sending || !online) return;
    sending=true;controls();
    try{
      const receipt=await api('/api/prompt',pending);
      pending=null;el('body').value='';message('warning','');paintReceipt(receipt);
    } catch(error){
      if ([400,403,404,409,413].includes(error.status)){pending=null;remember();message('warning','보내지 못했어요. 수신자와 작업실 상태를 확인해 주세요.');}
      else{message('warning','접수 여부를 확인하지 못했어요. 같은 요청으로 다시 확인할 수 있어요.');}
    }finally{sending=false;controls();await refresh();}
  }
  el('composer').addEventListener('submit',async event=>{
    event.preventDefault(); if (el('send').disabled) return;
    const body=el('body').value;
    if(reply){
      const saved=reply;sending=true;controls();
      try{await api('/api/message',{to:saved.agentId,in_reply_to:saved.eventId,body,kind:'answer'});clearReply();el('body').value='';message('warning','');message('receipt','답변을 보냈어요.');}
      catch{message('warning','답변의 접수 상태를 확인해 주세요.');}
      finally{sending=false;controls();await refresh();}
    }else{
      pending={target:selected,body,request_id:crypto.randomUUID()};remember();await dispatch();
    }
  });
  el('older').onclick=async()=>{if(feedBusy)return;pageCount++;await feed();};
  el('retry').onclick=dispatch;
  el('body').oninput=controls;
  el('body').onkeydown=event=>{
    if (!event.isComposing && event.key==='Enter' && (event.ctrlKey || event.metaKey) && !el('send').disabled) {
      event.preventDefault();el('composer').requestSubmit();
    }
  };
  el('target').onchange=()=>{selected=el('target').value;paintTeam();};
  el('cancelReply').onclick=()=>{clearReply();paintTeam();};
  el('settingsOpen').onclick=()=>el('settings').showModal();
  el('roots').onchange=async()=>{
    saving=true;controls();el('settingsError').textContent='';
    try{const response=await api('/api/agent-roots',{enabled:el('roots').checked});data.agent_roots_enabled=response.agent_roots_enabled;}
    catch{el('settingsError').textContent='설정을 저장하지 못했어요. 연결 상태를 확인해 주세요.';}
    finally{saving=false;paintTeam();await refresh();}
  };
  el('auth').oncancel=event=>event.preventDefault();
  el('login').onsubmit=async event=>{
    event.preventDefault();const token=el('token').value.trim();el('token').value='';
    try{await api('/api/auth',{token});el('loginError').textContent='';await refresh();}catch{el('loginError').textContent='작업실 접속 정보를 확인해 주세요.';}
  };
  window.addEventListener('online',refresh);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
  (async()=>{if(launchToken){try{await api('/api/auth',{token:launchToken});}catch{}finally{launchToken=null;}}await refresh();})();
})();
