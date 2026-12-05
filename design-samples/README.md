# Reachmark Digital — design samples

Three complete, standalone design directions for the public site. Open `index.html` first; it compares them and recommends which to ship.

| File | Direction | Feel |
|---|---|---|
| `editorial.html` | 01 · The Evidence Journal | Editorial, cream/ink, serif headlines, report shown before pitch |
| `operator.html` | 02 · The Revenue Operator | Dark instrument console, lime accent, live score and ranked leaks |
| `lineone.html` | 03 · Line One | Typographic, off-white/red, one line does the selling |

## Notes

- Self-contained: only local assets (`../static/fonts.css` → DM Sans + Manrope). No CDN, no external JS, no tracking. They render with networking disabled.
- Responsive down to 320px, with `prefers-reduced-motion` respected and a skip link on every page.
- All businesses, scores and findings are **illustrative demo data** and labelled as such on the page. Nothing here is a client result.
- Contact address used throughout is `support@reachmarkdigital.xyz` — the address that should also own the Google Business Profile (see `docs/growth/first-clients.md`).
- No prices are invented; packages say "free", "scoped in writing" or "by agreement" until a real quote exists.

## To ship one

Copy the chosen page's markup and CSS into `templates/` + `static/`, wire the form to the existing enquiry endpoint, and keep the demo data clearly labelled. `index.html` is a review artifact and should not be published.
