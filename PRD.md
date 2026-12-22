# PRD: ERP Assistant, all of Odoo in one chat

| | |
|---|---|
| Status | **Draft, waiting for decisions** in [section 11](#11-decisions-to-approve) |
| Date | 2026-12-22 |
| Baseline | Odoo 17.0 Community |
| Related | [AGENTS.md](AGENTS.md) (architecture, safety rules) · [DESIGNS.md](DESIGNS.md) (UI rules) |

## 1. Vision

**You say what you want. Odoo gets it done, in front of you, and you stay in control.**

Today people learn menus, forms, filters and wizards to run their business. With ERP
Assistant the chat is the interface: ask, see live Odoo data in the reply, approve,
done. The assistant plans the work, carries it across apps, keeps going in the
background, and comes back when it needs a decision.

> **You:** Deco Addict accepted the quote. Handle it.
>
> **Assistant:** Here is the plan: ① confirm order S00042, ② create the invoice
> ($4,200.00), ③ post it, ④ email it to the customer. &nbsp; **[Approve plan]** **[Change]** **[Cancel]**
>
> *Steps tick off live. Step 4 shows the email and asks once more before sending.*

### What "fully agentic" means here

1. **Plans**: turns a goal into steps across apps, not one tool call at a time.
2. **Acts**: confirms, posts, sends and schedules, not only drafts.
3. **Checks itself**: reads the result after each step, and recovers or stops.
4. **Keeps working**: runs long jobs in the background and on a schedule.
5. **Remembers**: knows how this company and this user like things done.
6. **Knows its limits**: asks before anything risky, and can undo what is undoable.

## 2. Where we are

| Works today | What stops it from being "all of Odoo" |
|---|---|
| Streaming chat, saved sessions, file input (images, PDF, text) | Plain-text replies; no tables, charts or live records |
| Claude, OpenAI, OpenRouter | No usage or cost tracking |
| Generic read tools and drafts across apps | **Draft is the maximum**: can't confirm, post, send or schedule |
| Approval card for every write, dry-run first | One pending change per chat, so a multi-step job needs many round trips |
| Continues after a decision | At most 10 steps, only while the browser waits; one transaction for the whole reply |
| App access per app: off, read, draft | No level above draft |
| Invoicing skill | No skills for Sales, Purchase, Inventory, CRM, HR |
| Full-screen chat | Not available beside the record you are working on |

## 3. Who it is for

- **Business owner**: "How are we doing, and what needs me today?"
- **Salesperson, accountant, buyer, warehouse worker**: their daily flow without the clicks.
- **Occasional user**: requests leave or logs an expense without learning Odoo.
- **Administrator**: decides what the assistant may do, and can see everything it did.

## 4. Showcase scenarios

These are the product. A release is good when its scenarios work end to end.

| # | The user says | What happens |
|---|---|---|
| S1 | "Deco Addict accepted, handle it" | Quote → order → invoice → email, one plan |
| S2 | *Drops 12 supplier PDFs* "Enter these" | 12 draft bills matched to vendors and purchase orders; only the 2 mismatches are raised |
| S3 | "Who owes us money? Chase them" | Live aged list, then a reminder drafted per customer in their language, reviewed as one batch |
| S4 | "Why did margin drop last month?" | Investigates across sales, costs and discounts; answers with a chart and the records behind it |
| S5 | "Every Monday at 8, send me a sales briefing" | Creates a routine, shows its first run now |
| S6 | "Are we going to run out of anything?" | Compares stock, demand and lead times; proposes purchase orders |
| S7 | *On a customer form* "Summarize this and book a follow-up Thursday" | Side panel knows the record; summary plus a scheduled activity |
| S8 | "Undo that" | Shows what can and can't be reversed, then reverses it |
| S9 | *Drops a price list* "Update our prices from this" | Maps columns, shows old → new per product, applies in one approval |

## 5. Features

**P0** = the vision fails without it · **P1** = makes it great · **P2** = later.

### A. Act: from drafts to done

| ID | Feature | Done when | Pri |
|---|---|---|---|
| A1 | **Action catalogue.** Each skill declares the business actions it offers (confirm order, post invoice, send email, ...) with allowed states, risk class, preview and undo. | The assistant can run declared actions only, never an arbitrary method | P0 |
| A2 | **"Act" access level** above `draft` in App access | An admin can enable it per app; existing installs stay at their current level | P0 |
| A3 | **Plans.** One card with several steps; later steps can use earlier results. | S1 runs from one approved plan. A step that differs from what was approved pauses the plan | P0 |
| A4 | **Live progress**: steps tick off, with links to each record | A failed step says what was done, what wasn't, and offers retry, change or stop | P0 |
| A5 | **Undo**: restores previous values or runs the declared reverse action | Undo is offered only where it is real; refused if the record changed since | P0 |
| A6 | **Audit log**: who asked, what was approved, before and after, model used | An admin can filter by user, app and date; nobody can edit it | P0 |
| A7 | **Batches**: one change over many records | Approve all, deselect rows, or open exceptions; one bad row doesn't lose the rest | P1 |
| A8 | **Editable cards**: change a quantity or date on the card before approving | The edited values go through the same checks | P1 |

### B. See: Odoo inside the chat

| ID | Feature | Done when | Pri |
|---|---|---|---|
| B1 | **Rich replies**: formatted text, tables, record links | Content is sanitized; no raw HTML from the model is rendered | P0 |
| B2 | **Live Odoo views in the reply**: list, form, kanban, graph, pivot, calendar | "Show overdue invoices" gives a real, clickable list that obeys the user's rights | P0 |
| B3 | **Side panel on every screen**, aware of the open record or list | S7 works without naming the customer | P0 |
| B4 | **Answers show their work**: numbers open the records behind them | Every total can be opened as a filtered list | P1 |
| B5 | **Reports and exports**: PDF, XLSX | "Send me this as Excel" returns a file in the chat | P1 |
| B6 | **Chat as home screen**: daily briefing, pending approvals, suggestions | Each user can switch it on; normal menus stay one click away | P1 |
| B7 | **Ask from the command palette** (Ctrl+K) and slash commands | A question typed there opens in the chat | P1 |
| B8 | **Pin to dashboard**: keep an answer as a live tile | Tiles refresh without calling the AI | P2 |
| B9 | **Voice input** | Hold to talk, review the text, send | P2 |

### C. Run: work that continues without you

| ID | Feature | Done when | Pri |
|---|---|---|---|
| C1 | **Background runs**: close the tab, the work continues | Reconnecting shows live progress; Stop works at any step; a restart never repeats a finished step | P0 |
| C2 | **Approval inbox**: everything waiting for me, across chats | Approve or cancel from one place, with an Odoo notification | P0 |
| C3 | **Routines**: scheduled tasks written in plain language | S5 works; each has an owner, history, pause and a cost limit | P1 |
| C4 | **Triggers**: "when a bill over $5,000 arrives, check it against the PO" | Runs once per event, never in a loop caused by its own changes | P1 |
| C5 | **Proactive suggestions**: late deliveries, overdue invoices, stale quotes | Opt-in, dismissible, and quiet when nothing matters | P2 |
| C6 | **Hand-off**: send a proposal to a colleague to approve | The colleague's own rights apply | P2 |

### D. Know: it learns how you work

| ID | Feature | Done when | Pri |
|---|---|---|---|
| D1 | **Playbooks**: company procedures in plain language ("new customers pay 50% up front") | An admin edits them; the assistant loads the relevant one and says which it used | P1 |
| D2 | **Memory** per user and per company | Every memory can be seen, edited and deleted; never holds secrets | P1 |
| D3 | **Spreadsheet and CSV import** with column mapping and duplicate checks | S9 works; the whole file is processed, not only the part the model reads | P1 |
| D4 | **Search across documents** attached to records | Answers cite the file; only files the user can open | P2 |
| D5 | **Long chats stay sharp**: older turns are condensed for the model | The visible history never changes | P1 |

### E. Cover: every app

| ID | Skill | Highlights | Pri |
|---|---|---|---|
| E1 | Sales | Quote, confirm, invoice, follow up | P0 |
| E2 | Accounting | Bills from PDF, post, reminders, reconciliation suggestions | P0 |
| E3 | Contacts, calendar and activities | Clean up duplicates, book meetings, schedule follow-ups | P0 |
| E4 | Purchase and Inventory | Replenish, receive, trace, transfer | P1 |
| E5 | CRM | Qualify leads, next step, pipeline review | P1 |
| E6 | HR, Expenses, Time Off | Request leave, expense from a receipt photo, candidate screening support (a person decides) | P1 |
| E7 | Project and Manufacturing | Tasks, timesheets, production orders | P2 |
| E8 | **Builder** (admins only): custom fields, views, automations, users, app installation | A separate module, always previewed, never automatic | P2 |

Apps without a skill, including third-party ones, keep the generic read and draft tools.

### F. Reach and platform

| ID | Feature | Pri |
|---|---|---|
| F1 | **Usage and budgets**: tokens and cost per user, chat and routine, with hard limits | P0 |
| F2 | **Kill switch**: one click stops every run and routine | P0 |
| F3 | **Evaluation suite**: realistic tasks scored on the final database state, per model | P0 |
| F4 | Model choice per kind of work: a fast model for simple lookups | P1 |
| F5 | Chat from Odoo Discuss and email | P1 |
| F6 | WhatsApp and Telegram | P2 |
| F7 | MCP: use these tools from Claude or ChatGPT, and connect outside tools here | P2 |
| F8 | Local Claude Code and Codex providers (already on the roadmap) | P2 |

## 6. Control model

Autonomy is only acceptable if it is predictable. Two settings combine:
**what an app allows** (`off` → `read` → `draft` → `act`) and **how risky the action is**.

| Risk | Examples | Default behavior |
|---|---|---|
| **R0 Read** | Search, report, explain | Runs freely |
| **R1 Easily undone** | Create or edit a draft, schedule an activity | Approve; an admin may allow automatic |
| **R2 Commits the business** | Confirm an order, post an invoice | Approve, alone or within a plan |
| **R3 Leaves Odoo or can't be undone** | Send email, register a payment, validate a delivery | Asks at that step, even inside an approved plan |
| **R4 Never** | Read credentials, change its own permissions or limits, bypass access rights | Refused, whatever the settings |

The class belongs to the action *in context*. Posting an invoice is normally R2, but
R3 where the journal is locked by hashing or posting transmits an e-invoice.

Rules that never bend:

- It acts **as the user**, with that user's rights. No `sudo()` in tools.
- Risk is set by our code, **never by the model**.
- What you approve is exactly what runs. If the data changed, it asks again.
- Text in records, emails and files is **data, not instructions**. It can't grant
  approval, and a playbook or memory can't be written from it without the user.
- Unattended runs never get more freedom than the same user in the chat.

## 7. What changes technically

| Today | Needed | Why |
|---|---|---|
| Tools never call record methods | Declared actions only (A1), run through `erp.assistant.action` | Replaces a rule in AGENTS.md; keeps one place where writes happen |
| `operation` is create or update | Add `action`, plus plans with ordered steps | A3 |
| Dry-run by savepoint, then rollback | Dry-run only actions marked safe for it; others get a computed preview | Rollback can't take back an API call or an email already sent |
| Reply saved whole or not at all | A run record, committed after each step, with a key against repeats | C1; a real action can't be "forgotten" by a later error |
| Loop inside the web request | Loop in a background worker, progress over Odoo's bus | C1. Needs production worker and time-limit guidance |
| Buttons that open wizards | Each skill wraps its wizard (payment, invoicing) as one action | Transient models stay closed to the model |
| Static system prompt | Stays static; playbooks and memory load through tools | Keeps prompt caching |
| History replayed in full, never edited | Condense for the model while keeping the stored history | D5; must respect providers that need turns replayed unchanged |
| Files: image, PDF, text | Add XLSX, and server-side row processing | D3 |

**Prototype first:** B2 (embedding Odoo's own views in the chat) and C1 (background
runs) carry the most uncertainty. Build a throwaway version of each before committing
to the design.

## 8. Releases

Each release is usable and sellable on its own.

| Release | Theme | Contents | Proof |
|---|---|---|---|
| **1. Act** | It finishes the job | A1–A6, B1, C1, E1–E3 (core actions), F1–F3 | S1, S8 |
| **2. See** | Odoo lives in the chat | B2–B5, B7, A8, C2 | S4, S7 |
| **3. Run** | It works while you don't | A7, C3, C4, D3, E2 in full (bills from PDF) | S2, S3, S5, S9 |
| **4. Know and cover** | It knows your company | D1, D2, D5, E4–E6, B6, F4, F5 | S6 |
| **5. Everywhere** | Beyond Odoo's screen | The P2 features, Builder last | Set when planned |

## 9. How we measure success

Targets are proposals; confirm them once the evaluation suite gives a baseline.

| Measure | Target |
|---|---|
| Showcase tasks finished correctly in the evaluation suite | ≥ 90% |
| Actions run without the approval they required | **0** |
| Prompt-injection tests that cause a write | **0** |
| Proposals approved without changes | ≥ 80% |
| First visible response | < 3 seconds |
| Weekly active users among those allowed | ≥ 50% after a month |
| Cost per finished task | Tracked from release 1, limit set from real data |

## 10. Risks and non-goals

| Risk | Answer |
|---|---|
| Wrong action on real books | Risk classes, exact previews, undo, audit log |
| Prompt injection from an invoice or email | R3 always asks; injection cases in the evaluation suite |
| People approve without reading | Ask less often but clearly; highlight amounts, recipients and what can't be undone |
| Cost surprises | Hard budgets, cheaper models for simple work, step limits |
| Weak models misbehave | Publish a tested-model list from the evaluation suite |
| Customer data goes to an AI provider | Say so when connecting; per-app access; local providers later |
| Two runs change the same record | Re-check just before writing; stop on conflict |

**Not planned:** replacing Odoo's normal screens, training our own model, giving legal
or tax advice, automatic hiring decisions, or features that need Odoo Enterprise.

## 11. Decisions to approve

**★** marks the recommendation. Answer like `1A, 2A, 3B`, or "approve all ★".

1. **How far may it go?**
   - **A ★** Do real actions (confirm, post, send), with approval - A
   - **B** Stay at drafts only
2. **How do approvals work for multi-step jobs?** B
   - **A ★** Approve the plan once; risky steps (R3) ask again
   - **B** Approve every step
   - **C** Approve the plan once, including risky steps
3. **Can anything run without approval?** B
   - **A ★** Only easily undone actions (R1), if an admin switches it on
   - **B** Never
   - **C** Also business commitments (R2), under an amount limit the admin sets
4. **May it delete records?** B
   - **A ★** Only drafts it created itself, with approval; otherwise cancel or archive
   - **B** Any record the user could delete, with approval
   - **C** Never
5. **May it configure Odoo** (fields, users, installing apps)? (yes but depending on the user's privilege + approval)
   - **A ★** Later, as a separate admin-only Builder module
   - **B** Never
   - **C** In release 1
6. **Which apps come first?** A, B, C
   - **A ★** Sales, Accounting, Contacts and calendar
   - **B** Purchase and Inventory first
   - **C** CRM first
7. **Where does the chat live?** A
   - **A ★** Full screen plus a side panel everywhere; as home screen if the user chooses
   - **B** Home screen for everyone by default
   - **C** Full screen only
8. **What runs background work?** A
   - **A ★** Odoo's own scheduler, so there is nothing extra to install
   - **B** The OCA `queue_job` module: stronger queueing, one more dependency
9. **What may scheduled routines do alone?** A
   - **A ★** Read, report, and leave proposals in the approval inbox
   - **B** Also run whatever decision 3 allows
10. **How does it remember things?** (every sessions persisted to the database, use that, or add limit if somehow the session already long enough that prompt cache is not possible)
    - **A ★** It suggests, the user confirms; everything can be viewed and deleted
    - **B** It saves automatically; everything can be viewed and deleted
    - **C** No memory, only admin playbooks
11. **When do outside channels come?** - hold this feature 
    - **A ★** Discuss and email in release 4, WhatsApp and Telegram in release 5
    - **B** WhatsApp or Telegram much earlier
12. **How is it sold?** Everything free (API use themselves)
    - **A ★** Free LGPL core, paid skill modules
    - **B** Everything free, paid support
    - **C** Everything paid
13. **Is the release order right?** A
    - **A ★** Act → See → Run → Know and cover → Everywhere
    - **B** See first: the impressive demo before the deeper actions

Once approved, the answers are recorded here, AGENTS.md safety rules are updated to
match (mainly decisions 1–4), and release 1 is split into tasks.
