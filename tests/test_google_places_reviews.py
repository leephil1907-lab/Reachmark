"""Public Google reviews via Places API: parsing, attribution, merge and render.

These tests never touch Google. ``requests.get`` is patched in every test that
reaches the fetch layer. Nothing is written to the database: Google's current
Places policy does not permit storing review content.
"""
import json
import os
import unittest
from unittest.mock import patch

from web import google_places_reviews
import tests.test_app as test_app
from tests.test_app import module


class _Resp:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class _ExplodingDB:
    """If public_data tries to read or write SQLite, the test fails loudly."""

    def __call__(self):
        raise AssertionError('review content must not be stored')


PLACE = {
    'id': 'ChIJreachmark',
    'displayName': {'text': 'Reachmark Digital'},
    'rating': 4.9,
    'userRatingCount': 23,
    'googleMapsUri': 'https://maps.google.com/?cid=123',
    'reviews': [
        {
            'rating': 5,
            'text': {'text': 'Google translation we should not prefer.'},
            'originalText': {
                'text': 'Clear, useful work and a site that finally explains what we do.'
            },
            'relativePublishTimeDescription': '2 weeks ago',
            'publishTime': '2026-11-20T10:00:00Z',
            'authorAttribution': {
                'displayName': 'Ada',
                'uri': 'https://maps.google.com/contrib/1',
                'photoUri': 'https://lh3.googleusercontent.com/a/avatar=s64',
            },
            'googleMapsUri': 'https://maps.google.com/review/1',
            'flagContentUri': 'https://maps.google.com/review/1/flag',
        },
        {
            'rating': 1,
            'text': {'text': 'An honest low rating we still show because it is real.'},
            'relativePublishTimeDescription': 'a month ago',
            'publishTime': '2026-11-01T10:00:00Z',
            'authorAttribution': {'displayName': 'Bola'},
        },
        {
            'rating': 9,  # malformed -> dropped, never rendered as zero stars
            'text': {'text': 'bad data'},
            'publishTime': '2026-10-01T10:00:00Z',
        },
    ],
}


class GooglePlacesReviewTests(unittest.TestCase):
    def setUp(self):
        self.saved = {key: os.environ.pop(key, None) for key in (
            'GOOGLE_PLACES_API_KEY', 'GOOGLE_PLACE_ID', 'GOOGLE_PLACES_PLACE_ID')}

    def tearDown(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_missing_key_or_place_id_never_calls_google(self):
        with patch('web.google_places_reviews.requests.get') as get:
            data = google_places_reviews.public_data(_ExplodingDB())
        self.assertFalse(data['configured'])
        self.assertEqual(data['reviews'], [])
        get.assert_not_called()

        os.environ['GOOGLE_PLACES_API_KEY'] = 'test-key'
        with patch('web.google_places_reviews.requests.get') as get:
            data = google_places_reviews.public_data(_ExplodingDB())
        self.assertFalse(data['configured'])
        get.assert_not_called()

    def test_parses_reviews_original_text_and_full_author_attribution(self):
        os.environ['GOOGLE_PLACES_API_KEY'] = 'super-secret-key'
        os.environ['GOOGLE_PLACE_ID'] = 'ChIJreachmark'
        with patch('web.google_places_reviews.requests.get', return_value=_Resp(200, PLACE)) as get:
            data = google_places_reviews.public_data(_ExplodingDB())

        self.assertTrue(data['ok'])
        self.assertEqual(data['rating'], 4.9)
        self.assertEqual(data['count'], 23)
        self.assertEqual(data['maps_url'], 'https://maps.google.com/?cid=123')
        self.assertEqual(len(data['reviews']), 2)  # malformed 9-star row dropped
        self.assertEqual([r['rating'] for r in data['reviews']], [5, 1])
        first = data['reviews'][0]
        self.assertEqual(first['author'], 'Ada')
        self.assertEqual(first['author_url'], 'https://maps.google.com/contrib/1')
        self.assertEqual(first['avatar'], 'https://lh3.googleusercontent.com/a/avatar=s64')
        # The reviewer's original words win over Google's translation.
        self.assertIn('Clear, useful work', first['text'])
        self.assertNotIn('translation', first['text'])
        self.assertEqual(first['url'], 'https://maps.google.com/review/1')
        self.assertEqual(first['flag_url'], 'https://maps.google.com/review/1/flag')

        url, kwargs = get.call_args
        self.assertEqual(url[0], 'https://places.googleapis.com/v1/places/ChIJreachmark')
        self.assertEqual(kwargs['headers']['X-Goog-Api-Key'], 'super-secret-key')
        self.assertIn('reviews', kwargs['headers']['X-Goog-FieldMask'])
        self.assertNotIn('super-secret-key', json.dumps(data))

    def test_bad_key_and_network_error_are_reported_not_raised(self):
        os.environ['GOOGLE_PLACES_API_KEY'] = 'bad'
        os.environ['GOOGLE_PLACE_ID'] = 'ChIJreachmark'
        with patch('web.google_places_reviews.requests.get', return_value=_Resp(403, {})):
            data = google_places_reviews.public_data(_ExplodingDB())
        self.assertFalse(data['ok'])
        self.assertEqual(data['reviews'], [])
        self.assertIn('401/403', data['reason'])
        self.assertEqual(data['maps_url'],
                         'https://www.google.com/maps/place/?q=place_id:ChIJreachmark')

        import requests
        with patch('web.google_places_reviews.requests.get',
                   side_effect=requests.RequestException('boom')):
            data = google_places_reviews.public_data(_ExplodingDB())
        self.assertEqual(data['reviews'], [])
        self.assertIn('failed', data['reason'])

    def test_site_reviews_merge_newest_first_and_google_echo_is_not_duplicated(self):
        google = google_places_reviews._parse_place(PLACE, 'ChIJreachmark')
        site = [
            {'name': 'Chidi', 'business': 'Studio', 'rating': 5,
             'text': 'A separate on-site review.', 'created': '2026-11-25T10:00:00+00:00'},
            {'name': 'Ada', 'business': '',
             'rating': 5, 'text': 'Clear, useful work and a site that finally explains what we do.',
             'created': '2026-11-20T10:00:00+00:00'},
        ]
        only = google_places_reviews.site_only(site, google)
        self.assertEqual([r['name'] for r in only], ['Chidi'])
        wall = google_places_reviews.wall(site, google)
        self.assertEqual(wall[0]['source'], 'site')
        self.assertEqual(wall[0]['name'], 'Chidi')
        self.assertEqual(sum(1 for r in wall if 'Clear, useful work' in r['text']), 1)
        google_item = next(r for r in wall if r['source'] == 'google')
        self.assertTrue(google_item['author_url'])
        self.assertTrue(google_item['avatar'])


class GoogleReviewsRenderTests(unittest.TestCase):
    setUp = test_app.ProspectTests.setUp
    tearDown = test_app.ProspectTests.tearDown

    def _data(self, **overrides):
        data = {
            'configured': True, 'ok': True, 'rating': 4.9, 'count': 23,
            'maps_url': 'https://maps.google.com/?cid=123',
            'fetched_at': '2026-12-05T10:00:00+00:00', 'stale': False, 'reason': '',
            'reviews': [{
                'author': 'Ada',
                'author_url': 'https://maps.google.com/contrib/1',
                'avatar': 'https://lh3.googleusercontent.com/a/avatar=s64',
                'rating': 5,
                'text': 'Clear, useful work and a site that finally explains what we do.',
                'relative': '2 weeks ago', 'published_at': '2026-11-20T10:00:00Z',
                'url': 'https://maps.google.com/review/1',
                'flag_url': 'https://maps.google.com/review/1/flag',
            }],
        }
        data.update(overrides)
        return data

    def test_reviews_page_shows_google_reviews_with_attribution(self):
        with patch.object(module.google_places_reviews, 'public_data', return_value=self._data()):
            response = self.client.get('/reviews')
        body = response.get_data(as_text=True)
        self.assertIn('class="google-reviews"', body)
        self.assertIn('Clear, useful work and a site that finally explains what we do.', body)
        self.assertIn('23 Google reviews', body)
        self.assertIn('https://maps.google.com/review/1', body)
        self.assertIn('https://maps.google.com/contrib/1', body)
        self.assertIn('https://lh3.googleusercontent.com/a/avatar=s64', body)
        self.assertIn('View on Google', body)
        self.assertIn('translate="no">Google Maps</a>', body)
        self.assertIn('How Google handles reviews', body)
        self.assertIn('googleusercontent.com', response.headers['Content-Security-Policy'])

    def test_home_merges_google_review_into_client_words(self):
        with patch.object(module.google_places_reviews, 'public_data', return_value=self._data()):
            body = self.client.get('/').get_data(as_text=True)
        self.assertIn('rm-quote--google', body)
        self.assertIn('Clear, useful work and a site that finally explains what we do.', body)
        self.assertIn('rm-avatar', body)
        self.assertIn('translate="no">Google Maps</a>', body)
        self.assertIn('4.9', body)

    def test_unconfigured_pages_keep_the_google_profile_links(self):
        empty = {'configured': False, 'ok': False, 'rating': None, 'count': None,
                 'reviews': [], 'maps_url': '', 'fetched_at': None, 'stale': False,
                 'reason': 'not configured'}
        with patch.object(module.google_places_reviews, 'public_data', return_value=empty):
            reviews = self.client.get('/reviews').get_data(as_text=True)
            home = self.client.get('/').get_data(as_text=True)
        self.assertIn('Find Reachmark Digital on Google', reviews)
        self.assertNotIn('class="google-reviews"', reviews)
        self.assertIn('https://share.google/Nt8yNTpGW2DX4ExQH', reviews)
        self.assertNotIn('rm-quote--google', home)
        self.assertIn('https://share.google/Nt8yNTpGW2DX4ExQH', home)

    def test_google_text_is_escaped_and_key_is_never_rendered(self):
        evil = self._data(reviews=[{
            'author': '<b>Ada</b>', 'author_url': '', 'avatar': '',
            'rating': 5, 'text': '<script>alert(1)</script> real review',
            'relative': 'today', 'published_at': '2026-12-05T10:00:00Z',
            'url': 'https://maps.google.com/review/1', 'flag_url': '',
        }])
        with patch.dict(os.environ, {'GOOGLE_PLACES_API_KEY': 'never-render-this',
                                     'GOOGLE_PLACE_ID': 'ChIJreachmark'}):
            with patch.object(module.google_places_reviews, 'public_data', return_value=evil):
                body = self.client.get('/reviews').get_data(as_text=True)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', body)
        self.assertNotIn('<script>alert(1)</script>', body)
        self.assertNotIn('never-render-this', body)

    def test_site_review_page_still_has_one_form_and_one_empty_state(self):
        with patch.object(module.google_places_reviews, 'public_data', return_value=self._data()):
            body = self.client.get('/reviews').get_data(as_text=True)
        self.assertEqual(body.count('id="review-form"'), 1)
        self.assertEqual(body.count('id="client-review-list"'), 1)
        self.assertIn('No reviews have been left here yet.', body)


if __name__ == '__main__':
    unittest.main()
