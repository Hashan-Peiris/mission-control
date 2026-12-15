"""Shared-connection sockets are recognised wherever mctl's nested route looks for them."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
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


if __name__ == "__main__":
    unittest.main()
