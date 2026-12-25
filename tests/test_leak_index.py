"""Public leak index publishes only aggregates from completed observations."""
import json
import sqlite3
import unittest
from contextlib import contextmanager

from web.leak_index import collect_index


class LeakIndexTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE leads (id TEXT PRIMARY KEY, city TEXT);
            CREATE TABLE site_audits (
                id TEXT PRIMARY KEY, lead_id TEXT, url TEXT, status TEXT,
                observations TEXT, gaps TEXT, created TEXT
            );
            CREATE TABLE review_scans (host TEXT, url TEXT, payload TEXT, created TEXT);
        """)

    def tearDown(self):
        self.conn.close()

    def db(self):
        @contextmanager
        def opened():
            yield self.conn
        return opened()

    def add_site(self, n, city='Lagos', status='LIVE', ok=True, issue='no_contact_path'):
        lead_id = f'lead-{n}'
        host = f'business-{n}.example'
        with self.conn:
            self.conn.execute('INSERT INTO leads VALUES (?,?)', (lead_id, city))
            self.conn.execute(
                'INSERT INTO site_audits VALUES (?,?,?,?,?,?,?)',
                (f'audit-{n}', lead_id, f'https://{host}', status,
                 json.dumps({'ok': ok}),
                 json.dumps({'gaps': [{'key': issue}]}),
                 f'2026-12-2{n}T10:00:00+00:00'),
            )

    def test_aggregates_lagos_and_remote_without_names_or_domains(self):
        for n in range(1, 4):
            self.add_site(n, 'Lagos')
        for n in range(4, 7):
            self.add_site(n, 'Abuja')
        result = collect_index(self.db)
        self.assertEqual([c['label'] for c in result['cohorts']], ['Lagos', 'Remote'])
        self.assertEqual(result['total'], 6)
        self.assertEqual(result['cohorts'][0]['issues'][0]['count'], 3)
        serialized = json.dumps(result)
        self.assertNotIn('business-1.example', serialized)
        self.assertNotIn('lead-1', serialized)

    def test_failed_or_unreadable_audits_are_excluded(self):
        for n in range(1, 4):
            self.add_site(n, 'Lagos', status='LIVE' if n == 1 else 'BLOCKED', ok=n == 1)
        self.assertFalse(collect_index(self.db)['has_data'])

    def test_small_cohorts_and_rare_issues_are_suppressed(self):
        self.add_site(1, 'Lagos')
        self.add_site(2, 'Lagos')
        self.add_site(3, 'Lagos', issue='missing_title')
        result = collect_index(self.db)
        self.assertTrue(result['has_data'])
        self.assertEqual(result['cohorts'][0]['sites'], 3)
        self.assertEqual(result['cohorts'][0]['issues'], [])

    def test_public_review_scans_are_unlocated_and_deduplicated(self):
        for n in range(1, 4):
            payload = {'ok': True, 'observed': True, 'blocked': False,
                       'leaks': [{'key': 'missing_title'}]}
            with self.conn:
                self.conn.execute('INSERT INTO review_scans VALUES (?,?,?,?)',
                                  (f'remote-{n}.example', f'https://remote-{n}.example',
                                   json.dumps(payload), f'2026-12-2{n}T10:00:00+00:00'))
        result = collect_index(self.db)
        self.assertEqual(result['cohorts'][0]['label'], 'Location not recorded')
        self.assertEqual(result['cohorts'][0]['sites'], 3)


if __name__ == '__main__':
    unittest.main()
