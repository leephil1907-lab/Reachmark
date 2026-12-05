# Reachmark repository audit — 5 December 2026

**Repository:** `leephil1907-lab/Reachmark`  
**Commit audited:** `fdb0c8f` (`main`)  
**Live target:** https://reachmarkdigital.xyz  
**Scope:** production correctness, security, multi-tenant isolation, audit-engine depth, the audit → approval → implementation → verification journey, tests, deployment and developer experience.

No application code was changed for this audit. The only file added is this report.

**Limitation:** the sandbox could reach GitHub, npm and PyPI but not `https://reachmarkdigital.xyz`, so deployment behaviour, live headers and current production data were not inspected directly. Production claims below come from code, configuration, CI history and the repository’s own production notes; the live site should be spot-checked once network access allows.

---

## 1. Executive summary

Reachmark is substantially more than a digital-agency brochure. It already contains a discovery layer, website probing, opportunity scoring, a Digital Opportunity Report, prototype/proposal generation, an outreach crew with human approval, invoices, projects, tickets, a Paystack tier system and a private owner console. That is roughly 28,000 lines of Python (52 modules directly under `web/`), 260 routes (210 under `/api/`), 55 templates and 708 tests.

The problem is not missing ambition. The problem is that the **critical operating path is not reliable, and several parts of the platform are visible but not safely usable**:

1. **CI is red on every recent run.** The test harness copies SQLite's internal `sqlite_sequence` table and fails before most tests start. On the audited commit, 541 of 708 tests failed locally from this one defect.
2. **The revenue funnel's terminal actions crash.** Marking an invoice Paid or a project Delivered opens a second SQLite write connection inside an open transaction, waits 20 seconds and returns HTTP 500 (`database is locked`).
3. **A signed-in client can mark their own invoice Paid** (once the lock is fixed) because payment and delivery routes trust "owns the lead" as authority to settle money.
4. **Several "client" endpoints leak other tenants' data**, and any Starter client can overwrite the global price book used for every proposal and contract.
5. **The audit engine only measures one page's raw HTML.** It has no rendering, Core Web Vitals, accessibility scan, security-header review, screenshots or before/after comparison, so most of the eight categories are metadata heuristics rather than demonstrated problems.
6. **There is no real client workspace or acceptance record.** `/dashboard` renders the owner console with the owner nav and AdSense; a proposal's "Accept" button links to the public `/enquire` form, not a signed, auditable acceptance.
7. **The website check inside background discovery is guaranteed to fail**, because it calls session-dependent code outside a request context.

Fix those before adding another public section. The underlying vision is viable; the operating system behind it needs to become trustworthy first.

### Verification performed

- Installed the pinned requirements in a clean virtual environment and ran the full suite.
- Reproduced the CI failure, then excluded `sqlite_%` tables in a scratch copy: **698 passed / 10 failed**. Nine of the ten remaining failures were a Python 3.11 incompatibility in `web/outreach_email.py`; one was a stale magic-link expectation.
- Re-ran with that f-string patched: **707 passed / 1 failed**.
- Measured coverage on the full suite: **70%** overall, but **≈10% for `web/invoices.py`** and **43% for `web/platform.py`**.
- Exercised the live Flask app through its test client for public pages, client dashboard, `/api/state`, `/api/platform/*`, `/api/os/*`, proposal pages and payment/delivery transitions.
- Confirmed the GitHub Actions failure is in the `python -m pytest` step; every recent run on `main` and on the security-fix branches failed there.

---

## 2. Capability scorecard against the eight-priority plan

| Priority | Status | What actually exists | What is missing |
|---|---|---|---|
| 1. Business acquisition engine | **Partial (~65%)** | OpenStreetMap/Google Places discovery, lead scoring, evidence reports, prototypes, proposals, outreach with approvals, CRM notes | No single explicit `Discovered → Audited → Qualified → Contacted → Interested → Proposal → Won` state machine; "qualified" is derived, not a recorded decision; no contact-attempt log; no automatic follow-up cadence |
| 2. Website audit engine | **Partial (~35%)** | HTTPS/status/DNS check, one-page HTML signals, 28 gap labels, evidence text, sample report | No rendered page, Core Web Vitals, mobile screenshot, accessibility (axe/WCAG), security headers, full conversion journey, before/after, severity model, implementation estimate, or findings in the PDF |
| 3. Receptionist + Builder + Crew | **Partial (~60%)** | All three exist; crew has human approval, receipts, guardrails; receptionist captures enquiries; builder creates prototypes | They are not one workflow: receptionist cannot hand a qualified lead into the crew/build queue; builder produces a concept, not an approved implementation plan; no implementation preview beyond the first section |
| 4. Client workspace | **Early (~25%)** | Client accounts, assigned leads, invoices/projects lists, support ticket submission, tiers | No separate client shell; no audit library, proposal acceptance, milestones, messages/threads, verification records, performance reports or approvals; tickets are owner-only to read |
| 5. Conversion measurement | **Early (~15%)** | First-party funnel events, internal pipeline KPIs, post-delivery growth offers | No tracking installed on client sites, no calls/forms/bookings per client, no Search Console/GA4 integration, no before/after cohorts, no monthly outcome report; some metrics are cross-tenant |
| 6. Agency operations centre | **Partial (~55%)** | Owner console, command centre, audit queue, KPIs, tasks/follow-ups, invoices, activity feed, readiness checks | No team roles, no error/log viewer, no backup/uptime status, no support SLA queue, no audit approval queue with ownership |
| 7. Commercial offering | **Partial (~50%)** | Pricing page, three workspace tiers, price book, packages, proposal builder | Services are not packaged as public products with fixed scope/price; audit-to-build is not the primary public funnel; no productised checkout for audits/builds |
| 8. Subscriptions / SaaS account management | **Early (~30%)** | Tier gating, Paystack one-time checkout, 30-day expiry, expiry-warning cron, receipts | No recurring billing, dunning, cancellation, plan change, seats, usage limits, or self-serve subscription screen |

---

## 3. Findings, highest value first

### P0-1. CI is red on every recent commit, and the cause is a test-harness bug

**Where:** `tests/test_app.py:14`, `tests/test_crew.py:38`, `tests/test_operations.py:12` (and every subclass inheriting these `setUp` helpers); `.github/workflows/ci.yml:15`.

**What is wrong:** Each test creates a temporary database by copying every row from `sqlite_master WHERE type='table'`. That set now includes SQLite's internal `sqlite_sequence` table (created by the `AUTOINCREMENT` users table in `web/accounts.py:156`). Re-executing `CREATE TABLE sqlite_sequence...` raises `sqlite3.OperationalError: object name reserved for internal use`, so most tests never reach their assertions.

**Why it matters:** CI is the release gate. Every recent `Test and build` run failed in the pytest step, including the branches that contain security fixes. This blocks safe merging, hides real regressions, and makes the green-check claim in the workflow comment false. It is also the cheapest high-value fix in the repository.

**Evidence:** On the audited commit, `541 failed, 167 passed`. After excluding `sqlite_%` tables in a scratch copy, `698 passed, 10 failed`; after fixing the Python 3.11 f-string, `707 passed, 1 failed`.

**Fix:** Filter `name NOT LIKE 'sqlite_%'` in the helpers (or, better, call `initialize_database` + the feature `ensure_tables` functions to build the test schema). Add a Python 3.11/3.13 matrix, and make the CI test step use `--maxfail=1` so the first real failure is obvious.

---

### P0-2. Marking an invoice Paid or a project Delivered always fails with `database is locked`

**Where:** `web/revenue_os.py:1406-1421` (`mark_invoice_paid`), `web/revenue_os.py:1424-1434` (`mark_delivered`), `log_event` at `web/revenue_os.py:1129-1137`, connection setup at `web/app.py:42-55`.

**What is wrong:** Both functions open `with db() as c`, write invoice/lead/project rows, then call `log_event(db, ...)` *inside that open transaction*. `log_event` opens a second connection and tries to insert into `revenue_events`. SQLite allows only one writer; the second connection waits for `busy_timeout=20000` and then raises. The whole request returns 500 and the writes roll back.

**Why it matters:** This is the end of the sales funnel. Reachmark cannot record that a client paid, cannot move a project to Delivered, cannot create the "Won" lead state, and cannot generate the post-delivery growth offer. The central promise — audit → approval → build → payment → verification — stops at payment.

**Evidence:** `POST /api/os/invoice/<id>/paid` returned HTTP 500 after ~20 seconds with `sqlite3.OperationalError: database is locked`; invoice stayed `Draft`, lead stayed `New`. Same for `/api/os/project/<id>/delivered`.

**Fix:** Move `log_event` (and any other DB helper) outside the `with db()` block, or pass the open connection into `log_event`. Add regression tests for Paid and Delivered, including the rollback state.

---

### P0-3. A client can mark their own invoice Paid and their own project Delivered

**Where:** `web/revenue_os.py:1700-1711` (`os_paid`), `web/revenue_os.py:1713-1724` (`os_delivered`), `web/revenue_os.py:226-235` (`_client_owns_lead`), tier rule at `web/billing.py:86` (`/api/os` is available to Starter clients).

**What is wrong:** The guard is "does this client own the lead?" — not "is this client allowed to settle money or certify delivery?" A Starter client who owns the lead passes the guard. After fixing the lock, `POST /api/os/invoice/<own-id>/paid` succeeds as the client and sets the invoice to Paid and the lead to Won.

**Why it matters:** Revenue integrity. A client can self-certify payment without paying, unlock the Won state, and trigger growth offers. Delivery certification is equally unauditable. This is the kind of defect that survives because there is no test for the money path (see P1-7).

**Evidence:** In a scratch copy with the lock removed, a client session returned `{"ok": true, "status": "Paid"}` and the database changed `invoices.status` to `Paid`, `leads.stage` to `Won`.

**Fix:** Make `os_paid` and `os_delivered` owner-only (or require an owner session *and* an explicit confirmation record). If clients must accept a proposal, that is a separate consent endpoint (P0-7), not a payment endpoint. Keep payment settlement tied to a verified provider webhook or an owner action.

---

### P0-4. Cross-tenant data leaks and a globally writable price book

**Where:**
- `/api/platform/prices` write: `web/platform.py:966-1001` — any Starter client can `UPDATE` the single newest `price_books` row.
- `/api/platform/market`: `web/platform.py:1015-1019` — returns every inbound brief's name, email, city and need to any signed-in client.
- `delivery_snapshot`: `web/platform.py:568-586`, exposed at `web/platform.py:1006` — does not apply the owner filter and returns all projects and paid-invoice counts.
- `outcome_metrics` breakdowns: `web/revenue_os.py:1528-1539` — `by_source`, `by_city`, `by_industry` have no owner filter.
- `/api/state`: `web/app.py:444-451` — clients receive the global `enquiry_count` and the owner's sender settings.

**Why it matters:** Reachmark sells private workspaces. One tenant can see another tenant's inbound leads and project names, and can corrupt the price book that drives every proposal, contract and invoice. This is both a confidentiality breach and a commercial-integrity failure.

**Evidence:** As a Starter client with no owner session, `GET /api/platform/market` returned `private@x.test` and the private brief text. `POST /api/platform/prices` replaced the global book with `{"id":"basic","name":"Hacked","amount":1}`. `GET /api/state` returned `enquiry_count: 3` while the client owned zero enquiries.

**Fix:** Add `owner_user_id` to price books and scope reads/writes to the owner (or make the price book owner-only); add `WHERE owner_user_id=?` to brief/project/invoice/breakdown queries; return only the client's own enquiry count. Add multi-tenant tests that assert *empty* results, not just 403s.

---

### P0-5. SSRF is still possible through Scout redirect chains

**Where:** `agents/agent_scout.py:158-162` (`requests.get(..., allow_redirects=True)` inside `read_public_pages`), compared with the per-hop check in `web/web_probe.py:24-55` and the pinned-IP implementation in `web/services.py:130-141`.

**What is wrong:** The initial URL is checked by `_public_host`, but `read_public_pages` then lets `requests` follow redirects automatically. A public host can redirect to `http://169.254.169.254/`, a private RFC1918 address or an internal service. The response body is read and parsed for contact details.

**Why it matters:** This is a classic cloud metadata/internal-network SSRF, reachable through public business websites that the crew reads. The repository already contains a correct pattern (redirect-by-redirect validation and IP pinning); the Scout path does not use it. Open PR #25 describes and fixes this, but it is unmerged.

**Fix:** Follow redirects manually with `allow_redirects=False`, re-run `_public_host` on every `Location` hop, cap hops, and pin the resolved IP for the connection. Apply the same rule to `robots_allowed`. Merge PR #25 after re-running it against the current `main`.

---

### P0-6. The audit engine is a one-page HTML check, not the eight-category business report in the brief

**Where:** `web/services.py:120-160` (reachability only), `web/web_probe.py:57-190` (single fetch, raw HTML, heuristic signals), `agents/agent_auditor.py:48-108` (stores signals/gaps), `web/opportunity.py:477-486` (report builder), `templates/opportunity-report.html` (presentation), `web/documents.py:99-103` (audit PDF).

**What is missing against the requested categories:**

| Category | What the code does today | What is absent |
|---|---|---|
| Performance | TTFB > 2.5 s, HTML byte count | Core Web Vitals, Lighthouse/field data, resource weight, render-blocking assets, image dimensions |
| SEO | Title, meta description, H1 count, JSON-LD presence | Indexability, canonical, robots, sitemap, broken internal links beyond six HEAD requests, structured-data validity, search performance |
| Mobile | `<meta viewport>` presence | Actual mobile rendering, tap targets, horizontal overflow, font sizes, mobile screenshot |
| Security | HTTPS, mixed-content `<img>`/`<link>`, server header | HSTS, CSP, frame protection, cookie flags, TLS, exposed admin paths, vulnerable libraries |
| Accessibility | `lang`, image alt counts | WCAG/axe scan, contrast, focus order, keyboard traps, form labels, ARIA |
| Conversion | Tel/mailto/form/booking keyword presence | Filled-form test, CTA visibility, journey from landing to enquiry, click-to-call tracking |
| Content | Word count, stale copyright | Message clarity, trust signals, service coverage, proof, pricing transparency |
| UX | None | Navigation, page depth, dead ends, screenshots of key pages, before/after |

**Why it matters:** The user-facing promise is "identify problems it can actually demonstrate." A third of the current checks are metadata heuristics, not demonstrated business problems. There are no screenshots or rendered evidence, and the PDF export at `web/documents.py:99-103` contains listing/source/status/review sections — **not the leaks at all**. A prospect cannot receive the report that the sales page describes.

**Also:** the default report path never measures the live site. `build_report(..., observe_live=False)` is used by `advance_to_proposal` (`web/revenue_os.py:1276`), `/api/opportunity/lead/<lid>` (`web/opportunity.py:740`), and onboarding (`web/onboard.py:69`). If no prior `site_audits` row exists, the report can contain zero leaks and a generic score, even for a listed website.

**Fix, in order:**
1. Make the report run a real observation by default (or block "generate report" until a measured audit exists), and label reports that have no live observation.
2. Add a Playwright audit worker: desktop + mobile screenshots, console errors, failed requests, DOM/CTA/form inventory, viewport overflow, tap-target checks, and axe-core accessibility results.
3. Add Lighthouse/CWV collection (or Playwright performance timings plus field-free lab metrics), security headers, TLS and cookie checks.
4. Store evidence artifacts (screenshot paths, timestamps, HTTP headers, HTML hash) and render them in the report.
5. Add severity, business impact, recommended fix, effort/scope and a before/after section to the report model.
6. Make the PDF export the **full** report, not a listing summary.

This is the strongest product differentiator, and the repository already has the evidence discipline and the report shell to build on.

---

### P0-7. There is no real client workspace or auditable acceptance/consent step

**Where:** `web/app.py:283-290` (`/dashboard` renders `index.html` with `client_view=True`), `templates/index.html:5-20` (owner nav, 16 `<h1>` elements, AdSense sidebar), `templates/proposal-doc.html:101` (Accept links to `/enquire`), `web/revenue_os.py:1337-1404` (`accept_proposal` creates contract/project/invoice without a consent record), `web/tickets.py:72-82` (client cannot list their own tickets).

**What is wrong:** "Client workspace" is the owner console with a client session. Clients see "AI crew", "Lead directory", invoices, the platform section, AdSense and owner settings; most APIs then return 403/402. The proposal page's only action is a generic enquiry link, so there is no record of *who* accepted *which* version, at *what* price, with *which* scope. `accept_proposal` can be called repeatedly for the same draft proposal and creates a new contract, project and invoice each time. Tickets can be created by clients but only listed by the owner.

**Why it matters:** This is the gap the brief correctly identifies: the journey from branded audit to client approval, implementation and verification is not established. Without an acceptance record, Reachmark cannot prove consent, cannot safely start implementation, and cannot show a client their own audit/proposal/milestone history.

**Fix:** Build client routes separately from the owner shell (`/portal`, `/portal/reports`, `/portal/proposals/<token>`, `/portal/projects`, `/portal/support`). Add an `acceptances` table with proposal version, package, amount, currency, scope hash, acceptor identity, timestamp, IP/user agent and a typed confirmation; make acceptance idempotent. Show the client only their reports, projects, invoices, messages and verification records. Remove AdSense and owner nav from authenticated workspaces.

---

### P1-1. Background discovery with "check websites" always fails

**Where:** `web/app.py:544-576` (`run_job`), `web/app.py:601-604` (`save_audit`), `web/app.py:68-74` (`lead`/`client_owner`).

**What is wrong:** `run_job` executes in a plain `threading.Thread` without a Flask request context. When `check_websites` is true it calls `save_audit`, which calls `lead()`, which calls `client_owner()`, which reads `session`. Outside a request that raises `RuntimeError: Working outside of request context`. The outer exception handler marks the whole job `failed`.

**Why it matters:** The "discover businesses and check their websites" workflow is a headline feature. It silently cannot audit any site in the background; users see a failed job after discovery.

**Fix:** Pass the owner id into `save_audit`, or make `lead()` accept an explicit owner and avoid `session` in background code. Add a test that starts a job with `check_websites=True` and asserts at least one audit row is written.

---

### P1-2. Prices are stored in minor units but displayed and labelled as whole units

**Where:** `web/platform.py:976-983` (API requires minor units), `static/moat.js:96` (placeholder says "Amount in whole units"), `templates/proposal-doc.html:61`, `templates/opportunity-report.html:163` (raw `pack.amount` rendered), `static/os.js:57` (raw amount).

**What is wrong:** The owner is told to enter whole units, the API interprets the number as minor units, the proposal shows the raw integer, and `accept_proposal` copies it into `amount_minor`. A price of 250,000 NGN entered as `250000` displays as `250000` and becomes ₦2,500.00 in the contract/invoice; a price entered as `2500` becomes ₦25.00. Both are commercially dangerous.

**Why it matters:** Quotes and invoices are money. A 100× underquote or an unformatted "250000" on a client proposal destroys trust and can create an unenforceable contract.

**Fix:** Store minor units consistently, label the field explicitly (`Amount in kobo/cents`), parse with the existing `money_minor` helper, and format every display with currency and precision (reuse `web/operations.py:money` or `web/documents.amount`). Add tests for USD (2 decimals) and JPY (0 decimals).

---

### P1-3. The app requires Python 3.12+ but advertises 3.10+, and one module is syntactically invalid on 3.11

**Where:** `web/outreach_email.py:176-185` (backslash inside an f-string expression), `Dockerfile:1` (`python:3.13-slim`), `docs/project-manual.md:13` ("Python 3.10+"), `.github/workflows/ci.yml:8` (3.13 only), no `pyproject.toml`/`requires-python`.

**What is wrong:** `build_outreach_email` cannot even be imported on Python 3.11; a backslash inside the f-string expression is only legal from 3.12 (PEP 701). The docs say 3.10+, and CI never checks another version, so a contributor on 3.11 gets a hard `SyntaxError` with no explanation. Nine tests fail for this reason alone after the test-harness fix.

**Why it matters:** Onboarding and reproducibility. A new contributor following the README/docs cannot run the test suite or the outreach path.

**Fix:** Hoist the conditional unsubscribe markup into a variable before the f-string (a one-line change works on 3.10+), or declare `requires-python = ">=3.12"` and test 3.12/3.13 in CI. Update the manual.

---

### P1-4. Account deletion and export do not match the privacy policy

**Where:** `web/accounts.py:627-641` (`close_account` only sets `is_active=0`), `web/accounts.py:597-625` (`export_account` omits leads, payments, enquiries, messages), `templates/privacy.html:34` ("export or close their account ... which removes the account record").

**What is wrong:** Closing an account does not delete the user row, the leads they own, invoices, payments or enquiries; it only deactivates login. The export excludes most of that data. The privacy policy says the account record is removed.

**Why it matters:** NDPA/GDPR-style rights and basic trust. A client cannot actually exercise deletion or obtain a complete copy of their data, and the public policy overstates what the product does.

**Fix:** Either implement a real erasure job (anonymise/delete owned records, retain only legally required invoice records with a documented basis) and include all categories in the export, or change the policy to describe deactivation accurately and provide a manual request path. Add an integration test for close → login denied → data removed/retained as specified.

---

### P1-5. Conversion measurement is not connected to client websites

**Where:** `web/funnel.py` (first-party site events only), `web/revenue_os.py:1507-1588` (`outcome_metrics`), `web/app.py:258` and `web/enquiries.py:33` (different hard-coded GA4 IDs: `G-3T3SXLG2XT` vs `G-CPSB1EDNFE`), `web/receptionist.py:542` (`G-3T3SXLG2XT`), `web/security.py` CSP.

**What is wrong:** Reachmark measures its own visits/enquiries, not the client's website outcomes. There is no first-party tracking snippet for client sites, no GA4/Search Console OAuth read, no form/booking/call event ingestion, no before/after cohorts and no monthly outcome report. On the public site, two different default GA4 properties are injected depending on the page, fracturing analytics. Google Analytics and AdSense load without a consent gate.

**Why it matters:** The platform promises measurable conversion improvements, but it cannot currently evidence them. Conflicting property IDs mean the data it does collect may be incomplete. Consent-free analytics/advertising is a compliance risk in the EU and increasingly in Nigeria.

**Fix:** Add a lightweight first-party event endpoint and embeddable snippet (or GA4 Measurement Protocol) for client sites; connect Search Console and GA4 via OAuth for read-only reporting; store `before_window`/`after_window` metrics per project; generate a monthly client report from stored rows only. Unify the GA ID via one setting. Add a consent banner before any non-essential tag loads.

---

### P1-6. AI cost controls are process-wide, and the public receptionist shares them

**Where:** `web/ai_provider.py:40` (`USAGE` global), `web/ai_provider.py:139-149` (`budget_remaining`), `web/receptionist.py:116-140` (LLM rephrasing), `web/ai_provider.py:100` (`if choice in (...) or True:`), `web/receptionist.py:179-181`.

**What is wrong:** `CREW_LLM_BUDGET` is documented as a per-crew-run limit, but `USAGE` is a module-level counter that is never reset. After 12 calls in the life of the process, every LLM call fails until restart. Public receptionist chats consume the same budget as internal crew work. The provider resolver has a dead `or True` and will silently send an unknown provider value down the OpenAI path. Receptionist output is only checked for new numbers and a short banned-phrase list, so a prompt-injected visitor can get the public front desk to assert a false non-numeric claim.

**Why it matters:** Cost control and brand safety. A modest amount of public chat can disable the paid AI crew, while a malicious visitor can make the public receptionist say things the business never approved.

**Fix:** Reset counters per crew run, keep receptionist and crew budgets separate, enforce per-IP/per-tenant quotas, remove `or True` and raise on unknown providers, and validate rephrased answers against the approved answer's facts (or disable LLM phrasing on the public desk until validation is stronger).

---

### P1-7. Subscriptions are one-time 30-day charges, not a SaaS billing system

**Where:** `web/billing.py:1-8` (design note: one verified payment = 30 days), `web/billing.py:213-460` (activation, callback, webhook, expiry cron), `web/billing.py:320-361` (checkout), `templates/pricing.html`.

**What is wrong:** There is no recurring plan/subscription object, no automatic renewal, no dunning, no cancellation, no plan change, no proration, no seats/usage limits and no self-serve billing portal. A monthly user must manually pay again every 30 days; when the tier expires, access silently drops. The annual price (`$190` vs `$19 × 12 = $228`) is presented but not tied to a subscription.

**Why it matters:** The brief's priority 8 (subscriptions/account management) cannot be delivered on a one-shot payment model. Recurring revenue and retention depend on renewal, dunning and self-serve control.

**Fix:** Add Paystack plans/subscriptions (or a scheduler that charges a saved authorization), store `subscription_id`, `current_period_end`, `cancel_at_period_end`, `status`, and handle `charge.success`, `subscription.not_renew`, `invoice.payment_failed`. Build `/portal/billing` for plan, payment method, invoices and cancel/resume. Keep the existing one-time path as a fallback.

---

### P1-8. The live deployment has no automated backup or external monitoring

**Where:** `compose.yaml:44-63` (backup sidecar only in Docker Compose), `scripts/backup.py` (restic is optional; heartbeat optional), `PRODUCTION.md:15-31` (explicitly says backups/uptime are unverified), `.github/workflows/deploy.yml` (SSH/VPS path), `scripts/railway-start.sh` (Railway path).

**What is wrong:** Railway runs the app with a volume but not the Compose backup sidecar. Off-site restic copy only happens if `RESTIC_REPOSITORY` is configured; the heartbeat only fires if `BACKUP_HEALTHCHECK_URL` is set. There are two different deployment stories in the repo (Railway and SSH + Docker Compose), and the deploy workflow depends on a green CI that is currently red. A disk loss or bad migration would be unrecoverable from the app's own systems.

**Why it matters:** All leads, audits, proposals, invoices and client accounts live in one SQLite file. Losing it loses the business.

**Fix:** Schedule `scripts/backup.py backup` on Railway (cron/service) with a persistent off-host target, alert on missing `last-success`, and add a restore drill to the release checklist. Pick one deployment path as canonical and mark the other as deprecated. Add a `/admin/health` page that shows backup age, last successful send, queue failures and migration version.

---

### P1-9. The tests miss the paths that are currently broken

**Where:** `web/invoices.py` (≈10% coverage), `web/platform.py` (43.4%), `web/opportunity.py` (59.9%), `web/public_audit.py` (58.0%), `agents/agent_scout.py` (44.0%), `web/google_business.py` (27.8%), `web/agent_tools.py` (38.7%), `web/onboard.py` (19.2%). No coverage gate in `.github/workflows/ci.yml`.

**What is wrong:** The suite is broad (708 tests, 70% line coverage) but avoids the highest-risk modules. There is no test for `mark_invoice_paid`, `mark_delivered`, client self-payment, price-book tenancy, proposal acceptance idempotency, the background audit job, price formatting or the client portal. Stale expectations (`tests/test_app.py:111` expects `/r/`, the code now emits `/preview/`; `tests/test_magic_link.py:84` assumes five requests are allowed) would fail once the harness is fixed.

**Why it matters:** The two P0 money bugs and the P1 background-job bug all survive because the tests never execute those paths. A green suite currently says very little about the product's commercial core.

**Fix:** Add a small "money and tenancy" test module that starts from a client session, exercises paid/delivered/accept, asserts DB state and HTTP codes, and runs as a required CI job. Add a coverage threshold for `web/revenue_os.py`, `web/billing.py`, `web/invoices.py` and `web/platform.py` (start at current levels, ratchet upward). Fix or delete stale tests.

---

### P1-10. Rate limiting trusts a spoofable header, and public endpoints can create CRM records

**Where:** `web/public_audit.py:32-39` (`_client_ip` uses `X-Forwarded-For`), `web/enquiries.py:107` (`request.remote_addr`), `web/receptionist.py:510-530` (fingerprint and 40 messages/hour), `web/security.py:66` (`ProxyFix`).

**What is wrong:** In production `ProxyFix` rewrites `remote_addr` from `X-Forwarded-For`; the code then reads `X-Forwarded-For` again. A caller can rotate the first value and bypass the 8-audits/hour, 30-enquiries/hour and 40-messages/hour limits. The public receptionist creates leads and enquiries from any email typed into the chat, so a visitor can pollute the CRM or impersonate a business contact.

**Why it matters:** Abuse, cost and data quality. The audit endpoint performs outbound HTTP; the receptionist may call an LLM and writes CRM rows. Both are cheap to spam.

**Fix:** Trust forwarding headers only from configured proxy CIDRs (PR #26 does this), rate-limit by a server-derived identity plus a per-target-host cap, verify email ownership before creating a lead from chat, and add a simple proof-of-work/captcha for public audit and receptionist after N requests.

---

### P2-1. Static assets and bundles are heavy, and the performance gate does not gate performance

**Where:** `static/` is 21 MB; `static/screenshots/showcase-wide.png` is 1.07 MB, `static/product/ws-leads.png` is 1.01 MB, `static/screenshots/home-wide.png` is 986 KB; `static/motion-menu.js` is 379 KB and `static/intelligence.js` is 362 KB; `templates/home.html:237-249` has no `srcset`/WebP; `scripts/release_gate.py:8` only fails on accessibility/SEO.

**What is wrong:** The marketing site ships multiple ~1 MB PNGs and two large React bundles (for a menu and an intelligence panel) on a Flask app with no asset compression configuration in the repo. The Lighthouse gate checks only accessibility and SEO, so performance can regress without failing CI.

**Why it matters:** Mobile conversion and Core Web Vitals — the exact problem Reachmark sells against. A slow Reachmark site undermines the audit pitch.

**Fix:** Convert product screenshots to WebP/AVIF at 1×/2×, add `srcset`/`sizes`, lazy-load below the fold, replace the 379 KB menu bundle with small CSS/JS or load it on interaction, enable Brotli/gzip in Caddy/Flask, and add performance budgets (LCP, CLS, total JS) to the release gate.

---

### P2-2. Documentation and environment templates are out of date

**Where:** `README.md:15-17` (calls the app "React" when React only powers the menu/intelligence widgets), `docs/project-manual.md:13` (Python 3.10+), `docs/project-manual.md:24` ("seven agents" while `agents/` has nine), `PRODUCTION.md:74` (Smartsupp while the code uses Tawk), `.env.example` vs. the environment variables the code reads (`PAYSTACK_CALLBACK_URL`, `CRON_SECRET`, `SENTRY_DSN`, `GOOGLE_ANALYTICS_ID`, `GOOGLE_TAG_ID`, `GOOGLE_TAG_MANAGER_ID`, `SECURE_COOKIES`, `ALLOW_CREW_DEMO`, `SMS_PROVIDER_API_KEY`, `WHATSAPP_*`, etc.).

**Why it matters:** A new contributor cannot tell which deployment is real, which Python version to install, which secrets are required, or which integrations are active. This is the highest-leverage documentation fix because the repo already has extensive docs — they just disagree with the code.

**Fix:** Make `README.md` the single source for run/test/deploy; state Python 3.12+ and the exact CI command. Generate the env list from code or add a test that fails when `os.getenv` names are missing from `.env.example`. Remove or mark deprecated Smartsupp references. Correct the agent count and add a table of service ownership.

---

### P2-3. Twenty-seven open PRs and no merge discipline

**Where:** GitHub PR list (27 open, oldest 2026-09-24); branches such as `feat/liquid-glass-render-migration`, `feat/browserbase-owner-report`, `feat/premium-3d-marketing-experience`, `phase2/fix-scout-redirect-ssrf`, `phase2/fix-outreach-tenant-isolation`.

**What is wrong:** Many overlapping redesign/feature branches are open for weeks while `main` is red. Four of them (`#23`–`#26`) are security/compliance fixes that the audit independently confirms. PR #57 (remove CI credential) and #56 (pricing/privacy copy) are drafts. The more branches diverge, the more expensive each merge becomes.

**Why it matters:** Delivery velocity and risk. The most valuable code in the repo may already be written but unmergeable; meanwhile main accumulates defects.

**Fix:** Freeze new feature branches. Merge in this order: test-harness fix → Python compatibility → #25/#26/#24/#23 → money/tenancy fixes → audit engine. Close or rebase the stale redesign branches; keep at most two active feature branches. Add a required CI check and a short PR template with "tested path" and "tenant impact".

---

### P2-4. Security hygiene items worth cleaning while touching the above

- **Hard-coded CI credential:** `.github/workflows/release-gate.yml:18` declares `CI_OWNER_PASSWORD: Reachmark-CI-only-2026!` in plaintext; it is unused. Remove it (PR #23).
- **`/healthz` leaks server paths and release SHA:** `web/app.py:292-301` returns `persist_path` and `release` publicly. Keep `status`/`release` for operators, move the path/writability detail behind owner auth or a private health check.
- **CSP allows `'unsafe-inline'` scripts and styles:** `web/security.py:31-42`. This weakens the XSS protection that the inline-heavy templates rely on. Move inline handlers to files and use nonces/hashes.
- **Missing standard headers:** add `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` and a minimal `Permissions-Policy` in `web/security.py:after_request`.
- **Public tokens have no expiry/revocation:** `/o/<token>`, `/p/<token>`, `/proposal/<token>`, `/r/<token>` are permanent bearer links. Add `expires_at`, a revoke action, and a "last viewed" record.
- **Billing webhook is fine:** signature verification and amount/currency checks in `web/billing.py:376-395` are correctly implemented; keep that pattern when adding subscriptions.

---

### P2-5. No app factory; every module is wired by import-time side effects

**Where:** `web/app.py` (873 lines; 30 `register_*` imports/registrations at `web/app.py:770-825`), `web/app.py:42-55` (module-level `DB` path and connection), tests that import `web.app` and then copy the schema by hand.

**What is wrong:** `web.app` is a single global Flask app created at import time, with a global SQLite path and a global `db()` helper. Every feature module registers routes as an import side effect. Tests cannot build two isolated apps or point at an in-memory database without monkey-patching; they copy table SQL manually, which is how the `sqlite_sequence` fault entered. It also makes the 70% coverage figure harder to trust because import order changes what runs.

**Why it matters:** Maintainability and testability. The current structure makes safe refactoring expensive and is the root cause of several test-harness problems. It also prevents running owner and client surfaces as separate deployments if that becomes desirable.

**Fix:** Introduce `create_app(config)` incrementally: pass `db`, `now`, `log` into `register_*` instead of importing globals, read `DATABASE_PATH` from config, and keep a thin `web/app.py` entry point for WSGI. Move tests onto a `conftest.py` fixture that calls `create_app({'TESTING': True, 'DATABASE_PATH': tmp_path})`. Do not attempt a big-bang rewrite; extract one module per week.

## 4. What is already strong (do not rebuild)

- **Evidence discipline.** The code repeatedly refuses to invent facts, prices or forecasts; `web/opportunity.py`, `web/web_probe.py` and `crew/business.py` are unusually careful. Preserve this as the product's differentiator.
- **Tenant scoping exists in many places.** `web/app.py:lead()`, `web/opportunity._lead`, `web/platform._owner_clause`, `web/isolated` tests and `tests/test_isolation.py` show the right pattern. The defects above are gaps in that pattern, not a missing architecture.
- **Security fundamentals.** Production boot checks (`web/security.py:53-70`), scrypt/PBKDF2 hashing, CSRF, login throttling, CSP, Sentry scrubbing and a real backup script are better than most agency sites.
- **Approval-first crew.** `crew/crew.py` holds outbound items for human approval and keeps a receipt trail. That is the correct foundation for the "keep human approval before implementation" requirement.
- **Commercial objects already exist.** `revenue_opportunities`, `revenue_conversations`, `generated_proposals`, `contracts`, `projects`, `invoices`, `revenue_growth` and the canonical funnel are the right domain model. The next work is making the transitions safe and visible, not inventing a new schema.
- **Test breadth.** 708 tests, browser flows, Lighthouse, Docker boot and a release gate are a serious foundation; they need targeted repair, not replacement.

---

## 5. Recommended implementation order

### 0–3 days — make the system trustworthy

1. Fix the test schema copy; get CI green on `main` (P0-1).
2. Fix the nested-transaction lock in `mark_invoice_paid` and `mark_delivered`; add money tests (P0-2, P1-9).
3. Make `os_paid`/`os_delivered` owner-only or provider-verified (P0-3).
4. Scope `platform`/`metrics` queries and the price book to the owner (P0-4).
5. Merge PR #25 (SSRF), #26 (proxy rate limit), #24 (outreach tenancy), #23 (CI credential) after re-running them (P0-5, P1-10).
6. Fix the Python 3.11 f-string and document Python 3.12+ (P1-3).

### Week 1–2 — make the audit real

7. Run a live observation before a report is generated; label unmeasured reports (P0-6).
8. Add Playwright screenshots + axe + basic CWV + security headers to the audit worker; persist evidence.
9. Add severity, impact, effort and before/after to the report model and template.
10. Make the PDF export the full report (P0-6).

### Week 3–5 — make the client journey real

11. Add `acceptances` with proposal version, scope, price, identity and timestamp; make acceptance idempotent (P0-7).
12. Build `/portal` with reports, proposals, projects, invoices, messages, verification and support; remove owner nav/AdSense.
13. Add client-visible ticket threads and milestone/verification records.
14. Add an implementation checklist and owner approval gate before any build starts.

### Week 6–8 — make outcomes measurable

15. Add first-party client-site event ingestion (form, call, booking, enquiry) and UTM attribution.
16. Connect GA4 and Search Console read-only; build before/after windows per project.
17. Generate a monthly outcome report from stored rows only; no forecasts (P1-5).

### Week 9–12 — make it a SaaS

18. Recurring Paystack plans, dunning, cancellation, plan change, billing portal (P1-7).
19. Package audits/builds/CRO/automation as public products with fixed scope and entry points.
20. Add team roles, error/backup health, queue monitoring and SLA views to the ops centre.
21. Add backup scheduling and restore drills on Railway; pick one deployment path (P1-8).

---

## 6. Design references from the supplied repositories

I read the public READMEs and structure of `MengTo/DesignerNewsApp`, `MengTo/kage`, `MengTo/threeui`, `MengTo/sylva` and `MengTo/Skills`. I did not vendor 200+ MB of third-party code into this repository; the useful material is the pattern, not the source.

- **kage** and **sylva**: single-file static experiences, no build step, no runtime network dependency, explicit reduced-motion paths, and graceful fallback when WebGL is unavailable. Borrow the *motion discipline and fallback strategy*, not the full 3D scene on conversion pages.
- **threeui**: a catalog architecture — shell, browse grid, search, themes, component pages, live renderer, variants and source tabs. That is a strong model for a client-facing "what we will build" preview library and for the audit report's evidence components.
- **DesignerNewsApp**: list/detail reading UX and offline caching. Relevant to the PWA workspace and report reading, less relevant to the marketing site.
- **Skills**: the `no-ai-design-slop` and `image-to-code` playbooks are directly applicable as a design QA gate for the eventual Reachmark redesign. The repo already vendors skills under `skills/vendor/` with licenses; keep attribution and use them as review checklists rather than generating more decorative sections.

For Reachmark specifically: the highest-design-value work is not another animated hero. It is a **report page that looks like evidence** (screenshots, before/after, severity, scope) and a **client portal that looks like an operating system for the engagement**. Those are the surfaces that justify the price.

---

## 7. Bottom line

The product concept is sound and much of the machinery exists. The next milestone is not "more features"; it is **making the existing audit → acceptance → implementation → verification chain correct, private, measurable and demonstrable**. Fix the five P0 defects, merge the four security PRs, then invest in the audit engine and the client portal. Everything else in the brief becomes much easier once that spine is trustworthy.
