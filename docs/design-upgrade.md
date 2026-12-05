# Design upgrade notes (December 2026)

The visual work borrows patterns, not code, from the reference repositories
(`MengTo/DesignerNewsApp`, `kage`, `sylva`, `threeui`, `Skills`).

## What changed

- **Workspace IA, not a "More" drawer.** The owner sidebar is grouped into
  Today, Acquire, Delivery, Finance & clients, Operations and Settings. Every
  destination is named where it lives; the previous nine-item catch-all is gone.
  Finance and operations are shown only where the role allows them.
- **No advertising inside the paid workspace.** The AdSense sidebar and its
  script were removed from `/admin`. Public marketing pages keep their units.
- **Separation of owner and client surfaces.** `/portal` is a new shell with its
  own navigation, type scale, colour tokens and no owner shortcuts. It borrows the
  list/detail reading rhythm of DesignerNewsApp: a scan-friendly list, then one
  focused document.
- **Evidence before claims.** Reports now open with rendered desktop and mobile
  captures (`image-to-code`'s full-page capture idea) and put severity, the
  observed "before", the proposed "after" and effort beside each finding.
- **Catalogue-shaped proposals.** Packages are radio cards with scope, amount and
  caution text, closer to threeui's variant picker than a pricing table.
- **Motion and weight discipline.** `prefers-reduced-motion` disables portal and
  report transitions; no WebGL or heavy 3D is loaded on conversion pages. The
  public report still works with images blocked or capture unavailable.
- **One heading per page.** Every portal response and every workspace page
  section has exactly one `<h1>`; page titles are carried in the document title
  and the breadcrumb, not repeated in the body.

## Review gate

Before merging a visual change:

1. Does the first screen name the page and the next action in plain words?
2. Is every number on screen traceable to a stored row or a dated check?
3. Does it still work at 390px, with reduced motion, and with images unavailable?
4. Is there one primary action, and is advertising absent from signed-in surfaces?
5. Were any new strings added to every `static/locales/*.json` file?
