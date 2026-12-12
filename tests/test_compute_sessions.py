"""Synthetic tmux panes and shared-home transcripts for interactive Slurm agents."""
import contextlib
import datetime
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import mc
import remote_digest as digest
from test_slurm_sessions import analyze_sample


class ComputeSessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cwd = str(self.home / "project")
        self.pane = {"active": True, "dead": False, "pid": 900001, "path": self.cwd, "cmd": "srun"}
        self.tm = {"panes": [self.pane], "found": True, "pane_tail": ["GPT-6 · high", "user@worker slurm 412"]}
        self.procs = {900001: {"ppid": 1, "cmd": "bash"},
                      900002: {"ppid": 900001, "cmd": "/bin/srun --pty bash -l"}}
        env = patch.dict(os.environ, HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def rollout(self, name, age, **meta):
        day = datetime.date.today().strftime("%Y/%m/%d")
        path = self.home / ".codex-work/sessions" / day / ("rollout-" + name + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict({"cwd": self.cwd, "id": name}, **meta)
        path.write_text(json.dumps({"type": "session_meta", "payload": payload}) + "\n")
        os.utime(path, (digest.T0 - age,) * 2)
        return path

    def collect(self):
        out = io.StringIO()
        with patch.multiple(digest, CFG={"tmux_sessions": ["auto"], "login": True}, LIVE_ONLY=True,
                            CACHE_PATH=str(self.home / "cache.json"), LABEL="login",
                            proc_table=lambda: self.procs, run=lambda *a, **kw: (0, "session||0", ""),
                            tmux_info=lambda *a: (dict(self.tm), set(self.procs)), goal_state=lambda *a: [],
                            node_info=lambda: {}, storage_info=lambda *a: {}, git_info=lambda *a: {},
                            param_scan=lambda *a: {}, open_session_files=lambda *a: {}), contextlib.redirect_stdout(out):
            digest.main()
        return json.loads(out.getvalue())

    def test_auto_selects_main_and_parses_normal_events(self):
        self.rollout("previous", 60)
        main = self.rollout("main", 30)
        rows = [
            ("turn_context", {"model": "sample", "effort": "high"}),
            ("event_msg", {"type": "user_message", "message": "Check the fit"}),
            ("event_msg", {"type": "agent_message", "message": "Checking samples"}),
            ("response_item", {"type": "function_call", "name": "update_plan", "call_id": "1",
                               "arguments": json.dumps({"plan": [{"step": "Fit", "status": "in_progress"}]})}),
            ("event_msg", {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 55}}}),
            ("event_msg", {"type": "context_compacted"})]
        with main.open("a") as f:
            for kind, payload in rows:
                f.write(json.dumps({"timestamp": "2025-01-01T00:00:00Z", "type": kind, "payload": payload}) + "\n")
        os.utime(main, (digest.T0 - 30,) * 2)
        self.rollout("child", 5, parent_thread_id="main")
        self.rollout("reviewer", 4, source={"subagent": {"other": "reviewer"}})
        self.rollout("background", 3, source="exec")
        self.rollout("other", 1, cwd=self.cwd + "-other")
        doc = self.collect()
        self.assertTrue(doc["tmux"]["session"]["codex_running"])
        self.assertEqual(doc["tmux"]["session"]["slurm_job"], "412")
        self.assertEqual(doc["goal_cwds"]["session"], [self.cwd])
        s, = doc["sessions"]
        self.assertEqual((s["path"], s["role"], s["goal_session"]), (str(main), "goal", "session"))
        self.assertEqual(s["msgs_new"][1]["mdl"], "sample high")
        self.assertEqual(s["plan"][0]["step"], "Fit")
        self.assertEqual(s["tokens"]["total_tokens"], 55)
        self.assertEqual(len(s["compactions"]), 1)
        with patch.object(digest, "rollout_cwd", side_effect=AssertionError("reread header")):
            self.assertEqual(self.collect()["sessions"][0]["msg_epoch"], s["msg_epoch"])

    def test_answer_controls_and_allocation_on_login_page(self):
        self.rollout("main", 2)
        self.tm["pane_tail"].append("Continue? [y/N]")
        latest = self.home / "state/latest"
        latest.mkdir(parents=True)
        (latest / "host_rockfish-login.json").write_text(json.dumps(self.collect()))
        (latest / "rockfish.txt").write_text(
            "### squeue\n#fields JobID|Name|State|CPUs|WorkDir\n412|interactive|RUNNING|4|/elsewhere\n")
        analyze_sample(self.home)
        goal = json.loads((self.home / "state/goals/session.json").read_text())
        self.assertEqual(goal["compute"]["running_cores"], 4)
        page = (self.home / "goals/session.html").read_text()
        for control in ('id="sendbtn"', 'data-ans="y"', 'data-ans="n"'):
            self.assertIn(control, page)

    def test_only_interactive_agent_panes_match(self):
        self.rollout("main", 5)
        self.procs[900002]["cmd"] = "srun simulation"
        self.assertFalse(self.collect()["tmux"])
        self.procs[900002]["cmd"] = "srun --jobid=99 --overlap --pty bash"
        self.assertFalse(self.collect()["tmux"])  # footer is for a different job
        self.tm["pane_tail"] = ["user@worker $"]
        self.assertFalse(self.collect()["tmux"])
        self.tm["pane_tail"] = ["GPT-6 · high"]
        self.assertEqual(self.collect()["tmux"]["session"]["slurm_job"], "99")
        self.procs[900003] = {"ppid": 900001, "cmd": "/bin/codex"}
        self.assertFalse(self.collect()["sessions"])  # a local process owns this pane

    def test_claude_profile_with_salloc(self):
        self.procs[900002]["cmd"] = "salloc --jobid 678 bash"
        self.tm["pane_tail"] = ["Claude Code · Sonnet 4"]
        folder = self.home / ".claude-work/projects" / re.sub("[^A-Za-z0-9]", "-", self.cwd)
        folder.mkdir(parents=True)
        path = folder / "session.jsonl"
        path.write_text(json.dumps({"type": "user", "cwd": self.cwd, "message": {"content": "Test"}}) + "\n")
        (folder / "agent-123.jsonl").write_text("{}\n")
        doc = self.collect()
        self.assertTrue(doc["tmux"]["session"]["claude_running"])
        self.assertEqual(doc["sessions"][0]["kind"], "claude")
        self.assertEqual(doc["sessions"][0]["path"], str(path))

    def test_step_is_scoped_to_one_cluster_even_without_workdir(self):
        goal = {"key": "one", "name": "one", "node": "example", "tm": {"slurm_job": "412"},
                "doc": {"goal_cwds": ["/work/model"]}}
        west, east = [{"name": name, "ok": True, "jobs": [{"JobID": "412", "CPUs": "4", "State": "RUNNING"}],
                       "acct": [{"JobID": "412", "WorkDir": "/external"}]} for name in ("Rockfish", "Skipjack")]
        with patch.dict(mc.CFG, sj="example", rf="other"):
            mc.attribute_slurm_jobs([goal], [west, east])
        for table in ("jobs", "acct"):
            self.assertEqual(west[table][0]["_session"], "")
            self.assertEqual(east[table][0]["_session"], "one")

    def test_auto_ignores_old_explicit_placeholders_on_slower_hosts(self):
        nodes = {name: {"doc": {"ok": True, "multi": True, "tmux": {"run": {"found": found}}}}
                 for name, found in (("live", True), ("cached", False))}
        shared = {"nodes": nodes, "local": None}
        with patch.object(mc, "STATE", str(self.home)), patch.dict(mc.CFG, goals="auto run"):
            self.assertEqual(len(mc.discover_goals(shared)), 2)
            mc.CFG["goals"] = "auto"
            self.assertEqual([g["key"] for g in mc.discover_goals(shared)], ["run"])
