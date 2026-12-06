#!/usr/bin/env python
"""consolewalk.py BASE_URL OPS_TOKEN OUTDIR   (kickoff venv python; PLAYWRIGHT_BROWSERS_PATH=/home/guy/.cache/ms-playwright)
Walks every state the console spec names at 390/820/1440 px, saves screenshots, measures blockers, prints a JSON report:
 states: initial (nothing shown) / bad-token error / opened / each filter / refresh keeps token+filter / reload
 measures: horizontal scroll, console errors, keyboard focus visibility, touch targets < 44px, contrast < 4.5, raw machine text,
 testid presence, testid values (decimal ints, load 'a/b', route format ' > '), elements outside the viewport."""
import json, os, re, sys
from playwright.sync_api import sync_playwright

URL, TOKEN, OUT = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3]
os.makedirs(OUT, exist_ok=True)
WIDTHS = [(390, 844), (820, 1180), (1440, 900)]
REP = {"blockers": [], "notes": [], "shots": []}


def blk(w, state, msg):
    REP["blockers"].append(f"[{w}px] {state}: {msg}")


def note(w, state, msg):
    REP["notes"].append(f"[{w}px] {state}: {msg}")


JS_MEASURE = r"""
() => {
  const out = {scroll: document.documentElement.scrollWidth - document.documentElement.clientWidth, small: [], lowc: [], raw: [], outside: []};
  const lum = (c) => { const a = c.map(v => { v/=255; return v<=0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); }); return 0.2126*a[0]+0.7152*a[1]+0.0722*a[2]; };
  const parse = (s) => { const m = s.match(/rgba?\(([^)]+)\)/); if(!m) return null; const p = m[1].split(',').map(x=>parseFloat(x)); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}; };
  const bgOf = (el) => { let e = el; let acc=[]; while (e) { const c = parse(getComputedStyle(e).backgroundColor); if (c && c.a > 0) { acc.push(c); if (c.a >= 1) break; } e = e.parentElement; }
     let base = {r:255,g:255,b:255}; for (let i=acc.length-1;i>=0;i--){ const c=acc[i]; base={r:c.r*c.a+base.r*(1-c.a), g:c.g*c.a+base.g*(1-c.a), b:c.b*c.a+base.b*(1-c.a)}; } return base; };
  const vis = (el) => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el); return r.width>0 && r.height>0 && cs.visibility!=='hidden' && cs.display!=='none' && parseFloat(cs.opacity)>0; };
  for (const el of document.querySelectorAll('button, input, select, a, [role=button], textarea')) {
    if (!vis(el)) continue; const r = el.getBoundingClientRect();
    if (r.width < 44 || r.height < 44) out.small.push((el.getAttribute('data-testid')||el.tagName)+':'+Math.round(r.width)+'x'+Math.round(r.height));
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n, seen = 0;
  while ((n = walker.nextNode())) {
    const t = n.nodeValue.trim(); if (!t) continue; const el = n.parentElement; if (!el || !vis(el)) continue;
    if (['SCRIPT','STYLE','OPTION'].includes(el.tagName)) continue;
    const cs = getComputedStyle(el); const fg = parse(cs.color); if (!fg) continue;
    const bg = bgOf(el); const fa = fg.a; const f = {r:fg.r*fa+bg.r*(1-fa), g:fg.g*fa+bg.g*(1-fa), b:fg.b*fa+bg.b*(1-fa)};
    const L1 = lum([f.r,f.g,f.b]), L2 = lum([bg.r,bg.g,bg.b]); const ratio = (Math.max(L1,L2)+0.05)/(Math.min(L1,L2)+0.05);
    const px = parseFloat(cs.fontSize); const large = px >= 24 || (px >= 18.66 && parseInt(cs.fontWeight) >= 700);
    if (ratio < (large ? 3 : 4.5) && out.lowc.length < 12) out.lowc.push(t.slice(0,30)+' ratio '+ratio.toFixed(2)+' size '+px);
    if (/undefined|\[object|NaN|\bnull\b|^\{.*\}$|Traceback|TypeError/.test(t) && out.raw.length < 8) out.raw.push(t.slice(0,60));
  }
  for (const el of document.querySelectorAll('[data-testid]')) {
    if (!vis(el)) continue; const r = el.getBoundingClientRect();
    if (r.right > innerWidth + 1 || r.left < -1) out.outside.push(el.getAttribute('data-testid')+' left '+Math.round(r.left)+' right '+Math.round(r.right));
    if (out.outside.length > 8) break;
  }
  return out;
}
"""


def tid(page, t):
    return page.locator(f'[data-testid="{t}"]')


def visible(page, t):
    l = tid(page, t)
    return l.count() > 0 and l.first.is_visible()


def text(page, t):
    return tid(page, t).first.inner_text().strip() if tid(page, t).count() else None


def measure(page, w, state):
    m = page.evaluate(JS_MEASURE)
    if m["scroll"] > 0:
        blk(w, state, f"horizontal scroll: document is {m['scroll']}px wider than the viewport")
    if m["small"]:
        blk(w, state, f"touch targets under 44px: {m['small'][:6]}")
    if m["lowc"]:
        blk(w, state, f"text below contrast: {m['lowc'][:4]}")
    if m["raw"]:
        blk(w, state, f"raw machine text: {m['raw']}")
    if m["outside"]:
        blk(w, state, f"content outside the viewport (hidden at this width): {m['outside'][:4]}")
    return m


def shot(page, w, name):
    p = os.path.join(OUT, f"{name}-{w}.png")
    page.screenshot(path=p, full_page=True)
    REP["shots"].append(p)


def focus_walk(page, w, state, n=14):
    seen, bad = 0, []
    page.evaluate("document.activeElement && document.activeElement.blur()")
    for _ in range(n):
        page.keyboard.press("Tab")
        info = page.evaluate("""() => { const e = document.activeElement; if (!e || e === document.body) return null; const cs = getComputedStyle(e);
            return {tag: e.tagName, id: e.getAttribute('data-testid') || e.id || '', outline: cs.outlineStyle + ' ' + cs.outlineWidth, shadow: cs.boxShadow, bg: cs.backgroundColor,
                    fv: e.matches(':focus-visible')}; }""")
        if not info:
            continue
        seen += 1
        has = (info["outline"].split()[0] not in ("none", "hidden") and info["outline"].split()[1] not in ("0px",)) or info["shadow"] != "none"
        if not has:
            bad.append(info["tag"] + ":" + info["id"])
    if seen == 0:
        blk(w, state, "keyboard focus never reaches any control")
    if bad:
        blk(w, state, f"no visible keyboard focus on: {sorted(set(bad))}")


with sync_playwright() as pw:
    br = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"), args=["--no-sandbox"])
    for w, h in WIDTHS:
        ctx = br.new_context(viewport={"width": w, "height": h})
        page = ctx.new_page()
        errs = []
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append("pageerror " + str(e)))
        reqs = []
        page.on("request", lambda r: reqs.append(r.url) if not r.url.startswith(URL) and not r.url.startswith(("data:", "blob:", "about:")) else None)
        # 1 initial
        page.goto(URL + "/console")
        page.wait_for_load_state("networkidle")
        for t in ("console-token", "console-open", "console-refresh"):
            if not tid(page, t).count():
                blk(w, "initial", f"missing data-testid {t}")
        for t in ("summary-at", "summary-accepted", "summary-delivered", "summary-value", "summary-cancelled", "couriers", "orders"):
            if visible(page, t) and (text(page, t) or "").strip():
                blk(w, "initial", f"{t} shows content before console-open succeeds: {text(page, t)[:40]!r}")
        if visible(page, "console-error"):
            blk(w, "initial", "console-error visible before any attempt")
        shot(page, w, "01-initial")
        measure(page, w, "initial")
        focus_walk(page, w, "initial")
        # 2 bad token
        tid(page, "console-token").fill("not-the-ops-token")
        tid(page, "console-open").click()
        page.wait_for_timeout(700)
        if not visible(page, "console-error") or not (text(page, "console-error") or "").strip():
            blk(w, "bad-token", "console-error is not visible with a message after a wrong token")
        for t in ("summary-at", "summary-accepted", "summary-delivered", "summary-value", "summary-cancelled"):
            if visible(page, t) and (text(page, t) or "").strip():
                blk(w, "bad-token", f"{t} shows {text(page, t)!r} after a wrong token")
        if tid(page, "couriers").count() and tid(page, "couriers").first.locator("> *").count():
            blk(w, "bad-token", "courier rows shown after a wrong token")
        if tid(page, "orders").count() and tid(page, "orders").first.locator("> *").count():
            blk(w, "bad-token", "order rows shown after a wrong token")
        shot(page, w, "02-bad-token")
        measure(page, w, "bad-token")
        errs.clear()  # the 401 for a wrong token is logged by the browser itself; judged errors start after it
        # 3 open with ops token
        tid(page, "console-token").fill(TOKEN)
        tid(page, "console-open").click()
        page.wait_for_timeout(1200)
        if visible(page, "console-error"):
            blk(w, "opened", f"console-error still visible with the ops token: {text(page, 'console-error')!r}")
        for t in ("summary-at", "summary-accepted", "summary-delivered", "summary-value", "summary-cancelled"):
            v = text(page, t)
            if v is None or not re.fullmatch(r"-?\d+", v or ""):
                blk(w, "opened", f"{t} is {v!r}, not a plain decimal integer")
        cr = tid(page, "couriers").first.locator("> *")
        n = cr.count()
        if n == 0:
            blk(w, "opened", "no courier rows after open")
        ids = []
        for i in range(n):
            tt = cr.nth(i).get_attribute("data-testid") or ""
            m = re.fullmatch(r"courier-(.+)", tt)
            if not m:
                blk(w, "opened", f"courier row child has data-testid {tt!r}"); continue
            ids.append(m.group(1))
        if ids != sorted(ids):
            blk(w, "opened", "courier rows not in courier_id order")
        multi = 0
        for cid in ids:
            st = text(page, f"courier-{cid}-status")
            ld = text(page, f"courier-{cid}-load")
            rt = text(page, f"courier-{cid}-route")
            if st not in ("idle", "to_pickup", "to_dropoff"):
                blk(w, "opened", f"courier {cid} status {st!r}")
            if not re.fullmatch(r"\d/[1-4]", ld or ""):
                blk(w, "opened", f"courier {cid} load {ld!r} is not like 1/2")
            if st == "idle" and rt:
                blk(w, "opened", f"idle courier {cid} has route {rt!r}")
            if rt:
                parts = rt.split(" > ")
                if not all(re.fullmatch(r"(pickup|second_pickup|dropoff) \S+", p) for p in parts):
                    blk(w, "opened", f"courier {cid} route {rt!r} not 'pickup o4 > dropoff o4'")
                if len(parts) > 2:
                    multi += 1
        if multi == 0:
            note(w, "opened", "no courier with a multi-stop route in this state (demo state should show one)")
        orows = tid(page, "orders").first.locator("> *")
        no = orows.count()
        if no == 0:
            blk(w, "opened", "no order rows after open")
        if no > 50:
            blk(w, "opened", f"{no} order rows (first 50 only)")
        seen_status = set()
        for i in range(no):
            tt = orows.nth(i).get_attribute("data-testid") or ""
            oid = tt[len("order-"):]
            st = text(page, f"order-{oid}-status")
            seen_status.add(st)
            if st not in ("placed", "dispatched", "picked_up", "delivered", "cancelled"):
                blk(w, "opened", f"order {oid} status {st!r}")
            if not tid(page, f"order-{oid}-courier").count():
                blk(w, "opened", f"order {oid} has no courier cell")
        shot(page, w, "03-opened")
        measure(page, w, "opened")
        focus_walk(page, w, "opened", 20)
        # 4 filter
        sel = tid(page, "orders-status")
        opts = [o.get_attribute("value") for o in sel.locator("option").all()]
        if sorted(opts) != sorted(["", "placed", "dispatched", "picked_up", "delivered", "cancelled"]):
            blk(w, "filter", f"orders-status options {opts}")
        for v in ["placed", "dispatched", "picked_up", "delivered", "cancelled", ""]:
            sel.select_option(v)
            page.wait_for_timeout(700)
            rows = tid(page, "orders").first.locator("> *")
            k = rows.count()
            wrong = []
            for i in range(k):
                oid = (rows.nth(i).get_attribute("data-testid") or "")[len("order-"):]
                if v and text(page, f"order-{oid}-status") != v:
                    wrong.append(oid)
            if wrong:
                blk(w, f"filter={v or 'all'}", f"rows with another status: {wrong[:3]}")
            if k == 0 and v:
                note(w, f"filter={v}", "no orders of this status in the state (empty state: is it labelled?)")
                shot(page, w, f"04-filter-{v}-empty")
            elif v:
                shot(page, w, f"04-filter-{v}")
            measure(page, w, f"filter={v or 'all'}")
        # 5 refresh keeps token + filter
        sel.select_option("delivered")
        page.wait_for_timeout(500)
        before = tid(page, "orders").first.locator("> *").count()
        tid(page, "console-refresh").click()
        page.wait_for_timeout(900)
        if sel.input_value() != "delivered":
            blk(w, "refresh", "filter lost on refresh")
        if tid(page, "console-token").input_value() != TOKEN:
            blk(w, "refresh", "token lost on refresh")
        if visible(page, "console-error"):
            blk(w, "refresh", "console-error visible after refresh with a valid token")
        after = tid(page, "orders").first.locator("> *").count()
        if after != before:
            note(w, "refresh", f"order rows changed {before} -> {after} (state may have changed)")
        shot(page, w, "05-after-refresh")
        # 6 reload page: shows nothing until opened again
        page.reload()
        page.wait_for_load_state("networkidle")
        shot(page, w, "06-after-reload")
        # 7 keyboard: operate with keyboard only
        tid(page, "console-token").focus()
        page.keyboard.press("Control+A")
        page.keyboard.type(TOKEN)
        page.keyboard.press("Enter")
        page.wait_for_timeout(1000)
        if not text(page, "summary-at"):
            note(w, "keyboard", "Enter in the token field does not open the console (the button still does)")
        if errs:
            blk(w, "all", f"browser console errors: {sorted(set(errs))[:3]} (note: 401 for the wrong token is expected network noise)")
        if reqs:
            blk(w, "all", f"requests to other hosts: {sorted(set(reqs))[:3]}")
        ctx.close()
    br.close()
print(json.dumps(REP, indent=1))
sys.exit(1 if REP["blockers"] else 0)
