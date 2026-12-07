"""Public Google reviews, read server-side from Places API (New).

The marketing pages must show *real* reviews or nothing. This module is the
Places-API route: the owner sets ``GOOGLE_PLACES_API_KEY`` and
``GOOGLE_PLACE_ID``, and the site reads that one place's public rating and the
handful of reviews Google exposes through the Places API.

Design rules, matching the rest of the studio:

* **Key-gated.** No key or no Place ID -> no request, no invented placeholder.
* **Server-side only.** The API key is sent in a request header and is never
  written into a template, URL, log line or error shown to a visitor.
* **Not stored.** Google's Places policy does not permit caching or storing
  review content, so this module fetches live for the page view and keeps
  nothing in the database. (Reviewer names and avatars are personal data; not
  storing them is also the safer default.)
* **Never fatal.** Any network/API problem returns an honest empty result; the
  templates fall back to the public Google profile links.
* **No cherry-picking.** Every review Google returns is rendered in Google's
  order, with the reviewer's avatar, name, profile link and a link back to the
  individual review on Google. We do not filter out low ratings.

Places API returns at most five reviews per place. The page says so and links
to the complete list on Google.
"""
from __future__ import annotations

import argparse
import os
import re
import urllib.parse
from datetime import datetime, timezone

import requests

DETAILS_ENDPOINT = 'https://places.googleapis.com/v1/places/'
SEARCH_ENDPOINT = 'https://places.googleapis.com/v1/places:searchText'
# Only the fields the page uses. A tight mask keeps cost and response size down.
FIELD_MASK = ','.join([
    'id',
    'displayName',
    'rating',
    'userRatingCount',
    'reviews',
    'googleMapsUri',
])
SEARCH_FIELD_MASK = ','.join([
    'places.id',
    'places.displayName',
    'places.formattedAddress',
    'places.googleMapsUri',
])
DEFAULT_TIMEOUT = 5


def api_key():
    """The server-side Places key, or ``''`` when unset."""
    return (os.getenv('GOOGLE_PLACES_API_KEY') or '').strip()


def place_id():
    """The public Google Place ID, or ``''`` when unset."""
    return (os.getenv('GOOGLE_PLACE_ID') or os.getenv('GOOGLE_PLACES_PLACE_ID') or '').strip()


def configured():
    return bool(api_key() and place_id())


def _now():
    return datetime.now(timezone.utc)


def _https(value):
    """Only return a web URL we are willing to put in an href/src."""
    text = str(value or '').strip()
    if text.startswith('https://') or text.startswith('http://'):
        return text
    return ''


def _fallback_maps_url(pid):
    if not pid:
        return ''
    return 'https://www.google.com/maps/place/?q=place_id:' + urllib.parse.quote(pid, safe='')


def _score(value):
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 5 else None


def _average(value):
    try:
        number = round(float(value), 1)
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 5 else None


def _count(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _text(value):
    if isinstance(value, dict):
        value = value.get('text')
    return str(value or '').strip()


def _stamp(value):
    """Parse Google/site timestamps; unknown dates sort to the bottom."""
    if not value:
        return 0.0
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _empty(reason, *, configured_flag=False, maps_url=''):
    return {
        'configured': configured_flag,
        'ok': False,
        'rating': None,
        'count': None,
        'reviews': [],
        'maps_url': maps_url,
        'fetched_at': None,
        'stale': False,
        'reason': reason,
    }


def _parse_place(payload, pid):
    """Map Google's Place Details JSON onto the page's review shape."""
    if not isinstance(payload, dict):
        return None
    maps_url = _https(payload.get('googleMapsUri')) or _fallback_maps_url(pid)
    reviews = []
    for item in payload.get('reviews') or []:
        if not isinstance(item, dict):
            continue
        score = _score(item.get('rating'))
        if score is None:
            # A malformed rating would render as zero stars. Drop the card
            # rather than misrepresent it; valid reviews are untouched.
            continue
        author = item.get('authorAttribution') or {}
        if not isinstance(author, dict):
            author = {}
        name = str(author.get('displayName') or '').strip() or 'Google user'
        published = str(item.get('publishTime') or '').strip()
        # Prefer the reviewer's original words when Google offers a translation.
        review_text = item.get('originalText') or item.get('text')
        reviews.append({
            'author': name,
            'author_url': _https(author.get('uri')),
            'avatar': _https(author.get('photoUri')),
            'rating': score,
            'text': _text(review_text),
            'relative': str(item.get('relativePublishTimeDescription') or '').strip(),
            'published_at': published if _stamp(published) else '',
            'url': _https(item.get('googleMapsUri')) or maps_url,
            'flag_url': _https(item.get('flagContentUri')),
        })
    return {
        'configured': True,
        'ok': True,
        'rating': _average(payload.get('rating')),
        'count': _count(payload.get('userRatingCount')),
        'reviews': reviews,
        'maps_url': maps_url,
        'fetched_at': None,
        'stale': False,
        'reason': '',
        'place_name': _text(payload.get('displayName')),
    }


def _fetch(pid, key, timeout=DEFAULT_TIMEOUT):
    """One bounded Place Details call. Returns ``(data, reason)``; never raises."""
    url = DETAILS_ENDPOINT + urllib.parse.quote(pid, safe='')
    headers = {
        'X-Goog-Api-Key': key,
        'X-Goog-FieldMask': FIELD_MASK,
    }
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        return None, f'Google Places request failed ({type(exc).__name__}).'
    if response.status_code in (401, 403):
        return None, ('Google Places rejected the key (401/403). Check that Places API (New) '
                      'is enabled, billing is on, and the key has no HTTP-referrer restriction.')
    if response.status_code == 404:
        return None, 'Google Places could not find that Place ID.'
    if response.status_code == 429:
        return None, 'Google Places rate limit reached (429).'
    if response.status_code >= 400:
        return None, f'Google Places returned HTTP {response.status_code}.'
    try:
        payload = response.json()
    except ValueError:
        return None, 'Google Places returned a non-JSON response.'
    data = _parse_place(payload, pid)
    if data is None:
        return None, 'Google Places returned an unexpected response.'
    if not data['reviews'] and not data['count']:
        return None, 'Google Places returned no public reviews for this place.'
    return data, ''


def public_data(db=None):
    """The review data a public page may render.

    Fetches live; nothing is written to ``db``. Returns a dict with ``reviews``
    (possibly empty), ``rating``/``count`` (only when Google provided them),
    ``maps_url`` and ``reason``. This function never raises and never exposes
    the API key.
    """
    key, pid = api_key(), place_id()
    if not key or not pid:
        return _empty('Google reviews are not configured.', configured_flag=False)

    data, reason = _fetch(pid, key)
    if data:
        data['fetched_at'] = _now().isoformat()
        return data
    return _empty(reason, configured_flag=True, maps_url=_fallback_maps_url(pid))


def _normal_text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().lower()


def _google_items(google):
    items = []
    for review in (google or {}).get('reviews') or []:
        items.append({
            'source': 'google',
            'name': review.get('author') or 'Google user',
            'business': '',
            'rating': review.get('rating'),
            'text': review.get('text') or '',
            'date': review.get('published_at') or '',
            'relative': review.get('relative') or '',
            'url': review.get('url') or '',
            'author_url': review.get('author_url') or '',
            'avatar': review.get('avatar') or '',
        })
    return items


def site_only(site_rows, google):
    """Site reviews, minus any that are an exact echo of a Google review.

    The owner may paste a Google review into the on-site form. The Google copy
    is the correctly attributed one, so the duplicate is dropped rather than
    showing the same words twice.
    """
    google_texts = {
        _normal_text(review.get('text'))
        for review in (google or {}).get('reviews') or []
        if len(_normal_text(review.get('text'))) >= 20
    }
    out = []
    for row in site_rows or []:
        text = str(row.get('text') or '').strip()
        normal = _normal_text(text)
        if normal and len(normal) >= 20 and normal in google_texts:
            continue
        rating = _score(row.get('rating'))
        out.append({
            'source': 'site',
            'name': str(row.get('name') or '').strip(),
            'business': str(row.get('business') or '').strip(),
            'rating': rating if rating is not None else 0,
            'text': text,
            'date': str(row.get('created') or '').strip(),
            'relative': '',
            'url': '',
            'author_url': '',
            'avatar': '',
        })
    return out


def wall(site_rows, google):
    """Newest-first wall of on-site and Google reviews, with source labels."""
    items = site_only(site_rows, google) + _google_items(google)
    items.sort(key=lambda item: _stamp(item.get('date')), reverse=True)
    return items


def resolve_places(query, timeout=10):
    """Find candidate Place IDs for a business name. Used only by the CLI."""
    key = api_key()
    if not key:
        return [], 'Google Places is not configured (set GOOGLE_PLACES_API_KEY).'
    if not (query or '').strip():
        return [], 'A business name and city are required.'
    try:
        response = requests.post(
            SEARCH_ENDPOINT,
            headers={'Content-Type': 'application/json', 'X-Goog-Api-Key': key,
                     'X-Goog-FieldMask': SEARCH_FIELD_MASK},
            json={'textQuery': query.strip(), 'maxResultCount': 8},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        return [], f'Google Places request failed ({type(exc).__name__}).'
    if response.status_code in (401, 403):
        return [], 'Google Places rejected the key (401/403).'
    if response.status_code >= 400:
        return [], f'Google Places returned HTTP {response.status_code}.'
    try:
        payload = response.json()
    except ValueError:
        return [], 'Google Places returned a non-JSON response.'
    rows = []
    for place in payload.get('places') or []:
        pid = str(place.get('id') or '').strip()
        if not pid:
            continue
        rows.append({
            'id': pid,
            'name': _text(place.get('displayName')),
            'address': str(place.get('formattedAddress') or '').strip(),
            'maps_url': _https(place.get('googleMapsUri')) or _fallback_maps_url(pid),
        })
    return rows, '' if rows else 'No matching places found.'


def _main(argv=None):
    parser = argparse.ArgumentParser(
        description='Resolve a Google Place ID for the public reviews panel.')
    parser.add_argument('--resolve', metavar='QUERY',
                        help='Business name and city, e.g. "Reachmark Digital, Lagos"')
    args = parser.parse_args(argv)
    if not args.resolve:
        parser.print_help()
        return 2
    rows, reason = resolve_places(args.resolve)
    if reason:
        print(reason)
        return 1
    for row in rows:
        print(f"{row['id']}\t{row['name']}\t{row['address']}")
    print('\nSet GOOGLE_PLACE_ID to the correct ID. Never paste the API key into a commit.')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
