"""Audit engine v2: security, rendered evidence and honest fallbacks."""
import json
import unittest
from unittest.mock import patch

import web.app as module
from web.audit_engine import _security_from_headers, capture_evidence, latest_evidence
from web.web_probe import gaps_from
from tests.test_app import ProspectTests


class AuditEngineTests(ProspectTests):
    def test_security_headers_are_read_without_inventing_absence(self):
        security = _security_from_headers({
            'Strict-Transport-Security': 'max-age=31536000',
            'Content-Security-Policy': "default-src 'self'; frame-ancestors 'none'",
            'X-Content-Type-Options': 'nosniff',
        }, True)
        self.assertTrue(security['checks']['hsts'])
        self.assertTrue(security['checks']['csp'])
        self.assertTrue(security['checks']['frame_protection'])
        self.assertTrue(security['checks']['no_sniff'])
        self.assertFalse(security['checks']['referrer_policy'])
        self.assertTrue(security['https'])

    def test_capture_records_headers_and_degrades_without_a_browser(self):
        lead = self.create()
        observations = {
            'ok': True, 'https': True, 'ms': 300, 'bytes': 12000,
            'headers': {'Content-Security-Policy': "default-src 'self'"},
            'signals': {'visible_words': 400, 'title': 'Example', 'h1_count': 1},
            'final_url': 'https://example.test/',
        }
        with patch('web.audit_engine._browser_capture',
                   return_value={'available': False, 'reason': 'No Chromium.'}):
            evidence = capture_evidence(module.db, lead, observations, module.now if hasattr(module, 'now') else '2026-12-05T10:00:00+00:00')
        self.assertTrue(evidence['security']['checks']['csp'])
        self.assertFalse(evidence['checks']['browser_capture'])
        stored = latest_evidence(module.db, lead['id'])
        self.assertIsNotNone(stored)
        self.assertEqual(stored['url'], 'https://example.test/')
        self.assertFalse(stored['checks']['browser_capture'])

    def test_crawl_reads_only_prioritised_same_host_pages(self):
        from web.audit_engine import _crawl_pages
        observations = {'ok': True, 'signals': {'internal_links': [
            'https://example.test/contact', 'https://example.test/services']}}
        with patch('web.web_probe.observe', return_value={
            'ok': True, 'status': 200,
            'signals': {'title': 'Contact', 'visible_words': 220, 'form_count': 1, 'h1_count': 1},
        }) as fetch:
            pages = _crawl_pages('https://example.test/', observations, limit=1)
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]['url'], 'https://example.test/contact')
        self.assertEqual(pages[0]['forms'], 1)
        fetch.assert_called_once()

    def test_rendered_findings_feed_the_ranked_gaps(self):
        lead = self.create()
        signals = {'visible_words': 500, 'title': 'Example', 'meta_description': 'x', 'h1_count': 1,
                   'has_contact_link': True, 'form_count': 1, 'img_count': 1, 'lang': 'en'}
        observations = {
            'ok': True, 'https': True, 'ms': 300, 'headers': {},
            'signals': signals, 'final_url': 'https://example.test/',
            'evidence': {
                'security': {'headers': {}},
                'checks': {
                    'browser_capture': True, 'https': True,
                    'horizontal_overflow_px': 42, 'small_tap_count': 3,
                    'unlabeled_field_count': 2, 'forms_without_submit': 1,
                    'load_ms': 5200,
                },
            },
        }
        ranking = gaps_from(observations, lead)
        keys = [g['key'] for g in ranking['gaps']]
        for key in ('mobile_horizontal_overflow', 'small_tap_targets', 'form_fields_unlabeled',
                    'form_without_submit', 'slow_render', 'missing_csp'):
            self.assertIn(key, keys)
        self.assertGreater(ranking['score'], 0)

    def test_missing_browser_is_not_turned_into_layout_claims(self):
        lead = self.create()
        observations = {
            'ok': True, 'https': True, 'ms': 100,
            'headers': {'Strict-Transport-Security': 'max-age=1', 'Content-Security-Policy': "default-src 'self'",
                        'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff',
                        'Referrer-Policy': 'strict-origin-when-cross-origin'},
            'signals': {'visible_words': 500, 'title': 'Example', 'meta_description': 'x', 'h1_count': 1,
                        'has_contact_link': True, 'form_count': 1, 'img_count': 1, 'lang': 'en'},
            'evidence': {'security': {'headers': {}}, 'checks': {'browser_capture': False}},
        }
        keys = [g['key'] for g in gaps_from(observations, lead)['gaps']]
        self.assertNotIn('mobile_horizontal_overflow', keys)
        self.assertNotIn('small_tap_targets', keys)
        self.assertNotIn('form_fields_unlabeled', keys)

    def test_report_carries_capture_summary_into_evidence(self):
        from web.opportunity import build_report, ensure_tables, save_report
        ensure_tables(module.db)
        lead = self.create()
        with module.db() as c:
            c.execute("UPDATE leads SET website=?, audit_status='LIVE' WHERE id=?",
                      ('https://example.test/', lead['id']))
        evidence = {'id': 'e1', 'captured_at': '2026-12-05T10:00:00Z', 'url': 'https://example.test/',
                    'desktop': '/static/audit-evidence/x/desktop.png', 'mobile': '',
                    'metrics': {}, 'security': {'checks': {'csp': True}},
                    'checks': {'browser_capture': True, 'csp': True}}
        with patch('web.audit_engine.latest_evidence', return_value=evidence):
            lead = dict(lead, website='https://example.test/', audit_status='LIVE')
            report = build_report(module.db, lead, module.now) if hasattr(module, 'now') else build_report(module.db, lead, lambda: '2026-12-05T10:00:00+00:00')
        self.assertIn('capture', report['evidence'])
        self.assertTrue(report['evidence']['capture']['browser_capture'])
        self.assertEqual(report['evidence']['capture']['desktop'], evidence['desktop'])


if __name__ == '__main__':
    unittest.main()
