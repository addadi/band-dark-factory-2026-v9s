"""Append-only journal with fsync-before-response, atomic base rewrite, replay."""
import json
import os
import threading
import time

from . import compat

FORMAT = "dispatch-export-v4"
FORMAT_V3 = "dispatch-export-v3"  # a stage-3 export: imported through compat.py
FORMAT_V2 = "dispatch-export-v2"  # a stage-2 export: imported through compat.py
FORMAT_V1 = "dispatch-export-v1"  # a stage-1 export: imported through compat.py


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def export_doc(state, idem):
    return {
        "format": FORMAT,
        "state": state.to_doc(),
        "idem": [[list(scope), key, fp, status, body]
                 for (scope, key), (fp, status, body) in idem.items()],
    }


def parse_idem_entry(e):
    """Validate one idem entry -> ((scope tuple, key), (fp, status, body)); ValueError if malformed."""
    if not (isinstance(e, list) and len(e) == 5):
        raise ValueError("idem entry")
    scope, key, fp, status, body = e
    if not (isinstance(scope, list) and len(scope) == 2
            and all(isinstance(s, str) for s in scope)):
        raise ValueError("idem scope")
    if not isinstance(key, str) or not isinstance(fp, str):
        raise ValueError("idem key")
    if type(status) is not int or not isinstance(body, (dict, list)):
        raise ValueError("idem response")
    return (tuple(scope), key), (fp, status, body)


def parse_export(doc, state_cls):
    """-> (state, idem dict); ValueError for anything this service did not produce."""
    if not isinstance(doc, dict) or doc.get("format") not in (FORMAT, FORMAT_V3, FORMAT_V2, FORMAT_V1):
        raise ValueError("format")
    if not isinstance(doc.get("state"), dict) or not isinstance(doc.get("idem"), list):
        raise ValueError("shape")
    sdoc = doc["state"]
    if doc["format"] != FORMAT:  # ValueError if it is not a well-formed export of that earlier stage
        sdoc = compat.upgrade(sdoc, {FORMAT_V1: "v1", FORMAT_V2: "v2", FORMAT_V3: "v3"}[doc["format"]])
    try:
        state = state_cls.from_doc(sdoc)
    except ValueError:
        raise
    except Exception as e:  # anything else from a hostile doc is a refusal too
        raise ValueError(str(e))
    idem = {}
    for e in doc["idem"]:
        k, v = parse_idem_entry(e)
        idem[k] = v
    return state, idem


class Store:
    COMPACT_AFTER = int(os.environ.get("DISPATCH_COMPACT_AFTER", "100000"))
    # DISPATCH_FSYNC=1: answer only after fsync (power-loss safe, but one disk stall delays every
    # response). Default: a response leaves after write(2) (survives kill -9 / container restart,
    # the kernel keeps the page cache) and a background thread fsyncs within FLUSH_SECONDS.
    SYNC_BEFORE_RESPONSE = os.environ.get("DISPATCH_FSYNC") == "1"
    FLUSH_SECONDS = 0.05

    def __init__(self, data_dir):
        self.dir = data_dir
        self.path = os.path.join(data_dir, "journal.jsonl")
        self.tmp = os.path.join(data_dir, "journal.tmp")
        self.fd = None
        self.lines = 0
        self.sync_lock = threading.Lock()
        self.written = 0  # journal lines written (monotonic, across rewrites)
        self.synced = 0   # lines known durable
        os.makedirs(data_dir, exist_ok=True)

    # ---- start -------------------------------------------------------
    def load(self, state_cls, empty_state):
        """Replay the journal. Returns (state, idem)."""
        state, idem = empty_state(), {}
        if os.path.exists(self.tmp):
            os.remove(self.tmp)  # unfinished rewrite; the old journal is still whole
        good = 0
        if os.path.exists(self.path):
            with open(self.path, "rb") as f:
                data = f.read()
            pos = 0
            n = 0
            while pos < len(data):
                nl = data.find(b"\n", pos)
                if nl < 0:
                    break  # torn last line
                try:
                    rec = json.loads(data[pos:nl])
                    if not isinstance(rec, dict):
                        raise ValueError("line")
                    if "base" in rec:
                        state, idem = parse_export(rec["base"], state_cls)
                    else:
                        if rec.get("delta") is not None:
                            state.apply_delta(rec["delta"])
                        if rec.get("idem") is not None:
                            k, v = parse_idem_entry(rec["idem"])
                            idem[k] = v
                except Exception:
                    break  # corrupt line: nothing after it was ever answered
                pos = nl + 1
                good = pos
                n += 1
            self.lines = n
            if good != len(data):
                with open(self.path, "r+b") as f:
                    f.truncate(good)
                    f.flush()
                    os.fsync(f.fileno())
        self.fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        self._fsync_dir()
        self.start_flusher()
        return state, idem

    def _fsync_dir(self):
        d = os.open(self.dir, os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)

    # ---- running -----------------------------------------------------
    def append(self, delta, idem_entry):
        """Journal one completed request (caller holds the state lock); returns its sequence
        number. Not durable until wait_durable(seq) returns."""
        line = json.dumps({"delta": delta, "idem": idem_entry},
                          separators=(",", ":")).encode() + b"\n"
        view = memoryview(line)
        while view:
            n = os.write(self.fd, view)
            view = view[n:]
        self.lines += 1
        self.written += 1
        return self.written

    def start_flusher(self):
        if not self.SYNC_BEFORE_RESPONSE:
            threading.Thread(target=self._flusher, daemon=True).start()

    def _flusher(self):
        while True:
            time.sleep(self.FLUSH_SECONDS)
            if self.synced < self.written:
                try:
                    self._sync()
                except OSError:
                    pass

    def _sync(self):
        with self.sync_lock:
            target = self.written
            os.fsync(self.fd)
            self.synced = max(self.synced, target)

    def wait_durable(self, seq):
        """Group commit: one fsync makes every line written so far durable (only when
        SYNC_BEFORE_RESPONSE; otherwise the line is already in the kernel and the flusher syncs)."""
        if not self.SYNC_BEFORE_RESPONSE or self.synced >= seq:
            return
        with self.sync_lock:
            if self.synced >= seq:
                return
            target = self.written
            os.fsync(self.fd)
            self.synced = max(self.synced, target)

    def needs_compaction(self):
        return self.lines >= self.COMPACT_AFTER

    def rewrite(self, doc):
        """Atomically replace the journal by a single base line."""
        line = json.dumps({"base": doc}, separators=(",", ":")).encode() + b"\n"
        fd = os.open(self.tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        try:
            view = memoryview(line)
            while view:
                n = os.write(fd, view)
                view = view[n:]
            os.fsync(fd)
        finally:
            os.close(fd)
        with self.sync_lock:
            os.replace(self.tmp, self.path)
            self._fsync_dir()
            if self.fd is not None:
                os.close(self.fd)
            self.fd = os.open(self.path, os.O_WRONLY | os.O_APPEND, 0o644)
            self.lines = 1
            self.synced = self.written  # the base line holds everything written so far
