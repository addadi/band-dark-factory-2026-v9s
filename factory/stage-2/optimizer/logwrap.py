import json, os, sys, runpy
W = sys.argv[1]; sys.path.insert(0, W); os.chdir(W)
from app.policy import base
orig = base.decide
f = open(os.environ["DLOG"], "w")
def dec(view, event, deadline=None):
    d = orig(view, event, deadline)
    f.write(json.dumps({"event": event, "view": view, "dec": d}, sort_keys=True) + "\n"); f.flush()
    return d
base.decide = dec
sys.argv = ["app.main"]
runpy.run_module("app.main", run_name="__main__")
