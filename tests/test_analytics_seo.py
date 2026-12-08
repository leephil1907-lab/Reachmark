"""Analytics coverage and search metadata on the public marketing pages.

These are deliberately content-level checks: they pin the tags a crawler or a
browser sees, not the implementation detail of which partial rendered them.
"""
import json
import os
import re
import unittest
from unittest.mock import patch

import tests.test_app as test_app
import web.app as module

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GA4 = 'G-3T3SXLG2XT'
GT = 'GT-KVHJTVJ2'
CARD = 'social-card-v2.png'

PUBLIC_PAGES = (
    '/', '/about', '/review', '/pricing', '/reviews', '/showcase',
    '/showcase/ember-coffee', '/enquire', '/receptionist', '/sourcing',
    '/sending', '/sample-report', '/need', '/app',
)
CANONICAL_PAGES = (
    '/', '/about', '/review', '/pricing', '/reviews', '/showcase', '/enquire',
    '/receptionist', '/sourcing', '/sending', '/sample-report', '/need',
    '/privacy', '/terms', '/disclosure', '/app',
)


class AnalyticsSeoTests(unittest.TestCase):
    setUp = test_app.ProspectTests.setUp
    tearDown = test_app.ProspectTests.tearDown

    def page(self, path):
        response = self.client.get(path, headers={'Host': 'reachmarkdigital.xyz'})
        self.assertEqual(response.status_code, 200, path)
        return response.get_data(as_text=True)

    def test_ga4_and_google_tag_load_on_every_public_page(self):
        for path in PUBLIC_PAGES:
            body = self.page(path)
            self.assertEqual(body.count('googletagmanager.com/gtag/js'), 1, f'double or missing GA on {path}')
            self.assertIn(GA4, body, path)
            self.assertIn(GT, body, path)
            self.assertNotIn('GTM-', body, f'unexpected GTM container on {path}')

    def test_analytics_can_be_disabled_on_staging(self):
        with patch.dict(os.environ, {'ANALYTICS_DISABLED': '1'}):
            body = self.page('/')
        self.assertNotIn('googletagmanager.com/gtag/js', body)
        self.assertNotIn(GA4, body)
        self.assertNotIn(GT, body)

    def test_adsense_can_be_disabled_on_staging(self):
        with patch.object(module, 'ADSENSE_CLIENT', ''):
            body = self.page('/about')
        self.assertNotIn('adsbygoogle.js', body)
        self.assertNotIn('google-adsense-account', body)
        with patch.object(module, 'ADSENSE_CLIENT', ''):
            self.assertEqual(self.client.get('/ads.txt').status_code, 404)

    def test_signup_has_analytics_and_sign_up_event(self):
        body = self.page('/signup')
        self.assertIn(GA4, body)
        self.assertIn("gtag('event','sign_up'", body)

    def test_lead_forms_fire_generate_lead(self):
        for path in ('/review', '/need'):
            self.assertIn('generate_lead', self.page(path), path)
        with open(os.path.join(ROOT, 'static', 'enquiry.js'), encoding='utf-8') as fh:
            self.assertIn("gtag('event','generate_lead'", fh.read())
        self.assertIn('/static/enquiry.js', self.page('/enquire'))

    def test_pricing_fires_begin_checkout(self):
        body = self.page('/pricing')
        self.assertIn("gtag('event','begin_checkout'", body)

    def test_each_indexable_page_has_exactly_one_canonical(self):
        for path in CANONICAL_PAGES:
            body = self.page(path)
            count = len(re.findall(r'<link[^>]+rel=["\']canonical["\']', body, re.I))
            self.assertEqual(count, 1, f'{path} has {count} canonicals')
            self.assertIn('https://reachmarkdigital.xyz', body, path)

    def test_public_pages_have_social_metadata_and_one_card(self):
        for path in CANONICAL_PAGES:
            body = self.page(path)
            self.assertRegex(body, r'<meta[^>]+property=["\']og:image["\']', path)
            self.assertRegex(body, r'<meta[^>]+name=["\']twitter:card["\']', path)
            self.assertIn(CARD, body, path)

    def test_sitemap_lists_app_without_a_fake_lastmod(self):
        body = self.client.get('/sitemap.xml', headers={'Host': 'reachmarkdigital.xyz'}).get_data(as_text=True)
        self.assertIn('/app</loc>', body)
        self.assertNotIn('lastmod', body)

    def test_unknown_google_verification_file_is_a_404(self):
        response = self.client.get('/googleabc123.html')
        self.assertEqual(response.status_code, 404)

    def test_need_has_a_description(self):
        body = self.page('/need')
        match = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']', body, re.S)
        self.assertIsNotNone(match)
        self.assertGreater(len(match.group(1).strip()), 40)

    def test_reviews_and_sample_report_emit_structured_data(self):
        reviews = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>',
            self.page('/reviews'), re.S)
        types = [json.loads(block).get('@type') for block in reviews]
        self.assertIn('CollectionPage', types)

        sample = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>',
            self.page('/sample-report'), re.S)
        types = [json.loads(block).get('@type') for block in sample]
        self.assertIn('CreativeWork', types)

    def test_private_opportunity_pages_are_not_analytics_tagged(self):
        with open(os.path.join(ROOT, 'templates', 'opportunity-report.html'), encoding='utf-8') as fh:
            source = fh.read()
        self.assertIn("{% if sample %}{% include '_analytics.html' %}{% endif %}", source)

    def test_google_setup_uses_current_ids_and_no_stale_host(self):
        with open(os.path.join(ROOT, 'google-setup.html'), encoding='utf-8') as fh:
            setup = fh.read()
        for stale in ('G-CPSB1EDNFE', 'GT-M6XWG99J', 'GTM-M3SJZ8S7', 'Railway'):
            self.assertNotIn(stale, setup)
        self.assertIn(GA4, setup)
        self.assertIn(GT, setup)


if __name__ == '__main__':
    unittest.main()
