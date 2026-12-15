"""Shared-connection sockets are recognised wherever mctl's nested route looks for them."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import mc


class SocketDiscovery(unittest.TestCase):
    def test_places_the_nested_route_searches(self):
        for path in ("/run/user/1000/mypc-shared/node7-reconnected.sock",
                     "/run/user/1000/node7-reconnected.sock",
                     "/home/u/.ssh/mypc-shared/node7-reconnected.sock",
                     "/home/u/.ssh/node7-reconnected.sock",
                     "/tmp/mypc-shared-u/node7-reconnected.sock"):
            self.assertEqual(mc.node_from_socket(path), "node7", path)

    def test_other_places_ignored(self):
        for path in ("/run/user/1000/a/b/node7-reconnected.sock",
                     "/run/other/node7-reconnected.sock",
                     "/var/run/user/1000/node7-reconnected.sock"):
            self.assertIsNone(mc.node_from_socket(path), path)

    def test_excluded_words_are_judged_on_the_socket_name_and_folder(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        shared = {"logins": {"rockfish-login": {"doc": {"ok": True, "host": "login1", "ssh_masters": [
            "/run/user/1000/pc-shared/node7.forbidden.sock",
            "/home/forbidden-lab/.ssh/pc-shared/node9-reconnected.sock",
            "/run/user/1000/pc-shared/node8-reconnected.sock"]}}},
            "nodes": {}, "clusters": []}
        with patch.object(mc, "NEVER", ["forbidden"]), patch.object(mc, "STATE", tmp), \
                patch.dict(mc.CFG, {"rf": "rf", "sj": "sj", "nodes": ""}):
            mc.update_auto_nodes(shared)
        self.assertEqual(Path(tmp, "auto_candidates").read_text(), "node9 node8\n")


STUB_SSH = """#!/bin/sh
# Stand-in ssh: a master is alive when its socket is listed in $LIVE; otherwise it prints which socket it used.
s=; check=
while [ $# -gt 0 ]; do
  case "$1" in
    -S) s="$2"; shift ;;
    -O) check=1 ;;
    -o) shift ;;
  esac
  shift
done
if [ -n "$check" ]; then
  [ -n "$s" ] || exit 255
  case " $LIVE " in *" $s "*) exit 0 ;; esac
  exit 255
fi
echo "used:$s"
"""


class NestedRoute(unittest.TestCase):
    """Runs the login-node command nested_cmd prints, with stand-in folders, sockets and ssh."""

    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.t))
        self.run_dir = self.t / "run/user" / str(os.getuid())
        self.tmp_dir = self.t / "tmp"
        self.home = self.t / "home"
        for d in (self.run_dir, self.tmp_dir, self.home / ".ssh", self.t / "bin"):
            d.mkdir(parents=True)
        stub = self.t / "bin/ssh"
        stub.write_text(STUB_SSH)
        stub.chmod(0o755)

    def sock(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        s = socket.socket(socket.AF_UNIX)
        s.bind(str(path))
        self.addCleanup(s.close)
        return str(path)

    def route(self, node, live, never=""):
        fn = subprocess.run(["sed", "-n", "/^nested_cmd() {/,/^}/p", str(ROOT / "mctl")],
                            stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout
        env = dict(os.environ, NEVER_CONTACT=never, C48="connect")
        gen = subprocess.run(["bash", "-c", fn + '\nnested_cmd "$0" hostname', node], env=env,
                             stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout
        gen = gen.replace(" /tmp/", " " + str(self.tmp_dir) + "/").replace("/run/user/", str(self.t) + "/run/user/")
        env = dict(os.environ, HOME=str(self.home), LIVE=" ".join(live),
                   PATH=str(self.t / "bin") + os.pathsep + os.environ["PATH"])
        return subprocess.run(["bash", "-c", gen], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True).stdout.strip()

    def test_runtime_folder_first_then_tmp_then_home(self):
        home = self.sock(self.home / ".ssh/pc-shared/node7-reconnected.sock")
        tmp = self.sock(self.tmp_dir / "pc-shared-u/node7-reconnected.sock")
        run = self.sock(self.run_dir / "pc-shared/node7-reconnected.sock")
        self.assertEqual(self.route("node7", [home, tmp, run]), "used:" + run)
        self.assertEqual(self.route("node7", [home, tmp]), "used:" + tmp)
        self.assertEqual(self.route("node7", [home]), "used:" + home)
        self.assertEqual(self.route("node7", []), "")

    def test_other_node_with_a_longer_name_is_not_used(self):
        other = self.sock(self.run_dir / "pc-shared/node70-reconnected.sock")
        mine = self.sock(self.home / ".ssh/pc-shared/node7-reconnected.sock")
        self.assertEqual(self.route("node7", [other, mine]), "used:" + mine)
        self.assertEqual(self.route("node7", [other]), "")

    def test_never_contact_sockets_are_skipped(self):
        bad = self.sock(self.run_dir / "pc-shared/node7-via-Forbidden.sock")
        good = self.sock(self.tmp_dir / "pc-shared-u/node7-reconnected.sock")
        self.assertEqual(self.route("node7", [bad, good], never="forbidden offlimits"), "used:" + good)
        self.assertEqual(self.route("node7", [bad], never="forbidden"), "")
        self.assertEqual(self.route("node7", [bad]), "used:" + bad)

    def test_never_contact_word_higher_in_the_path_does_not_block(self):
        # e.g. a NEVER_CONTACT word that happens to be part of the home path must not hide the node's socket
        good = self.sock(self.home / ".ssh/pc-shared/node7-reconnected.sock")
        self.assertIn("home", good)
        self.assertEqual(self.route("node7", [good], never="home"), "used:" + good)


if __name__ == "__main__":
    unittest.main()
