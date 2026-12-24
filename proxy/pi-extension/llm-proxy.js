"use strict";

// Dynamic Pi provider extension for the unified local LLM proxy.
// Reads proxy/.env (connection & master key) and proxy/.runtime/models-meta.json,
// plus optionally merges live GET /v1/models from the running proxy.
// Safe when the proxy is stopped: falls back to cached metadata or static models.json.

const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const DEFAULT_PROXY_DIR = "__PROXY_DIR__";
const DEFAULT_COST = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 };
const DEFAULT_COMPAT = {
  supportsReasoningEffort: true,
  thinkingFormat: "openai",
  maxTokensField: "max_tokens",
  supportsStrictMode: false,
  supportsOpenAIGrammarTools: false,
  supportsUsageInStreaming: true,
};

function resolveProxyDir() {
  if (process.env.LLM_PROXY_DIR && fs.existsSync(process.env.LLM_PROXY_DIR)) {
    return process.env.LLM_PROXY_DIR;
  }
  if (DEFAULT_PROXY_DIR && !DEFAULT_PROXY_DIR.startsWith("__") && fs.existsSync(DEFAULT_PROXY_DIR)) {
    return DEFAULT_PROXY_DIR;
  }
  return null;
}

function parseEnvFile(filePath) {
  const out = {};
  try {
    const text = fs.readFileSync(filePath, "utf8");
    for (const raw of text.split(/\r?\n/)) {
      const line = raw.trim();
      if (!line || line.startsWith("#") || !line.includes("=")) continue;
      const idx = line.indexOf("=");
      const k = line.slice(0, idx).trim();
      let v = line.slice(idx + 1).trim();
      if (v.length >= 2 && ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'")))) {
        v = v.slice(1, -1);
      }
      if (k) out[k] = v;
    }
  } catch {
    return {};
  }
  return out;
}

function readMetadata(proxyDir) {
  try {
    const p = path.join(proxyDir, ".runtime", "models-meta.json");
    return JSON.parse(fs.readFileSync(p, "utf8"));
  } catch {
    return null;
  }
}

function fetchLiveModelIds(host, port, apiKey, signal) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (ids) => {
      if (!settled) {
        settled = true;
        resolve(ids);
      }
    };
    if (signal && signal.aborted) {
      finish(null);
      return;
    }
    const req = http.request(
      {
        hostname: host,
        port: Number(port),
        path: "/v1/models",
        method: "GET",
        headers: apiKey ? { Authorization: `Bearer ${apiKey}` } : {},
        timeout: 1500,
      },
      (res) => {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => { body += chunk; });
        res.on("end", () => {
          if (res.statusCode !== 200) {
            finish(null);
            return;
          }
          try {
            const parsed = JSON.parse(body);
            const ids = Array.isArray(parsed.data)
              ? parsed.data.map((m) => m && m.id).filter((id) => typeof id === "string" && id.length > 0)
              : null;
            finish(ids);
          } catch {
            finish(null);
          }
        });
      },
    );
    const onAbort = () => {
      req.destroy();
      finish(null);
    };
    if (signal) signal.addEventListener("abort", onAbort, { once: true });
    req.on("timeout", () => { req.destroy(); finish(null); });
    req.on("error", () => finish(null));
    req.on("close", () => {
      if (signal) signal.removeEventListener("abort", onAbort);
    });
    req.end();
  });
}

function toPiModel(meta) {
  const model = {
    type: "chat",
    id: meta.id,
    name: meta.name || meta.id,
    reasoning: Boolean(meta.reasoning),
    input: Array.isArray(meta.input) && meta.input.length > 0 ? meta.input : ["text"],
    cost: DEFAULT_COST,
    contextWindow: Number(meta.contextWindow) || 131072,
    maxTokens: Number(meta.maxTokens) || 16384,
    compat: { ...DEFAULT_COMPAT, ...(meta.compat || {}) },
  };
  if (meta.thinkingLevelMap && typeof meta.thinkingLevelMap === "object") {
    model.thinkingLevelMap = meta.thinkingLevelMap;
  }
  if (meta.samplingParams && typeof meta.samplingParams === "object") {
    model.samplingParams = meta.samplingParams;
  }
  return model;
}

async function buildModelList(proxyDir, env, signal) {
  const host = env.PROXY_HOST || "127.0.0.1";
  const port = env.PROXY_PORT || "4000";
  const apiKey = env.LITELLM_MASTER_KEY || "";
  const metadata = readMetadata(proxyDir);
  const byId = new Map();

  if (metadata && Array.isArray(metadata.models)) {
    for (const item of metadata.models) {
      if (item && typeof item.id === "string" && item.id) {
        byId.set(item.id, toPiModel(item));
      }
    }
  }

  const liveIds = await fetchLiveModelIds(host, port, apiKey, signal);
  if (Array.isArray(liveIds) && liveIds.length > 0) {
    for (const id of liveIds) {
      if (!byId.has(id)) {
        byId.set(id, toPiModel({ id, name: id, reasoning: true, input: ["text", "image"] }));
      }
    }
  }

  if (byId.size === 0) {
    for (const alias of ["default", "opus", "sonnet", "haiku"]) {
      byId.set(alias, toPiModel({ id: alias, name: `${alias} (proxy)`, reasoning: true, input: ["text", "image"] }));
    }
  }
  return Array.from(byId.values());
}

async function register(pi) {
  const proxyDir = resolveProxyDir();
  if (!proxyDir) return;
  const env = parseEnvFile(path.join(proxyDir, ".env"));
  const host = env.PROXY_HOST || "127.0.0.1";
  const port = env.PROXY_PORT || "4000";
  const apiKey = env.LITELLM_MASTER_KEY || "";
  if (!apiKey) return;

  const models = await buildModelList(proxyDir, env);
  pi.registerProvider("proxy", {
    name: "LLM Proxy",
    baseUrl: `http://${host}:${port}/v1`,
    apiKey,
    api: "openai-completions",
    models,
    async refreshModels(context) {
      const latestEnv = parseEnvFile(path.join(proxyDir, ".env"));
      return buildModelList(proxyDir, latestEnv, context && context.signal);
    },
  });
}

module.exports = register;
module.exports._buildModelList = buildModelList;
module.exports._parseEnvFile = parseEnvFile;
