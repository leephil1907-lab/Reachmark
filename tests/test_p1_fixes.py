"""Regression tests for the December 2026 P1 fixes.

Each test exercises the real path that was broken: background discovery outside
a request, price units, account erasure, split analytics IDs, AI budgets, CSP
nonces, health disclosure and the backup trigger.
"""
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from unittest.mock import patch

os.environ.setdefault('CREW_LLM_PROVIDER', 'none')

import web.app as module
import web.ai_provider as ai
from web.operations import display_money, money


def _schema(db_path):
    with module.db() as c:
        return [r[0] for r in c.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")]


class P1Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = module.DB
        schema = _schema(module.DB)
        module.DB = os.path.join(self.tmp.name, 'p1.sqlite3')
        with module.db() as c:
            for sql in schema:
                c.execute(sql)
        self.client = module.app.test_client()
        self.env = patch.dict(os.environ, {
            'SMTP_HOST': 'smtp.example.test', 'SMTP_FROM': 'studio@example.test',
            'SMTP_PORT': '587', 'DASHBOARD_PASSWORD': '', 'CREW_LLM_PROVIDER': 'none',
            'APP_ENV': 'development', 'CRON_SECRET': 'test-cron-secret',
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        module.DB = self.old
        self.tmp.cleanup()

    def owner(self):
        with self.client.session_transaction() as s:
            s['owner'] = True
            s['csrf'] = 'test-csrf'
        return {'X-CSRF-Token': 'test-csrf'}

    def lead(self, owner='owner-1'):
        lid = uuid.uuid4().hex
        with module.db() as c:
            c.execute('INSERT INTO leads(id,name,website,created,updated,owner_user_id,source_key) VALUES(?,?,?,?,?,?,?)',
                      (lid, 'Example Bakery', 'https://example.test', module.now(), module.now(), owner, 'k-' + lid))
        return lid

    # -- P1-1 background check -------------------------------------------- #
    def test_background_audit_resolves_owner_without_request_context(self):
        lid = self.lead('owner-1')
        jid = 'job-' + uuid.uuid4().hex
        with module.db() as c:
            c.execute("INSERT INTO jobs(id,state,locations,category,progress,total,added,checked,message,created,updated,owner_user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (jid, 'running', '["Testville"]', 'Bakery', 0, 1, 0, 0, 'running', module.now(), module.now(), 'owner-1'))
        rows = [{'source_key': 'k-' + lid, 'website': 'https://example.test'}]
        with patch.object(module, 'search_save', return_value=({'added': 1, 'scanned': 1}, rows)), \
             patch.object(module, 'audit_website', return_value={'status': 'HAS_WEBSITE', 'reason': 'ok', 'http_code': 200}):
            module.run_job(jid, ['Testville'], 'Bakery', True)
        with module.db() as c:
            job = c.execute('SELECT state, checked FROM jobs WHERE id=?', (jid,)).fetchone()
            lead = c.execute('SELECT audit_status FROM leads WHERE id=?', (lid,)).fetchone()
        self.assertEqual(job['checked'], 1)
        self.assertEqual(job['state'], 'completed')
        self.assertEqual(lead['audit_status'], 'HAS_WEBSITE')

    # -- P1-2 price units -------------------------------------------------- #
    def test_price_api_takes_whole_units_and_display_is_currency_aware(self):
        headers = self.owner()
        payload = {'currency': 'NGN', 'packages': [{'id': 'growth', 'name': 'Growth', 'amount': '2500.00', 'includes': []}]}
        r = self.client.post('/api/platform/prices', json=payload, headers=headers)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.json['packages'][0]['amount'], 2500)
        self.assertEqual(display_money(2500, 'NGN'), 'NGN 2,500.00')
        self.assertEqual(display_money(2500, 'JPY'), 'JPY 2,500')
        jpy = self.client.post('/api/platform/prices', json={
            'currency': 'JPY', 'packages': [{'id': 'basic', 'name': 'Basic', 'amount': 2500}]}, headers=headers)
        self.assertEqual(jpy.status_code, 200)
        self.assertEqual(jpy.json['packages'][0]['amount'], 2500)

    def test_accept_proposal_converts_whole_units_to_minor_units(self):
        lid = self.lead()
        with module.db() as c:
            c.execute('INSERT INTO price_books VALUES(?,?,?,?,?)',
                      (uuid.uuid4().hex, 'NGN', json.dumps([
                          {'id': 'growth', 'name': 'Growth implementation', 'amount': 250000, 'includes': []}]), module.now(), None))
            c.execute('INSERT INTO generated_proposals(id,token,lead_id,report_id,packages,body,status,views,created,updated,owner_user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                      (uuid.uuid4().hex, uuid.uuid4().hex, lid, None, '[]', '{}', 'draft', 0, module.now(), module.now(), None))
        from web.revenue_os import accept_proposal
        with module.db() as c:
            lead = dict(c.execute('SELECT * FROM leads WHERE id=?', (lid,)).fetchone())
        result, code = accept_proposal(module.db, lead, module.now, package_id='growth')
        self.assertEqual(code, 200, result)
        with module.db() as c:
            inv = c.execute('SELECT total_minor FROM invoices WHERE id=?', (result['invoice_id'],)).fetchone()
        self.assertEqual(inv['total_minor'], 25000000)  # ₦250,000.00
        self.assertEqual(money(250000, 'NGN'), 25000000)

    # -- P1-4 account close ------------------------------------------------ #
    def test_close_account_erases_personal_data_but_keeps_anonymised_records(self):
        uid = 'client-' + uuid.uuid4().hex
        with module.db() as c:
            c.execute('INSERT INTO users(id,email,name,password_hash,role,created,updated,is_active) VALUES(?,?,?,?,?,?,?,1)',
                      (uid, 'owner@example.test', 'Owner', 'x', 'client', module.now(), module.now()))
            c.execute('INSERT INTO leads(id,name,email,created,updated,owner_user_id) VALUES(?,?,?,?,?,?)',
                      (uuid.uuid4().hex, 'Private Lead', 'owner@example.test', module.now(), module.now(), uid))
            c.execute('INSERT INTO enquiries(id,name,email,kind,message,created,status) VALUES(?,?,?,?,?,?,?)',
                      (uuid.uuid4().hex, 'Owner', 'owner@example.test', 'website', 'hello', module.now(), 'new'))
        with self.client.session_transaction() as s:
            s['client_id'] = uid
            s['role'] = 'client'
            s['csrf'] = 'client-csrf'
        exported = self.client.get('/api/auth/export')
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(len(exported.json['leads']), 1)
        self.assertEqual(len(exported.json['enquiries']), 1)
        r = self.client.post('/api/auth/close', json={'confirm': 'delete'}, headers={'X-CSRF-Token': 'client-csrf'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        with module.db() as c:
            user = c.execute('SELECT email,name,is_active,password_hash FROM users WHERE id=?', (uid,)).fetchone()
            leads = c.execute('SELECT count(*) FROM leads WHERE owner_user_id=?', (uid,)).fetchone()[0]
            enquiries = c.execute('SELECT count(*) FROM enquiries WHERE email=?', ('owner@example.test',)).fetchone()[0]
        self.assertEqual(leads, 0)
        self.assertEqual(enquiries, 0)
        self.assertEqual(user['is_active'], 0)
        self.assertIsNone(user['password_hash'])
        self.assertTrue(user['email'].startswith('deleted+'))

    # -- P1-5 one analytics identity -------------------------------------- #
    def test_public_pages_use_one_ga_property(self):
        for path in ('/', '/showcase'):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            html = page.get_data(as_text=True)
            self.assertIn('G-3T3SXLG2XT', html, path)
            self.assertNotIn('G-CPSB1EDNFE', html, path)
            self.assertNotIn('GT-M6XWG99J', html, path)

    # -- P1-6 AI budgets --------------------------------------------------- #
    def test_ai_budget_is_per_scope_and_crew_run_resets(self):
        class FakeResponse:
            status_code = 200
            def raise_for_status(self):
                return None
            def json(self):
                return {'choices': [{'message': {'content': 'ok'}}], 'usage': {'prompt_tokens': 1, 'completion_tokens': 1}}

        env = {'CREW_LLM_PROVIDER': 'openai', 'CREW_LLM_API_KEY': 'test-key',
               'CREW_LLM_BUDGET': '1', 'RECEPTIONIST_LLM_BUDGET': '2'}
        with patch.dict(os.environ, env, clear=False), \
             patch.object(ai.requests, 'post', return_value=FakeResponse()):
            ai.begin_run('crew')
            ai.complete('s', 'u', scope='crew')
            with self.assertRaises(ai.ProviderUnavailable):
                ai.complete('s', 'u', scope='crew')
            # Public receptionist has its own allowance and is not starved.
            ai.complete('s', 'u', scope='receptionist')
            self.assertEqual(ai.scope_usage('crew')['calls'], 1)
            self.assertEqual(ai.scope_usage('receptionist')['calls'], 1)
            ai.begin_run('crew')
            ai.complete('s', 'u', scope='crew')
            self.assertEqual(ai.scope_usage('crew')['calls'], 1)

    def test_unknown_provider_does_not_fall_through_to_openai(self):
        with patch.dict(os.environ, {'CREW_LLM_PROVIDER': 'gemini', 'OPENAI_API_KEY': 'x'}, clear=False):
            with self.assertRaises(ai.ProviderUnavailable):
                ai.resolve_provider()

    # -- /healthz and CSP -------------------------------------------------- #
    def test_healthz_does_not_publish_server_paths(self):
        page = self.client.get('/healthz')
        self.assertEqual(page.status_code, 200)
        self.assertNotIn('persist_path', page.json)
        self.assertNotIn('persist_writable', page.json)
        self.assertEqual(self.client.get('/admin/health').status_code, 403)

    def test_csp_uses_a_nonce_for_inline_scripts(self):
        page = self.client.get('/')
        self.assertEqual(page.status_code, 200)
        policy = page.headers.get('Content-Security-Policy', '')
        script_src = [part for part in policy.split(';') if part.strip().startswith('script-src ')]
        self.assertEqual(len(script_src), 1)
        self.assertNotIn("'unsafe-inline'", script_src[0])
        self.assertIn("'nonce-", script_src[0])
        self.assertIn("script-src-attr 'unsafe-inline'", policy)
        style_src = [part for part in policy.split(';') if part.strip().startswith('style-src ')]
        self.assertEqual(len(style_src), 1)
        self.assertNotIn("'unsafe-inline'", style_src[0])
        self.assertIn('nonce="', page.get_data(as_text=True))

    def test_backup_cron_rejects_missing_secret(self):
        self.assertEqual(self.client.post('/api/cron/backup').status_code, 404)

    def test_production_backup_requires_offhost_repository(self):
        script = (os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                  + '/scripts/backup.py')
        with open(script, encoding='utf-8') as fh:
            source = fh.read()
        self.assertIn("RESTIC_REPOSITORY is required in production", source)
        self.assertIn("APP_ENV') == 'production'", source)

    def test_gunicorn_runs_more_than_one_worker(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, 'scripts', 'railway-start.sh'), encoding='utf-8') as fh:
            start = fh.read()
        self.assertIn('WEB_CONCURRENCY:-2', start)
        self.assertIn('GUNICORN_THREADS:-4', start)
        self.assertNotIn('--workers 1 ', start)
        # Without --preload every worker races the schema migration and one
        # dies with "duplicate column name" on a fresh production volume.
        self.assertIn('--preload', start)


if __name__ == '__main__':
    unittest.main()
