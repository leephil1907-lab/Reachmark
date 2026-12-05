"""The public website review: measured payload, lead capture and shareable report."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import web.app as module


FAKE = {
    'ok': True, 'blocked': False, 'url': 'https://harbor-pine.example/',
    'observed': True, 'reason': '', 'measured': True, 'full_report': False,
    'leak_count': 2,
    'leaks': [
        {'key': 'no_form_or_booking', 'title': 'No way to enquire from the first screen',
         'leak': 'No form, booking link, telephone or mailto link was found on the page we read.',
         'evidence': '0 forms · no tel/mailto/contact link', 'weight': 4, 'source': 'observation'},
        {'key': 'missing_title', 'title': 'The page has no title',
         'leak': 'The document title is empty, so search results show a blank line.',
         'evidence': 'Title: (none)', 'weight': 2, 'source': 'observation'},
    ],
    'facts': ['Title: (none)', 'HTTP 200 in 90 ms · HTTPS', '412 visible words'],
    'narrative': 'We read https://harbor-pine.example/ and it answered HTTP 200. Two measured gaps are listed. This is not a revenue forecast.',
    'label': 'Measured observations from this check. Not a revenue forecast.',
}


def fake_preview(url, observe_fn=None):
    return json.loads(json.dumps(FAKE))


class ReviewOfferTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = module.DB
        with module.db() as c:
            schema = [r[0] for r in c.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")]
        module.DB = os.path.join(self.tmp.name, 'review.sqlite3')
        with module.db() as c:
            for sql in schema:
                c.execute(sql)
        self.client = module.app.test_client()
        self.env = patch.dict(os.environ, {'SMTP_HOST': '', 'SMTP_FROM': '', 'PUBLIC_BASE_URL': ''})
        self.env.start()
        self.preview = patch('web.review_offer.preview_leaks', side_effect=fake_preview)
        self.preview.start()

    def tearDown(self):
        self.preview.stop()
        self.env.stop()
        module.DB = self.old_db
        self.tmp.cleanup()

    def scan(self, url='harbor-pine.example'):
        return self.client.post('/api/public/review', json={'url': url})

    def contact(self, token, **kw):
        body = {'token': token, 'email': 'owner@harbor-pine.example', 'name': 'Ada Okafor',
                'business': 'Harbor & Pine Dental', 'consent': True}
        body.update(kw)
        return self.client.post('/api/public/review/contact', json=body)

    def test_review_page_is_public_and_asks_for_one_url(self):
        r = self.client.get('/review')
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('id="rv-form"', html)
        self.assertIn('id="rv-url"', html)
        self.assertIn('/api/public/review', html)
        self.assertIn('Free website review', html)
        self.assertIn('Measured, not guessed', html)
        self.assertIn('rel="canonical" href="', html)
        self.assertIn('/static/website-review.css', html)
        self.assertIn('no account', html.lower())
        self.assertNotIn('revenue is lost', html.lower())
        self.assertNotIn('guaranteed', html.lower())
        self.assertNotIn('cdn.', html)
        self.assertIn('if(!j.ok)', html)  # an unreadable page never becomes "no gap measured"

    def test_scan_returns_a_report_token_and_report_is_forwardable(self):
        r = self.scan()
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data['measured'])
        self.assertEqual(len(data['leaks']), 2)
        self.assertRegex(data['token'], r'^[a-f0-9]{32}$')
        self.assertIn('/report/' + data['token'], data['report_url'])
        self.assertNotIn('@', data['report_url'])
        report = self.client.get('/report/' + data['token'])
        self.assertEqual(report.status_code, 200)
        html = report.get_data(as_text=True)
        self.assertIn('No way to enquire from the first screen', html)
        self.assertIn('0 forms · no tel/mailto/contact link', html)
        self.assertIn('Not a revenue forecast', html)
        self.assertIn('noindex', html)
        self.assertIn('harbor-pine.example', html)

    def test_report_escapes_measurement_text(self):
        evil = json.loads(json.dumps(FAKE))
        evil['leaks'][0]['title'] = '<script>alert(1)</script>'
        with patch('web.review_offer.preview_leaks', side_effect=lambda url, observe_fn=None: evil):
            token = self.scan().get_json()['token']
        html = self.client.get('/report/' + token).get_data(as_text=True)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)

    def test_contact_creates_enquiry_and_queues_both_emails(self):
        token = self.scan().get_json()['token']
        r = self.contact(token)
        self.assertEqual(r.status_code, 201)
        body = r.get_json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['delivery'], 'queued')  # no SMTP in this environment: never pretend it sent
        with module.db() as c:
            row = c.execute("SELECT name,email,kind,message FROM enquiries ORDER BY created DESC LIMIT 1").fetchone()
            outbox = [dict(x) for x in c.execute('SELECT to_email,subject,body,state FROM mail_outbox ORDER BY created')]
            scan = c.execute('SELECT email,consent,state FROM review_scans WHERE token=?', (token,)).fetchone()
        self.assertEqual(row['kind'], 'Website review')
        self.assertEqual(row['name'], 'Ada Okafor')
        self.assertIn('/report/' + token, row['message'])
        self.assertEqual(scan['email'], 'owner@harbor-pine.example')
        self.assertEqual(scan['state'], 'requested')
        self.assertEqual(len(outbox), 2)
        self.assertEqual(outbox[0]['to_email'], 'owner@harbor-pine.example')
        self.assertIn('/report/' + token, outbox[0]['body'])
        self.assertIn('support@reachmarkdigital.xyz', outbox[1]['to_email'])
        self.assertIn('Website review lead', outbox[1]['subject'])
        self.assertTrue(all(x['state'] == 'queued' for x in outbox))

    def test_unreadable_page_is_inconclusive_and_creates_no_report(self):
        dead = {'ok': False, 'blocked': False, 'url': 'https://dead.example/', 'observed': True,
                'reason': 'Connection failed at check time (SSLError). Not proof the site is dead.',
                'leaks': [], 'leak_count': 0, 'facts': ['HTTP ? in 67 ms · HTTPS', '0 bytes of HTML read'],
                'narrative': 'We could not read this page.', 'label': 'Measured observations from this check.'}
        with patch('web.review_offer.preview_leaks', side_effect=lambda url, observe_fn=None: dead):
            r = self.scan('dead.example')
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertFalse(data['ok'])
        self.assertEqual(data['token'], '')
        self.assertEqual(data['report_url'], '')
        self.assertFalse(data['ask_copy'])
        with module.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM review_scans').fetchone()[0], 0)

    def test_contact_requires_consent_a_real_email_and_a_token(self):
        token = self.scan().get_json()['token']
        self.assertEqual(self.contact(token, consent=False).status_code, 400)
        self.assertEqual(self.contact(token, email='not-an-email').status_code, 400)
        self.assertEqual(self.contact('f' * 32).status_code, 404)
        self.assertEqual(self.contact('short').status_code, 400)
        self.assertEqual(self.contact(token, company_url='spam').status_code, 400)

    def test_contact_is_idempotent_for_the_same_email(self):
        token = self.scan().get_json()['token']
        self.assertEqual(self.contact(token).status_code, 201)
        again = self.contact(token)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.get_json()['delivery'], 'already')
        with module.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM enquiries').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT count(*) FROM mail_outbox').fetchone()[0], 2)

    def test_a_second_email_cannot_take_over_a_claimed_review(self):
        token = self.scan().get_json()['token']
        self.contact(token)
        r = self.contact(token, email='someone-else@example.test')
        self.assertEqual(r.status_code, 409)

    def test_expired_review_is_gone(self):
        token = self.scan().get_json()['token']
        with module.db() as c:
            c.execute("UPDATE review_scans SET created='2020-01-01T00:00:00+00:00' WHERE token=?", (token,))
        self.assertEqual(self.client.get('/report/' + token).status_code, 410)
        self.assertEqual(self.contact(token).status_code, 410)

    def test_unknown_report_is_a_404(self):
        self.assertEqual(self.client.get('/report/' + 'a' * 32).status_code, 404)
        self.assertEqual(self.client.get('/report/nope').status_code, 404)

    def test_scan_rate_limit_is_explicit(self):
        for _ in range(6):
            self.assertEqual(self.scan().status_code, 200)
        r = self.scan()
        self.assertEqual(r.status_code, 429)
        self.assertTrue(r.get_json()['rate_limited'])

    def test_missing_url_is_rejected_before_any_fetch(self):
        with patch('web.review_offer.preview_leaks') as preview:
            r = self.client.post('/api/public/review', json={'url': ''})
        self.assertEqual(r.status_code, 400)
        preview.assert_not_called()

    def test_security_exposes_only_the_public_review_routes(self):
        from pathlib import Path
        sec = (Path(__file__).resolve().parents[1] / 'web' / 'security.py').read_text(encoding='utf-8')
        self.assertIn("p == '/review'", sec)
        self.assertIn('/api/public/review', sec)
        self.assertIn("p.startswith('/report/')", sec)


if __name__ == '__main__':
    unittest.main()
