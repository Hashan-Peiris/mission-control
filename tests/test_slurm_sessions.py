"""Regression coverage for session and account Slurm views using synthetic collector data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import mc


def write_sample(root):
    latest = root / "state" / "latest"
    latest.mkdir(parents=True)
    (latest / "STAMP").write_text(time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    folders = {"Archive": ["/work/archive"], "Run": ["/work/model"], "Review": ["/work/model/review"]}
    node = {"ok": True, "multi": True, "goal_cwds": folders,
            "tmux": {name: {"found": True, "codex_running": True} for name in folders},
            "node": {"ncpu": 16, "load": [4, 4, 4]}}
    (latest / "node_example.json").write_text(json.dumps(node))
    (latest / "rockfish.txt").write_text(
        "### squeue\n#fields JobID|Name|State|CPUs|WorkDir|Reason|Partition|TimeUsed|TimeLimit\n"
        "101|fit-sample|RUNNING|4|/work/model/trial||batch|5:00|1:00:00\n"
        "102|review-sample|RUNNING|2|/work/model/review||batch|1:00|1:00:00\n"
        "103|unassigned-sample|PENDING|8|/work/model-old|DependencyNeverSatisfied|batch|0:00|1:00:00\n"
        "### sacct\n#fields JobID|JobName|State|AllocCPUS|ElapsedRaw|TotalCPU|ReqTRES|WorkDir|ExitCode|End\n"
        "91|completed-fit|COMPLETED|4|3600|00:00:00|gres/gpu=1|/work/model|0:0|2025-01-01T01:00:00\n"
        "91.batch|batch|COMPLETED|4|3600|04:00:00|||0:0|2025-01-01T01:00:00\n"
        "92|unassigned-failure|FAILED|20|3600|00:00:00|||1:0|2025-01-01T01:00:00\n")
    history = root / "state" / "history"
    history.mkdir()
    old_sample = {"t": int(time.time()) - 120, "cores": 99, "calls": 5}
    (history / "Archive.jsonl").write_text(json.dumps(old_sample) + "\n")
    (root / "state" / "snapshot.json").write_text(json.dumps({"history": [old_sample]}))


def analyze_sample(root):
    env = {"MC_DIR": str(root), "RF_HOST": "example", "NODES": "example", "PATH": os.environ["PATH"],
           "PYTHONDONTWRITEBYTECODE": "1"}
    if "TZ" in os.environ:   # the sample's job times are written in this process's local time; read them the same way
        env["TZ"] = os.environ["TZ"]
    subprocess.run([sys.executable, str(ROOT / "lib" / "mc.py"), "analyze"], env=env, check=True,
                   stdout=subprocess.PIPE, text=True)


class SlurmSessionTests(unittest.TestCase):
    def test_session_pages_and_account_overview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_sample(root)
            analyze_sample(root)
            state = root / "state"
            archive, run, review = [json.loads((state / "goals" / (name + ".json")).read_text())
                                    for name in ("Archive", "Run", "Review")]
            overview = json.loads((state / "snapshot.json").read_text())
            for snap, ids, cores, alloc in ((archive, [], 0, 0), (run, ["101"], 4, 4), (review, ["102"], 2, 0),
                                            (overview, ["101", "102", "103"], 6, 24)):
                self.assertEqual([j["id"] for j in snap["resources"][0]["jobs"]], ids)
                self.assertEqual(snap["compute"]["running_cores"], cores)
                self.assertEqual(snap["compute"]["alloc_ch"], alloc)
                self.assertEqual(snap["history"][-1]["cores"], cores)
            self.assertEqual([h["cores"] for h in archive["history"]], [0])
            self.assertEqual([h["cores"] for h in overview["history"]], [99, 6])
            self.assertEqual((run["progress"]["running"], run["compute"]["gpu_h"], run["compute"]["idle_ch"]), (1, 1, 0))
            self.assertEqual(archive["progress"]["running"], 0)
            self.assertEqual(overview["compute"]["failed_ch"], 20)
            queue_flags = {f["key"] for f in overview["flags"] if f.get("source") == "slurm"}
            self.assertIn("never:Rockfish:103", queue_flags)
            self.assertIn("waste", queue_flags)
            self.assertFalse(any(f.get("source") == "slurm" for s in (archive, run, review) for f in s["flags"]))
            archive_html = (root / "goals" / "Archive.html").read_text()
            self.assertIn("No Slurm jobs linked to this session.", archive_html)
            self.assertNotIn("unassigned-sample", archive_html)
            self.assertIn("fit-sample", (root / "goals" / "Run.html").read_text())
            self.assertIn("unassigned-sample", (root / "dashboard.html").read_text())

    def test_receipts_ambiguous_folders_and_cluster_local_ids(self):
        sessions = [{"role": "goal", "kind": "codex", "notable": [
            {"kind": "submit", "jobid": "7"}, {"kind": "submit", "jobid": "8"}, {"kind": "monitor", "jobid": "9"}]},
                    {"role": "recent", "kind": "codex", "notable": [{"kind": "submit", "jobid": "10"}]}]
        one = {"key": "one", "name": "one", "doc": {"goal_cwds": ["/work/shared/", "/work/one", "/"], "sessions": sessions}}
        two = {"key": "two", "name": "two", "doc": {"goal_cwds": ["/work/shared", "/work/two"]}}
        west = {"name": "west", "ok": True, "jobs": [{"JobID": "7_[1-3]", "WorkDir": "/external"}, {"JobID": "8", "WorkDir": ""},
                                         {"JobID": "9", "WorkDir": "/work/shared/runs"}, {"JobID": "10", "WorkDir": ""},
                                         {"JobID": "11", "WorkDir": "/work/two/./a"}],
                "acct": [{"JobID": "11"}, {"JobID": "12", "WorkDir": "/work/one/../unrelated"}]}
        east = {"name": "east", "ok": True, "jobs": [{"JobID": "8", "WorkDir": "/work/two"}], "acct": []}
        mc.attribute_slurm_jobs([one, two], [west, east])
        self.assertEqual([(j["_session"], j["_submitter"]) for j in west["jobs"]],
                         [("one", "main"), ("", ""), ("", ""), ("", ""), ("two", "")])
        self.assertEqual([j["_session"] for j in west["acct"]], ["two", ""])
        self.assertEqual(east["jobs"][0]["_session"], "two")

    def test_login_paths_and_conflicting_receipts(self):
        agent = {"role": "goal", "notable": [{"kind": "submit", "jobid": "31"}, {"kind": "submit", "jobid": "32"}]}
        one = {"key": "one", "name": "one", "node": "rockfish-login",
               "doc": {"goal_cwds": ["/work/shared-name"], "sessions": [agent]}}
        two = {"key": "two", "name": "two", "node": "skipjack-login", "doc": {"goal_cwds": ["/work/two"]}}
        west = {"name": "Rockfish", "ok": False, "acct": [], "jobs": []}
        east = {"name": "Skipjack", "ok": True, "acct": [], "jobs": [
            {"JobID": "30", "WorkDir": "/work/shared-name"}, {"JobID": "31", "WorkDir": "/work/two"},
            {"JobID": "32", "WorkDir": ""}]}
        mc.attribute_slurm_jobs([one, two], [west, east])
        self.assertEqual([j["_session"] for j in east["jobs"]], ["", "two", ""])
        west["ok"] = True
        mc.attribute_slurm_jobs([one, two], [west, east])
        self.assertEqual([j["_session"] for j in east["jobs"]], ["", "", "one"])

    def test_session_and_unassigned_failure_alerts_reach_the_overview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_sample(root)
            past = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 300))
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            path = root / "state/latest/rockfish.txt"
            queue = path.read_text().split("### sacct")[0]
            rows = ["### sacct", "#fields JobID|JobName|State|AllocCPUS|ElapsedRaw|WorkDir|ExitCode|Start|End"]
            for stem, wd, first_id in (("run-failure", "/work/model", 200), ("outside-failure", "/elsewhere", 300)):
                for i in range(3):
                    rows.append("%d|%s%d|FAILED|1|30|%s|1:0|%s|%s" % (first_id + i, stem, i, wd, past, past))
            # A healthy replacement elsewhere clears the account warning, but the session is still failing.
            rows.append("205|run-failure5|COMPLETED|1|10|/elsewhere|0:0|%s|%s" % (now, now))
            path.write_text(queue + "\n".join(rows) + "\n")
            analyze_sample(root)
            overview = json.loads((root / "state/snapshot.json").read_text())
            alerts = {f["key"]: f for f in overview["flags"] if f["sev"] == "red"}
            self.assertIn("g:Run:qf:Rockfish:run-failure", alerts)
            self.assertIn("qf:Rockfish:outside-failure", alerts)
            html = (root / "dashboard.html").read_text()
            reds = json.loads(html.split('id="mc-reds">')[1].split("</script>")[0])
            self.assertIn("slurm:qf:Rockfish:outside-failure", [red["k"] for red in reds])

    def test_ended_session_keeps_last_known_attribution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_sample(root)
            analyze_sample(root)
            node_path = root / "state/latest/node_example.json"
            node = json.loads(node_path.read_text())
            del node["tmux"]["Run"]
            del node["goal_cwds"]["Run"]
            node_path.write_text(json.dumps(node))
            goal = root / "state/goals/Run.json"
            # Simulate upgrading a previously running session from the old snapshot format.
            old = json.loads(goal.read_text())
            del old["slurm_evidence"]
            goal.write_text(json.dumps(old))
            for _ in range(2):
                analyze_sample(root)
                ended = json.loads(goal.read_text())
                self.assertTrue(ended["ended"])
                self.assertEqual([j["id"] for j in ended["resources"][0]["jobs"]], ["101"])

    def test_account_view_without_any_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_sample(root)
            (root / "state/latest/node_example.json").write_text(json.dumps({"ok": True, "multi": True}))
            analyze_sample(root)
            overview = json.loads((root / "state/snapshot.json").read_text())
            self.assertEqual(overview["goals"], [])
            self.assertEqual(overview["resources"][0]["pending"], 1)
            self.assertEqual(len(overview["resources"][0]["jobs"]), 3)


if __name__ == "__main__":
    unittest.main()
