"""Stage-4 yardstick runner: python yard.py <stage-1 dir> <policy> <set: tune|held|sealed> [out.jsonl]
Runs every size x seed of the set in the lab (5 workers), prints per-scenario value and
score = max(0, (V - V_base) / (V_all_on_time - V_base)) (R1-6) (spec §9/§12: base = 0, all on time = 1).
Base rows are cached in /var/tmp/sx-optimizer/base-<set>.jsonl."""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab4 as lab  # noqa: E402

SIZES = {"small": (200, 10, 20), "light": (1000, 150, 100), "typical": (3000, 120, 120),
         "tight": (5000, 80, 150), "largest": (5000, 200, 300)}
SEEDS = {"tune": [1, 2], "held": [11, 12, 13], "sealed": [21, 22]}


def one(args):
    stage_dir, name, size, seed = args
    pol, base = lab.load_policy(stage_dir, name)
    st = lab.play(lab.load_day(seed, *SIZES[size]), pol, base)
    st.update(policy=name, size=size, seed=seed)
    return st


def run(stage_dir, name, which):
    jobs = [(stage_dir, name, s, sd) for s in SIZES for sd in SEEDS[which]]
    with ProcessPoolExecutor(int(os.environ.get("YARD_WORKERS", "5"))) as ex:
        return list(ex.map(one, jobs))


if __name__ == "__main__":
    stage_dir, name, which = sys.argv[1:4]
    bpath = f"/var/tmp/sx-optimizer/s4-base-{which}.jsonl"
    if os.path.exists(bpath):
        brows = [json.loads(l) for l in open(bpath)]
    else:
        brows = run(stage_dir, "base", which)
        with open(bpath, "w") as f:
            f.writelines(json.dumps(r) + "\n" for r in brows)
    rows = brows if name == "base" else run(stage_dir, name, which)
    b = {(r["size"], r["seed"]): r for r in brows}
    scores, per = [], {}
    print(f"{'size':8} {'seed':>4} {'value':>10} {'base':>10} {'all':>10} {'score':>7} {'refused':>7} {'late':>5} {'max_ms':>7} ovr")
    for r in rows:
        br = b[(r["size"], r["seed"])]
        room = r["all_prices"] - br["value"]
        sc = max(0.0, (r["value"] - br["value"]) / room) if room > 0 else None  # R1-6
        if sc is not None:
            scores.append(sc); per.setdefault(r["size"], []).append(sc)
        print(f"{r['size']:8} {r['seed']:>4} {r['value']:>10} {br['value']:>10} {r['all_prices']:>10} "
              f"{(sc if sc is not None else float('nan')):>7.4f} {r['refused']:>7} {r['late']:>5} {r['max_ms']:>7.1f} {r['overruns']}")
    print("per size mean:", {k: round(sum(v) / len(v), 4) for k, v in per.items()})
    print(f"SET {which} policy {name}: mean score {sum(scores)/len(scores):.4f} min {min(scores):.4f} n={len(scores)}")
    if len(sys.argv) > 4:
        with open(sys.argv[4], "a") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)
