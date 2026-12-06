"""Regression tests for the security audit: OAuth linking, SSRF, IDOR, redirects."""
import os
import time
from unittest.mock import patch

from tests.test_billing import BillingBase
from tests.test_app import module


class SafeNextTests(BillingBase):
    def test_redirect_targets_cannot_escape_the_site(self):
        from web.accounts import safe_next
        for bad in ('//evil.example', '/\\evil.example', '/%5Cevil.example',
                    '/%09/evil.example', 'https://evil.example', 'javascript:alert(1)'):
            self.assertEqual(safe_next(bad), '', bad)
        self.assertEqual(safe_next('/dashboard?tab=leads'), '/dashboard?tab=leads')
        self.assertEqual(safe_next('/portal/proposals/abc'), '/portal/proposals/abc')


class OAuthSecurityTests(BillingBase):
    def _callback(self, provider, userinfo, *, email_verified_state=None):
        env = {'GOOGLE_CLIENT_ID': 'id', 'GOOGLE_CLIENT_SECRET': 'secret',
               'PUBLIC_BASE_URL': 'https://reachmarkdigital.xyz'}
        with patch.dict(os.environ, env):
            with patch('web.oauth._http_json',
                       side_effect=[{'access_token': 'token'}, userinfo]):
                with self.client.session_transaction() as s:
                    s['oauth_pending'] = {'state-1': {'provider': provider, 'mode': 'signin',
                                                      'ts': time.time()}}
                return self.client.get(
                    f'/api/auth/oauth/{provider}/callback?state=state-1&code=code')

    def _add_user(self, email='victim@example.test'):
        with module.db() as c:
            c.execute("INSERT INTO users(id,email,name,password_hash,role,created,updated,"
                      "is_active,email_verified) VALUES('victim',?,'Victim','hash','client',?,?,1,1)",
                      (email, module.now(), module.now()))

    def test_unverified_google_email_cannot_take_over_an_account(self):
        self._add_user()
        r = self._callback('google', {'email': 'victim@example.test',
                                      'email_verified': False, 'name': 'Attacker'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('oauth=noemail', r.headers['Location'])
        with self.client.session_transaction() as s:
            self.assertNotIn('client_id', s)
        with module.db() as c:
            row = c.execute("SELECT email_verified FROM users WHERE id='victim'").fetchone()
        self.assertEqual(row['email_verified'], 1)

    def test_missing_google_verification_claim_is_rejected(self):
        r = self._callback('google', {'email': 'new@example.test', 'name': 'New'})
        self.assertIn('oauth=noemail', r.headers['Location'])

    def test_verified_google_email_signs_in(self):
        self._add_user()
        r = self._callback('google', {'email': 'victim@example.test',
                                      'email_verified': True, 'name': 'Victim'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers['Location'].startswith('/dashboard'))
        with self.client.session_transaction() as s:
            self.assertEqual(s.get('client_id'), 'victim')

    def test_pending_oauth_states_are_pruned_and_capped(self):
        env = {'GOOGLE_CLIENT_ID': 'id', 'GOOGLE_CLIENT_SECRET': 'secret'}
        with patch.dict(os.environ, env):
            for _ in range(10):
                self.assertEqual(self.client.get('/api/auth/oauth/google').status_code, 302)
        with self.client.session_transaction() as s:
            pending = s.get('oauth_pending') or {}
        self.assertLessEqual(len(pending), 4)


class WebhookSsrTests(BillingBase):
    def test_loopback_and_private_webhook_urls_are_rejected(self):
        self.make_owner()
        for url in ('https://127.0.0.1/hook', 'https://localhost/hook',
                    'https://[::1]/hook', 'https://169.254.169.254/latest',
                    'http://public.example/hook', 'https://10.0.0.5/hook'):
            r = self.client.post('/api/webhooks', json={'url': url,
                                                        'events': ['lead.created']},
                                 headers=self.csrf())
            self.assertEqual(r.status_code, 400, url)

    def test_delivery_rechecks_dns_and_does_not_follow_redirects(self):
        self.make_owner()
        r = self.client.post('/api/webhooks', json={'url': 'https://crm.example.test/hook',
                                                    'events': ['lead.created']},
                             headers=self.csrf())
        self.assertEqual(r.status_code, 201)
        eid = self.client.post('/api/events', json={'name': 'Expo'}, headers=self.csrf()).get_json()['id']
        with patch('agents.agent_scout._public_host', return_value=(False, 'private address blocked')), \
                patch('requests.post') as post:
            r = self.client.post(f'/api/events/{eid}/capture', json={'name': 'Blocked'},
                                 headers=self.csrf())
        self.assertEqual(r.status_code, 201)
        self.assertFalse(post.called)

    def test_delivery_never_follows_redirects(self):
        self.make_owner()
        self.client.post('/api/webhooks', json={'url': 'https://crm.example.test/hook',
                                                'events': ['lead.created']},
                         headers=self.csrf())
        eid = self.client.post('/api/events', json={'name': 'Expo'}, headers=self.csrf()).get_json()['id']
        with patch('agents.agent_scout._public_host', return_value=(True, 'ok')), \
                patch('requests.post') as post:
            self.client.post(f'/api/events/{eid}/capture', json={'name': 'Allowed'},
                             headers=self.csrf())
        self.assertTrue(post.called)
        self.assertEqual(post.call_args.kwargs.get('allow_redirects'), False)


class ReceiptIdorTests(BillingBase):
    def test_anonymous_cannot_download_a_payment_without_a_user(self):
        with module.db() as c:
            c.execute("INSERT INTO payments(id,user_id,email,tier,currency,amount_minor,"
                      "reference,status,paid_at,created,raw,period) "
                      "VALUES('p1',NULL,'buyer@example.test','starter','USD',1900,'REFNULL',"
                      "'paid','',?, '{}','monthly')", (module.now(),))
        r = self.client.get('/api/billing/receipt/REFNULL.pdf')
        self.assertEqual(r.status_code, 403)


class LoginHashTests(BillingBase):
    def test_oauth_or_missing_hash_fails_closed_without_500(self):
        with module.db() as c:
            c.execute("INSERT INTO users(id,email,name,password_hash,role,created,updated,"
                      "is_active,email_verified) VALUES('oauth-user','oauth@example.test',"
                      "'OAuth','!oauth!abc','client',?,?,1,1)", (module.now(), module.now()))
        r = self.client.post('/api/auth/login', json={'email': 'oauth@example.test',
                                                      'password': 'anything'})
        self.assertEqual(r.status_code, 401)
        with module.db() as c:
            c.execute("UPDATE users SET password_hash=NULL WHERE id='oauth-user'")
        r = self.client.post('/api/auth/login', json={'email': 'oauth@example.test',
                                                      'password': 'anything'})
        self.assertEqual(r.status_code, 401)


class EnumerationTests(BillingBase):
    def test_unknown_verification_address_is_indistinguishable(self):
        r = self.client.post('/api/auth/request-verification',
                             json={'email': 'nobody@example.test'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json().get('already_verified'), None)


class ReceptionistAuthorizationTests(BillingBase):
    def test_client_cannot_read_an_owner_front_desk_thread(self):
        self.make_client()
        r = self.client.get('/api/receptionist/threads/anything')
        self.assertEqual(r.status_code, 403)


class PublicFormAbuseTests(BillingBase):
    def test_client_review_submissions_are_rate_limited(self):
        body = {'name': 'Ada', 'business': 'Studio', 'rating': 5,
                'text': 'Reachmark built a clear site for my shop.'}
        for _ in range(3):
            self.assertEqual(self.client.post('/api/client-reviews', json=body).status_code, 201)
        self.assertEqual(self.client.post('/api/client-reviews', json=body).status_code, 429)

    def test_newsletter_signups_are_rate_limited(self):
        for _ in range(5):
            r = self.client.post('/api/newsletter', json={'email': 'n@example.test'})
            self.assertEqual(r.status_code, 200, r.data[:200])
        self.assertEqual(self.client.post('/api/newsletter',
                                          json={'email': 'n2@example.test'}).status_code, 429)


if __name__ == '__main__':
    import unittest
    unittest.main()


class ReflectedContentTests(BillingBase):
    def test_reset_page_rejects_a_token_that_could_inject_script(self):
        from urllib.parse import quote
        payload = 'x",x:alert(document.domain),y:{"'
        r = self.client.get('/reset/' + quote(payload, safe=''))
        self.assertEqual(r.status_code, 400)
        self.assertNotIn('alert(document.domain)', r.get_data(as_text=True))
        self.assertEqual(self.client.get('/reset/' + 'a' * 43).status_code, 200)

    def test_branded_email_escapes_contact_supplied_markup(self):
        from web.accounts import branded_html
        with module.app.test_request_context('/'):
            body = branded_html('<b>Title</b>', 'Hello <img src=x onerror=alert(1)>',
                                cta_url='https://x.test/go', cta_label='Go <now>',
                                base_url='https://x.test')
        self.assertNotIn('<img src=x', body)
        self.assertNotIn('<b>Title</b>', body)
        self.assertIn('&lt;b&gt;Title&lt;/b&gt;', body)
        self.assertIn('&lt;now&gt;', body)


class OAuthInactiveAccountTests(BillingBase):
    def test_oauth_cannot_revive_or_recreate_a_suspended_account(self):
        with module.db() as c:
            c.execute("INSERT INTO users(id,email,name,password_hash,role,created,updated,"
                      "is_active,email_verified) VALUES('susp','susp@example.test','Susp',"
                      "'hash','client',?,?,0,1)", (module.now(), module.now()))
        env = {'GOOGLE_CLIENT_ID': 'id', 'GOOGLE_CLIENT_SECRET': 'secret',
               'PUBLIC_BASE_URL': 'https://reachmarkdigital.xyz'}
        with patch.dict(os.environ, env), patch('web.oauth._http_json',
                side_effect=[{'access_token': 'token'},
                             {'email': 'susp@example.test', 'email_verified': True}]):
            with self.client.session_transaction() as s:
                s['oauth_pending'] = {'st': {'provider': 'google', 'mode': 'signin',
                                             'ts': time.time()}}
            r = self.client.get('/api/auth/oauth/google/callback?state=st&code=x')
        self.assertIn('oauth=error', r.headers['Location'])
        with self.client.session_transaction() as s:
            self.assertNotIn('client_id', s)
        with module.db() as c:
            count = c.execute("SELECT COUNT(*) FROM users WHERE lower(email)='susp@example.test'").fetchone()[0]
        self.assertEqual(count, 1)


class ResponseHeaderTests(BillingBase):
    def test_baseline_security_headers_are_always_present(self):
        r = self.client.get('/signin')
        self.assertEqual(r.headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(r.headers['Referrer-Policy'], 'strict-origin-when-cross-origin')
        policy = r.headers['Permissions-Policy']
        for feature in ('camera=()', 'microphone=()', 'payment=()', 'usb=()'):
            self.assertIn(feature, policy)
        self.assertIn('geolocation=(self)', policy)


class ApiCacheHeaderTests(BillingBase):
    def test_api_responses_are_not_cached(self):
        r = self.client.get('/api/billing/status')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get('Cache-Control'), 'no-store')


class TokenPageCacheTests(BillingBase):
    def test_token_pages_are_private(self):
        r = self.client.get('/reset/not-a-valid-token')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.headers.get('Cache-Control'), 'no-store')
        self.assertIn('noindex', r.headers.get('X-Robots-Tag', ''))


from tests.test_network import NetworkBase  # noqa: E402


class CardLinkSchemeTests(NetworkBase):
    def test_card_links_reject_script_schemes_on_create_and_update(self):
        self.make_owner()
        for url in ('javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'data:text/html,x', '//example.com'):
            r = self.client.post('/api/cards', json={
                'name': 'Ada', 'links': [{'label': 'Site', 'url': url}]}, headers=self.csrf())
            self.assertEqual(r.status_code, 400, url)
        r = self.client.post('/api/cards', json={
            'name': 'Ada', 'website': 'https://example.com',
            'links': [{'label': 'Site', 'url': 'https://example.com'}]}, headers=self.csrf())
        self.assertEqual(r.status_code, 201)
        cid = r.get_json()['id']
        for payload in ({'links': [{'label': 'x', 'url': 'javascript:alert(1)'}]},
                        {'website': 'JavaScript:alert(1)'}):
            r = self.client.put(f'/api/cards/{cid}', json=payload, headers=self.csrf())
            self.assertEqual(r.status_code, 400, payload)


class MailHeaderTests(BillingBase):
    def test_subject_newlines_cannot_inject_headers(self):
        sent = {}
        def fake_send(msg):
            sent['msg'] = msg
        class FakeSMTP:
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def starttls(self, **k): pass
            def login(self, *a): pass
            def send_message(self, msg): fake_send(msg)
        env = {'SMTP_HOST': 'smtp.example.test', 'SMTP_FROM': 'hello@reachmarkdigital.xyz',
               'SMTP_PORT': '587', 'SMTP_SECURITY': 'starttls'}
        from web import accounts
        with patch.dict(os.environ, env), patch('web.accounts.smtplib.SMTP', FakeSMTP):
            ok, _ = accounts.send_branded(
                'client@example.test', 'Hi\r\nBcc: evil@example.test', 'Body')
        self.assertTrue(ok)
        self.assertNotIn('\n', sent['msg']['Subject'])
        self.assertIsNone(sent['msg']['Bcc'])


class PublicCspTests(BillingBase):
    def test_public_pages_block_inline_event_attributes(self):
        for path in ('/', '/pricing', '/signin', '/signup'):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            policy = r.headers.get('Content-Security-Policy', '')
            self.assertIn("script-src-attr 'none'", policy, path)
            self.assertNotIn("script-src-attr 'unsafe-inline'", policy, path)

    def test_public_templates_have_no_inline_event_handlers(self):
        import re
        from pathlib import Path
        templates = Path('templates')
        public = ['home.html', 'pricing.html', 'app.html', 'client_login.html',
                  'signup.html', 'review.html', 'preview.html', 'review-answer.html',
                  'review-report.html', 'locale-switcher.html', 'header-public.html']
        pattern = re.compile(r'(?<![\w.-])on(?:click|change|input|submit|error|load)\s*=\s*["\']')
        for name in public:
            text = (templates / name).read_text()
            self.assertIsNone(pattern.search(text), f'{name} still has an inline event handler')


class AtelierAssetsTests(BillingBase):
    def test_atelier_layer_is_wired_and_assets_exist(self):
        from pathlib import Path
        self.assertTrue(Path('static/atelier.css').is_file())
        self.assertTrue(Path('static/atelier.js').is_file())
        home = self.client.get('/').get_data(as_text=True)
        self.assertIn('rm-atelier', home)
        self.assertIn('/static/atelier.css', home)
        self.assertIn('/static/atelier.js', home)
        self.assertIn('data-rm-moss', home)


class CspAttributePolicyTests(BillingBase):
    def test_attribute_policy_is_opt_in(self):
        from web.security import _csp
        self.assertIn("script-src-attr 'none'", _csp())
        self.assertIn("script-src-attr 'unsafe-inline'", _csp(inline_attr=True))
        self.assertIn("'nonce-test'", _csp(nonce='test'))
