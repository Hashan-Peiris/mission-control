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
