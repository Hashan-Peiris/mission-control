#!/usr/bin/env python3
"""Check the mission control files in a goal's working folder against what mission control can read.

    python3 check_mc_files.py [WORKING_FOLDER]      (default: the current folder)

Prints one line per problem (ERROR must be fixed, WARN is worth a look) and "ok" when there are no errors.
Exit code 0 when there are no errors, 1 otherwise. Read only: it never changes a file.
Standard library only, Python 3.6 or newer (the cluster nodes run 3.6).
"""
import json
import os
import re
import sys
from datetime import datetime

# Size and count limits mission control's reader applies (lib/remote_digest.py); content past them is not seen.
MILESTONES_MAX_BYTES = 40000
MILESTONES_MAX_ITEMS = 16
STATUSES = ("done", "doing", "todo", "blocked")
ANSWER_STATUSES = ("fixed", "intended", "explained", "working", "need_decision")
RULE_RX = re.compile(r"^\s*(abs<=|<=|>=|==|<|>|in)\s+\S")
PARAM_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ITEM_RX = re.compile(r"^I[0-9a-f]{5}$")
DECISION_RX = re.compile(r"^- \d{4}-\d{2}-\d{2} \d{2}:\d{2} \| [^|]+ \| DECISION: .+ \| WHY: .+ \| SCIENCE: .+ \| CLAUSE: .+$")

problems = []


def report(level, where, text):
    problems.append((level, where, text))


def parse_time(s):
    """ISO 8601 time to a naive or aware datetime; None when it can't be read."""
    s = str(s or "").strip()
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    s = re.sub(r"([+-]\d{2}):(\d{2})$", r"\1\2", s)   # Python 3.6 strptime wants +0500, not +05:00
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M%z",
                "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def jsonl(path, where, need):
    """Each line one JSON object with the keys in need (a list of alternatives: any one tuple of keys is enough)."""
    rows = []
    with open(path, "r", errors="replace") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except ValueError as e:
                report("ERROR", "%s line %d" % (where, n), "not valid JSON (%s); one object per line, no trailing commas" % e)
                continue
            if not isinstance(r, dict):
                report("ERROR", "%s line %d" % (where, n), "must be a JSON object ({...})")
                continue
            if not any(all(str(r.get(k) or "").strip() for k in keys) for keys in need):
                report("ERROR", "%s line %d" % (where, n), "needs %s" % " or ".join("+".join(k) for k in need))
            rows.append((n, r))
    return rows


def check_milestones(folder):
    path = os.path.join(folder, ".mc", "milestones.json")
    where = ".mc/milestones.json"
    if not os.path.exists(path):
        report("WARN", where, "missing; keep 4 to 8 milestones so the dashboard can show real progress")
        return
    size = os.path.getsize(path)
    if size > MILESTONES_MAX_BYTES:
        report("ERROR", where, "%d bytes; mission control skips files over %d bytes" % (size, MILESTONES_MAX_BYTES))
        return
    try:
        with open(path, "r", errors="replace") as f:
            d = json.load(f)
    except ValueError as e:
        report("ERROR", where, "not valid JSON (%s)" % e)
        return
    items = d.get("milestones") if isinstance(d, dict) else None
    if not isinstance(items, list):
        report("ERROR", where, 'needs {"updated": "...", "milestones": [...]}')
        return
    if not parse_time(d.get("updated")):
        report("WARN", where, '"updated" should be an ISO time')
    if not 4 <= len(items) <= 8:
        report("WARN", where, "%d milestones; 4 to 8 covering the whole goal reads best" % len(items))
    if len(items) > MILESTONES_MAX_ITEMS:
        report("ERROR", where, "only the first %d milestones are read" % MILESTONES_MAX_ITEMS)
    seen = set()
    now = datetime.now()
    for i, m in enumerate(items, 1):
        w = "%s milestone %d" % (where, i)
        if not isinstance(m, dict):
            report("ERROR", w, "must be an object")
            continue
        mid = str(m.get("id") or "").strip()
        if not mid:
            report("ERROR", w, 'needs an "id" (M1, M2, ...) that never changes')
        elif mid in seen:
            report("ERROR", w, 'id "%s" used twice' % mid)
        seen.add(mid)
        w = "%s %s" % (where, mid or i)
        if not str(m.get("title") or "").strip():
            report("ERROR", w, 'needs a "title" in plain words')
        elif len(str(m["title"])) > 200:
            report("WARN", w, "title over 200 characters is cut")
        st = str(m.get("status") or "").strip().lower()
        if st not in STATUSES:
            report("ERROR", w, 'status "%s" must be one of %s' % (st, ", ".join(STATUSES)))
        if st == "done":
            if not str(m.get("evidence") or "").strip():
                report("ERROR", w, 'done needs "evidence": a job id or a file that proves it')
            t = parse_time(m.get("done_at"))
            if not t:
                report("ERROR", w, 'done needs "done_at": the ISO time the evidence appeared')
            else:
                ref = now if t.tzinfo is None else datetime.now(t.tzinfo)
                if t > ref:
                    report("ERROR", w, "done_at is in the future")
        elif str(m.get("done_at") or "").strip():
            report("WARN", w, "done_at is set but the status is %s" % st)
        if len(str(m.get("evidence") or "")) > 300:
            report("WARN", w, "evidence over 300 characters is cut")


def check_glossary(folder):
    path = os.path.join(folder, ".mc", "glossary.jsonl")
    if not os.path.exists(path):
        return
    where = ".mc/glossary.jsonl"
    last = {}
    for n, r in jsonl(path, where, [("term", "meaning")]):
        if not str(r.get("by") or "").strip():
            report("WARN", "%s line %d" % (where, n), '"by" should be "main" or the sub-agent\'s name')
        if not parse_time(r.get("ts")):
            report("WARN", "%s line %d" % (where, n), '"ts" should be an ISO time')
        term = str(r.get("term") or "").strip().lower()
        if term in last and last[term] != str(r.get("meaning") or "").strip() and not str(r.get("why") or "").strip():
            report("WARN", "%s line %d" % (where, n), 'new meaning for "%s" without a "why"' % term)
        if term:
            last[term] = str(r.get("meaning") or "").strip()


def check_requests(folder):
    path = os.path.join(folder, ".mc", "requests.jsonl")
    if not os.path.exists(path):
        return
    where = ".mc/requests.jsonl"
    ids = {}
    for n, r in jsonl(path, where, [("id",), ("param",), ("criterion",), ("criteria",)]):
        w = "%s line %d" % (where, n)
        rid = str(r.get("id") or "").strip()
        if not rid:   # mission control gives such a line an automatic id; editing an old line could re-raise it
            report("WARN", w, 'no "id" (fine for an old line, mission control gives it one; leave it as it is, and use ids for new requests)')
        if rid and rid in ids:
            report("WARN", w, 'id "%s" also on line %d; the newer line replaces the older request' % (rid, ids[rid]))
        ids[rid] = n
        crit = r.get("criterion") or r.get("criteria")
        if crit:
            if not str(r.get("why") or "").strip():
                report("WARN", w, 'a criterion should say "why"')
            continue
        p = str(r.get("param") or "").strip()
        if not p:
            report("ERROR", w, 'needs "param" with "value" or "rule", or "criterion"')
            continue
        if not PARAM_RX.match(p):
            report("ERROR", w, 'param "%s": letters, digits and underscores only' % p)
        rule = str(r.get("rule") or "").strip()
        if rule and not RULE_RX.match(rule):
            report("ERROR", w, 'rule "%s" must start with <=, >=, <, >, ==, abs<= or in' % rule)
        if not rule and not str(r.get("value") or "").strip():
            report("ERROR", w, 'needs "value" or "rule"')
        if not str(r.get("why") or "").strip():
            report("ERROR", w, 'needs "why"')


def check_answers(folder):
    path = os.path.join(folder, ".mc", "answers.jsonl")
    if not os.path.exists(path):
        return
    where = ".mc/answers.jsonl"
    for n, r in jsonl(path, where, [("item", "status")]):
        w = "%s line %d" % (where, n)
        if r.get("item") and not ITEM_RX.match(str(r["item"])):
            report("ERROR", w, 'item "%s" must be the id as sent, like I3fa21' % r["item"])
        st = str(r.get("status") or "").strip().lower().replace(" ", "_")
        if st and st not in ANSWER_STATUSES:
            report("ERROR", w, 'status "%s" must be one of %s' % (st, ", ".join(ANSWER_STATUSES)))


def check_decisions(folder):
    path = os.path.join(folder, "DECISIONS.md")
    if not os.path.exists(path):
        return
    with open(path, "r", errors="replace") as f:
        lines = [x.rstrip("\n") for x in f if x.startswith("- ")]
    for x in lines[-25:]:   # the dashboard shows the last lines
        if not DECISION_RX.match(x):
            report("WARN", "DECISIONS.md", "line not in the standard format: %s" % x[:90])
        elif len(x) > 300:
            report("WARN", "DECISIONS.md", "line over 300 characters: %s..." % x[:60])


def check_agents_md(folder):
    a = os.path.join(folder, "AGENTS.md")
    txt = open(a, "r", errors="replace").read() if os.path.exists(a) else ""
    if "mission control" not in txt.lower():
        report("WARN", "AGENTS.md", 'no "Mission control" section; rules there survive compactions')
    c = os.path.join(folder, "CLAUDE.md")
    ctxt = open(c, "r", errors="replace").read() if os.path.exists(c) else ""
    if ctxt and "@AGENTS.md" not in ctxt and "mission control" not in ctxt.lower():   # Claude Code reads CLAUDE.md, not AGENTS.md
        report("WARN", "CLAUDE.md", "add a line @AGENTS.md so Claude Code reads the same rules")


def main():
    folder = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
    if not os.path.isdir(folder):
        print("ERROR %s is not a folder" % folder)
        return 1
    for fn in (check_milestones, check_glossary, check_requests, check_answers, check_decisions, check_agents_md):
        try:
            fn(folder)
        except (OSError, UnicodeError) as e:
            report("ERROR", fn.__name__.replace("check_", ""), "can't read: %s" % e)
    errors = [p for p in problems if p[0] == "ERROR"]
    for level, where, text in problems:
        print("%-5s %s: %s" % (level, where, text))
    print("ok" if not errors else "%d error%s" % (len(errors), "" if len(errors) == 1 else "s"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
