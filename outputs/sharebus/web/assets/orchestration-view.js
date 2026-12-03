(() => {
  'use strict';
  const labels = {
    pending: '대기', working: '진행 중', needs_reply: '답변 대기',
    needs_attention: '확인 필요', done: '완료', interrupted: '중단',
  };
  const clock = new Intl.DateTimeFormat('ko-KR', {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  });
  function node(tag, text) {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  }
  window.renderOrchestration = (target, board) => {
    if (!board.runs.length) {
      target.replaceChildren(node('p', '아직 위임한 작업이 없어요.'));
      return;
    }
    const summary = Object.entries(labels)
      .filter(([key]) => board.counts[key])
      .map(([key, label]) => label + ' ' + board.counts[key]).join(' · ');
    const fragment = document.createDocumentFragment();
    fragment.append(node('p', summary));
    for (const run of board.runs) {
      const group = document.createElement('section');
      group.append(node('h3', run.initiator + ' · ' + clock.format(new Date(run.started_at * 1000))));
      const list = document.createElement('ul');
      for (const task of run.tasks) {
        list.append(node('li', task.sender + ' → ' + task.recipient + ' · ' + labels[task.state]));
      }
      group.append(list);
      fragment.append(group);
    }
    if (board.has_older) fragment.append(node('p', '최근 작업 100개를 표시합니다.'));
    target.replaceChildren(fragment);
  };
})();
