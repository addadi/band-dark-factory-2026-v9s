"""Decision boundary: the one selector switch (Optimizer-owned).

POLICY names the module in this package that decides; `base` is the stage-2 starting
policy. The env var DISPATCH_POLICY overrides it for tests only.
Every policy module exposes decide(view, event, deadline) -> decision and may
raise Overrun when it cannot finish before `deadline` (time.monotonic() value).
"""
import importlib
import os
import re


POLICY = "base"


class Overrun(Exception):
    """A policy could not decide inside its share of the answer-time budget."""


def current():
    name = os.environ.get("DISPATCH_POLICY") or POLICY
    if not re.fullmatch(r"base|opt[a-z0-9_]*", name):
        name = "base"
    return name


def get(name=None):
    return importlib.import_module(__name__ + "." + (name or current()))
