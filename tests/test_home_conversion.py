"""Home-page conversion patterns: real proof, a second path, and clear prices.

The Google payload is mocked; these tests never call Google. They assert that
the page only prints a rating when Google supplied one, that example findings
stay labelled as examples, and that the published studio prices are visible.
"""
import unittest
from unittest.mock import patch

from tests.test_app import module
from web import google_places_reviews

GOOGLE = {
    'configured': True,
    'ok': True,
    'rating': 5.0,
    'count': 6,
    'reviews': [{
        'author': 'A real reviewer',
        'author_url': 'https://maps.google.com/contrib/1',
        'avatar': '',
        'rating': 5,
        'text': 'Clear, useful work and a site that finally explains what we do.',
        'relative': 'a month ago',
        'published_at': '2026-11-01T12:00:00Z',
        'url': 'https://maps.google.com/review/1',
    }],
    'maps_url': 'https://maps.google.com/?cid=123',
    'fetched_at': '2026-12-05T00:00:00+00:00',
    'stale': False,
    'reason': '',
}

EMPTY = {
    'configured': False, 'ok': False, 'rating': None, 'count': None,
    'reviews': [], 'maps_url': '', 'fetched_at': None, 'stale': False,
    'reason': 'Google reviews are not configured.',
}


class HomeConversionTests(unittest.TestCase):
    def setUp(self):
        self.client = module.app.test_client()

    def page(self, google):
        with patch.object(google_places_reviews, 'public_data', return_value=google):
            response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_real_google_rating_is_the_hero_proof(self):
        page = self.page(GOOGLE)
        self.assertIn('hx-google', page)
        self.assertIn('5.0<small>/5</small>', page)
        self.assertIn('6 Google reviews', page)
        self.assertIn('Google reviews', page)
        self.assertIn('rm-quote-rating', page)
        self.assertIn('A real reviewer', page)
        self.assertIn('https://maps.google.com/review/1', page)

    def test_missing_google_rating_keeps_an_honest_link_not_a_number(self):
        page = self.page(EMPTY)
        self.assertIn('Read our Google reviews', page)
        self.assertNotIn('hx-google-score', page)

    def test_public_counter_is_not_shown_and_google_link_remains(self):
        pulse = {
            'library': {'reviews': 10, 'sectors': 10},
            'checks': 1, 'reports': 0, 'published': 0, 'rating': None,
            'latest': None, 'events': [], 'reviews': [], 'clock': '12:00',
        }
        with patch.object(google_places_reviews, 'public_data', return_value=EMPTY), \
                patch.object(module, 'public_pulse', return_value=pulse):
            page = self.client.get('/').get_data(as_text=True)
        self.assertNotIn('free site check run', page.lower())
        self.assertNotIn('free site checks run', page.lower())
        self.assertIn('Read our Google reviews', page)

    def test_second_cta_catches_the_no_website_segment(self):
        page = self.page(EMPTY)
        self.assertIn('I don&#39;t have a website yet', page)
        self.assertIn('href="/enquire?plan=build"', page)

    def test_example_findings_are_labelled_as_examples(self):
        page = self.page(EMPTY)
        self.assertIn('x-outcomes', page)
        self.assertIn('Example finding', page)
        self.assertIn('examples, not client results', page)
        self.assertNotIn('proven results', page.lower())

    def test_homepage_targets_business_owners_and_has_slim_navigation(self):
        page = self.page(EMPTY)
        self.assertIn('service businesses', page.lower())
        self.assertIn('href="/review"', page)
        self.assertIn('href="/showcase"', page)
        self.assertIn('href="/pricing"', page)
        self.assertIn('href="/about"', page)
        self.assertNotIn('>Platform</a>', page)
        self.assertNotIn('>Services</a>', page)
        self.assertNotIn('nonce-only scripts', page.lower())
        self.assertNotIn('rm-log-col', page)

    def test_paid_entry_and_studio_prices_are_visible(self):
        page = self.page(EMPTY)
        self.assertIn('Deep audit', page)
        self.assertIn('$497', page)
        self.assertIn('from $3,500', page)
        self.assertIn('$6,000', page)
        self.assertIn('Prices in USD', page)
        self.assertIn('href="/enquire?plan=audit"', page)
        self.assertIn('href="/enquire?plan=outreach"', page)


if __name__ == '__main__':
    unittest.main()
