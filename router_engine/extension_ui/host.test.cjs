"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {publicState, providerProxy, offlineOrLastGood, OFFLINE_AFTER_MS, resetForTest} = require("./host.cjs");

const now = Date.parse("2026-11-04T00:00:00Z");
const updated = new Date(now - 10000).toISOString();
function policy() {
  return {updated_at: updated, accounts: [
    {id: "a", label: "Account A", provider: "claude", state: "ready", credential: "a.json", priority: 10000,
      quota: [{window: "5h", used_percent: 25}], next_reset: "2026-11-04T01:00:00Z"},
    {id: "b", label: "Account B", provider: "claude", state: "ready", credential: "b.json", priority: 9999},
    {id: "x", label: "Other service", provider: "codex", state: "ready", credential: "x.json", priority: 10001},
  ]};
}
function credentials() {
  return [{name: "a.json", access_token: "MUST_NOT_LEAK", refresh_token: "PRIVATE", email: "private@example.com"},
          {name: "b.json"}, {name: "x.json"}];
}

test("planned account uses priority and strips all private fields", () => {
  const state = publicState(policy(), credentials(), "claude", now);
  assert.equal(state.label, "Account A");
  assert.equal(state.mode, "planned");
  assert.equal(state.available, 2);
  assert.equal(state.total, 2);
  assert.equal(state.usedPercent, 25);
  assert.doesNotMatch(JSON.stringify(state), /MUST_NOT_LEAK|PRIVATE|private@example|a\.json/);
});

test("a successful failover displays the account that actually answered", () => {
  const auths = credentials();
  auths[1].last_inference_verified_at = new Date(now - 1000).toISOString();
  const state = publicState(policy(), auths, "claude", now);
  assert.equal(state.mode, "actual");
  assert.equal(state.label, "Account B");
  assert.equal(state.nextLabel, "Account A");
});

test("a newer policy does not mislabel an old completed request as the next account", () => {
  const auths = credentials();
  auths[1].last_inference_verified_at = new Date(now - 60000).toISOString();
  const state = publicState(policy(), auths, "claude", now);
  assert.equal(state.mode, "planned");
  assert.equal(state.label, "Account A");
  assert.equal(state.lastLabel, "Account B");
});

test("runtime cooldown, sign-in requirements and exhausted accounts are skipped", () => {
  const auths = credentials();
  auths[0].last_inference_verified_at = new Date(now - 1000).toISOString();
  auths[0].quota_blocked = true;
  let state = publicState(policy(), auths, "claude", now);
  assert.equal(state.label, "Account B");
  assert.equal(state.mode, "planned");
  auths[1].requires_sign_in = true;
  state = publicState(policy(), auths, "claude", now);
  assert.equal(state.mode, "waiting");
  assert.equal(state.available, 0);
});

test("stale policy is explicitly marked", () => {
  const p = policy();
  p.updated_at = new Date(now - 181000).toISOString();
  assert.equal(publicState(p, credentials(), "claude", now).mode, "stale");
});

test("Astra skips the restricted Edu account while Sol keeps normal reset priority", () => {
  const p = {updated_at: updated, accounts: [
    {id:"edu",label:"Edu",provider:"codex",state:"ready",credential:"edu.json",priority:10000,excluded_models:["gpt-6-astra*"]},
    {id:"pro",label:"Pro",provider:"codex",state:"ready",credential:"pro.json",priority:9999,excluded_models:[]},
  ]};
  const auths = [{name:"edu.json"}, {name:"pro.json"}];
  assert.equal(publicState(p, auths, "codex", now, "gpt-6-astra").label, "Pro");
  assert.equal(publicState(p, auths, "codex", now, "gpt-6-astra-ultrafast").label, "Pro");
  assert.equal(publicState(p, auths, "codex", now, "gpt-6.1-sol").label, "Edu");
  auths[1].disabled = true;
  assert.equal(publicState(p, auths, "codex", now, "gpt-6-astra").mode, "waiting");
});

test("view wrapper preserves the original provider receiver and return value", () => {
  class Provider {
    #value = 42;
    resolveWebviewView(view) { assert.equal(view.webview.marker, true); return this.#value; }
    other() { return this.#value; }
  }
  let dispose;
  const wrapped = providerProxy(new Provider(), ["resolveWebviewView"]);
  assert.equal(wrapped.other(), 42);
  assert.equal(wrapped.resolveWebviewView({webview: {marker: true, async postMessage() {}},
    onDidDispose(fn) { dispose = fn; }}), 42);
  dispose();
});

test("a brief router hiccup keeps the last good badge instead of flashing offline", () => {
  const good = {type: "edu-router-account-state", mode: "actual", label: "A"};
  resetForTest(good);
  assert.equal(offlineOrLastGood(1000), good);
  assert.equal(offlineOrLastGood(1000 + OFFLINE_AFTER_MS - 1), good);
  assert.equal(offlineOrLastGood(1000 + OFFLINE_AFTER_MS).mode, "offline");
  resetForTest();
  assert.equal(offlineOrLastGood(5000).mode, "offline");
});
