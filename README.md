# Reachmark

**Reachmark** finds businesses losing customers online, shows them exactly where the opportunity is, and helps turn that opportunity into a working solution.

## Core Features

- Business discovery and lead management
- Website intelligence and analysis
- Maps and location research
- Outreach and follow-up workflows
- Document and invoice generation
- AI-assisted business workflows
- Responsive web and PWA experience

## Technology

Python · Flask · SQLite · vanilla JS with small React bundles · Leaflet · Playwright · Docker

## Browser and app

Reachmark is one product:

- **Browser** — customers sign up at `/signup` and land on `/dashboard`; the owner types `/admin` after the site address (it is not linked anywhere on the site).
- **Installed app** — visit `/app` and install (Chrome/Edge/Android, or Add to Home Screen on iPhone). Same workspace, own window. There is no App Store or Play Store listing — the site *is* the app.
- **This computer** — `python -m web.desktop` starts the local server and opens the workspace. That is not a phone download.

## Preview on GitHub

Reachmark is a Flask app, so **GitHub Pages cannot host it**. The GitHub-native preview is Codespaces:

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/leephil1907-lab/Reachmark)

1. On the repo click **Code → Codespaces → Create codespace on main**, or use the badge.
2. Setup installs Python and Node, then starts the app on port **8000**.
3. GitHub opens a preview. The link looks like `https://<codespace-name>-8000.app.github.dev`.

That instance is development-only (no production secrets). Railway remains production, with Gmail SMTP and the `/data` volume.

## Development

Requires Python 3.11+ (3.13 is used in production) and Node 20+ for the JS bundles.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest
npm ci && npm run build
python -m flask --app web.app run --host 0.0.0.0 --port 8000
```

Run the backend suite before changing production code:

```bash
python -m pytest tests -q -p no:cacheprovider
```

## Production

Production deployment is maintained separately from development configuration. Use the provided production environment template and follow the release checks before deployment.

## Status

The project is under active development.

