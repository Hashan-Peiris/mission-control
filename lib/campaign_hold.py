"""Held ladders on a campaign page: the evidence of each held run and a step-by-step decision (count it, keep it held,
drop it), sent to the campaign as `bin/ed review-hold` (or `exclude-hold`) through your existing SSH connection.

Hashan Peiris, 2026-12-04: "enable me to do this same process from the mctl itself ... The step by step should prevail
... helpful text should explain (neatly tucked away so that I can click to read more ...) what I am doing at each step"
and "I need more details from that specific trajectory ... some kind of a panel with all the MD details needed".

The page only shows what the campaign's controller published (status.json hold_review and status/hold_panels/*.json,
read with the campaign's own tools/dashboard.py --json). A decision is recorded by the campaign's own command, which
rechecks the evidence. The controller applies a recorded count, keep or withdrawal on a later cycle. A confirmed
exclusion takes effect in the campaign command.
"""
import base64
import hashlib
import json
import math
import os
import re
import shlex

OWNER = os.environ.get("MC_OWNER_NAME") or "Hashan Peiris"
OWNER_RX = re.compile(r"^[A-Za-z][A-Za-z .'\-]{1,60}$")
DECISIONS = ("admit", "keep", "revoke", "exclude", "check")
LABEL = {"admit": "Count it", "keep": "Keep it held", "exclude": "Drop it", "revoke": "Withdraw the admission"}


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _cls(c):
    return {
        "NEGATIVE": "no lasting damage",
        "POSITIVE": "lasting damage",
        "NO_PAIR_IN_WINDOW": "no stable defect pair",
        "STABLE_FIXED_SITE_PAIR_PRESENT": "stable fixed-site pair present",
        "STABLE_MOBILE_PAIR_PRESENT": "stable mobile pair present",
        "UNRESOLVED_MOBILE_OR_TRANSIENT": "mobile or transient defect, unresolved",
        "UNRESOLVED": "unresolved",
    }.get(c, c or "–")


def _dir(v):
    try:
        return "[" + ", ".join("%.3f" % float(x) for x in v) + "]"
    except (TypeError, ValueError):
        return str(v or "?")


def _f(v, d=3):
    return ("%.*f" % (d, v)) if isinstance(v, (int, float)) and math.isfinite(v) else "–"


# ------------------------------------------------------------------ a small chart with axis titles, bands and lines
def chart(series, *, W=520, H=230, xlab="", ylab="", ylog=False, hlines=(), band=None, xmin=None, xmax=None, ymin=None,
          ymax=None, marks=(), label="", spans=(), vlines=(), callouts=(), notes=(), hl_left=False):
    """series: [{"name", "color", "pts": [(x, y)], "dots": bool}]; hlines: [(y, text, cls)]; band: (lo, hi, text);
    marks: [(x, y, text)]; spans: [(x0, x1, text)] shaded x intervals; vlines: [(x, text)] vertical guides;
    callouts: [{"x", "y", "text", "color", "pos"}] a dot on a value with its number beside it; notes: [(text, cls)]
    stacked at the top right (Hashan Peiris, 2026-12-04 16:09: show the actual values where a curve crosses)."""
    pts = [(x, y) for s in series for x, y in s["pts"] if isinstance(y, (int, float)) and (y > 0 or not ylog)]
    if len(pts) < 2:
        return '<p class="small mut">Not enough points to draw.</p>'
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts] + [h[0] for h in hlines] + (list(band[:2]) if band else [])
    x0 = min(xs) if xmin is None else xmin
    x1 = max(xs) if xmax is None else xmax
    x1 = x1 if x1 > x0 else x0 + 1
    L, R, T, B = 52, 14, 10, 36
    if ylog:
        lo, hi = min(y for y in ys if y > 0), max(ys)
        y0, y1 = 10 ** math.floor(math.log10(lo)), 10 ** math.ceil(math.log10(hi))
        if y1 == y0:
            y1 *= 10
        yt = [10 ** e for e in range(int(round(math.log10(y0))), int(round(math.log10(y1))) + 1)]
        Y = lambda v: T + (math.log10(y1) - math.log10(max(v, y0))) / (math.log10(y1) - math.log10(y0)) * (H - T - B)  # noqa: E731
    else:
        lo, hi = (min(ys) if ymin is None else ymin), (max(ys) if ymax is None else ymax)
        pad = (hi - lo) * 0.06 or 0.1
        y0, y1 = lo - (pad if ymin is None else 0), hi + (pad if ymax is None else 0)
        step = _step(y1 - y0, 5)
        yt = [round(math.ceil(y0 / step) * step + i * step, 10) for i in range(0, 12)]
        yt = [t for t in yt if y0 <= t <= y1]
        Y = lambda v: T + (y1 - v) / (y1 - y0) * (H - T - B)  # noqa: E731
    X = lambda v: L + (v - x0) / (x1 - x0) * (W - L - R)  # noqa: E731
    o = ['<svg class="ch hpch" viewBox="0 0 %d %d" role="img" aria-label="%s" preserveAspectRatio="xMidYMid meet">' % (W, H, _esc(label or ylab))]
    clip = "hc" + hashlib.sha1(("%s|%d|%d" % (label, W, H)).encode()).hexdigest()[:8]
    o.append('<clipPath id="%s"><rect x="%d" y="%d" width="%d" height="%d"/></clipPath>' % (clip, L, T, W - L - R, H - T - B))
    for t in yt:
        o.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="gl"/><text x="%d" y="%.1f" class="tk" text-anchor="end">%s</text>' % (
            L, W - R, Y(t), Y(t), L - 5, Y(t) + 4, ("%g" % t)))
    xstep = _step(x1 - x0, 5)
    t = math.ceil(x0 / xstep) * xstep
    while t <= x1 + 1e-9:
        o.append('<text x="%.1f" y="%d" class="tk" text-anchor="middle">%g</text>' % (X(t), H - B + 15, round(t, 6)))
        t += xstep
    o.append('<text x="%d" y="%d" class="al" text-anchor="end">%s</text>' % (W - R, H - 3, _esc(xlab)))
    o.append('<text class="yaxis" transform="translate(12 %.1f) rotate(-90)" text-anchor="middle">%s</text>' % ((H - B + T) / 2.0, _esc(ylab)))
    g = ['<g clip-path="url(#%s)">' % clip]
    if band:
        g.append('<rect x="%d" y="%.1f" width="%d" height="%.1f" class="tzone"><title>%s</title></rect>' % (
            L, Y(band[1]), W - L - R, max(1, Y(band[0]) - Y(band[1])), _esc(band[2])))
    for a, b, text in spans:
        xa, xb = max(L, X(a)), min(W - R, X(b))
        if xb >= xa:
            g.append('<rect x="%.1f" y="%d" width="%.1f" height="%d" class="xspan"><title>%s</title></rect>' % (
                xa, T, max(1.5, xb - xa), H - T - B, _esc(text)))
    for x, text in vlines:
        if x0 <= x <= x1:
            g.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" class="vl"/>' % (X(x), X(x), T, H - B))
    for y, text, cls in hlines:
        g.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="%s"/>' % (L, W - R, Y(y), Y(y), cls or "tgt"))
    for s in series:
        p = [(x, y) for x, y in s["pts"] if isinstance(y, (int, float)) and (y > 0 or not ylog)]
        if not p:
            continue
        d = " ".join("%s%.1f,%.1f" % ("M" if i == 0 else "L", X(x), Y(y)) for i, (x, y) in enumerate(p))
        g.append('<path d="%s" class="ln" style="stroke:%s%s"/>' % (d, s["color"], ";stroke-dasharray:5 4" if s.get("dash") else ""))
        if s.get("dots"):
            g.extend('<circle cx="%.1f" cy="%.1f" r="2.4" style="fill:%s"/>' % (X(x), Y(y), s["color"]) for x, y in p)
        hot_r = 3.6 if len(s.get("hot") or []) < 60 else 2.2
        for x, y in s.get("hot") or []:
            g.append('<circle cx="%.1f" cy="%.1f" r="%.1f" class="hot%s"/>' % (X(x), Y(y), hot_r, " sm" if hot_r < 3 else ""))
    g.append("</g>")
    o.extend(g)
    for y, text, cls in hlines:
        if text:
            o.append('<text x="%d" y="%.1f" class="hl-t" text-anchor="%s">%s</text>' % (
                L + 4 if hl_left else W - R - 3, Y(y) - 4, "start" if hl_left else "end", _esc(text)))
    for x, y, text in marks:
        if x0 <= x <= x1:
            o.append('<text x="%.1f" y="%.1f" class="mk-t" text-anchor="%s">%s</text>' % (
                X(x) + 6, Y(y) + 14, "start" if X(x) < W * 0.62 else "end", _esc(text)))
    for x, text in vlines:
        if x0 <= x <= x1 and text:
            right = X(x) < W * 0.66
            o.append('<text x="%.1f" y="%d" class="vl-t" text-anchor="%s">%s</text>' % (
                X(x) + (4 if right else -4), T + (H - T - B) // 2, "start" if right else "end", _esc(text)))
    for c in callouts:
        x, y = c.get("x"), c.get("y")
        if not (isinstance(x, (int, float)) and isinstance(y, (int, float)) and x0 <= x <= x1) or (ylog and y <= 0):
            continue
        cx, cy = X(x), min(max(Y(y), T), H - B)
        o.append('<circle cx="%.1f" cy="%.1f" r="4" class="co" style="fill:%s"/>' % (cx, cy, c.get("color") or "var(--amb)"))
        if c.get("text"):
            right = cx < W * 0.6
            below = c.get("pos") == "below" or (c.get("pos") != "above" and cy < T + 22)
            o.append('<text x="%.1f" y="%.1f" class="co-t" text-anchor="%s">%s</text>' % (
                cx + (8 if right else -8), cy + (16 if below else -8), "start" if right else "end", _esc(c["text"])))
    for i, (text, cls) in enumerate(notes):
        o.append('<text x="%d" y="%d" class="nt %s" text-anchor="end">%s</text>' % (W - R - 6, T + 14 + 14 * i, cls or "", _esc(text)))
    leg = [s for s in series if s.get("name")]
    for i, s in enumerate(leg):
        o.append('<text x="%d" y="%d" class="sl2" style="fill:%s">%s</text>' % (L + 8 + 92 * i, T + 13, s["color"], _esc(s["name"])))
    o.append("</svg>")
    return "".join(o)


def _below(pts, thr):
    """Where a sampled curve lies below thr: [(x_start, x_end)] with linearly interpolated crossings, the lowest point,
    and the total time below."""
    pts = sorted(p for p in pts if isinstance(p[1], (int, float)))
    out, start = [], None
    for i, (x, y) in enumerate(pts):
        below = y < thr
        if below and start is None:
            if i == 0:
                start = x
            else:
                xp, yp = pts[i - 1]
                start = xp + (thr - yp) * (x - xp) / (y - yp) if y != yp else x
        elif not below and start is not None:
            xp, yp = pts[i - 1]
            out.append((start, xp + (thr - yp) * (x - xp) / (y - yp) if y != yp else x))
            start = None
    if start is not None:
        out.append((start, pts[-1][0]))
    low = min(pts, key=lambda p: p[1]) if pts else None
    return {"intervals": out, "min": low, "time_below": sum(b - a for a, b in out)}


def _step(span, n):
    raw = span / float(n) if span > 0 else 1
    mag = 10 ** math.floor(math.log10(raw))
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)


# ------------------------------------------------------------------ the evidence of one held run
def help_(summary, body):
    return '<details class="hx"><summary>%s</summary><div class="hxb">%s</div></details>' % (_esc(summary), body)


def _judgment(value):
    return "passed" if value is True else "failed" if value is False else "unavailable"


def _checks_html(checks, label):
    late = checks.get("late_temperatures") or checks.get("late_temperatures_10ps") or {}
    horizon = checks.get("late_temperature_horizon_ps") or (10 if checks.get("late_temperatures_10ps") else None)
    items = [
        ("Native run complete", _judgment(checks.get("native_complete")), ""),
        ("Energy conservation", _judgment(checks.get("energy_conserved")),
         "maximum sampled energy-balance residual %s eV" % _f(checks.get("sampled_max_energy_drift_eV"), 4)),
        ("Periodic-image check", _judgment(checks.get("periodic_image_check_pass")),
         "maximum atom excursion %s Å, defect extent %s Å" % (
             _f(checks.get("max_recoil_travel_A"), 2), _f(checks.get("max_defect_extent_A"), 2))),
        ("Largest shell atom kinetic energy", "%s eV" % _f(checks.get("shell_max_atom_KE_eV"), 3), ""),
        ("Late temperature averages" + (" near %g ps" % horizon if horizon is not None else ""),
         "core %s K, shell %s K" % (_f(late.get("core_mean_K"), 1), _f(late.get("shell_mean_K"), 1)),
         "32–48 K window. Check %s." % _judgment(checks.get("late_temperature_pass"))),
    ]
    return '<div><h4>%s</h4><table class="ht">%s</table></div>' % (_esc(label), "".join(
        '<tr><td>%s</td><td><b>%s</b></td><td class="mut small">%s</td></tr>' % tuple(map(_esc, item)) for item in items))


def evidence_html(p, h):
    if not p:
        return '<p class="small mut">The controller has yet to publish the evidence panel.</p>'
    if p.get("error"):
        return '<p class="small warn-t">Evidence panel unavailable. %s</p>' % _esc(p["error"])
    pka = p.get("pka") or {}
    o = ['<p class="small mut">Trial %s. %s atom %s received a %s eV kick along %s in a %s-atom cell. '
         'Files <span class="mono">%s</span></p>' % (_esc(p.get("trial")), _esc(pka.get("species") or p.get("species")),
                                                     _esc(pka.get("id")), _esc(p.get("energy_eV")), _esc(_dir(pka.get("direction"))),
                                                     _esc(pka.get("n_atoms")), _esc(" · ".join(p.get("run_dirs") or [])))]
    cr = p.get("crossing") or {}
    col = p.get("collision") or {}
    lad = p.get("ladder") or {}
    rev = col.get("review_A")
    pair = lad.get("pair")
    guides = [(rev, "%s review distance (%s Å)" % (pair, _f(rev, 2)), "rev")] if pair and rev is not None else []
    o.append('<div class="hpgrid">')
    if col.get("points"):
        pts = [(q["t_fs"], q["d"]) for q in col["points"]]
        hot = [(q["t_fs"], q["d"]) for q in col["points"] if q.get("flagged") is True]
        first = cr.get("first_time_ps")
        low = min(col["points"], key=lambda q: q["d"])
        info = _below(pts, rev) if isinstance(rev, (int, float)) else {"intervals": [], "min": None, "time_below": 0}
        calls, spans = [], []
        if isinstance(rev, (int, float)):
            gap = rev - low["d"]
            calls.append({"x": low["t_fs"], "y": low["d"], "text": "%s Å" % _f(low["d"], 5)})  # details in the table
            spans = [(a, b, "below %s Å from %.2f to %.2f fs" % (_f(rev, 2), a, b)) for a, b in info["intervals"]]
        else:
            calls.append({"x": low["t_fs"], "y": low["d"], "text": "closest %s Å at %s fs" % (_f(low["d"], 5), _f(low["t_fs"], 2))})
        o.append('<figure class="hpf"><figcaption>Closest logged pair during the contact window</figcaption>%s%s%s%s</figure>' % (
            chart([{"color": "var(--teal)", "pts": pts, "hot": hot}], xlab="time after the kick (fs)",
                  ylab="closest logged pair (Å)", hlines=guides, label="Closest logged pair in the contact window",
                  callouts=calls, spans=spans),
            _crossing_table(cr, low, rev, pair, info),
            _crossing_zoom(col["points"], rev, guides, info, low),
            help_("How to read this chart", '<p>%s</p><p>First flagged step %s at %s fs. The crossing was bracketed within '
                  '%s fs. The range log recorded %s flagged steps across %s episodes. '
                  'The closest logged distance on a flagged step was %s Å%s.</p>' % (
                      _esc(col.get("note") or "Closest-distance observations from the restricted observer."),
                      _esc(cr.get("first_step") or "–"), _f(first * 1000 if first is not None else None, 2),
                      _f(cr.get("bracketed_fs"), 3), _esc(cr.get("flagged_steps")), _esc(cr.get("episodes")), _f(cr.get("closest_A"), 5),
                      (" for " + _esc(cr["closest_logged_pair"])) if cr.get("closest_logged_pair") else ""))))
    if col.get("error"):
        o.append('<p class="small warn-t">Some contact observations are unavailable. %s</p>' % _esc(col["error"]))
    wr = p.get("closest_whole_run") or []
    held_end = _held_end(p)
    cool = [(held_end, "cool-down from %g ps" % held_end)] if held_end and p.get("readout_20ps") else []
    if wr:
        wlow = min(wr, key=lambda q: q["d"])
        wcalls = [{"x": wlow["t_ps"], "y": wlow["d"], "text": "lowest %s Å at %s ps" % (_f(wlow["d"], 4), _f(wlow["t_ps"], 3)),
                   "color": "var(--blu)"}]
        o.append('<figure class="hpf"><figcaption>Closest logged pair over the recorded run</figcaption>%s%s</figure>' % (
            chart([{"color": "var(--blu)", "pts": [(q["t_ps"], q["d"]) for q in wr]}], xlab="time (ps)", ylab="closest logged pair (Å)",
                  label="Closest logged pair over the recorded run", hlines=guides, callouts=wcalls, vlines=cool),
            help_("How to read this chart", "<p>%s</p>" % _esc(p.get("closest_whole_run_note") or "Minimum logged distance per time bin."))))
    th = p.get("thermal") or {}
    tp = th.get("points") or []
    if tp:
        early = [(q["t_ps"] * 1000, q["pka_eV"]) for q in tp if q["t_ps"] <= 0.3 and isinstance(q.get("pka_eV"), (int, float))]
        kcalls = []
        if early:
            kcalls.append({"x": early[0][0], "y": early[0][1], "text": "%s eV at the kick" % _f(early[0][1], 1), "color": "var(--rose)",
                           "pos": "below"})
            one = next(((x, y) for x, y in early if y < 1.0), None)
            if one:
                kcalls.append({"x": one[0], "y": one[1], "text": "below 1 eV at %s fs" % _f(one[0], 0), "color": "var(--rose)"})
        o.append('<figure class="hpf"><figcaption>Recoil atom kinetic energy during the first 300 fs</figcaption>%s</figure>' %
                 chart([{"color": "var(--rose)", "pts": early, "dots": True}], ylog=True, xlab="time after the kick (fs)",
                       ylab="recoil atom energy (eV)", label="Recoil atom kinetic energy", callouts=kcalls))
        lo, hi = th.get("window_K") or [32, 48]
        tcalls, tnotes = _late_marks(p, lo, hi)
        temp_series = [{"name": "core", "color": "var(--amb)", "pts": [(q["t_ps"], q["core_K"]) for q in tp]},
                       {"name": "shell", "color": "var(--teal)", "pts": [(q["t_ps"], q["shell_K"]) for q in tp]}]
        late = [{"name": s["name"], "color": s["color"], "pts": [(x, y) for x, y in s["pts"] if x >= 2.0]} for s in temp_series]
        late_y = [y for s in late for _, y in s["pts"] if isinstance(y, (int, float))]
        zoom_t = ""
        if late_y:
            zoom_t = chart(late, xlab="time (ps)", ylab="temperature (K)", band=(lo, hi, "Acceptance window for late averages"),
                           ymin=min(lo - 4, min(late_y) - 2), ymax=max(hi + 6, max(late_y) + 2), label="Core and shell temperatures after 2 ps",
                           callouts=tcalls, vlines=cool)
        o.append('<figure class="hpf"><figcaption>Core and shell temperatures</figcaption>%s%s%s</figure>' % (
            chart(temp_series, xlab="time (ps)", ylab="temperature (K)", band=(lo, hi, "Acceptance window for late averages"),
                  ymin=0, label="Core and shell temperatures", notes=tnotes, vlines=cool),
            ('<div class="small mut zt">After 2 ps, with the late averages marked:</div>' + zoom_t) if zoom_t else "",
            help_("How to read this chart", "<p>%s</p>" % _esc(th.get("note") or "The rule uses the recorded late averages."))))
    if th.get("error"):
        o.append('<p class="small warn-t">Some kinetic energy or temperature observations are unavailable. %s</p>' % _esc(th["error"]))
    o.append("</div>")

    ref = p.get("zbl_reference") or {}
    zbl = {r["energy_eV"]: r for r in ref.get("points") or []}
    rows = []
    for r in lad.get("rungs") or []:
        distance = _f(r.get("pair_closest_A"), 5)
        if r.get("pair_minimum") == "upper_bound":
            distance = "≤ " + distance
            if r.get("pair_full_coverage") and r.get("pair_observed_lower_A") is not None:
                distance = "%s–%s" % (_f(r["pair_observed_lower_A"], 5), _f(r["pair_closest_A"], 5))
        theory = zbl.get(r["energy_eV"]) or {}
        rows.append('<tr%s><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td title="%s">%s</td></tr>' % (
            ' class="hl"' if r.get("trial") == p.get("trial") else "", _esc(r["energy_eV"]), _esc(r.get("kind") or "–"),
            _esc(_cls(r.get("classification"))) + (" (held)" if not r.get("clean") else ""), _f(r.get("end_ps"), 3),
            _esc(distance), _esc("Lab PKA energy %s eV, relative energy %s eV" % (
                _f(theory.get("pka_lab_eV"), 4), _f(theory.get("relative_eV"), 4))), _f(theory.get("zbl_head_on_A"), 5)))
    o.append('<div class="hpgrid"><div><h4>This direction’s ladder</h4><table class="ht"><tr><th>kick (eV)</th><th>run</th><th>result</th>'
             '<th>end (ps)</th><th>logged %s (Å)</th><th>ZBL head-on (Å)</th></tr>%s</table>%s</div>' % (
                 _esc(pair or "pair"), "".join(rows),
                 help_("How to compare rungs", "<p>%s</p><p>%s</p>" % (
                     _esc(lad.get("note") or "The observer records the closest pair in the cell at each step."),
                     _esc(ref.get("note") or ref.get("error") or "ZBL reference unavailable.")))))
    ro = p.get("readout_20ps") or {}
    readings = [(r, "held run") for r in p.get("readouts") or []]
    readings += [(r, "cool-down") for r in ro.get("readouts") or [] if r.get("readout_ps", 0) >= 10]
    rrows = "".join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
        label, _f(r.get("readout_ps"), 0), _f(r.get("endpoint_ps"), 5), _esc(_cls(r.get("classification"))),
        _f(r.get("stable_pairs_lower_bound"), 0), _f(r.get("stable_mobile_pair_count"), 0), _f(r.get("frames"), 0))
        for r, label in readings)
    o.append('<div><h4>Defect readouts</h4><table class="ht"><tr><th>run</th><th>target (ps)</th><th>actual (ps)</th><th>result</th>'
             '<th>fixed-site lower bound</th><th>mobile count</th><th>frames</th></tr>%s</table></div></div>' %
             (rrows or '<tr><td colspan="7" class="mut">No readouts recorded.</td></tr>'))
    o.append('<div class="hpgrid">%s%s</div>' % (
        _checks_html(p.get("checks") or {}, "Held-run checks"), _checks_html(ro, "Cool-down checks") if ro else ""))

    sn = p.get("snapshot") or {}
    if not sn:
        o.append(_model_card_html(p))
        return "".join(o)
    verdict = {"ROUNDING_ONLY": "rounding only", "REAL_MISMATCH": "real mismatch", "NOT_APPLICABLE": "not applicable"}.get(
        sn.get("verdict"), sn.get("verdict") or "unavailable")
    snapshot_reasons = ", ".join(sn.get("reasons_after_rounding_rule") or [])
    o.append('<div class="hpgrid"><div><h4>Snapshot clock re-check</h4><p class="small"><b>%s</b>. %s</p>%s</div>' % (
        _esc(verdict), _esc(snapshot_reasons), help_("How the snapshot is checked",
                                                   "<p>Compare the snapshot’s MD step and time with the native range log.</p>")))
    o.append(_model_card_html(p) + "</div>")
    return "".join(o)


def _model_card_html(p):
    mc = p.get("model_card") or {}
    basis = mc.get("pair_basis") or {}
    distances = mc.get("review_distances_A") or {}
    limits = "".join("<li>%s</li>" % _esc(x) for x in mc.get("known_limitations") or [])
    return ('<div><h4>Model card and frozen rule</h4><p class="small">%s</p><p class="small">%s</p>'
            '<ul class="small">%s</ul></div>' % (
                _esc(", ".join("%s %s Å (%s)" % (sp, _f(d, 3), basis.get(sp) or "basis unavailable")
                               for sp, d in distances.items())),
                _esc(mc.get("frozen_rule") or ""), limits))


def _held_end(p):
    """End of the held (or explored) run itself, before any separate cool-down."""
    ch = p.get("checks") or {}
    h = ch.get("late_temperature_horizon_ps")
    if isinstance(h, (int, float)):
        return h
    rd = p.get("readouts") or []
    return rd[-1].get("readout_ps") if rd and isinstance(rd[-1].get("readout_ps"), (int, float)) else None


def _late_marks(p, lo, hi):
    """Dots at the recorded late core and shell averages (at the run's horizon and, if present, the 20 ps cool-down),
    and one note line per horizon with the numbers and whether each is inside the window."""
    calls, notes = [], []
    sets = [(p.get("checks") or {}, _held_end(p), "held run")]
    ro = p.get("readout_20ps") or {}
    if ro:
        sets.append((ro, ro.get("late_temperature_horizon_ps") or 20, "cool-down"))
    for ch, h, label in sets:
        late = ch.get("late_temperatures") or {}
        core, shell = late.get("core_mean_K"), late.get("shell_mean_K")
        if not isinstance(h, (int, float)):
            continue
        parts = []
        for name, v, color in (("core", core, "var(--amb)"), ("shell", shell, "var(--teal)")):
            if isinstance(v, (int, float)) and math.isfinite(v):
                ok = lo <= v <= hi
                calls.append({"x": h, "y": v, "color": color, "text": "%s %s K" % (name, _f(v, 1)),
                              "pos": "above" if name == "core" else "below"})
                parts.append("%s %s K (%s)" % (name, _f(v, 1), "in" if ok else ("above" if v > hi else "below")))
        if parts:
            notes.append(("late means at %g ps: %s" % (h, ", ".join(parts)), ""))
    return calls, notes


def _crossing_table(cr, low, rev, pair, info):
    """The numbers behind the collision chart, in one small table."""
    rows = []
    if isinstance(rev, (int, float)):
        rows.append(("Review distance", "%s Å%s" % (_f(rev, 3), (" (%s)" % pair) if pair else "")))
    closest = cr.get("closest_A") if isinstance(cr.get("closest_A"), (int, float)) else low["d"]
    who = cr.get("closest_logged_pair") or low.get("pair")
    atoms = cr.get("closest_atoms") or low.get("atoms")
    rows.append(("Closest logged distance", "%s Å%s%s%s" % (
        _f(closest, 5), (" · %s" % who) if who else "", (" · atoms %s" % "–".join(map(str, atoms))) if atoms else "",
        " · includes the recoil atom" if cr.get("closest_logged_pair_contains_pka") else "")))
    if isinstance(rev, (int, float)):
        gap = rev - closest
        rows.append(("Depth inside the line" if gap > 0 else "Margin above the line",
                     "%s Å (%s%% of %s Å)" % (_f(abs(gap), 5), _f(100 * abs(gap) / rev, 2), _f(rev, 2))))
        if info["intervals"]:
            a, b = info["intervals"][0][0], info["intervals"][-1][1]
            rows.append(("Time below the line (plotted log)", "%s fs, from %s to %s fs%s" % (
                _f(info["time_below"], 3), _f(a, 2), _f(b, 2),
                (" in %d stretches" % len(info["intervals"])) if len(info["intervals"]) > 1 else "")))
    if cr.get("flagged_steps"):
        rows.append(("Flagged steps (range log)", "%s in %s episode%s, steps %s–%s (%s–%s fs)" % (
            cr["flagged_steps"], cr.get("episodes"), "" if cr.get("episodes") == 1 else "s", cr.get("first_step"), cr.get("last_step"),
            _f((cr.get("first_time_ps") or 0) * 1000, 2), _f((cr.get("last_time_ps") or 0) * 1000, 2))))
        if isinstance(cr.get("bracketed_fs"), (int, float)):
            rows.append(("Bracketed duration", "%s fs (last clean sample before to first clean sample after)" % _f(cr["bracketed_fs"], 3)))
    elif isinstance(rev, (int, float)):
        rows.append(("Flagged steps (range log)", "none"))
    return '<table class="ht xv">%s</table>' % "".join('<tr><td>%s</td><td><b>%s</b></td></tr>' % (_esc(k), _esc(v)) for k, v in rows)


def _crossing_zoom(points, rev, guides, info, low):
    """A close-up of the crossing (or of the closest approach when it stays within 0.05 A of the line)."""
    if not isinstance(rev, (int, float)):
        return ""
    if info["intervals"]:
        a, b = info["intervals"][0][0], info["intervals"][-1][1]
    elif low["d"] - rev < 0.05:
        a = b = low["t_fs"]
    else:
        return ""
    pad = max(1.0, 0.75 * (b - a))
    xa, xb = a - pad, b + pad
    near = [q for q in points if xa <= q["t_fs"] <= xb]
    if len(near) < 3:
        return ""
    gap = abs(rev - low["d"])
    ylo = min(low["d"], rev) - max(0.003, 0.35 * gap)
    yhi = max(low["d"], rev) + max(0.012, 1.6 * gap)
    pts = [(q["t_fs"], q["d"]) for q in near]
    hot = [(q["t_fs"], q["d"]) for q in near if q.get("flagged") is True]
    calls = [{"x": low["t_fs"], "y": low["d"], "text": "%s Å at %s fs (step %s)" % (_f(low["d"], 5), _f(low["t_fs"], 3), low.get("step"))}]
    spans = [(x0, x1, "below the line") for x0, x1 in info["intervals"]]
    return ('<div class="small mut zt">Close-up: each dot is one logged MD step%s.</div>' % (", flagged steps in amber" if hot else "") +
            chart([{"color": "var(--teal)", "pts": pts, "hot": hot, "dots": True}], xlab="time after the kick (fs)",
                  ylab="closest logged pair (Å)", hlines=guides, xmin=xa, xmax=xb, ymin=ylo, ymax=yhi, callouts=calls, spans=spans,
                  label="Close-up of the closest approach", hl_left=True))


def checklist_html(p, h):
    rows = []
    for c in (p or {}).get("eligibility") or ((h.get("eligibility") or {}).get("checks") or []):
        mark = {True: ('ck-ok', '✓'), False: ('ck-bad', '✗'), None: ('ck-wait', '…')}[c.get("ok")]
        rows.append('<li class="ck %s"><span class="cm">%s</span><span>%s%s</span></li>' % (
            mark[0], mark[1], _esc(c.get("text")), ('<span class="small mut"> — %s</span>' % _esc(c["detail"])) if c.get("detail") else ""))
    rule = []
    for c in (p or {}).get("rule") or []:
        mark = ('ck-ok', '✓') if c.get("ok") else ('ck-bad', '✗')
        rule.append('<li class="ck %s"><span class="cm">%s</span><span>%s%s</span></li>' % (
            mark[0], mark[1], _esc(c.get("text")), ('<span class="small mut"> — %s</span>' % _esc(c["detail"])) if c.get("detail") else ""))
    return ('<div class="hpgrid"><div><h4>Can it be counted?</h4><ul class="cks">%s</ul></div>'
            '<div><h4>Automatic rule for very small Hf–Ti crossings</h4><ul class="cks">%s</ul></div></div>%s' % (
                "".join(rows) or '<li class="mut small">No checklist published yet.</li>', "".join(rule) or '<li class="mut small">–</li>',
                help_("Read more about these checks", "<p><b>Can it be counted?</b> These are the conditions under which a named review may "
                      "count the held result: only the close-contact crossing (with, at most, a rounding-only snapshot mismatch and the "
                      "missing 20 ps cool-down) is wrong, and everything else about the run is clean. If any line is ✗, “Count "
                      "it” is unavailable.</p><p>The campaign can use the automatic rule only after you approve its exact limits. "
                      "It checks the recorded end time against the approved cutoff. Ti 140 remains your own decision.</p>")))


def decision_html(camp, h, p):
    opts = [o for o in (h.get("options") or []) if o in ("admit", "keep", "exclude")]
    if not opts:
        return ""
    key = "%s_%s" % (h.get("cluster"), h.get("energy_eV"))
    p = p or {}
    po = p.get("options") or {}
    panel_key = p.get("key") or ""
    same_panel = (not p.get("error") and re.fullmatch(r"[0-9a-f]{64}", panel_key)
                  and (p.get("trial"), p.get("energy_eV"), p.get("cluster_id")) ==
                      (h.get("trial"), h.get("energy_eV"), h.get("cluster_id"))
                  and p.get("result_sha256") and p["result_sha256"] == h.get("result_sha256")
                  and ("panel_key" not in h or panel_key == h["panel_key"]))
    cards = []
    for o in ("admit", "keep", "exclude"):
        if o not in opts:
            continue
        info = po.get(o) or {}
        can = True
        if o == "admit":
            can = bool(same_panel and info.get("can") is True and (h.get("eligibility") or {}).get("eligible") is True)
            if not same_panel:
                info = dict(info, why_not="Refresh the trajectory panel for this trial before counting it.")
        short = {"admit": "Count the recorded outcome at this energy.",
                 "keep": "Record that you looked and want it held for now. Nothing else changes.",
                 "exclude": "Remove this direction from the statistics. The campaign can prepare a replacement."}[o]
        cards.append('<label class="hopt%s"><input type="radio" name="hr-%s" value="%s"%s><span class="ho-t">%s</span>'
                     '<span class="ho-s">%s</span>%s%s</label>' % (
                         "" if can else " dis", _esc(key), o, "" if can else " disabled", LABEL[o], _esc(short),
                         ('<span class="ho-w">Not available: %s</span>' % _esc(info.get("why_not"))) if not can and info.get("why_not") else "",
                         help_("What does this do?", "<p>%s</p>" % _esc(info.get("does") or ""))))
    data = {"campaign": camp, "cluster": h.get("cluster_id"), "energy": h.get("energy_eV"), "trial": h.get("trial"),
            "name": h.get("cluster"), "species": h.get("species"), "owner": OWNER, "panel_key": panel_key}
    return ('<div class="hflow" data-hr="%s">'
            '<div class="hr-chkrow"><button type="button" class="btn2 hr-chk">Check the evidence again now</button>'
            '<span class="small mut"> runs the checklist on the campaign\u2019s host and shows it here (records nothing)</span>'
            '<div class="hr-chkres"></div></div>'
            '<div class="hstep"><div class="hn">3</div><div class="hb"><h3>Choose</h3><div class="hopts">%s</div></div></div>'
            '<div class="hstep" data-need="choice"><div class="hn">4</div><div class="hb"><h3>Say why</h3>'
            '<textarea id="hr-note-%s" data-draft rows="3" placeholder="What you looked at and why you decided this (at least 20 characters)"></textarea>'
            '<div class="small mut hr-count"></div>'
            '<div class="hr-conf" hidden><label class="small">Type <b class="mono">%s</b> to confirm dropping this direction: '
            '<input type="text" class="hr-confirm" data-draft id="hr-conf-%s" autocomplete="off"></label></div>%s</div></div>'
            '<div class="hstep" data-need="note"><div class="hn">5</div><div class="hb"><h3>Confirm</h3><p class="hr-sum small"></p>'
            '<div class="hr-btns"><button type="button" class="btn hr-go">Record my decision</button>'
            '<button type="button" class="btn2 hr-cancel">Start over</button></div><div class="hr-res"></div>%s</div></div>'
            '</div>' % (_esc(json.dumps(data)), "".join(cards), _esc(key), _esc(h.get("cluster")), _esc(key),
                        help_("What should I write?", "<p>The note is stored with your decision in the campaign’s ledger and printed "
                              "in the status file and the final report, next to your name. Say what you looked at (for example the "
                              "collision chart, the readouts, the checklist) and why you decided. It helps anyone who reads the results "
                              "later, including you.</p>"),
                        help_("What happens after I press the button?", "<p>Mission control runs the campaign’s own command on %s "
                              "under your SSH connection, as <span class=\"mono\">bin/ed review-hold</span> (or <span class=\"mono\">"
                              "exclude-hold</span>) with your name. Counting and keeping are recorded for the controller’s next check. "
                              "Dropping a ladder takes effect immediately. The dashboard requests a fresh read after recording your "
                              "decision.</p>" % _esc(camp))))


def records_html(camp, block):
    recs = block.get("records") or []
    if not recs:
        return ""
    standing = {}
    for r in recs:
        if r.get("status") == "applied":
            standing[r.get("trial")] = r
    rows = []
    recent = recs[-12:]
    shown = {r["id"] for r in recent}
    if "active_admissions" in block:
        standing = {r["trial"]: r for r in block["active_admissions"]}
        recent = [r for r in standing.values() if r["id"] not in shown] + recent
    for r in recent:
        word = {"admit": "count", "keep": "keep held", "revoke": "withdraw"}.get(r.get("decision"), r.get("decision"))
        btn = ""
        s = standing.get(r.get("trial"))
        if (s and s["id"] == r["id"] and r.get("decision") == "admit" and r.get("status") == "applied"
                and s.get("withdrawable", True) and not block.get("decision_blocker")):
            data = {"campaign": camp, "cluster": r.get("cluster"), "energy": r.get("energy_eV"), "trial": r.get("trial"),
                    "name": "c%05d" % (r.get("cluster") or 0), "species": r.get("species"), "owner": OWNER, "revoke": True, "review_id": r["id"]}
            btn = ('<div class="hflow hrev" data-hr="%s"><details class="hx"><summary>Withdraw this admission</summary><div class="hxb">'
                   '<p class="small">The ladder goes back to being held at %s eV. Higher energies run since then are kept as evidence '
                   'but not counted.</p><input type="radio" name="hr-rev-%s" value="revoke" checked hidden>'
                   '<textarea id="hr-note-rev-%s" data-draft rows="2" placeholder="Why (at least 20 characters)"></textarea>'
                   '<div class="small mut hr-count"></div><p class="hr-sum small"></p><div class="hr-btns"><button type="button" class="btn hr-go">'
                   'Record the withdrawal</button></div><div class="hr-res"></div></div></details></div>' % (
                       _esc(json.dumps(data)), _esc(r.get("energy_eV")), _esc(r.get("id")), _esc(r.get("id"))))
        rows.append('<li><b>%s</b> %s %s c%05d at %s eV, by %s: <span class="%s">%s</span>%s%s%s</li>' % (
            _esc(r.get("id")), _esc(word), _esc(r.get("species") or ""), r.get("cluster") or 0, _esc(r.get("energy_eV")), _esc(r.get("by")),
            "warn-t" if r.get("status") == "rejected" else "", _esc(r.get("status")),
            (" (%s)" % _esc(r.get("rejected"))) if r.get("rejected") else "", ('<div class="small mut">%s</div>' % _esc(r.get("note"))) if r.get("note") else "", btn))
    return '<section class="card"><h2>Decisions so far</h2><ul class="hrecs">%s</ul></section>' % "".join(rows)


def held_html(camp, doc):
    """The Held tab: one card per held ladder, with its evidence and, when it needs you, the decision steps."""
    st = doc.get("status") or {}
    block = st.get("hold_review") or doc.get("hold_review") or {}
    holds = block.get("holds") or []
    panels = doc.get("hold_panels") or {}
    o = []
    if not holds:
        o.append('<div class="quiet"><span class="dot"></span>No held ladders right now.</div>')
    o.append(help_("What is a held ladder, and why does it need me?",
                   "<p>Each ladder is one recoil direction, tried at rising energies until the atom is knocked out for good. A run whose "
                   "evidence breaks one of the frozen rules (for example two atoms closer than the model was trained for) is "
                   "<b>held</b>: its result is neither counted nor thrown away, the ladder stops there, and that direction is left out "
                   "of the species mean until someone decides. The controller finishes any missing evidence by itself first (such as a "
                   "20 ps cool-down). Then either your standing rule applies, or the decision is yours.</p>"
                   "<p>Your choices are: <b>Count it</b> (the result stands and the ladder continues), <b>Keep it held</b> (you looked; "
                   "nothing changes), or <b>Drop it</b> (remove the direction and replace it).</p>"))
    for h in holds:
        stem = os.path.splitext(os.path.basename(h.get("panel") or ""))[0]
        p = panels.get(stem) if stem else None
        if p and not p.get("error") and h.get("panel_key") and p.get("key") != h["panel_key"]:
            p = {"error": "The panel and hold status are from different updates. Refresh to see the matching evidence."}
        tag = ('<span class="pill warn">needs your decision</span>' if h.get("needs_person") else
               '<span class="pill neu">being handled automatically</span>' if h.get("automatic") else '<span class="pill neu">held</span>')
        o.append('<section class="card hold" id="hold-%s"><h2>%s %s at %s eV %s</h2><p class="hp-plain">%s</p>' % (
            _esc(h.get("cluster")), _esc(h.get("species")), _esc(h.get("cluster")), _esc(h.get("energy_eV")), tag, _esc(h.get("plain") or "")))
        o.append('<div class="hstep"><div class="hn">1</div><div class="hb"><h3>Look at what happened</h3>%s%s</div></div>' % (
            help_("Read more about this step", "<p>These charts and tables come from the held run’s own files (kept in full because the "
                  "run is held). Start with the collision chart: it shows how close the two atoms came, for how long, and how that "
                  "compares with the review distance. The other tables show the recorded checks and readouts.</p>"),
            evidence_html(p, h)))
        o.append('<div class="hstep"><div class="hn">2</div><div class="hb"><h3>What the checks say</h3>%s</div></div>' % checklist_html(p, h))
        o.append(decision_html(camp, h, p))
        if h.get("panel_error"):
            o.append('<p class="small warn-t">Panel: %s</p>' % _esc(h["panel_error"]))
        o.append('<p class="small mut">Raw reason: <span class="mono">%s</span></p></section>' % _esc(h.get("reason") or ""))
    active = block.get("active_admissions") or []
    if active:
        entries = "".join('<li>c%05d %s at %s eV · %s · %s</li>' % (
            r["cluster"], _esc(r.get("species")), _esc(r.get("energy_eV")), _esc(r.get("id")), _esc(r.get("by")))
            for r in active if isinstance(r.get("cluster"), int))
        o.append('<section class="card"><h2>Active admissions</h2><ul class="hrecs">%s</ul></section>' % entries)
    o.append(records_html(camp, block))
    return "".join(o)


def needs_count(doc):
    st = doc.get("status") or {}
    return sum(1 for h in ((st.get("hold_review") or {}).get("holds") or []) if h.get("needs_person"))


# ------------------------------------------------------------------ Explore: any finished run, on request
PANEL_PY = r'''"""Read-only evidence panel for any finished run (mission control's Explore tab, Hashan Peiris 2026-12-04 16:12).

Run on the campaign host from the workspace with the campaign's interpreter and PYTHONPATH=code:
    python - CLUSTER ENERGY TRIAL   (TRIAL 0: the counted run at ENERGY, else the newest finished one)
Prints one line of JSON. Opens the ledger read-only and writes nothing anywhere."""
import json
import math
import sys
import time
from pathlib import Path


def main():
    ws = Path.cwd()
    from edrun.controller import Controller
    from edrun import contacts, holdinfo as HI, holdpanel as HP, holdreview as HR, protocol, vendor

    cid, energy, want = (int(x) for x in sys.argv[1:4])
    ctrl = Controller(ws, ws / "campaign.toml", readonly=True)
    ctrl.load_config()
    L = ctrl.L
    c = L.cluster(cid)
    if c is None:
        return {"error": "There is no cluster %d in this campaign." % cid}
    all_t = sorted(L.trials(cluster_id=cid), key=lambda t: t["id"])
    try:
        counted = {t["id"] for t in ctrl.effective_ladder(cid)}
    except Exception:  # noqa: BLE001 - a ladder that cannot be assembled still lists its runs
        counted = set()

    def summary(t):
        r = t.get("onset_row") or {}
        mods = t.get("modifiers") or {}
        return {"trial": t["id"], "kind": t["kind"], "energy_eV": t["energy_eV"], "status": t["status"],
                "classification": r.get("classification"), "clean": protocol.clean_verdict(r) if r else None,
                "end_ps": r.get("actual_end_ps"), "counted": t["id"] in counted, "parent": mods.get("parent_trial")}
    runs = [summary(t) for t in all_t]
    base = {"cluster": "c%05d" % cid, "cluster_id": cid, "species": c["species"], "runs": runs}
    if want:
        t = next((x for x in all_t if x["id"] == want), None)
        if t is None:
            return dict(base, error="Trial %d is not part of c%05d." % (want, cid))
    else:
        at = [x for x in all_t if x["energy_eV"] == energy and x["status"] == "FINAL"]
        if not at:
            return dict(base, error="c%05d has no finished run at %d eV yet." % (cid, energy))
        t = next((x for x in at if x["id"] in counted), None) or max(at, key=lambda x: x["id"])
    if t["status"] != "FINAL" or not t.get("onset_row"):
        return dict(base, error="Trial %d is %s. Its panel can be built once it is final." % (t["id"], str(t["status"]).lower()))

    st = ctrl.trial_state(t, c)
    pka_sp, pka_id, n_atoms = st.get("PKA_species"), st.get("PKA_id"), st.get("n_atoms")
    segs = [s["run_dir"] for s in ctrl.analysis_segments(t)]
    ro = HR.latest_readout(ctrl, t) if t["kind"] != protocol.READOUT_KIND else None
    ro_segs = [s["run_dir"] for s in (ro.get("segments") or [])] if ro and ro["status"] == "FINAL" else []
    try:
        types = HP._species(t, n_atoms)
    except Exception:  # noqa: BLE001
        types = None
    r = t["onset_row"]
    panel = dict(base, schema="explore-1", built=time.strftime("%Y-%m-%d %H:%M:%S"), trial=t["id"], kind=t["kind"],
                 energy_eV=t["energy_eV"], counted=t["id"] in counted, classification=r.get("classification"),
                 clean=protocol.clean_verdict(r), raw_reason=r.get("reason"), result_sha256=r.get("result_sha256"),
                 pka={"id": pka_id, "species": pka_sp, "direction": st.get("direction"), "n_atoms": n_atoms},
                 run_dirs=segs + ro_segs, readout_trial=ro["id"] if ro else None, readout_status=ro["status"] if ro else None,
                 parent_trial=(t.get("modifiers") or {}).get("parent_trial"))

    # Review distances of every species pair, from the verified vendored range guard (same rows the controller uses).
    rows = vendor.load("production_range_guard").policy()["pairs"]
    review_by_key = {"-".join(sorted(x["species"])): x for x in rows}
    try:
        facts = HI.excursion(ctrl.analysis_segments(t))
    except Exception as exc:  # noqa: BLE001
        facts = {"error": "%s: %s" % (type(exc).__name__, exc)}
    rec = t.get("contacts") or {}
    pairs = rec.get("pairs") or {}
    if facts.get("flagged_steps") and len(facts.get("pairs") or []) == 1:
        sp = (facts.get("pair_species") or {}).get(facts["pairs"][0])
        pair_key = "-".join(sorted(sp)) if sp else None
    else:
        cands = [(p.get("closest_A") - review_by_key[k]["review_below_A"], k) for k, p in pairs.items()
                 if isinstance(p.get("closest_A"), (int, float)) and k in review_by_key]
        pair_key = min(cands)[1] if cands else None
    row = review_by_key.get(pair_key) or {}
    review = row.get("review_below_A")
    flagged_species = sorted(row.get("species") or []) or None
    first_t = facts.get("first_time_ps")
    if first_t is None and segs:
        try:  # centre the close-up on the closest approach of the first 0.3 ps
            _, bins = HP._close_contacts(segs[:1], 1, None, types, review)
            early = [b for b in bins if b["t_ps"] <= 0.3]
            if early:
                first_t = min(early, key=lambda b: b["d"])["t_ps"]
        except Exception:  # noqa: BLE001
            pass
    try:
        panel["collision"], panel["closest_whole_run"] = HP._close_contacts(segs + ro_segs, len(segs), first_t, types, review)
    except Exception as exc:  # noqa: BLE001
        panel["collision"] = {"error": "%s: %s" % (type(exc).__name__, exc)}
        panel["closest_whole_run"] = []
    panel["closest_whole_run_note"] = "Lowest logged distance in each 0.02 ps interval, plotted at its observed time."
    series, errors = {}, []
    for seg in segs + ro_segs:
        try:
            for t_ps, pka_eV, core_K, shell_K in HP._metrics(seg):
                series.setdefault(t_ps, {"t_ps": t_ps, "pka_eV": pka_eV, "core_K": core_K, "shell_K": shell_K})
        except Exception as exc:  # noqa: BLE001
            errors.append("%s: %s: %s" % (Path(seg).name, type(exc).__name__, exc))
    pts = [series[k] for k in sorted(series)]
    panel["thermal"] = {"points": HP._downsample(pts, 700, lambda q: q["t_ps"] <= 0.3), "window_K": [32.0, 48.0],
                        "note": "PKA kinetic energy and core/shell temperatures at saved frames. The acceptance window "
                                "applies to the separately reported late averages."}
    if errors:
        panel["thermal"]["error"] = ". ".join(errors)
    rd, fin = HP._readouts(t)
    horizon = rd[-1]["readout_ps"] if rd else None
    panel["readouts"], panel["checks"] = rd, HP._checks(fin, horizon)
    if ro and ro["status"] == "FINAL":
        rrd, rfin = HP._readouts(ro)
        panel["readout_20ps"] = dict(readouts=rrd, reason=(ro.get("onset_row") or {}).get("reason"),
                                     **HP._checks(rfin, rrd[-1]["readout_ps"] if rrd else None))
    rungs, refs = [], []
    try:
        ladder = ctrl.effective_ladder(cid)
    except Exception:  # noqa: BLE001
        ladder = []
    for x in ladder:
        xr = x.get("contacts") or {}
        pr = (xr.get("pairs") or {}).get(pair_key) or {}
        d = pr.get("closest_A")
        lower, _ = contacts.bounds(xr, pair_key) if pair_key else (math.inf, None)
        o = x["onset_row"]
        rungs.append({"energy_eV": x["energy_eV"], "trial": x["id"], "classification": o["classification"], "kind": x["kind"],
                      "clean": protocol.clean_verdict(o), "end_ps": o.get("actual_end_ps"), "pair_closest_A": d,
                      "pair_atoms": pr.get("atoms"), "pair_minimum": ("exact" if pr.get("exact_minimum") else
                                                                     "upper_bound" if d is not None else "unavailable"),
                      "pair_observed_lower_A": lower if math.isfinite(lower) else None, "pair_full_coverage": xr.get("complete") is True})
        if not flagged_species or pka_sp not in flagged_species or x["energy_eV"] <= 0:
            continue
        other = next((sp for sp in flagged_species if sp != pka_sp), pka_sp)
        kick = (HP._final_analysis(x).get("kick") or {}).get("postkick_PKA_KE_eV")
        measured = isinstance(kick, (int, float)) and math.isfinite(kick) and kick > 0
        try:
            rz, ecm, _ = HP.zbl_closest(kick if measured else x["energy_eV"], pka_sp, other)
            refs.append({"energy_eV": x["energy_eV"], "pka_lab_eV": kick if measured else x["energy_eV"], "relative_eV": ecm,
                         "pka_energy_source": "postkick_PKA_KE" if measured else "nominal_rung_energy", "zbl_head_on_A": rz,
                         "model_A": d})
        except Exception:  # noqa: BLE001
            pass
    panel["ladder"] = {"pair": pair_key, "review_A": review, "rungs": rungs,
                       "note": "Only the closest pair anywhere in the cell is logged at each step. A logged distance for the "
                               "selected species pair is an upper bound on that pair type's minimum unless marked exact."}
    if refs:
        panel["zbl_reference"] = {"points": refs, "note": "Head-on turning point of two isolated atoms with universal ZBL "
                                  "repulsion (a rough textbook reference, not the crystal model)."}
    panel["crossing"] = {k: v for k, v in facts.items() if k != "files_sha256"}
    ca = facts.get("closest_atoms") or []
    if ca and types and all(a in types for a in ca):
        panel["crossing"].update(closest_logged_pair="-".join(sorted(types[a] for a in ca)), closest_logged_pair_contains_pka=pka_id in ca)
    card = ctrl.model_card() if hasattr(ctrl, "model_card") else {}
    panel["model_card"] = {"review_distances_A": {row.get("pair"): review} if row else {},
                           "pair_basis": {row.get("pair"): row.get("basis")} if row else {},
                           "known_limitations": ((card or {}).get("qualification") or {}).get("known_limitations"),
                           "frozen_rule": "Operational review distances are not exact accuracy boundaries."}
    return panel


try:
    out = main()
except Exception as exc:  # noqa: BLE001 - report, never raise into the dashboard
    out = {"error": "The panel could not be built: %s: %s" % (type(exc).__name__, str(exc)[:300])}
sys.stdout.write("\nEXPLORE_JSON " + json.dumps(out, default=str, separators=(",", ":")) + "\n")
'''


def _run_word(r):
    kind = {"recoil": "recoil", "hold_readout": "20 ps cool-down", "subfloor": "below-floor probe"}.get(r.get("kind"), r.get("kind") or "run")
    res = _cls(r.get("classification")) if r.get("status") == "FINAL" else str(r.get("status") or "").lower()
    return "%s eV %s · %s%s%s" % (r.get("energy_eV"), kind, res, "" if r.get("clean") in (True, None) else " (held)",
                                 " · counted" if r.get("counted") else "")


def trial_html(camp, p):
    """The Explore result: which run this is, the other runs of the same ladder (click to open), then the evidence."""
    p = p or {}
    runs = p.get("runs") or []
    o = []
    if p.get("trial"):
        o.append('<h3 class="xh">%s %s · trial %s · %s</h3>' % (_esc(p.get("species")), _esc(p.get("cluster")), _esc(p.get("trial")),
                                                            _esc(_run_word(dict(p, status="FINAL")))))
        if p.get("parent_trial"):
            o.append('<p class="small mut">The 20 ps cool-down of held trial %s, continued from its 10 ps checkpoint.</p>' % _esc(p["parent_trial"]))
        if p.get("readout_trial"):
            o.append('<p class="small mut">This held run has a separate 20 ps cool-down (trial %s, %s); its readings are included below.</p>' % (
                _esc(p["readout_trial"]), _esc(str(p.get("readout_status") or "").lower())))
    if p.get("error"):
        o.append('<p class="warn-t small">%s</p>' % _esc(p["error"]))
    if runs:
        btns = "".join('<button type="button" class="xrun%s" data-xt="%s" title="%s">%s</button>' % (
            " on" if r.get("trial") == p.get("trial") else "", _esc(r.get("trial")), _esc("trial %s, %s" % (r.get("trial"), r.get("kind"))),
            _esc(_run_word(r))) for r in runs if r.get("status") == "FINAL")
        o.append(help_("Other runs of this ladder (%d)" % sum(1 for r in runs if r.get("status") == "FINAL"),
                       '<div class="xruns">%s</div>' % btns))
    if p.get("trial") and not p.get("error"):
        o.append(evidence_html(p, {}))
        o.append('<p class="small mut">Built %s on the campaign\u2019s host from the run\u2019s own files (read-only). '
                 'Raw reason: <span class="mono">%s</span></p>' % (_esc(p.get("built") or ""), _esc(p.get("raw_reason") or "")))
    return "".join(o)


def explore_html(camp, doc):
    """The Explore tab: pick any ladder and energy (or a trial number) and see the same evidence panel as a held run."""
    TRACE = re.compile(r"^(\d+)")
    by_sp = {}
    for l in doc.get("ladders") or []:
        cid = l.get("id")
        if not isinstance(cid, int):
            continue
        es = []
        for tok in (l.get("trace") or "").split():
            m = TRACE.match(tok)
            if m and "\u2026" not in tok and m.group(1) not in es:  # a running energy has no finished run yet
                es.append(m.group(1))
        if not es:
            continue
        s_, outc = l.get("status"), l.get("outcome")
        word = ("held at %s eV" % l.get("lower")) if s_ == "CLOSED" and outc == "HOLD" else (
            ("Ed %s eV" % l.get("ed")) if s_ == "CLOSED" and l.get("ed") is not None else ("running" if s_ != "CLOSED" else (outc or "closed").lower()))
        by_sp.setdefault(l.get("species") or "?", []).append(
            '<option value="%d" data-e="%s">c%05d · %s</option>' % (cid, ",".join(es), cid, _esc(word)))
    groups = "".join('<optgroup label="%s">%s</optgroup>' % (_esc(sp), "".join(v)) for sp, v in sorted(by_sp.items()))
    return ('<section class="card"><h2>Explore any run</h2>'
            '<p class="small mut">Pick a ladder and an energy, or type a trial number, to see the same evidence panel a held run gets: '
            'the collision close-up with its numbers, the recoil energy, the temperatures, the readouts and the ladder.</p>'
            '<div class="xpick" data-camp="%s"><label>Ladder<select class="x-c">%s</select></label>'
            '<label>Energy<select class="x-e"></select></label><label>or trial<input class="x-t" type="number" min="1" placeholder="#"></label>'
            '<button type="button" class="btn x-go">Show</button><label class="small x-fr"><input type="checkbox" class="x-fresh"> rebuild now</label></div>'
            '%s<div class="x-res"></div></section>' % (
                _esc(camp), groups or '<option value="">no ladders yet</option>',
                help_("How this works", "<p>Mission control runs a small read-only script on the campaign\u2019s host, as you, through "
                      "your SSH connection. It opens the campaign\u2019s ledger read-only, reads the run\u2019s own files (the per-step "
                      "closest-pair log, the metrics and the analysis) and writes nothing. A panel is kept here for 15 minutes; tick "
                      "\u201crebuild now\u201d for a fresh one. Runs whose trajectories were deleted still have these files, so every "
                      "finished run can be shown. With trial empty, the energy picks the run the ladder counts there.</p>"
                      "<p>You can also press <b>explore</b> on any ladder in the Ladders tab.</p>")))


# A campaign read from a copy (for example a workspace mirrored to another cluster) can name an interpreter and run
# folders that exist only on the original host. Two opt-in config.env keys fix that for the Explore panel only:
#   CAMPAIGN_PYTHON="NAME=/abs/python ..."          the interpreter to use for campaign NAME (LD_LIBRARY_PATH is unset)
#   CAMPAIGN_PATH_MAP="NAME=/old/prefix/>/new/prefix/ ..."  run-path prefix rewrites for NAME (repeat NAME= for more)
# Unset for a campaign: its panel script is exactly what it was before these keys existed.
_SAFE_PATH = re.compile(r"/[A-Za-z0-9._/+@%,=~-]{0,400}")


def _per_campaign(key, name):
    return [v for n, sep, v in (p.partition("=") for p in os.environ.get(key, "").split()) if sep and n == name]


def campaign_python(name):
    vals = _per_campaign("CAMPAIGN_PYTHON", name)
    if not vals:
        return ""
    v = vals[-1]
    if not _SAFE_PATH.fullmatch(v) or ".." in v or v.endswith("/"):
        raise ValueError("CAMPAIGN_PYTHON for %s is not a plain absolute path" % name)
    return v


def campaign_path_map(name):
    out = []
    for v in _per_campaign("CAMPAIGN_PATH_MAP", name):
        old, sep, new = v.partition(">")
        if not (sep and _SAFE_PATH.fullmatch(old) and _SAFE_PATH.fullmatch(new) and ".." not in v
                and old.endswith("/") == new.endswith("/") and old != new):
            raise ValueError("CAMPAIGN_PATH_MAP for %s must be /old/prefix/>/new/prefix/ (absolute, both ending the same)" % name)
        out.append((old, new))
    return out


# Prepended to PANEL_PY only when CAMPAIGN_PATH_MAP is set for the campaign: every string the ledger and the controller
# hand to the panel that starts with an old prefix gets the new one (idempotent; nothing on disk is touched).
PATH_MAP_PY = r'''import os as _mc_os, pathlib as _mc_pl
_MC_MAP = [tuple(p.split(">", 1)) for p in _mc_os.environ.get("MC_PATH_MAP", "").split() if ">" in p]


def _mc_m(o):
    if isinstance(o, str):
        for a, b in _MC_MAP:
            if o.startswith(a) and not o.startswith(b):
                return b + o[len(a):]
        return o
    if isinstance(o, _mc_pl.PurePath):
        return type(o)(_mc_m(str(o)))
    if isinstance(o, dict):
        return {k: _mc_m(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_mc_m(v) for v in o]
    if isinstance(o, tuple) and not hasattr(o, "_fields"):
        return tuple(_mc_m(v) for v in o)
    if hasattr(o, "keys") and hasattr(o, "__getitem__"):  # sqlite3.Row and friends
        return {k: _mc_m(o[k]) for k in o.keys()}
    if hasattr(o, "__next__"):  # a generator of rows
        return (_mc_m(v) for v in o)
    return o


class _McMapped:
    def __init__(self, inner):
        object.__setattr__(self, "_mc_inner", inner)

    def __getattr__(self, n):
        v = getattr(self._mc_inner, n)
        if callable(v):
            return lambda *a, **k: _mc_m(v(*a, **k))
        return _mc_m(v)

    def __setattr__(self, n, v):
        setattr(self._mc_inner, n, v)


def _mc_install():
    from edrun import controller as _C, holdreview as _HR
    K = _C.Controller

    def wrap(f):
        return lambda *a, **k: _mc_m(f(*a, **k))
    if hasattr(_HR, "latest_readout"):
        _HR.latest_readout = wrap(_HR.latest_readout)
    load = K.load_config

    def load_config(self, *a, **k):  # wraps this controller's own (bound) methods, whatever kind they are in the class
        r = load(self, *a, **k)
        try:
            if not getattr(self, "_mc_wrapped", False):
                for n in ("analysis_segments", "effective_ladder", "trial_state"):
                    if hasattr(self, n):
                        setattr(self, n, wrap(getattr(self, n)))
                self._mc_wrapped = True
            L = getattr(self, "L", None)
            if L is not None and not isinstance(L, _McMapped):
                self.L = _McMapped(L)
        except AttributeError:
            pass
        return r
    K.load_config = load_config


if _MC_MAP:
    _mc_install()
'''


# ------------------------------------------------------------------ the command sent to the campaign
def panel_script(c, cluster, energy, trial):
    """Explore tab: the read-only bash script that builds one run's evidence panel on the campaign's host (prints one
    EXPLORE_JSON line). TRIAL 0 picks the counted run at ENERGY, else the newest finished run there."""
    cluster, energy, trial = int(cluster), int(energy), int(trial)
    if not (0 < cluster < 10 ** 6 and 0 <= energy < 10 ** 4 and 0 <= trial < 10 ** 8 and (energy or trial)):
        raise ValueError("cluster, energy or trial out of range")
    ws = shlex.quote(c["workspace"])
    py, pmap = campaign_python(c.get("name", "")), campaign_path_map(c.get("name", ""))
    if py:
        pick = ["PY=%s" % shlex.quote(py),
                '[ -x "$PY" ] || { echo "CAMPAIGN_PYTHON interpreter not found on this host" >&2; exit 5; }',
                'unset LD_LIBRARY_PATH PYTHONHOME; export PYTHONPATH="$PWD/code" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1']
    else:
        pick = ["CFG=campaign.toml",
                "read_key() { grep -E \"^[[:space:]]*$1[[:space:]]*=\" \"$CFG\" | head -1 | sed -E \"s/^[^=]*= *[\\\"']([^\\\"']*)[\\\"'].*/\\1/\"; }",
                'PY="$(read_key python)"; PYLIB="$(read_key python_lib)"',
                '[ -x "$PY" ] || { echo "campaign interpreter not found" >&2; exit 5; }',
                'export LD_LIBRARY_PATH="$PYLIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" PYTHONPATH="$PWD/code" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1']
    if pmap:
        pick.append("export MC_PATH_MAP=%s" % shlex.quote(" ".join("%s>%s" % p for p in pmap)))
    return "\n".join(["cd %s || { echo 'campaign workspace not found' >&2; exit 4; }" % ws] + pick + [
        "export QT_QPA_PLATFORM=offscreen OVITO_THREAD_COUNT=2 OMP_NUM_THREADS=2",
        'nice -n 10 "$PY" -B - %d %d %d <<\'EXPLORE_PY\'' % (cluster, energy, trial),
        (PATH_MAP_PY if pmap else "") + PANEL_PY.rstrip("\n"),
        "EXPLORE_PY", ""])


def review_script(c, cluster, energy, trial, decision, note, confirm="", panel_key=""):
    """The bash script run on the campaign's host for one decision. Every value is checked here; the note travels base64.
    decision "panel" is the Explore tab's read-only panel build (see panel_script); it records nothing."""
    if decision == "panel":
        return panel_script(c, cluster, energy, trial)
    if decision not in DECISIONS:
        raise ValueError("unknown decision")
    cluster, energy, trial = int(cluster), int(energy), int(trial)
    if not (0 < cluster < 10 ** 6 and 0 < energy < 10 ** 4 and 0 < trial < 10 ** 8):
        raise ValueError("cluster, energy or trial out of range")
    if not OWNER_RX.fullmatch(OWNER):
        raise ValueError("MC_OWNER_NAME is not a plain name")
    note = str(note or "").strip()
    if decision != "check" and not 20 <= len(note) <= 2000:
        raise ValueError("the note must be 20 to 2000 characters")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", note):
        raise ValueError("the note has control characters")
    if decision == "exclude" and confirm != "c%05d" % cluster:
        raise ValueError("type the cluster name to confirm dropping it")
    b64 = base64.b64encode(note.encode("utf-8")).decode()
    ws = shlex.quote(c["workspace"])
    base = "bin/ed review-hold --cluster %d --energy %d --trial %d" % (cluster, energy, trial)
    lines = ["cd %s || { echo 'campaign workspace not found' >&2; exit 4; }" % ws,
             "NOTE=$(printf %%s %s | base64 -d) || exit 5" % shlex.quote(b64)]
    if decision == "check":
        lines.append(base + " --check")
    elif decision == "exclude":
        lines.append('bin/ed exclude-hold --cluster %d --energy %d --trial %d --by %s --reason="$NOTE"' %
                     (cluster, energy, trial, shlex.quote(OWNER)))
    else:
        cmd = base + ' --decision %s --by %s --note="$NOTE"' % (decision, shlex.quote(OWNER))
        if decision == "admit":
            if not re.fullmatch(r"[0-9a-f]{64}", panel_key):
                raise ValueError("Refresh the trajectory panel before counting this trial.")
            cmd += " --expected-panel " + panel_key
        if decision == "revoke":
            if not re.fullmatch(r"HR[1-9][0-9]*", confirm):
                raise ValueError("Refresh the page and select the current admission.")
            cmd += " --expected-review " + confirm
        lines.append(cmd)
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ page styles and script
CSS = """
.hold h2 .pill{margin-left:8px;vertical-align:middle}.hp-plain{font-size:14px;line-height:1.55;margin:6px 0 10px}
.hstep{display:grid;grid-template-columns:30px minmax(0,1fr);gap:10px;padding:12px 0;border-top:1px solid var(--line)}
.hn{width:26px;height:26px;border-radius:50%;background:color-mix(in srgb,var(--teal) 22%,transparent);color:var(--fg);display:flex;align-items:center;
justify-content:center;font-weight:700;font-size:13px}.hb h3{margin:2px 0 6px;font-size:15px}.hb h4{margin:10px 0 4px;font-size:13.5px}
.hstep.off{opacity:.45;pointer-events:none}
.hx,.card .hx{margin:4px 0 8px;border:0;background:none;box-shadow:none;padding:0}.hx>summary{cursor:pointer;color:var(--teal);font-size:12.5px;list-style:none}.hx>summary::-webkit-details-marker{display:none}
.hx>summary:before{content:"\\25B8  "}.hx[open]>summary:before{content:"\\25BE  "}.hxb{font-size:13px;line-height:1.55;color:var(--fg);
background:color-mix(in srgb,var(--teal) 6%,transparent);border-radius:8px;padding:6px 12px;margin-top:4px}
.hpgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:12px 18px;margin:6px 0}
.hpf{margin:0}.hpf figcaption{font-size:13px;font-weight:600;margin-bottom:2px}
.hpch .rev{stroke:var(--red);stroke-dasharray:6 4;stroke-width:1.5}.hpch .hl-t{fill:var(--red);font-size:11px}
.hpch .hot{fill:var(--amb);stroke:var(--card);stroke-width:1}.hpch .mk-t{fill:var(--fg);font-size:11.5px;font-weight:600;paint-order:stroke;stroke:var(--card);stroke-width:3px}
.ht{border-collapse:collapse;font-size:12.5px;width:100%}.ht th,.ht td{padding:3px 6px;border-top:1px solid var(--line);text-align:left;
font-variant-numeric:tabular-nums}.ht th{color:var(--mut);font-weight:500}.ht tr.hl td{background:color-mix(in srgb,var(--amb) 14%,transparent)}
.cks{list-style:none;padding:0;margin:0;font-size:13px}.ck{display:flex;gap:8px;padding:3px 0}.cm{width:16px;flex:none;font-weight:700;text-align:center}
.ck.ck-ok .cm{color:var(--grn)}.ck.ck-bad .cm{color:var(--red)}.ck.ck-bad{color:var(--red)}.ck.ck-wait .cm{color:var(--amb)}
.hopts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:10px}
.hopt{display:block;border:1.5px solid var(--line);border-radius:10px;padding:10px 12px;cursor:pointer;position:relative}
.hopt input{position:absolute;top:12px;right:12px}.hopt:has(input:checked){border-color:var(--teal);background:color-mix(in srgb,var(--teal) 8%,transparent)}
.hopt.dis{opacity:.55;cursor:not-allowed}.ho-t{display:block;font-weight:650;font-size:14px}.ho-s{display:block;font-size:12.5px;color:var(--mut);margin:2px 0}
.ho-w{display:block;font-size:12px;color:var(--amb)}
.hflow textarea{width:100%;box-sizing:border-box;font:inherit;font-size:13.5px;padding:8px;border-radius:8px;border:1px solid var(--line);
background:var(--card);color:var(--fg)}.hr-confirm{font:inherit;padding:3px 6px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg)}
.hr-btns{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}.hr-res{font-size:13px}.hr-res pre{white-space:pre-wrap;font-size:12px;max-height:280px;overflow:auto}
.hr-chkrow{margin:10px 0 2px 40px}.hrecs{font-size:13px;padding-left:18px}.hrecs li{margin:6px 0}
.hpch .hot.sm{stroke-width:.3}.hpch .xspan{fill:var(--red);opacity:.13}.hpch .vl{stroke:var(--mut);stroke-dasharray:3 3;stroke-width:1}
.hpch .vl-t{fill:var(--mut);font-size:10.5px}.hpch .co{stroke:var(--card);stroke-width:1.5}
.hpch .co-t{fill:var(--fg);font-size:11.5px;font-weight:600;paint-order:stroke;stroke:var(--card);stroke-width:3px}
.hpch .nt{fill:var(--fg);font-size:11px;paint-order:stroke;stroke:var(--card);stroke-width:3px}
.ht.xv td:first-child{color:var(--mut);white-space:nowrap}.zt{margin:8px 0 0}
.xpick{display:flex;flex-wrap:wrap;gap:10px 14px;align-items:flex-end;margin:8px 0}.xpick label{display:flex;flex-direction:column;font-size:12px;color:var(--mut);gap:3px}
.xpick select,.xpick input[type=number]{font:inherit;font-size:13.5px;padding:5px 8px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--fg);min-width:90px}
.xpick .x-fr{flex-direction:row;align-items:center;gap:5px}.x-res{margin-top:10px}.xh{margin:6px 0 2px;font-size:15px}
.xruns{display:flex;flex-wrap:wrap;gap:6px}.xrun{font:inherit;font-size:12px;padding:3px 9px;border-radius:999px;border:1px solid var(--line);
background:var(--card);color:var(--fg);cursor:pointer}.xrun.on{border-color:var(--teal);background:color-mix(in srgb,var(--teal) 12%,transparent)}
.x-link{font-size:12px;margin-left:8px;color:var(--teal);text-decoration:none}
"""

JS = r"""<script>
(function(){
// Held ladders: the step-by-step decision. Each .hflow carries its target in data-hr; the choice, the note and the
// confirmation enable the next step; the button posts to /api/campaign-review (this machine's mission control server),
// which runs the campaign's own bin/ed review-hold on its host. While a decision is being prepared the page does not
// swap in new content (window.MC_BUSY), so nothing you chose or typed is lost.
var S=window.MC_SEND||{};
var WORDS={admit:'count the result',keep:'keep it held',exclude:'drop this direction (cannot be undone)',revoke:'withdraw the admission'};
function flows(){return [].slice.call(document.querySelectorAll('.hflow'));}
function st(f){var d={};try{d=JSON.parse(f.getAttribute('data-hr'));}catch(_){}var r=f.querySelector('input[type=radio]:checked');
 var ta=f.querySelector('textarea'),cf=f.querySelector('.hr-confirm');
 return {d:d,choice:r?r.value:'',note:ta?ta.value.trim():'',confirm:cf?cf.value.trim():''};}
function paint(f){var s=st(f),steps=f.querySelectorAll('.hstep');
 var noteOk=s.note.length>=20,confOk=s.choice!=='exclude'||s.confirm===s.d.name;
 [].forEach.call(steps,function(x){var need=x.getAttribute('data-need');x.classList.toggle('off',(need==='choice'&&!s.choice)||(need==='note'&&!(s.choice&&noteOk&&confOk)));});
 var c=f.querySelector('.hr-conf');if(c)c.hidden=s.choice!=='exclude';
 var n=f.querySelector('.hr-count');if(n)n.textContent=s.note?(s.note.length<20?(20-s.note.length)+' more characters needed':s.note.length+' characters'):'';
 var sum=f.querySelector('.hr-sum');if(sum)sum.innerHTML=s.choice?('You are recording, as <b>'+esc(s.d.owner)+'</b>: <b>'+esc(WORDS[s.choice]||s.choice)+'</b> for '+
  esc(s.d.species||'')+' '+esc(s.d.name)+' at '+esc(s.d.energy)+' eV (trial '+esc(s.d.trial)+').'+(noteOk?' Your note: “'+esc(s.note)+'”':'')):'';
 var go=f.querySelector('.hr-go');if(go)go.disabled=!(s.choice&&noteOk&&confOk)||!S.token;
 if(!S.token&&s.choice){var r0=f.querySelector('.hr-res');if(r0&&!r0.innerHTML)r0.innerHTML='<p class="small warn-t">This copy is read-only: open the dashboard with <b>mctl</b> on your PC (or your phone through it) to record a decision.</p>';}
 window.MC_BUSY=flows().some(function(g){var t=st(g);return !!(t.note||(t.choice&&!g.classList.contains('hrev')));});}
function esc(x){return String(x==null?'':x).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function post(f,decision){var s=st(f),res=f.querySelector(decision==='check'&&f.querySelector('.hr-chkres')?'.hr-chkres':'.hr-res');
 if(!S.token){res.innerHTML='<p class="warn-t">This is a read-only copy. Open the dashboard with <b>mctl</b> on your PC (or your phone through it) to record a decision.</p>';return;}
 if(decision!=='check'&&decision==='exclude'&&!confirm('Drop '+s.d.name+' from the statistics? This cannot be undone.'))return;
 res.innerHTML='<p class="small mut">'+(decision==='check'?'Checking on the campaign’s host…':'Recording… (this takes up to a minute)')+'</p>';
 [].forEach.call(f.querySelectorAll('button'),function(b){b.disabled=true;});
 fetch('/api/campaign-review',{method:'POST',headers:{'Content-Type':'application/json','X-MC-Token':S.token},
  body:JSON.stringify({campaign:s.d.campaign,cluster:s.d.cluster,energy:s.d.energy,trial:s.d.trial,decision:decision,note:s.note,confirm:decision==='revoke'?s.d.review_id:s.confirm,panel_key:decision==='admit'?s.d.panel_key:''})})
 .then(function(r){return r.json();}).then(function(j){
  var out=j.output?'<details class="hx"><summary>What the campaign answered</summary><pre>'+esc(j.output)+'</pre></details>':'';
  if(decision==='check'){res.innerHTML='<p class="small">'+esc(j.message||'')+'</p>'+(j.checks?'<ul class="cks">'+j.checks.map(function(c){
    var m=c.ok===true?['ck-ok','✓']:c.ok===false?['ck-bad','✗']:['ck-wait','…'];return '<li class="ck '+m[0]+'"><span class="cm">'+m[1]+'</span><span>'+esc(c.text)+(c.detail?' <span class="small mut">— '+esc(c.detail)+'</span>':'')+'</span></li>';}).join('')+'</ul>':'')+out;}
  else if(j.ok){res.innerHTML='<p class="sentok">✓ '+esc(j.message||'Recorded.')+'</p>'+out;var ta=f.querySelector('textarea');if(ta)ta.value='';window.MC_BUSY=false;}
  else res.innerHTML='<p class="warn-t">'+esc(j.message||'It did not work.')+'</p>'+out;
 }).catch(function(e){res.innerHTML='<p class="warn-t">Could not reach mission control’s server: '+esc(e)+'</p>';})
 .finally(function(){[].forEach.call(f.querySelectorAll('button'),function(b){b.disabled=false;});paint(f);});}
document.addEventListener('change',function(e){var f=e.target.closest&&e.target.closest('.hflow');if(f)paint(f);});
document.addEventListener('input',function(e){var f=e.target.closest&&e.target.closest('.hflow');if(f)paint(f);});
document.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('.hflow button');if(!b)return;var f=b.closest('.hflow');
 if(b.classList.contains('hr-go'))post(f,st(f).choice);else if(b.classList.contains('hr-chk'))post(f,'check');
 else if(b.classList.contains('hr-cancel')){[].forEach.call(f.querySelectorAll('input[type=radio]'),function(r){r.checked=false;});
  var ta=f.querySelector('textarea');if(ta)ta.value='';var cf=f.querySelector('.hr-confirm');if(cf)cf.value='';f.querySelector('.hr-res').innerHTML='';paint(f);}});
var prev=window.mcAfterSwap;window.mcAfterSwap=function(){if(prev)prev();flows().forEach(paint);};
flows().forEach(paint);
})();
(function(){
// Explore: build any finished run's evidence panel on the campaign's host (POST /api/campaign-trial, read-only).
// The result survives the page's periodic content swaps (kept in window.MC_EXPLORE and put back afterwards).
var S=window.MC_SEND||{},X=window.MC_EXPLORE||(window.MC_EXPLORE={});
function box(){return document.querySelector('.xpick');}
function esc(x){return String(x==null?'':x).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function fillE(b,want){var c=b.querySelector('.x-c'),e=b.querySelector('.x-e');if(!c||!e)return;var o=c.options[c.selectedIndex];
 var es=((o&&o.getAttribute('data-e'))||'').split(',').filter(Boolean);var cur=want||e.value;
 e.innerHTML=es.map(function(v){return '<option value="'+v+'">'+v+' eV</option>';}).join('');
 e.value=es.indexOf(String(cur))>=0?String(cur):(es.length?es[es.length-1]:'');}
function res(){return document.querySelector('.x-res');}
function load(opt){var b=box();if(!b)return;var r=res();
 if(!S.token){r.innerHTML='<p class="warn-t small">This copy is read-only: open the dashboard with <b>mctl</b> on your PC (or your phone through it) to build panels.</p>';return;}
 var body={campaign:b.getAttribute('data-camp'),cluster:+(opt.cluster||b.querySelector('.x-c').value||0),
  energy:+(opt.trial?0:(opt.energy||b.querySelector('.x-e').value||0)),trial:+(opt.trial||0),fresh:!!b.querySelector('.x-fresh').checked};
 if(!body.cluster){r.innerHTML='<p class="warn-t small">Pick a ladder first.</p>';return;}
 r.innerHTML='<p class="small mut">Building the panel on the campaign\u2019s host (usually 10\u201330 s)\u2026</p>';window.MC_BUSY=true;X.sel=body;
 fetch('/api/campaign-trial',{method:'POST',headers:{'Content-Type':'application/json','X-MC-Token':S.token},body:JSON.stringify(body)})
 .then(function(x){return x.json();}).then(function(j){var rr=res();if(!rr)return;rr.innerHTML=j.html||('<p class="warn-t small">'+esc(j.message||'No answer.')+'</p>');X.html=rr.innerHTML;})
 .catch(function(e){var rr=res();if(rr)rr.innerHTML='<p class="warn-t small">Could not reach mission control\u2019s server: '+esc(e)+'</p>';})
 .finally(function(){window.MC_BUSY=false;});}
function restore(){var b=box();if(!b)return;var c=b.querySelector('.x-c');
 if(X.sel&&c){c.value=String(X.sel.cluster);fillE(b,X.sel.energy);}else fillE(b);
 var r=res();if(r&&X.html&&!r.innerHTML)r.innerHTML=X.html;}
document.addEventListener('change',function(e){if(e.target.classList&&e.target.classList.contains('x-c'))fillE(box());});
document.addEventListener('click',function(e){var t=e.target;if(!t.closest)return;
 if(t.closest('.x-go')){var b=box(),tn=+(b.querySelector('.x-t').value||0);load(tn?{trial:tn,cluster:+b.querySelector('.x-c').value}:{});return;}
 var rb=t.closest('.xrun');if(rb){load({trial:+rb.getAttribute('data-xt'),cluster:(X.sel||{}).cluster});return;}
 var lk=t.closest('.x-link');if(lk){var b2=box();if(!b2)return;var c=b2.querySelector('.x-c');c.value=lk.getAttribute('data-xc');
  fillE(b2,lk.getAttribute('data-xe'));b2.querySelector('.x-t').value='';setTimeout(function(){load({});},50);}});
var prev=window.mcAfterSwap;window.mcAfterSwap=function(){if(prev)prev();restore();};
restore();
})();
</script>"""
