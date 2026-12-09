// Provider is substituted by the installer. No account credentials are included.
(() => {
  "use strict";
  const provider = "__EDU_ROUTER_PROVIDER__";
  if (window.__eduRouterBadgeInstalled) return;
  window.__eduRouterBadgeInstalled = true;
  const selector = provider === "claude"
    ? 'button[role="combobox"][class*="modelPill_"], button[title="Switch model"], button[title^="Switch model ("]'
    : 'button[data-codex-intelligence-trigger]';
  let state = {mode: "loading", label: ""};
  let scheduled = false;
  const badges = new Map();
  let wrappedParents = new Set();
  const style = document.createElement("style");
  const nonce = document.querySelector("style[nonce],script[nonce]")?.nonce;
  if (nonce) style.nonce = nonce;
  style.textContent = `
    .edu-router-account-badge {
      display:inline-flex; align-items:center; gap:6px; flex:0 0 auto;
      min-width:0; max-width:min(360px,65vw); min-height:28px; box-sizing:border-box;
      margin-inline-end:6px; padding:4px 8px; border-radius:6px;
      border:1px solid var(--vscode-widget-border,rgba(128,128,128,.22));
      background:var(--vscode-badge-background,rgba(128,128,128,.10));
      color:var(--vscode-descriptionForeground,inherit); font:inherit;
      font-size:13px; line-height:19px; vertical-align:middle; cursor:default;
    }
    .edu-router-account-badge::before {
      content:""; flex:none; width:5px; height:5px; border-radius:50%;
      background:var(--vscode-descriptionForeground,#888);
    }
    .edu-router-account-badge[data-mode="actual"]::before {background:var(--vscode-testing-iconPassed,#6a9);}
    .edu-router-account-badge[data-mode="planned"]::before {background:var(--vscode-charts-blue,#69b);}
    .edu-router-account-badge[data-mode="waiting"]::before {background:var(--vscode-editorWarning-foreground,#ca6);}
    .edu-router-account-label {min-width:0; white-space:normal; overflow-wrap:anywhere;}
    .edu-router-account-badge[data-layout="row"] {
      display:flex; width:100%; max-width:min(100%,calc(100vw - 32px)); margin:6px 0; flex-basis:100%;
    }
    .edu-router-account-wrap {flex-wrap:wrap !important;}
  `;
  (document.head || document.documentElement).appendChild(style);

  function when(value) {
    const date = new Date(value);
    return Number.isFinite(date.getTime())
      ? date.toLocaleString("ko-KR", {timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit"})
      : "확인 중";
  }

  function presentation(current) {
    const label = typeof current.label === "string" ? current.label.slice(0, 80) : "";
    const texts = {
      loading: "계정 확인 중", offline: "라우터 오프라인", stale: "계정 갱신 대기", waiting: "계정 대기",
      planned: `예정 · ${label}`, actual: `사용 · ${label}`,
    };
    let title = "edu router · 자동 계정 선택";
    if (current.mode === "offline") title += "\n로컬 라우터 연결을 확인하세요.";
    else if (current.mode === "stale") title += "\n사용량 조회 갱신이 지연되고 있습니다.";
    else {
      if (current.model) title += "\n선택 모델: Astra";
      if (current.mode === "actual") title += `\n최근 성공 요청: ${label}`;
      if (current.nextLabel) title += `\n다음 요청 예정: ${current.nextLabel}`;
      if (current.lastLabel) title += `\n최근 사용: ${current.lastLabel} (${when(current.lastAt)})`;
      if (current.resetAt) title += `\n다음 리셋: ${when(current.resetAt)}`;
      if (typeof current.usedPercent === "number") title += `\n공통 한도 사용률: ${current.usedPercent}%`;
      if (typeof current.available === "number") title += `\n사용 가능 계정: ${current.available}/${current.total}`;
      if (current.mode === "waiting") title += "\n사용할 수 있는 계정이 생기면 자동으로 다시 선택합니다.";
    }
    return {text: texts[current.mode] || texts.loading, title};
  }

  function render() {
    scheduled = false;
    const found = new Set(document.querySelectorAll(selector));
    const nextWrappedParents = new Set();
    for (const [button, badge] of badges) {
      if (!found.has(button) || !button.isConnected) { badge.remove(); badges.delete(button); }
    }
    for (const button of found) {
      const modelText = [button.textContent, button.getAttribute("aria-label"), button.title].join(" ");
      const current = provider === "codex" && /\bastra\b|아스트라/i.test(modelText) && state.modelStates?.astra
        ? state.modelStates.astra : state;
      const {text, title} = presentation(current);
      let badge = badges.get(button);
      if (!badge) {
        badge = document.createElement("span");
        badge.className = "edu-router-account-badge";
        badge.setAttribute("role", "status");
        badge.setAttribute("aria-live", "polite");
        const label = document.createElement("span");
        label.className = "edu-router-account-label";
        badge.appendChild(label);
        badges.set(button, badge);
      }
      const footer = button.closest('[data-composer-utility-bar-scroll-area],footer,[class*="inputFooter_"]') || button.parentElement;
      const width = Math.min(window.innerWidth, footer.parentElement?.getBoundingClientRect().width || window.innerWidth);
      const ownRow = width < 500;
      const anchor = ownRow ? footer : button;
      if (ownRow && anchor.parentElement) {
        const layout = getComputedStyle(anchor.parentElement);
        if (layout.display.includes("flex") && layout.flexDirection.startsWith("row")) {
          anchor.parentElement.classList.add("edu-router-account-wrap");
          nextWrappedParents.add(anchor.parentElement);
        }
      }
      if (badge.parentElement !== anchor.parentElement || badge.nextElementSibling !== anchor)
        anchor.insertAdjacentElement("beforebegin", badge);
      const label = badge.firstElementChild;
      if (label.textContent !== text) label.textContent = text;
      badge.dataset.mode = current.mode;
      badge.dataset.layout = ownRow ? "row" : "inline";
      badge.title = title;
      badge.setAttribute("aria-label", title.replaceAll("\n", ". "));
    }
    for (const parent of wrappedParents) {
      if (!nextWrappedParents.has(parent)) parent.classList.remove("edu-router-account-wrap");
    }
    wrappedParents = nextWrappedParents;
  }

  function schedule() {
    if (!scheduled) { scheduled = true; setTimeout(render, 100); }
  }
  // Capture only our own envelope so the extension's normal message protocol is untouched.
  window.addEventListener("message", event => {
    if (event.data?.type !== "edu-router-account-state") return;
    if (event.data.provider && event.data.provider !== provider) return;
    event.stopImmediatePropagation();
    state = event.data;
    schedule();
  }, true);
  window.addEventListener("resize", schedule);
  new MutationObserver(schedule).observe(document.documentElement, {childList: true, characterData: true, subtree: true});
  schedule();
})();
