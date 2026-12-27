(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const size = bytes => bytes >= 1024 ** 3 ? (bytes / 1024 ** 3).toFixed(1) + 'GB' : Math.round(bytes / 1024 ** 2) + 'MB';
  const load = value => value === null ? '측정 중' : value.toFixed(1) + '%';
  const spent = seconds => seconds < 60 ? seconds + '초' : seconds < 3600 ? Math.round(seconds / 60) + '분' :
    `${Math.floor(seconds / 3600)}시간 ${Math.round(seconds % 3600 / 60)}분`;
  const states = {busy: '작업 중', idle: '대기', waiting: '답변 기다림'};
  const opened = new Set();
  let timer = 0, running = false, held = false;
  let resource = null;            // which card is expanded: 'memory', 'cpu' or null
  let asking = null, asked = 0;   // the force-quit button waiting for its second click

  function node(tag, cls, text) {
    const item = document.createElement(tag);
    if (cls) item.className = cls;
    if (text !== undefined) item.textContent = text;
    return item;
  }
  function show(name, value, percent, tone, left, right) {
    const box = byId('system-' + name);
    const number = box.querySelector('.pct'), fill = box.querySelector('.bar > i');
    number.textContent = value;
    number.style.color = fill.style.background = tone;
    fill.style.width = Math.min(100, percent) + '%';
    const [first, second] = box.querySelectorAll('.bot span');
    first.textContent = left; second.textContent = right;
  }
  function quitButton(id, name, targets, warning) {
    const button = node('button', 'quit');
    button.type = 'button';
    const waiting = asking === id && Date.now() - asked < 6000;
    button.textContent = waiting ? '정말 종료?' : '강제 종료';
    button.classList.toggle('sure', waiting);
    button.title = warning || `${name} 강제 종료 · 저장하지 않은 내용은 사라집니다`;
    button.setAttribute('aria-label', button.title);
    button.addEventListener('click', async event => {
      event.preventDefault(); event.stopPropagation();
      const message = byId('process-message');
      if (!(asking === id && Date.now() - asked < 6000)) {
        asking = id; asked = Date.now();
        for (const other of document.querySelectorAll('#system-panel .quit.sure')) { other.classList.remove('sure'); other.textContent = '강제 종료'; }
        button.classList.add('sure'); button.textContent = '정말 종료?';
        message.textContent = warning || `${name}: 저장하지 않은 내용은 사라집니다. 한 번 더 누르면 종료합니다.`;
        return;
      }
      asking = null; button.disabled = true; button.textContent = '종료 중';
      try {
        const response = await fetch('/api/processes/kill', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-AIUsage-Request': '1'},
          body: JSON.stringify({targets})});
        const data = await response.json();
        message.textContent = `${name}: ${response.ok ? data.message : data.error}`;
      } catch { message.textContent = `${name}: 종료 요청을 보내지 못했습니다.`; }
      void update();
    });
    return button;
  }
  function processRow(item) {
    const row = node('div', 'process');
    const name = node('span', 'chat-name');
    const detail = [item.count > 1 ? `프로세스 ${item.count}개` : '', item.chat ? `채팅: ${item.chat}` : '', item.hint].filter(Boolean).join(' · ');
    name.append(node('b', '', item.name));
    if (detail) name.append(node('small', '', detail));
    const ram = node('span', 'num ram' + (resource === 'memory' ? ' key' : ''), size(item.memory));
    const cpu = node('span', 'num cpu' + (resource === 'cpu' ? ' key' : ''), load(item.cpu));
    row.append(name, ram, cpu, item.locked ? node('span', 'locked', item.locked) : quitButton('app:' + item.id, item.name, item.targets,
      item.chat && item.name === 'claude' ? `Claude 채팅 "${item.chat}"이 중단됩니다. 한 번 더 누르면 종료합니다.` :
      item.name === 'Cursor' ? 'Cursor와 그 안의 채팅이 모두 중단되고, 저장하지 않은 내용은 사라집니다. 한 번 더 누르면 종료합니다.' : ''));
    return row;
  }
  function renderProcesses(data) {
    if (!resource || !data.available) return;
    byId('process-title').textContent = resource === 'memory' ? 'RAM을 많이 쓰는 앱' : 'CPU를 많이 쓰는 앱';
    byId('process-list').replaceChildren(...data[resource].map(processRow));
  }
  function expand(name) {
    resource = resource === name ? null : name;
    asking = null; byId('process-message').textContent = '';
    byId('process-panel').hidden = !resource;
    if (resource) { byId('process-title').textContent = '측정 중…'; byId('process-list').replaceChildren(); }
    for (const key of ['cpu', 'memory']) byId('system-' + key).setAttribute('aria-expanded', String(resource === key));
    void update();
  }
  function chatRow(chat) {
    const row = node('details', 'chat');
    row.open = opened.has(chat.pid);
    row.addEventListener('toggle', () => row.open ? opened.add(chat.pid) : opened.delete(chat.pid));
    const head = node('summary');
    const name = node('span', 'chat-name');
    name.append(node('b', '', chat.title),
      node('small', '', [chat.folder, states[chat.state], `프로세스 ${chat.processes}개`].filter(Boolean).join(' · ')));
    head.append(node('span', 'dot' + (chat.state === 'busy' ? ' on' : '')), name,
      node('span', 'num ram', size(chat.memory)), node('span', 'num cpu', load(chat.cpu)),
      node('span', 'num spent', spent(chat.cpu_seconds)));
    row.append(head);
    const list = node('div', 'chat-processes');
    for (const process of chat.top) {
      const line = node('div');
      line.append(node('span', '', process.name), node('span', 'num ram', size(process.memory)), node('span', 'num cpu', load(process.cpu)),
        quitButton(`chat:${process.target.pid}:${process.target.created}`, process.name, [process.target],
          process.target.pid === chat.pid ? `Claude 채팅 "${chat.title}"이 중단됩니다. 한 번 더 누르면 종료합니다.` : ''));
      list.append(line);
    }
    if (chat.processes > chat.top.length) list.append(node('div', 'more', `외 ${chat.processes - chat.top.length}개`));
    row.append(list);
    return row;
  }
  function render(data) {
    const {cpu, memory, temperature, chats} = data;
    show('cpu', Math.round(cpu.percent) + '%', cpu.percent, heat(cpu.percent),
      `코어 ${cpu.cores}개 전체 기준`, `${100 - Math.round(cpu.percent)}% 유휴`);
    show('memory', Math.round(memory.percent) + '%', memory.percent, heat(memory.percent),
      `${size(memory.used)} / ${size(memory.total)} 사용`, `스왑 ${size(memory.swap_used)}`);
    byId('system-temperature').hidden = temperature.chip === undefined;
    if (temperature.chip !== undefined) {
      const chip = temperature.chip;
      show('temperature', Math.round(chip) + '°C', chip,
        chip >= 95 ? 'var(--bad)' : chip >= 80 ? 'var(--warn)' : 'var(--ok)', '칩에서 가장 뜨거운 곳',
        [['SSD', temperature.ssd], ['배터리', temperature.battery]].filter(x => x[1] !== undefined)
          .map(x => `${x[0]} ${Math.round(x[1])}°C`).join(' · '));
    }
    const cpus = chats.map(chat => chat.cpu);
    byId('chat-total').textContent = chats.length ? `${chats.length}개 합계 · RAM ${size(chats.reduce((sum, chat) => sum + chat.memory, 0))} · CPU ${
      load(cpus.includes(null) ? null : cpus.reduce((sum, value) => sum + value, 0))}` : '';
    byId('chat-columns').hidden = !chats.length;
    byId('chat-list').replaceChildren(...(chats.length ? chats.map(chatRow) :
      [node('p', 'sub', 'Cursor에서 실행 중인 Claude 채팅이 없습니다.')]));
  }
  // Not paused while hidden: a Stage Manager thumbnail counts as hidden but is still being read.
  const active = () => document.body.dataset.tab === 'system';
  async function update() {
    clearTimeout(timer);
    if (running || !active()) return;
    running = true;
    let next = document.hidden ? 5000 : 2000;
    const state = byId('system-state');
    try {
      const response = await fetch('/api/system');
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const data = await response.json();
      if (data.available) {
        const list = resource ? await (await fetch('/api/processes')).json() : null;
        // Replacing a button between press and release would swallow the click.
        if (!held) { render(data); if (list) renderProcesses(list); }
        state.textContent = `${new Date().toLocaleTimeString([], {hour12: false})} 갱신`;
        byId('system-body').hidden = false;
      } else {
        state.textContent = '이 실행 방식에서는 시스템 정보를 읽을 수 없습니다. 설치된 앱에서 여세요.';
        next = 0;
      }
    } catch {
      state.textContent = '연결 끊김 · 마지막 값';
      next = 5000;
    } finally { running = false; }
    if (next) timer = setTimeout(update, next);
  }
  function select(tab) {
    document.body.dataset.tab = tab;
    for (const button of document.querySelectorAll('#tabs button')) {
      button.setAttribute('aria-selected', String(button.dataset.tab === tab));
    }
    void update();
  }
  for (const button of document.querySelectorAll('#tabs button')) {
    button.addEventListener('click', () => select(button.dataset.tab));
  }
  for (const name of ['cpu', 'memory']) {
    const card = byId('system-' + name);
    card.addEventListener('click', () => expand(name));
    card.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); expand(name); }
    });
  }
  byId('system-panel').addEventListener('pointerdown', () => { held = true; });
  for (const name of ['pointerup', 'pointercancel', 'blur']) window.addEventListener(name, () => setTimeout(() => { held = false; }, 0));
  document.addEventListener('visibilitychange', () => void update());
  window.addEventListener('focus', () => void update());
})();
