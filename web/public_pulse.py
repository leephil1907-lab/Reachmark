"""Honest public signals for the marketing pages.

The home page should feel like a working studio, not an empty lobby. This module
only reports facts the application already knows: how many concept reviews exist,
how many free site checks have run, how many review links have been opened, and
the few client reviews the owner has published.

It never invents customers, ratings, testimonials or traffic. When a count is
zero the template simply omits that cell. If the database cannot be read, the
library numbers still render and the live strip degrades quietly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

WAT = timezone(timedelta(hours=1))  # Lagos: West Africa Time, no daylight saving.


def _stamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _latest(candidates):
    """Return the newest candidate dict that carries a parseable timestamp."""
    stamped = [(when, item) for item in candidates if (when := _stamp(item.get('when')))]
    if not stamped:
        return None
    return max(stamped, key=lambda pair: pair[0])[1]


def library_stats(samples):
    rows = list(samples or [])
    return {
        'reviews': len(rows),
        'sectors': len({row.get('category') for row in rows if row.get('category')}),
    }


def public_pulse(db, samples, clock=None):
    now = clock or datetime.now(timezone.utc)
    out = {
        'library': library_stats(samples),
        'checks': 0,
        'reports': 0,
        'published': 0,
        'rating': None,
        'latest': None,
        'events': [],
        'reviews': [],
        'clock': now.astimezone(WAT).strftime('%H:%M'),
    }
    try:
        with db() as c:
            checks = c.execute('SELECT COUNT(*), MAX(created) FROM review_scans').fetchone()
            report = c.execute(
                "SELECT COALESCE(SUM(views),0), MAX(last_view) FROM review_links WHERE status='ready'"
            ).fetchone()
            published = c.execute(
                'SELECT COUNT(*), AVG(rating), MAX(created) FROM client_reviews WHERE approved=1'
            ).fetchone()
            reviews = [dict(row) for row in c.execute(
                'SELECT name, business, rating, text, created FROM client_reviews '
                'WHERE approved=1 ORDER BY created DESC LIMIT 3'
            )]
            events = [dict(row) for row in c.execute(
                "SELECT kind, at FROM ("
                " SELECT 'check' AS kind, created AS at FROM review_scans"
                " UNION ALL"
                " SELECT 'report' AS kind, last_view AS at FROM review_links"
                "  WHERE status='ready' AND last_view IS NOT NULL"
                " UNION ALL"
                " SELECT 'review' AS kind, created AS at FROM client_reviews"
                "  WHERE approved=1"
                ") WHERE at IS NOT NULL ORDER BY at DESC LIMIT 5"
            )]
    except Exception:
        return out

    out['checks'] = int(checks[0] or 0) if checks else 0
    out['reports'] = int(report[0] or 0) if report else 0
    out['published'] = int(published[0] or 0) if published else 0
    if out['published'] >= 3 and published and published[1] is not None:
        out['rating'] = round(float(published[1]), 1)
    out['reviews'] = reviews
    out['events'] = [{'kind': row['kind'], 'when': row['at']} for row in events
                     if _stamp(row['at'])]

    out['latest'] = out['events'][0] if out['events'] else _latest([
        {'kind': 'check', 'when': checks[1] if checks else None},
        {'kind': 'report', 'when': report[1] if report else None},
        {'kind': 'review', 'when': published[2] if published else None},
    ])
    return out
