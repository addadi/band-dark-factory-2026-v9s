"""Traffic: seconds per block over the day (Builder B), stage 3. All integers.

A table is a list of {"from": t, "seconds_per_block": s}, `from` rising, the first 0; rate(t) is the
`seconds_per_block` of the last entry with `from <= t`. A whole trip takes the rate at its start.
"""
from bisect import bisect_right

MIN_RATE, MAX_RATE = 5, 120


def default_table():
    return [{"from": 0, "seconds_per_block": 20}]


def rate(table, t):
    froms = [e["from"] for e in table]
    i = bisect_right(froms, t) - 1
    return table[i if i >= 0 else 0]["seconds_per_block"]


def blocks(a, b):
    return abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])


def travel(a, b, t, table):
    """Seconds to go from a to b leaving at t."""
    if len(table) == 1:
        return table[0]["seconds_per_block"] * blocks(a, b)
    return rate(table, t) * blocks(a, b)
