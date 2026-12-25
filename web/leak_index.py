"""Public aggregate index of completed, readable website audits.

Only aggregate counts are exposed. Domains, business names, contact details,
report tokens, and raw evidence are never rendered on this page.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlparse

from flask import render_template


MIN_COHORT = 3


def _host(value):
    try:
        return (urlparse(value or '').hostname or '').lower().removeprefix('www.')
    except ValueError:
        return ''


def _json(value, fallback):
    try:
        return json.loads(value) if value else fallback
    except (TypeError, ValueError):
        return fallback


def collect_index(db):
    """Build distinct-site cohorts from the latest successful stored observations."""
    cohorts = {
        'lagos': {'label': 'Lagos', 'sites': set(), 'issues': Counter(), 'latest': ''},
        'remote': {'label': 'Remote', 'sites': set(), 'issues': Counter(), 'latest': ''},
        'unspecified': {'label': 'Location not recorded', 'sites': set(), 'issues': Counter(), 'latest': ''},
    }
    seen_hosts = set()

    with db() as c:
        tables = {row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'site_audits' in tables and 'leads' in tables:
            rows = c.execute(
                "SELECT a.lead_id,a.url,a.status,a.observations,a.gaps,a.created,l.city "
                "FROM site_audits a JOIN leads l ON l.id=a.lead_id "
                "ORDER BY a.created DESC"
            ).fetchall()
            latest_leads = set()
            for row in rows:
                lead_id = row['lead_id']
                if lead_id in latest_leads:
                    continue
                latest_leads.add(lead_id)
                observations = _json(row['observations'], {})
                if row['status'] != 'LIVE' or not observations.get('ok'):
                    continue
                host = _host(row['url'])
                if not host or host in seen_hosts:
                    continue
                seen_hosts.add(host)
                city = (row['city'] or '').strip().lower()
                cohort_key = 'lagos' if 'lagos' in city else 'remote' if city else 'unspecified'
                cohort = cohorts[cohort_key]
                cohort['sites'].add(host)
                cohort['latest'] = max(cohort['latest'], row['created'] or '')
                gaps = _json(row['gaps'], {})
                for gap in gaps.get('gaps') or []:
                    key = str(gap.get('key') or '').strip()
                    if key:
                        cohort['issues'][key] += 1

        # Free public reviews also count, but their form does not collect location.
        if 'review_scans' in tables:
            scans = c.execute(
                "SELECT host,url,payload,created FROM review_scans ORDER BY created DESC"
            ).fetchall()
            for row in scans:
                payload = _json(row['payload'], {})
                if not payload.get('ok') or not payload.get('observed') or payload.get('blocked'):
                    continue
                host = _host(row['url']) or (row['host'] or '').lower().removeprefix('www.')
                if not host or host in seen_hosts:
                    continue
                seen_hosts.add(host)
                cohort = cohorts['unspecified']
                cohort['sites'].add(host)
                cohort['latest'] = max(cohort['latest'], row['created'] or '')
                for leak in payload.get('leaks') or []:
                    key = str(leak.get('key') or '').strip()
                    if key:
                        cohort['issues'][key] += 1

    from web.opportunity import LEAK_COPY
    published = []
    for key in ('lagos', 'remote', 'unspecified'):
        cohort = cohorts[key]
        count = len(cohort['sites'])
        if count < MIN_COHORT:
            continue
        issues = [
            {'title': (LEAK_COPY.get(issue) or {}).get('title', issue.replace('_', ' ').title()),
             'count': issue_count}
            for issue, issue_count in cohort['issues'].most_common()
            if issue_count >= MIN_COHORT
        ][:5]
        try:
            checked = datetime.fromisoformat(cohort['latest'].replace('Z', '+00:00')).strftime('%d %b %Y')
        except (TypeError, ValueError):
            checked = ''
        published.append({'key': key, 'label': cohort['label'], 'sites': count,
                          'issues': issues, 'checked': checked})
    total = sum(item['sites'] for item in published)
    return {'cohorts': published, 'total': total, 'minimum': MIN_COHORT,
            'has_data': bool(published)}


def register_leak_index(app, db):
    @app.get('/leak-index')
    def website_leak_index():
        from web.review_offer import _base
        base = _base()
        seo = {
            'title': 'Lagos & Remote Website Leak Index | Reachmark',
            'description': 'An anonymised index of recurring website issues found in completed, readable audits. Counts are published only for groups of at least three websites.',
            'canonical': base + '/leak-index',
        }
        index = collect_index(db)
        return render_template('leak-index.html', index=index, seo=seo)
