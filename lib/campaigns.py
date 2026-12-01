#!/usr/bin/env python3
"""Calculation campaigns: long production runs driven by their own controller (a ledger, a status file, a supervisor),
followed from mission control without opening a terminal.

campaigns.conf in the shared folder lists them, one line each (it is yours and never committed):

    name   host   workspace   [minutes]   [title ...]

On each collection, mission control reads every campaign whose refresh is due with ONE read-only call on its host:

    python3 -B <workspace>/tools/dashboard.py <workspace> --json

(-B: Python writes no bytecode files into the workspace). Nothing is written on the cluster and nothing keeps running
there. The answer is kept in state/campaigns/<name>.json, how the read went in <name>.fetch.json, and the pages are
campaigns/<name>.html plus a card per campaign on the overview.
"""
import json
import os
import re
import time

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


def command(c):
    """The one read-only command run on the campaign's host."""
    ws = c["workspace"]
    return ["python3", "-B", ws + "/tools/dashboard.py", ws, "--json"]


def fetch_meta(name):
    return rjson(os.path.join(CDIR, name + ".fetch.json"), {}) or {}


def due(c, now=None):
    now = now or time.time()
    m = fetch_meta(c["name"])
    if not m.get("t"):
        return True
    wait = c["every"] * 60 if m.get("ok") else min(c["every"], 10) * 60   # a failed read is retried sooner
    return now - float(m["t"]) >= wait - 45


def cmd_plan():
    """For mctl collect: one line per campaign due for a read, tab-separated: name, host, then the command's words."""
    for c in registry()[0]:
        if due(c):
            print("\t".join([c["name"], c["host"]] + command(c)))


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
