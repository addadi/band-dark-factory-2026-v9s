"""HTTP layer: routing, callers, order of checks, retries (§10), durability glue."""
import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, unquote

from . import domain, history, store, validate
from .domain import ApiError

MAX_BODY = 512 * 1024 * 1024

REASONS = {200: "OK", 201: "Created", 204: "No Content", 401: "Unauthorized",
           403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
           409: "Conflict", 422: "Unprocessable Entity", 500: "Internal Server Error"}

# route name -> (methods, roles allowed)
ROUTES = {
    "orders_create": ("POST", {"customer"}),
    "order_cancel": ("POST", {"customer"}),
    "orders_list": ("GET", {"ops"}),
    "order_get": ("GET", {"customer", "ops"}),
    "courier_get": ("GET", {"courier", "ops"}),
    "couriers_list": ("GET", {"ops"}),
    "courier_report": ("POST", {"courier"}),
    "tick": ("POST", {"ops"}),
    "ledger": ("GET", {"ops"}),
    "summary": ("GET", {"ops"}),
}


class Page(bytes):
    """A response body that is HTML, not JSON."""


def _load_console():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "console.html"), "rb") as f:
        return Page(f.read())


CONSOLE = _load_console()
CONSOLE_CSP = ("default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; "
               "script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")


def err_body(code, message):
    return {"error": {"code": code, "message": message}}


def match(path):
    """-> (kind, name, params) or None.  kind: 'health' | 'test' | 'api'."""
    if path == "/health":
        return ("health", "health", {})
    if path in ("/_test/reset", "/_test/import", "/_test/export"):
        return ("test", path[len("/_test/"):], {})
    seg = path.split("/")
    if seg[0] != "":
        return None
    seg = seg[1:]
    if seg == ["console"]:
        return ("console", "console", {})
    if seg == ["couriers"]:
        return ("api", "couriers_list", {})
    if seg == ["orders"]:
        return ("api", "orders", {})
    if len(seg) == 2 and seg[0] == "orders" and seg[1]:
        return ("api", "order_get", {"order_id": unquote(seg[1])})
    if len(seg) == 3 and seg[0] == "orders" and seg[2] == "cancel" and seg[1]:
        return ("api", "order_cancel", {"order_id": unquote(seg[1])})
    if len(seg) == 2 and seg[0] == "couriers" and seg[1]:
        return ("api", "courier_get", {"courier_id": unquote(seg[1])})
    if len(seg) == 3 and seg[0] == "couriers" and seg[2] == "reports" and seg[1]:
        return ("api", "courier_report", {"courier_id": unquote(seg[1])})
    if seg == ["ticks"]:
        return ("api", "tick", {})
    if seg == ["ledger"]:
        return ("api", "ledger", {})
    if seg == ["summary"]:
        return ("api", "summary", {})
    return None


def _bad_const(_):
    raise ValueError("non-finite number")


def parse_json(raw):
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_bad_const)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise ApiError(422, "validation_failed", "body is not valid JSON")


def empty_state():
    return domain.State.from_reset({"restaurants": [], "couriers": [], "customers": [],
                                    "ops_token": ""})


class Service:
    def __init__(self, data_dir):
        self.lock = threading.Lock()
        self.store = store.Store(data_dir)
        self.state, self.idem = self.store.load(domain.State, empty_state)

    # -- helpers ---------------------------------------------------------
    def _commit(self, delta, scope, key, fp, status, body):
        """Record the response for the key and make the request durable. Lock held."""
        entry = None
        if key is not None:
            self.idem[(scope, key)] = (fp, status, body)
            entry = [list(scope), key, fp, status, body]
        try:
            self.store.append(delta, entry)
            if self.store.needs_compaction():
                self.store.rewrite(store.export_doc(self.state, self.idem))
        except BaseException as e:  # memory is ahead of the journal: the journal is the truth
            print("journal failure: %r" % (e,), file=sys.stderr, flush=True)
            os._exit(70)

    def _locked(self, fn, *args):
        """Run under the state lock; answer only once every journal line written so far
        (this request's included, and any state it read) is durable. fsyncs are shared
        between concurrent requests (group commit)."""
        with self.lock:
            try:
                res = fn(*args)
            except ApiError as e:
                res = (e.status, err_body(e.code, e.message))
            seq = self.store.written
        try:
            self.store.wait_durable(seq)
        except BaseException as e:
            print("journal fsync failure: %r" % (e,), file=sys.stderr, flush=True)
            os._exit(70)
        return res

    # -- entry point ------------------------------------------------------
    def handle(self, method, target, headers, raw):
        """-> (status, body or None).  Never raises."""
        try:
            return self._handle(method, target, headers, raw)
        except ApiError as e:
            return e.status, err_body(e.code, e.message)
        except Exception as e:  # defect: answer, do not die
            print("internal error: %r" % (e,), file=sys.stderr, flush=True)
            return 500, err_body("internal_error", "internal error")

    def _handle(self, method, target, headers, raw):
        parts = urlsplit(target)
        m = match(parts.path)
        if m is None:
            return 404, err_body("not_found", "no such endpoint")
        kind, name, params = m
        if kind == "health":
            if method != "GET":
                return 405, err_body("method_not_allowed", method)
            return 200, {"status": "ok"}
        if kind == "console":
            if method != "GET":
                return 405, err_body("method_not_allowed", method)
            return 200, Page(CONSOLE)
        if kind == "test":
            want = "GET" if name == "export" else "POST"
            if method != want:
                return 405, err_body("method_not_allowed", method)
            return self._locked(getattr(self, "_test_" + name), raw)
        if name == "orders":
            name = "orders_create" if method == "POST" else "orders_list"
        methods, roles = ROUTES[name]
        if method != methods:
            return 405, err_body("method_not_allowed", method)
        query = parse_qs(parts.query, keep_blank_values=True)
        return self._locked(self._api, name, roles, params, query, headers, raw, parts.path, method)

    # -- /_test -----------------------------------------------------------
    def _test_reset(self, raw):
        state = domain.State.from_reset(validate.reset(parse_json(raw)))
        self._replace(state, {})
        return 204, None

    def _test_import(self, raw):
        doc = parse_json(raw)
        try:
            state, idem = store.parse_export(doc, domain.State)
        except ValueError as e:
            raise ApiError(422, "validation_failed", "not a document this service exported")
        self._replace(state, idem)
        return 204, None

    def _test_export(self, raw):
        return 200, store.export_doc(self.state, self.idem)

    def _replace(self, state, idem):
        try:
            self.store.rewrite(store.export_doc(state, idem))
        except BaseException as e:
            # the old journal is intact (atomic replace): keep the old state
            print("journal rewrite failure: %r" % (e,), file=sys.stderr, flush=True)
            raise ApiError(500, "internal_error", "could not persist")
        self.state, self.idem = state, idem

    # -- authenticated API ---------------------------------------------------
    def _api(self, name, roles, params, query, headers, raw, path, method):
        st = self.state
        # 1. token
        auth = headers.get("Authorization") or ""
        token = auth[7:] if auth[:7].lower() == "bearer " else ""
        caller = st.caller(token) if token else None
        if caller is None:
            raise ApiError(401, "unauthenticated", "missing or unknown token")
        kind, cid = caller
        # 2. what the caller may do
        if kind not in roles:
            raise ApiError(403, "forbidden", "not allowed for this caller")
        if "courier_id" in params and kind == "courier" and params["courier_id"] != cid:
            raise ApiError(403, "forbidden", "another courier's record")
        # 3. ids in the path
        if name in ("order_get", "order_cancel"):
            oid = params["order_id"]
            if not st.has_order(oid) or (kind == "customer" and st.order_owner(oid) != cid):
                raise ApiError(404, "not_found", "no such order")
        elif "courier_id" in params and not st.has_courier(params["courier_id"]):
            raise ApiError(404, "not_found", "no such courier")
        # reads
        if name == "order_get":
            t = history.parse_as_of(query, st.max_at)
            status, body = st.get_order(params["order_id"])
            if t is None:
                return status, body
            past = history.order_as_of(body, t, st.orders[params["order_id"]].get("dispatch_log"))
            if past is None:
                raise ApiError(404, "not_found", "no such order at that time")
            return 200, past
        if name == "courier_get":
            return st.get_courier(params["courier_id"])
        if name == "orders_list":
            return st.list_orders(validate.orders_query(query, st.has_order))
        if name == "ledger":
            return st.ledger(validate.ledger_query(query, st.has_ledger))
        if name == "couriers_list":
            return st.list_couriers()
        if name == "summary":
            t = history.parse_as_of(query, st.max_at)
            return st.summary() if t is None else (200, history.summary_as_of(st, t))
        # 4. body
        body = parse_json(raw)
        if name == "orders_create":
            norm = validate.order(body, st.restaurants)
        elif name == "courier_report":
            norm = validate.report(body)
        elif name == "order_cancel":
            norm = validate.cancel(body)
        else:
            norm = validate.tick(body)
        key = validate.idempotency_key(headers.get("Idempotency-Key"))
        # 5. repeated key
        scope = (kind, cid)
        fp = method + " " + path + " " + store.canon(body)
        hit = self.idem.get((scope, key))
        if hit is not None:
            if hit[0] != fp:
                raise ApiError(409, "idempotency_key_reuse", "key used with a different request")
            return hit[1], hit[2]
        # 6. domain: stale_time, then state
        try:
            if name == "orders_create":
                status, resp, delta = st.place_order(cid, norm)
            elif name == "courier_report":
                status, resp, delta = st.report(params["courier_id"], norm)
            elif name == "order_cancel":
                status, resp, delta = st.cancel_order(params["order_id"], norm)
            else:
                status, resp, delta = st.tick(norm)
        except ApiError as e:
            status, resp, delta = e.status, err_body(e.code, e.message), None
        except Exception as e:  # a defect after state may have changed: the journal is the truth
            print("domain failure, restarting from journal: %r" % (e,), file=sys.stderr, flush=True)
            os._exit(70)
        self._commit(delta, scope, key, fp, status, resp)
        return status, resp


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 300
    service = None

    def log_message(self, *a):
        pass

    def setup(self):
        super().setup()
        try:
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def _read_body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            out = bytearray()
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline().strip():
                        pass
                    break
                out += self.rfile.read(size)
                self.rfile.readline()
                if len(out) > MAX_BODY:
                    raise ValueError("too large")
            return bytes(out)
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > MAX_BODY:
            raise ValueError("bad length")
        return self.rfile.read(n) if n else b""

    def _serve(self):
        try:
            raw = self._read_body()
        except (ValueError, OSError):
            self.close_connection = True
            status, body = 422, err_body("validation_failed", "unreadable request body")
        else:
            status, body = self.service.handle(self.command, self.path, self.headers, raw)
        if body is None:
            payload = b""
        elif isinstance(body, Page):
            payload = bytes(body)
        else:
            payload = json.dumps(body, separators=(",", ":")).encode()
        head = ["HTTP/1.1 %d %s" % (status, REASONS.get(status, "Status")),
                "Content-Length: %d" % len(payload)]
        if isinstance(body, Page):
            head.append("Content-Type: text/html; charset=utf-8")
            head.append("Content-Security-Policy: " + CONSOLE_CSP)
            head.append("Cache-Control: no-store")
            head.append("X-Content-Type-Options: nosniff")
        elif status != 204:
            head.append("Content-Type: application/json")
        if self.close_connection:
            head.append("Connection: close")
        self.wfile.write(("\r\n".join(head) + "\r\n\r\n").encode() + payload)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _serve


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256
    allow_reuse_address = True


def make_server(service, host, port):
    handler = type("BoundHandler", (Handler,), {"service": service})
    return Server((host, port), handler)
