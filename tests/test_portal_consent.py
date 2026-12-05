"""Client portal access control and recorded proposal acceptance."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import web.app as module


def make_user(uid, email, name='Client', active=1):
    with module.db() as c:
        c.execute(
            'INSERT INTO users(id,email,name,password_hash,role,created,updated,is_active) '
            'VALUES(?,?,?,?,?,?,?,?)',
            (uid, email, name, 'x', 'client', '2026-12-05T00:00:00+00:00',
             '2026-12-05T00:00:00+00:00', active),
        )


class PortalConsentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = module.DB
        with module.db() as c:
            schema = [r[0] for r in c.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")]
        module.DB = os.path.join(self.tmp.name, 'portal.sqlite3')
        with module.db() as c:
            for sql in schema:
                c.execute(sql)
        self.client = module.app.test_client()
        self.env = patch.dict(os.environ, {'SMTP_HOST': 'smtp.example.test', 'SMTP_FROM': 'studio@example.test',
                                           'SMTP_PORT': '587', 'DASHBOARD_PASSWORD': '', 'CREW_LLM_PROVIDER': 'none'})
        self.env.start()
        self.uid = 'user-portal-1'
        make_user(self.uid, 'owner@example.test', 'Ada Client')
        make_user('user-portal-2', 'other@example.test', 'Other Client')
        self.client.post('/api/leads', json={'name': 'Example Bakery', 'city': 'Winnipeg, MB',
                                             'email': 'bakery@example.test'})
        lead = self.client.get('/api/state').json['leads'][0]
        with module.db() as c:
            c.execute('UPDATE leads SET owner_user_id=?, stage=? WHERE id=?',
                      (self.uid, 'Replied', lead['id']))
        self.lead = dict(lead, owner_user_id=self.uid)
        packs = [
            {'id': 'basic', 'name': 'Basic implementation', 'amount': 120000,
             'includes': ['Mobile-first homepage', 'One enquiry path']},
            {'id': 'growth', 'name': 'Growth implementation', 'amount': 240000,
             'includes': ['Service pages', 'Enquiry path']},
        ]
        with module.db() as c:
            c.execute('INSERT INTO price_books(id,currency,packages,updated,owner_user_id) VALUES(?,?,?,?,?)',
                      ('book-1', 'USD', json.dumps(packs), '2026-12-05T00:00:00+00:00', self.uid))
            self.proposal_id = 'prop-1'
            self.token = 'tok-portal-1'
            c.execute(
                'INSERT INTO generated_proposals(id,token,lead_id,report_id,packages,body,status,views,created,updated,owner_user_id) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (self.proposal_id, self.token, self.lead['id'], None, json.dumps(packs),
                 json.dumps({'title': 'A clearer enquiry path', 'problems': [
                     {'title': 'No enquiry path', 'leak': 'No form was found.', 'source': 'Measured on page',
                      'severity': 'High', 'effort': 'Conversion fixes'}],
                     'solution': {'name': 'Growth implementation', 'why': 'Fixes the observed path.', 'note': ''},
                     'objectives': ['Measure enquiries'], 'terms': 'Draft only.',
                     'disclaimer': 'Observed gaps only.'}),
                 'Sent', 0, '2026-12-05T00:00:00+00:00', '2026-12-05T00:00:00+00:00', self.uid),
            )

    def tearDown(self):
        self.env.stop()
        module.DB = self.old
        self.tmp.cleanup()

    def login(self, uid='user-portal-1', csrf='test-csrf'):
        with self.client.session_transaction() as sess:
            sess['client_id'] = uid
            sess['role'] = 'client'
            sess['csrf'] = csrf
        return csrf

    def test_portal_is_a_separate_shell_with_no_ads_or_owner_nav(self):
        self.login()
        page = self.client.get('/portal')
        self.assertEqual(page.status_code, 200)
        body = page.get_data(as_text=True)
        self.assertIn('Client portal', body)
        self.assertIn('A clearer enquiry path', body)
        self.assertNotIn('adsbygoogle', body)
        self.assertNotIn('AI crew', body)
        self.assertNotIn('data-page="leads"', body)

    def test_portal_pages_render_for_the_owning_client(self):
        self.login()
        for path in ('/portal', '/portal/reports', '/portal/proposals', '/portal/projects',
                     '/portal/invoices', '/portal/verification', '/portal/support',
                     '/portal/proposals/' + self.token):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            body = response.get_data(as_text=True)
            self.assertEqual(body.count('<h1'), 1, path)

    def test_another_client_cannot_open_the_proposal(self):
        self.login('user-portal-2')
        self.assertEqual(self.client.get('/portal/proposals/' + self.token).status_code, 404)
        self.assertEqual(self.client.post('/portal/proposals/' + self.token + '/accept',
                                           data={'csrf_token': 'test-csrf', 'consent': 'yes',
                                                 'package_id': 'basic'}).status_code, 404)

    def test_acceptance_requires_the_consent_checkbox(self):
        csrf = self.login()
        response = self.client.post('/portal/proposals/' + self.token + '/accept',
                                    data={'csrf_token': csrf, 'package_id': 'basic'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('error=consent', response.headers['Location'])
        with module.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0], 0)

    def test_acceptance_records_version_hash_identity_and_ip_then_opens_documents(self):
        csrf = self.login()
        response = self.client.post('/portal/proposals/' + self.token + '/accept',
                                    data={'csrf_token': csrf, 'consent': 'yes', 'package_id': 'basic'},
                                    headers={'User-Agent': 'PortalTest/1.0', 'X-Forwarded-For': '203.0.113.9'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('accepted=', response.headers['Location'])
        with module.db() as c:
            a = c.execute('SELECT * FROM acceptances WHERE proposal_id=?', (self.proposal_id,)).fetchone()
            self.assertIsNotNone(a)
            self.assertEqual(a['package_id'], 'basic')
            self.assertEqual(a['amount_minor'], 120000)
            self.assertEqual(a['currency'], 'USD')
            self.assertEqual(a['consent_version'], 'portal-acceptance-v1-2026-12-05')
            self.assertEqual(a['accepted_by'], self.uid)
            self.assertEqual(a['accepted_email'], 'owner@example.test')
            self.assertEqual(a['ip'], '203.0.113.9')
            self.assertEqual(a['user_agent'], 'PortalTest/1.0')
            self.assertEqual(len(a['scope_hash']), 64)
            self.assertEqual(c.execute("SELECT status FROM generated_proposals WHERE id=?", (self.proposal_id,)).fetchone()[0], 'accepted')
            self.assertEqual(c.execute('SELECT COUNT(*) FROM contracts').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM projects').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM invoices').fetchone()[0], 1)
        self.assertIn(b'Accepted', self.client.get('/portal/proposals').data)

    def test_accepted_project_page_shows_stage_and_documents(self):
        csrf = self.login()
        self.client.post('/portal/proposals/' + self.token + '/accept',
                         data={'csrf_token': csrf, 'consent': 'yes', 'package_id': 'growth'})
        with module.db() as c:
            pid = c.execute('SELECT id FROM projects').fetchone()[0]
        page = self.client.get('/portal/projects/' + pid)
        self.assertEqual(page.status_code, 200)
        body = page.get_data(as_text=True)
        self.assertIn('Milestones', body)
        self.assertIn('Agreement', body)
        self.assertIn('Contract', body)
        self.assertIn('Invoice', body)
        self.assertIn('2,400.00', body)

    def test_safe_next_only_allows_same_site_paths(self):
        from web.accounts import safe_next
        self.assertEqual(safe_next('/portal/proposals/abc'), '/portal/proposals/abc')
        self.assertEqual(safe_next('https://evil.example'), '')
        self.assertEqual(safe_next('//evil.example/x'), '')
        self.assertEqual(safe_next('javascript:alert(1)'), '')

    def test_acceptance_is_idempotent(self):
        csrf = self.login()
        data = {'csrf_token': csrf, 'consent': 'yes', 'package_id': 'basic'}
        first = self.client.post('/portal/proposals/' + self.token + '/accept', data=data)
        second = self.client.post('/portal/proposals/' + self.token + '/accept', data=data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        with module.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM projects').fetchone()[0], 1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM invoices').fetchone()[0], 1)

    def test_csrf_is_required_for_acceptance(self):
        self.login()
        response = self.client.post('/portal/proposals/' + self.token + '/accept',
                                    data={'csrf_token': 'wrong', 'consent': 'yes', 'package_id': 'basic'})
        self.assertEqual(response.status_code, 403)
        with module.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0], 0)

    def test_public_proposal_links_to_the_portal_decision(self):
        page = self.client.get('/proposal/' + self.token)
        self.assertEqual(page.status_code, 200)
        self.assertIn('/portal/proposals/' + self.token, page.get_data(as_text=True))

    def test_portal_requires_sign_in(self):
        page = self.client.get('/portal')
        self.assertEqual(page.status_code, 302)
        self.assertIn('/signin', page.headers['Location'])

    def test_acceptance_hash_changes_when_the_scope_changes(self):
        from web.portal import canonical_scope
        proposal = {'id': 'p', 'body': {'title': 'A'}, 'packages': [{'id': 'basic', 'amount': 1}], 'status': 'Sent'}
        first = canonical_scope(proposal)
        proposal['packages'][0]['amount'] = 2
        self.assertNotEqual(first, canonical_scope(proposal))


if __name__ == '__main__':
    unittest.main()
