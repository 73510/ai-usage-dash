(() => {
  'use strict';
  const section = document.createElement('section');
  section.id = 'router-panel';
  section.innerHTML = '<h2>자동 계정 전환</h2><p id="router-summary" class="hint">엔진 연결 중…</p>' +
    '<p id="router-collection" class="hint"></p><div id="router-clients" style="display:flex;gap:8px;flex-wrap:wrap"></div>' +
    '<div id="router-accounts" style="display:grid;gap:8px;margin-top:12px"></div>' +
    '<p id="router-message" class="hint" role="status"></p>';
  document.querySelector('header').after(section);
  const names = {codex:'Codex · VS Code/Cursor', 'claude-cursor':'Claude · Cursor', 'claude-vscode':'Claude · VS Code'};
  let busy = false;
  let lastObservation = 0;
  async function act(path, body) {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch('/api/' + path, {method:'POST', headers:{'Content-Type':'application/json','X-AIUsage-Request':'1'},body:JSON.stringify(body)});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '설정을 적용하지 못했습니다.');
      document.getElementById('router-message').textContent = '설정을 적용했습니다. 연결을 바꾼 IDE에서 Developer: Reload Window를 실행하세요.';
    } catch (error) { document.getElementById('router-message').textContent = error.message; }
    finally { busy = false; await update(); }
  }
  function button(label, fn) {
    const element = document.createElement('button'); element.textContent = label; element.onclick = fn; return element;
  }
  const clock = value => value ? new Date(value * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}) : '대기';
  async function update() {
    if (busy) return;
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
        ((data.clients || []).length ? '자동 전환 연결됨 · 사용 가능한 계정 중 리셋이 가장 빠른 계정 우선 · 창을 닫아도 계속 실행됩니다.' : '사용량을 확인할 계정을 추가한 뒤 사용할 확장을 연결하세요.');
      const clients = document.getElementById('router-clients'); clients.replaceChildren();
      for (const client of new Set([...(data.available_clients || []), ...(data.clients || [])])) {
        const active = (data.clients || []).includes(client);
        clients.append(button(`${names[client]} ${active ? '연결 해제' : '연결'}`, () => act('router/' + (active ? 'restore' : 'connect'), {client})));
      }
      const accounts = document.getElementById('router-accounts'); accounts.replaceChildren();
      for (const provider of ['claude','codex']) {
        const rows = (data.accounts || []).filter(a => a.provider === provider);
        const eligible = rows.filter(a => !a.disabled && ['ready','unknown'].includes(a.state)).sort((a,b)=>(b.priority || 0)-(a.priority || 0));
        if (!rows.length) continue;
        const line = document.createElement('div');
        line.style.cssText='display:flex;align-items:center;gap:8px;flex-wrap:wrap';
        const title = document.createElement('strong'); title.style.cssText='overflow-wrap:anywhere;min-width:0;max-width:100%'; title.textContent = `${provider === 'claude' ? 'Claude' : 'Codex'} 다음 계정: ${eligible[0]?.label || '사용 가능 계정 없음'}`;
        line.append(title); accounts.append(line);
        for (const account of rows) {
          const item = document.createElement('div'); item.style.cssText='display:flex;gap:8px;align-items:center;flex-wrap:wrap';
          const label = document.createElement('span'); label.textContent = account.label;
          label.style.cssText='overflow-wrap:anywhere;min-width:0;max-width:100%';
          const unavailable = ['exhausted','auth_required'].includes(account.state);
          const status = document.createElement('span'); status.className='hint';
          status.textContent = account.state === 'exhausted' ? '한도 소진' : account.state === 'auth_required' ? '재로그인 필요' :
            account.disabled ? '라우팅 중지' : account.state === 'unknown' ? '사용량 확인 대기' : '사용 가능';
          item.append(label, status);
          if (!unavailable) item.append(button(account.disabled ? '사용 재개' : '사용 중지', () => act('accounts/routing',{id:account.id,enabled:!!account.disabled})));
          accounts.append(item);
        }
        if (provider === 'codex') { const note=document.createElement('small'); note.className='hint'; note.textContent='Astra는 Edu 계정을 제외하고 사용 가능한 계정으로 전달합니다.'; accounts.append(note); }
      }
      if (data.badge_warning) document.getElementById('router-message').textContent = data.badge_warning;
    } catch { document.getElementById('router-summary').textContent = '백그라운드 엔진에 연결할 수 없습니다.'; }
  }
  void update(); setInterval(update, 5000);
})();
