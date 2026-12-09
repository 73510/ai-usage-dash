(() => {
  const modal = document.createElement('dialog');
  modal.id = 'account-dialog';
  modal.setAttribute('aria-labelledby', 'account-title');
  modal.innerHTML = `
    <div class="account-heading"><h2 id="account-title">계정 관리</h2><button id="account-close" aria-label="계정 관리 닫기">닫기</button></div>
    <p class="account-intro">Claude와 Codex 계정을 추가하고 한곳에서 확인하세요.</p>
    <div class="account-tabs" role="tablist" aria-label="계정 관리">
      <button role="tab" data-tab="registered" aria-selected="true">등록된 계정</button>
      <button role="tab" data-tab="new" aria-selected="false">+ 새 계정 로그인</button>
      <button role="tab" data-tab="import" aria-selected="false">기존 계정 가져오기</button>
    </div>
    <div id="account-registered" role="tabpanel"><div class="account-list" id="registered-list"></div></div>
    <div id="account-new" role="tabpanel" hidden>
      <form id="account-form" class="account-form">
        <div class="fields"><label>서비스<select name="tool" aria-label="서비스"><option value="claude">Claude</option><option value="codex">Codex</option></select></label>
        <label>프로필 이름<input name="name" placeholder="예: work, personal" required maxlength="40" pattern="[A-Za-z0-9][A-Za-z0-9_\\-]{0,39}" autocomplete="off"></label></div>
        <label>표시 이름 (선택)<input name="label" placeholder="예: 개인 Claude, 팀 Codex" maxlength="80" autocomplete="off"></label>
        <div class="account-notice">로그인 링크를 복사해 원하는 계정으로 로그인된 브라우저 창의 주소창에 붙여넣으세요. 로그인 완료 후 자동으로 등록됩니다.</div>
        <button type="submit" class="primary" id="start-login">로그인 링크 만들기</button>
      </form>
    </div>
    <div id="account-import" role="tabpanel" hidden><p class="account-intro">이 PC에서 사용했던 계정입니다. 제거한 계정도 여기서 다시 추가할 수 있습니다.</p><div class="account-list" id="import-list"></div></div>
    <div id="login-progress" hidden>
      <p id="login-message" role="status"></p>
      <div id="login-url-controls" hidden>
        <div class="login-actions"><button id="copy-login-link" class="primary">로그인 링크 복사</button></div>
        <label class="login-url-label">브라우저 주소창에 붙여넣을 로그인 링크<input id="login-url" readonly spellcheck="false" aria-label="로그인 링크"></label>
        <p id="copy-login-status" role="status"></p>
        <div id="login-device" hidden>
          <label class="login-url-label">브라우저에 입력할 일회용 코드<input id="login-device-code" readonly aria-label="브라우저에 입력할 일회용 코드"></label>
          <button id="copy-device-code">일회용 코드 복사</button>
        </div>
      </div>
      <form id="login-code-form" class="account-form" hidden>
        <label>인증 코드 (브라우저에 표시된 경우)<input id="login-code" autocomplete="off" spellcheck="false" maxlength="4096" required placeholder="브라우저에서 받은 코드를 붙여넣으세요"></label>
        <button type="submit">인증 코드 제출</button>
      </form>
      <button id="cancel-login">로그인 취소</button>
    </div>
    <div id="account-status" role="status" aria-live="polite"></div>`;
  document.body.append(modal);
  const $ = id => document.getElementById(id);
  // Keep the browser link visible even when many accounts are registered.
  modal.insertBefore($('login-progress'), $('account-registered'));
  let pollTimer;
  let refreshing = false;
  let refreshAgain = false;
  let currentJob = null;
  let handledJob = null;
  const status = (message, error=false) => {
    $('account-status').textContent = message;
    $('account-status').className = error ? 'error' : '';
  };
  async function api(path, body) {
    const res = await fetch('/api/' + path, body === undefined ? {} : {
      method:'POST', headers:{'Content-Type':'application/json','X-AIUsage-Request':'1'}, body:JSON.stringify(body)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || '요청에 실패했습니다.');
    return data;
  }
  function tab(name) {
    for (const button of modal.querySelectorAll('[data-tab]')) {
      const active = button.dataset.tab === name;
      button.setAttribute('aria-selected', String(active));
      $('account-' + button.dataset.tab).hidden = !active;
    }
    status('');
  }
  for (const button of modal.querySelectorAll('[data-tab]')) button.onclick = () => tab(button.dataset.tab);
  function node(tag, text, className) {
    const item = document.createElement(tag);
    item.textContent = text;
    if (className) item.className = className;
    return item;
  }
  function action(text, fn) {
    const button = node('button', text);
    button.onclick = async () => {
      button.disabled = true;
      try { await fn(); } catch (err) { status(err.message, true); }
      finally { button.disabled = false; }
    };
    return button;
  }
  async function updateUsage() {
    if (refreshing) { refreshAgain = true; return; }
    refreshing = true;
    try { await api('refresh', {}); await load(); }
    catch (err) { status('계정은 저장되었습니다. 사용량 갱신: ' + err.message, true); }
    finally {
      refreshing = false;
      if (refreshAgain) { refreshAgain = false; void updateUsage(); }
    }
  }
  function editAccount(account, remove=false) {
    const dialog = document.createElement('dialog');
    dialog.className = 'account-edit';
    dialog.append(node('h3', remove ? '대시보드에서 계정 제거' : '표시 이름 변경'));
    dialog.append(node('p', account.label));
    const form = document.createElement('form');
    form.className = 'account-form';
    let input;
    if (remove) form.append(node('p', '대시보드 목록과 자동 라우팅에서 제거합니다. 로그인과 대화 기록은 보존되며, 기존 계정 가져오기에서 다시 추가할 수 있습니다.', 'account-notice'));
    else {
      const label = node('label', '표시 이름');
      input = document.createElement('input'); input.value = account.label;
      input.required = true; input.maxLength = 80; label.append(input); form.append(label);
    }
    const actions = node('div', '', 'account-actions');
    const cancel = node('button','취소'); cancel.type='button'; cancel.onclick=()=>dialog.close();
    const submit = node('button', remove ? '제거' : '저장', remove ? 'danger' : 'primary'); submit.type='submit';
    actions.append(cancel,submit); form.append(actions); dialog.append(form);
    form.onsubmit = async event => {
      event.preventDefault(); submit.disabled=true;
      try {
        await api('accounts/' + (remove ? 'remove' : 'rename'), {id:account.id, label:input?.value});
        dialog.close(); await lists(); await load(); status(remove ? '목록에서 제거했습니다. 로그인과 기록은 보존됩니다.' : '이름을 변경했습니다.');
      } catch(err) { dialog.close(); status(err.message,true); }
    };
    dialog.onclose = () => dialog.remove(); document.body.append(dialog); dialog.showModal();
    if(input) { input.focus(); input.select(); }
  }
  function row(account, importing) {
    const result = node('div', '', 'account-row');
    result.append(node('div', account.provider === 'anthropic' ? 'Cl' : 'Cx', 'provider'));
    const info = node('div','', 'account-row-info');
    info.append(node('strong',account.label), node('small', account.directory || account.kind)); result.append(info);
    const actions = node('div', '', 'account-row-actions');
    if (importing) actions.append(action('가져오기', async()=> {
      await api('accounts/import',{id:account.id}); await lists(); status('계정을 추가했습니다. 사용량을 조회하고 있습니다.'); void updateUsage();
    }));
    else {
      if (account.tool && account.kind === 'subscription') actions.append(action('다시 로그인',()=>relogin(account.id)));
      actions.append(action('이름 변경',()=>editAccount(account)));
      const remove = action('제거',()=>editAccount(account,true)); remove.className='danger'; actions.append(remove);
    }
    result.append(actions);
    return result;
  }
  async function lists() {
    const data = await api('accounts');
    for (const [id, accounts, importing] of [['registered-list',data.accounts,false],['import-list',data.available,true]]) {
      $(id).replaceChildren(...accounts.map(a=>row(a,importing)));
      if (!accounts.length) $(id).append(node('div',importing ? '가져올 계정이 없습니다.' : '등록된 계정이 없습니다. 새 계정으로 로그인하거나 기존 계정을 가져오세요.','account-empty'));
    }
  }
  async function pollLogin() {
    clearTimeout(pollTimer);
    try {
      const job = await api('login');
      if (currentJob?.id !== job.id) {
        $('login-code').value=''; $('copy-login-status').textContent='';
      }
      currentJob = job;
      const busy = ['waiting','saving'].includes(job.status);
      $('start-login').disabled=busy;
      $('login-progress').hidden=job.status === 'idle';
      $('login-message').textContent=job.message || '';
      $('cancel-login').hidden=!busy;
      $('login-url-controls').hidden=!job.url || !busy;
      $('login-code-form').hidden=job.tool !== 'claude' || job.status !== 'waiting' || !job.url;
      $('login-device').hidden=!busy || !job.device_code;
      if ($('login-device-code').value !== (busy && job.device_code || '')) $('login-device-code').value=busy && job.device_code || '';
      if ($('login-url').value !== (busy && job.url || '')) $('login-url').value=busy && job.url || '';
      if (!busy) $('login-code').value='';
      if(busy) pollTimer=setTimeout(pollLogin,1000);
      else if(job.status==='done' && handledJob !== job.id) {
        handledJob=job.id;
        await lists(); status(job.message + ' 사용량을 조회하고 있습니다.'); void updateUsage();
      }
    } catch(err) { status(err.message,true); $('start-login').disabled=false; }
  }
  $('account-form').onsubmit = async event => {
    event.preventDefault(); $('start-login').disabled=true; status('');
    const values = Object.fromEntries(new FormData(event.currentTarget));
    try { await api('login/start',values); await pollLogin(); }
    catch(err) { status(err.message,true); $('start-login').disabled=false; }
  };
  $('cancel-login').onclick = async () => {
    try { await api('login/cancel',{}); await pollLogin(); } catch(err) { status(err.message,true); }
  };
  async function relogin(id) {
    if (!modal.open) modal.showModal();
    tab('registered');
    await lists();
    try { await api('login/retry',{id}); }
    catch (err) { await pollLogin(); throw err; }
    await pollLogin();
  }
  $('cards').addEventListener('click', async event => {
    const button = event.target.closest('button[data-relogin]');
    if (!button) return;
    button.disabled=true;
    try { await relogin(button.dataset.relogin); }
    catch (err) { status(err.message,true); }
    finally { button.disabled=false; }
  });
  async function copyInput(id, success) {
    const input=$(id), value=input.value;
    if (!value) return;
    try {
      if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable');
      await navigator.clipboard.writeText(value);
      $('copy-login-status').textContent=success;
    } catch (_) {
      input.focus(); input.select();
      let copied=false;
      try { copied=document.execCommand('copy'); } catch (_) { /* Keep the text selected for manual copying. */ }
      $('copy-login-status').textContent=copied ? success : '선택된 내용을 직접 복사해 브라우저에 붙여넣으세요.';
    }
  }
  $('copy-login-link').onclick = () => copyInput('login-url','링크를 복사했습니다. 브라우저 주소창에 붙여넣으세요.');
  $('copy-device-code').onclick = () => copyInput('login-device-code','일회용 코드를 복사했습니다. 브라우저의 코드 입력란에 붙여넣으세요.');
  $('login-url').onclick = event => event.currentTarget.select();
  $('login-device-code').onclick = event => event.currentTarget.select();
  $('login-code-form').onsubmit = async event => {
    event.preventDefault();
    const button=event.currentTarget.querySelector('button'); button.disabled=true;
    try {
      await api('login/code',{id:currentJob.id,code:$('login-code').value});
      $('login-code').value=''; status('인증 코드를 전달했습니다. 로그인 완료를 확인하고 있습니다.');
    } catch (err) { status(err.message,true); }
    finally { button.disabled=false; }
  };
  $('manage-accounts').onclick = async () => {
    modal.showModal(); status('');
    try { await lists(); await pollLogin(); } catch(err) { status(err.message,true); }
  };
  $('account-close').onclick = () => modal.close();
  // Desktop startup shows cached data immediately, then fetches fresh quota once.
  if (new URLSearchParams(location.search).has('desktop')) setTimeout(()=>$('refresh').click(),700);
})();
