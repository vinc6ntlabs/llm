# RFC-0001: 模型配置命名规范（Model Profile Naming）

- **状态**：强制生效（Mandatory）
- **适用范围**：本仓库 `configs/.env.*` 模型配置模板、`./model.sh`（含 `search` 自动生成的模板）、文档引用与后续所有新增/更新模型的变更（含人工与 AI Agent）。

---

## 1. 命名格式

所有可选模型配置模板必须采用三段式小写连字符格式：

```text
configs/.env.<推理服务>-<参数量>-<推测解码>
```

对应 `./model.sh` 中使用的配置名（Profile Name）为：

```text
<推理服务>-<参数量>-<推测解码>
```

仅当**同一 `<推理服务>-<参数量>-<推测解码>` 组合下确需并存多个不同模型或量化档位**时，才允许在末尾追加可选的第四段变体标识 `[-<变体>]`；无冲突时**必须保持简洁三段式**，禁止冗余后缀。

### 1.1 各字段规范

| 段位 | 字段 | 格式约束 | 合法值 / 示例 |
| --- | --- | --- | --- |
| 第 1 段 | `<推理服务>` | 小写，须与文件内 `BACKEND=` 一致 | `llama`、`vllm`、`basalt`、`muse`、`transformers` |
| 第 2 段 | `<参数量>` | 小写数字 + `b`/`m`，MoE 可选 `a<激活量>` | `0.5b`、`9b`、`20b`、`27b`、`30b`、`180b`、`35ba3b` |
| 第 3 段 | `<推测解码>` | 小写枚举，须与 `BACKEND_ARGS` 实际配置一致 | `no`、`mtp`、`dflash`、`dflash2`、`eagle`、`eagle3`、`ngram`、`draft`、`dspark` |
| 第 4 段（可选） | `<变体>` | 仅冲突时使用，`[a-z0-9]+` | 如 `unbound`、`iq3s`、`fp8` |

完整正则表达式：

```regex
^(llama|vllm|basalt|muse|transformers)-(\d+(?:\.\d+)?[bm](?:a\d+(?:\.\d+)?[bm])?)-(no|mtp|dflash2?|eagle3?|ngram|draft|dspark)(?:-[a-z0-9]+)?$
```

### 1.2 `<推测解码>` 取值语义

| 取值 | 含义 | 典型 `BACKEND_ARGS` 依据 |
| --- | --- | --- |
| `no` | 不启用推测解码 | 无 `--spec`（或 `--spec 0`）、无 `--spec-type`、无 `--speculative-config` |
| `mtp` | Multi-Token Prediction 原生多头预测 | `--spec-type draft-mtp` 或 `{"method":"mtp",...}` |
| `dflash` | DFlash 投机解码 | `--spec-type draft-dflash` 或 `{"method":"dflash",...}` |
| `dflash2` | DFlash-2 投机解码（如 Muse-Glimmer 内置草稿） | `basalt` / `muse` 下 `--spec <N>`（`N > 0`）或 DFlash-2 草稿配置 |
| `eagle` / `eagle3` | EAGLE / EAGLE-3 投机头 | `{"method":"eagle",...}` / `{"method":"eagle3",...}` |
| `ngram` | N-gram Prompt Lookup | `{"method":"ngram",...}` 或 `--spec-type ngram*` |
| `draft` | 通用外部小模型草稿（非上述专用头） | `--model-draft ...` 且非 `dflash`/`mtp`/`eagle` |
| `dspark` | DSpark 推测解码 | DSpark 专用草稿配置 |

---

## 2. 示例对照

| 规范配置名 | 文件路径 | 说明 |
| --- | --- | --- |
| `llama-9b-no` | `configs/.env.llama-9b-no` | `llama.cpp` 运行 9B 模型，不启用推测解码 |
| `llama-27b-mtp` | `configs/.env.llama-27b-mtp` | `llama.cpp` 运行 27B 模型，启用 MTP 推测解码 |
| `basalt-30b-dflash2` | `configs/.env.basalt-30b-dflash2` | `basalt` 运行 30B Unbound STQ，启用 DFlash-2 |
| `muse-30b-dflash2` | `configs/.env.muse-30b-dflash2` | `muse` 运行 30B 混合量化，启用 DFlash-2 |
| `vllm-20b-dflash` | `configs/.env.vllm-20b-dflash` | `vllm` 运行 20B 模型，启用 DFlash |
| `vllm-180b-no` | `configs/.env.vllm-180b-no` | `vllm` 运行 180B 模型，不启用推测解码 |
| `vllm-27b-mtp` | `configs/.env.vllm-27b-mtp` | （示例）`vllm` 运行 27B 模型，启用 MTP |

---

## 3. 豁免范围

仅以下两类文件不受本命名约束，且不会被 `./model.sh list/switch/download` 选为模型模板：

1. `configs/.env.example`：仓库入门示例模板。
2. `configs/*.bak`（文件名含 `.bak`）：历史只读备份文件。

---

## 4. 一致性约束与强制校验

1. **后端一致**：文件名第 1 段 `<推理服务>` 必须与文件内 `BACKEND=` 完全一致。
2. **推测解码一致**：文件名第 3 段 `<推测解码>` 必须与 `BACKEND_ARGS` 实际是否启用及启用的推测解码方式一致。若更新现有模型配置以开启或关闭推测解码，**必须同步重命名配置文件**。
3. **无密钥泄漏**：所有共享模板 `HF_TOKEN=` 必须留空。
4. **自动门禁**：
   - 校验逻辑统一实现于 [`llm_framework/model_naming.py`](../../llm_framework/model_naming.py)；
   - 单元测试 [`tests/test_static_files.py`](../../tests/test_static_files.py) 对 `configs/` 下全部非豁免模板强制校验本 RFC，命名不合规或与内容矛盾时 `pytest` 失败；
   - `./model.sh search` 生成并下载新模型配置时自动套用本规范，不允许生成非规范文件名。
