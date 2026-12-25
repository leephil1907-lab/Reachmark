"""The public website review: a measured check that turns into a named lead.

No account is required. A visitor runs one check, gets three ranked observations
from their own page, and can ask for a copy by email. Every claim on the page and
in the email comes from the same measured payload — there is no score, no revenue
forecast and no invented client result anywhere in this flow.

Storage is deliberately minimal: the URL, the measured payload, and the contact
details the visitor chose to give. The report link is a random token, not an email
address, so it can be forwarded without exposing anyone else's data.
"""
from __future__ import annotations

import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from flask import abort, jsonify, render_template, request

from web.public_audit import _ip_hash, _normalize_url, preview_leaks

SCAN_RATE_HOUR = 6
CONTACT_RATE_HOUR = 5
SCAN_TTL_DAYS = 30
EMAIL_RE = re.compile(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+')


def ensure_tables(db):
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS review_scans(
            id TEXT PRIMARY KEY,
            token TEXT UNIQUE NOT NULL,
            url TEXT NOT NULL,
            host TEXT,
            payload TEXT NOT NULL,
            email TEXT,
            name TEXT,
            business TEXT,
            consent INTEGER DEFAULT 0,
            state TEXT DEFAULT 'scanned',
            created TEXT NOT NULL,
            updated TEXT NOT NULL)''')
        c.execute('CREATE INDEX IF NOT EXISTS review_scans_created ON review_scans(created)')
        c.execute('''CREATE TABLE IF NOT EXISTS review_request_log(
            id TEXT PRIMARY KEY,
            ip_hash TEXT NOT NULL,
            kind TEXT NOT NULL,
            created TEXT NOT NULL)''')
        c.execute('CREATE INDEX IF NOT EXISTS review_request_ip ON review_request_log(ip_hash, created)')


def _base():
    from flask import has_request_context
    configured = ''
    try:
        from web.app import settings
        configured = (settings().get('public_base_url') or '').strip()
    except Exception:
        configured = ''
    if configured:
        return configured.rstrip('/')
    if has_request_context():
        return request.url_root.rstrip('/')
    from web.public_url import BRAND_PUBLIC_URL
    return BRAND_PUBLIC_URL


def report_url(token):
    return _base() + '/report/' + token


def _limited(db, kind, per_hour):
    """One row per allowed attempt. Uses the same salted IP hash as the audit log."""
    stamp = datetime.now(timezone.utc).isoformat()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    iph = _ip_hash()
    with db() as c:
        n = c.execute(
            'SELECT count(*) FROM review_request_log WHERE ip_hash=? AND kind=? AND created>=?',
            (iph, kind, cutoff),
        ).fetchone()[0]
        if int(n) >= per_hour:
            return True
        c.execute(
            'INSERT INTO review_request_log(id,ip_hash,kind,created) VALUES(?,?,?,?)',
            (uuid.uuid4().hex, iph, kind, stamp),
        )
        # The log exists only to enforce the hourly limits; keep a week, not a history.
        c.execute('DELETE FROM review_request_log WHERE created<?',
                  ((datetime.now(timezone.utc) - timedelta(days=7)).isoformat(),))
    return False


def _host(url):
    try:
        return (urlparse(url).hostname or '').lower()[:200]
    except ValueError:
        return ''


def create_scan(db, now, url, payload):
    """Store one measured payload and return its forwarding token."""
    token = secrets.token_hex(16)
    stamp = now()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=SCAN_TTL_DAYS)).isoformat()
    with db() as c:
        c.execute(
            'INSERT INTO review_scans(id,token,url,host,payload,created,updated) VALUES(?,?,?,?,?,?,?)',
            (uuid.uuid4().hex, token, url[:1000], _host(url),
             json.dumps(payload, ensure_ascii=False)[:40000], stamp, stamp),
        )
        c.execute('DELETE FROM review_scans WHERE created<?', (cutoff,))
    return token


def _load(db, token):
    with db() as c:
        row = c.execute('SELECT * FROM review_scans WHERE token=?', (token,)).fetchone()
    return dict(row) if row else None


def _expired(scan):
    try:
        made = datetime.fromisoformat(str(scan.get('created')).replace('Z', '+00:00'))
    except ValueError:
        return True
    if made.tzinfo is None:
        made = made.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - made > timedelta(days=SCAN_TTL_DAYS)


def severity_for(weight):
    try:
        weight = int(weight)
    except (TypeError, ValueError):
        return 'low'
    if weight >= 4:
        return 'high'
    if weight >= 2:
        return 'medium'
    return 'low'


def requester_text(scan, payload, name):
    leaks = payload.get('leaks') or []
    lines = []
    for i, leak in enumerate(leaks[:3], 1):
        lines.append(f'{i}. {leak.get("title") or leak.get("key")} — {leak.get("leak") or ""}'.strip())
    findings = '\n'.join(lines) or 'No commercial gap was measured on the page we could read.'
    greeting = ('Hi ' + name.strip() + ',') if name and name.strip() else 'Hi,'
    return (
        f'{greeting}\n\n'
        f'Here is the website review you asked for:\n{report_url(scan["token"])}\n\n'
        f'What we measured on {scan.get("url") or payload.get("url")}:\n{findings}\n\n'
        'These are observations from one check at one moment. They are not a revenue forecast, '
        'and a site that blocked the check is inconclusive rather than faulty.\n\n'
        f'If you want to talk through the fixes, reply to this email or start here: {_base()}/enquire\n\n'
        '— Ernest Micheal\nReachmark Digital\n'
    )


def owner_text(scan, payload):
    leaks = payload.get('leaks') or []
    findings = '\n'.join(
        f'- [{severity_for(l.get("weight"))}] {l.get("title") or l.get("key")}: {l.get("leak") or ""}'
        for l in leaks
    ) or '- No commercial gap measured.'
    return (
        'New website review request.\n\n'
        f'Name: {scan.get("name") or "(not given)"}\n'
        f'Business: {scan.get("business") or "(not given)"}\n'
        f'Email: {scan.get("email") or "(not given)"}\n'
        f'Website: {scan.get("url")}\n'
        f'Report: {report_url(scan["token"])}\n\n'
        f'Measured findings:\n{findings}\n\n'
        f'Facts:\n' + '\n'.join('- ' + str(f) for f in (payload.get('facts') or [])) + '\n\n'
        'Reply within two working days. The ownership of this lead is already in the enquiries inbox.\n'
    )


def _send(to_email, subject, text, title, cta_url, cta_label, db):
    from web.accounts import send_branded
    try:
        sent, _ = send_branded(to_email, subject, text, html_title=title,
                               cta_url=cta_url, cta_label=cta_label, db=db)
        return 'sent' if sent else 'queued'
    except Exception:
        return 'queued'


def register_review_offer(app, db, now, log):
    ensure_tables(db)

    @app.get('/review')
    def review_offer_page():
        from web.public_url import BRAND_PUBLIC_URL, organization_schema
        base = _base()
        seo = {
            'title': 'Free website review for Lagos businesses | Reachmark',
            'description': 'Run a free, measured review of your website. See the three places it loses enquiries, read the evidence, and get the fixes ranked. No account needed.',
            'keywords': 'free website review Lagos, website audit Lagos, website design Lagos, website check, small business website',
            'canonical': base + '/review',
            'og_image': base + '/static/social-card-v2.png',
            'noindex': False,
        }
        structured = [organization_schema(base, seo['description'])]
        structured.append({
            '@context': 'https://schema.org',
            '@type': 'Service',
            'name': 'Free website review',
            'serviceType': 'Website diagnosis',
            'provider': {'@type': 'Organization', 'name': 'Reachmark Digital', 'url': base},
            'areaServed': 'Lagos, Nigeria',
            'description': seo['description'],
            'url': base + '/review',
            'offers': {'@type': 'Offer', 'price': '0', 'priceCurrency': 'NGN'},
        })
        structured.append({
            '@context': 'https://schema.org',
            '@type': 'FAQPage',
            'mainEntity': [
                {
                    '@type': 'Question',
                    'name': 'Is the website review really free?',
                    'acceptedAnswer': {'@type': 'Answer', 'text': 'Yes. It is a measured check of your public page, with three ranked findings. No account or card is required.'},
                },
                {
                    '@type': 'Question',
                    'name': 'Will this tell me how much revenue I am losing?',
                    'acceptedAnswer': {'@type': 'Answer', 'text': 'No. We report what was measured on the page. A revenue figure would be a guess, so we do not publish one.'},
                },
                {
                    '@type': 'Question',
                    'name': 'What happens after I ask for the review?',
                    'acceptedAnswer': {'@type': 'Answer', 'text': 'You get a link to the review by email and a person reads it. If it is useful, we can agree a scope in writing before any work starts.'},
                },
            ],
        })
        return render_template('website-review.html', base=base, seo=seo, structured=structured,
                               support_email='support@reachmarkdigital.xyz')

    @app.post('/api/public/review')
    def review_offer_scan():
        from web.funnel import record as funnel_record
        body = request.get_json(silent=True) or {}
        url = _normalize_url(body.get('url') or request.form.get('url') or '')
        if not url:
            return jsonify(error='Enter a public website URL, for example yourbusiness.com.'), 400
        if _limited(db, 'scan', SCAN_RATE_HOUR):
            return jsonify(error='This free check is limited to a few tries per hour from one network. Try again later.',
                           rate_limited=True), 429
        try:
            funnel_record(db, now, 'audit_started', {'url_host': _host(url), 'surface': 'review'})
        except Exception:
            pass
        try:
            payload = preview_leaks(url)
        except Exception:
            log('review', 'public review check failed')
            return jsonify(error='This check could not finish. The site may have blocked it. That is inconclusive, not a fault.',
                           blocked=True), 502
        # An unreadable or blocked page is inconclusive. Storing it as a "report"
        # would turn "we saw nothing" into "there is nothing", so no scan is kept.
        if payload.get('ok'):
            token = create_scan(db, now, url, payload)
            payload['token'] = token
            payload['report_url'] = report_url(token)
            payload['ask_copy'] = True
        else:
            payload['token'] = ''
            payload['report_url'] = ''
            payload['ask_copy'] = False
        payload['account_required'] = False
        try:
            funnel_record(db, now, 'audit_completed', {
                'observed': payload.get('observed'),
                'leak_count': payload.get('leak_count'),
                'blocked': payload.get('blocked'),
                'surface': 'review',
            })
        except Exception:
            pass
        log('review', 'Website review ran on ' + (_host(url) or 'a supplied URL'))
        return jsonify(payload)

    @app.post('/api/public/review/contact')
    def review_offer_contact():
        from web.accounts import valid_email
        from web.funnel import record as funnel_record
        body = request.get_json(silent=True) or request.form or {}
        if str(body.get('company_url') or '').strip():
            return jsonify(error='This request could not be accepted.'), 400
        token = str(body.get('token') or '').strip()
        if not re.fullmatch(r'[a-f0-9]{32}', token):
            return jsonify(error='That review link is not valid. Run the check again.'), 400
        scan = _load(db, token)
        if not scan:
            return jsonify(error='That review has expired. Run the check again.'), 404
        if _expired(scan):
            return jsonify(error='That review link has expired. Run the check again.'), 410
        email = str(body.get('email') or '').strip().lower()
        if not valid_email(email):
            return jsonify(error='Enter a valid email address so the review can reach you.'), 400
        name = str(body.get('name') or '').strip()[:120]
        business = str(body.get('business') or '').strip()[:200]
        if body.get('consent') is not True:
            return jsonify(error='Please confirm that Reachmark may email you about this review.'), 400
        if scan.get('email') and str(scan['email']).lower() != email:
            return jsonify(error='This review already belongs to another email address. Run a new check.'), 409
        if scan.get('email') == email:
            return jsonify(ok=True, report_url=report_url(token), delivery='already', message='Your review is already saved.'), 200
        if _limited(db, 'contact', CONTACT_RATE_HOUR):
            return jsonify(error='Too many requests from this network. Try again later.'), 429
        stamp = now()
        with db() as c:
            c.execute('UPDATE review_scans SET email=?,name=?,business=?,consent=1,state=?,updated=? WHERE token=?',
                      (email, name, business, 'requested', stamp, token))
        scan.update({'email': email, 'name': name, 'business': business})
        payload = json.loads(scan.get('payload') or '{}')
        link = report_url(token)
        # Surface the lead where the owner already works: the enquiries inbox.
        message = (
            f'Website review requested for {scan.get("url")}\n\n'
            f'Name: {name or "(not given)"}\nBusiness: {business or "(not given)"}\n'
            f'Email: {email}\nReport: {link}\n\n'
            'Measured findings:\n' + '\n'.join(
                f'- {l.get("title") or l.get("key")}: {l.get("leak") or ""}'
                for l in (payload.get('leaks') or [])
            )
        )
        with db() as c:
            c.execute(
                'INSERT INTO enquiries(id,name,email,business,kind,budget,timeline,message,sample,fingerprint,status,notes,created,updated) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (uuid.uuid4().hex, name or 'Website owner', email, business, 'Website review', '',
                 '', message[:5000], '', _ip_hash(), 'New', '', stamp, stamp),
            )
        delivery = _send(
            email,
            f'Your website review — {scan.get("host") or "Reachmark"}',
            requester_text(scan, payload, name),
            'Your website review',
            link,
            'Open the review',
            db,
        )
        from web.accounts import support_email
        owner_delivery = _send(
            support_email(),
            f'Website review lead — {scan.get("host") or scan.get("url")} ({email})',
            owner_text(scan, payload),
            'New website review request',
            link,
            'Read the review',
            db,
        )
        try:
            funnel_record(db, now, 'enquiry', {'kind': 'Website review', 'host': scan.get('host')})
        except Exception:
            pass
        log('lead', f'Website review lead: {scan.get("host")} ({email})')
        return jsonify(ok=True, report_url=link, delivery=delivery, owner_delivery=owner_delivery,
                       message='Saved. Keep this link or forward it.'), 201

    @app.get('/report/<token>')
    def review_offer_report(token):
        scan = _load(db, token) if re.fullmatch(r'[a-f0-9]{32}', token) else None
        if not scan:
            abort(404)
        if _expired(scan):
            return render_template('review-report.html', expired=True, scan=scan, payload={}, rows=[],
                                   base=_base(), support_email='support@reachmarkdigital.xyz'), 410
        try:
            payload = json.loads(scan.get('payload') or '{}')
        except ValueError:
            payload = {}
        try:
            from web.funnel import record as funnel_record
            funnel_record(db, now, 'report_viewed', {'surface': 'public_review'})
        except Exception:
            pass
        return render_template('review-report.html', expired=False, scan=scan, payload=payload,
                               base=_base(), support_email='support@reachmarkdigital.xyz',
                               rows=[dict(l, severity=severity_for(l.get('weight')))
                                     for l in (payload.get('leaks') or [])])

    from web.leak_index import register_leak_index
    register_leak_index(app, db)
