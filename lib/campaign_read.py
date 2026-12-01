# Runs on the campaign's host, fed on stdin by the collector:  python3 -B - <workspace>
# Read-only: it runs the campaign's own exporter (tools/dashboard.py <workspace> --json, which opens its ledger
# read-only) and reads a few human-readable notes, then prints one JSON object. It writes nothing and starts nothing
# that outlives it. Python 3.6 (the cluster's python3), standard library only.
import json
import os
import subprocess
import sys
import time

ws = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else ""
NOTES = [  # (file, keep): "head" for summaries, "tail" for logs that grow at the end
    ("status/STATUS.md", "head", 40000),
    ("status/ISSUES.md", "head", 40000),
    ("design/MORNING_SUMMARY.md", "head", 30000),
    ("design/SUPERVISOR_LOG.md", "tail", 30000),
    ("report/report.md", "head", 30000),
]


def note(rel, how, cap):
    p = os.path.join(ws, rel)
    try:
        st = os.stat(p)
        with open(p, "rb") as f:
            if how == "tail" and st.st_size > cap:
                f.seek(st.st_size - cap)
                data = f.read()
                data = data[data.find(b"\n") + 1:]
            else:
                data = f.read(cap)
        return {"mtime": st.st_mtime, "size": st.st_size, "cut": st.st_size > cap, "how": how,
                "text": data.decode("utf-8", "replace")}
    except (OSError, IOError):
        return None


def ledger_tables():
    """Table and column names of the campaign ledger (state/campaign.sqlite), opened read-only: no rows, just the layout."""
    p = os.path.join(ws, "state", "campaign.sqlite")
    if not os.path.isfile(p):
        return None
    try:
        import sqlite3
        from urllib.parse import quote
        con = sqlite3.connect("file:%s?mode=ro" % quote(p), uri=True, timeout=5)
        try:
            out = {}
            for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()[:80]:
                out[t] = [r[1] for r in con.execute('PRAGMA table_info("%s")' % t.replace('"', '""')).fetchall()][:80]
            return out
        finally:
            con.close()
    except Exception as e:  # never fail the read for this
        return {"_error": str(e)[:200]}


def cluster_directions():
    """Each ladder's recoil direction (unit vector, from its cluster record in the ledger, opened read-only), so mission
    control can count distinct directions. {cluster id: [x, y, z]}."""
    p = os.path.join(ws, "state", "campaign.sqlite")
    if not os.path.isfile(p):
        return None
    out = {}
    try:
        import sqlite3
        from urllib.parse import quote
        con = sqlite3.connect("file:%s?mode=ro" % quote(p), uri=True, timeout=5)
        try:
            cols = [r[1] for r in con.execute('PRAGMA table_info("clusters")').fetchall()]
            if "id" not in cols:
                return None
            pick = [c for c in ("prep", "state") if c in cols]
            for row in con.execute("SELECT id, %s FROM clusters ORDER BY id" % ", ".join(pick)).fetchall():
                for blob in row[1:]:
                    try:
                        d = json.loads(blob) if isinstance(blob, str) else None
                    except ValueError:
                        d = None
                    v = d.get("direction") if isinstance(d, dict) else None
                    if isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) for x in v):
                        out[str(row[0])] = [round(float(x), 7) for x in v]
                        break
        finally:
            con.close()
    except Exception as e:
        return {"_error": str(e)[:200]}
    return out


def run_layout():
    """File names (not contents) in the first ladder folder under runs/, two levels deep, to see what each ladder keeps."""
    base = os.path.join(ws, "runs")
    try:
        first = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)))[:1]
    except OSError:
        return None
    out = []
    for d in first:
        for root, dirs, files in os.walk(os.path.join(base, d)):
            depth = root[len(base):].count(os.sep)
            if depth > 3:
                dirs[:] = []
                continue
            dirs.sort()
            out.extend(os.path.relpath(os.path.join(root, f), ws) for f in sorted(files)[:30])
            if len(out) > 120:
                break
    return out[:120]


def main():
    if not ws or not os.path.isdir(ws):
        sys.stderr.write("campaign workspace not found: %s\n" % ws)
        return 2
    tool = os.path.join(ws, "tools", "dashboard.py")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen([sys.executable, "-B", tool, ws, "--json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL, env=env)
    try:
        out, err = p.communicate(timeout=150)
    except subprocess.TimeoutExpired:
        p.kill()
        sys.stderr.write("tools/dashboard.py gave no answer within 150 s\n")
        return 124
    if p.returncode != 0:
        sys.stderr.write(err.decode("utf-8", "replace")[-2000:] or "tools/dashboard.py ended with code %s\n" % p.returncode)
        return p.returncode or 1
    try:
        doc = json.loads(out.decode("utf-8"))
    except ValueError as e:
        sys.stderr.write("tools/dashboard.py did not print JSON: %s\n" % e)
        return 3
    if not isinstance(doc, dict):
        sys.stderr.write("tools/dashboard.py printed JSON that is not an object\n")
        return 3
    doc["_notes"] = {rel: n for rel, n in ((rel, note(rel, how, cap)) for rel, how, cap in NOTES) if n}
    doc["_ledger_tables"] = ledger_tables()
    doc["_directions"] = cluster_directions()
    doc["_host_time"] = time.time()   # the host's clock and time zone, to judge the controller heartbeat without clock skew
    doc["_host_utcoffset"] = time.localtime().tm_gmtoff
    try:
        doc["_status_mtime"] = os.stat(os.path.join(ws, "status", "status.json")).st_mtime
    except OSError:
        pass
    sys.stdout.write(json.dumps(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
