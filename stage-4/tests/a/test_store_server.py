"""Builder A unit tests: server order of checks, role table, idempotency, journal, restart, import/export.
Run from stage-1/: python3.12 -m unittest discover -s tests/a -t .   (uses ports 19200+)."""
import http.client
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from app import server, store

BASE_PORT = [19210]
RESET = {
    "restaurants": [{"restaurant_id": "r1", "location": {"x": 10, "y": 12}, "prep_seconds": 600}],
    "couriers": [{"courier_id": "c1", "location": {"x": 3, "y": 40}, "token": "tc1"},
                 {"courier_id": "c2", "location": {"x": 5, "y": 5}, "token": "tc2"}],
    "customers": [{"customer_id": "u1", "token": "tu1"}, {"customer_id": "u2", "token": "tu2"}],
    "ops_token": "tops",
}
ORDER = {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 100}


def port():
    BASE_PORT[0] += 1
    return BASE_PORT[0]


class Client:
    def __init__(self, p):
        self.p = p
        self.c = http.client.HTTPConnection("127.0.0.1", p, timeout=5)

    def call(self, method, path, body=None, token=None, key=None, raw=None):
        h = {}
        if token:
            h["Authorization"] = "Bearer " + token
        if key is not None:
            h["Idempotency-Key"] = key
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        if data is not None:
            h["Content-Type"] = "application/json"
        self.c.request(method, path, body=data, headers=h)
        r = self.c.getresponse()
        txt = r.read()
        return r.status, (json.loads(txt) if txt else None)

    def reset(self):
        return self.call("POST", "/_test/reset", RESET)


class Inproc(unittest.TestCase):
    def start(self, data=None):
        self.data = data or self._tmp()
        svc = server.Service(self.data)
        self.svc = svc
        p = port()
        self.httpd = server.make_server(svc, "127.0.0.1", p)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.stop)
        self.cl = Client(p)
        return self.cl

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.svc.store.fd is not None:
            os.close(self.svc.store.fd)
            self.svc.store.fd = None

    def _tmp(self):
        d = tempfile.mkdtemp(prefix="a-unit-", dir="/var/tmp/sx-builder-a")
        return d

    def setUp(self):
        os.makedirs("/var/tmp/sx-builder-a", exist_ok=True)


class RoleTable(Inproc):
    """Every cell: caller x endpoint -> status (token -> permission -> path ids)."""

    def test_matrix(self):
        c = self.start()
        c.reset()
        st, o = c.call("POST", "/orders", ORDER, "tu1", "k1")
        self.assertEqual(st, 201, o)
        oid = o["order"]["order_id"]
        callers = {"none": None, "bad": "nope", "customer": "tu1", "other_customer": "tu2",
                   "courier": "tc1", "other_courier": "tc2", "ops": "tops"}
        # (method, path, body, {caller: status}) ; 'other_*' fall back to base role when absent
        post_order = ("POST", "/orders", dict(ORDER, at=200))
        rows = [
            (post_order, {"none": 401, "bad": 401, "customer": 201, "courier": 403, "ops": 403}),
            (("GET", "/orders", None), {"none": 401, "bad": 401, "customer": 403, "courier": 403, "ops": 200}),
            (("GET", "/orders/" + oid, None), {"none": 401, "bad": 401, "customer": 200, "other_customer": 404,
                                               "courier": 403, "ops": 200}),
            (("GET", "/orders/zzz", None), {"none": 401, "customer": 404, "courier": 403, "ops": 404}),
            (("GET", "/couriers/c1", None), {"none": 401, "bad": 401, "customer": 403, "courier": 200,
                                             "other_courier": 403, "ops": 200}),
            (("GET", "/couriers/zzz", None), {"none": 401, "customer": 403, "courier": 403, "ops": 404}),
            (("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "x", "at": 300}),
             {"none": 401, "customer": 403, "courier": 409, "other_courier": 403, "ops": 403}),
            (("POST", "/couriers/zzz/reports", {"event": "delivered", "order_id": "x", "at": 300}),
             {"none": 401, "customer": 403, "courier": 403, "other_courier": 403, "ops": 403}),
            (("POST", "/ticks", {"at": 400}), {"none": 401, "customer": 403, "courier": 403, "ops": 200}),
            (("GET", "/ledger", None), {"none": 401, "customer": 403, "courier": 403, "ops": 200}),
            (("GET", "/summary", None), {"none": 401, "customer": 403, "courier": 403, "ops": 200}),
        ]
        n = [0]
        for (method, path, body), cells in rows:
            for who, want in cells.items():
                n[0] += 1
                got, resp = c.call(method, path, body, callers[who], key="m%d" % n[0])
                if want == 201 and got == 201:
                    pass
                self.assertEqual(got, want, (method, path, who, resp))
                if want in (401, 403, 404):
                    self.assertIn(resp["error"]["code"], ("unauthenticated", "forbidden", "not_found"))

    def test_health_and_test_endpoints_need_no_token(self):
        c = self.start()
        self.assertEqual(c.call("GET", "/health")[0], 200)
        self.assertEqual(c.reset()[0], 204)
        self.assertEqual(c.call("GET", "/_test/export")[0], 200)

    def test_unknown_route(self):
        c = self.start()
        self.assertEqual(c.call("GET", "/nope")[0], 404)


class CheckOrder(Inproc):
    def test_permission_before_path_before_body_before_key_before_stale(self):
        c = self.start()
        c.reset()
        self.assertEqual(c.call("POST", "/ticks", {"at": 50}, "tops", "t0")[0], 200)
        # 401 beats everything
        self.assertEqual(c.call("POST", "/ticks", raw="{bad", key=None)[0], 401)
        # 403 beats a bad body
        self.assertEqual(c.call("POST", "/ticks", raw="{bad", token="tu1")[0], 403)
        # 403 beats 404 path
        self.assertEqual(c.call("POST", "/couriers/zzz/reports", {"x": 1}, "tc1")[0], 403)
        # 404 path beats bad body
        self.assertEqual(c.call("GET", "/orders/zzz", None, "tu1")[0], 404)
        # bad body beats missing key
        st, r = c.call("POST", "/ticks", raw="{bad", token="tops")
        self.assertEqual((st, r["error"]["code"]), (422, "validation_failed"))
        # missing key is 422
        st, r = c.call("POST", "/ticks", {"at": 60}, "tops")
        self.assertEqual((st, r["error"]["code"]), (422, "validation_failed"))
        # key too long / empty
        self.assertEqual(c.call("POST", "/ticks", {"at": 60}, "tops", "k" * 201)[0], 422)
        self.assertEqual(c.call("POST", "/ticks", {"at": 60}, "tops", "")[0], 422)
        self.assertEqual(c.call("POST", "/ticks", {"at": 60}, "tops", "k" * 200)[0], 200)
        # reused key (different body) beats stale_time
        st, r = c.call("POST", "/ticks", {"at": 10}, "tops", "k" * 200)
        self.assertEqual((st, r["error"]["code"]), (409, "idempotency_key_reuse"))
        # stale_time with a fresh key
        st, r = c.call("POST", "/ticks", {"at": 10}, "tops", "fresh")
        self.assertEqual((st, r["error"]["code"]), (409, "stale_time"))
        # repeat of an earlier request still returns its response although now stale
        st, r = c.call("POST", "/ticks", {"at": 50}, "tops", "t0")
        self.assertEqual((st, r), (200, {"dispatches": [], "routes": []}))

    def test_invalid_json_forms(self):
        c = self.start()
        c.reset()
        for raw in ("", "nul", "[1]", "NaN", '{"at": NaN}', "\xff", '{"at":1e999}'):
            st, r = c.call("POST", "/ticks", token="tops", key="x" + str(len(raw)), raw=raw)
            self.assertEqual((st, r["error"]["code"]), (422, "validation_failed"), raw)

    def test_reset_invalid_changes_nothing(self):
        c = self.start()
        c.reset()
        c.call("POST", "/orders", ORDER, "tu1", "k1")
        self.assertEqual(c.call("POST", "/_test/reset", {"restaurants": 1})[0], 422)
        self.assertEqual(c.call("GET", "/orders", None, "tops")[0], 200)
        self.assertEqual(c.call("POST", "/_test/reset", raw="zz")[0], 422)


class Idempotency(Inproc):
    def test_replay_same_key(self):
        c = self.start()
        c.reset()
        a = c.call("POST", "/orders", ORDER, "tu1", "k1")
        b = c.call("POST", "/orders", dict(reversed(list(ORDER.items()))), "tu1", "k1")
        self.assertEqual(a, b)
        self.assertEqual(a[0], 201)
        self.assertEqual(len(c.call("GET", "/orders", None, "tops")[1]["orders"]), 1)

    def test_scope_is_caller(self):
        c = self.start()
        c.reset()
        a = c.call("POST", "/orders", ORDER, "tu1", "k1")
        b = c.call("POST", "/orders", ORDER, "tu2", "k1")
        self.assertEqual((a[0], b[0]), (201, 201))
        self.assertNotEqual(a[1]["order"]["order_id"], b[1]["order"]["order_id"])

    def test_different_body_or_path(self):
        c = self.start()
        c.reset()
        c.call("POST", "/orders", ORDER, "tu1", "k1")
        st, r = c.call("POST", "/orders", dict(ORDER, price=9000), "tu1", "k1")
        self.assertEqual((st, r["error"]["code"]), (409, "idempotency_key_reuse"))
        c.call("POST", "/ticks", {"at": 500}, "tops", "kt")
        st, r = c.call("POST", "/couriers/c1/reports",
                       {"event": "delivered", "order_id": "x", "at": 500}, "tc1", "kt")
        self.assertEqual(st, 409)
        c.call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "x", "at": 600}, "tc1", "kr")
        st, r = c.call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "y", "at": 600}, "tc1", "kr")
        self.assertEqual((st, r["error"]["code"]), (409, "idempotency_key_reuse"))

    def test_refusal_is_replayed(self):
        c = self.start()
        c.reset()
        c.call("POST", "/ticks", {"at": 900}, "tops", "t")
        a = c.call("POST", "/ticks", {"at": 5}, "tops", "stale1")
        self.assertEqual(a[1]["error"]["code"], "stale_time")
        self.assertEqual(c.call("POST", "/ticks", {"at": 5}, "tops", "stale1"), a)

    def test_concurrent_same_key_one_effect(self):
        c = self.start()
        c.reset()
        res = []

        def go():
            cc = Client(c.p)
            res.append(cc.call("POST", "/orders", ORDER, "tu1", "same"))
        ts = [threading.Thread(target=go) for _ in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(r == res[0] for r in res), res)
        self.assertEqual(len(c.call("GET", "/orders", None, "tops")[1]["orders"]), 1)


class Durability(Inproc):
    def test_restart_keeps_state_and_idem(self):
        c = self.start()
        c.reset()
        first = c.call("POST", "/orders", ORDER, "tu1", "k1")
        c.call("POST", "/ticks", {"at": 700}, "tops", "t1")
        refusal = c.call("POST", "/ticks", {"at": 1}, "tops", "t2")
        before = c.call("GET", "/_test/export")
        data = self.data
        self.stop()
        c2 = self.start(data)
        self.assertEqual(c2.call("GET", "/_test/export"), before)
        self.assertEqual(c2.call("POST", "/orders", ORDER, "tu1", "k1"), first)
        self.assertEqual(c2.call("POST", "/ticks", {"at": 1}, "tops", "t2"), refusal)
        self.assertEqual(c2.call("GET", "/orders", None, "tops")[1]["orders"].__len__(), 1)

    def test_torn_last_line_is_dropped(self):
        c = self.start()
        c.reset()
        c.call("POST", "/orders", ORDER, "tu1", "k1")
        before = c.call("GET", "/_test/export")
        data = self.data
        self.stop()
        with open(os.path.join(data, "journal.jsonl"), "ab") as f:
            f.write(b'{"delta": {"orders": {"x":')
        c2 = self.start(data)
        self.assertEqual(c2.call("GET", "/_test/export"), before)
        # appends after the repair stay readable
        c2.call("POST", "/ticks", {"at": 800}, "tops", "t9")
        after = c2.call("GET", "/_test/export")
        data = self.data
        self.stop()
        c3 = self.start(data)
        self.assertEqual(c3.call("GET", "/_test/export"), after)

    def test_compaction_keeps_state(self):
        os.environ["DISPATCH_COMPACT_AFTER"] = "5"
        store.Store.COMPACT_AFTER = 5
        self.addCleanup(lambda: setattr(store.Store, "COMPACT_AFTER", 20000))
        c = self.start()
        c.reset()
        for i in range(12):
            c.call("POST", "/ticks", {"at": 60 * i}, "tops", "t%d" % i)
        before = c.call("GET", "/_test/export")
        with open(os.path.join(self.data, "journal.jsonl")) as f:
            self.assertLess(len(f.readlines()), 7)
        data = self.data
        self.stop()
        self.assertEqual(self.start(data).call("GET", "/_test/export"), before)

    def test_reset_is_durable(self):
        c = self.start()
        c.reset()
        c.call("POST", "/orders", ORDER, "tu1", "k1")
        c.reset()
        before = c.call("GET", "/_test/export")
        data = self.data
        self.stop()
        c2 = self.start(data)
        self.assertEqual(c2.call("GET", "/_test/export"), before)
        self.assertEqual(c2.call("GET", "/orders", None, "tops")[1]["orders"], [])


class Transfer(Inproc):
    def test_export_import_roundtrip(self):
        c = self.start()
        c.reset()
        r1 = c.call("POST", "/orders", ORDER, "tu1", "k1")
        c.call("POST", "/ticks", {"at": 300}, "tops", "t1")
        doc = c.call("GET", "/_test/export")[1]
        c.reset()
        self.assertEqual(c.call("GET", "/orders", None, "tops")[1]["orders"], [])
        self.assertEqual(c.call("POST", "/_test/import", doc)[0], 204)
        self.assertEqual(c.call("GET", "/_test/export")[1], doc)
        self.assertEqual(c.call("POST", "/orders", ORDER, "tu1", "k1"), r1)
        # and it survives a restart
        before = c.call("GET", "/_test/export")
        data = self.data
        self.stop()
        self.assertEqual(self.start(data).call("GET", "/_test/export"), before)

    def test_bad_import_changes_nothing(self):
        c = self.start()
        c.reset()
        c.call("POST", "/orders", ORDER, "tu1", "k1")
        before = c.call("GET", "/_test/export")
        doc = before[1]
        bad = [None, [], {}, {"format": "x"}, dict(doc, format="other"), dict(doc, state=[]),
               dict(doc, idem="x"), dict(doc, idem=[[1]]),
               dict(doc, idem=[[["a"], "k", "f", 200, {}]]),
               {k: v for k, v in doc.items() if k != "state"}]
        for b in bad:
            st, r = c.call("POST", "/_test/import", b)
            self.assertEqual((st, r["error"]["code"]), (422, "validation_failed"), b)
        self.assertEqual(c.call("POST", "/_test/import", raw="{x")[0], 422)
        self.assertEqual(c.call("GET", "/_test/export"), before)


class FsyncOffResponsePath(Inproc):
    """R1-9: a stalled disk sync never delays a response; the record is already in the kernel."""

    def test_stalled_fsync_does_not_delay_responses(self):
        c = self.start()
        c.reset()
        real = os.fsync

        def slow(fd):
            time.sleep(1.5)
            return real(fd)
        os.fsync = slow
        try:
            worst = 0
            for i in range(10):
                t = time.time()
                st, _ = c.call("POST", "/ticks", {"at": 10 + i}, "tops", "s%d" % i)
                worst = max(worst, time.time() - t)
                self.assertEqual(st, 200)
            self.assertLess(worst, 0.3)
            # the lines are in the file already (readable by another process) although no sync ran
            with open(os.path.join(self.data, "journal.jsonl"), "rb") as f:
                self.assertEqual(len(f.read().splitlines()), 11)
        finally:
            os.fsync = real


class Kill9(unittest.TestCase):
    def test_kill9_mid_day(self):
        os.makedirs("/var/tmp/sx-builder-a", exist_ok=True)
        data = tempfile.mkdtemp(prefix="a-kill-", dir="/var/tmp/sx-builder-a")
        p = port()
        env = dict(os.environ, PORT=str(p), DATA_DIR=data)

        def boot():
            proc = subprocess.Popen([sys.executable, "-m", "app.main"], env=env,
                                    stderr=subprocess.DEVNULL)
            for _ in range(100):
                try:
                    if Client(p).call("GET", "/health")[0] == 200:
                        return proc
                except OSError:
                    time.sleep(0.05)
            proc.kill()
            self.fail("no health")
        proc = boot()
        try:
            c = Client(p)
            c.reset()
            resp = []
            for i in range(30):
                resp.append(c.call("POST", "/orders", dict(ORDER, at=100 + i), "tu1", "k%d" % i))
                c.call("POST", "/ticks", {"at": 100 + i}, "tops", "t%d" % i)
            before = c.call("GET", "/_test/export")
            proc.send_signal(signal.SIGKILL)
            proc.wait()
            proc = boot()
            c = Client(p)
            self.assertEqual(c.call("GET", "/_test/export"), before)
            for i in range(30):
                self.assertEqual(c.call("POST", "/orders", dict(ORDER, at=100 + i), "tu1", "k%d" % i), resp[i])
        finally:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    unittest.main()
