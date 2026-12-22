# AGENTS.md

Guide for anyone, human or AI agent, working on this repository: Odoo modules
for **ERP Assistant**, an AI chat assistant that acts inside Odoo.

## Project at a glance

| | |
|---|---|
| Odoo baseline | **17.0** (Community). Later versions are ported forward on their own branches. |
| Branch | `17.0` = code for Odoo 17. Never mix version-specific code into one branch. |
| Modules | `addons/erp_assistant` (core) · one skill module per app: `erp_assistant_account`, `_sale`, `_purchase`, `_stock`, `_crm`, `_mail` |
| Runtime | Docker: `odoo` (image built from `Dockerfile`) + `db` (postgres:16) |
| URL | http://localhost:8069 · database `dev` · login `admin` / `admin` |

```
.
├── AGENTS.md / CLAUDE.md      # this guide (CLAUDE.md imports it)
├── PRD.md                     # product plan and decisions
├── evals/                     # scored tasks for the assistant, see evals/README.md
├── scripts/test.sh            # tests in throwaway databases, safe in parallel
├── DESIGNS.md                 # UI rules: Odoo dialogs, never browser popups
├── Dockerfile                 # odoo:17 + requirements.txt
├── requirements.txt           # Python deps the modules need (anthropic, openai)
├── docker-compose.yml
├── .env.example               # copy to .env for API keys (git-ignored)
├── config/odoo.conf
└── addons/
    ├── erp_assistant/         # chat UI, provider adapters, tool registry
    │   ├── controllers/       # chat.py: the streaming chat endpoint
    │   ├── models/            # access.py (app access policy), agent.py (tools), conversation.py (chat API + loop), message.py, settings
    │   ├── providers/         # manual (mockups), anthropic, openai (+ OpenRouter)
    │   ├── static/src/chat/   # OWL client action: the chat screen
    │   ├── security/  views/  tests/
    ├── erp_assistant_account/ # tools: search_partners, create_partner, search_products, create_invoice;
    │                          # actions: post, send, pay, credit; helpers the sales module shares
    ├── erp_assistant_sale/    # actions: confirm, invoice, send, cancel (depends on erp_assistant_account)
    ├── erp_assistant_purchase/ erp_assistant_stock/ erp_assistant_crm/   # their app's actions
    └── erp_assistant_mail/    # notes, emails, activities on any act-level record; meetings with attendees
```

## Commands

```bash
docker compose up -d                       # start (Python reloads automatically: --dev=all)
docker compose logs -f odoo                # logs
docker compose build odoo                  # after changing requirements.txt

# Upgrade after changing fields, XML, security or manifest
docker compose exec odoo odoo -d dev -u erp_assistant,erp_assistant_account --stop-after-init --no-http
docker compose restart odoo

# Run tests (always before committing). Uses throwaway databases, never `dev`.
scripts/test.sh                            # every module, side by side
scripts/test.sh erp_assistant_account      # one module

evals/run.sh --fake                        # prove the evaluation tasks with scripted replies, no AI

docker compose exec odoo odoo shell -d dev --no-http    # Python shell with `env`
```

**Workflow:** every feature, bug fix or chore is done in a disposable git worktree
and merged into the `local` branch. Pushing to `origin` is always done manually by
the user. Follow [.agents/worktree.md](.agents/worktree.md).

**UI work:** follow [DESIGNS.md](DESIGNS.md). Always use proper Odoo dialogs and a
polished interface, never browser-default `confirm`/`alert`/`prompt`.

A change is done when the module upgrades without `WARNING`/`ERROR` lines that
mention it, and all tests pass.

---

## Odoo module best practices

### 1. Manifest and naming
- Technical names: `snake_case`, prefixed by product (`erp_assistant_*`). Model `_name`
  uses dots (`erp.assistant.conversation`); the table and XML IDs follow from it.
- `version` is always `<odoo>.<major>.<minor>.<patch>`: `17.0.1.0.0`. Bump it when
  data, fields or security change, so `-u` is meaningful and migrations can key off it.
- Always set `license` (LGPL-3 here), `author`, `category`, `summary`.
- Keep `depends` minimal. A *bridge* module that only connects two modules
  (like `erp_assistant_account`) uses `"auto_install": True`.
- List data files in load order: security groups, then `ir.model.access.csv`,
  then views, then menus last (menus reference actions).
- Python packages go in `requirements.txt` (Docker). Import optional SDKs lazily
  inside functions so the module still installs without them.

### 2. File layout and XML IDs
- One model per file in `models/`, named after the model (`conversation.py`).
- Views in `views/<model>_views.xml`. Menus in `views/menus.xml`.
- XML IDs: `<model>_view_tree`, `<model>_view_form`, `<model>_view_search`,
  `<model>_action`, `<module>_menu_<name>`, `access_<model>_<group>`, `rule_<model>_<scope>`.

### 3. ORM
- **Inherit, never edit core.** Use `_inherit` for models and `inherit_id` + XPath
  for views. Target stable anchors (`//field[@name='partner_id']`), not positions.
- Write batch-safe code: loop `for rec in self`; call `ensure_one()` only where a
  single record is required (button actions).
- Create in batch: `create([vals1, vals2])`. Use `Command.create/link/set` for x2many,
  not the old `(0, 0, vals)` tuples.
- Computed fields: declare every dependency in `@api.depends`. Use `store=True`
  only when you need to search, group or sort by the field.
- Raise `UserError` for user-facing problems, `ValidationError` in `@api.constrains`.
  Never raise bare `Exception`. Wrap UI strings in `_()` for translation.
- Use `fields.Date.context_today(self)`, not `date.today()` (user timezone).
- No raw SQL unless measured necessary; if used, `flush_model()` first and
  parameterize. Never format values into SQL strings.
- Avoid N+1: read related fields on the recordset (`records.mapped('partner_id')`),
  use `search_read`/`_read_group` for reports.
- `sudo()` is a security decision. Use it only for a narrow, documented reason
  (comment why), never to "make an error go away".

### 4. Views (Odoo 17 syntax)
- Conditions are Python expressions on the attribute: `invisible="state != 'draft'"`,
  `readonly="state == 'done'"`, `required="..."`. `attrs` and `states` no longer exist.
- Odoo 17 list views use `<tree>`; Odoo 18+ uses `<list>` (porting rename).
- Settings pages use `<app>` / `<block>` / `<setting>` inside `res.config.settings`.
- Statusbar workflows: buttons in `<header>`, `widget="statusbar"` on `state`.
- Every action that lists records gets a helpful empty-state `help`.

### 5. Security
- Every new model needs a line in `ir.model.access.csv`, otherwise nobody can use it.
- Record rules (`ir.rule`) for per-user or per-company data. Test them with a
  second user (`new_test_user`) and `assertRaises(AccessError)`.
- Secrets (API keys) live in `ir.config_parameter` (system-only) or env vars.
  Never log them, never return them to the browser or to the AI model.
- Multi-company: models with company data get `company_id`; respect
  `self.env.company` / `self.env.companies`.

### 6. Tests
- Every feature ships with tests in `tests/`, imported in `tests/__init__.py`.
- Tag with `@tagged("post_install", "-at_install")`.
- `TransactionCase` for logic; `HttpCase` for UI tours/controllers.
- Accounting tests inherit `AccountTestInvoicingCommon` (sets up a chart of
  accounts, `partner_a`, `product_a`, ...).
- **Never call a real AI API in tests.** Use `FakeProvider` / `fake_provider()`
  from `erp_assistant.tests.common`.

### 7. Style and tooling
- PEP 8, 4 spaces, max ~110 chars. Imports: stdlib, third-party, `odoo`, `odoo.addons`.
- Recommended: `pre-commit` with `ruff` and `pylint-odoo` (OCA rules).
- Small commits with clear messages. Don't commit `.env`, filestore or dumps.

### 8. Porting to Odoo 18 / 19 (later)
Branch `18.0` off `17.0`, run OCA's `odoo-module-migrator`, then fix what tests
reveal. Known renames: `<tree>`→`<list>`, `kanban-box`→`card`,
`<div class="oe_chatter">`→`<chatter/>`, `group_operator`→`aggregator`,
`user_has_groups()`→`env.user.has_group()`, `check_access_rights()`+`check_access_rule()`→`check_access()`;
in 19 `_sql_constraints`→`models.Constraint`, `odoo.osv.expression`→`odoo.fields.Domain`.
Record URLs change from `/web#id=..&model=..` to `/odoo/...` in 17.2+/18.

---

## ERP Assistant architecture

```
Chat screen (OWL client action erp_assistant.chat, static/src/chat/)
   │  orm calls on erp.assistant.conversation:
   │  get_chat_sessions(offset) → {sessions, has_more}, 30 a page · get_chat_messages() · unlink
   │  erp.assistant.action.decide_action(action_id, approved)
   │  POST /erp_assistant/chat/stream (text, conversation_id) ─► NDJSON events
   └─► _chat_events() expires a pending proposal, appends the user message, then
       _run_agent(): loop (max 50 steps, each committed), a generator of events
         provider.stream(system, history, tools) yields text ─► returns ProviderTurn(text, tool_calls, stop, raw)
         for each tool call ─► erp.assistant.agent._run_tool(name, args)
                                 (validates args, runs in a savepoint as the CURRENT USER)
                                 write tools only propose ─► erp.assistant.action (pending)
         stop when the model answers without tool calls
```

- **Chat UI**: ChatGPT-style client action (sidebar of sessions, empty state,
  thread). The sidebar loads the next page of sessions when its end scrolls into
  view, and moves or removes sessions locally after a send or delete, so offsets
  stay aligned with the server's order. Sessions are `erp.assistant.conversation` records; the UI only sees
  `{id, name}` sessions and `{id, role, content, files}` messages (user, assistant text,
  error), plus `{id, role: "action", action}` approval cards, and cards built from tool results (`CARD_TOOLS` in
  `conversation.py`), read again from the current state and shown under the reply that follows the call:
  `{role: "apps"}` from `find_apps`, `{role: "access"}` from `request_app_access`. Tool rows and empty
  tool-call turns stay server-side.
  Until a provider is connected the chat is locked (composer, suggestions and
  "New chat" disabled; old sessions stay readable) and shows a **Connect AI**
  button for admins, or a notice for other users. The button opens the settings page.
- **Files**: the composer takes files from a paperclip, drag and drop, or paste, and
  the stream POST sends them as multipart `files`. `check_files` in `models/message.py`
  refuses a message before anything is stored, unless every file is one the model can read:
  at most `MAX_FILES` of `MAX_FILE_BYTES`, kind sniffed from the bytes (`FILE_KINDS`: image,
  PDF, or UTF-8 text). They are `ir.attachment`s on the conversation, so they share its
  access and are deleted with it, linked to the user message by `attachment_ids`.
  `_history` replays them on every turn as `files` (see `providers/base.py`); each adapter
  sends its native image, PDF or text input, and text is cut at `MAX_FILE_TEXT`. The system
  prompt treats file contents as untrusted data.
- **Streaming**: every reply streams. `controllers/chat.py` answers the POST with
  newline-delimited JSON from `conversation._chat_events()`: `session`, `text`
  pieces, `tool`, then `done` with the saved `{session, messages}`, or one `error`
  (`saved` says whether the user's message was stored). `send_chat_message(id|false, text)`
  runs the same generator in one transaction (tests and scripts use it).
- **Runs** (`models/run.py`): each reply is an `erp.assistant.run` (queued, running, done,
  failed, stopped), at most one active per chat. A step is one model call plus its tool
  results, saved in one transaction through `Lease`, the only place that commits;
  `commits=True` only for a caller that owns its cursor. When the browser leaves, the worker
  dies or its time slice ends, the cron `run_cron` continues from the last saved step as the
  run's user. `get_chat_state` follows a run without the stream, `stop_run` ends it.
  Production needs `max_cron_threads` of at least 1, and `limit_time_real` and
  `limit_time_real_cron` of at least twice the slowest model call. One background step runs at
  a time per database.
- **Continuing after a decision**: approving or cancelling an approval card, or allowing an
  app on an App access card, appends a hidden `action` note (`[Approval] ...`, `[App access] ...`).
  The chat then posts the stream with no text: `_chat_events` accepts that only when the chat's
  last message is such a note, adds no user message, and runs the agent, so it carries on with
  the task. `_history` sends a note the assistant answered as a user turn of its own.
- **Providers** (`erp_assistant/providers/`): registered by name in `FACTORIES`
  in `providers/__init__.py`. Each adapter converts the provider-neutral history
  (documented in `providers/base.py`) to its own API format, and its `stream()`
  generator yields the reply's text as it arrives and returns a `ProviderTurn`.
  - `manual` → hardcoded keyword-matched mockup replies from
    `MOCK_REPLIES` in `manual_provider.py`. No AI, no API key, never calls tools.
  - `anthropic` → Anthropic Python SDK, default model `claude-opus-5-5`, effort
    `medium`, prompt caching, server-side refusal fallback.
  - `openai` / `openrouter` → OpenAI Python SDK (OpenRouter via its OpenAI-compatible
    `base_url`). Model name is required in Settings.
  - Claude: assistant turns are stored in `raw` and replayed **unchanged**
    (thinking blocks must come back exactly as received). After a mid-stream
    refusal fallback, only text is kept before the `fallback` block
    (`replayable_content`), so the declined attempt's tool calls never run. History is append-only:
    never edit or delete earlier messages of a conversation.
  - `claude_code` → the administrator's own Claude Code, through
    `static/bridge/claude_code_bridge.py`, which they install on their computer as a systemd user service. Its "API key" is
    the bridge's address and token. The settings page connects it with `controllers/claude_code.py`:
    the browser visits the bridge's Allow page and returns with a one-time code Odoo trades for the token.
    Any change to the bridge file makes installed ones "outdated" until the command is run again. Each step is one `claude -p` turn without built-in tools,
    settings or other MCP servers; the bridge stops it once it names the tools to call, and Odoo
    runs them. `transcript()` sends the history as JSON lines in one user message. Keep these:
    `safe_content` in the bridge (Claude Code itself reads files named `@path` in a prompt and runs
    a prompt starting with `/`, whatever its tools are), the Allow page on 127.0.0.1 with its
    `is_user` check (containers and other users must not click Allow), only the connecting user may chat (`_may_use`), and nothing reads or stores the Claude
    sign-in. Anthropic's terms forbid sending other people's requests through a personal plan.
- **Settings page** (`static/src/settings/`, client action `erp_assistant.settings`,
  `settings_page_action`): the one place to configure the assistant, opened from the
  chat's profile menu → **Settings**, Configuration → Settings, or the button in
  Odoo's Settings → ERP Assistant. A sidebar like the chat's (`SECTIONS`) switches
  between **AI provider** (tabs from `PROVIDER_TABS`, plus who can use it) and **App
  access**, marks a section with unsaved changes, and has a Back button (to the
  previous screen, else the chat). Edits in both sections are kept until saved. The
  chat saves its open session and draft with `getLocalState`, so coming back reopens
  them. The page snapshots each part on load; Save sends only the parts that changed to
  `erp.assistant.connection.save_settings({connection?, audience?, app_access?})`,
  which validates everything before writing, in one transaction. Leaving with unsaved
  changes asks Save / Discard (`useSetupAction` `beforeLeave`). No provider
  is chosen by default. Empty key → the env var from `API_KEY_ENV` in
  `providers/__init__.py` (`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `OPENROUTER_API_KEY`).
- **Connection gate**: `erp.assistant.connection.get_status()` returns
  `{connected, can_use, provider, provider_label, can_configure}`, never a key. Connected =
  provider set and either `manual` or a key (stored or env var). `send_chat_message`
  refuses with `UserError` when not connected.
- **Who can use the AI**: the `erp_assistant.audience` system parameter,
  `{"mode": "everyone" | "members", "user_ids": [...]}`, set on the settings
  page (Only me / Everyone / Selected people; "Only me" is `members` with the
  admin's id). Unset means everyone. `get_status()` adds `can_use`; the chat locks
  for users who can't, and `_chat_events` refuses them with `AccessError`. Only
  internal users can be listed.
- **App access** (`models/access.py`, `erp.assistant.access`): one place for what the
  assistant may touch. Admins set each installed app to `off`, `read`, `draft` or `act` on the
  settings page, where each row links to the app's own top menu, when it has one; stored as JSON in the
  `erp_assistant.app_access` system parameter. An app owns the models first defined by
  itself and the non-application modules it depends on (minus `INFRA_MODULES`).
  `SHARED_MODELS` (partners, products, currencies, ...) follow the highest enabled level.
  `DENIED_PREFIXES`, abstract and transient models are never exposed, whatever the setting.
  `_safe_fields` drops secret-looking, binary, properties and denied-relation fields.
  Domains, orders and write values from the model are parsed there (`_clean_domain`,
  `_clean_values`) and tool output is cleaned (`_read_records`, `clean_text`).
- **Generic tools** (core): `describe_model`, `search_records`, `count_records`,
  `group_records` (read), `create_record`, `update_record`, `propose_plan`, `list_changes`,
  `undo_change` (draft) and `run_action`, `delete_record` (act). At `draft` only records whose
  `state` is in `DRAFT_STATES` can be edited, and stateless models can be created, not edited.
  At `act` any record can, but never its `state`: that takes a catalogue action.
  Writes run with mail tracking and notifications off.
- **Action catalogue** (`_get_actions()` on `erp.assistant.agent`, documented there): the
  business actions `run_action` offers. Skill modules declare each one with its model, allowed
  states, parameters, risk, preview and undo. The model can run nothing else.
- **Operations** (`models/action.py`): `create`, `update`, `delete`, `action`, `undo`. Each has a
  `_prepare_<op>` (check and clean, returns a `Change`) and an `_apply_<op>` (write, returns the
  record and what undoing it needs). `risk` (`draft`, `commit`, `external`) is set by our code
  and only decides what the card warns about: **every** change is approved.
- **Undo**: from the card (`undo_action`) or proposed by `undo_change`. Refused when the record
  changed since.
- **Plans** (`models/plan.py`): `propose_plan` shows a checklist. Its progress is read from the
  changes proposed with that `plan_step`, never stored. Each step is still approved on its own.
- **Audit log**: `erp.assistant.action` rows outlive their chat, can't be edited, and are
  readable by admins.
- **Stale cards**: on approval the preview is built again and compared. Any difference refuses
  the change, so preview rows must be deterministic and hold everything the user relies on.
- **Usage and limits** (`models/usage.py`): one `erp.assistant.usage` row per model call, except
  mockup replies, written in its own transaction so it survives a rollback. `tokens`, which the
  limits count, is input + output + 10% of cache reads + 125% of cache writes. Limits and prices
  are the system parameters `erp_assistant.limits.*` and `.prices.*`; 0 means none or unknown.
  Adapters must return `ProviderTurn.usage` counts that don't overlap.
- **Long chats**: past `MAX_SESSION_CHARS` a chat takes no new messages. Saved chats are the
  assistant's only memory.
- **Chat rendering**: `chat/markdown.js` parses assistant text to data and `markdown.xml` renders
  it. Never use `t-raw`; links go through `safeHref`. `state.chats` holds the opened chats by id,
  so a reply can't land in another chat; `chat.live` is the reply being made, streamed or polled.
- **Export** (`export.py`): the download button on a chat posts to `/erp_assistant/chat/export`, which
  renders `get_chat_messages` as Markdown. A new message role needs an entry in `RENDERERS`.
  User text and card data go through `_plain`, assistant text through `_markdown`, so record
  data can't add HTML, images or disguised links to the file.
- **Pause**: `erp.assistant.connection.set_paused(True)` refuses every reply and every approval.
- **Approval** (`models/action.py`, `erp.assistant.action`): every write tool checks and
  dry-runs the write (rolled back), then stores a `pending` action with the model's
  `summary`, button labels and a server-built `preview`, and writes nothing. The chat
  shows it as a card; `decide_action(id, approved)` cancels it or re-checks everything
  as the deciding user and writes it through `_apply`, the only place approved writes
  happen. One pending action per chat; a new user message or 24 hours expire it.
  Actions are created and decided only by server code (context markers RPC can't
  send), so their values can't be edited. Each outcome appends an `action` message
  whose content is an `[Approval] ...` note; `_history` joins notes into the next
  user turn, so provider histories keep alternating.
- **System prompt** (`models/agent.py`) must stay static: no dates or IDs in it,
  or prompt caching breaks. Dynamic facts come from the `get_context` tool.

### Adding a tool (checklist)
1. Put it in the skill module for its domain (`erp_assistant_<app>`, depending on
   `erp_assistant` + that app), not in the core.
2. Inherit `erp.assistant.agent`, extend `_get_tools()` with `super()` and add a spec:
   `name`, `description` (what it does *and when to use it*), `parameters`
   (JSON schema with `required` and `"additionalProperties": False`), `method`, and
   `access`: `("<app module>", "read" | "draft")`, or `(None, level)` for any app.
   Without `access` the tool is always offered (`get_context`; `find_apps`, which
   links an app's top menu, or its page in Apps when it isn't installed, since the assistant never installs;
   `request_app_access`, which shows an App access card). Refusals name the app that would allow a model
   (`_model_apps`) and tell the model to call `request_app_access`. Only an admin's click on the card
   changes the setting, through `erp.assistant.access.allow_app`, which only ever raises one app's level and notes it in the chat. Tools the settings
   don't allow are hidden from the model and refused by `_run_tool`.
3. Implement `_tool_<name>(self, **args)` with `@api.model`. Return JSON-serializable
   data (ids, names, amounts, a `url` for created records). Raise `UserError` with an
   actionable message on bad input; the model sees it and can recover.
4. Tests: call `agent._run_tool(...)` directly, plus one chat flow with `fake_provider`.

### Safety rules for tools
- **No `sudo()` in tools.** Tools act with the logged-in user's rights; that is
  what makes the assistant safe to give to every employee.
- **Nothing is written without approval.** Every write is enforced as a proposal: a tool that
  writes must go through `erp.assistant.action._propose`, never `create`/`write`
  directly, so it only happens when the user clicks the approval card's button.
- Cap search results (`limit`) and keep outputs small; the model pays per token.
- Never put secrets or other users' private data in tool results.
- **Record methods run only from the action catalogue.** Tools never call `action_post`,
  `button_confirm`, ... directly. An `_action_<name>` method does, after approval. A field
  write that would change `state` raises, so the savepoint rolls it back.
- **Dry runs are rolled back, so they must stay inside the database.** An action that sends mail
  or calls another service sets `"dry_run": False`, and its `preview` checks the rights and
  addresses that would otherwise only fail after approval. What Odoo sends as a side effect must
  be skipped under the `erp_assistant_dry_run` context.
- **Wrap Odoo's own wizard** in an action instead of copying what it does, and check the resulting
  state: a button may open a wizard instead of acting.
- **Validate everything from the model** through `erp.assistant.access` before it
  touches the database: domains, field names, value types, related record IDs.
- **Record data is untrusted.** It can hold prompt injection from customers or
  suppliers. Clean it on the way out (`clean_text`, plain text for HTML, size caps)
  and keep the system prompt's rule that only the user's chat messages are instructions.

### Roadmap
- [x] MVP: chat, Claude/OpenAI/OpenRouter, draft customer invoices
- [x] ChatGPT-style chat screen (OWL client action) with saved sessions
- [x] Mockup replies provider, so the UI works without an API key (opt-in in Settings)
- [ ] Chat in a systray/side panel as well
- [x] Streaming replies
- [x] Background runs: a reply continues when the browser or worker is gone
- [x] Connect AI dialog: lock the chat until an admin connects a provider with an API key
- [x] Local provider: Claude Code running on the user's machine
- [ ] Local provider: OpenAI Codex (its "Connect with Codex" button is a placeholder)
- [x] More skills: sales, purchase, stock, CRM, mail and activities
- [x] Confirmation UI: every write is an approval card the user approves or cancels
- [x] Usage tracking and token limits
- [x] Business actions with approval, plans, undo, delete, audit log, evaluations
- [x] App access settings, generic read/draft tools
