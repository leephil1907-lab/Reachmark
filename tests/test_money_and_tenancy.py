"""Regression coverage for money transitions and tenant-scoped platform data.

The bug these tests lock down: a second SQLite writer opened inside an open
transaction used to hang for 20 seconds and then return HTTP 500. They also
prove that a client cannot settle an invoice, certify delivery, rewrite the
agency price book or read another workspace's delivery/metrics data.
"""
import unittest

from tests import test_app

module = test_app.module

FUTURE = "9999-12-31T23:59:59+00:00"


class MoneyAndTenancyTests(unittest.TestCase):
    def setUp(self):
        test_app.ProspectTests.setUp(self)
        with module.db() as c:
            for cid, email in (("client-a", "a@example.test"), ("client-b", "b@example.test")):
                c.execute(
                    "INSERT OR REPLACE INTO users(id,email,password_hash,name,role,is_active,created,updated,tier,tier_expires) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (cid, email, "x", cid, "client", 1, module.now(), module.now(), "pro", FUTURE),
                )
            for lid, owner, email, source in (
                ("lead-a", "client-a", "a-lead@example.test", "source-a"),
                ("lead-b", "client-b", "b-lead@example.test", "source-b"),
            ):
                c.execute(
                    "INSERT OR REPLACE INTO leads(id,source_key,name,email,stage,source,token,created,updated,owner_user_id) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (lid, "source-" + lid, lid.title(), email, "New", source, "token-" + lid,
                     module.now(), module.now(), owner),
                )
            c.execute(
                "INSERT OR REPLACE INTO projects(id,title,lead_id,stage,next_action,created,updated) "
                "VALUES(?,?,?,?,?,?,?)",
                ("proj-a", "Project A", "lead-a", "Delivered", "Follow up", module.now(), module.now()),
            )
            c.execute(
                "INSERT OR REPLACE INTO projects(id,title,lead_id,stage,next_action,created,updated) "
                "VALUES(?,?,?,?,?,?,?)",
                ("proj-money", "Project money", "lead-a", "Build", "Ship", module.now(), module.now()),
            )
            c.execute(
                "INSERT OR REPLACE INTO projects(id,title,lead_id,stage,next_action,created,updated) "
                "VALUES(?,?,?,?,?,?,?)",
                ("proj-b", "Project B", "lead-b", "Delivered", "Follow up", module.now(), module.now()),
            )
            for iid, lead_id, amount in (("inv-a", "lead-a", 250000), ("inv-b", "lead-b", 900000)):
                c.execute(
                    "INSERT OR REPLACE INTO invoices(id,number,lead_id,currency,status,total_minor,created,updated) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (iid, "INV-" + iid.upper(), lead_id, "NGN", "Draft", amount, module.now(), module.now()),
                )
            for wid, lead_id, owner in (("watch-a", "lead-a", "client-a"), ("watch-b", "lead-b", "client-b")):
                c.execute(
                    "INSERT OR REPLACE INTO delivery_watches(id,project_id,lead_id,invoice_id,findings,next_offer,started,updated,owner_user_id) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (wid, "proj-" + wid[-1], lead_id, None, "[]", "Follow up", module.now(), module.now(), owner),
                )
            for eid, email in (("enq-a", "a@example.test"), ("enq-b", "b@example.test")):
                c.execute(
                    "INSERT OR REPLACE INTO enquiries(id,name,email,message,status,created,updated) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (eid, eid, email, "Test enquiry", "New", module.now(), module.now()),
                )
            c.execute(
                "INSERT OR REPLACE INTO market_briefs(id,token,name,email,city,category,need,spec,status,created) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("brief-a", "brief-token", "Private Brief", "private@example.test", "Lagos",
                 "Clinic", "Needs a site", "{}", "new", module.now()),
            )

    def tearDown(self):
        test_app.ProspectTests.tearDown(self)

    def login_owner(self):
        with self.client.session_transaction() as s:
            s.clear()
            s["owner"] = True
            s["csrf"] = "test-csrf"

    def login_client(self, cid="client-a"):
        with self.client.session_transaction() as s:
            s.clear()
            s["client_id"] = cid
            s["role"] = "client"
            s["tier"] = "pro"
            s["csrf"] = "test-csrf"

    def post(self, path, json=None):
        return self.client.post(path, json=json or {}, headers={"X-CSRF-Token": "test-csrf"})

    def test_owner_can_mark_invoice_paid_without_lock(self):
        self.login_owner()
        response = self.post("/api/os/invoice/inv-a/paid")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["status"], "Paid")
        with module.db() as c:
            invoice = c.execute("SELECT status FROM invoices WHERE id='inv-a'").fetchone()
            lead = c.execute("SELECT stage FROM leads WHERE id='lead-a'").fetchone()
            event = c.execute(
                "SELECT detail FROM revenue_events WHERE object_id='inv-a' AND stage='paid'"
            ).fetchone()
        self.assertEqual(invoice["status"], "Paid")
        self.assertEqual(lead["stage"], "Won")
        self.assertIn("Invoice marked Paid", event["detail"])

    def test_owner_can_mark_project_delivered_without_lock(self):
        self.login_owner()
        response = self.post("/api/os/project/proj-money/delivered")
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        with module.db() as c:
            project = c.execute("SELECT stage FROM projects WHERE id='proj-money'").fetchone()
            event = c.execute(
                "SELECT detail FROM revenue_events WHERE object_id='proj-money' AND stage='delivered'"
            ).fetchone()
        self.assertEqual(project["stage"], "Delivered")
        self.assertIn("marked Delivered", event["detail"])

    def test_client_cannot_settle_own_invoice_or_delivery(self):
        self.login_client("client-a")
        paid = self.post("/api/os/invoice/inv-a/paid")
        delivered = self.post("/api/os/project/proj-money/delivered")
        self.assertEqual(paid.status_code, 403)
        self.assertEqual(delivered.status_code, 403)
        with module.db() as c:
            invoice = c.execute("SELECT status FROM invoices WHERE id='inv-a'").fetchone()
            project = c.execute("SELECT stage FROM projects WHERE id='proj-money'").fetchone()
            lead = c.execute("SELECT stage FROM leads WHERE id='lead-a'").fetchone()
        self.assertEqual(invoice["status"], "Draft")
        self.assertEqual(project["stage"], "Build")
        self.assertEqual(lead["stage"], "New")

    def test_client_cannot_read_market_briefs_or_write_price_book(self):
        self.login_client("client-a")
        self.assertEqual(self.client.get("/api/platform/market").status_code, 403)
        write = self.post("/api/platform/prices", json={
            "currency": "NGN",
            "packages": [{"id": "basic", "name": "Hijacked", "amount": 1}],
        })
        self.assertEqual(write.status_code, 403)
        with module.db() as c:
            book = c.execute("SELECT count(*) FROM price_books").fetchone()[0]
        self.assertEqual(book, 0)

    def test_delivery_snapshot_is_scoped_to_the_client(self):
        self.login_client("client-a")
        data = self.client.get("/api/platform/delivery").get_json()
        self.assertEqual([p["id"] for p in data["projects"]], ["proj-a"])
        self.assertEqual(data["paid_invoices"], 0)
        self.assertEqual([w["lead_id"] for w in data["watches"]], ["lead-a"])

    def test_outcome_metrics_breakdowns_are_scoped_to_the_client(self):
        self.login_client("client-a")
        data = self.client.get("/api/os/metrics").get_json()
        self.assertEqual(data["leads"], 1)
        self.assertEqual([row["k"] for row in data["by_source"]], ["source-a"])
        self.assertEqual([row["k"] for row in data["by_city"]], ["unknown"])
        self.assertEqual(data["won"], 0)


    def test_platform_state_does_not_expose_global_brief_or_prototype_counts(self):
        self.login_client("client-a")
        data = self.client.get("/api/platform/state").get_json()
        self.assertEqual(data["counts"]["leads"], 1)
        self.assertEqual(data["counts"]["briefs"], 0)
        self.assertEqual(data["counts"]["prototypes"], 0)
        self.login_owner()
        owner = self.client.get("/api/platform/state").get_json()
        self.assertEqual(owner["counts"]["briefs"], 1)
        self.assertEqual(owner["counts"]["leads"], 2)

    def test_owner_can_still_write_the_price_book(self):
        self.login_owner()
        response = self.post("/api/platform/prices", json={
            "currency": "NGN",
            "packages": [{"id": "basic", "name": "Basic", "amount": 250000}],
        })
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        with module.db() as c:
            row = c.execute("SELECT currency,packages FROM price_books ORDER BY updated DESC LIMIT 1").fetchone()
        self.assertEqual(row["currency"], "NGN")
        self.assertIn("250000", row["packages"])

    def test_state_enquiry_count_only_counts_the_clients_own_address(self):
        self.login_client("client-a")
        data = self.client.get("/api/state").get_json()
        self.assertEqual(data["enquiry_count"], 1)
        self.assertNotIn("offer", data["settings"])
        self.assertEqual(data["settings"]["client_name"], "client-a")
