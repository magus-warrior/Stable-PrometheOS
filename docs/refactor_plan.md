# Complete Refactor Plan: Standardize Structure and File Size Without Logic Changes

## 1) Mission and Success Criteria

### Mission
Refactor HomeAuto into a standard, maintainable architecture while preserving **exact runtime behavior**.

### Success criteria
A refactor is complete only when all of the following are true:

- Existing behavior is preserved for API routes, UI rendering, background workers, and persistence.
- The codebase conforms to the target package structure.
- Large files are split to target size limits.
- Compatibility shims are either removed or explicitly scheduled for removal.
- CI has enforceable guardrails to prevent behavior drift.

## 2) Hard Constraints (Non-Negotiable)

- **No functional behavior changes.**
- **No route contract changes** (URL, payload schema, status code) unless explicitly approved.
- **No database schema behavior changes** in refactor-only PRs.
- **No timing semantics changes** for workers/schedulers unless separately scoped and approved.
- Every change must be validated by tests (existing and characterization).

## 3) Scope Definition

### In scope
- Reorganizing modules/packages.
- Splitting oversized files into cohesive modules.
- Introducing compatibility import shims during migration.
- Improving dependency direction and boundaries.
- Improving developer documentation for architecture ownership.

### Out of scope (unless explicitly approved)
- Feature additions.
- Behavior “cleanup” that changes edge-case outputs.
- Performance rewrites that alter execution order.
- Data model redesign.

## 4) Complete Current-State Inventory (Do this first)

Create and commit (or store in CI artifacts) a baseline inventory before touching structure:

1. **Route inventory**: full route table export.
2. **Behavior baseline**: full test suite output + duration.
3. **Architecture baseline**:
   - top largest files (line count)
   - import graph hotspots
   - circular dependency list
4. **Data baseline**:
   - schema snapshot (tables/indexes)
   - representative fixture exports
5. **UI baseline**:
   - smoke screenshots of key pages (login, index, settings, devices/messages flows)
6. **Worker baseline**:
   - event loop cadence checks
   - debounce/timer semantics checks

## 5) Target Architecture (Standardized)

```text
homeauto/
  app/
    factory.py
    extensions.py
    config.py
  api/
    routes/
      auth.py
      devices.py
      settings.py
      system.py
      messages.py
    schemas/
  domain/
    devices/
    users/
    access/
    messages/
    triggers/
    schedules/
  services/
    audio/
    scheduler/
    sse/
    esp32/
    backups/
  workers/
    sensor_worker.py
    scheduler_worker.py
    status_worker.py
  persistence/
    models/
    repositories/
    migrations/
  web/
    forms/
    templates/
    static/
  core/
    state.py
    locks.py
    cli.py
    metrics.py
  utils/
  __init__.py
```

### Dependency direction rule

`api -> services -> domain -> persistence`

Allowed cross-cutting modules: `core`, `utils`, `app`.

## 6) File and Module Standards

- Target module length: **<= 300 lines** (hard cap 400).
- Route modules: **<= 250 lines**.
- Service modules: **<= 300 lines**.
- Worker modules: **<= 300 lines** unless hardware protocol complexity requires an exception.
- Function length target: **<= 40 lines**.
- One module should have one clear responsibility.
- Replace “god files” with feature-focused modules.

## 6.1) Monolithic File Remediation Plan (Explicit)

Yes—this plan is intended to fix monolithic files. The first pass should target the
largest modules in descending risk/size order:

| Current file | Approx lines | Problem | Target split |
| --- | ---: | --- | --- |
| `homeauto/core/__init__.py` | ~7042 | central monolith with mixed concerns | `core/state.py`, `core/locks.py`, `core/metrics.py`, `core/config_validation.py`, `core/runtime.py` + compatibility shim |
| `homeauto/background/__init__.py` | ~1808 | worker orchestration concentrated in one file | `workers/sensor_worker.py`, `workers/timer_worker.py`, `workers/status_worker.py`, shared worker utils |
| `homeauto/esp32/flash.py` | ~1016 | provisioning/flash logic too broad | `services/esp32/flash.py`, `services/esp32/ports.py`, `services/esp32/tooling.py`, `services/esp32/errors.py` |
| `homeauto/routes/ip_triggers/routes.py` | ~759 | route + domain/service logic mixed | `api/routes/ip_triggers.py` + `services/triggers/ip_trigger_service.py` |
| `homeauto/routes/messages/stream.py` | ~365 | near/over size target and mixed responsibilities | `api/routes/messages_stream.py` + `services/sse/*` helpers |
| `homeauto/esp32/firmware.py` | ~320 | slightly over target | split firmware metadata vs install/extract helpers |
| `homeauto/services/sse.py` | ~313 | slightly over target | split payload/signing/stream lifecycle modules |

Execution rule for each monolith:

1. Add characterization tests first.
2. Extract one cohesive concern at a time.
3. Keep old path as thin re-export shim.
4. Verify no route/schema/payload/timing drift.
5. Remove shim only after stabilization window.

## 7) Detailed Mapping Plan (Old → New)

- `homeauto/routes/*` → `homeauto/api/routes/*`
- `homeauto/models/*` → `homeauto/persistence/models/*`
- `homeauto/forms.py` → `homeauto/web/forms/*.py`
- `homeauto/workers.py` → `homeauto/workers/*`
- `homeauto/devices.py` domain logic → `homeauto/domain/devices/*`

### Compatibility policy

During migration, keep old import paths as shims:

- old modules re-export new symbols
- add deprecation warnings only where safe
- remove shims only after agreed stabilization window

## 8) Full Phase-by-Phase Execution Plan

### Phase 0 — Safety Harness

- Ensure full test suite is green (or document known failures as pre-existing).
- Add missing characterization tests for:
  - auth setup redirect behavior
  - device toggle semantics
  - timer/schedule update behavior
  - SSE snapshot/change event payload shape
  - ESP32 flash/validation paths
- Add route-map diff check in CI.
- Add schema diff check in CI.

**Exit gate**: stable baseline artifacts + reproducible CI checks.

### Phase 1 — Scaffold Only (No Logic Movement)

- Create target package directories and `__init__.py` files.
- Add import shims in old locations.
- Add architecture docs describing boundaries.

**Exit gate**: no behavior changes, tests unchanged, only imports/scaffolding.

### Phase 2 — Route Migration

- Move `auth`, `settings`, `devices`, `system`, and message-related routes incrementally.
- Keep blueprint names and registration unchanged.
- Ensure endpoint names remain stable where externally referenced.

**Exit gate**: route-map diff is empty.

### Phase 3 — Service and Domain Extraction

- Move business/orchestration logic from routes to services.
- Move pure domain rules to domain modules.
- Preserve function call sequence and side effects.

**Exit gate**: characterization tests pass with no payload/status drift.

### Phase 4 — Worker Decomposition

- Split worker responsibilities into discrete modules:
  - polling
  - debounce filtering
  - dispatch/state transitions
- Keep tick intervals and lock semantics unchanged.

**Exit gate**: timing and lock behavior parity tests pass.

### Phase 5 — Persistence Organization

- Move model files to `persistence/models`.
- Introduce repositories only if they are thin and behavior-preserving.
- Keep query results and transaction behavior equivalent.

**Exit gate**: schema diff empty, persistence tests unchanged.

### Phase 6 — Web Layer Normalization

- Split `forms.py` by domain.
- Optionally reorganize template groups only after backend stabilization.
- Keep template names and route render targets stable during migration.

**Exit gate**: template compile + UI smoke pass.

### Phase 7 — Shim Retirement and Enforcement

- Remove deprecated import shims.
- Add lint rules to block old import paths.
- Update docs and ownership map.

**Exit gate**: all code uses final structure; no deprecated paths remain.

## 9) PR Strategy (Small, Reversible)

Use thin, reviewable PRs with single responsibility:

1. PR-1: scaffolding + path shims only.
2. PR-2: auth/settings route move.
3. PR-3: devices/system route move.
4. PR-4: messages + SSE organization.
5. PR-5: workers split (one worker family at a time).
6. PR-6: model/persistence move.
7. PR-7: forms split.
8. PR-8: shim cleanup and lint enforcement.

Each PR must include:

- scope statement
- behavior-risk statement
- tests executed
- rollback plan (exact revert strategy)

## 10) Quality Gates Per PR (Mandatory)

1. Targeted tests for touched areas pass.
2. Full suite passes in CI (or approved known-failure list unchanged).
3. Route map has no unexpected diff.
4. DB schema has no unexpected diff.
5. Lint/type/import checks pass.
6. No user-facing behavior drift in smoke checks.

## 11) Risk Register and Mitigations

- **Import cycles**: enforce one-way dependency rule and automated cycle checks.
- **Module import side effects**: move initialization into app factory / explicit startup hooks.
- **Route/blueprint drift**: use route-map snapshot diffing.
- **Worker timing drift**: deterministic tests with controlled clocks.
- **Silent payload drift**: snapshot tests for API/SSE payloads.
- **Long-lived shims**: deadline policy + CI warning escalation.

## 12) Validation Matrix (What to Run and Why)

- Unit tests: behavior equivalence at function level.
- Integration tests: API contracts and DB interactions.
- Worker tests: timing/debounce/lock behavior.
- Template compilation: render safety.
- Route-map snapshot: endpoint stability.
- Schema snapshot: persistence stability.

## 13) Roles and Ownership (Suggested)

- **Refactor lead**: sequencing, dependency boundaries, gate approvals.
- **API owner**: route and payload parity.
- **Data owner**: persistence and schema parity.
- **Runtime owner**: worker/scheduler parity.
- **QA owner**: baseline artifacts and smoke validation.

## 14) Communication and Change Management

- Publish weekly migration status:
  - completed phases
  - current PR
  - open risks
  - shim count remaining
- Maintain a migration decision log for deviations.

## 15) Definition of Done (Full Plan Complete)

- Baseline artifacts captured and reproducible.
- Final package structure implemented.
- Overlength modules remediated per standards.
- No behavior regressions across API/UI/workers/persistence.
- Deprecated shims removed (or documented with firm removal date).
- Architecture docs updated with boundaries and ownership.

## 16) Immediate Next Actions (Actionable Start)

1. Generate baseline artifacts (tests/routes/schema/file-metrics).
2. Open PR-1 scaffolding + shims only.
3. Add CI route/schema diff checks.
4. Start PR-2 (`auth` + `settings`) with characterization tests.

This is the complete implementation plan for a no-logic-change structural refactor.
