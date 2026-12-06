# Reachmark Atelier — design notes

Atelier is the public design layer introduced in December 2026 for the marketing
pages, the app explainer and pricing. It is a CSS + JS layer on top of the
existing editorial system: `static/atelier.css` and `static/atelier.js`, loaded
after `_theme_head.html` on `home.html`, `app.html` and `pricing.html`.

Everything in the layer is original code written for Reachmark. No third-party
component, stylesheet, shader, artwork or layout is vendored.

## Direction

The public site should read as a working product, not a pitch deck:

- **A living hero.** A dark, rounded stage with a soft field of drifting spores
  (`data-rm-moss`) and a faint pointer-following light. The product console sits
  in the stage as a lit object, not a flat screenshot.
- **A quiet dock.** The desktop nav is one segmented pill. The current page is
  ink with lime text; hover is a smaller change than selection. Destinations are
  real anchors with `aria-current="page"`. Mobile keeps the existing disclosure
  menu.
- **Moss-glass surfaces.** Cards have a readable light face, a 1px rim, a soft
  contact shadow, and a pointer sheen on hover. The sheen is painted by CSS from
  `--rm-mx`/`--rm-my`; the JS only writes those two custom properties.
- **Editorial type.** Instrument Serif for display, Manrope for interface. Big
  headlines keep tight tracking; body copy stays at a readable measure.
- **One emphasised plan.** On home and pricing exactly one plan is dark. The
  contrast carries the recommendation; no invented badges or fake metrics.

## Liveness without invented proof

The studio pulse, the studio log and the client-words card exist to make the site
feel occupied without manufacturing social proof.

- **Real counts only.** `web/public_pulse.py` counts concept reviews and sectors
  from the actual library, free site checks from `review_scans`, opened review
  links from `review_links`, and published reviews from `client_reviews`.
- **Zero means hidden.** A count of zero removes that cell. A rating average is
  only shown after three approved reviews. Unapproved reviews never appear.
- **One small activity line.** The newest real events (a check, an opened link,
  a published review) render as relative-time chips. If there are no events, the
  line becomes a free-review invitation instead.
- **A staffed desk, not a fake crowd.** The first cell links to the receptionist
  and is checked against `/healthz`; the clock is the actual Lagos studio time.
- **A dated log, not a testimonial wall.** The studio log records work that
  actually shipped: the public review desk, nonce-only public pages, and the
  ten-concept library. Client words come from approved reviews or the public
  Google profile; the page never invents a customer, quote or outcome.

## Tokens

`body.rm-atelier` defines `--rm-ink`, `--rm-ink-2`, `--rm-bone`, `--rm-paper`,
`--rm-moss`, `--rm-sage`, `--rm-lime`, `--rm-lime-2`, `--rm-line`,
`--rm-line-light`, `--rm-radius`, `--rm-shadow` and `--rm-ease`. The lime keeps
the existing Reachmark accent (`--x-lime`, `--ed-lime`) so the new layer reads as
the same brand rather than a parallel theme.

## Motion

`static/atelier.js` is dependency-free and does four small jobs:

1. Seeds and animates the hero spore field on a single canvas.
2. Writes pointer position into `--rm-mx`/`--rm-my` for `.ed-console`, `.x-step`,
   `.x-trust-grid > a`, `.x-plain-item`, `.x-plans-grid article`, `.card` and
   `.app-card`.
3. Binds the locale select's `change` event from a `data-locale-select` hook
   instead of an inline handler.
4. Stops the canvas when the hero leaves the viewport or the tab is hidden.

The canvas is capped at 1.6 DPR and seeds fewer spores below 700px. All of it is
skipped when `prefers-reduced-motion: reduce`; the hero still has its static
gradient and grid. The pointer sheen is skipped on coarse pointers.

## Accessibility

- Visible focus uses a 3px offset lime ring on links, buttons and summaries.
- The nav dock is real links; `aria-current="page"` is the only selected state.
- The hero canvas is `aria-hidden` and `pointer-events:none`.
- Motion is opt-out through the OS preference; no parallax is required to read.
- Target sizes stay at or above 38px in the compact header and 46px for actions.

## Dark theme

`html[data-theme="dark"]` inverts the page surfaces while keeping the hero
already dark. The dark plan card and the pricing `card.pop` keep their own
gradient so they do not collapse into the generic dark card rule. The existing
`theme.js` toggle and saved preference are unchanged.

## Sources and licences

The composition was informed by public work from MengTo; none of it is copied.

- **MengTo/threeui** (MIT): token discipline, an app-shell + browse-grid
  structure, and theme-first components. Used as a reference for the system, not
  as a dependency. Reachmark is server-rendered Flask/Jinja and does not install
  React/Three.js.
- **MengTo/Skills** (public skill catalogue): the `segmented-field-menu`,
  `moss-glass-controls`, `no-ai-design-slop` and `agency-grid-layout-minimal`
  skill descriptions shaped the nav dock, surface treatment and type scale.
- **MengTo/sylva**: a visual study only. Its README grants no reuse rights, so no
  Sylva code, design, layout or artwork is reproduced here. The "living" hero is
  Reachmark's own canvas field.

If a future change wants to vendor an actual Sylva-derived hero, the only
licence-compatible route found is the MIT `devilinilabs/sylva-hero` extraction,
with attribution.

## Boundaries

- `static/review.css` and `templates/review.html` are the public review flow and
  are not restyled by this layer.
- Console templates keep their existing layout and inline-handler exception. The
  public pages under Atelier are nonce-only and carry no inline event attributes.
- `static/home-product.js` still drives the hero console; Atelier only changes
  its frame.
