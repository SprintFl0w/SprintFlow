# EDITIONS — Multi-Vertical Architecture (2026-12)

SprintFlow's core (streams, chat, calls, tasks, scheduling, SSO) is a
**horizontal platform**. Editions are **vertical modules** that sit on top of
it, each packaged as a self-contained `domain/` module, activated by feature
gates, and composed per-deployment by Templates. One codebase, many products:

```
                     ┌────────────────────────────────────┐
  TEMPLATES          │  vanilla │ default │ enterprise │   │  classroom │ crm │ helpdesk │
  (presets: which    └──────────┴─────────┴────────────┴───┴──────┴─────┴──────────┘
   modules are ON)        │          │                  │
                         ▼          ▼                  ▼
  MODULES   ┌─────────────────────────────────────────────────────────┐
  (domain/  │ classroom │ crm │ helpdesk │ payroll │ timesheet │ voice │
   pkgs)    └─────────────────────────────────────────────────────────┘
                         │
                         ▼
  CORE      ┌─────────────────────────────────────────────────────────┐
  (shared)  │ streams · chat · calls(LiveKit) · tasks · scheduling ·  │
            │ SSO/authentik · DMs · files · notifications · agents    │
            └─────────────────────────────────────────────────────────┘
```

**A fork is never the answer.** Payroll, timesheet and voice already prove a
vertical can live inside the core as a gated module. Editions are that same
pattern, formalized.

---

## 1. The Edition Module Contract (what every vertical must obey)

These rules are what keep N verticals from breaking each other or the core.
They are enforced by review, not by magic.

1. **One gate, one evaluator.** Each edition gets `domain/<ed>/policy.py`
   (knobs in `system_setting['<ed>']`) + `guards.py`
   (`<ed>_feature_gate`). Controllers: `guards = [<ed>_feature_gate]`.
   Frontend: every mount behind `featureFlags.isEnabled("<ed>")`.
   When the gate is off, the module must be *invisible and inert* — routes
   403, UI hidden, jobs refuse, migrations still apply (schema is harmless
   dead weight).

2. **Additive schema only.** Own tables in `domain/<ed>/models/`, FKs
   *pointing at* core entities (`stream_id`, `user_id`, `topic_id`).
   **Never** ALTER a core table, never add columns to
   `stream`/`topic`/`user_account`. Side tables only.
   Every new table: `sa_orm_sentinel` column (else 500s).

3. **Own serializers, own channels.** Edition payloads ride edition
   endpoints and edition-prefixed WS events (`classroom.session.started`).
   A core serializer growing an edition field is the smell that a module
   is leaking — the day `StreamResponse` carries `crm_pipeline_id`,
   the architecture has failed.

4. **Templates activate modules.** `TEMPLATE_PRESETS` (app/lib/templates.py)
   gains per-edition entries. The existing
   apply-template-first-then-overrides PATCH ordering means a deployment
   can pick `"classroom"` and then customize knobs — no redeploy.

5. **Core-first question.** Before building any new edition feature, check
   the core reuse map (§3). If >60% isn't already there, the edition is
   over-scoped or the core needs a *generic* extension first (see §5
   "Core extensions before edition sprawl").

---

## 2. Edition Registry (the roadmap)

Each edition: what it reuses, what's genuinely new, template preset, and
build order. Effort: S <1wk, M 1-3wk, L 3-6wk (module + frontend slice).

| Edition | Concept | Core reuse (highlights) | Genuinely new | Effort |
|---|---|---|---|---|
| **classroom** | Live-call-first teaching: streams=classes, calls=lessons | calls/LiveKit (roster, recording, transcript, AI summary), timesheet check-in→attendance, scheduling→timetable, PollCard→quiz, DMs→private Q&A, teams→sections, authentik groups→rosters, points→participation | session object, attendance ledger, role-gated publish (students muted), hand-raise, breakouts, quiz engine + own score ledger, post-class auto-package | L |
| **helpdesk** | Support desk: tickets, SLAs, agents | streams=intake queues, topics=tickets (status/priority/assignee native), scheduling=escalations, notifications, files, calls→support calls, agents→canned replies/auto-triage, tags, custom statuses, webhooks | SLA policy engine (response/resolution clocks), ticket SLA state machine, customer portal (external identities!), CSAT capture, queue routing rules | M-L |
| **crm** | Sales pipeline: leads, deals, contact timeline | contacts↔users, streams=accounts, topics=follow-ups, scheduling=reminders, DMs=rep↔manager, files=attachments, transcripts→call notes, webhooks=inbound leads | deal/pipeline objects, contact entity (non-user!), pipeline stages w/ weights, revenue reporting, email-in/-out sync (new channel) | L |
| **agency/PM+** | Client billing: time → invoices | timesheet entries (native), payroll→payees, streams=clients, tasks=billable work | invoice generator (PDF via fpdf2 — exists), rate cards, budgets, client portal | M |
| **clinic** (later) | Appointments + records | scheduling=appointments, files=records (encrypted-at-rest pattern exists), calls=telehealth | consent forms, appointment types, records access policy (compliance-grade) | L+ |

**Sequencing rule:** one edition *in flight* at a time; land it, template it,
then start the next. The contract (§1) makes "off" safe; it does not make
"half-built" safe.

---

## 3. Classroom Edition — the detailed plan

### Personas → existing roles

| Persona | Existing role | New capability |
|---|---|---|
| Lecturer | stream owner / call host | full publish, spotlight, mute-all, quiz launch, attendance |
| TA | team admin | breakout lead, partial host powers |
| Student | subscriber | ask-to-unmute, hand-raise, poll answers; publish **denied** by default |
| Guardian (later) | external read-only | attendance + recording access |

### Module skeleton

```
domain/classroom/
  policy.py          # knobs: system_setting['classroom']
                     #   recording_consent_required, late_grace_minutes,
                     #   allow_student_dm, timezone, attendance_source
  guards.py          # classroom_feature_gate
  models/
    _class_session.py    # ClassSession: stream_id, starts_at, ends_at,
                         #   recurrence, status(scheduled|live|ended|archived),
                         #   recording_attachment_id, summary_message_id
    _attendance.py       # Attendance: session_id, user_id, joined_at, left_at
                         #   (derived from call participant tracking)
    _quiz.py             # Quiz(session_id), QuizQuestion(prompt, options_json,
                         #   correct_idx, points), QuizAttempt(question_id,
                         #   student_id, answer_idx, score, answered_at)
    _score_ledger.py     # APPEND-ONLY gradebook: session_id, student_id,
                         #   points, reason, graded_at — corrections are NEW rows
  controllers/       # ClassController, QuizController, AttendanceController
  services/
    sessions.py      # lifecycle cron: open room early, ring subscribers,
                     #   flip recording, end→auto-package
    quizzes.py       # grading, ledger writes (transactional, idempotent)
    packaging.py     # recording+transcript+summary+attendance → one post
  jobs.py            # SAQ: session_open_soon, session_archive, quiz_timeout
```

### Key design decisions

- **Q&A privacy = DMs, not new messaging.** `topic_type="dm"` between
  lecturer and student with a course-context side table
  (`classroom_qa(dm_topic_id, stream_id, session_id)`). The DM privacy
  model (participant-scoped, stranger-404) already guarantees exactly the
  privacy asked for. Renders as "Question · Lecture 7".
- **Score ledger is append-only** and NEVER touches the gamification
  `points` (participation currency ≠ academic record). Different retention,
  immutability and reporting needs.
- **Attendance rides the call stack.** Join/leave events already exist
  (participant tracking); persist spans, compute duration, late-with-grace.
- **Role-gated publish** reuses the LiveKit `canPublishSources` mechanism
  (already server-enforced) — students join with `canPublishSources: []`;
  ask-to-unmute flips it via the join endpoint.
- **Timetable = scheduling module.** Recurring `ClassSession` rows; SAQ
  cron handles open/ring/record/archive. No new scheduler.

### Build order (MVP → differentiators)

1. `domain/classroom` skeleton: sessions + attendance + gate + template
   preset — proves the contract end-to-end (≈1wk)
2. Role-gated publish + hand-raise + mute-all/spotlight (≈1wk)
3. Quiz engine + own score ledger + in-call quiz UI (≈2wk)
4. Private Q&A (DM w/ context) (≈3d)
5. Post-class auto-package (recording→stream post) (≈3d)
6. Breakouts, guardian portal, SIS import — after the above earns its keep

### Template preset

```python
"classroom": TemplatePreset(
    features={"timesheet": True, "points": True, "payroll": False,
              "classroom": True},
    sprints_disabled=False,       # weekly units optional but on
    extra={"edition": "classroom", "attendance_source": "calls",
           "allow_student_dm": False},
)
```

---

## 4. Helpdesk Edition — pre-design notes (build AFTER classroom lands)

- **Tickets are topics.** Custom status workflow per queue (existing
  `stream.statuses`) + `ticket` topic type. Intake = inbound webhook →
  topic in queue stream (webhooks module exists).
- **The genuinely new engine = SLA clocks.** `helpdesk_sla(queue_id,
  first_response_mins, resolution_mins)`; SAQ job ticks clocks, fires
  escalations (notifications module). Pause on "waiting on customer".
- **Customer portal is the hard part**: external identities. Authentik
  can host external users, or a tokenized magic-link portal (404-house-style
  access). Decide before building.
- Reuse: canned replies = agent tools; triage = Sprinty agent with a
  classification tool; CSAT = poll on ticket close.

## 5. CRM Edition — pre-design notes

- **Contacts are NOT users.** The moment you model contacts as
  `user_account`, you've entangled auth with CRM data. New
  `crm_contact` entity (name, email, phone, company, owner).
  `crm_deal(contact_id, pipeline_stage, value, expected_close)`.
- Pipelines = ordered stages with probability weights; reporting is a
  SQL rollup, no new infra.
- Email in/out is the biggest new surface (a channel, like the Zulip shim
  that exists) — scope it as its own sub-project.

## 6. Core extensions needed BEFORE edition sprawl

These are generic (not edition-specific) and unlock 3+ editions; build them
into the core when the first edition demands them:

1. **Per-stream edition config** — read `system_setting['<ed>']` with a
   stream-level override. Unblocks "multiple courses/desks/accounts per
   deployment" without real multi-tenancy. (Do with classroom.)
2. **External participants** — non-user identities that can join a call /
   see a limited portal (helpdesk customers, guardians, CRM contacts).
   The riskiest shared piece; design once, reuse thrice.
3. **Webhook inbound router** — generic rule-based inbound → stream/topic
   (helpdesk intake, CRM leads, classroom LTI). The webhooks module exists;
   generalize it.
4. **PDF/report generation pattern** — payroll's fpdf2 pattern generalized
   (invoices, transcripts, attendance sheets).

---

## 7. Delivery process per edition (the SprintFlow house rules apply)

1. Goal + worktree per edition (`.wt-<edition>`), tracked like any feature.
2. Contract review before code: which core tables does it touch? (answer
   must be "none").
3. Migrations with `sa_orm_sentinel`; hermetic tests per module
   (`src/py/tests/unit/test_<ed>_*.py`).
4. Container test cycle — each edition gets its own disposable compose
   stack before merge.
5. Template preset + AGENTS.md contract section land WITH the module.
6. Gate defaults OFF everywhere until the deployment opts in.
