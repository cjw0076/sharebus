(() => {
  const panel = document.getElementById('sessionInspector');
  const picker = document.getElementById('inspectionTarget');
  const body = document.getElementById('inspectionBody');
  const element = (tag, value) => {
    const node = document.createElement(tag);
    node.textContent = value;
    return node;
  };
  const time = value => new Date(value * 1000).toLocaleString('ko-KR');
  function section(parent, label, lines) {
    parent.append(element('h3', label));
    const list = document.createElement('ul');
    for (const line of lines.length ? lines : ['기록 없음']) list.append(element('li', line));
    parent.append(list);
  }
  async function get(path) {
    const response = await fetch(path, {credentials:'same-origin', cache:'no-store', signal:AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error('조회 실패');
    return response.json();
  }
  let request = 0;
  async function load() {
    const current = ++request;
    try {
      const state = await get('/api/state');
      if (request !== current) return;
      const previous = picker.value;
      picker.replaceChildren(...state.agents.map(a => new Option(a.label + ' · ' + a.provider + ' · ' + a.id.slice(0,8), a.id)));
      if (state.agents.some(a => a.id === previous)) picker.value = previous;
      if (!picker.value) { body.textContent = '등록된 참가자가 없어요.'; return; }
      const d = await get('/api/sessions/' + encodeURIComponent(picker.value));
      if (request !== current) return;
      const view = document.createDocumentFragment(), session = d.agent;
      section(view, '작업 위치와 신원', [d.workspace, d.session_folder, '참가자 ' + session.id,
        '네이티브 세션 ' + (session.native_session_id || '미확인'), '역할 ' + (session.role || '미지정')]);
      section(view, '통신 방식', [d.protocol.endpoint, d.protocol.transport, d.protocol.lifecycle, d.protocol.agent_bus]);
      const states = {running:'현재 실행 중',exited:'종료 확인',last_seen:'마지막 관측'};
      section(view, '프로세스 기록', d.processes.map(p => states[p.status] + ' · PID ' + p.pid + ' · ' + time(p.started)
        + ' · ' + p.executable + ' · 작업 폴더 ' + p.cwd + ' · 세대 ' + p.generation
        + ' · 도구 모드 ' + (p.relay_tools ? '릴레이' : '작업실')
        + ' · 구독 전용 검사 ' + (p.subscription_only ? '사용' : '미설정')
        + ' · 보고된 모델 ' + (p.model || '미관측')));
      const profile = d.requested_profile;
      section(view, '설정과 참조 후보', [
        '메인 모델 선호 ' + (profile.model_id || profile.display_model || '미지정') + ' · 추론 강도 ' + (profile.effort || '미지정'),
        ...d.references.map(f => (f.scope === 'host_candidate' ? '호스트 설정 후보' : '작업실') + ' · '
          + (f.present === null ? '확인 불가' : f.present ? '파일 있음' : '파일 없음') + ' · ' + f.path)
      ]);
      if (d.configured_env_names.length) section(view, 'Sharebus가 전달한 환경 항목', d.configured_env_names);
      if (d.declared_capabilities.length) section(view, '참가자가 선언한 기능', d.declared_capabilities);
      section(view, '공급자가 보고한 파일 사용', d.provider_file_reports.map(f => time(f.seen) + ' · ' + f.operation + ' · ' + f.path));
      section(view, '작업실에 공유된 파일', d.shared_files.map(f => f.relative_path + ' · ' + f.size + ' B'));
      section(view, '확인된 Sharebus 호출', d.broker_operations.map(op => op.route + ' · ' + op.uses + '회 · ' + time(op.last_seen)));
      if (d.observed_hook) section(view, '관측된 호스트 연결', [d.observed_hook.native_hook_source || d.observed_hook.hook_source]);
      section(view, '최근 작업 연결', d.jobs.map(j => j.state + ' · job ' + j.id + ' · event ' + j.event_id + ' · root ' + j.root_id));
      view.append(element('p', d.visibility));
      body.replaceChildren(view);
    } catch {
      if (request === current) body.textContent = '세션 상세를 가져오지 못했어요. 작업실 연결을 확인해 주세요.';
    }
  }
  panel.addEventListener('toggle', () => { if (panel.open) load(); else ++request; });
  picker.addEventListener('change', load);
  document.getElementById('refreshInspection').addEventListener('click', load);
})();
