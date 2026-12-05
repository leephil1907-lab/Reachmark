"""Evidence capture for Digital Opportunity Reports.

The HTTP probe in :mod:`web.web_probe` records what a plain request can prove.
This module adds the parts a business actually sees:

* security headers and transport facts;
* an optional rendered pass (desktop + mobile screenshots, overflow, tap targets,
  form labels, render timing) when Playwright and Chromium are installed.

Browser capture is deliberately optional. Production installations that do not
ship a browser still get HTTP evidence and an explicit "capture unavailable"
note. Nothing is inferred when a check could not run.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE_ROOT = ROOT / 'static' / 'audit-evidence'
SCREENSHOT_URL_PREFIX = '/static/audit-evidence/'

SECURITY_HEADERS = {
    'strict-transport-security': 'HSTS',
    'content-security-policy': 'CSP',
    'x-frame-options': 'Frame protection',
    'x-content-type-options': 'No-sniff',
    'referrer-policy': 'Referrer policy',
    'permissions-policy': 'Permissions policy',
}


def ensure_tables(db):
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS audit_evidence(
            id TEXT PRIMARY KEY,
            lead_id TEXT NOT NULL,
            url TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            desktop TEXT,
            mobile TEXT,
            metrics TEXT NOT NULL,
            security TEXT NOT NULL,
            checks TEXT NOT NULL,
            created TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS audit_evidence_lead ON audit_evidence(lead_id, created);
        ''')


def latest_evidence(db, lead_id):
    ensure_tables(db)
    with db() as c:
        row = c.execute(
            'SELECT * FROM audit_evidence WHERE lead_id=? ORDER BY created DESC LIMIT 1',
            (lead_id,),
        ).fetchone()
    if not row:
        return None
    data = dict(row)
    for key in ('metrics', 'security', 'checks'):
        try:
            data[key] = json.loads(data.get(key) or '{}')
        except (TypeError, ValueError):
            data[key] = {}
    return data


def _safe_slug(value):
    return re.sub(r'[^a-z0-9-]+', '-', (value or 'lead').lower()).strip('-')[:60] or 'lead'


def _security_from_headers(headers, https):
    headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    present = {key: bool(headers.get(key)) for key in SECURITY_HEADERS}
    return {
        'https': bool(https),
        'headers': {key: headers.get(key, '')[:300] for key in SECURITY_HEADERS},
        'checks': {
            'hsts': present['strict-transport-security'],
            'csp': present['content-security-policy'],
            'frame_protection': present['x-frame-options'] or 'frame-ancestors' in headers.get('content-security-policy', '').lower(),
            'no_sniff': present['x-content-type-options'],
            'referrer_policy': present['referrer-policy'],
        },
        'server': headers.get('server', '')[:200],
        'powered_by': headers.get('x-powered-by', '')[:200],
    }


def _browser_capture(url, lead_id, stamp):
    """Render desktop + mobile evidence if Playwright is available.

    Returns a dict that always includes ``available``. A missing browser is a
    limitation of the installation, not a finding about the business.
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return {'available': False, 'reason': 'Browser capture requires Playwright and Chromium.'}
    folder = EVIDENCE_ROOT / _safe_slug(lead_id)
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^0-9T-]', '-', (stamp or '')[:19])
    result = {'available': True, 'desktop': '', 'mobile': '', 'console_errors': [],
              'failed_requests': [], 'desktop_metrics': {}, 'mobile_metrics': {}}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            for label, viewport in (
                ('desktop', {'width': 1440, 'height': 900}),
                ('mobile', {'width': 390, 'height': 844}),
            ):
                context = browser.new_context(
                    viewport=viewport,
                    user_agent=('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
                                'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
                    if label == 'mobile' else None,
                    reduced_motion='reduce',
                )
                page = context.new_page()
                page.set_default_timeout(15000)
                errors, failed = [], []
                page.on('console', lambda msg: errors.append(msg.text[:300]) if msg.type == 'error' else None)
                page.on('requestfailed', lambda req: failed.append({'url': req.url[:300], 'failure': req.failure}))
                page.goto(url, wait_until='domcontentloaded', timeout=20000)
                try:
                    page.wait_for_load_state('networkidle', timeout=5000)
                except Exception:
                    pass
                metrics = page.evaluate('''() => {
                    const doc = document.documentElement;
                    const body = document.body || doc;
                    const text = (body.innerText || '').replace(/\\s+/g, ' ').trim();
                    const targetOf = el => el && el.getBoundingClientRect();
                    const clickable = [...document.querySelectorAll('a,button,[role="button"],input[type="submit"]')];
                    const small = clickable.filter(el => {
                        const r = targetOf(el);
                        return r && r.width > 0 && r.height > 0 && (r.width < 44 || r.height < 44);
                    });
                    const fields = [...document.querySelectorAll('input:not([type="hidden"]),select,textarea')];
                    const unlabeled = fields.filter(el =>
                        !(el.labels && el.labels.length) &&
                        !el.getAttribute('aria-label') &&
                        !el.getAttribute('aria-labelledby')
                    );
                    const forms = [...document.forms];
                    const formWithoutSubmit = forms.filter(f =>
                        !f.querySelector('button[type="submit"],input[type="submit"],button:not([type])')
                    );
                    const images = [...document.images];
                    const nav = performance.getEntriesByType('navigation')[0] || {};
                    return {
                        viewport_width: window.innerWidth,
                        scroll_width: Math.max(doc.scrollWidth, body.scrollWidth || 0),
                        horizontal_overflow_px: Math.max(0, Math.max(doc.scrollWidth, body.scrollWidth || 0) - window.innerWidth),
                        h1_count: document.querySelectorAll('h1').length,
                        visible_words: text.split(/\\s+/).filter(Boolean).length,
                        clickable_count: clickable.length,
                        small_tap_count: small.length,
                        small_tap_samples: small.slice(0, 5).map(el => (el.innerText || el.value || el.tagName).trim().slice(0, 60)),
                        field_count: fields.length,
                        unlabeled_field_count: unlabeled.length,
                        unlabeled_field_samples: unlabeled.slice(0, 5).map(el => (el.name || el.id || el.type || el.tagName).slice(0, 60)),
                        form_count: forms.length,
                        forms_without_submit: formWithoutSubmit.length,
                        image_count: images.length,
                        images_missing_alt: images.filter(img => !img.getAttribute('alt')).length,
                        empty_links: [...document.querySelectorAll('a')].filter(a => {
                            const href = (a.getAttribute('href') || '').trim();
                            return !href || href === '#';
                        }).length,
                        dom_content_ms: Math.round(nav.domContentLoadedEventEnd || 0),
                        load_ms: Math.round(nav.loadEventEnd || 0),
                        transfer_bytes: Math.round(nav.transferSize || 0),
                    };
                }''')
                path = folder / f'{stem}-{label}.png'
                page.screenshot(path=str(path), full_page=True, animations='disabled')
                result[f'{label}_metrics'] = metrics or {}
                result[label] = SCREENSHOT_URL_PREFIX + str(path.relative_to(ROOT / 'static')).replace(os.sep, '/')
                if label == 'desktop':
                    result['console_errors'] = errors[:10]
                    result['failed_requests'] = failed[:10]
                context.close()
            browser.close()
    except Exception as exc:
        result['available'] = False
        result['reason'] = f'Browser capture failed ({type(exc).__name__}).'
    return result


def _crawl_pages(url, observations, limit=2):
    """Follow a small, prioritised set of same-host pages. Bounded and honest."""
    from web.web_probe import observe
    links = ((observations or {}).get('signals') or {}).get('internal_links') or []
    pages = []
    for link in links[:limit]:
        if not link or link.rstrip('/') == (url or '').rstrip('/'):
            continue
        page = observe(link, timeout=8, verify_links=False)
        signals = page.get('signals') or {}
        pages.append({
            'url': link,
            'ok': bool(page.get('ok')),
            'status': page.get('status'),
            'title': (signals.get('title') or '')[:140],
            'words': signals.get('visible_words') or 0,
            'forms': signals.get('form_count') or 0,
            'h1_count': signals.get('h1_count') or 0,
            'reason': (page.get('reason') or '')[:200],
        })
    return pages


def capture_evidence(db, lead, observations, now, *, browser=True, crawl=True):
    """Create a dated evidence record for one observed page.

    Callers pass the result of :func:`web.web_probe.observe`. The returned dict is
    also useful without a database (tests, CLI), so persistence is best-effort.
    """
    ensure_tables(db)
    url = str((observations or {}).get('final_url') or lead.get('website') or '')
    stamp = now() if callable(now) else now
    stamp = str(stamp or '')
    security = _security_from_headers((observations or {}).get('headers'), (observations or {}).get('https'))
    rendered = _browser_capture(url, lead.get('id'), stamp) if (browser and (observations or {}).get('ok') and url) else {
        'available': False,
        'reason': 'No successfully fetched page to render.' if not (observations or {}).get('ok') else 'Browser capture disabled.',
    }
    pages = []
    if crawl and url and (observations or {}).get('ok'):
        try:
            pages = _crawl_pages(url, observations)
        except Exception:
            pages = []
    metrics = {
        'http_ms': (observations or {}).get('ms'),
        'bytes': (observations or {}).get('bytes') or 0,
        'desktop': rendered.get('desktop_metrics') or {},
        'mobile': rendered.get('mobile_metrics') or {},
        'console_errors': rendered.get('console_errors') or [],
        'failed_requests': rendered.get('failed_requests') or [],
        'pages': pages,
    }
    checks = _checks_from(security, rendered)
    evidence = {
        'url': url,
        'captured_at': stamp,
        'security': security,
        'rendered': {k: v for k, v in rendered.items() if k not in ('desktop_metrics', 'mobile_metrics', 'console_errors', 'failed_requests')},
        'metrics': metrics,
        'checks': checks,
    }
    evidence_id = uuid.uuid4().hex
    try:
        with db() as c:
            c.execute(
                'INSERT INTO audit_evidence(id,lead_id,url,captured_at,desktop,mobile,metrics,security,checks,created) '
                'VALUES(?,?,?,?,?,?,?,?,?,?)',
                (evidence_id, lead.get('id'), url[:500], stamp[:40], rendered.get('desktop') or '',
                 rendered.get('mobile') or '', json.dumps(metrics)[:30000], json.dumps(security)[:12000],
                 json.dumps(checks)[:12000], stamp),
            )
    except Exception:
        evidence_id = ''
    evidence['id'] = evidence_id
    return evidence


def _checks_from(security, rendered):
    checks = {
        'https': bool(security.get('https')),
        'hsts': bool((security.get('checks') or {}).get('hsts')),
        'csp': bool((security.get('checks') or {}).get('csp')),
        'frame_protection': bool((security.get('checks') or {}).get('frame_protection')),
        'no_sniff': bool((security.get('checks') or {}).get('no_sniff')),
        'referrer_policy': bool((security.get('checks') or {}).get('referrer_policy')),
        'browser_capture': bool(rendered.get('available')),
    }
    mobile = rendered.get('mobile_metrics') or {}
    if rendered.get('available'):
        checks.update({
            'horizontal_overflow_px': mobile.get('horizontal_overflow_px') or 0,
            'small_tap_count': mobile.get('small_tap_count') or 0,
            'unlabeled_field_count': mobile.get('unlabeled_field_count') or 0,
            'forms_without_submit': mobile.get('forms_without_submit') or 0,
            'load_ms': mobile.get('load_ms') or 0,
        })
    return checks
