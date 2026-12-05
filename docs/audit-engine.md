# Audit engine v2

The engine has two evidence levels. Neither level invents a finding when a check
could not run.

1. **HTTP evidence (always available).** `web/web_probe.py` fetches the listed URL
   with SSRF checks and robots handling, then records status, timing, TLS,
   headers, visible copy, forms, links, images, analytics and security headers.
The HTTP pass also follows up to two prioritised same-host pages (contact,
services, pricing, booking) and records their title, word count, form count and
availability. A subpage that could not be read is reported as unreadable, not
counted as a fault.

2. **Rendered evidence (optional).** `web/audit_engine.py` adds desktop and mobile
   screenshots, horizontal overflow, tap-target sizes, form labels, submit
   controls, render time, console errors and failed requests when Playwright and
   Chromium are installed.

## Storage

`audit_evidence` keeps one dated row per check:

`id, lead_id, url, captured_at, desktop, mobile, metrics, security, checks, created`

Screenshots are stored under `static/audit-evidence/<lead>/`. The public report
shows them only when the row says `browser_capture` was available. The PDF export
lists every ranked finding and embeds the screenshots when present.

## Scoring

`web/web_probe.py:gaps_from` remains the single weight table. New findings:

| Key | Weight |
| --- | --- |
| `missing_csp` | 2 |
| `mobile_horizontal_overflow` | 2 |
| `small_tap_targets` | 2 |
| `form_without_submit` | 2 |
| `slow_render` | 2 |
| `weak_security_headers` (HSTS, framing, no-sniff, referrer policy) | 1 |
| `form_fields_unlabeled` | 1 |

The opportunity score stays `18 + 9 × Σweight` (cap 100), with the documented
floors for no-website and social-only listings. No scored finding depends on a
browser being present.

## Enabling rendered evidence

The default image ships without a browser, so the HTTP path is the production
baseline. To add Chromium:

```bash
docker build --build-arg INSTALL_AUDIT_BROWSER=1 -t reachmark .
```

or, locally:

```bash
pip install -r requirements-audit.txt
playwright install chromium
```

`PLAYWRIGHT_BROWSERS_PATH=/ms-playwright` is set in the image. A failed browser
launch is recorded as `browser_capture: false`; it does not create layout,
tap-target or accessibility findings.

## Report surfaces

- `templates/opportunity-report.html`: severity chips, before/after blocks,
  full–page desktop and mobile captures.
- `web/documents.py`: audit PDF now renders the ranked findings, the measured gap
  score and the rendered evidence.
- `templates/portal/verification.html`: client-facing evidence and delivery proof.
