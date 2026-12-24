import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const proxyDir = path.resolve(__dirname, "..");
const extPath = path.join(proxyDir, "pi-extension", "llm-proxy.js");
const registerProxy = require(extPath);

async function testOfflineFallbackAndMeta() {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "pi-proxy-ext-test-"));
  const prevEnv = process.env.LLM_PROXY_DIR;
  try {
    // Pick an unused ephemeral port by binding & closing immediately.
    const closedPort = await new Promise((resolve, reject) => {
      const srv = http.createServer();
      srv.listen(0, "127.0.0.1", () => {
        const { port } = srv.address();
        srv.close((err) => (err ? reject(err) : resolve(port)));
      });
    });

    fs.writeFileSync(
      path.join(tmpDir, ".env"),
      `PROXY_HOST=127.0.0.1\nPROXY_PORT=${closedPort}\nLITELLM_MASTER_KEY=sk-local-test-key\n`,
      "utf8",
    );
    fs.mkdirSync(path.join(tmpDir, ".runtime"), { recursive: true });
    fs.writeFileSync(
      path.join(tmpDir, ".runtime", "models-meta.json"),
      JSON.stringify({
        models: [
          { id: "default", name: "default -> Local Qwen", reasoning: true, input: ["text", "image"], contextWindow: 196608, maxTokens: 65536 },
          { id: "local-llm", name: "Local Qwen", reasoning: true, input: ["text", "image"], contextWindow: 196608, maxTokens: 65536 },
        ],
      }),
      "utf8",
    );

    process.env.LLM_PROXY_DIR = tmpDir;
    const registered = [];
    const mockPi = {
      registerProvider(name, config) {
        registered.push({ name, config });
      },
    };

    await registerProxy(mockPi);
    assert.equal(registered.length, 1);
    assert.equal(registered[0].name, "proxy");
    assert.equal(registered[0].config.baseUrl, `http://127.0.0.1:${closedPort}/v1`);
    assert.equal(registered[0].config.apiKey, "sk-local-test-key");
    const ids = registered[0].config.models.map((m) => m.id);
    assert.deepEqual(ids, ["default", "local-llm"]);
    assert.equal(registered[0].config.models[0].contextWindow, 196608);

    // Without models-meta.json and proxy offline, must still return safe 4-alias fallback.
    fs.unlinkSync(path.join(tmpDir, ".runtime", "models-meta.json"));
    const fallbackModels = await registered[0].config.refreshModels({});
    assert.deepEqual(
      fallbackModels.map((m) => m.id),
      ["default", "opus", "sonnet", "haiku"],
    );
  } finally {
    if (prevEnv === undefined) delete process.env.LLM_PROXY_DIR;
    else process.env.LLM_PROXY_DIR = prevEnv;
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

async function testLiveModelDiscoveryMerge() {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "pi-proxy-live-test-"));
  const prevEnv = process.env.LLM_PROXY_DIR;
  let receivedAuth = null;
  const server = http.createServer((req, res) => {
    if (req.url === "/v1/models") {
      receivedAuth = req.headers.authorization || null;
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          data: [{ id: "default" }, { id: "local-llm" }, { id: "deepseek-r1" }],
        }),
      );
      return;
    }
    res.writeHead(404);
    res.end();
  });

  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();

  try {
    fs.writeFileSync(
      path.join(tmpDir, ".env"),
      `PROXY_HOST=127.0.0.1\nPROXY_PORT=${port}\nLITELLM_MASTER_KEY=sk-local-live-key\n`,
      "utf8",
    );
    fs.mkdirSync(path.join(tmpDir, ".runtime"), { recursive: true });
    fs.writeFileSync(
      path.join(tmpDir, ".runtime", "models-meta.json"),
      JSON.stringify({
        models: [
          { id: "default", name: "default -> Local", reasoning: true, input: ["text"], contextWindow: 196608, maxTokens: 65536 },
        ],
      }),
      "utf8",
    );

    process.env.LLM_PROXY_DIR = tmpDir;
    let reg = null;
    await registerProxy({
      registerProvider(name, config) {
        reg = { name, config };
      },
    });
    assert.ok(reg);
    assert.equal(receivedAuth, "Bearer sk-local-live-key");
    const ids = reg.config.models.map((m) => m.id);
    assert.deepEqual(ids, ["default", "local-llm", "deepseek-r1"]);
    // Metadata from models-meta.json must be preserved for known IDs.
    assert.equal(reg.config.models[0].contextWindow, 196608);
  } finally {
    server.close();
    if (prevEnv === undefined) delete process.env.LLM_PROXY_DIR;
    else process.env.LLM_PROXY_DIR = prevEnv;
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

async function testInstalledPiModelsSchemaIfPresent() {
  const home = os.homedir();
  const modelsJson = path.join(home, ".pi", "agent", "models.json");
  const releasesDir = path.join(home, ".pi", "agent", "install", "releases");
  if (!fs.existsSync(modelsJson) || !fs.existsSync(releasesDir)) return;

  const versions = fs.readdirSync(releasesDir).sort().reverse();
  let modelConfigJs = null;
  for (const ver of versions) {
    const candidate = path.join(
      releasesDir,
      ver,
      "node_modules",
      "@earendil-works",
      "pi-coding-agent",
      "dist",
      "core",
      "model-config.js",
    );
    if (fs.existsSync(candidate)) {
      modelConfigJs = candidate;
      break;
    }
  }
  if (!modelConfigJs) return;

  const { ModelConfig } = await import(pathToFileURL(modelConfigJs).href);
  const cfg = await ModelConfig.load(modelsJson);
  assert.equal(cfg.getError(), undefined, `models.json schema error: ${cfg.getError()}`);
  assert.ok(cfg.getProvider("proxy"), "proxy provider must be present in ~/.pi/agent/models.json");
  assert.ok(cfg.getProvider("llama-cpp"), "existing llama-cpp provider must be preserved");
}

await testOfflineFallbackAndMeta();
await testLiveModelDiscoveryMerge();
await testInstalledPiModelsSchemaIfPresent();
console.log("PASS: test_pi_extension.mjs (3/3)");
