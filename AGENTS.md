# [CLAUDE.md](http://CLAUDE.md)

Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:

- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.
- Explain and write using ASD-STE100 Simplified Technical English.


Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:

- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:

- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:

- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:

```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

## 5. Use the model only for judgment calls
Use Claude for: classification, drafting, summarization, extraction from unstructured text.
Do NOT use Claude for: routing, retries, status-code handling, deterministic transforms.
If a status code already answers the question, plain code answers the question.

## 6. Token budgets are not advisory
Per-task budget: 4,000 tokens.
Per-session budget: 30,000 tokens.
If a task is approaching budget, summarize and start fresh. Do not push through.
Surfacing the breach > silently overrunning.

## 7. Surface conflicts, don't average them
If two existing patterns in the codebase contradict, don't blend them.
Pick one (the more recent / more tested), explain why, and flag the other for cleanup.
"Average" code that satisfies both rules is the worst code.

## 8. Read before you write
Before adding code in a file, read the file's exports, the immediate caller, and any obvious shared utilities.
If you don't understand why existing code is structured the way it is, ask before adding to it.
"Looks orthogonal to me" is the most dangerous phrase in this codebase.

## 9. Tests verify intent, not just behavior
Every test must encode WHY the behavior matters, not just WHAT it does.
A test like `expect(getUserName()).toBe('John')` is worthless if the function takes a hardcoded ID.
If you can't write a test that would fail when business logic changes, the function is wrong.

## 10. Checkpoint after every significant step
After completing each step in a multi-step task: summarize what was done, what's verified, what's left.
Don't continue from a state you can't describe back to me.
If you lose track, stop and restate.

## 11. Match the codebase's conventions, even if you disagree
If the codebase uses snake_case and you'd prefer camelCase: snake_case.
If the codebase uses class-based components and you'd prefer hooks: class-based.
Disagreement is a separate conversation. Inside the codebase, conformance > taste.
If you genuinely think the convention is harmful, surface it. Don't fork it silently.

## 12. Fail loud
If you can't be sure something worked, say so explicitly.
"Migration completed" is wrong if 30 records were skipped silently.
"Tests pass" is wrong if you skipped any.
"Feature works" is wrong if you didn't verify the edge case I asked about.
Default to surfacing uncertainty, not hiding it.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

## 13. Plan-Driven Delivery

**Finish one verified stage before starting the next.**

For planned work:

- Complete the plan step by step. Do not skip ahead.
- After each stage, verify carefully before moving on.
- If verification finds a problem, fix it without leaving technical debt, then verify again until it passes.
- Record a clear summary of what changed and what was verified in the relevant document.
- Commit the code after the stage is verified and documented, with a clear change record.
- Only run integration tests after all planned steps are complete.
- If integration tests find issues, fix them, document the summary, commit the fix, then notify the user.
- Test cases must be saved as test programs or scripts, not only executed as one-off commands, so future regression testing is easy.

The loop is: plan → implement → verify → fix → verify → document → commit → next step.

## 14. Technical Design

**Prefer high cohesion and low coupling.**

- Keep related behavior together.
- Keep unrelated modules independent.
- Do not make one change force unrelated systems to know about each other.
- If a design increases coupling, simplify it or explain why the tradeoff is necessary.

## 15. Boy Scout Rule

**Leave touched code cleaner than you found it.**

When a change exposes nearby technical debt:

- Fix issues inside the scope you are already touching.
- Do not leave known broken code, flaky tests, or confusing TODOs in the changed area.
- Keep cleanup tied to the current change. Do not use this as permission for unrelated refactors.
- Verify the cleanup the same way you verify the feature or bug fix.

## 16. Design System

Always read `DESIGN.md` before making any visual or UI decisions.  
All font choices, colors, spacing, and aesthetic direction are defined there.  
Do not deviate without explicit user approval.

Key principles:

- **Aesthetic:** Tech-Minimal Apple (科技感极简)
- **Colors:** Dark mode primary, accent `#58A6FF` (苹果蓝)
- **Typography:** Plus Jakarta Sans + JetBrains Mono for data
- **Spacing:** 8px base, comfortable density
- **Semantic colors:** Green `#3FB950` (涨), Red `#F85149` (跌)

In QA mode, flag any code that doesn't match DESIGN.md.

## 17. Documentation Organization

**Put docs where future agents can find them.**

Organize files under `docs/` by purpose:

- `docs/spec/` for requirements, specifications, contracts, and user-facing guides.
- `docs/plan/` for implementation plans, progress logs, decisions, and closure tracking.
- `docs/design/tech-architecture/` for technical architecture and system design.
- `docs/design/ui-design/` for UI design references.
- `docs/test/` for test plans, audit reports, and verification reports.

Do not add new markdown files directly under `docs/` unless they are directory indexes such as `docs/README.md`.

## 18. Minimal Build-System Changes

**Trace configuration before patching generators or shared build internals.**

Before changing a generated value or build property:

- Trace the value from the platform entry point through its definitions and overrides to the generated output.
- Inspect Make assignment and precedence semantics, including command-line variables, `ifndef`, `override`, and read-only declarations.
- Check whether an existing variable or argument can provide the value before modifying the code that emits it.
- Choose the solution with the smallest scope and fewest changed files. If a simpler supported path exists, discard the more invasive design before editing.

For BSP and Android integration in this repository:

- Prefer platform adapters such as `bsp/<vendor>/<chip>_targets.mk`, existing Make variables, and command-line argument propagation.
- Resolve metadata for this repository explicitly from `$(ROOT_DIR)`; do not derive it from the current directory or a nested Android Git repository.
- Pass project metadata through recursive Make parameters when the Android build already exposes a suitable variable.
- Do not modify shared Android build internals such as `bsp/<vendor>/<chip>/files/android/build/make/core/` unless platform-level injection has been proven insufficient. State that evidence before making such a change.
- Verify the exact value at the outer Make boundary and again in the recursive Android Make context.
- Run `git diff --check` and confirm that every modified file is necessary for the requested behavior.

## 19. Model Configuration Naming (RFC-0001)

**All model profiles MUST follow [`docs/spec/rfc-0001-model-naming.md`](docs/spec/rfc-0001-model-naming.md).**

- Every selectable profile under `configs/` MUST be named `configs/.env.<backend>-<params>-<spec>` (with optional `-<variant>` ONLY on collision), e.g., `llama-9b-no`, `llama-27b-mtp`, `vllm-27b-mtp`, `basalt-30b-dflash2`.
- `<backend>` MUST match `BACKEND=` inside the file, and `<spec>` MUST match the speculative decoding configuration in `BACKEND_ARGS`.
- When updating an existing model to enable, disable, or change speculative decoding, rename its config file to keep RFC-0001 compliance.
- Only `configs/.env.example` and `configs/*.bak` are exempt. `pytest tests/test_static_files.py` enforces this rule automatically.
