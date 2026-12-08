"""Unsigned public URL check: three measured leaks, full report gated.

Reuses web_probe.observe + gaps_from and opportunity.LEAK_COPY. Does not invent
a score, a revenue figure, or a diagnosis beyond what was read from the page.
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import uuid

from flask import jsonify, render_template, request, session

from web.opportunity import LEAK_COPY
from web.web_probe import gaps_from, observe

PUBLIC_TIMEOUT = 12
PUBLIC_MAX_BYTES = 120000
PUBLIC_RATE_HOUR = 8


def ensure_tables(db):
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS public_audit_log(
            id TEXT PRIMARY KEY,
            ip_hash TEXT NOT NULL,
            created TEXT NOT NULL)''')
        c.execute('CREATE INDEX IF NOT EXISTS public_audit_ip ON public_audit_log(ip_hash, created)')


def _client_ip():
    """Use forwarding headers only when the direct peer is an explicitly trusted proxy.

    Configure TRUSTED_PROXY_CIDRS as comma-separated IPs/CIDRs for the reverse
    proxies in front of this app. With no trusted proxies configured, the header
    is ignored so clients cannot spoof their rate-limit identity.
    """
    # ProxyFix rewrites REMOTE_ADDR before Flask sees the request. Recover the
    # original direct peer when available so trust is checked against the proxy,
    # not against the client address ProxyFix derived from X-Forwarded-For.
    original = request.environ.get('werkzeug.proxy_fix.orig') or {}
    remote = (original.get('REMOTE_ADDR') or request.remote_addr or '').strip()
    trusted = []
    for value in os.getenv('TRUSTED_PROXY_CIDRS', '').split(','):
        value = value.strip()
        if not value:
            continue
        try:
            trusted.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue

    try:
        peer = ipaddress.ip_address(remote)
    except ValueError:
        return remote

    if not any(peer in network for network in trusted):
        return remote

    forwarded = request.headers.get('X-Forwarded-For', '')
    chain = []
    for value in forwarded.split(','):
        value = value.strip()
        try:
            chain.append(ipaddress.ip_address(value))
        except ValueError:
            continue
    # Walk from the trusted edge inward; the first non-trusted address is the
    # client. Ignore malformed entries instead of treating them as identities.
    for address in reversed(chain):
        if not any(address in network for network in trusted):
            return str(address)
    return str(chain[0]) if chain else remote


def _ip_hash():
    raw = _client_ip()
    salt = os.getenv('SECRET_KEY') or os.getenv('ADMIN_PASSWORD') or 'reachmark'
    return hashlib.sha256((salt + '|' + raw).encode()).hexdigest()[:32]


def _rate_limited(db, now):
    stamp = now()
    hour_ago = stamp[:11]  # keep same date prefix; compare ISO strings below
    # ISO timestamps sort lexicographically. Cut at 19 chars then subtract via string compare
    # using created >= now minus 1 hour by slicing is fragile; store and compare full ISO.
    from datetime import datetime, timedelta, timezone
    try:
        dt = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    except ValueError:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    cutoff = (dt - timedelta(hours=1)).isoformat()
    iph = _ip_hash()
    with db() as c:
        n = c.execute(
            'SELECT count(*) FROM public_audit_log WHERE ip_hash=? AND created>=?',
            (iph, cutoff),
        ).fetchone()[0]
        if int(n) >= PUBLIC_RATE_HOUR:
            return True
        c.execute(
            'INSERT INTO public_audit_log(id,ip_hash,created) VALUES(?,?,?)',
            (uuid.uuid4().hex, iph, stamp),
        )
    return False


def _normalize_url(raw):
    url = (raw or '').strip()
    if not url:
        return ''
    if ' ' in url and '://' not in url:
        return ''
    if not url.lower().startswith(('http://', 'https://')):
        url = 'https://' + url
    return url[:500]


def _plain(text, limit=140):
    text = re.sub(r'<[^>]+>', '', text or '')
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) > limit:
        return text[:limit].rstrip() + '…'
    return text


def leak_narrative(url, observations, leaks):
    """Plain-language account of what this fetch actually read. Not a forecast."""
    target = _plain(url or '', 180)
    if not observations.get('ok'):
        reason = _plain(observations.get('reason') or 'The page did not respond.', 220)
        return (
            f'We could not finish a public read of {target}. {reason} '
            'That is a measured miss, not a score and not a revenue forecast.'
        )
    signals = observations.get('signals') or {}
    final = _plain(observations.get('final_url') or url or '', 180)
    bits = [f'We fetched {final}.']
    status = observations.get('status')
    ms = observations.get('ms')
    if status is not None:
        if isinstance(ms, int):
            bits.append(f'The server answered HTTP {status} in {ms} ms.')
        else:
            bits.append(f'The server answered HTTP {status}.')
    title = _plain(signals.get('title') or '', 120)
    if title:
        bits.append(f'The page title we read was “{title}”.')
    if observations.get('https') is False:
        bits.append('The response was not over HTTPS.')
    if signals.get('cookie_interstitial'):
        bits.append('The HTML is a cookie or consent wall, so the working site was not measured.')
    elif signals.get('js_shell'):
        bits.append('The HTML is a script shell; copy that paints later was not in this check.')
    words = signals.get('visible_words')
    if not isinstance(words, int):
        words = signals.get('word_count')
    if isinstance(words, int) and words >= 0:
        bits.append(f'The page read contained about {words} visible words.')
    if leaks:
        titles = ', '.join(_plain(item.get('title') or '', 80) for item in leaks if item.get('title'))
        if titles:
            bits.append(f'On this check we labelled these gaps: {titles}.')
        bits.append('Each line below is what the fetch actually showed — not a guess at lost sales.')
    else:
        bits.append('None of the labelled leak checks fired on the page we read.')
    bits.append('This is not a revenue forecast. The full Digital Opportunity Report stays behind an account.')
    return ' '.join(bits)


def preview_leaks(url, observe_fn=None):
    """Return the public payload for one URL. Pure enough to unit-test with a stub."""
    from web.services import classify
    observe_fn = observe_fn or observe
    lead = {
        'website': url,
        'status': classify(url),
        'name': '',
        'email': '',
        'phone': '',
        'social_url': '',
    }
    observations = observe_fn(
        url, timeout=PUBLIC_TIMEOUT, max_bytes=PUBLIC_MAX_BYTES,
        respect_robots=True, verify_links=False,
    )
    packed = gaps_from(observations, lead)
    leaks = []
    for gap in packed.get('gaps') or []:
        key = gap.get('key')
        copy = LEAK_COPY.get(key) or {}
        leaks.append({
            'key': key,
            'title': copy.get('title') or key,
            'leak': copy.get('leak') or gap.get('reason') or '',
            'evidence': gap.get('reason') or '',
            'weight': int(gap.get('weight') or 0),
            'source': gap.get('source') or 'observation',
        })
    leaks.sort(key=lambda row: -row['weight'])
    family = {
        'cookie_interstitial': 'wall', 'js_shell': 'wall',
        'thin_page': 'copy', 'missing_title': 'copy', 'no_h1': 'copy', 'many_h1': 'copy',
        'no_description': 'copy', 'stale_copyright': 'copy',
        'no_contact_path': 'ask', 'no_form_or_booking': 'ask',
        'no_https': 'trust', 'mixed_content': 'trust', 'no_viewport': 'device',
        'slow_first_byte': 'speed', 'broken_links': 'nav', 'broken_anchors': 'nav',
        'no_images': 'media', 'images_missing_alt': 'media', 'no_favicon': 'media',
        'missing_lang': 'a11y', 'no_analytics_seen': 'measure', 'server_disclosure': 'header',
        'http_error': 'reach', 'unreachable': 'reach', 'dns_unresolved': 'reach',
        'parked_suspected': 'reach', 'no_website_listed': 'reach', 'social_only': 'reach',
    }
    picked, used = [], set()
    for row in leaks:
        fam = family.get(row.get('key') or '', row.get('key') or 'other')
        if fam in used:
            continue
        used.add(fam)
        picked.append(row)
        if len(picked) >= 3:
            break
    if len(picked) < min(3, len(leaks)):
        for row in leaks:
            if row in picked:
                continue
            picked.append(row)
            if len(picked) >= 3:
                break
    top = picked[:3]
    blocked = False
    reason = observations.get('reason') or ''
    status = observations.get('status')
    if status in (401, 403, 429) or 'blocked this check' in reason.lower() or 'access restricted' in reason.lower():
        blocked = True
    sig = observations.get('signals') or {}
    facts = []
    facts.append(f'Title: {(sig.get("title") or "(none)")[:160]}')
    facts.append(
        f'HTTP {observations.get("status") or "?"} in {observations.get("ms") or "?"} ms · '
        f'{"HTTPS" if observations.get("https") else "not HTTPS"}'
    )
    if observations.get('bytes') is not None:
        facts.append(f'{observations["bytes"]} bytes of HTML read')
    words = sig.get('visible_words')
    if not isinstance(words, int):
        words = sig.get('word_count')
    if isinstance(words, int):
        facts.append(f'{words} visible words')
    forms = sig.get('form_count') or (1 if sig.get('has_form') else 0)
    contact = (
        sig.get('has_contact_link') or sig.get('has_tel_link') or sig.get('has_mailto_link')
        or sig.get('has_tel_or_mailto')
    )
    facts.append(f'{forms} form(s) · {"contact path found" if contact else "no tel/mailto/contact link"}')
    if sig.get('cookie_interstitial'):
        facts.append('Cookie or consent wall in the HTML we received')
    if sig.get('js_shell'):
        facts.append('Mostly scripts — the painted page was not in this HTML')
    return {
        'ok': bool(observations.get('ok')) and not blocked,
        'blocked': blocked,
        'url': observations.get('final_url') or url,
        'observed': bool(observations.get('ok')),
        'reason': reason if not observations.get('ok') else '',
        'leaks': top,
        'leak_count': len(top),
        'facts': facts,
        'narrative': leak_narrative(url, observations, top),
        'measured': True,
        'full_report': False,
        'label': 'Measured observations from this check. Not a revenue forecast.',
    }


def register_public_audit(app, db, now, log):
    ensure_tables(db)

    @app.get('/sourcing')
    def sourcing_page():
        from web.public_url import resolve_public_base_url
        base = resolve_public_base_url().rstrip('/')
        seo = {
            'title': 'Where listings come from · Reachmark',
            'description': 'Reachmark finds businesses from OpenStreetMap. Overpass limits, measured page checks, and what stays unknown.',
            'canonical': (base + '/sourcing') if base else None,
        }
        return render_template('sourcing.html', seo=seo)

    @app.get('/sending')
    def sending_page():
        from web.public_url import resolve_public_base_url
        base = resolve_public_base_url().rstrip('/')
        seo = {
            'title': 'How email is sent · Reachmark',
            'description': 'Every Reachmark email needs your approval, an unsubscribe link, and a suppression check. Nothing sends on its own.',
            'canonical': (base + '/sending') if base else None,
        }
        return render_template('sending.html', seo=seo)

    @app.post('/api/public/audit')
    def public_audit():
        from web.funnel import record as funnel_record
        body = request.get_json(silent=True) or {}
        url = _normalize_url(body.get('url') or request.form.get('url') or '')
        if not url:
            return jsonify(error='Enter a public website URL.', blocked=False), 400
        if _rate_limited(db, now):
            return jsonify(
                error='This check is limited to a few tries per hour from one network. Try again later.',
                blocked=True, rate_limited=True,
            ), 429
        funnel_record(db, now, 'audit_started', {'url_host': url.split('/')[2] if '://' in url else ''})
        try:
            payload = preview_leaks(url)
        except Exception:
            log('public-audit', 'public audit failed')
            return jsonify(
                error='This check could not finish. The site may have blocked it.',
                blocked=True,
            ), 502
        funnel_record(db, now, 'audit_completed', {
            'observed': payload.get('observed'),
            'leak_count': payload.get('leak_count'),
            'blocked': payload.get('blocked'),
        })
        try:
            log('public-audit', 'Free website check ran on ' + (url.split('/')[2] if '://' in url else url)[:120])
        except Exception:
            pass
        if payload.get('blocked'):
            payload['error'] = payload.get('reason') or 'This site blocked the check. That is inconclusive, not a fault.'
        # Full Digital Opportunity Report stays behind an account.
        payload['signup'] = '/signup'
        payload['gate'] = 'Create an account to run the full Digital Opportunity Report on a saved business.'
        return jsonify(payload)
