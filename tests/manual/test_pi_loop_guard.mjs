/**
 * Unit tests for ~/.pi/agent/extensions/loop-guard.js and Pi models.json 27B schema/payloads.
 * Run with: ~/.local/share/pi-node/current/bin/node tests/manual/test_pi_loop_guard.mjs
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const extPath = path.join(os.homedir(), ".pi/agent/extensions/loop-guard.js");
const register = require(extPath);
const createGuard = register._createGuard;

const CWD = "/tmp/fake-repo";
const ctx = { cwd: CWD };

// 1. No-op write identical to existing disk content is blocked immediately.
{
  const disk = new Map([[`${CWD}/api.h`, "struct a { int x; };\n"]]);
  const g = createGuard({ readDisk: (p) => disk.get(p) ?? null });
  const r = g.onToolCall({ toolCallId: "1", toolName: "write", input: { path: "api.h", content: "struct a { int x; };\n" } }, ctx);
  assert.equal(r?.block, true);
  assert.match(r.reason, /完全一致/);
}

// 2. A -> B -> A oscillation without build/test (reproduces req-v5-apply-T001b A#72..A#77).
{
  const disk = new Map([[`${CWD}/api.h`, "version A"]]);
  const g = createGuard({ readDisk: (p) => disk.get(p) ?? null });
  // Write B succeeds
  assert.equal(g.onToolCall({ toolCallId: "1", toolName: "write", input: { path: "api.h", content: "version B" } }, ctx), undefined);
  disk.set(`${CWD}/api.h`, "version B");
  g.onToolResult({ toolCallId: "1", toolName: "write", isError: false, content: [{ type: "text", text: "ok" }] }, ctx);
  // Flip back to A without build -> blocked!
  const r = g.onToolCall({ toolCallId: "2", toolName: "write", input: { path: "api.h", content: "version A" } }, ctx);
  assert.equal(r?.block, true);
  assert.match(r.reason, /A→B→A/);
  // After running a real build, reverting to A IS permitted (no false positive).
  assert.equal(g.onToolCall({ toolCallId: "3", toolName: "bash", input: { command: "cmake --build build && ctest" } }, ctx), undefined);
  assert.equal(g.onToolCall({ toolCallId: "4", toolName: "write", input: { path: "api.h", content: "version A" } }, ctx), undefined);
}

// 3. 3rd full-file overwrite without build/test is blocked, even with new content each time.
{
  const disk = new Map();
  const g = createGuard({ readDisk: (p) => disk.get(p) ?? null });
  for (let i = 1; i <= 2; i++) {
    assert.equal(g.onToolCall({ toolCallId: `w${i}`, toolName: "write", input: { path: "f.c", content: `v${i}` } }, ctx), undefined);
    disk.set(`${CWD}/f.c`, `v${i}`);
    g.onToolResult({ toolCallId: `w${i}`, toolName: "write", isError: false, content: [] }, ctx);
  }
  const r = g.onToolCall({ toolCallId: "w3", toolName: "write", input: { path: "f.c", content: "v3" } }, ctx);
  assert.equal(r?.block, true);
  assert.match(r.reason, /整文件重写 2 次/);
}

// 4. Consecutive edit mismatches block on 3rd try until `read` is called (reproduces A#27..A#34).
{
  const g = createGuard({ readDisk: () => "int main(){}" });
  for (let i = 1; i <= 2; i++) {
    assert.equal(g.onToolCall({ toolCallId: `e${i}`, toolName: "edit", input: { path: "t.c" } }, ctx), undefined);
    g.onToolResult({ toolCallId: `e${i}`, toolName: "edit", isError: true, content: [{ type: "text", text: "Could not find edits[0] in t.c" }] }, ctx);
  }
  const blocked = g.onToolCall({ toolCallId: "e3", toolName: "edit", input: { path: "t.c" } }, ctx);
  assert.equal(blocked?.block, true);
  assert.match(blocked.reason, /先调用 read/);
  // Reading t.c clears the block.
  assert.equal(g.onToolCall({ toolCallId: "r1", toolName: "read", input: { path: "t.c" } }, ctx), undefined);
  assert.equal(g.onToolCall({ toolCallId: "e4", toolName: "edit", input: { path: "t.c" } }, ctx), undefined);
}

// 5. Earlier-extension blocks (amber-sdd blocking error_codes.h via write + bash cat >) trigger abort on 4th failure.
{
  const g = createGuard({ readDisk: () => null });
  let aborted = false;
  let notified = "";
  const mockCtx = {
    cwd: CWD,
    abort: () => { aborted = true; },
    ui: { notify: (msg) => { notified = msg; } },
  };
  const calls = [
    { id: "c1", name: "write", arguments: { path: "include/error_codes.h", content: "a" } },
    { id: "c2", name: "write", arguments: { path: "include/error_codes.h", content: "b" } },
    { id: "c3", name: "bash", arguments: { command: "cat > include/error_codes.h << 'EOF'\nc\nEOF" } },
    { id: "c4", name: "bash", arguments: { command: "cat > include/error_codes.h << 'EOF'\nd\nEOF" } },
  ];
  for (const tc of calls) {
    // Simulate amber-sdd blocking before our onToolCall runs: only message_end fires.
    g.onMessageEnd({ message: { role: "assistant", content: [{ type: "toolCall", ...tc }] } }, mockCtx);
    g.onMessageEnd({ message: { role: "toolResult", toolCallId: tc.id, toolName: tc.name, isError: true, content: [{ type: "text", text: "T-010 依赖的 T-006 尚未勾选" }] } }, mockCtx);
  }
  assert.equal(aborted, false);
  g.onTurnEnd({}, mockCtx);
  assert.equal(aborted, true);
  assert.match(notified, /已中止本轮重试循环/);
}

// 6. Validate updated ~/.pi/agent/models.json against Pi 1.7.0's real schema & sampling resolver.
{
  const root = path.join(os.homedir(), ".pi/agent");
  const ver = fs.readFileSync(path.join(root, "install/current-version"), "utf8").trim();
  const piAi = path.join(root, "install/releases", ver, "node_modules/@earendil-works/pi-ai/dist");
  const piAgent = path.join(root, "install/releases", ver, "node_modules/@earendil-works/pi-coding-agent/dist");
  const { ModelConfig } = await import(pathToFileURL(path.join(piAgent, "core/model-config.js")).href);
  const { resolveSamplingParams } = await import(pathToFileURL(path.join(piAi, "api/simple-options.js")).href);

  const loaded = await ModelConfig.load(path.join(root, "models.json"));
  assert.equal(loaded.getError(), undefined, `models.json schema error: ${loaded.getError()}`);
  const m = loaded.getProvider("llama-cpp").models.find(
    (x) => x.id === "ISTA-DASLab/Qwen3.8-27B-GSQ-RCO-GGUF",
  );
  assert.ok(m, "27B model missing");
  assert.equal(m.reasoning, true);
  assert.equal(m.contextWindow, 196608);
  assert.equal(m.maxTokens, 196608);
  assert.equal(m.compat.thinkingFormat, "chat-template");

  const offParams = resolveSamplingParams(m, "off");
  assert.equal(offParams.presence_penalty, 1.5);
  assert.equal(offParams.repeat_penalty, 1.0);
  assert.equal(offParams.temperature, 0.7);
  assert.equal(offParams.reasoning_budget_tokens, undefined);

  const lowParams = resolveSamplingParams(m, "low");
  assert.equal(lowParams.presence_penalty, 0.0);
  assert.equal(lowParams.repeat_penalty, 1.0);
  assert.equal(lowParams.temperature, 0.6);
  assert.equal(lowParams.reasoning_budget_tokens, 1536);

  // Verify extension loads cleanly via Pi's register hook API.
  const registeredEvents = [];
  register({ on: (ev) => registeredEvents.push(ev) });
  assert.ok(registeredEvents.includes("tool_call"));
  assert.ok(registeredEvents.includes("tool_result"));
  assert.ok(registeredEvents.includes("message_end"));
  assert.ok(registeredEvents.includes("turn_end"));
}

console.log("PASS: all 6 loop-guard & Pi 27B schema/sampling checks passed.");
