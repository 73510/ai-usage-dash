(() => {
  'use strict';
  const style = document.createElement('style');
  style.textContent = `
  #router-panel .rt-head { display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; }
  #router-panel .rt-head h2 { margin:0; }
  #router-panel .rt-summary { margin:6px 0 0; color:var(--muted); font-size:13px; }
  #router-panel .rt-clients { display:flex; gap:8px; flex-wrap:wrap; margin-top:10px; }
  #router-panel .rt-client { display:inline-flex; align-items:center; gap:8px; padding:5px 11px; font-size:13px;
    border-radius:999px; max-width:100%; }
  #router-panel .rt-client .act { color:var(--dim); font-size:12px; }
  #router-panel .rt-client.live { border-color:rgba(74,222,128,.35); }
  #router-panel .rt-client.live .act { color:var(--muted); }
  #router-panel .dot { width:7px; height:7px; border-radius:50%; background:var(--dim); flex:none; }
  #router-panel .dot.ok { background:var(--ok); } #router-panel .dot.wait { background:var(--warn); }
  #router-panel .dot.bad { background:var(--bad); }
  #router-panel .rt-cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr)); gap:12px; margin-top:12px; }
  #router-panel .rt-card { background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:12px 14px;
    border-top:3px solid var(--line); min-width:0; }
  #router-panel .rt-card.claude { border-top-color:var(--anthropic); }
  #router-panel .rt-card.codex { border-top-color:var(--openai); }
  #router-panel .rt-card-head { display:flex; justify-content:space-between; align-items:baseline; gap:4px 12px; flex-wrap:wrap; }
  #router-panel .rt-card-head strong { font-size:14px; overflow-wrap:anywhere; min-width:0; }
  #router-panel .rt-card-head small, #router-panel .rt-note { color:var(--dim); font-size:11px; }
  #router-panel .rt-rows { margin-top:8px; }
  #router-panel .rt-row { display:grid; grid-template-columns:18px minmax(0,1fr) auto auto; align-items:center; gap:4px 12px;
    padding:7px 0; border-top:1px solid var(--line); }
  #router-panel .rt-row:first-child { border-top:0; }
  #router-panel .rt-row.off .rt-name, #router-panel .rt-row.off .rt-pos { opacity:.5; }
  #router-panel .rt-pos { color:var(--dim); font-size:12px; text-align:center; }
  #router-panel .rt-name { min-width:0; }
  #router-panel .rt-name b { font-weight:500; overflow-wrap:anywhere; }
  #router-panel .rt-sub { display:flex; align-items:center; gap:6px; color:var(--dim); font-size:11px; margin-top:1px; }
  #router-panel .rt-seg { display:inline-flex; border:1px solid var(--line); border-radius:8px; overflow:hidden; }
  #router-panel .rt-seg button { border:0; border-radius:0; padding:4px 10px; font-size:12px; background:transparent; color:var(--muted); }
  #router-panel .rt-seg button + button { border-left:1px solid var(--line); }
  #router-panel .rt-seg button:hover:not([aria-pressed="true"]) { background:var(--panel-2); color:var(--text); }
  #router-panel .rt-seg button[aria-pressed="true"] { background:var(--panel-2); color:var(--text); font-weight:600; cursor:default; }
  #router-panel .rt-seg button.priority[aria-pressed="true"] { background:var(--accent); color:#0c1020; }
  #router-panel .rt-seg button.protected[aria-pressed="true"] { background:var(--warn); color:#1f1606; }
  #router-panel .rt-switch { width:34px; height:20px; padding:0; border-radius:999px; position:relative; flex:none;
    background:var(--panel-2); border:1px solid var(--line-2); }
  #router-panel .rt-switch::after { content:''; position:absolute; top:2px; left:2px; width:14px; height:14px; border-radius:50%;
    background:var(--dim); transition:transform .15s ease, background .15s ease; }
  #router-panel .rt-switch[aria-pressed="true"] { background:rgba(74,222,128,.18); border-color:rgba(74,222,128,.45); }
  #router-panel .rt-switch[aria-pressed="true"]::after { transform:translateX(14px); background:var(--ok); }
  #router-panel .rt-switch:hover:not(:disabled) { border-color:var(--muted); }
  #router-panel .rt-switch-slot { width:34px; }
  #router-panel .rt-limits { grid-column:2 / -1; display:flex; align-items:center; gap:6px 14px; flex-wrap:wrap;
    font-size:12px; color:var(--muted); padding:2px 0 1px; }
  #router-panel .rt-limits label { display:inline-flex; align-items:center; gap:5px; }
  #router-panel .rt-limits input { width:54px; padding:2px 6px; font:inherit; font-size:12px; color:var(--text);
    background:var(--panel-2); border:1px solid var(--line); border-radius:6px; text-align:right; }
  #router-panel .rt-limits input:focus { outline:none; border-color:var(--accent); }
  #router-panel .rt-limits .now { color:var(--dim); }
  #router-panel .rt-limits .hit { color:var(--warn); }
  #router-panel .rt-message { margin:8px 0 0; font-size:12px; color:var(--muted); min-height:1em; }
  @media (max-width: 520px) {
    #router-panel .rt-row { grid-template-columns:18px minmax(0,1fr) auto; grid-template-areas:'pos name switch' '. seg seg' '. limits limits'; }
    #router-panel .rt-limits { grid-area:limits; }
    #router-panel .rt-pos { grid-area:pos; } #router-panel .rt-name { grid-area:name; }
    #router-panel .rt-seg { grid-area:seg; justify-self:start; } #router-panel .rt-switch, #router-panel .rt-switch-slot { grid-area:switch; }
  }`;
  document.head.append(style);

  const section = document.createElement('section');
  section.id = 'router-panel';
  section.innerHTML = '<div class="rt-head"><h2>자동 계정 전환</h2><span id="router-collection" class="hint sub"></span></div>' +
    '<p id="router-summary" class="rt-summary">엔진 연결 중…</p>' +
    '<div id="router-clients" class="rt-clients"></div>' +
    '<p id="router-voice" class="rt-summary" hidden></p>' +
    '<div id="router-accounts" class="rt-cards"></div>' +
    '<p id="router-message" class="rt-message" role="status"></p>';
  document.querySelector('header').after(section);

  const names = {codex:'Codex · VS Code/Cursor', 'claude-cursor':'Claude · Cursor', 'claude-vscode':'Claude · VS Code'};
  const roleNames = {priority:'우선', null:'일반', protected:'보호'};
  const roleHelp = {priority:'우선 소모: 쓸 수 있는 동안 항상 먼저 사용', null:'일반: 7일 한도가 많이 남은 순서로 사용',
                    protected:'보호: 다른 계정을 모두 쓸 수 없을 때만 사용'};
  const windowNames = {'5h':'5시간', '7d':'7일'};
  let busy = false;
  let lastObservation = 0;
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  async function act(path, body, done) {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch('/api/' + path, {method:'POST', headers:{'Content-Type':'application/json','X-AIUsage-Request':'1'},body:JSON.stringify(body)});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '설정을 적용하지 못했습니다.');
      document.getElementById('router-message').textContent = done || '설정을 적용했습니다. 연결을 바꾼 IDE에서 Developer: Reload Window를 실행하세요.';
    } catch (error) { document.getElementById('router-message').textContent = error.message; }
    finally { busy = false; await update(); }
  }
  const clock = value => value ? new Date(value * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}) : '대기';
  const resetClock = value => {
    const date = value ? new Date(value) : null;
    if (!date || isNaN(date)) return '';
    const sameDay = date.toDateString() === new Date().toDateString();
    return '리셋 ' + (sameDay ? '' : `${date.getMonth() + 1}/${date.getDate()} `) +
      date.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
  };
  function stateOf(account) {
    if (account.state === 'exhausted') return ['bad', '한도 소진'];
    if (account.state === 'auth_required') return ['bad', '재로그인 필요'];
    if (account.state === 'held') return ['wait', `상한 도달 · ${windowNames[account.held_window] || ''} ${account.limits?.[account.held_window] ?? ''}%`];
    if (account.disabled) return ['', '라우팅 중지'];
    if (account.state === 'unknown') return ['wait', '사용량 확인 대기'];
    return ['ok', '사용 가능'];
  }
  function clientChip(client, active) {
    const chip = el('button', 'rt-client' + (active ? ' live' : ''));
    chip.setAttribute('aria-label', `${names[client]} ${active ? '연결 해제' : '연결'}`);
    chip.title = active ? '라우터 연결을 해제하고 원래 설정으로 되돌립니다' : '이 확장을 자동 전환 라우터에 연결합니다';
    chip.append(el('span', 'dot' + (active ? ' ok' : '')), el('span', '', names[client]), el('span', 'act', active ? '연결됨 · 해제' : '연결'));
    chip.onclick = () => act('router/' + (active ? 'restore' : 'connect'), {client});
    return chip;
  }
  function showVoice(voice) {
    const line = document.getElementById('router-voice');
    const rows = Object.entries(voice || {});
    line.hidden = !rows.length;
    const missing = rows.filter(([, signedIn]) => !signedIn).map(([client]) => names[client]);
    line.textContent = missing.length
      ? `음성 인식 꺼짐 (${missing.join(', ')}) · 터미널에서 claude auth login으로 로그인하면 1분 안에 연결 방식이 바뀝니다. 그다음 IDE에서 Developer: Reload Window를 실행하세요.`
      : '음성 인식 사용 가능 · 마이크 버튼이 안 보이면 IDE에서 Developer: Reload Window를 실행하세요.';
  }
  function limitEditor(account) {
    const box = el('div', 'rt-limits');
    box.append(el('span', '', '사용 상한'));
    const usage = account.usage || {};
    const limits = account.limits || {};
    // Accounts without a 5-hour window (some plans) only get the weekly cap.
    const windows = ['5h', '7d'].filter(w => w in usage || w in limits);
    const inputs = {};
    for (const w of windows) {
      const label = el('label');
      const input = el('input');
      input.type = 'number'; input.min = '1'; input.max = '100'; input.step = '1'; input.placeholder = '없음';
      input.value = limits[w] ?? '';
      input.setAttribute('aria-label', `${account.label} ${windowNames[w]} 상한 (%)`);
      inputs[w] = input;
      const now = usage[w];
      const hit = limits[w] !== undefined && now !== undefined && now >= limits[w];
      label.append(el('span', '', `${windowNames[w]} ≤`), input, el('span', '', '%'),
                   el('span', hit ? 'hit' : 'now', now === undefined ? '' : `(현재 ${Math.round(now)}%)`));
      box.append(label);
      input.addEventListener('change', () => {
        const payload = {};
        for (const [key, field] of Object.entries(inputs)) payload[key] = field.value === '' ? null : Number(field.value);
        void act('router/limits', {id: account.id, limits: payload},
          '사용 상한을 저장했습니다. 상한에 닿으면 사용량이 내려갈 때까지 이 계정을 쓰지 않습니다.');
      });
    }
    if (!windows.length) box.append(el('span', 'now', '사용량을 아직 모릅니다'));
    return box;
  }
  function accountRow(provider, account, position) {
    const [tone, label] = stateOf(account);
    const usable = position > 0;
    const row = el('div', 'rt-row' + (usable ? '' : ' off'));
    row.append(el('span', 'rt-pos num', usable ? String(position) : '–'));
    const name = el('div', 'rt-name');
    const sub = el('div', 'rt-sub');
    sub.append(el('span', 'dot ' + tone), el('span', '', label));
    const reset = resetClock(account.next_reset);
    if (reset) sub.append(el('span', '', '· ' + reset));
    name.append(el('b', '', account.label), sub);
    row.append(name);
    const seg = el('div', 'rt-seg');
    seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', `${account.label} 역할`);
    const current = account.role || null;
    for (const role of ['priority', null, 'protected']) {
      const pressed = current === role;
      const button = el('button', role || 'normal', roleNames[role]);
      button.setAttribute('aria-pressed', String(pressed));
      button.title = roleHelp[role];
      if (!pressed) button.onclick = () => act('router/role',
        {id: account.id, role},
        '계정 역할을 바꿨습니다. 모든 채팅의 다음 요청부터 적용됩니다.');
      seg.append(button);
    }
    row.append(seg);
    if (['exhausted', 'auth_required', 'held'].includes(account.state)) {
      row.append(el('span', 'rt-switch-slot'));
    } else {
      const on = !account.disabled;
      const toggle = el('button', 'rt-switch');
      toggle.setAttribute('aria-pressed', String(on));
      toggle.setAttribute('aria-label', on ? '사용 중지' : '사용 재개');
      toggle.title = on ? '라우팅에 사용 중 · 눌러서 중지' : '라우팅 중지됨 · 눌러서 재개';
      toggle.onclick = () => act('accounts/routing', {id: account.id, enabled: !on});
      row.append(toggle);
    }
    if (account.role) row.append(limitEditor(account));
    return row;
  }
  async function update() {
    if (busy) return;
    // A 5-second refresh must not wipe a cap the user is typing.
    if (document.activeElement?.tagName === 'INPUT' && section.contains(document.activeElement)) return;
    try {
      const response = await fetch('/api/router'); const data = await response.json();
      const info = data.collection || {};
      if (info.last_refresh_at && info.last_refresh_at !== lastObservation) {
        lastObservation = info.last_refresh_at;
        if (typeof load === 'function') void load().catch(() => {});
      }
      document.getElementById('router-collection').textContent = `사용량 조회 30분 간격 · 마지막 ${clock(info.last_refresh_at)} · 다음 ${clock(info.next_refresh_at)}`;
      if (data.standalone) { document.getElementById('router-summary').textContent = '대시보드 모드 · 통합 앱에서 자동 전환을 연결할 수 있습니다.'; return; }
      document.getElementById('router-summary').textContent = data.error ||
        ((data.clients || []).length ? '자동 전환 연결됨 · 우선 → 7일 한도 많이 남은 순 → 보호 순서로 사용 · 창을 닫아도 계속 실행됩니다.' : '사용량을 확인할 계정을 추가한 뒤 사용할 확장을 연결하세요.');
      const clients = document.getElementById('router-clients'); clients.replaceChildren();
      for (const client of new Set([...(data.available_clients || []), ...(data.clients || [])])) {
        clients.append(clientChip(client, (data.clients || []).includes(client)));
      }
      showVoice(data.voice);
      const accounts = document.getElementById('router-accounts'); accounts.replaceChildren();
      for (const provider of ['claude','codex']) {
        const rows = (data.accounts || []).filter(a => a.provider === provider);
        if (!rows.length) continue;
        const isUsable = a => !a.disabled && ['ready','unknown'].includes(a.state);
        const eligible = rows.filter(isUsable).sort((a,b)=>(b.priority || 0)-(a.priority || 0));
        const card = el('div', 'rt-card ' + provider);
        const head = el('div', 'rt-card-head');
        head.append(el('strong', '', `${provider === 'claude' ? 'Claude' : 'Codex'} 다음 계정: ${eligible[0]?.label || '사용 가능 계정 없음'}`),
                    el('small', '', '역할은 모든 채팅에 적용'));
        card.append(head);
        const list = el('div', 'rt-rows');
        eligible.forEach((account, index) => list.append(accountRow(provider, account, index + 1)));
        rows.filter(a => !isUsable(a)).forEach(account => list.append(accountRow(provider, account, 0)));
        card.append(list);
        if (provider === 'codex') card.append(el('div', 'rt-note', 'Astra는 Edu 계정을 제외하고 사용 가능한 계정으로 전달합니다.'));
        accounts.append(card);
      }
      if (data.badge_warning) document.getElementById('router-message').textContent = data.badge_warning;
    } catch { document.getElementById('router-summary').textContent = '백그라운드 엔진에 연결할 수 없습니다.'; }
  }
  void update(); setInterval(update, 5000);
})();
