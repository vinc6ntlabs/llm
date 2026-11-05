# Configuration profiles — 2026-11-05

## Changes

- Move the example to `configs/.env.example`. Update README, startup errors, test copies and test protection paths.
- Add GPT-OSS DFlash, Qwen Flash-Next NVFP4 and historical backup configurations.
- Add the current Qwen3.8-9B-Distill-FP8 profile: 32768 context; 0.92 memory utilization to match installed vLLM defaults; Qwen reasoning and tool parsers. Leave batching, concurrency and compilation to vLLM.
- Clear HF_TOKEN in every configs file. Keep the active root .env private and unchanged.
- Add regression coverage for empty credentials and valid backend argument quoting in each shared profile.

## Verification

- Default pytest: 204 passed, 2 integration tests deselected; one new test failed the required docstring prefix check.
- Fix the prefix and rerun meta and static tests: 23 passed, no skips.
- Config credential checks and staged credential-delta checks passed. Existing fake token sentinels in the test suite remain unchanged.
- git diff --check passed.
- No service started. Actual FP8 loading, memory use and performance remain unverified. Historical profiles require suitable hardware.

## Scope

Unrelated task tracking, .gitignore edits and existing manual fault scripts are excluded from this commit.

## Follow-up: remaining staged files

- Commit the existing local CONNECT fault proxy and Xet download diagnostics separately from model configuration.
- Fix the diagnostic script to read `configs/.env.example` after the template move.
- Record `.agents/` as ignored. Include existing task execution metadata and the dual-stack completion marker, which agrees with `docs/test/verification-report.md`.
- Verification: both Python scripts compile; proxy reset/stall self-tests pass; diagnostic `--help`, template loading and task metadata JSON parsing pass; diff whitespace checks pass.
- No external Xet download test or model server was run for this follow-up. The local self-test uses temporary loopback listeners and exits when complete.
