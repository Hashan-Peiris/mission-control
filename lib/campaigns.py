#!/usr/bin/env python3
"""Calculation campaigns: long production runs driven by their own controller (a ledger, a status file, a supervisor),
followed from mission control without opening a terminal.

campaigns.conf in the shared folder lists them, one line each (it is yours and never committed):

    name   host   workspace   [minutes]   [title ...]

On each collection, mission control reads every campaign whose refresh is due with ONE read-only call on its host:
lib/campaign_read.py, fed on stdin to `python3 -B - <workspace>`, runs the campaign's own exporter

    python3 -B <workspace>/tools/dashboard.py <workspace> --json

and adds a few human-readable notes (status/STATUS.md, status/ISSUES.md, the supervisor's log and summary, the report).
-B: Python writes no bytecode files into the workspace. Nothing is written on the cluster and nothing keeps running
there. The answer is kept in state/campaigns/<name>.json, how the read went in <name>.fetch.json, and the pages are
campaigns/<name>.html plus a card per campaign on the overview.
"""
import json
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import campaign_hold as HOLD  # noqa: E402  (v10 held ladders: evidence and decisions)

MC_DIR = os.environ.get("MC_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(MC_DIR, "campaigns.conf")
CDIR = os.path.join(MC_DIR, "state", "campaigns")
PAGES = os.path.join(MC_DIR, "campaigns")
MAX_BYTES = 20 * 1000 * 1000   # an answer bigger than this is refused (today's is about 30 kB)
NAME_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")
HOST_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
PATH_RX = re.compile(r"^/[^\s'\"`$\\;|&<>*?]{1,400}$")


def _int_env(name, default):
    try:
        return int(float(os.environ.get(name) or default))
    except ValueError:
        return default


EVERY = max(5, _int_env("CAMPAIGN_EVERY", 30))          # minutes between reads of a campaign (per line in campaigns.conf)
STALE_MIN = max(1, _int_env("CAMPAIGN_STALE_MIN", 15))  # controller heartbeat older than this: stale
NEVER = [w.lower() for w in os.environ.get("NEVER_CONTACT", "").split() if w]
EXCLUDE = [w.lower() for w in os.environ.get("EXCLUDE_HOSTS", "").split() if w]


def rjson(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def wjson(path, obj):
    tmp = "%s.tmp.%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def registry(path=CONF):
    """The campaigns in campaigns.conf, with any line mission control won't use explained in 'problems'."""
    out, problems = [], []
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return out, problems
    seen = set()
    for i, raw in enumerate(lines, 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        p = line.split()
        if len(p) < 3:
            problems.append("line %d: needs at least a name, a host and a workspace folder" % i)
            continue
        name, host, ws = p[0], p[1], p[2].rstrip("/") or "/"
        every, title = EVERY, ""
        rest = p[3:]
        if rest and re.match(r"^\d+$", rest[0]):
            every = max(5, int(rest[0]))
            rest = rest[1:]
        title = " ".join(rest)
        if not NAME_RX.match(name) or name in seen:
            problems.append("line %d: '%s' is not a usable name (letters, digits, . _ -, each name once)" % (i, name))
            continue
        hl = host.lower()
        if not HOST_RX.match(host) or any(w in hl for w in NEVER) or hl in EXCLUDE:
            problems.append("line %d: host '%s' can't be used (mission control never contacts it, or the name is not valid)" % (i, host))
            continue
        if not PATH_RX.match(ws):
            problems.append("line %d: the workspace must be an absolute path without spaces or shell characters" % i)
            continue
        seen.add(name)
        out.append({"name": name, "host": host, "workspace": ws, "every": every, "title": title})
    return out, problems


READER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "campaign_read.py")


def command(c):
    """The one read-only command run on the campaign's host, and the script it reads on stdin: lib/campaign_read.py runs
    the campaign's own exporter (tools/dashboard.py <workspace> --json) and adds a few notes files, in the same call."""
    return READER, ["python3", "-B", "-", c["workspace"]]


def fetch_meta(name):
    return rjson(os.path.join(CDIR, name + ".fetch.json"), {}) or {}


def due(c, now=None):
    now = now or time.time()
    m = fetch_meta(c["name"])
    if not m.get("t"):
        return True
    try:   # a decision was just sent from the page (server.py writes <name>.reread): read it on the next collection
        if os.path.getmtime(os.path.join(CDIR, c["name"] + ".reread")) > float(m["t"]):
            return True
    except OSError:
        pass
    wait = c["every"] * 60 if m.get("ok") else min(c["every"], 10) * 60   # a failed read is retried sooner
    return now - float(m["t"]) >= wait - 45


def cmd_plan():
    """For mctl collect: one line per campaign due for a read, tab-separated: name, host, the file to feed on stdin,
    then the command's words."""
    for c in registry()[0]:
        if due(c):
            stdin, argv = command(c)
            print("\t".join([c["name"], c["host"], stdin] + argv))


def cmd_review(args):
    """For mctl campaign-review NAME CLUSTER ENERGY TRIAL DECISION NOTEFILE [CONFIRM]: prints the campaign's host on the
    first line, then the script to run there (lib/campaign_hold.review_script checks every value)."""
    if len(args) < 6:
        sys.stderr.write("usage: mctl campaign-review NAME CLUSTER ENERGY TRIAL DECISION NOTEFILE [CONFIRM]\n")
        return 2
    name, cluster, energy, trial, decision, notefile = args[:6]
    confirm = args[6] if len(args) > 6 else ""
    panel_key = args[7] if len(args) > 7 else ""
    c = next((x for x in registry()[0] if x["name"] == name), None)
    if c is None:
        sys.stderr.write("No campaign named %s in campaigns.conf.\n" % name)
        return 2
    # A registered reader can still be a different campaign or host. Only one explicit destination is authorized for
    # the scientific review command: MC_REVIEW_TARGET (config.env), as host:workspace. Unset or empty: every decision
    # is refused. The Explore tab's "panel" action is read-only (it records nothing), so every campaign in
    # campaigns.conf may use it (Hashan Peiris, 2026-12-15).
    target = os.environ.get("MC_REVIEW_TARGET", "").strip().rstrip("/")
    if decision != "panel" and (not target or "%s:%s" % (c["host"], c["workspace"]) != target):
        sys.stderr.write("Held decisions are allowed only for the campaign set in MC_REVIEW_TARGET; this campaign is read-only here. "
                         "Explore still works.\n")
        return 2
    try:
        note = open(notefile, encoding="utf-8").read() if notefile and notefile != "-" else ""
        script = HOLD.review_script(c, cluster, energy, trial, decision, note, confirm, panel_key)
    except (OSError, ValueError) as e:
        sys.stderr.write("%s\n" % e)
        return 2
    sys.stdout.write(c["host"] + "\n" + script)
    return 0


def _clean_err(text):
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return " | ".join(lines[-4:])[-500:]


def cmd_store(name, rc, outfile, errfile, secs):
    """Keep a campaign's answer if it is good; always record how the read went. A failed read keeps the last good data."""
    if not NAME_RX.match(name or ""):
        return 2
    os.makedirs(CDIR, exist_ok=True)
    prev = fetch_meta(name)
    meta = {"t": time.time(), "rc": int(rc), "secs": int(secs or 0), "ok": False, "err": "", "bytes": 0,
            "last_ok": prev.get("last_ok")}
    try:
        meta["bytes"] = os.path.getsize(outfile)
    except OSError:
        pass
    err = ""
    try:
        err = open(errfile, encoding="utf-8", errors="replace").read()[-4000:]
    except OSError:
        pass
    doc = None
    if meta["bytes"] > MAX_BYTES:
        meta["err"] = "the answer was %d MB, more than mission control accepts" % (meta["bytes"] // 1000000)
    elif int(rc) != 0:
        meta["err"] = _clean_err(err) or "the command ended with code %s" % rc
        if int(rc) == 124:
            meta["err"] = "no answer within the time limit"
    else:
        try:
            with open(outfile, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            meta["err"] = "the answer is not valid JSON (%s)" % str(e)[:120]
        if doc is not None and not isinstance(doc, dict):
            meta["err"], doc = "the answer is not a JSON object", None
    if doc is not None:
        doc["_fetched"] = meta["t"]
        wjson(os.path.join(CDIR, name + ".json"), doc)
        meta["ok"], meta["last_ok"], meta["schema"] = True, meta["t"], str(doc.get("schema") or "")
    wjson(os.path.join(CDIR, name + ".fetch.json"), meta)
    return 0


def cmd_list():
    """mctl campaigns: what is configured and how the last read went."""
    cs, problems = registry()
    if not cs and not problems:
        print("No campaigns. Add one line per campaign to %s (see campaigns.example.conf)." % CONF)
        return
    now = time.time()
    for c in cs:
        m = fetch_meta(c["name"])
        if not m.get("t"):
            st = "not read yet"
        elif m.get("ok"):
            st = "read %d min ago (%d kB, %d s)" % ((now - m["t"]) / 60, m.get("bytes", 0) // 1000, m.get("secs", 0))
        else:
            st = "last read FAILED %d min ago: %s" % ((now - m["t"]) / 60, m.get("err") or "?")
            if m.get("last_ok"):
                st += " (showing data from %d min ago)" % ((now - m["last_ok"]) / 60)
        print("%-20s %-10s every %3d min   %s" % (c["name"], c["host"], c["every"], st))
    for p in problems:
        print("campaigns.conf %s" % p)


# ---------------------------------------------------------------- what the pages show
# One colour per species, in the campaign's own species order, used the same way on every chart and table.
# Status colours (green, amber, red) are only ever used for status.
SP_VARS = ["--sky", "--orange", "--teal", "--pink", "--gold", "--violet", "--lime", "--slate"]


def sp_color(i):
    return "var(%s)" % SP_VARS[i % len(SP_VARS)]


def fnum(v, d=1):
    try:
        return ("%." + str(d) + "f") % float(v)
    except (TypeError, ValueError):
        return "?"


def fint(v):
    try:
        return "{:,}".format(int(round(float(v))))
    except (TypeError, ValueError):
        return "?"


def nice_label(s):
    """rockfish_slurm -> Rockfish Slurm, RUNNING@x_gpu -> Running on X GPU (backend and state names from the controller)."""
    words = {"gpu": "GPU", "gpus": "GPUs", "cpu": "CPU", "slurm": "Slurm", "md": "MD"}
    return " ".join(words.get(w.lower(), w[:1].upper() + w[1:]) for w in re.split(r"[_\s]+", str(s or "")) if w)


def state_word(s):
    return str(s or "").replace("_", " ").lower()


def heartbeat(doc, M):
    """When the controller last wrote its status, on the host's clock, and how old it was when the campaign was read."""
    st = doc.get("status") or {}
    gen = doc.get("generated") or doc.get("_host_time")
    hb = None
    up = st.get("updated")
    if isinstance(up, (int, float)):
        hb = float(up)
    elif isinstance(up, str) and up.strip():
        if doc.get("_host_utcoffset") is not None:   # the host said which time zone its clock is in
            m = re.match(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::(\d\d))?", up.strip())
            if m and not re.search(r"(Z|[+-]\d\d:?\d\d)$", up.strip()):
                import calendar
                hb = calendar.timegm(tuple(int(m.group(i) or 0) for i in range(1, 7)) + (0, 0, 0)) - float(doc["_host_utcoffset"])
        if hb is None:
            hb = M.iso_epoch(up)   # no zone given: the cluster's local time (US Eastern, like DISPLAY_TZ)
    if hb is None and doc.get("_status_mtime"):
        hb = float(doc["_status_mtime"])
    age = (float(gen) - hb) if (hb and gen) else None
    return hb, age


def look_info(st, ps_target):
    sp = st.get("stopping") or {}
    looks = [int(x) for x in sp.get("looks_per_species") or [] if isinstance(x, (int, float))]
    li = st.get("look_index")
    li = int(li) if isinstance(li, (int, float)) else None
    target = st.get("target_per_species") or ps_target
    nxt = looks[li + 1] if (li is not None and li + 1 < len(looks)) else None
    return {"looks": looks, "index": li, "target": int(target) if target else None, "next": nxt,
            "hw": sp.get("ci_halfwidth_eV"), "level": sp.get("ci_level"), "max": sp.get("max_ladders_per_species"),
            "mode": sp.get("mode"), "on_hold": sp.get("on_hold_at_look")}


def species_rows(doc, look):
    """Per species: progress to the look, Ed with both intervals, half-width against the target, and a rough count of
    ladders the target would need at today's spread (n x (half-width / target)^2)."""
    ps = doc.get("per_species") or {}
    stats = ((doc.get("status") or {}).get("statistics") or {}).get("species") or {}
    lad = doc.get("ladders") or []
    by_id = {l.get("id"): l for l in lad if isinstance(l, dict)}
    rows = []
    for i, name in enumerate(doc.get("species") or list(ps)):
        p = ps.get(name) or {}
        boot = p.get("controller_bootstrap95_eV")
        boot = boot if isinstance(boot, list) and len(boot) == 2 and None not in boot else None
        hw_c = (boot[1] - boot[0]) / 2.0 if boot else None
        target = look.get("hw")
        need = None
        run = p.get("running_mean") or []
        n = run[-1]["n"] if run else 0
        if hw_c and target and n:
            need = int(math.ceil(n * (hw_c / float(target)) ** 2))
        ids = p.get("look_ids") or []
        cells = []
        for cid in ids:
            l = by_id.get(cid) or {}
            cells.append({"id": cid, "status": l.get("status"), "outcome": l.get("outcome"), "ed": l.get("ed"), "trace": l.get("trace") or ""})
        beyond = [l for l in lad if l.get("species") == name and l.get("id") not in set(ids)]
        sts = stats.get(name) or {}
        rows.append({"name": name, "i": i, "color": sp_color(i), "closed": p.get("closed"), "open": p.get("open"), "holds": p.get("holds") or 0,
                     "look_closed": p.get("look_closed"), "cells": cells, "beyond": len(beyond),
                     "beyond_open": sum(1 for l in beyond if l.get("status") != "CLOSED"),
                     "mean": p.get("mean_eV"), "t95": p.get("t95_halfwidth_eV"), "boot": boot, "hw": hw_c, "n": n, "need": need,
                     "values": [v for v in p.get("ed_values_eV") or [] if isinstance(v, (int, float))],
                     "held": [{"id": l.get("id"), "lower": l.get("lower")} for l in lad if l.get("species") == name and l.get("outcome") == "HOLD"],
                     "running_mean": p.get("running_mean") or [], "running_mean_curve": p.get("running_mean_curve") or [],
                     "stat_holds": sts.get("holds") or [],
                     "pmean": p.get("provisional_mean_eV"), "phw": p.get("provisional_t95_halfwidth_eV"),
                     "left_out": p.get("left_out") or [],
                     "complete": sts.get("complete_uncensored")})
    return rows


def health(c, doc, meta, M):
    """The campaign's items: what needs you, worst first. Each is (sev, title, detail)."""
    items = []
    now = M.NOW
    st = doc.get("status") or {}
    if meta.get("t") and not meta.get("ok"):
        when = M.hm(meta.get("last_ok")) if meta.get("last_ok") else ""
        items.append(("amber", "The last read failed (%s)" % M.ago(meta["t"]),
                      "%s.%s" % (meta.get("err") or "no reason given", (" Showing what it said at %s." % when) if when else "")))
    fetched = doc.get("_fetched")
    if fetched and now - fetched > (c["every"] + 2 * M.CFG["interval"] + 10) * 60:
        items.append(("amber", "Campaign data is %s old" % M.dur(now - fetched),
                      "It is read every %d min. The collector may not reach %s right now." % (c["every"], c["host"])))
    state = str(st.get("state") or "").upper()
    if st.get("terminal"):
        items.append(("info", "The campaign has finished (%s)" % state_word(st.get("terminal")), ""))
    elif st.get("auto_pause") or "PAUSE" in state:
        items.append(("red" if st.get("auto_pause") else "amber", "Campaign paused%s" % (": %s" % st["auto_pause"] if st.get("auto_pause") else ""),
                      "The controller is not starting new work until the pause is lifted."))
    elif state and state != "RUNNING":
        items.append(("amber", "Campaign state: %s" % state_word(state), ""))
    if st.get("stop_file"):
        items.append(("amber", "A stop file is present in the workspace", "The controller will stop."))
    elif st.get("pause_file") and "PAUSE" not in state:
        items.append(("amber", "A pause file is present in the workspace", ""))
    hb, age = heartbeat(doc, M)
    if age is not None and state == "RUNNING" and not st.get("terminal") and age > STALE_MIN * 60:
        items.append(("red" if age > 4 * STALE_MIN * 60 else "amber", "Controller heartbeat %s old" % M.dur(age),
                      "status.json was last written at %s, %s before the campaign was read. The controller may have stopped (pid %s)."
                      % (M.hm(hb), M.dur(age), st.get("controller_pid") or "?")))
    holds, auto = [], []
    for sp, s in (((st.get("statistics") or {}).get("species")) or {}).items():
        for h in s.get("holds") or []:
            # The controller (v10) adds "plain" (the reason in plain words) and "automatic" (the controller itself is
            # finishing the evidence or applying a recorded review rule; nothing is needed from you yet).
            if h.get("plain"):
                text = "%s %s at %s eV: %s" % (sp, h.get("cluster_id"), h.get("energy_eV"), str(h["plain"]).strip())
            else:
                text = "%s %s at %s eV (%s)." % (sp, h.get("cluster_id"), h.get("energy_eV"), state_word(h.get("reason")))
            if h.get("needs_person", not h.get("automatic")):
                holds.append(text)
            elif h.get("automatic"):
                auto.append(text)
    if holds:
        look = look_info(st, doc.get("look_target_per_species"))
        items.append(("amber", "%d held ladder%s need%s a decision" % (len(holds), "" if len(holds) == 1 else "s", "s" if len(holds) == 1 else ""),
                      " ".join(holds[:6]) + (" The stopping rule pauses at a stopping check while holds are open." if look.get("on_hold") == "pause" else "")))
    if auto:
        items.append(("info", "%d held ladder%s being checked automatically" % (len(auto), " is" if len(auto) == 1 else "s are"),
                      " ".join(auto[:6])))
    aud = (st.get("outcome_diagnostics") or {}).get("early_stop_audit") or {}
    if aud.get("misses") or aud.get("qualified_misses"):
        items.append(("amber", "Early-stop audit: %s miss%s" % (aud.get("misses") or aud.get("qualified_misses"), "" if (aud.get("misses") or 0) == 1 else "es"),
                      "An early negative was positive when run to the end. %s audited, %s pending." % (aud.get("audited_final", "?"), aud.get("pending", "?"))))
    used, cap = st.get("gpu_hours_used"), st.get("gpu_hours_cap")
    if isinstance(used, (int, float)) and isinstance(cap, (int, float)) and cap > 0 and used / cap >= 0.75:
        items.append(("amber" if used / cap >= 0.9 else "info", "GPU-hours at %d%% of the cap" % (100 * used / cap), "%s of %s GPU-hours used." % (fint(used), fint(cap))))
    disk = st.get("free_disk_GB")
    if isinstance(disk, (int, float)) and disk < 100:
        items.append(("amber", "Only %d GB free on the campaign disk" % disk, ""))
    order = {"red": 0, "amber": 1, "info": 2}
    items.sort(key=lambda x: order.get(x[0], 3))
    return items


def view(c, M):
    """Everything the overview card, the top bar and the page need for one campaign."""
    doc = rjson(os.path.join(CDIR, c["name"] + ".json"), None)
    meta = fetch_meta(c["name"])
    v = {"c": c, "name": c["name"], "meta": meta, "doc": doc, "title": c["title"] or c["name"]}
    if not isinstance(doc, dict):
        v["items"] = [("amber" if meta.get("t") else "info", "No data yet" if not meta.get("t") else "Couldn’t read the campaign",
                       meta.get("err") or "The collector reads it on its next cycle.")]
        v["sev"] = "amber" if meta.get("t") else "ok"
        return v
    st = doc.get("status") or {}
    v["known"] = bool(doc.get("per_species") is not None and isinstance(doc.get("ladders"), list))
    v["title"] = c["title"] or st.get("campaign") or c["name"]
    v["items"] = health(c, doc, meta, M)
    v["sev"] = "red" if any(x[0] == "red" for x in v["items"]) else ("amber" if any(x[0] == "amber" for x in v["items"]) else "ok")
    v["look"] = look_info(st, doc.get("look_target_per_species"))
    v["rows"] = species_rows(doc, v["look"]) if v["known"] else []
    v["hb"] = heartbeat(doc, M)
    return v


def state_pill(v):
    st = (v.get("doc") or {}).get("status") or {}
    s = str(st.get("state") or "").upper()
    if not s:
        return '<span class="pill neu">no data</span>'
    if st.get("terminal"):
        return '<span class="pill neu">finished</span>'
    cls = "ok" if s == "RUNNING" else ("warn" if "PAUSE" in s or "HOLD" in s else "neu")
    return '<span class="pill %s">%s</span>' % (cls, state_word(s))


def look_text(v):
    lk = v.get("look") or {}
    if lk.get("index") is None or not lk.get("looks"):
        return ""
    return "Look %d of %d" % (lk["index"] + 1, len(lk["looks"]))


def cells_html(r, M, small=False):
    """One square per ladder in the current look, in cluster-id order: filled when closed, amber when held, outlined while
    it runs, dotted while it is being prepared."""
    o = []
    for x in r["cells"]:
        s, out = x.get("status"), x.get("outcome")
        if s == "CLOSED" and out == "HOLD":
            cls, what = "held", "held"
        elif s == "CLOSED":
            cls, what = "done", "closed, Ed %s eV" % x.get("ed")
        elif s in ("ADMITTED", "RUNNING", "LADDER"):
            last = re.findall(r"(\d+)\S*$", x.get("trace") or "")
            cls, what = "run", "running%s" % (" at %s eV" % last[0] if last else "")
        elif s:
            cls, what = "prep", state_word(s)
        else:
            cls, what = "none", "not created yet"
        o.append('<i class="lc %s" title="c%05d: %s"></i>' % (cls, x["id"] if isinstance(x.get("id"), int) else 0, M.esc(what)))
    return '<span class="lcs%s" style="--c:%s">%s</span>' % (" sm" if small else "", r["color"], "".join(o))


def ed_text(r):
    if r["mean"] is None and r.get("pmean") is not None:
        return "%s eV provisional (%d left out)" % (fnum(r["pmean"]), len(r.get("left_out") or []))
    if r["mean"] is None:
        return "mean unavailable"
    hw = (" ±%s" % fnum(r["hw"])) if r["hw"] is not None else ""
    return "%s%s eV" % (fnum(r["mean"]), hw)


def card_html(v, M):
    """The campaign's card on the overview: state, progress to the look, Ed so far, GPU-hours, and its worst item."""
    href = "campaigns/%s.html" % v["name"]
    sev = {"red": "red", "amber": "amber"}.get(v["sev"], "")
    o = ['<a class="ccard %s" href="%s"%s><div class="sh"><span class="cdia"></span><span class="sn" title="%s">%s</span>%s</div>' % (
        sev, M.esc(href), M.sec("o", "c:" + v["name"], "Campaign " + v["name"]), M.esc(v["title"]), M.esc(v["title"]), state_pill(v))]
    doc = v.get("doc")
    if isinstance(doc, dict) and v.get("known"):
        st = doc.get("status") or {}
        lk = v["look"]
        o.append('<div class="crows">')
        for r in v["rows"]:
            tgt = lk.get("target") or len(r["cells"]) or 0
            o.append('<div class="crow"><span class="spn" style="--c:%s">%s</span>%s<span class="cnum">%s/%s</span><span class="ced">%s</span></div>' % (
                r["color"], M.esc(r["name"]), cells_html(r, M, small=True) if tgt <= 40 else "", r["look_closed"] if r["look_closed"] is not None else "?", tgt, M.esc(ed_text(r))))
        o.append("</div>")
        meta = []
        lt = look_text(v)
        if lt:
            meta.append("%s%s" % (lt, (" · next %d/species" % lk["next"]) if lk.get("next") else ""))
        if lk.get("hw"):
            meta.append("target ±%s eV" % fnum(lk["hw"]))
        if isinstance(st.get("gpu_hours_used"), (int, float)):
            meta.append("<b>%s</b>%s GPU-h" % (fint(st["gpu_hours_used"]), (" / %s" % fint(st["gpu_hours_cap"])) if st.get("gpu_hours_cap") else ""))
        rb = doc.get("running_by_backend") or {}
        if rb:
            meta.append("<b>%d</b> running" % sum(x for x in rb.values() if isinstance(x, (int, float))))
        o.append('<div class="meta"><span class="facts">%s</span></div>' % " · ".join(meta))
    top = next((x for x in v.get("items") or [] if x[0] in ("red", "amber")), None)
    reds = sum(1 for x in v.get("items") or [] if x[0] == "red")
    ambers = sum(1 for x in v.get("items") or [] if x[0] == "amber")
    if top:
        o.append('<div class="topf %s" title="%s">%s%s</div>' % (top[0], M.esc(top[2]), M.esc(top[1]),
                 (' <span class="mut">+%d more</span>' % (reds + ambers - 1)) if reds + ambers > 1 else ""))
    when = doc.get("_fetched") if isinstance(doc, dict) else None
    o.append('<div class="cfoot">%s</div></a>' % M.esc(("read %s · every %d min" % (M.ago(when), v["c"]["every"])) if when else "not read yet"))
    return "".join(o)


# ---------------------------------------------------------------- charts (inline SVG, coloured by the page's CSS variables)
def nice_ticks(lo, hi, n=5):
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / float(n)
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    t = math.floor(lo / step + 1e-9) * step
    out = [round(t, 10)]
    while out[-1] < hi - 1e-9:
        t += step
        out.append(round(t, 10))
    return out, step


def tick_label(t, step):
    return ("%d" % t) if step >= 1 and abs(t - round(t)) < 1e-9 else ("%g" % t)


def pair(fn, desk, *a, **kw):
    """The same chart drawn for a wide screen and for a phone, so its text stays readable on both (CSS shows one)."""
    d, m = fn(*a, W=desk, **kw), fn(*a, W=340, **kw)
    return ('<div class="chd">%s</div><div class="chm">%s</div>' % (d, m)) if d else ""


def svg_open(W, H, label):
    return ('<svg class="ch" viewBox="0 0 %d %d" role="img" aria-label="%s" preserveAspectRatio="xMidYMid meet">' % (W, H, label))


def ed_chart(rows, M, W=480):
    """Ed by species: every closed ladder as a dot (equal values stack), the mean as a line, the controller's 95% interval
    as a band, held ladders as open amber rings at their flagged energy."""
    vals = [v for r in rows for v in r["values"]] + [b for r in rows if r["boot"] for b in r["boot"]] + \
           [h["lower"] for r in rows for h in r["held"] if isinstance(h.get("lower"), (int, float))]
    if not vals:
        return ""
    lo, hi = min(vals), max(vals)
    pad = max(2.0, (hi - lo) * 0.08)
    lo, hi = lo - pad, hi + pad
    ticks, step = nice_ticks(lo, hi, 5 if W < 500 else 7)
    ticks = [t for t in ticks if lo <= t <= hi]
    L, R, T, B, RH = 36, 10, 6, 30, 44
    H = T + RH * len(rows) + B
    X = lambda v: L + (float(v) - lo) / (hi - lo) * (W - L - R)  # noqa: E731
    o = [svg_open(W, H, "Ed by species")]
    for t in ticks:
        o.append('<line x1="%.1f" x2="%.1f" y1="%d" y2="%d" class="gl"/><text x="%.1f" y="%d" class="tk" text-anchor="middle">%s</text>' % (
            X(t), X(t), T, H - B, X(t), H - B + 14, tick_label(t, step)))
    o.append('<text x="%d" y="%d" class="al" text-anchor="end">Ed (eV)</text>' % (W - R, H - 2))
    for i, r in enumerate(rows):
        y = T + RH * (i + 0.5)
        col = r["color"]
        o.append('<text x="2" y="%.1f" class="sl" style="fill:%s">%s</text>' % (y + 4, col, M.esc(r["name"])))
        if r["boot"]:
            o.append('<rect x="%.1f" y="%.1f" width="%.1f" height="18" rx="5" style="fill:%s" class="band"><title>%s controller 95%% interval %s to %s eV</title></rect>' % (
                X(r["boot"][0]), y - 9, max(2, X(r["boot"][1]) - X(r["boot"][0])), col, M.esc(r["name"]), fnum(r["boot"][0]), fnum(r["boot"][1])))
        seen = {}
        for v in sorted(r["values"]):
            k = seen.get(v, 0)
            seen[v] = k + 1
            dy = (0, -6, 6, -12, 12, -18, 18)[k] if k < 7 else 0
            o.append('<circle cx="%.1f" cy="%.1f" r="3.6" style="fill:%s" class="pt"/>' % (X(v), y + dy, col))
        for h in r["held"]:
            if isinstance(h.get("lower"), (int, float)):
                o.append('<circle cx="%.1f" cy="%.1f" r="4.6" class="held"><title>c%05d held at %s eV (not counted)</title></circle>' % (
                    X(h["lower"]), y, h.get("id") or 0, h["lower"]))
        if r["mean"] is not None:
            o.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" class="mean"><title>%s mean %s eV</title></line>' % (
                X(r["mean"]), X(r["mean"]), y - 13, y + 13, M.esc(r["name"]), fnum(r["mean"])))
        elif r.get("pmean") is not None:   # v10: a held ladder is left out; dashed so the hold stays visible
            o.append('<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f" class="mean pmean"><title>%s provisional mean %s eV: %d ladder(s) '
                     'left out (held or not yet a single value)</title></line>' % (
                         X(r["pmean"]), X(r["pmean"]), y - 13, y + 13, M.esc(r["name"]), fnum(r["pmean"]), len(r.get("left_out") or [])))
    o.append("</svg>")
    return "".join(o)


def line_chart(series, M, W=480, H=210, ylab="", ylog=False, hline=None, hlabel="", xtime=False, xlab="", ymin=None):
    """A small line chart. series: [{"name", "color", "pts": [(x, y), ...]}]."""
    pts = [(x, y) for s in series for x, y in s["pts"] if y is not None and (y > 0 or not ylog)]
    if len(pts) < 2:
        return ""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    if hline is not None:
        ys.append(hline)
    L, R, T, B = 40, 12, 10, 30
    x0, x1 = min(xs), max(xs)
    if x1 <= x0:
        x1 = x0 + 1
    if ylog:
        y0, y1 = 10 ** math.floor(math.log10(min(ys))), 10 ** math.ceil(math.log10(max(ys)))
        yt = [10 ** e for e in range(int(round(math.log10(y0))), int(round(math.log10(y1))) + 1)]
        yt = sorted(set(yt + [t * m for t in yt for m in (2, 5) if y0 <= t * m <= y1]))
        Y = lambda v: T + (math.log10(y1) - math.log10(v)) / (math.log10(y1) - math.log10(y0)) * (H - T - B)  # noqa: E731
        ylabf = lambda t: "%g" % t  # noqa: E731
    else:
        lo = min(ys) if ymin is None else ymin
        yt, ystep = nice_ticks(lo, max(ys) * 1.03 if max(ys) > 0 else 1, 5 if H >= 200 else 4)
        y0, y1 = yt[0], yt[-1]
        Y = lambda v: T + (y1 - v) / float(y1 - y0) * (H - T - B)  # noqa: E731
        ylabf = lambda t: tick_label(t, ystep) if abs(t) < 1e4 else fint(t)  # noqa: E731
    X = lambda v: L + (v - x0) / float(x1 - x0) * (W - L - R)  # noqa: E731
    o = [svg_open(W, H, ylab)]
    for t in yt:
        o.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="gl"/><text x="%d" y="%.1f" class="tk" text-anchor="end">%s</text>' % (
            L, W - R, Y(t), Y(t), L - 5, Y(t) + 4, ylabf(t)))
    if xtime:
        span = x1 - x0
        step = next(s for s in (900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800) if span / s <= 6)
        t = math.ceil(x0 / step) * step
        while t <= x1:
            lt = time.localtime(t)
            lab = time.strftime("%b %d" if (lt.tm_hour == 0 and lt.tm_min == 0) or step >= 86400 else "%H:%M", lt)
            o.append('<text x="%.1f" y="%d" class="tk" text-anchor="middle">%s</text>' % (X(t), H - B + 15, lab))
            t += step
    else:
        xt, xstep = nice_ticks(x0, x1, 5)
        if all(abs(v - round(v)) < 1e-9 for v in xs):   # counts: whole-number ticks only
            xstep = max(1, xstep)
            xt = [t for t in xt if abs(t - round(t)) < 1e-9]
        for t in [t for t in xt if x0 - 1e-9 <= t <= x1 + 1e-9]:
            o.append('<text x="%.1f" y="%d" class="tk" text-anchor="middle">%s</text>' % (X(t), H - B + 15, tick_label(t, xstep)))
    if xlab:
        o.append('<text x="%d" y="%d" class="al" text-anchor="end">%s</text>' % (W - R, H - 2, M.esc(xlab)))
    if hline is not None:
        o.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="tgt"/><text x="%d" y="%.1f" class="tl" text-anchor="end">%s</text>' % (
            L, W - R, Y(hline), Y(hline), W - R - 2, Y(hline) - 5, M.esc(hlabel)))
    for s in series:
        p = [(x, y) for x, y in s["pts"] if y is not None and (y > 0 or not ylog)]
        if not p:
            continue
        d = " ".join("%s%.1f,%.1f" % ("M" if i == 0 else "L", X(x), Y(y)) for i, (x, y) in enumerate(p))
        o.append('<path d="%s" class="ln" style="stroke:%s"/>' % (d, s["color"]))
        if len(p) <= 40:
            o.extend('<circle cx="%.1f" cy="%.1f" r="2.6" style="fill:%s"/>' % (X(x), Y(y), s["color"]) for x, y in p)
        x, y = p[-1]
        if s.get("name"):
            o.append('<text x="%.1f" y="%.1f" class="sl2" style="fill:%s" text-anchor="end">%s</text>' % (
                min(X(x), W - R) - 4, max(T + 11, Y(y) - 6), s["color"], M.esc(s["name"])))
    o.append("</svg>")
    return "".join(o)


def conv_chart(rows, M, W=480, target=None, xkey="closed_n", xlab="ladders closed", uid="c", ph=None):
    """Convergence, one panel per species on the same eV scale: running mean (line), its descriptive t-based 95% interval
    (band), the current mean (dashed), the target half-width around it (green), and the controller's 95% interval now
    (bracket at the right). The band before 4 ladders is clipped to the panel (at n = 2 the t interval is huge)."""
    ser = []
    for r in rows:
        trace = r.get("running_mean_curve") or r["running_mean"]
        if xkey == "closed_n":
            trace = [dict(p, closed_n=p.get("closed_n", p.get("n"))) for p in trace]
        pts = [p for p in trace if isinstance(p.get(xkey), (int, float)) and isinstance(p.get("mean"), (int, float))]
        ser.append((r, pts))
    if not any(len(p) >= 2 for _, p in ser):
        return ""
    x1 = max(max(p[xkey] for p in pts) for _, pts in ser if pts)
    x0 = 1
    if x1 <= x0:
        x1 = x0 + 1
    span = float(target or 1.0) * 1.6
    for r, pts in ser:
        if not pts:
            continue
        cur = pts[-1]["mean"]
        for p in pts:
            span = max(span, abs(p["mean"] - cur) * 1.12)
            if p.get("hw") and p.get("n", 0) >= 4:
                span = max(span, (abs(p["mean"] - cur) + p["hw"]) * 1.05)
        if r["boot"]:
            span = max(span, abs(r["boot"][0] - cur) * 1.1, abs(r["boot"][1] - cur) * 1.1)
    L, R, T, B, PH, GAP = 55, 64, 6, 28, ph or (104 if W < 500 else 112), 10
    H = T + len(ser) * PH + (len(ser) - 1) * GAP + B
    X = lambda v: L + (float(v) - x0) / (x1 - x0) * (W - L - R)  # noqa: E731
    o = [svg_open(W, H, "Running mean Ed (eV) against " + xlab)]
    o.append('<text class="yaxis" transform="translate(13 %.1f) rotate(-90)" text-anchor="middle">Running mean Ed (eV)</text>' % ((H - B) / 2.0))
    xt, xstep = nice_ticks(x0, x1, 6 if W >= 500 else 4)
    xt = [t for t in xt if x0 <= t <= x1 and abs(t - round(t)) < 1e-9]
    for k, (r, pts) in enumerate(ser):
        top = T + k * (PH + GAP)
        if not pts:
            o.append('<text x="%d" y="%d" class="sl" style="fill:%s">%s</text><text x="%d" y="%d" class="tk">no closed ladder yet</text>' % (
                L + 4, top + 14, r["color"], M.esc(r["name"]), L + 40, top + 14))
            continue
        cur = pts[-1]["mean"]
        y0, y1 = cur - span, cur + span
        Y = lambda v: top + (y1 - float(v)) / (y1 - y0) * PH  # noqa: E731
        cid = "cc-%s-%d-%d" % (re.sub(r"[^A-Za-z0-9]", "", uid), W, k)
        o.append('<clipPath id="%s"><rect x="%d" y="%d" width="%d" height="%d"/></clipPath>' % (cid, L, top, W - L - R, PH))
        o.append('<rect x="%d" y="%d" width="%d" height="%d" class="pfr"/>' % (L, top, W - L - R, PH))
        yt, ystep = nice_ticks(y0, y1, 3)
        for t in [t for t in yt if y0 < t < y1]:
            o.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="gl"/><text x="%d" y="%.1f" class="tk" text-anchor="end">%s</text>' % (
                L, W - R, Y(t), Y(t), L - 5, Y(t) + 4, tick_label(t, ystep)))
        g = ['<g clip-path="url(#%s)">' % cid]
        if target:
            g.append('<rect x="%d" y="%.1f" width="%d" height="%.1f" class="tzone"><title>target: \u00b1%s eV around the current mean</title></rect>' % (
                L, Y(cur + target), W - L - R, Y(cur - target) - Y(cur + target), fnum(target)))
        band = [p for p in pts if p.get("hw")]
        if len(band) >= 2:
            up = " ".join("%.1f,%.1f" % (X(p[xkey]), Y(p["mean"] + p["hw"])) for p in band)
            dn = " ".join("%.1f,%.1f" % (X(p[xkey]), Y(p["mean"] - p["hw"])) for p in reversed(band))
            g.append('<polygon points="%s %s" class="cband" style="fill:%s"/>' % (up, dn, r["color"]))
        g.append('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="cmean"/>' % (L, W - R, Y(cur), Y(cur)))
        # v10: points after a left-out (held) ladder are provisional: that part of the line is dashed, its dots hollow
        solid = [p for p in pts if not p.get("provisional")]
        dashed = ([solid[-1]] if solid else []) + [p for p in pts if p.get("provisional")]
        for part, extra in ((solid, ""), (dashed, ";stroke-dasharray:6 4")):
            if len(part) >= 2:
                d = " ".join("%s%.1f,%.1f" % ("M" if i == 0 else "L", X(p[xkey]), Y(p["mean"])) for i, p in enumerate(part))
                g.append('<path d="%s" class="ln" style="stroke:%s%s"/>' % (d, r["color"], extra))
        if len(pts) <= 60:
            g.extend(('<circle cx="%.1f" cy="%.1f" r="2.6" style="fill:var(--card);stroke:%s;stroke-width:1.4"><title>provisional: %d '
                      'ladder(s) left out</title></circle>' % (X(p[xkey]), Y(p["mean"]), r["color"], p.get("left_out") or 1))
                     if p.get("provisional") else
                     '<circle cx="%.1f" cy="%.1f" r="2.4" style="fill:%s"/>' % (X(p[xkey]), Y(p["mean"]), r["color"]) for p in pts)
        g.append("</g>")
        o.extend(g)
        if r["boot"]:   # the controller's interval now, beside the last point
            bx = X(pts[-1][xkey]) + 8
            o.append('<g class="cbr"><line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/><line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/>'
                     '<line x1="%.1f" x2="%.1f" y1="%.1f" y2="%.1f"/><title>controller 95%% interval now: %s to %s eV</title></g>' % (
                         bx, bx, max(top, Y(r["boot"][1])), min(top + PH, Y(r["boot"][0])), bx - 3, bx + 3, max(top, Y(r["boot"][1])),
                         max(top, Y(r["boot"][1])), bx - 3, bx + 3, min(top + PH, Y(r["boot"][0])), min(top + PH, Y(r["boot"][0])),
                         fnum(r["boot"][0]), fnum(r["boot"][1])))
        o.append('<text x="%d" y="%.1f" class="cml">%s eV%s</text>' % (W - R + 16, Y(cur) + 4, fnum(cur),
                                                                       "*" if pts[-1].get("provisional") else ""))
        o.append('<text x="%d" y="%d" class="sl" style="fill:%s">%s</text>' % (L + 6, top + 15, r["color"], M.esc(r["name"])))
        last_hw = pts[-1].get("hw")
        o.append('<text x="%d" y="%d" class="tk" text-anchor="end">n = %d%s</text>' % (
            W - R - 6, top + 14, pts[-1]["n"], (" \u00b7 t \u00b1%s" % fnum(last_hw)) if last_hw else ""))
    for t in xt:
        o.append('<text x="%.1f" y="%d" class="tk" text-anchor="middle">%s</text>' % (X(t), H - B + 15, tick_label(t, max(1, xstep))))
    o.append('<text x="%d" y="%d" class="al" text-anchor="end">%s</text>' % (W - R, H - 2, M.esc(xlab)))
    o.append("</svg>")
    return "".join(o)


T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
        2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


def t975(df):
    """Two-sided 95% Student t quantile for df >= 1 (table to 30, interpolated in 1/df; Cornish-Fisher above)."""
    if df is None or df < 1:
        return None
    if df <= 30:
        lo = int(math.floor(df))
        if lo == df or lo >= 30:
            return T975[lo - 1]
        a, b = T975[lo - 1], T975[lo]
        f = (1.0 / lo - 1.0 / df) / (1.0 / lo - 1.0 / (lo + 1))
        return a + (b - a) * f
    z = 1.959964
    return z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2) + \
        (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / (384 * df ** 3)


def species_values(r):
    """A species' counted Ed values in closing order, recovered from its running mean (n m_n - (n-1) m_(n-1)), so the
    pooled view counts exactly the ladders the per-species view counts."""
    out, prev = [], 0.0
    for p in r["running_mean"]:
        n, m = p.get("n"), p.get("mean")
        if not isinstance(n, int) or not isinstance(m, (int, float)) or n != len(out) + 1:
            return None
        out.append((p.get("t") or 0, round(n * m - (n - 1) * prev, 3)))
        prev = m
    return out


def pooled_series(rows):
    """Alloy-average Ed after each closed ladder of any species: the mean of the species means (equal weight per species,
    as in an equiatomic alloy), with a Welch t 95% half-width once every species has 2 ladders. x = directions completed."""
    seqs = []
    for r in rows:
        v = species_values(r)
        if v is None:
            return []
        seqs.append(v)
    events = sorted((t, k, val) for k, seq in enumerate(seqs) for t, val in seq)
    vals = [[] for _ in seqs]
    pts = []
    for i, (t, k, val) in enumerate(events, 1):
        vals[k].append(val)
        if not all(vals):
            continue
        means = [sum(v) / len(v) for v in vals]
        p = {"n": i, "mean": sum(means) / len(means), "hw": None}
        if all(len(v) >= 2 for v in vals):
            var = [sum((x - m) ** 2 for x in v) / (len(v) - 1) / len(v) for v, m in zip(vals, means)]   # s_i^2 / n_i
            se2 = sum(var) / len(var) ** 2
            den = sum((w / len(var) ** 2) ** 2 / (len(v) - 1) for w, v in zip(var, vals))
            df = (se2 ** 2 / den) if den > 0 else None
            tq = t975(df) if df else None
            if tq and se2 > 0:
                p["hw"], p["df"] = tq * math.sqrt(se2), df
        pts.append(p)
    return pts


def direction_count(rows, doc):
    """(counted ladders, distinct directions among them) from the read's `_directions`; None when unknown."""
    dirs = doc.get("_directions") if isinstance(doc.get("_directions"), dict) else None
    ids = [p.get("id") for r in rows for p in r["running_mean"]]
    if not dirs or not ids or any(str(i) not in dirs for i in ids):
        return None
    return len(ids), len({tuple(round(x, 5) for x in dirs[str(i)]) for i in ids})


def alloy_chart(rows, M, W=480, target=None, uid="c", xlab="directions completed, all species"):
    pts = pooled_series(rows)
    if len(pts) < 2:
        return ""
    fake = {"name": "All species", "color": "var(--fg)", "running_mean": pts, "boot": None}
    svg = conv_chart([fake], M, W=W, target=target, xkey="n", xlab=xlab, uid=uid + "-all", ph=170 if W >= 500 else 160)
    return svg.replace(">Running mean Ed (eV)</text>", ">Alloy-average Ed (eV)</text>", 1)


# ---------------------------------------------------------------- the campaign page
TRACE_RX = re.compile(r"(\d+(?:\.\d+)?)([A-Za-z!]*)(…?)")


def trace_html(tr, M):
    """10n 12n ... 34P: each energy coloured by what happened there (n negative, P positive, U unresolved, ! held,
    x extended, ... still running)."""
    if not tr:
        return '<span class="mut">no trial yet</span>'
    o = []
    for tok in tr.split():
        m = TRACE_RX.match(tok)
        if not m:
            o.append(M.esc(tok))
            continue
        e, f, run = m.groups()
        cls = "tp" if "P" in f else ("th" if "!" in f else ("tu" if "U" in f else ("tr" if run else "tn")))
        if "!" in f:
            cls = "th"
        f = f.replace("n", "")   # negative is the usual case: shown faint, without a mark
        o.append('<span class="%s">%s%s%s</span>' % (cls, M.esc(e), ('<sup>%s</sup>' % M.esc(f)) if f else "", "…" if run else ""))
    return " ".join(o)


def ladder_rows(doc, rows, M):
    col = {r["name"]: r["color"] for r in rows}
    out = []
    for l in doc.get("ladders") or []:
        s, outc = l.get("status"), l.get("outcome")
        if s == "CLOSED" and outc == "HOLD":
            grp, word, rank = "held", "held at %s eV" % l.get("lower"), 0
        elif s == "CLOSED":
            grp, word, rank = "closed", ("Ed %s eV" % l.get("ed")) if l.get("ed") is not None else state_word(outc or "closed"), 3
        elif s in ("ADMITTED", "RUNNING", "LADDER"):
            last = re.findall(r"(\d+)\S*$", l.get("trace") or "")
            grp, word, rank = "open", "running%s" % (" at %s eV" % last[0] if last else ""), 1
        else:
            grp, word, rank = "prep", state_word(s) or "?", 2
        out.append((rank, -(l.get("closed_t") or 0), l.get("id") or 0, grp, word, l))
    out.sort(key=lambda x: (x[0], x[1], x[2]))
    o = []
    for rank, _, cid, grp, word, l in out:
        when = (" · %s" % M.hm(l["closed_t"])) if l.get("closed_t") else ""
        role = ' <span class="kind">gate</span>' if l.get("role") == "gate" else ""
        if grp == "prep" and not l.get("trace"):
            word = "being prepared (%s)" % word
        last_e = [m.group(1) for tok in (l.get("trace") or "").split() if "\u2026" not in tok and (m := re.match(r"(\d+)", tok))]
        explore = ('<a class="x-link" href="#explore" data-xc="%d" data-xe="%s" title="Open this ladder in the Explore tab">explore</a>' % (
            cid, M.esc(str(l.get("lower") or last_e[-1]))) if last_e and isinstance(cid, int) else "")
        o.append('<div class="lrow2 g-%s" data-st="%s" data-sp="%s"><div class="lh2"><b class="mono">c%05d</b><span class="spn" style="--c:%s">%s</span>'
                 '<span class="lw %s">%s</span>%s<span class="mut small">%s</span>%s</div>%s</div>' % (
                     grp, grp, M.esc(l.get("species")), cid if isinstance(cid, int) else 0, col.get(l.get("species"), "var(--slate)"),
                     M.esc(l.get("species")), grp, M.esc(word), role, M.esc(when), explore,
                     ('<div class="ltr mono">%s</div>' % trace_html(l.get("trace"), M)) if l.get("trace") else ""))
    return "".join(o), {g: sum(1 for x in out if x[3] == g) for g in ("open", "held", "closed", "prep")}


def note_entries(text, keep=3):
    """A log of '## heading' entries: the newest few (the supervisor writes newest last)."""
    parts = re.split(r"(?m)^(?=#{1,3} )", text or "")
    parts = [p for p in parts if p.strip() and p.strip().count("\n") >= 1]   # a heading alone (the file's title) is not an entry
    return parts[-keep:][::-1], max(0, len(parts) - keep)


def page_html(v, nav, collected, M):
    c, doc = v["c"], v.get("doc") or {}
    st = doc.get("status") or {}
    rows = v.get("rows") or []
    reds = [x for x in v.get("items") or [] if x[0] == "red"]
    o = ['<!doctype html><html lang="en"><head>%s<title>%s%s · mission control</title><style>%s%s</style>%s</head><body class="cpage">' % (
        M.HEAD_META, ("(%d) " % len(reds)) if reds else "", M.esc(c["name"]), M.CSS, CAMP_CSS, M.hide_css())]
    o.append(M.appbar(nav, "campaign:" + c["name"], "campaigns", False, collected))
    o.append("<main>" + M.reds_json())
    o.append('<div id="hidden-bar" class="hbar" style="display:none"></div>')
    # header: what this is, how healthy, how fresh
    sub = []
    if st.get("campaign") and st["campaign"] != v["title"]:
        sub.append('<span class="mono">%s</span>' % M.esc(st["campaign"]))
    if doc.get("started_t"):
        sub.append("started %s" % M.esc(M.hm(doc["started_t"])))
    sub.append("on %s" % M.esc(c["host"]))
    if st.get("gate_mode"):
        sub.append("gate %s" % M.esc(state_word(st["gate_mode"])))
    fresh = []
    if doc.get("_fetched"):
        fresh.append("read %s, every %d min" % (M.ago(doc["_fetched"]), c["every"]))
    hb, age = v.get("hb") or (None, None)
    if age is not None:
        fresh.append("controller heartbeat %s before that" % M.dur(max(0, age)))
    o.append('<header><div><h1>%s</h1><p class="sub">%s</p><p class="sub">%s</p></div><div class="chips">%s</div></header>' % (
        M.esc(v["title"]), " · ".join(sub), M.esc(" · ".join(fresh)) if fresh else "not read yet", state_pill(v)))
    items = [x for x in v.get("items") or [] if x[0] in ("red", "amber")]
    infos = [x for x in v.get("items") or [] if x[0] == "info"]
    if items:
        flags = [dict(sev=sev, title=title, detail=detail, key="campaign-" + title, action="") for sev, title, detail in items]
        o.append(M.attention_html("c", flags, "".join(M.flag_html(f, bar=False, fold=len(flags) > 1) for f in flags)))
    else:
        o.append('<div class="quiet"><span class="dot"></span>Nothing needs you in this campaign right now.</div>')
    if infos:
        o.append("".join('<div class="flag info"><div class="t">%s</div>%s</div>' % (M.esc(t), ('<div class="d">%s</div>' % M.esc(d)) if d else "") for s, t, d in infos))
    if not v.get("known"):
        o.append('<section class="card"><h2>Campaign data</h2><p class="mut small">%s</p>%s</section>' % (
            "Mission control doesn’t know this campaign’s data layout (schema %s); its top-level fields are listed." % M.esc(doc.get("schema") or "?")
            if doc else "No data yet.", "<pre>%s</pre>" % M.esc(json.dumps({k: (val if not isinstance(val, (dict, list)) else "(%d items)" % len(val))
                                                                             for k, val in doc.items()}, indent=1)[:4000]) if doc else ""))
        o.append(notes_html(doc, c, M) if doc else "")
        o.append(foot_html(c, M) + "</main>%s%s%s%s</body></html>" % (M.HIDE_JS, M.REFRESH_JS, M.TOOLS_JS, CAMP_JS))
        return "".join(o)
    lad_html, counts = ladder_rows(doc, rows, M)
    nrun = sum(x for x in (doc.get("running_by_backend") or {}).values() if isinstance(x, (int, float)))
    held = (((doc.get("status") or {}).get("hold_review") or {}).get("holds") or [])
    tabs = [("overview", "Overview", ""), ("ladders", "Ladders", str(len(doc.get("ladders") or [])))]
    if held or ((doc.get("status") or {}).get("hold_review") or {}).get("records"):
        need = HOLD.needs_count(doc)
        tabs.append(("held", "Held", ("%d need you" % need) if need else str(len(held)) if held else ""))
    tabs += [("explore", "Explore", ""), ("compute", "Compute", str(nrun) if nrun else ""), ("notes", "Notes", "")]
    o.append('<nav class="ctabs" role="tablist" aria-label="Campaign views">%s</nav>' % "".join(
        '<a id="tab-%s" href="#%s" role="tab" aria-controls="%s" aria-selected="%s"%s>%s%s</a>' % (
            k, k, k, "true" if k == "overview" else "false", ' class="on"' if k == "overview" else ' tabindex="-1"', lab,
            (' <span class="tn2">%s</span>' % n) if n else "") for k, lab, n in tabs))
    bodies = {"overview": lambda: overview_html(v, doc, M), "ladders": lambda: ladders_html(doc, rows, lad_html, counts, M),
              "held": lambda: HOLD.held_html(c["name"], doc), "explore": lambda: HOLD.explore_html(c["name"], doc),
              "compute": lambda: compute_html(doc, rows, M),
              "notes": lambda: notes_html(doc, c, M)}
    panels = [(k, bodies[k]()) for k, _, _ in tabs]
    o.extend('<div id="%s" data-tab="%s" role="tabpanel" aria-labelledby="tab-%s" tabindex="0"%s>%s</div>' % (
        k, k, k, "" if k == "overview" else " hidden", body) for k, body in panels)
    o.append(foot_html(c, M) + "</main>%s%s%s%s%s</body></html>" % (M.HIDE_JS, M.REFRESH_JS, M.TOOLS_JS, CAMP_JS, HOLD.JS))
    return "".join(o)


def foot_html(c, M):
    return ('<footer><div>Read with one read-only call on %s when the refresh is due (every %d min): the campaign’s own '
            '<span class="mono">tools/dashboard.py --json</span> plus its notes files. Nothing is written in the workspace.</div>'
            '<div>Change the refresh or add a campaign in <span class="mono">campaigns.conf</span>; <span class="mono">mctl campaigns</span> '
            'shows how each read went.</div></footer>' % (M.esc(c["host"]), c["every"]))


def overview_html(v, doc, M):
    st = doc.get("status") or {}
    rows, lk = v["rows"], v["look"]
    o = ['<div class="cards">']
    tgt = lk.get("target")
    if tgt and rows:
        done = sum(min(int(r["look_closed"] or 0), tgt) for r in rows)
        o.append('<div class="m"><div class="l">%s</div><div class="v">%d / %d</div><div class="s">ladders closed, %d per species%s</div></div>' % (
            M.esc(look_text(v) or "This look"), done, tgt * len(rows), tgt, ("; next look %d" % lk["next"]) if lk.get("next") else ""))
    used, cap = st.get("gpu_hours_used"), st.get("gpu_hours_cap")
    if isinstance(used, (int, float)):
        o.append('<div class="m"><div class="l">GPU-hours</div><div class="v">%s</div><div class="s">%s</div></div>' % (
            fint(used), ("of %s cap (%d%%)" % (fint(cap), 100 * used / cap)) if cap else "no cap set"))
    rb = doc.get("running_by_backend") or {}
    if rb:
        o.append('<div class="m"><div class="l">Running now</div><div class="v">%d</div><div class="s">%s</div></div>' % (
            sum(x for x in rb.values() if isinstance(x, (int, float))), M.esc(" · ".join("%s %s" % (n, nice_label(k)) for k, n in sorted(rb.items())))))
    if doc.get("recoils_finished") is not None:
        o.append('<div class="m"><div class="l">Recoil trials</div><div class="v">%s</div><div class="s">finished · %s held · %s unresolved</div></div>' % (
            fint(doc["recoils_finished"]), fint(doc.get("recoils_held") or 0), fint(doc.get("recoils_unresolved") or 0)))
    o.append("</div>")
    # species: progress to the look, Ed with its intervals, half-width against the target
    o.append('<section class="card"%s><h2>Species <span class="h2n">%s</span></h2>' % (
        M.sec("c", "species", "Species"), M.esc(("look %d needs %d closed ladders each; target 95%% half-width ±%s eV" % (
            (lk["index"] or 0) + 1, tgt, fnum(lk["hw"]))) if tgt and lk.get("hw") else "")))
    for r in rows:
        prog = '%s<span class="cnum">%s/%s</span>' % (cells_html(r, M) if (tgt or 0) <= 40 else "", r["look_closed"] if r["look_closed"] is not None else "?", tgt or "?")
        extra = []
        if r["holds"]:
            extra.append('<span class="warn-t">%d held</span>' % r["holds"])
        if r["open"]:
            extra.append("%d open" % r["open"])
        if r["beyond"]:
            extra.append("%d more for the next look" % r["beyond"])
        if r["mean"] is not None:
            ed = '<b>%s eV</b> <span class="mut">mean of %d</span>' % (fnum(r["mean"]), r["n"])
            ivs = []
            if r["boot"]:
                ivs.append('<span title="The controller’s 95%% interval, the one its stopping rule uses">controller 95%%: %s–%s (±%s)</span>' % (
                    fnum(r["boot"][0]), fnum(r["boot"][1]), fnum(r["hw"])))
            else:
                ivs.append('<span class="mut" title="The controller gives no interval while a ladder of this species is held or incomplete">no controller interval yet%s</span>' % (
                    " (holds open)" if r["holds"] else ""))
            if r["t95"] is not None:
                ivs.append('<span class="mut" title="Descriptive t-based 95%% half-width of the mean (not the stopping rule)">t 95%%: ±%s</span>' % fnum(r["t95"]))
            ed += '<div class="small">%s</div>' % " · ".join(ivs)
        elif r.get("pmean") is not None:   # v10: a held ladder is left out of this mean until it is decided
            held = sum(1 for x in r.get("left_out") or [] if x.get("outcome") == "HOLD")
            ed = ('<b><i>%s eV</i></b> <span class="mut">provisional mean of %d point-valued ladders</span>'
                  '<div class="small mut">%d ladder%s left out%s%s</div>' % (fnum(r["pmean"]), r["n"], len(r["left_out"]), "" if len(r["left_out"]) == 1 else "s",
                                                         (" (%d held)" % held) if held else "",
                                                         (" · t 95%%: ±%s" % fnum(r["phw"])) if r.get("phw") is not None else ""))
        else:
            ed = '<span class="mut">mean unavailable</span>'
        meter = ""
        if r["hw"] is not None and lk.get("hw"):
            frac = min(1.0, float(lk["hw"]) / r["hw"]) if r["hw"] > 0 else 1.0
            meter = ('<div class="hwm" title="Controller half-width against the target: full bar = target reached"><div class="bar"><i class="%s" style="width:%d%%"></i></div>'
                     '<span class="small">±%s now, target ±%s%s</span></div>' % ("eff" if frac >= 1 else "", 100 * frac, fnum(r["hw"]), fnum(lk["hw"]),
                                                                               (' · <span class="mut" title="n × (half-width / target)²: a rough count, assuming the spread stays as it is">≈%d ladders at today’s spread</span>' % r["need"]) if r["need"] and frac < 1 else ""))
        o.append('<div class="spr"><div class="spa"><span class="spn big" style="--c:%s">%s</span><div class="spp">%s<div class="small mut">%s</div></div></div>'
                 '<div class="spb">%s%s</div></div>' % (r["color"], M.esc(r["name"]), prog, " · ".join(extra), ed, meter))
    o.append("</section>")
    chart = pair(ed_chart, 900, rows, M)
    if chart:
        o.append('<section class="card"%s><h2>Ed so far</h2>%s<div class="lgd small mut"><span><i class="lgd-pt"></i>closed ladder (first positive)</span>'
                 '<span><i class="lgd-mean"></i>mean</span><span><i class="lgd-band"></i>controller 95%% interval</span>%s</div></section>' % (
                     M.sec("c", "edchart", "Ed so far"), chart, '<span><i class="lgd-held"></i>held, not counted</span>' if any(r["held"] for r in rows) else ""))
    conv = pair(conv_chart, 900, rows, M, target=lk.get("hw"), uid=v["name"])
    dc = direction_count(rows, doc)
    repeats = bool(dc and dc[1] < dc[0])
    alloy = pair(alloy_chart, 900, rows, M, target=lk.get("hw"), uid=v["name"],
                 xlab="ladders closed, all species" if repeats else "directions completed, all species") if len(rows) > 1 else ""
    dtext = ("Each closed ladder is one recoil direction (%d ladders, %d distinct directions). " % dc) if dc and not repeats else \
        (("The %d closed ladders share %d distinct directions, so the axis counts ladders. " % dc) if dc else "Each closed ladder is one recoil direction. ")
    if conv:
        o.append('<section class="card"%s><h2>Convergence <span class="h2n">mean Ed after each closed ladder, in closing order</span></h2>%s'
                 '<div class="lgd small mut"><span><i class="lgd-ln"></i>running mean</span><span><i class="lgd-cband"></i>t-based 95%% interval (descriptive)</span>'
                 '<span><i class="lgd-cmean"></i>current mean</span>%s<span><i class="lgd-cbr"></i>controller 95%% interval now (stopping rule)</span>%s</div>'
                 '<p class="small mut">Every panel uses the same eV scale, so the band widths compare across species. Before 4 ladders the t interval is '
                 'very wide and is cut at the panel edge. Energies sit on a 2 eV grid and a ladder positive at the 10 eV floor counts as 10 eV, so both '
                 'intervals are approximate at small n.%s</p></section>' % (
                     M.sec("c", "convergence", "Convergence"), conv,
                     ('<span><i class="lgd-tz"></i>target \u00b1%s eV around the current mean</span>' % fnum(lk["hw"])) if lk.get("hw") else "",
                     ('<span><i class="lgd-pln"></i>provisional (*): one or more ladders have no usable point onset</span>'
                      if any(r.get("left_out") for r in rows) else ""),
                     (" " + M.esc(str(((st.get("subfloor") or {}).get("plain")) or "").strip())) if (st.get("subfloor") or {}).get("plain") else ""))
    if alloy:
        o.append('<section class="card"%s><h2>Alloy average <span class="h2n">equal weight per species</span></h2>%s'
                 '<p class="small mut">%sThe line is the mean of the '
                 'species means after each ladder of any species; the band is a Welch t 95%% interval from every species\u2019 spread, so the '
                 'species with the fewest ladders sets most of its width. The green zone is the per-species \u00b1%s eV target around the '
                 'current alloy mean, for reference only: the stopping rule works per species. Held ladders are left out, as in the species '
                 'means.</p></section>' % (M.sec("c", "alloy", "Alloy average"), alloy, M.esc(dtext), fnum(lk.get("hw") or 0)))
    return "".join(o)


def ladders_html(doc, rows, lad_html, counts, M):
    chips = [("all", "All", len(doc.get("ladders") or [])), ("open", "Running", counts["open"]), ("held", "Held", counts["held"]),
             ("prep", "Preparing", counts["prep"]), ("closed", "Closed", counts["closed"])]
    o = ['<section class="card"%s><div class="lfil">' % M.sec("c", "ladders", "Ladders")]
    o.append("".join('<button type="button" class="chip" data-f="%s">%s <span class="mut">%d</span></button>' % (k, lab, n) for k, lab, n in chips if n or k == "all"))
    o.append('<span class="lsep"></span>' + "".join('<button type="button" class="chip" data-s="%s"><span class="spn" style="--c:%s">%s</span></button>' % (
        M.esc(r["name"]), r["color"], M.esc(r["name"])) for r in rows))
    o.append('</div><div class="small mut tleg">Each trace lists the recoil energies tried (eV), in order: <span class="tn">faint</span> negative · '
             '<span class="tp">P</span> positive · <span class="tu">U</span> unresolved · <span class="th">!</span> held · '
             '<sup>x</sup> extended · <span class="tr">…</span> running now</div>')
    o.append('<div class="llist">%s</div><div class="empty lnone" hidden>No ladder matches.</div></section>' % lad_html)
    return "".join(o)


def compute_html(doc, rows, M):
    st = doc.get("status") or {}
    by_id = {l.get("id"): l for l in doc.get("ladders") or []}
    col = {r["name"]: r["color"] for r in rows}
    o = []
    ser = [(t, h) for t, h in (doc.get("gpu_hours_series") or []) if isinstance(t, (int, float)) and isinstance(h, (int, float))]
    used, cap = st.get("gpu_hours_used"), st.get("gpu_hours_cap")
    if len(ser) > 1:
        show_cap = isinstance(cap, (int, float)) and isinstance(used, (int, float)) and used >= 0.4 * cap
        ch = pair(line_chart, 900, [{"name": "", "color": "var(--teal)", "pts": ser}], M, H=200, ylab="GPU-hours", xtime=True, ymin=0,
                  hline=cap if show_cap else None, hlabel=("cap %s" % fint(cap)) if show_cap else "")
        per = (" · %s per finished recoil trial" % fnum(used / doc["recoils_finished"], 2)) if doc.get("recoils_finished") and isinstance(used, (int, float)) else ""
        o.append('<section class="card"%s><h2>GPU-hours <span class="h2n">%s%s%s</span></h2>%s</section>' % (
            M.sec("c", "gpuh", "GPU-hours"), fint(used), (" of %s (%d%%)" % (fint(cap), 100 * used / cap)) if cap and isinstance(used, (int, float)) else "", per, ch))
    run = st.get("running") or []
    if run:
        groups = {}
        for j in run:
            groups.setdefault(j.get("backend") or "?", []).append(j)
        o.append('<section class="card"%s><h2>Running now <span class="h2n">%d</span></h2>' % (M.sec("c", "running", "Running now"), len(run)))
        for b, js in sorted(groups.items()):
            o.append('<div class="bk"><b>%s</b> <span class="mut">%d</span></div>' % (M.esc(nice_label(b)), len(js)))
            for j in sorted(js, key=lambda j: -(j.get("hours") or 0)):
                # the run folder says which ladder and energy: runs/c00005_Ti/E036/seg2_x20_a1 (thermal jobs: runs/c00038_Ti/prep/thermal)
                m = re.search(r"/c(\d+)_([A-Za-z]+)/(?:E0*(\d+)|prep)\b", j.get("dir") or "")
                cid = int(m.group(1)) if m else (j.get("owner") if j.get("kind") == "thermal" else None)
                sp = m.group(2) if m else (by_id.get(cid) or {}).get("species")
                where = ("GPU %s" % str(j["gpu"]).replace("GPU-", "")[:8]) if j.get("gpu") else (("Slurm %s" % j["slurm"]) if j.get("slurm") else "")
                what = state_word(j.get("kind")) + ((" at %s eV" % m.group(3)) if m and m.group(3) else "")
                o.append('<div class="jrow"><span class="mono">%s</span><span>%s</span><span>%s</span><span class="mut small">%s</span><span class="jh">%s</span></div>' % (
                    ("c%05d" % cid) if isinstance(cid, int) else "?", ('<span class="spn" style="--c:%s">%s</span>' % (col.get(sp, "var(--slate)"), M.esc(sp))) if sp else "",
                    M.esc(what), M.esc(where), M.esc(M.dur((j.get("hours") or 0) * 3600))))
        o.append("</section>")
    jobs, cl = st.get("jobs") or {}, st.get("clusters") or {}
    if jobs or cl or st.get("free_disk_GB") is not None:
        o.append('<section class="card"%s><h2>Queue and ladders by state</h2><div class="grid2 flat">' % M.sec("c", "states", "Queue and ladders by state"))
        if jobs:
            o.append("<div><table><tr><th>Jobs</th><th></th></tr>%s</table></div>" % "".join(
                "<tr><td>%s</td><td>%s</td></tr>" % (M.esc(" on ".join([state_word(k.split("@")[0])] + [nice_label(x) for x in k.split("@")[1:]])), M.esc(n)) for k, n in sorted(jobs.items())))
        if cl:
            states = sorted({s for d in cl.values() for s in d})
            o.append("<div><table><tr><th>Ladders</th>%s</tr>%s</table></div>" % ("".join("<th>%s</th>" % M.esc(state_word(s)) for s in states), "".join(
                '<tr><td><span class="spn" style="--c:%s">%s</span></td>%s</tr>' % (col.get(sp, "var(--slate)"), M.esc(sp), "".join(
                    "<td>%s</td>" % M.esc(d.get(s, "")) for s in states)) for sp, d in cl.items())))
        o.append("</div>")
        if st.get("free_disk_GB") is not None:
            o.append('<p class="small mut">%s GB free on the campaign disk.</p>' % fint(st["free_disk_GB"]))
        o.append("</section>")
    return "".join(o) or '<div class="card empty">No compute data.</div>'


def notes_html(doc, c, M):
    st = doc.get("status") or {}
    notes = doc.get("_notes") or {}
    o = []
    sup = notes.get("design/SUPERVISOR_LOG.md")
    summ = notes.get("design/MORNING_SUMMARY.md")
    if sup or summ:
        o.append('<section class="card"%s><h2>Supervisor <span class="h2n">%s</span></h2>' % (
            M.sec("c", "supervisor", "Supervisor"), ("log written %s" % M.ago(sup["mtime"])) if sup else ""))
        if sup:
            ents, older = note_entries(sup.get("text"), 4)
            if ents:   # the newest entry in full, the few before it folded
                o.append('<div class="mb note first">%s</div>' % M.md(ents[0].strip()))
            if len(ents) > 1:
                o.append('<details class="sub2"><summary>%d earlier entr%s</summary>%s</details>' % (len(ents) - 1, "y" if len(ents) == 2 else "ies", "".join(
                    '<div class="mb note">%s</div>' % M.md(e.strip()) for e in ents[1:])))
            if older or sup.get("cut"):
                o.append('<p class="small mut">%s older entr%s in design/SUPERVISOR_LOG.md on %s.</p>' % (
                    "More" if sup.get("cut") else str(older), "ies" if (older != 1 or sup.get("cut")) else "y", M.esc(c["host"])))
        if summ:
            o.append('<details class="sub2"><summary>Morning summary <span class="mut small">%s</span></summary><div class="mb">%s</div></details>' % (
                M.esc(M.ago(summ["mtime"])), M.md(summ.get("text") or "")))
        o.append("</section>")
    iss = st.get("issues") or {}
    issf = notes.get("status/ISSUES.md")
    if iss or (issf and (issf.get("text") or "").strip()):
        o.append('<section class="card"%s><h2>Issues <span class="h2n">%d from the controller</span></h2>' % (M.sec("c", "issues", "Issues"), len(iss)))
        o.extend('<div class="dline"><b>%s</b> %s</div>' % (M.esc(k), M.esc(val)) for k, val in iss.items())
        if issf and (issf.get("text") or "").strip():
            o.append('<details class="sub2"><summary>status/ISSUES.md <span class="mut small">%s</span></summary><div class="mb">%s</div></details>' % (
                M.esc(M.ago(issf["mtime"])), M.md(issf["text"])))
        o.append("</section>")
    diag = doc.get("controller_diagnostics") or []
    od = st.get("outcome_diagnostics") or {}
    aud = od.get("early_stop_audit") or {}
    dev = st.get("protocol_deviations") or []
    if diag or aud or dev:
        o.append('<section class="card"%s><h2>Controller diagnostics</h2>' % M.sec("c", "diagnostics", "Controller diagnostics"))
        o.extend('<div class="dline">%s</div>' % M.esc(x) for x in diag)
        if aud:
            o.append('<div class="dline"><b>Early-stop audit</b> %s candidates · %s early negatives · %s audited to the end · %s pending · '
                     '<span class="%s">%s misses</span>%s</div>' % (
                         M.esc(aud.get("candidates", "?")), M.esc(aud.get("early_negatives", "?")), M.esc(aud.get("audited_final", "?")),
                         M.esc(aud.get("pending", "?")), "warn-t" if aud.get("misses") else "", M.esc(aud.get("misses", 0)),
                         (" · upper 95%% bound on the miss rate %s" % fnum(aud["upper_95"], 2)) if aud.get("upper_95") is not None else ""))
        if od.get("protocol_versions"):
            o.append('<div class="dline"><b>Protocol versions</b> %s</div>' % M.esc(" · ".join("%s: %s trials" % kv for kv in od["protocol_versions"].items())))
        if dev:
            o.append('<div class="dline"><b>Protocol deviations</b> %s</div>' % M.esc("; ".join(
                "%s = %s (default %s)" % (d.get("setting"), d.get("value"), d.get("default")) for d in dev)))
        o.append("</section>")
    prot = doc.get("protected_segments") or []
    if prot:
        ws = (doc.get("workspace") or c["workspace"]).rstrip("/") + "/"
        o.append('<section class="card"%s><h2>Protected runs <span class="h2n">%d kept in full (held, unresolved or flagged)</span></h2>%s</section>' % (
            M.sec("c", "protected", "Protected runs"), len(prot), "".join('<div class="mono small pth">%s</div>' % M.esc(p[len(ws):] if p.startswith(ws) else p) for p in prot)))
    for rel, lab in (("status/STATUS.md", "Controller status (status/STATUS.md)"), ("report/report.md", "Report (report/report.md)")):
        n = notes.get(rel)
        if n and (n.get("text") or "").strip():
            o.append('<details class="card"><summary>%s <span class="mut small">%s%s</span></summary><div class="mb">%s</div></details>' % (
                M.esc(lab), M.esc(M.ago(n["mtime"])), " · first part" if n.get("cut") else "", M.md(n["text"])))
    if not notes:
        o.append('<p class="small mut">The supervisor’s notes and the status, issues and report files show here once the collector reads them '
                 '(the next read after this version of mission control is in place).</p>')
    return "".join(o)


# ---------------------------------------------------------------- page furniture
CSS = """
.np.cp{border-radius:8px}.psep{width:1px;height:18px;background:var(--line);margin:0 4px;flex:none}
@media (max-width:640px){.sw>.hgrp{flex:none}}.cdia{width:9px;height:9px;border-radius:2px;transform:rotate(45deg);background:var(--grn);display:inline-block;flex:none}
.cdia.amber{background:var(--amb)}.cdia.red{background:var(--red)}.cdia.gray{background:var(--faint)}
.ccard{display:block;text-decoration:none;color:inherit;background:color-mix(in srgb,var(--teal) 7%,var(--card));border:1px solid color-mix(in srgb,var(--teal) 30%,transparent);
border-top:3px solid var(--teal);border-radius:12px;padding:12px 14px;box-shadow:var(--shadow);transition:border-color .15s,transform .15s}
.ccard:hover{border-color:var(--teal);transform:translateY(-1px)}.ccard.red{box-shadow:0 0 0 2px color-mix(in srgb,var(--rose) 60%,transparent)}
.ccard .sh{display:flex;align-items:center;gap:8px}.ccard .sn{font-weight:650;font-size:15px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:color-mix(in srgb,var(--teal) 70%,var(--fg))}
.ccard .meta{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:var(--mut)}.ccard .meta b{color:var(--fg);font-weight:600}
.crows{margin:8px 0 6px}.crow{display:flex;align-items:center;gap:8px;font-size:13px;margin:4px 0;min-width:0}
.spn{display:inline-flex;align-items:center;gap:5px;font-weight:600;color:color-mix(in srgb,var(--c) 78%,var(--fg));white-space:nowrap}
.spn:before{content:"";width:8px;height:8px;border-radius:50%;background:var(--c);flex:none}.crow .spn{width:36px;flex:none}
.cnum{font-variant-numeric:tabular-nums;color:var(--mut);font-size:12px;min-width:34px;margin-left:6px}.ced{margin-left:auto;font-variant-numeric:tabular-nums;white-space:nowrap}
.lcs{display:inline-flex;gap:3px;flex-wrap:wrap;vertical-align:middle}.lc{width:13px;height:13px;border-radius:3px;display:inline-block;border:1.5px solid var(--c);box-sizing:border-box}
.lcs.sm .lc{width:9px;height:9px;border-radius:2px;border-width:1.2px}
.lc.done{background:var(--c)}.lc.held{background:var(--amb);border-color:var(--amb)}.lc.run{background:color-mix(in srgb,var(--c) 25%,transparent)}
.lc.prep{border-style:dotted;opacity:.75}.lc.none{border-color:var(--line)}
.cfoot{font-size:11.5px;color:var(--faint);margin-top:6px}.topf.info{color:var(--mut)}
.ctabs{display:flex;gap:2px;border-bottom:1px solid var(--line);margin:2px 0 14px;overflow-x:auto;scrollbar-width:none;position:sticky;top:var(--abh,48px);z-index:10;
background:var(--bg)}.ctabs::-webkit-scrollbar{display:none}
.ctabs a{padding:9px 14px 8px;font-size:14px;color:var(--mut);text-decoration:none;border-bottom:2px solid transparent;white-space:nowrap}
.ctabs a:hover{color:var(--fg)}.ctabs a.on{color:var(--fg);border-bottom-color:var(--teal);font-weight:600}.tn2{font-size:11.5px;color:var(--faint);font-weight:500}
.cpage{background:radial-gradient(900px 340px at 50% -150px,color-mix(in srgb,var(--teal) 20%,transparent),transparent 72%) no-repeat,var(--bg)}
.cpage header>.chips{flex:0 0 auto}
.cpage h1{color:color-mix(in srgb,var(--teal) 70%,var(--fg))}
.spr{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);gap:6px 20px;padding:11px 0;border-top:1px solid var(--line);font-size:13.5px}
.card h2+.spr{border-top:0}.spa{display:flex;gap:10px;align-items:flex-start}.spn.big{font-size:15px;width:44px;flex:none}.spp{min-width:0}
.hwm{display:flex;align-items:center;gap:8px;margin-top:6px;flex-wrap:wrap}.hwm .bar{width:84px;flex:none}.hwm .bar i{background:var(--teal)}.hwm .bar i.eff{background:var(--grn)}
.ch{width:100%;height:auto;display:block}.chm{display:none}.ch text{font-family:inherit}.ch .gl{stroke:var(--line)}.ch .tk{fill:var(--mut);font-size:11px}
.ch .yaxis{fill:var(--fg);font-size:12px;font-weight:600}.ch .al{fill:var(--faint);font-size:11px}.ch .sl{font-size:13px;font-weight:650}.ch .sl2{font-size:12px;font-weight:650;paint-order:stroke;stroke:var(--card);stroke-width:3px}
.ch .band{opacity:.24}.ch .pt{opacity:.85}.ch .held{fill:none;stroke:var(--amb);stroke-width:1.8}.ch .mean{stroke:var(--fg);stroke-width:2.2}
.ch .ln{fill:none;stroke-width:2;stroke-linejoin:round}.ch .tgt{stroke:var(--grn);stroke-dasharray:5 4;stroke-width:1.5}.ch .tl{fill:var(--grn);font-size:11px}
.chg{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:12px}
.ch .pfr{fill:none;stroke:var(--line)}.ch .tzone{fill:var(--grn);opacity:.13}.ch .cband{opacity:.2}.ch .cmean{stroke:var(--mut);stroke-dasharray:5 4;stroke-width:1.3}
.ch .cml{fill:var(--mut);font-size:11px}.ch .cbr line{stroke:var(--fg);stroke-width:1.6;opacity:.8}
.lgd-ln{width:16px;height:2px;background:var(--mut)}.lgd-cband{width:16px;height:9px;border-radius:2px;background:var(--mut);opacity:.35}
.lgd-cmean{width:16px;border-top:2px dashed var(--mut)}.lgd-tz{width:16px;height:9px;border-radius:2px;background:var(--grn);opacity:.3}
.lgd-cbr{width:7px;height:12px;border:1.6px solid var(--fg);border-left:0;border-right:0;position:relative;background:linear-gradient(var(--fg),var(--fg)) center/1.6px 100% no-repeat}
.lgd{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:6px}.lgd i{display:inline-block;vertical-align:middle;margin-right:5px}
.lgd-pt{width:8px;height:8px;border-radius:50%;background:var(--mut)}.lgd-mean{width:2px;height:12px;background:var(--fg)}
.lgd-band{width:16px;height:9px;border-radius:3px;background:var(--mut);opacity:.4}.lgd-held{width:9px;height:9px;border-radius:50%;border:1.8px solid var(--amb)}
.lfil{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:8px}.lsep{width:1px;height:18px;background:var(--line);margin:0 3px}
.chip{font:inherit;font-size:12.5px;padding:3px 10px;border-radius:99px;border:1px solid var(--line);background:none;color:var(--fg);cursor:pointer}
.chip.on{background:color-mix(in srgb,var(--teal) 20%,transparent);border-color:var(--teal)}.chip .spn{font-weight:500}.tleg{margin:0 0 4px}
.lrow2{padding:8px 0;border-top:1px solid var(--line)}.lrow2[hidden]{display:none}.lh2{display:flex;flex-wrap:wrap;align-items:center;gap:3px 10px;font-size:13.5px}
.lw{font-weight:600}.lw.held{color:var(--amb)}.lw.open{color:var(--blu)}.lw.prep{color:var(--mut);font-weight:500}
.ltr{font-size:12.5px;margin-top:3px;line-height:1.75;word-break:break-word}.ltr sup{font-size:9px;margin-left:1px}
.tn{color:var(--faint)}.tp{color:var(--grn);font-weight:700}.tu{color:var(--amb);font-weight:600}.th{color:var(--amb);font-weight:700;text-decoration:underline}
.tr{color:var(--blu);font-weight:600}
.bk{margin:12px 0 2px;font-size:13px}.bk:first-of-type{margin-top:4px}
.jrow{display:grid;grid-template-columns:64px 44px minmax(0,1fr) auto 56px;gap:8px;align-items:center;font-size:13px;padding:4px 0;border-top:1px solid var(--line)}
.jh{text-align:right;font-variant-numeric:tabular-nums;color:var(--mut)}
.dline{font-size:13px;padding:6px 0;border-top:1px solid var(--line)}.card h2+.dline{border-top:0}
.note{border-left:3px solid var(--line);padding:1px 0 1px 12px;margin:10px 0;font-size:13.5px}.note.first{border-left-color:var(--teal)}
.note .mdh:first-child{margin-top:0}details.sub2{box-shadow:none;background:none;border:0;padding:6px 0 0;margin:0}details.sub2>summary{font-size:13px}
.pth{word-break:break-all;padding:3px 0}.grid2.flat{grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
@media (max-width:640px){.chd{display:none}.chm{display:block}.cpage .cards{grid-template-columns:repeat(2,minmax(0,1fr))}.spr{grid-template-columns:1fr}.jrow{grid-template-columns:58px 40px minmax(0,1fr) 50px}.jrow>.mut.small{display:none}
.ctabs a{padding:9px 10px 8px}.crow .lcs{display:none}}
"""

JS = r"""<script>
(function(){
// Campaign page: tabs (kept in the address, so a refresh or a shared link opens the same tab) and the ladder filters.
// When the page's shared refresh script also drives the tabs, both follow the same rule and a click it handled is skipped.
function cur(){var e=document.getElementById(location.hash.slice(1)),p=e&&e.closest('[data-tab]');return p?p.getAttribute('data-tab'):'overview';}
function show(t){[].forEach.call(document.querySelectorAll('[data-tab]'),function(p){p.hidden=p.getAttribute('data-tab')!==t;});
 [].forEach.call(document.querySelectorAll('.ctabs a'),function(a){var on=a.getAttribute('href')==='#'+t;a.classList.toggle('on',on);
  a.setAttribute('aria-selected',String(on));a.tabIndex=on?0:-1;});}
var F={f:'all',s:''};try{F=JSON.parse(sessionStorage.getItem('mcc:'+location.pathname))||F;}catch(_){}
function filt(){var n=0;[].forEach.call(document.querySelectorAll('.lrow2'),function(r){
  var ok=(F.f==='all'||r.getAttribute('data-st')===F.f)&&(!F.s||r.getAttribute('data-sp')===F.s);r.hidden=!ok;if(ok)n++;});
 var e=document.querySelector('.lnone');if(e)e.hidden=n>0;
 [].forEach.call(document.querySelectorAll('.lfil .chip'),function(c){var f=c.getAttribute('data-f'),s=c.getAttribute('data-s');
  c.classList.toggle('on',f?f===F.f:s===F.s);});}
document.addEventListener('click',function(e){
 var a=e.target.closest&&e.target.closest('.ctabs a');
 if(a&&e.defaultPrevented)return;
 if(a){e.preventDefault();var t=a.getAttribute('href').slice(1);try{history.replaceState(null,'','#'+t);}catch(_){location.hash=t;}show(t);return;}
 var c=e.target.closest&&e.target.closest('.lfil .chip');if(!c)return;
 if(c.getAttribute('data-f'))F.f=c.getAttribute('data-f');else{var s=c.getAttribute('data-s');F.s=F.s===s?'':s;}
 try{sessionStorage.setItem('mcc:'+location.pathname,JSON.stringify(F));}catch(_){}filt();});
window.addEventListener('hashchange',function(){show(cur());});
window.mcAfterSwap=function(){show(cur());filt();};
show(cur());filt();
})();
</script>"""

CSS += """.ch .pmean{stroke-dasharray:4 3}.lgd-pln{width:16px;border-top:2px dashed var(--mut)}
""" + HOLD.CSS
CAMP_CSS, CAMP_JS = CSS, JS


def views(M):
    """Every campaign in campaigns.conf, ready for the top bar, the overview and its page. Never raises for one bad campaign."""
    out = []
    for c in registry()[0]:
        try:
            out.append(view(c, M))
        except Exception as e:  # one campaign's odd data must not stop the dashboard
            out.append({"c": c, "name": c["name"], "title": c["title"] or c["name"], "meta": {}, "doc": None, "sev": "amber",
                        "items": [("amber", "This campaign’s data could not be shown", "%s: %s" % (type(e).__name__, str(e)[:200]))]})
    return out


def write_pages(vs, nav, collected, M):
    if not vs and not os.path.isdir(PAGES):
        return
    os.makedirs(PAGES, exist_ok=True)
    keep = set()
    for v in vs:
        fn = os.path.join(PAGES, v["name"] + ".html")
        try:
            html_ = page_html(v, nav, collected, M)
        except Exception as e:
            import traceback
            sys.stderr.write("campaign page %s: %s\n%s" % (v["name"], e, traceback.format_exc()[-1500:]))
            continue
        tmp = fn + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(html_)
        os.replace(tmp, fn)
        keep.add(v["name"] + ".html")
    for fn in os.listdir(PAGES):   # pages of campaigns no longer in campaigns.conf
        if fn.endswith(".html") and fn not in keep:
            try:
                os.remove(os.path.join(PAGES, fn))
            except OSError:
                pass


def overview_block(vs, M):
    if not vs:
        return ""
    return '<div%s><div class="hosth"><b>Campaigns</b>%d</div><div class="sgrid">%s</div></div>' % (
        M.sec("o", "campaigns", "Campaigns"), len(vs), "".join(card_html(v, M) for v in vs))


def nav_items(vs):
    return [{"name": v["name"], "title": v.get("title") or v["name"], "sev": v.get("sev") or "ok",
             "dim": not isinstance(v.get("doc"), dict)} for v in vs]


def reds(vs):
    return [{"k": "campaign:%s:%s" % (v["name"], hashlib_key(t)), "t": "%s: %s" % (v["name"], t)} for v in vs for s, t, d in v.get("items") or [] if s == "red"]


def hashlib_key(t):
    import hashlib
    return hashlib.md5(re.sub(r"\d+", "", t).encode("utf-8")).hexdigest()[:8]


def brief(vs):
    """A short record per campaign for state/snapshot.json (mctl status, the morning check)."""
    out = []
    for v in vs:
        doc = v.get("doc") if isinstance(v.get("doc"), dict) else {}
        st = doc.get("status") or {}
        lk = v.get("look") or {}
        tgt = lk.get("target")
        out.append({"name": v["name"], "title": v.get("title"), "state": state_word(st.get("state")) or "no data", "sev": v.get("sev"),
                    "look": look_text(v), "closed": sum(min(int(r["look_closed"] or 0), tgt) for r in v.get("rows") or []) if tgt else None,
                    "of": (tgt * len(v.get("rows") or [])) if tgt else None,
                    "species": ["%s %s" % (r["name"], ed_text(r)) for r in v.get("rows") or []],
                    "gpu_h": st.get("gpu_hours_used"), "gpu_cap": st.get("gpu_hours_cap"), "read": doc.get("_fetched"),
                    "items": [{"sev": s, "title": t} for s, t, d in v.get("items") or []]})
    return out
