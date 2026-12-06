"""The public pulse reports real counts, and never invents proof."""
import contextlib
import sqlite3
import unittest
from datetime import datetime, timezone

from web.public_pulse import public_pulse
import tests.test_app as test_app
from tests.test_app import module

SAMPLES = [
    {'slug': 'a', 'category': 'Café & hospitality'},
    {'slug': 'b', 'category': 'Legal & advisory'},
    {'slug': 'c', 'category': 'Café & hospitality'},
]


class PulseModelTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        with self.conn:
            self.conn.execute('CREATE TABLE review_scans (created TEXT)')
            self.conn.execute(
                'CREATE TABLE review_links (status TEXT, views INTEGER, last_view TEXT)'
            )
            self.conn.execute(
                'CREATE TABLE client_reviews (name TEXT, business TEXT, rating INTEGER, '
                'text TEXT, created TEXT, approved INTEGER)'
            )

    def tearDown(self):
        self.conn.close()

    def db(self):
        @contextlib.contextmanager
        def opened():
            yield self.conn
        return opened()

    def review(self, name, rating, created, approved=1):
        with self.conn:
            self.conn.execute(
                'INSERT INTO client_reviews VALUES (?,?,?,?,?,?)',
                (name, 'Studio', rating, 'A clear, useful review with enough detail.', created, approved),
            )

    def test_empty_tables_still_report_the_library(self):
        pulse = public_pulse(self.db, SAMPLES, clock=datetime(2026, 12, 6, 20, 0, tzinfo=timezone.utc))
        self.assertEqual(pulse['library'], {'reviews': 3, 'sectors': 2})
        self.assertEqual((pulse['checks'], pulse['reports'], pulse['published']), (0, 0, 0))
        self.assertIsNone(pulse['rating'])
        self.assertIsNone(pulse['latest'])
        self.assertEqual(pulse['reviews'], [])
        self.assertEqual(pulse['clock'], '21:00')  # Lagos is UTC+1

    def test_counts_reviews_and_reports_but_only_published_reviews(self):
        with self.conn:
            self.conn.execute("INSERT INTO review_scans VALUES ('2026-12-06T10:00:00+00:00')")
            self.conn.execute("INSERT INTO review_scans VALUES ('2026-12-06T11:00:00+00:00')")
            self.conn.execute("INSERT INTO review_links VALUES ('ready',3,'2026-12-06T12:00:00+00:00')")
            self.conn.execute("INSERT INTO review_links VALUES ('superseded',99,'2026-12-05T12:00:00+00:00')")
        self.review('Ada', 5, '2026-12-04T10:00:00+00:00')
        self.review('Bola', 4, '2026-12-03T10:00:00+00:00')
        self.review('Hidden', 1, '2026-12-02T10:00:00+00:00', approved=0)

        pulse = public_pulse(self.db, SAMPLES)
        self.assertEqual(pulse['checks'], 2)
        self.assertEqual(pulse['reports'], 3)   # only the ready link counts
        self.assertEqual(pulse['published'], 2)  # the unapproved review is excluded
        self.assertIsNone(pulse['rating'])       # two reviews are not enough for an average
        self.assertEqual(pulse['latest'], {'kind': 'report', 'when': '2026-12-06T12:00:00+00:00'})
        self.assertEqual([e['kind'] for e in pulse['events']], ['report', 'check', 'check', 'review', 'review'])
        self.assertEqual([r['name'] for r in pulse['reviews']], ['Ada', 'Bola'])

    def test_average_rating_needs_three_published_reviews(self):
        self.review('Ada', 5, '2026-12-04T10:00:00+00:00')
        self.review('Bola', 4, '2026-12-03T10:00:00+00:00')
        self.review('Chidi', 5, '2026-12-02T10:00:00+00:00')
        pulse = public_pulse(self.db, SAMPLES)
        self.assertEqual(pulse['published'], 3)
        self.assertEqual(pulse['rating'], 4.7)

    def test_newest_real_event_wins(self):
        with self.conn:
            self.conn.execute("INSERT INTO review_scans VALUES ('2026-12-06T10:00:00+00:00')")
        self.review('Ada', 5, '2026-12-06T11:00:00+00:00')
        pulse = public_pulse(self.db, SAMPLES)
        self.assertEqual(pulse['latest']['kind'], 'review')
        self.assertEqual(pulse['events'][0]['kind'], 'review')


class PulseRenderTests(unittest.TestCase):
    setUp = test_app.ProspectTests.setUp
    tearDown = test_app.ProspectTests.tearDown

    def test_home_renders_real_counts_and_no_invented_rating(self):
        for i, (name, rating) in enumerate((('Ada', 5), ('Bola', 4), ('Chidi', 5))):
            with module.db() as c:
                c.execute(
                    'INSERT INTO client_reviews VALUES (?,?,?,?,?,?,1)',
                    (f'pulse-{i}', name, 'Studio', rating,
                     'A clear, useful review with enough detail.',
                     '2026-12-04T10:00:00+00:00'),
                )
        with module.db() as c:
            c.execute(
                "INSERT INTO review_scans (id, token, url, host, payload, state, created, updated) "
                "VALUES ('p1','pulse-token','https://example.test','example.test','{}','scanned',"
                "'2026-12-06T15:00:00+00:00','2026-12-06T15:00:00+00:00')"
            )
        body = self.client.get('/').get_data(as_text=True)
        self.assertIn('rm-pulse', body)
        self.assertIn('rm-desk', body)
        self.assertIn('4.7', body)
        self.assertIn('3 published reviews', body)
        self.assertIn('free site checks run', body)
        self.assertNotIn('4.8/5', body)
        self.assertNotIn('127 reviews', body)

    def test_empty_home_uses_invitations_not_fake_activity(self):
        body = self.client.get('/').get_data(as_text=True)
        self.assertIn('rm-pulse', body)
        self.assertIn('Start with a free website review', body)
        self.assertNotIn('free site checks run', body)
        self.assertNotIn('client reviews published', body)
