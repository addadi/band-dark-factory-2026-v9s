#!/usr/bin/env python3.12
"""plant.py REV FAULTS.json  -> for each fault: copy committed stage-1 at REV (git archive) to scratch,
apply (file, old, new) replace, start natively on a 195xx port, run committed probes (+ Tester suite if given), report.
faults json: [{"id","desc","file","old","new"}]  Prints one line per fault: DETECTED/SURVIVED/INVALID (+first failing)."""
import json, os, subprocess, sys, time, shutil, socket, urllib.request

REPO = "/var/tmp/band-v9s/result"
PROBES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "probes.py")
PORT0 = int(os.environ.get("PLANT_PORT0", "19510"))
STAGE = os.environ.get("STAGE", "stage-1")
PROBE = os.environ.get("PROBE_FILE", PROBES)


def free(p):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", p)); return True
    except OSError:
        return False
    finally:
        s.close()


def run(rev, faults, extra_cmd=None):
    base = os.environ.get("PLANT_BASE") or f"/var/tmp/sx-auditor/plant-{rev[:8]}"
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    out = []
    for i, f in enumerate(faults):
        d = os.path.join(base, f["id"])
        os.makedirs(d)
        subprocess.run(f"git -C {REPO} archive {rev} {STAGE} | tar -x -C {d}", shell=True, check=True)
        root = os.path.join(d, STAGE)
        p = os.path.join(root, f["file"])
        src = open(p).read()
        if f["old"] not in src:
            out.append((f["id"], "INVALID", "pattern not found")); continue
        open(p, "w").write(src.replace(f["old"], f["new"], 1))
        port = PORT0 + i
        assert free(port), port
        env = dict(os.environ, PORT=str(port), DATA_DIR=os.path.join(d, "data"))
        srv = subprocess.Popen(["/usr/bin/python3.12", "-m", "app.main"], cwd=root, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            ok = False
            for _ in range(60):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1); ok = True; break
                except Exception:
                    time.sleep(0.2)
            if not ok:
                out.append((f["id"], "INVALID", "does not start")); continue
            r = subprocess.run(["/usr/bin/python3.12", "-I", PROBE, "main", f"http://127.0.0.1:{port}"],
                               capture_output=True, text=True, timeout=300)
            if r.returncode == 0 and os.environ.get("MODEL"):
                for sd in (2, 3):
                    r = subprocess.run(["/usr/bin/python3.12", "-I", os.environ["MODEL"], f"http://127.0.0.1:{port}", str(sd), "14", "300"],
                                       capture_output=True, text=True, timeout=300)
                    r = type("R", (), {"returncode": r.returncode, "stdout": "FAIL " + (r.stdout.split("VIOLATION", 1)[1].splitlines()[0] if "VIOLATION" in r.stdout else r.stdout[-200:])})() if r.returncode else r
                    if r.returncode: break
            first = next((l for l in r.stdout.splitlines() if l.startswith(("FAIL", "CRASH"))), "")
            if r.returncode != 0:
                out.append((f["id"], "DETECTED(auditor-probes)", first[:140])); continue
            if f.get("restart"):
                subprocess.run(["/usr/bin/python3.12", "-I", PROBES, "snap", f"http://127.0.0.1:{port}", d + "/snap.json"], capture_output=True)
                srv.kill(); srv.wait()
                srv = subprocess.Popen(["/usr/bin/python3.12", "-m", "app.main"], cwd=root, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(60):
                    try:
                        urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1); break
                    except Exception:
                        time.sleep(0.2)
                r = subprocess.run(["/usr/bin/python3.12", "-I", PROBES, "cmp", f"http://127.0.0.1:{port}", d + "/snap.json"],
                                   capture_output=True, text=True, timeout=300)
                if r.returncode != 0:
                    first = next((l for l in r.stdout.splitlines() if l.startswith(("FAIL", "CRASH"))), "")
                    out.append((f["id"], "DETECTED(auditor-restart)", first[:140])); continue
            if extra_cmd:
                r2 = subprocess.run(extra_cmd.format(root=root, port=port), shell=True, capture_output=True, text=True, timeout=600)
                if r2.returncode != 0:
                    out.append((f["id"], "DETECTED(tester-suite)", (r2.stdout + r2.stderr).strip().splitlines()[-1][:140])); continue
            out.append((f["id"], "SURVIVED", f["desc"]))
        finally:
            srv.terminate()
            try: srv.wait(5)
            except Exception: srv.kill()
    for o in out:
        print(*o, sep=" | ")
    return out


if __name__ == "__main__":
    run(sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3] if len(sys.argv) > 3 else None)
