"""Entry point: python -m app.main (from the stage folder)."""
import gc
import os
import sys

from . import server


def tune_gc():
    """Generation-2 collections of the full day's state took 110-150 ms (stage-2 S1 measurement)
    and the §2 limit is 1 s per request: make gen 2 effectively never run (RSS stayed at 75 MB)."""
    gc.set_threshold(700, 10, 1000000)


def main():
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    svc = server.Service(data_dir)  # replays the journal before anything listens
    tune_gc()
    httpd = server.make_server(svc, "0.0.0.0", port)
    print("dispatch ready on %d" % port, file=sys.stderr, flush=True)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
