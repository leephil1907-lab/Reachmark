# Security audit — December 2026

Scope: the Reachmark Flask application (`web/`), its templates and browser JS,
background jobs and provider callbacks. Goal: find and fix vulnerabilities, not
only report them. Every fix below has a regression test in
`tests/test_security_audit.py` unless noted.

Environment at audit time: branch `arena/b23ca561-reachmark`, based on
`7363af2`. Verification: **932 tests / 69 subtests passed**, `bandit` **0 high**
(existing B608 SQL-string findings reviewed as parameterised/allowlisted),
`pip-audit` **no known CVEs**, `npm audit` (prod and dev) **0**.

## Fixed

| # | Severity | Finding | Fix |
|---|----------|---------|-----|
| 1 | High | OAuth sign-in trusted an unverified Google/Microsoft e-mail address, allowing an attacker who controls an unverified address to sign in as an existing Reachmark user. | Only provider-asserted verified addresses are accepted; Microsoft uses `mail`/`userPrincipalName` only when verified. |
| 2 | High | A suspended or closed account could be revived through OAuth, or its address reused to create a fresh account. | OAuth lookup rejects inactive users before link/create. |
| 3 | High | Receipt PDF IDOR: a signed-in client could download another buyer’s receipt, and an anonymous session could match a NULL `user_id`. | Receipt requires owner or the exact non-empty `user_id`; legacy/manual payments are owner-only. |
| 4 | High | Webhook SSRF: hooks could target loopback/link-local/private addresses, and delivery followed redirects. | URL allowlist at save time, DNS re-check at delivery, `allow_redirects=False`; private/link-local/metadata targets rejected. |
| 5 | High | Reflected XSS on `/reset/<token>` — the token was interpolated into an inline script. | Token must match `[A-Za-z0-9_-]{20,128}`; injected with `json.dumps`; invalid links return 400 without reflection. |
| 6 | High | `owner_guard` failed open on a database exception while validating a client session, skipping tier and CSRF checks. | Fail closed: clear the session and return 401/redirect. |
| 7 | High | Client sessions could read a receptionist thread belonging to another workspace. | Thread detail is owner-only. |
| 8 | Medium | Branded e-mail builder inserted contact names/messages into HTML without escaping (HTML injection into mail). | `title`, body, footer, host and CTA are HTML-escaped before the newline-to-`<br>` conversion. |
| 9 | Medium | Open redirect in `safe_next()` and the client login `next` path (`//host`, backslashes, percent-encoded slashes, scheme). | `safe_next()` rejects scheme/netloc, decoded `//`, backslashes and control characters; the browser-side filter mirrors it. |
| 10 | Medium | Stored script URL on public digital cards: `PUT /api/cards/<id>` stored unvalidated link/website values. | Create and update require `http(s)`, `mailto:` or `tel:` with a host; legacy rows are filtered at render. |
| 11 | Medium | vCard/iCal CRLF injection via card/booking fields. | All emitted fields strip CR/LF before serialisation. |
| 12 | Medium | CSV formula injection in the newsletter export (`source` is public input). | Cells starting `= + - @`, tab or CR are apostrophe-prefixed. |
| 13 | Medium | Auth e-mail endpoints could be used for inbox bombing and account enumeration, including signup before the existence check. | Shared per-IP/per-address throttle; request-verification and forgot return a generic 200; signup is throttled before the duplicate check. |
| 14 | Medium | Public unthrottled write endpoints: client reviews, newsletter, public website briefs. | Per-IP hourly limits with 429 responses (`review_requests`, `newsletter_requests`, `brief_requests`). |
| 15 | Medium | Malformed/OAuth-only password hashes could raise and 500 the login route. | Hash type is checked and comparison errors fail closed with 401. |
| 16 | Medium | Mail subject values containing CR/LF made messages unbuildable (or could inject a header in another mailer). | Subject is flattened to one line before `EmailMessage` construction. |
| 17 | Low | Global Revenue OS growth scan/backfill could be triggered by a paying client. | Agency-only when owner login is configured. |
| 18 | Low | Event detail/stats could include captured leads no longer owned by the client workspace. | Client reads are scoped to `owner_user_id`; owner still sees the event. |
| 19 | Low | Missing baseline response headers and cacheable API/token responses. | `nosniff`, `Referrer-Policy`, `Permissions-Policy`; `Cache-Control: no-store` for APIs and tokenised pages; `noindex` on token pages. |
| 20 | Low | OAuth state cookie could grow without bound by starting and abandoning flows. | Expired states pruned and at most four retained. |
| 21 | Low | Unknown currency raised `KeyError` instead of a 400 in money formatting. | Handled as a validation error. |

## Reviewed and found sound

- CSRF: same-origin checks plus synchroniser tokens for owner/client writes.
- SQL: all dynamic table/column fragments are allowlisted; values parameterised.
- Uploaded scan images: extension allowlist, byte-size cap, magic-byte checks for
  JPEG/PNG, `nosniff`, owner-scoped retrieval.
- PDF/report generation: user values escaped for ReportLab XML.
- MCP endpoints: owner-only, endpoint validation blocks private/link-local hosts.
- Public token pages (`/r/`, `/o/`, `/brief/`, `/proposal/`, `/report/`) use
  128-bit+ random tokens and are not enumerable.
- Dependency tree: no known CVEs at audit time.

## Residual risks / follow-ups

- Public pages are nonce-only and send `script-src-attr 'none'`. The authenticated
  console still needs inline event attributes (`script-src-attr 'unsafe-inline'`)
  for its existing `onclick=` handlers; the relaxation is scoped to signed-in
  `/admin`, `/dashboard`, `/portal` and `/workspace` responses.
- `style-src-attr 'unsafe-inline'` remains for inline `style="…"` layout values.
  Attribute-only styles cannot run script, but a future pass can move the
  remaining public inline styles into classes.
- Rate limits are database-backed and per client IP; a distributed botnet can
  still spread requests. Consider an edge/WAF limit for public POSTs.
- No MFA for the owner account. A long random password and the 30-day session
  are the current controls.
- This was a code and configuration audit with an application test client, not a
  live penetration test against production infrastructure or a browser pixel
  pass.
