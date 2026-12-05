# The free review funnel (live at `/review`)

This is the one public path built specifically to create income: a visitor sends one URL, gets a measured review of their own page, and can ask for a copy. Every request lands in the studio's enquiries inbox with the evidence attached.

It exists so a profile or post link has exactly one job. The homepage now leads with the same free review, while the funnel asks a business owner for the only thing they can give in ten seconds: their website address.

---

## What a visitor does

1. Opens `/review` — headline, one input, one button. No account, no card, no newsletter.
2. Runs the check. The page shows three ranked observations from the public HTML: what was missing, what was measured, and what it means.
3. Optionally enters a name, business and email to keep the review. The link is random and forwardable; contact details never appear in it.
4. Receives the review by email (when SMTP is configured) and a person follows up within two working days.

## What the studio gets

| Artifact | Where it lives | Why it matters |
|---|---|---|
| The lead | `enquiries` table, kind `Website review` | Appears in the same inbox as project enquiries. No new tool to learn. |
| The evidence | `review_scans.payload` | Same measured payload used on the page and in the email. Nothing is re-invented later. |
| A shareable report | `/report/<token>` | Print-ready, `noindex`, expires after 30 days. This is the asset you send in outreach. |
| An owner email | `support@reachmarkdigital.xyz` | Subject: `Website review lead — <host> (<email>)` with findings and the report link. |
| Funnel events | `funnel_events` | `audit_started`, `audit_completed`, `report_viewed`, `enquiry` — all with `surface: review`. |

If SMTP is not configured, both emails are **queued in `mail_outbox`** and the page still returns the report link. The interface never claims a message was sent when it was not.

---

Profile fields, Q&As, twelve weekly posts and ten vertical openers that use these report links are in `launch-pack.md`.

## Point everything at it

- **Google Business Profile website link:** `https://reachmarkdigital.xyz/review`. Not the homepage. The profile's job is to convert someone who already half-knows you; the funnel does that in one screen.
- **Instagram / X / LinkedIn bio:** the same link, with a post that shows one real finding.
- **WhatsApp status and forwards:** the link plus one sentence: "Free check of your website — three things it is losing enquiries on, no sign-up."
- **Email signature:** `Free website review: reachmarkdigital.xyz/review`.
- **Every outreach email:** send the `/report/<token>` link, not the pitch.

## Using it for outreach (the important part)

1. Add the prospect's URL to `/review` yourself and let it run.
2. Copy the `/report/<token>` link.
3. Send that link with one sentence: *"I ran a free review on your site this morning — here it is, no strings."*
4. Do **not** enter the prospect's email in the capture form; that form is for people who ask. The report link works without it.
5. Follow up once after four days. Then stop.

This is a better opening than a generic "I noticed your website…" because the recipient can check every claim on the page themselves.

## The numbers to watch

Add a `surface=review` filter when reading the funnel table. Targets for the first month of promotion:

| Step | Target | What it tells you |
|---|---|---|
| Scans | 40 | Whether the link is being seen |
| Copy requests | 8 (20%) | Whether the findings feel worth keeping |
| Report views | 60 | Whether the link is being forwarded |
| Enquiries / replies | 3 | Whether a human is following up |
| Paid scope | 1 | Whether the offer is credible |

If scans are high but copy requests are zero, the findings are not specific enough. If copy requests are high but nobody replies, the follow-up is the problem — not the page.

## Guardrails

- Only public pages are read. No login, no form submission, no private data.
- No score and no revenue estimate. The report says "not a revenue forecast" in the payload, on the page and in the email.
- A blocked or unreadable site is reported as **inconclusive**, never as a fault.
- Report links are `noindex,nofollow`, expire after 30 days, and contain no email address.
- Two rate limits protect the server: 6 scans/hour per network, 5 contact requests/hour.
- Contact details are stored only with an explicit consent checkbox, and the consent is recorded on the scan row.

## Where the code lives

- `web/review_offer.py` — routes, storage, rate limits, emails
- `templates/website-review.html` — the public page
- `templates/review-report.html` — the shareable report
- `static/website-review.css` — both, printable
- `tests/test_review_offer.py` — 12 tests covering tokens, escaping, consent, expiry, rate limits, inbox and outbox
- `tests/production-smoke.mjs` — 390px visibility and overflow check

Run the funnel locally:

```bash
.venv/bin/python -m flask --app web.app run --port 8000
# open http://localhost:8000/review
```
