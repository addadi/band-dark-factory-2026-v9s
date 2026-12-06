import sys, os, time, importlib, traceback, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib
from lib import Skip

def main():
    base = sys.argv[1]
    ids = sys.argv[2:]
    lib.set_base(base)
    here = os.path.dirname(os.path.abspath(__file__))
    for f in sorted(glob.glob(os.path.join(here, "t_*.py"))):
        importlib.import_module(os.path.basename(f)[:-3])
    run = passed = failed = skipped = 0
    covered = set(); fails = []
    for cid, clause, fn in lib.REGISTRY:
        if ids and not any(cid == i or cid.startswith(i) for i in ids):
            skipped += 1
            continue
        run += 1
        before = len(lib.LAT_FAIL); vb = len(lib.VIOL)
        try:
            fn()
            if len(lib.LAT_FAIL) > before:
                raise lib.Fail("response over time limit: %s" % (lib.LAT_FAIL[before:],))
            if len(lib.VIOL) > vb:
                raise lib.Fail("invariant violated on a response: %s" % (lib.VIOL[vb:vb + 3],))
            passed += 1; covered.add(cid.split(".")[0])
            print("PASS %s" % cid)
        except Skip as e:
            run -= 1; skipped += 1
            print("SKIP %s (%s)" % (cid, e))
        except Exception as e:
            failed += 1
            tb = traceback.extract_tb(sys.exc_info()[2])[-1]
            print("FAIL %s [%s]\n     %s: %s (at %s:%d)" % (cid, clause, type(e).__name__, e, os.path.basename(tb.filename), tb.lineno))
            fails.append(cid)
    print("run=%d passed=%d failed=%d skipped=%d max_latency=%.3fs" % (run, passed, failed, skipped, lib.MAX_LAT[0]))
    print("covered requirement ids (with a passing test): " + " ".join(sorted(covered)))
    if fails: print("failed ids: " + " ".join(fails))
    sys.exit(1 if failed else 0)
main()
