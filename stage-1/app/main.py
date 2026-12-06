"""Entry point: python -m app.main (from the stage folder)."""
import os
import sys

from . import server


def main():
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    svc = server.Service(data_dir)  # replays the journal before anything listens
    httpd = server.make_server(svc, "0.0.0.0", port)
    print("dispatch ready on %d" % port, file=sys.stderr, flush=True)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
