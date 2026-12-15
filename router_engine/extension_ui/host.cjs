"use strict";

// Runs in the extension host, never in the webview. Management credentials stay here.
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const os = require("node:os");
const configPath = path.join(__dirname, "edu-router-ui-config.json");
const views = new Map();
// The management API can take a few seconds while requests stream; one slow
// answer must not flash "offline". Keep the last good state for a grace period.
const REQUEST_TIMEOUT_MS = 5000;
const OFFLINE_AFTER_MS = 15000;
let timer;
let polling = false;
let lastGood = null;
let failingSince = 0;

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, "utf8"));
}

function time(value) {
  const parsed = typeof value === "number" ? value * 1000 : Date.parse(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function excludedModel(patterns, model) {
  return Boolean(model) && (patterns || []).some(pattern => {
    const regex = String(pattern).split("*").map(part => part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join(".*");
    return new RegExp("^" + regex + "$", "i").test(model);
  });
}

function publicState(policy, credentials, provider, now = Date.now(), model = null) {
  const rows = (policy?.accounts || []).filter(row => row.provider === provider && !row.duplicate_of);
  const runtime = new Map(credentials.map(row => [row.name, row]));
  const usable = rows.filter(row => {
    const actual = runtime.get(row.credential);
    return (row.state === "ready" || row.state === "unknown") && !row.disabled && actual &&
      !actual.disabled && !actual.requires_sign_in && !actual.quota_blocked && !actual.unavailable &&
      !excludedModel(row.excluded_models, model);
  }).sort((a, b) => (b.priority || 0) - (a.priority || 0));
  const next = usable[0];
  const completed = rows.map(row => ({row, actual: runtime.get(row.credential)}))
    .filter(item => time(item.actual?.last_inference_verified_at) > 0)
    .sort((a, b) => time(b.actual.last_inference_verified_at) - time(a.actual.last_inference_verified_at));
  const last = completed[0];
  const stale = !time(policy?.updated_at) || now - time(policy.updated_at) > 180000;
  const actualIsCurrent = last && next && usable.some(row => row.id === last.row.id) &&
    (last.row.id === next.id || time(last.actual.last_inference_verified_at) >= time(policy.updated_at));
  const selected = actualIsCurrent ? last.row : next;
  const common = (selected?.quota || []).filter(q => !String(q.window || "").includes(" · "));
  const percent = common.length ? Math.max(...common.map(q => Number(q.used_percent) || 0)) : null;
  // Explicit allowlist: do not pass credential objects, paths, emails, or tokens to the UI.
  return {
    type: "edu-router-account-state", provider,
    mode: stale ? "stale" : !next ? "waiting" : actualIsCurrent ? "actual" : "planned",
    label: selected ? String(selected.label || selected.id).slice(0, 80) : "",
    nextLabel: next ? String(next.label || next.id).slice(0, 80) : "",
    lastLabel: last ? String(last.row.label || last.row.id).slice(0, 80) : "",
    lastAt: last?.actual.last_inference_verified_at || null,
    resetAt: selected?.next_reset || null,
    usedPercent: percent,
    available: usable.length, total: rows.length,
    updatedAt: policy?.updated_at || null, model,
  };
}

function getCredentials(directory) {
  const settings = readJson(path.join(directory, "state.json"));
  const port = Number(settings.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) return Promise.reject(new Error("Invalid local port"));
  const secrets = readJson(path.join(directory, "secrets.json"));
  return new Promise((resolve, reject) => {
    const request = http.get({
      hostname: "127.0.0.1", port, path: "/v8/management/credentials",
      headers: {Authorization: "Bearer " + secrets.management_key}, timeout: REQUEST_TIMEOUT_MS,
    }, response => {
      if (response.statusCode !== 200) { response.resume(); reject(new Error("Router unavailable")); return; }
      let size = 0;
      const chunks = [];
      response.on("data", chunk => {
        size += chunk.length;
        if (size > 2 * 1024 * 1024) { response.destroy(); reject(new Error("Response too large")); return; }
        chunks.push(chunk);
      });
      response.on("end", () => {
        try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")).files || []); }
        catch { reject(new Error("Invalid router response")); }
      });
      response.on("error", reject);
    });
    request.on("timeout", () => request.destroy(new Error("Router timeout")));
    request.on("error", reject);
  });
}

function offlineOrLastGood(now = Date.now()) {
  if (!failingSince) failingSince = now;
  if (lastGood && now - failingSince < OFFLINE_AFTER_MS) return lastGood;
  return {type: "edu-router-account-state", mode: "offline", label: ""};
}

async function poll() {
  if (polling || views.size === 0) return;
  polling = true;
  let state;
  try {
    const config = readJson(configPath);
    const directory = config.dataDirectory || (process.platform === "win32"
      ? path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"), "EduRouter")
      : path.join(os.homedir(), ".config", "edu-router"));
    const policy = readJson(path.join(directory, "policy-status.json"));
    const credentials = await getCredentials(directory);
    state = publicState(policy, credentials, config.provider);
    if (config.provider === "codex") {
      state.modelStates = {astra: publicState(policy, credentials, config.provider, Date.now(), "gpt-6-astra")};
    }
    lastGood = state;
    failingSince = 0;
  } catch {
    // An error body may contain secrets. Only a fixed public status leaves the host.
    state = offlineOrLastGood();
  }
  try {
    for (const webview of views.keys()) {
      try { await webview.postMessage(state); } catch { views.delete(webview); }
    }
  } finally {
    polling = false;
  }
}

function attach(webview, owner) {
  if (!webview || views.has(webview)) return;
  views.set(webview, true);
  owner?.onDidDispose?.(() => {
    views.delete(webview);
    if (views.size === 0 && timer) { clearInterval(timer); timer = undefined; }
  });
  if (!timer) { timer = setInterval(poll, 2000); timer.unref?.(); }
  void poll();
}

function createPanel(window, ...args) {
  const panel = window.createWebviewPanel(...args);
  if (args[0] !== "claudePlanPreview") attach(panel.webview, panel);
  return panel;
}

function providerProxy(provider, resolveNames) {
  return new Proxy(provider, {
    get(target, property) {
      const original = Reflect.get(target, property, target);
      if (resolveNames.includes(property) && typeof original === "function") {
        return function (...args) {
          const owner = args.find(value => value?.webview);
          if (owner) attach(owner.webview, owner);
          return original.apply(target, args);
        };
      }
      return typeof original === "function" ? original.bind(target) : original;
    },
  });
}

function registerProvider(window, viewType, provider, options) {
  return window.registerWebviewViewProvider(viewType,
    providerProxy(provider, ["resolveWebviewView"]), options);
}

function registerCustomEditor(window, viewType, provider, options) {
  return window.registerCustomEditorProvider(viewType,
    providerProxy(provider, ["resolveCustomEditor", "resolveCustomTextEditor"]), options);
}

function resetForTest(good = null) { lastGood = good; failingSince = 0; }

module.exports = {createPanel, registerProvider, registerCustomEditor, publicState, providerProxy, excludedModel,
  offlineOrLastGood, OFFLINE_AFTER_MS, resetForTest};
