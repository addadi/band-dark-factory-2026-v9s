"""Upgrades: stage-1 and stage-2 exports (written by the accepted services) import, the day continues as the old
service would have, nothing else is accepted; export is v3."""
import copy
import json
import os
import unittest

from app import compat, domain, store
from tests.a.test_store_server import Inproc, RESET

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "v1_export.json")) as f:
    V1 = json.load(f)
with open(os.path.join(HERE, "fixtures", "v2_export.json")) as f:
    V2 = json.load(f)


class Convert(unittest.TestCase):
    def test_couriers_orders_plans(self):
        s = compat.convert_state(V1["state"])
        c = s["couriers"]
        self.assertEqual(set(c), {"c1", "c2", "c3"})
        self.assertEqual(c["c1"]["route"], [{"order_id": "ord-0000003", "action": "pickup"},
                                            {"order_id": "ord-0000003", "action": "dropoff"}])
        self.assertEqual((c["c1"]["order_ids"], c["c1"]["leave_at"], c["c1"]["delivered_count"]),
                         (["ord-0000003"], 910, 1))
        self.assertEqual(c["c2"]["route"], [{"order_id": "ord-0000002", "action": "dropoff"}])
        self.assertEqual((c["c2"]["order_ids"], c["c2"]["leave_at"]), (["ord-0000002"], 920))
        self.assertEqual((c["c3"]["route"], c["c3"]["order_ids"], c["c3"]["leave_at"]), ([], [], None))
        for cid in c:
            self.assertEqual(c[cid]["capacity"], 1)
            for gone in ("status", "order_id", "dispatched_at"):
                self.assertNotIn(gone, c[cid])
        pays = {o["order_id"]: o["pay"] for o in s["orders"]}
        self.assertEqual(pays, {"ord-0000001": 260, "ord-0000002": 0, "ord-0000003": 0})
        self.assertEqual(s["plans"], {})
        for k in ("restaurants", "customers", "ops_token", "ledger", "max_at", "next_seq"):
            self.assertEqual(s[k], V1["state"][k])

    def test_domain_accepts_the_converted_state(self):
        domain.State.from_doc(compat.convert_v2(compat.convert_state(V1["state"])))

    def test_stored_responses_byte_exact(self):
        state, idem = store.parse_export(V1, domain.State)
        self.assertEqual(len(idem), len(V1["idem"]))
        for scope, key, fp, status, body in V1["idem"]:
            self.assertEqual(idem[(tuple(scope), key)], (fp, status, body))
            self.assertNotIn("routes", body)

    def test_hostile_stage1_documents(self):
        def bad(name, f):
            d = copy.deepcopy(V1)
            f(d)
            with self.assertRaises(ValueError, msg=name):
                store.parse_export(d, domain.State)
        bad("extra key", lambda d: d["state"].__setitem__("zz", 1))
        bad("missing queues", lambda d: d["state"].pop("queues"))
        bad("courier status", lambda d: d["state"]["couriers"]["c1"].__setitem__("status", "flying"))
        bad("courier unknown order", lambda d: d["state"]["couriers"]["c1"].__setitem__("order_id", "nope"))
        bad("idle with order", lambda d: d["state"]["couriers"]["c3"].__setitem__("order_id", "ord-0000001"))
        bad("courier extra field", lambda d: d["state"]["couriers"]["c1"].__setitem__("capacity", 2))
        bad("orders not list", lambda d: d["state"].__setitem__("orders", {}))
        bad("courier id mismatch", lambda d: d["state"]["couriers"]["c1"].__setitem__("courier_id", "cX"))
        bad("order holder mismatch", lambda d: [o for o in d["state"]["orders"] if o["order_id"] == "ord-0000003"][0].__setitem__("courier_id", "c2"))
        bad("unknown format", lambda d: d.__setitem__("format", "dispatch-export-v4"))
        bad("idem malformed", lambda d: d["idem"].append([1]))
        bad("max_at below orders", lambda d: d["state"].__setitem__("max_at", 5))


class ConvertV2(unittest.TestCase):
    def test_adds_only_the_stage3_fields(self):
        s3 = compat.convert_v2(V2["state"])
        self.assertEqual(s3["traffic"], [{"from": 0, "seconds_per_block": 20}])
        for cid, c in s3["couriers"].items():
            old = V2["state"]["couriers"][cid]
            self.assertIsNone(c["shift"])
            self.assertEqual({k: v for k, v in c.items() if k not in ("shift", "last_report_at")}, old)
        for o, old in zip(s3["orders"], V2["state"]["orders"]):
            self.assertIsNone(o["scheduled_for"])
            self.assertEqual({k: v for k, v in o.items() if k != "scheduled_for"}, old)
        for k in ("restaurants", "customers", "ops_token", "ledger", "plans", "max_at", "next_seq"):
            self.assertEqual(s3[k], V2["state"][k])

    def test_last_report_at_is_the_couriers_latest_report(self):
        def latest(doc, cid):
            ts = [t for o in doc["orders"] if o["courier_id"] == cid
                  for t in (o["picked_up_at"], o["delivered_at"]) if t is not None]
            return max(ts) if ts else None
        for src in (compat.convert_v2(V2["state"]), compat.convert_v2(compat.convert_state(V1["state"]))):
            for cid, c in src["couriers"].items():
                self.assertEqual(c["last_report_at"], latest(src, cid), cid)
        # v1 fixture: c1 delivered ord-0000001 at 900 -> its previous report is 900 at least
        self.assertGreaterEqual(compat.convert_v2(compat.convert_state(V1["state"]))["couriers"]["c1"]["last_report_at"], 900)

    def test_input_not_mutated(self):
        before = copy.deepcopy(V2)
        compat.convert_v2(V2["state"])
        self.assertEqual(V2, before)

    def test_domain_accepts_it_and_round_trips(self):
        st = domain.State.from_doc(compat.convert_v2(V2["state"]))
        self.assertEqual(domain.State.from_doc(st.to_doc()).to_doc(), st.to_doc())

    def test_stored_responses_byte_exact(self):
        state, idem = store.parse_export(V2, domain.State)
        self.assertEqual(len(idem), len(V2["idem"]))
        for scope, key, fp, status, body in V2["idem"]:
            self.assertEqual(idem[(tuple(scope), key)], (fp, status, body))
            self.assertNotIn("eta", json.dumps(body))

    def test_hostile_stage2_documents(self):
        def bad(name, f):
            d = copy.deepcopy(V2)
            f(d)
            with self.assertRaises(ValueError, msg=name):
                store.parse_export(d, domain.State)
        bad("extra state key", lambda d: d["state"].__setitem__("traffic", []))
        bad("missing plans", lambda d: d["state"].pop("plans"))
        bad("courier extra field", lambda d: d["state"]["couriers"]["c1"].__setitem__("shift", None))
        bad("courier missing field", lambda d: d["state"]["couriers"]["c1"].pop("capacity"))
        bad("order already scheduled", lambda d: d["state"]["orders"][0].__setitem__("scheduled_for", 5))
        bad("couriers not dict", lambda d: d["state"].__setitem__("couriers", []))
        bad("orders not list", lambda d: d["state"].__setitem__("orders", {}))
        bad("order not dict", lambda d: d["state"]["orders"].append(1))
        bad("route names unknown order", lambda d: d["state"]["couriers"]["c1"]["route"].append(
            {"order_id": "nope", "action": "dropoff"}))
        bad("idem malformed", lambda d: d["idem"].append([1]))


class ImportThroughService(Inproc):
    def test_import_v2_then_continue_day(self):
        c = self.start()
        c.reset()
        self.assertEqual(c.call("POST", "/_test/import", V2)[0], 204)
        st, body = c.call("GET", "/couriers", None, "tops")
        byid = {x["courier_id"]: x for x in body["couriers"]}
        old = {x["courier_id"]: x for x in V2["state"]["couriers"].values()}
        for cid, x in byid.items():
            self.assertIsNone(x["shift"])
            for k in ("capacity", "order_ids", "route", "location", "delivered_count"):
                self.assertEqual(x[k], old[cid][k], (cid, k))
            r = old[cid]["route"]
            self.assertEqual(x["status"], "idle" if not r else ("to_pickup" if r[0]["action"] == "pickup" else "to_dropoff"))
        st, o = c.call("GET", "/orders/ord-0000001", None, "tops")
        self.assertEqual((st, o["scheduled_for"]), (200, None))
        self.assertEqual(o["eta"] is None, o["status"] not in ("dispatched", "picked_up"))
        # a response completed before the export is repeated exactly
        scope, key, fp, status, first = V2["idem"][0]
        self.assertEqual(c.call("POST", "/orders", json.loads(fp.split(" ", 2)[2]), "tu1", key), (status, first))
        # the day continues: 20 s per block, no shifts
        st, r = c.call("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 900},
                       "tu1", "after-1")
        self.assertEqual(st, 201, r)
        self.assertEqual(r["order"]["promised_by"], 900 + 600 + 20 * (20 + 6) + 900)


    def test_import_v1_then_continue_day(self):
        c = self.start()
        c.reset()
        self.assertEqual(c.call("POST", "/_test/import", V1)[0], 204)
        # state as exported
        st, body = c.call("GET", "/couriers", None, "tops")
        self.assertEqual(st, 200)
        byid = {x["courier_id"]: x for x in body["couriers"]}
        self.assertEqual((byid["c2"]["status"], byid["c2"]["order_ids"], byid["c2"]["capacity"]), ("to_dropoff", ["ord-0000002"], 1))
        self.assertEqual(byid["c1"]["route"][0], {"order_id": "ord-0000003", "action": "pickup"})
        self.assertEqual(byid["c3"]["status"], "idle")
        # a response completed before the export is repeated exactly
        scope, key, fp, status, first = V1["idem"][0]
        self.assertEqual(c.call("POST", "/orders", json.loads(fp.split(" ", 2)[2]), "tu1", key), (status, first))
        # the day continues as stage 1 would have: delivery pays 600 + 10*blocks, ledger sums to the price
        st, r = c.call("POST", "/couriers/c2/reports", {"event": "delivered", "order_id": "ord-0000002", "at": 1000}, "tc2", "n1")
        self.assertEqual(st, 200, r)
        st, led = c.call("GET", "/ledger", None, "tops")
        e = led["entries"][-1]
        self.assertEqual((e["order_id"], e["price"], e["restaurant"], e["courier"], e["platform"]),
                         ("ord-0000002", 9000, 6300, 860, 1840))
        # in-flight pickup order: pick up at ready_at then deliver: pays 10*26 too
        st, r = c.call("POST", "/couriers/c1/reports", {"event": "picked_up", "order_id": "ord-0000003", "at": 1510}, "tc1", "n2")
        self.assertEqual(st, 200, r)
        st, r = c.call("POST", "/couriers/c1/reports", {"event": "delivered", "order_id": "ord-0000003", "at": 1900}, "tc1", "n3")
        self.assertEqual(st, 200, r)
        e = c.call("GET", "/ledger", None, "tops")[1]["entries"][-1]
        self.assertEqual((e["price"], e["courier"], e["restaurant"], e["platform"]), (7000, 860, 4900, 1240))
        st, summ = c.call("GET", "/summary", None, "tops")
        self.assertEqual((summ["delivered"], summ["courier_total"]), (3, 3 * 860))

    def test_imported_courier_keeps_its_previous_report_time(self):
        c = self.start()
        c.reset()
        self.assertEqual(c.call("POST", "/_test/import", V2)[0], 204)
        # c1 picked up ord-0000001 at 700 in the export: an earlier `at` is a stale report
        st, r = c.call("GET", "/couriers/c1", None, "tops")
        self.assertEqual(r["route"][0]["action"], "pickup")
        st, r = c.call("POST", "/couriers/c1/reports", {"event": "picked_up", "order_id": r["route"][0]["order_id"], "at": 650},
                       "tc1", "late-1")
        self.assertEqual((st, r["error"]["code"]), (409, "stale_time"))

    def test_export_is_v3_and_round_trips(self):
        c = self.start()
        c.reset()
        c.call("POST", "/_test/import", V1)
        doc = c.call("GET", "/_test/export")[1]
        self.assertEqual(doc["format"], "dispatch-export-v3")
        self.assertEqual(c.call("POST", "/_test/import", doc)[0], 204)
        self.assertEqual(c.call("GET", "/_test/export")[1], doc)
        data = self.data
        self.stop()
        self.assertEqual(self.start(data).call("GET", "/_test/export")[1], doc)

    def test_bad_import_changes_nothing(self):
        c = self.start()
        c.reset()
        c.call("POST", "/orders", {"restaurant_id": "r1", "dropoff": {"x": 30, "y": 18}, "price": 8400, "at": 10}, "tu1", "k1")
        before = c.call("GET", "/_test/export")
        for bad in (dict(V1, format="other"), dict(V1, state=dict(V1["state"], queues=None)), {"format": "dispatch-export-v1"}):
            st, r = c.call("POST", "/_test/import", bad)
            self.assertEqual((st, r["error"]["code"]), (422, "validation_failed"))
        self.assertEqual(c.call("GET", "/_test/export"), before)


if __name__ == "__main__":
    unittest.main()
