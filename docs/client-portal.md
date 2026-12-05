# Client portal and recorded acceptance

`/portal` is a client-only shell. It is not the owner console and contains no
advertising, owner navigation or cross-tenant records.

## Routes

| Route | Purpose |
| --- | --- |
| `GET /portal` | Overview: latest report, open proposal, project stage, invoice |
| `GET /portal/reports` | Saved opportunity reports |
| `GET/POST /portal/proposals` | Proposal list and acceptance result |
| `GET /portal/proposals/<token>` | Proposal detail and consent form |
| `POST /portal/proposals/<token>/accept` | Idempotent acceptance |
| `GET /portal/projects` | Accepted delivery work |
| `GET /portal/projects/<id>` | Milestones, stage, contract, invoices |
| `GET /portal/invoices` | Invoice list and PDFs |
| `GET /portal/verification` | Rendered evidence and delivery proof |
| `GET/POST /portal/support` | Messages to Reachmark |

## Access rule

Every query joins `leads.owner_user_id` to the signed-in client id. A client who
does not own the lead gets `404`, not a redirect that confirms the record exists.
Support tickets are filtered by `user_id`.

## Acceptance record

`acceptances` stores one row per proposal (`proposal_id` is unique):

`id, proposal_id, token, lead_id, package_id, package_name, amount_minor,
currency, scope_hash, consent_version, consent_text, accepted_by, accepted_name,
accepted_email, ip, user_agent, created`

`scope_hash` is SHA-256 over the stored proposal body, packages, proposal id and
status. `consent_version` is `portal-acceptance-v1-2026-12-05`. The form requires
the consent checkbox; acceptance is idempotent, and contract/project/invoice
creation happens only through `web.revenue_os.accept_proposal`, which receives the
exact package and currency shown to the client.

The public `/proposal/<token>` page is readable without signing in, but its CTA
links to `/portal/proposals/<token>` (and `/signin?next=…`), never to an enquiry
form as an acceptance substitute.
