"""UI regression tests using only the local synthetic collector sample."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_slurm_sessions import analyze_sample, mc, write_sample


class DashboardViews(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        write_sample(self.root)
        analyze_sample(self.root)
        self.overview = json.loads((self.root / "state/snapshot.json").read_text())
        self.session = json.loads((self.root / "state/goals/Run.json").read_text())

    def test_every_decision_is_available_beyond_twenty(self):
        items = [dict(key="flag-%s" % n, area="goal", goal="Run", gkey="Run", id="I%05x" % n, title="Sample <&> %d" % n,
                      sev="amber" if n == 3 else "red", detail="Output %d" % n, action="Check", needs_you=True)
                 for n in range(29)]
        self.overview["flags"] = items
        page = mc.render_overview(self.overview)
        self.assertIn('class="attention-total">29<', page)
        self.assertIn("28 red", page)
        self.assertIn("1 amber", page)
        self.assertEqual(page.count('class="to-session" href="goals/Run.html"'), 29)
        self.assertIn("Sample &lt;&amp;&gt; 28", page)
        self.assertIn('data-citem="I0001c"', page)
        self.assertLess(page.index('class="attention"'), page.index('id="tab-sessions"'))
        self.session["flags"] = items
        items[0].update(acked=dict(note="ok", t=mc.NOW, needs=True), needs_you=False, sev="ok")
        detail = mc.render(self.session)
        self.assertIn('class="attention-total">28<', detail)
        self.assertIn("Dismissed (1)", detail)
        self.assertIn('data-cop="unack"', detail)
        self.assertIn('data-cop="ask"', detail)

    def test_links_facts_and_session_controls(self):
        goal = next(g for g in self.overview["goals"] if g["key"] == "Run")
        goal.update(conv="Run.conversation.html", conv_count=1234, model="Example", context_left=24)
        card = mc.session_card(goal)
        for part in ('href="goals/Run.html"', 'href="goals/Run.conversation.html"', "1,234",
                     "Example", "24%", 'data-fold="session-Run"', 'data-sec="o:s:Run"'):
            self.assertIn(part, card)
        goal.update(ended=True, conv=None)
        card = mc.session_card(goal)
        self.assertIn('data-cop="forget"', card)
        self.assertNotIn('class="chat-link"', card)
        self.session["conv"] = dict(page="Run.conversation.html", count=1234)
        detail = mc.render(self.session)
        for control in ('data-act="esc"', 'data-act="copy"', 'data-act="end"', 'id="sendbtn"',
                        'href="Run.conversation.html"', 'id="tab-review"', 'id="tab-activity"'):
            self.assertIn(control, detail)

    def test_chat_and_campaign(self):
        self.session["conv"] = dict(counts={"user": 10, "agent": 90, "review": 5}, days=["sample"])
        with patch.object(mc, "MC_DIR", str(self.root)):
            mc.write_conv_page(self.session, self.overview["nav"])
        chat = (self.root / "goals/Run.conversation.html").read_text()
        for part in ('id="q"', 'id="jump"', 'id="f_user"', 'id="f_review"', 'id="sendtext"',
                     'id="chat-above"', 'id="chat-below"', 'src="conv/Run/sample.js"'):
            self.assertIn(part, chat)
        campaign = dict(c=dict(name="Test", host="node", every=5), title="Test", sev="amber",
                        items=[("amber", "Review this run", "Full <evidence> " * 100)])
        page = mc.CAMP.page_html(campaign, [], mc.NOW, mc)
        self.assertIn('data-sec="c:needs"', page)
        self.assertIn('id="hidden-bar"', page)
        self.assertIn("Full &lt;evidence&gt;", page)
