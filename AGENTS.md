# Nova Avatar Agent Guide

Nova Avatar is an independently maintained derivative project originally based
on Kedreamix/Linly-Talker-Stream.

## Language

Reply to the user in Traditional Chinese (繁體中文), including progress updates.
Code, identifiers, commands, and file paths stay in their original language.

Written artifacts follow the existing convention of this repository:

- Commit messages and code comments: English (Conventional Commits prefixes
  such as `feat:`, `fix:`, `docs:`).
- `README.md` files, and the local-only `docs/` (including ADRs) and `.scratch/`
  issues and specs: Traditional Chinese. Keep the English headings of `AGENTS.md`.
- User-visible UI text: Traditional Chinese.

## Agent skills

### Code navigation

- Use codebase-memory-mcp with `project="nova-avatar"`, rooted at
  `/home/oliver/nova-avatar`. The service also has an index named
  `home-oliver-nova-avatar` for the same root; do not use it for routine queries.
- Refresh with `index_repository(repo_path="/home/oliver/nova-avatar", name="nova-avatar")`
  so the refresh updates the selected project instead of creating another name.
- For project discovery, filter `list_projects` by this root and return only the
  matching names, roots and Git metadata; inspect one representation of the result
  (`structuredContent` when available), not both structured data and text.
- Graph results are navigation aids. Refresh the index after edits or a checkout
  change when results no longer match the working tree, and rebuild it if results
  still carry `src/...` paths (the code moved into `core/`, `avatar/`, `services/`
  and `contracts/`). Use current file contents for exact edits; read configuration
  and other non-code files directly.

### Issue tracker

Issues and specs (PRDs) are local Markdown under `.scratch/`, which is git-ignored,
exists only on the maintainer's machine and is never committed or pushed. Never link
to it from tracked files; record lasting decisions as ADRs. Earlier tickets and
evidence remain in git history: `git show b2b610b:.scratch/<path>`.

- One feature per directory: `.scratch/<feature-slug>/`, with the spec at
  `spec.md` and one file per implementation ticket at
  `issues/<NN>-<slug>.md`, numbered from `01`; never one combined tickets file.
- Record triage state as a `Status:` line near the top of each issue file; append
  comments and conversation history at the bottom under `## Comments`.
- "Publish to the issue tracker": create a file under `.scratch/<feature-slug>/`
  (creating the directory if needed). "Fetch the relevant ticket": read the file
  at the path or issue number the user gives.
- Wayfinding (`/wayfinder`): the map is `.scratch/<effort>/map.md` (Notes /
  Decisions-so-far / Fog); child tickets are `.scratch/<effort>/issues/NN-<slug>.md`
  with a `Type:` line (`research`/`prototype`/`grilling`/`task`), a `Status:` line
  (`claimed`/`resolved`) and an optional `Blocked by: NN, NN` line. A ticket is
  unblocked when every listed file is `resolved`; the frontier is the open,
  unblocked, unclaimed tickets, lowest number first. Claim by setting
  `Status: claimed` and saving before any work; resolve by appending the answer
  under `## Answer`, setting `Status: resolved`, and adding a context pointer (gist
  and link) to Decisions-so-far in `map.md`.

### Triage labels

Use the default five triage roles unchanged; the label string equals the role:
`needs-triage` (maintainer needs to evaluate), `needs-info` (waiting on the
reporter), `ready-for-agent` (fully specified, ready for an AFK agent),
`ready-for-human` (requires human implementation) and `wontfix` (will not be
actioned). Write the label in the issue file's `Status:` line.

### Domain docs

Single-context layout: one `CONTEXT.md` (glossary) at the repository root, and ADRs
in the local-only `docs/adr/`.

- Before exploring, read `CONTEXT.md` and the ADRs that touch the area. If a file
  is missing (ADRs are absent from public clones), proceed silently and do not
  suggest creating it; `/domain-modeling` creates them when terms or decisions get
  resolved.
- Name domain concepts with the glossary's terms, not synonyms it avoids. A needed
  concept missing from the glossary is either invented language (reconsider) or a
  real gap (note it for `/domain-modeling`).
- If your output contradicts an ADR, say so explicitly (for example "Contradicts
  ADR NNNN (topic) — but worth reopening because…") instead of silently overriding it.

## Repository layout

Code is split by processing layer (ADR 0027, ADR 0028); there is no `src/`
directory. Every folder below has its own `pyproject.toml` and `README.md`, which state
its responsibility, public interface, engines and how to test it; every folder
but `contracts/` (its tests live in `core/tests/`) also has its own `tests/`.

| Folder | Python package | Holds |
|---|---|---|
| `contracts/` | `nova_contracts` | Cross-layer Pydantic models and Protocols |
| `core/` | `nova_core` | Server, turn orchestration, VAD, profiles, config, greetings, shared `utils` |
| `services/stt/` | `nova_stt` | Speech-to-text |
| `services/llm/` | `nova_llm` | LLM, handoff, weather, AI greetings, `knowledge`, `web_search` |
| `services/tts/` | `nova_tts` | TTS engines, voice models, voice training |
| `avatar/` | `nova_render` | Avatar rendering (MuseTalk) and stage `scene` |

- Layer-specific setup and weight scripts live in `<layer>/scripts/`; `scripts/`
  holds the cross-layer ones.
- Tests that need the core (config, server, several layers) live in `core/tests/`;
  `tests/` keeps repository-wide ones. See `tests/README.md`.
- `lint-imports` enforces the layer boundaries; a layer is reached from the core
  only through its `adapter` and `config_section` modules.
- `docs/` (ADRs, project status, agent notes) is local-only and git-ignored like
  `.scratch/`; never commit or link to it, and cite ADRs as plain text such as
  "ADR 0021". Operator and install documentation lives in the root `README.md`
  and each folder's `README.md`.
- `integrations/` holds deployment files for external services and separate
  environments (`matcha-train/` with its requirements and training
  scripts).
- `.scratch/` is local only and git-ignored; never commit or link to it.

## Rebranding and source attribution

- Use `Nova Avatar` for user-visible branding, `nova-avatar` for package and
  repository slugs, and `HongXian0903` for project-maintainer attribution.
- Classify a change as project branding, inherited source, or third-party
  source before changing attribution.
- Inherited and modified files retain applicable upstream notices and include
  a prominent `Modified by HongXian0903, 2026` notice.
- Independently authored files use the Nova Avatar Apache-2.0 SPDX header.

## License guardrails

- Never remove or rebrand the root `LICENSE`.
- Never remove applicable upstream copyright or LiveTalking attribution.
- Keep MuseTalk's MIT license and Tencent Music Entertainment Group copyright.
- Never classify the bundled Wav2Lip integration as commercially permitted;
  label it `Research / Non-commercial` in user-visible surfaces.
- Do not assume that model, weight, dataset, voice, or service licenses match
  the root Apache-2.0 license.
- Consult `NOTICE` and `THIRD_PARTY_NOTICES.md` before changing third-party code.

## Trust boundary

Deployment assumption (ADR 0021): the administrator reaches the console from the
same LAN or over VPN, the stage opens only on the venue host itself, there is a
single administrator role, venue staff do not use the console, and the public
internet is not supported. Every route belongs to exactly one class:

- **Public**: no credentials. `GET /health`, the static frontend, and the
  session, login and logout endpoints.
- **Stage**: loopback clients only (or a logged-in administrator); other clients
  get 403. `GET /api/stage`, `GET /api/vad`, `POST /offer` with
  `client_role=stage`, and stage attachments.
- **Admin**: everything else. Requires an administrator session, loopback
  included; 401 without one, 503 until `scripts/configure-admin.py` has set a
  password.

Login issues an `HttpOnly; Secure; SameSite=Strict` session cookie, and
state-changing requests must also pass a same-origin `Origin` check. The password
is stored only as a hash in the git-ignored `config/admin.env`. The backend serves
the frontend from the same origin (no `aiohttp_cors`); because the cookie is
`Secure`, a console reached over the LAN needs HTTPS. Do not replace this with
localhost-only binding, bearer tokens in frontend storage, or mTLS.

Routes are classified in `ROUTE_ACCESS` in `core/nova_core/server/access.py`; a
route serving both pages uses a resolver that returns stage or admin. Classify
every new route there before adding it; `core/tests/test_route_access.py` fails on
an unclassified route.

## Review

### Coding Standards

審查變更時逐條套用；每條都要對 diff 判定「符合」或「違反」，違反時指出
檔案與行號。可機械檢查的規則交給 `.github/workflows/ci.yml` 的 lint 與測試。

1. **請求欄位只指名伺服器管理的項目。** 代表路徑、目錄或 URL 的欄位只接受
   伺服器管理清單中的 ID（`models/tts` 的聲線模型掃描結果、設定檔定義的
   LLM 端點），由伺服器把 ID 解析成實際位置。原因：使用者字串直接當路徑
   或 URL 會外洩任意檔案或打到任意主機（SSRF）。
2. **跨執行緒回到 session 一律經 `loop.call_soon_threadsafe`。** TTS、渲染等
   其他執行緒要觸及 session 或 asyncio 物件時，排程到 session 的 event loop；
   loop 已關閉或不存在時捨棄這次回呼並記錄，讓它隨 session 結束。原因：
   在錯誤執行緒直接執行會破壞 session 狀態，且難以重現。
3. **async handler 的重工作進 `asyncio.to_thread`。** 可能超過約 50 ms 的工作
   （解碼、模型載入、ffmpeg、檔案 IO）在 worker 執行緒執行。原因：卡住
   event loop 會凍結所有連線，包括舞台的收音與影音。
4. **覆寫或刪除使用者資產前先查使用中狀態，並移入回收桶。** 頭像、背景、
   聲線模型等資產若正被設定檔或進行中的對話使用則拒絕；可刪除者移到
   `.deleted` 回收桶（用 `nova_core.utils.files.move_to_trash`；背景刪除見
   `avatar/nova_render/scene/service.py`），而非直接抹除。
   原因：誤刪會讓舞台在場域中斷且無法復原。
5. **名稱含 `sanitize` 的函式真的跳脫 HTML。** 它的輸出可安全插入 DOM；只做
   其他清理（例如移除語音標記）的函式改用描述實際行為的名稱。原因：
   呼叫端會因名稱而把輸出當作安全 HTML，形成 XSS。
6. **import-linter 的例外必須附工單編號。** `pyproject.toml` 中
   `[tool.importlinter]` 的每一條 `ignore_imports` 都在同一行以
   `# ticket <feature>/NN` 標明負責清除它的工單；沒有工單的越界 import 不得加進例外，
   而是修正 import 本身。原因：沒有負責工單的例外不會有人清，處理層邊界
   （ADR 0027）會被例外清單慢慢掏空。

## Validation

Before handoff, run every step in `.github/workflows/ci.yml`; its
`scripts/check-integration.py` step is the rebranding audit.

- Run Python steps through `uv run --no-sync`, as CI does. The system Python
  lacks the project dependencies (for example `opencc`).
- For a documentation-only change, running `scripts/check-integration.py` is
  enough; the full test suite and web build can be skipped.

## Workflow

The current baseline is recorded in the local-only `docs/project/project-status.md`;
in-progress specs and work items live in `.scratch/` (see Issue tracker).

### Starting a work item

1. Read `docs/project/project-status.md`, `CONTEXT.md`, the relevant ADRs in
   `docs/adr/`, and the source attribution audit in `THIRD_PARTY_NOTICES.md`.
2. Create `.scratch/<feature>/spec.md` and one ticket file per implementation
   issue under `.scratch/<feature>/issues/`.
3. Use the triage labels above; do not treat old baseline files themselves as
   unfinished work.
4. Pick the relevant profiles and state whether the work affects the
   commercial-review profile or restricted third-party components.

### Implementation and verification

1. Complete an accepted work item with the smallest source, config and
   documentation change.
2. Run focused tests first. Prepare the dev environment with
   `uv sync --group dev`, then run `uv run --no-sync ruff check .`,
   `uv run --no-sync pyright` and `npm --prefix web run lint`. Ruff covers
   application code, scripts and tests; bundled engine/vendor directories are
   excluded in `pyproject.toml`. Pyright checks unbound and possibly-unbound names
   in `core/nova_core/server` plus the basic-mode rules that currently pass. ESLint
   covers frontend source, tests and config with the JavaScript recommended and Vue
   essential rules; the initial gate defers unused-code cleanup and error-cause
   conventions, as explained in `web/eslint.config.js`.
3. Run the offline project check:
   `uv run --no-sync python scripts/check-integration.py`.
4. Run the smoke check of the configured LLM and TTS services only when
   deliberately enabling them; it writes no audio unless an output path is given:
   `uv run --no-sync python scripts/check-integration.py --smoke`.
5. Before handoff run the Python tests, frontend tests and production build. Run
   the voice/WebRTC soak only when the scope includes real services and hardware,
   and record the report path in the work item.

`.github/workflows/ci.yml` runs these offline checks on push and pull request. Its
Python job runs on Python 3.10 (the deployment interpreter) and 3.11 in a matrix, with the CPU PyTorch wheel, the `vad` extra, and the `dev`
and `ci` dependency groups; the `ci` group provides the MuseTalk import probe the
offline checks need, without loading models. To reproduce the Python job in an
isolated environment:

```bash
export UV_PROJECT_ENVIRONMENT=/tmp/nova-avatar-ci-venv
uv venv --python 3.10 "$UV_PROJECT_ENVIRONMENT"  # or 3.11
uv pip install --python "$UV_PROJECT_ENVIRONMENT/bin/python" \
  --no-sources --torch-backend cpu --group dev --group ci \
  -e ./contracts -e './core[vad]' -e ./services/stt -e ./services/llm \
  -e ./services/tts -e ./avatar -e .
uv run --no-sync ruff check .
uv run --no-sync pyright
uv run --no-sync lint-imports
uv run --no-sync python scripts/generate_openapi.py --check
uv run --no-sync python scripts/check-integration.py
uv run --no-sync pytest
```

Keep `--no-sync` in that environment so the installed CPU wheel is reused instead
of being re-resolved against the deployment CUDA index (uv's PyTorch integration,
automatic backend selection). The frontend job uses Node.js 22 and runs `npm ci`,
`npm run lint`, `npm test` and `npm run build` in `web/`. Checks that need real
services and hardware are not part of this offline flow and must be run
explicitly. The CUDA version baseline is described in `tests/README.md`.

### Clearing past work items

1. `.scratch/` is local only (in `.gitignore`, never pushed). Its specs, tickets,
   prototypes, screenshots and soak JSON are evidence, not implied to-dos. The
   tracked versions up to commit `b2b610b` remain in git history
   (`git show b2b610b:.scratch/<path>`).
2. Record the final state of every past work item in its ticket or spec:
   delivered, superseded, blocked, or kept as a baseline. Keep evidence that still
   supports a release claim and link it from the current work item.
3. Move stale experiment artifacts out of active feature directories only after
   the maintainer confirms the exact paths and retention needs. Tracked files must
   not link to `.scratch/`; copy results that support a release claim into
   `docs/` or an ADR.
4. `docs/project/project-status.md` records only completed, reproducibly verified
   capabilities. Do not promote local prototypes or benchmarks that were not re-run
   to the current baseline.
5. When a work item is superseded, add a short note pointing to its replacement;
   do not erase its licensing, benchmark or decision history.
6. `docs/` holds only maintained local references (project status, ADRs, agent
   notes). One-off implementation prompts and task specs go in `.scratch/`; after
   delivery, record lasting decisions as an ADR and remove the prompt instead of
   leaving a stale copy in `docs/`.

### Release handoff

1. Run the branding and third-party audit; retained upstream names need a source
   and must not become user-visible product branding.
2. Check the distributed profile's settings and external artifacts against
   `THIRD_PARTY_NOTICES.md` (software stack and source attribution audit).
3. Do not modify the root `LICENSE`; keep applicable notices, and classify every
   changed source file before modifying attribution headers.
4. Record the final verification results in `docs/project/project-status.md` or the
   relevant ADR, and update the project status only after every gate passes.

Branding and third-party audit:

```bash
git grep -n -I -E 'Linly-Talker-Stream|Linly_Talker_Stream|linly-talker|Kedreamix|kedreamix'
git grep -n -I -E 'Wav2Lip|MuseTalk|LiveTalking|Whisper|FunASR|TalkingGaussian|ER-NeRF'
```

Upstream names are expected in `NOTICE`, `THIRD_PARTY_NOTICES.md`, README
citations and inherited-source attribution. Only current UI titles, package
metadata, product descriptions and user-visible prompts must use Nova Avatar; the
third-party engine names need not reach zero matches.

Release checklist:

- Legal: `LICENSE` and `NOTICE` exist; Kedreamix, LiveTalking (where applicable)
  and MuseTalk MIT attribution are kept; modified inherited source carries a
  change notice; no Wav2Lip integration is bundled, and its
  **Research / Non-commercial** restriction record stays in
  `THIRD_PARTY_NOTICES.md`; no third-party model is described as Apache-2.0.
- Branding: the user-visible product name is Nova Avatar; package slugs are
  `nova-avatar` and `nova-avatar-web`; the repository URL is correct; the old
  brand does not appear in the current UI.
- Runtime: on the chosen distribution profile, actually verify backend startup,
  frontend build, WebRTC connection, microphone, VAD, STT, LLM, TTS, MuseTalk,
  barge-in, playback commit, subtitle lifecycle and runtime settings.
