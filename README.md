# Mission control

A dashboard and chat window for long-running Codex and Claude goal sessions on HPC clusters. It shows
what the agents are doing, whether they're sticking to the science, and whether compute is being
wasted, without you reading any reasoning traces. You can also message an agent from the page or
from your phone.

It was built for one researcher's setup and generalises from there:
- Windows PCs with WSL2 Ubuntu, sharing one folder through OneDrive (any synced folder works; a single
  machine works without one)
- Slurm clusters reached over SSH, where a script of yours opens long-lived shared connections
  (ControlMaster) to the login nodes and compute nodes. Rockfish and Skipjack are the reference
  clusters; others work through the same settings.
- agents running in tmux (or not) on compute nodes, login nodes or the PC itself

Mission control never logs in by itself. It only rides connections that already exist, so it can't
lock you out of a cluster with failed logins and never needs your credentials.

## What it looks like

The screenshots below come from a made-up demo: a Codex agent computing elastic constants with VASP
and a Claude Code agent fine-tuning a machine-learned potential, on one compute node. The pages follow
your system's dark or light setting. These examples use dark mode. The detailed evidence
screenshots below show the earlier theme.

**The dashboard.** Open **Needs you** to review all outstanding items, then expand any item to see
its evidence and actions. The count stays above the tabs even when the list is closed. **Agent usage**
shows limits and reset times. Under **Sessions**, search by name, host or agent and filter for running
sessions or those needing you. Choose a session name to open its page, **Chat** to go straight to its
conversation, or **Details** for the last update, progress, model and other facts. For ended or
unreachable sessions with saved messages, choose **History**. **Compute** shows
resources and watchdog items. **Campaigns** appears when there are campaign cards.

On a session page, **Open chat** goes to the full conversation. **Manage session** contains the
terminal command and session controls. **Overview** holds the latest messages and progress,
**Compute** shows jobs and resources, **Review** holds criteria and contract checks, and **Activity**
shows the timeline and tmux screen. On campaign pages, expand **Needs you** to read the evidence.

![The dashboard](docs/img/overview.png)

**The top bar** shows pinned shortcuts in your chosen order. Open **Sessions** and choose **Pin**
beside any session or campaign to keep its shortcut in the header. Choose **Pinned** to remove the pin.
Drag a pinned shortcut before or after another to change its position, including across rows. On touch
screens, drag the dotted grip. With the keyboard, focus a pin and press **Alt+Left** or **Alt+Right**.
Your pins and their order are saved in this browser for the dashboard address you use. They wrap
onto extra rows when space is tight. Automatic shortcuts use the remaining space, with red and amber items first. Above `NAV_MAX`
sessions (8 by default), automatic session shortcuts cover the current session and active alerts.

**Needs you, on a session page.** Every item says what makes it go away by itself and has Ask agent and
Dismiss. The agent's answers show under the item ("intended" here), and its requests are laid out as the
change, what it is for and why, with Allow for this request, Change the rule or Reject.

![Needs you](docs/img/needs-you.png)

**Scientific integrity.** Every watched setting in the agents' recent input files, checked against the
contract. A setting seen with several values can be locked to the ones you accept with one tap.

![Scientific integrity](docs/img/integrity.png)

**Memory.** What each compaction kept of the contract and your instructions, how the agent worked before
and after, and buttons to check what it remembers, remind it, or pin the rules in AGENTS.md.

![Memory across compactions](docs/img/memory.png)

**The conversation.** Everything you and the agents said, sub-agents included, with each compaction's
summary folded in place and a box to message the agent as if you were at its terminal. The chat
opens on the latest messages; earlier ones load by themselves as you scroll, and only a few hundred stay
in the page at a time, so even very long chats scroll smoothly. **Latest** jumps back to the newest
message. Search covers the full history. Open **Filter** for message roles and chronological order.
Role choices are saved for this session in the current browser tab. **Reset** restores the default
roles, including hidden approval reviews. The browser remembers your preferred order across chats.

![The conversation](docs/img/conversation.png)

**The working folder** (under Resources): its size over two days, what kind of files fill it, the biggest
files, and every 50 GB crossed. **On the phone**, the same pages, laid out for a narrow screen.

<p><img src="docs/img/storage.png" alt="The working folder" width="49%"> <img src="docs/img/phone-overview.png" alt="The dashboard on a phone" width="24%"> <img src="docs/img/phone-session.png" alt="A session page on a phone" width="24%"></p>

## Start it (once per machine)

Put this folder somewhere every machine can see (for example inside OneDrive), then in WSL Ubuntu:

```bash
bash /path/to/mission-control/mctl setup
```

On a machine where the folder is somewhere in OneDrive, this finds it by itself:

```bash
bash "$(ls -d /mnt/*/Users/*/OneDrive*{,/*,/*/*,/*/*/*}/mission-control 2>/dev/null | head -1)/mctl" setup
```

The first run creates `config.env` from `config.example.env`. Fill in at least:
- `CONNECT_CMD`: the alias you run to open your shared SSH connections (used in "run ..." hints)
- `NEVER_CONTACT`: hosts mission control must never touch, if any (matched anywhere in an alias, host
  name or socket name)
- `PRIMARY_HOST`: the always-on PC that collects
- `SJ_TARGET` and `NODES` if you use a second cluster or fixed compute nodes

Setup finds your cluster SSH aliases, checks each connection, installs the `mctl` command, starts
the background collector and opens the dashboard in your browser.

From then on, on every machine, just type **`mctl`**. It starts the collector if needed and opens
the dashboard. `mctl help` lists the other commands.

Only one machine collects at a time: `PRIMARY_HOST`. The others stand by and show the same dashboard
through the shared folder. A standby machine takes over by itself if the primary stops for about half
an hour, but only if it has shared connections of its own. (It judges this by watching the primary's
heartbeat file change, so a laptop with a drifting clock or a slow OneDrive doesn't jump in.)

After that you don't need to do anything else:
- The collector refreshes every 5 minutes. It restarts by itself whenever you open a WSL shell.
- Open pages keep themselves current. Opened with `mctl` (or on your phone), a page updates in place
  within about 15 s of new data, keeping your scroll position, open blocks and any message you're typing.
  Opened straight from the shared folder, it reloads every 2 minutes. Click the "Updated ..." status to
  ask the collector for fresh data right away (at most once every 4 minutes).
- If a connection drops, the dashboard turns red and tells you to run your connection script. The next
  cycle picks the connection up again.
- A compute-node connection your script opens on a login node should keep its socket in a node-local
  folder, such as `/run/user/<uid>/` (mission control looks there first, then `/tmp`, then `~/.ssh`, and only
  uses sockets you own whose name holds the node's name as a whole word). Your home is shared by all login
  nodes, so a socket there looks dead from the other nodes, and an ssh run on one of them can delete it
  while the connection itself keeps running. `/run/user/<uid>` lasts only while you have a session on that
  login node; your connection script's own login connection normally keeps one open, and if it drops, run
  the script again.
- `dashboard.html` sits in the shared folder, so it syncs to your other devices.

## Message an agent from the dashboard

Each session page has a box under "Agent's latest words". Type as you would in the agent's terminal
and press Enter (Shift+Enter for a new line). Mission control pastes it into that tmux pane and
presses Enter, then shows the agent's screen a few seconds later. It works for Codex and Claude.
- It works on the dashboard opened with `mctl` (http://localhost:8765). The same page opened straight
  from the shared folder is read-only.
- It goes through the machine's own shared connections, so a machine without them can't send.
- If the agent's screen shows an approval or y/n question, it holds the message (typing could answer
  the question), shows the question with its answers as buttons, and offers "Send anyway". Only the
  bottom of the screen counts and the agent's own words are skipped, so "approved" in something the
  agent wrote doesn't hold your message.
- From WSL: `mctl send --goal NAME "please continue"`. Every message sent is logged in
  ~/.local/state/mission-control/sent.log on that machine.
- Safety: the page server listens only on this machine and every send needs a secret key that only its
  own pages carry, so no website or other program can type into your sessions. `WEB_SERVER=0` in
  config.env turns it off.

## Start a new session from the dashboard

Click **+ New session** in the top bar (on the dashboard opened with `mctl`, or on your phone).
- Pick the agent (Codex or Claude), then the model and thinking level. The lists come from the agents
  installed on the node, so they stay current. For Codex you also pick the command that starts it: your
  own launchers such as `codex_chat` or `codex_api` each use their own account. The one your running
  sessions use is preselected.
- How much of each agent's usage is left shows at the top: Codex from its own session logs, Claude from
  what Claude Code reports to the status line of sessions started here (your own status line still shows).
- Give it a name: that is the tmux session name. The folder defaults to a new folder of that name next to
  your other sessions' folders (`LAUNCH_ROOT` in config.env changes that). Your first message can send the
  agent anywhere else.
- The first message is optional. Long ones are saved in the folder as `START_TASK.md` (or `START_GOAL.md`)
  and the agent is asked to read it. Tick "Make it a Codex goal" to start it with `/goal`.
- **Check** tests everything without starting anything. **Start session** opens a login shell in tmux on the
  node, starts the agent, waits until it is ready and types your first message. If the agent asks something
  first (trusting a new folder, signing in, an update), its screen shows in the dialog and you answer there.
- From WSL: `mctl launch --name NAME --agent codex --cmd codex_chat --model gpt-6.2-astra --effort high --check`

## Talking with the agent about what the page shows

Every item on a session page (Needs you, Scientific integrity, Watchdog) has a short id (like `I3fa21`),
a line saying what makes it go away by itself, and two buttons:
- **Ask agent** sends the agent that item (or, with "Ask the agent about all", every red and amber item
  in the section) with its id and your question (or "is this intended? fix it if not"). The agent answers
  one line per item, `I3fa21: fixed | intended | explained | working | need_decision - reason`, in its
  reply or in `.mc/answers.jsonl` in its folder, and the answer shows under the item. An item shows as
  asked only once the message went out; the dashboard collects again about 2 minutes later so the answer
  shows up sooner, and a sleeping or busy agent answers when it gets to it.
- **Dismiss** (or **Accept the answer**, once the agent has explained) hides an item you judge a non-issue:
  it stops counting and folds into "Dismissed (N)" at the end of its section until it changes, for 7 days
  at most. **Bring back** undoes it. Only the agent's requests can't be dismissed: approve or reject them.
  The overview's Needs you list has **Ask agent** and **Dismiss** under each item too; a dismissed one is
  brought back from its session page.

Decisions on the contract go both ways too: the agent asks for a change in `.mc/requests.jsonl`
(setting, value, why, scope) and you choose **Allow for this request** (recorded as an amendment, the rule
stays), **Change the rule** (the rule itself is widened), or **Reject**; the agent is told either way, and
every change you make yourself (lock, unlock, allow, criteria, Make binding) is sent to it as well. The agent
can also propose acceptance criteria there (`"criterion": "..."`), which you add one by one or with
**Add all**.
Edits that only mention a setting in notes or docs (`.md`, `.txt`, ...) or in unit tests (`tests/test_*.py`)
are not counted as changes, a value ends at a backslash or a quote (so `"ALGO = All\nISEARCH"` reads as
`All`), values are compared the way VASP reads them (`0.10` = `0.1`, `T` = `.TRUE.`, `Acc` = `Accurate`), and an edit the
agent already asked you about shows as "waiting for your decision" instead of a second alarm.

## Memory across compactions and long runs

Long goal sessions compact their context: the agent carries on from a summary it wrote itself, and that is where
constraints tend to get lost. The Memory card on each session page checks every compaction:
- **Kept**: how many of the contract's rules and limits, its acceptance criteria and your standing instructions appear
  in that summary, and which ones it left out. Rules count only with their value ("ENCUT 520 eV" counts, "ENCUT" alone
  doesn't).
- **Before → after**: contract-breaking edits, failed commands and repeated commands in the hours before and after,
  and how long the agent took to get back to real work (an edit, a submission or a plan update).
- **Check what it remembers** asks the agent to list its goal, rules, limits, criteria, your instructions and next steps
  from memory (lines starting `GOAL:`, `RULE:`, ...) and scores the answer the same way. **Remind it of the contract**
  sends them again.

A summary or memory check that leaves out a rule or limit, or a jump in breaks or failures after a compaction, becomes
an item on the page, and so do hours of work with no plan step finished and the same command run over and over. The
summaries themselves show, folded, in the conversation. Compactions from before this was added are read once from the
session's log.

## Real progress and milestones

"Is anything actually getting done?" should not depend on what an agent says about itself. Each session card has a
line **Last real progress 3 h ago · job 12345 finished**, and each session page a **Progress** card. Real progress is:
- a Slurm job of this session (started from its folder) that **finished cleanly**: COMPLETED, exit 0, after at least
  10 minutes;
- a **milestone** the agent marked done in `.mc/milestones.json`;
- an **acceptance criterion** that came to be met.

The card also shows how many messages and tool calls the agent made since then, and what is running now: its Slurm
jobs, and other watched machines the agent mentioned in the last day with how busy they are.

**Milestones.** "Ask the agent to keep milestones" asks it for 4 to 8 plain-words steps covering the whole goal, in
`.mc/milestones.json` in its folder, pinned in AGENTS.md:

```json
{"updated": "<ISO time>", "milestones": [{"id": "M1", "title": "...", "status": "done|doing|todo|blocked",
  "evidence": "job id or file that proves it", "done_at": "<ISO time or empty>"}]}
```

The Plan tile then shows **Milestones 2 / 6** and the step in progress. Milestones already done when the list first
appears show as done but don't count as new progress (agents tend to stamp them with the time they wrote the list). After
that, a milestone that turns done counts at its `done_at`, or when mission control first saw it done.

**No real progress in N h** (amber) appears when nothing finished, was marked done or was met for `PROGRESS_HOURS`
(default 12) while the agent kept sending messages or making tool calls, and none of its jobs is running (and no
machine it mentions is busy). A Codex agent waiting on a long background command while its jobs queue shows as
"Waiting on its jobs", not as silent.

**Machines you want full.** List them in `KEEP_FULL` (for example a free machine you run work on directly). One that
ran below `KEEP_FULL_PCT` (default 90) of its cores over both the last minute and the last 15 minutes becomes an amber
item, so a run that just ended while the next one starts doesn't count.

## Calculation campaigns

Some work is not one agent session but a production campaign run by its own controller (a ledger, a status file, a
supervisor writing notes), for example a threshold-energy campaign of hundreds of MD ladders. Mission control can follow
such a campaign from its own page, even when no agent session is open.

List each campaign on one line of `campaigns.conf` in the shared folder (it names your hosts and folders, so it is never
committed; `campaigns.example.conf` shows the format):

```
# name     host     workspace                            minutes   title
CuNi-Ed    node12   /work/me/cuni_threshold/workspace    30        CuNi FCC threshold energies
```

When a campaign's refresh is due (every `CAMPAIGN_EVERY` minutes, 30 by default, or the minutes on its line), the
collector makes **one read-only call** on its host: `lib/campaign_read.py`, fed to `python3 -B - <workspace>`, runs
the campaign's own exporter `tools/dashboard.py <workspace> --json` and adds its notes files (`status/STATUS.md`,
`status/ISSUES.md`, the supervisor's log and morning summary, the report). Nothing is written in the workspace and
nothing keeps running there. A failed read keeps the last good data and is retried after 10 minutes. `mctl campaigns`
lists the campaigns and how each read went.

Each campaign gets a card on the overview, a pill in the top bar and a page, `campaigns/<name>.html`, built for a phone:

- **Header and Needs you**: state, when it was read and how old the controller's heartbeat was then, and anything that
  needs you: a pause or auto-pause, a stop or pause file, a heartbeat older than `CAMPAIGN_STALE_MIN` (15 min), held
  ladders waiting for a decision, early-stop audit misses, GPU-hours near the cap, little free disk, a failed read.
- **Overview**: the current look and the next one, GPU-hours against the cap, what is running; per species, one square
  per ladder of the look (filled when closed, amber when held, outlined while it runs), the mean Ed with the
  controller's 95% interval (the one its stopping rule uses) and the descriptive t-based one, the half-width against
  the target with a rough count of ladders needed at today's spread; a chart of every closed ladder's Ed; and how the
  mean and its half-width converge.
- **Ladders**: every ladder with its trace (energies tried, coloured by outcome), filtered by state and species.
- **Held** (when the controller has held ladders): each held run's evidence (collision close-up, recoil energy,
  temperatures, readouts, checks) and a step-by-step decision: count it, keep it held, or drop it, with a note. The
  decision runs the campaign's own `bin/ed review-hold` (or `exclude-hold`) on its host through your SSH connection,
  as you. Only the one campaign named in `MC_REVIEW_TARGET` (config.env, `host:workspace`) may record decisions; with
  it unset, every decision is refused.
- **Explore**: pick any ladder and energy (or a trial number) to see the same evidence panel for any finished run. It
  runs a small read-only script on the campaign's host (it opens the ledger read-only and writes nothing), only when
  you press Show; a panel is kept for 15 minutes. Every campaign in `campaigns.conf` may use it. For a campaign read
  from a copy on another cluster, `CAMPAIGN_PYTHON` names an interpreter that exists there and `CAMPAIGN_PATH_MAP`
  rewrites the recorded run folders to the copy's (see `config.example.env`); both are off unless set.
- **Compute**: GPU-hours over time, every running job by backend with its ladder and energy, jobs and ladders by state.
- **Notes**: the supervisor's latest entries, the controller's issues and diagnostics (early-stop audit, protocol
  versions and deviations), protected runs, and the status and report files.

One colour per species, used the same way everywhere; green, amber and red only for status.

## Terms: what the agents' words mean

Long sessions grow their own vocabulary: model labels, stage names, and ordinary words used in a private sense
("qualified", "sealed", "exposed"). Agents rarely define them. The Terms card on each session page keeps track:
- **Word list.** "Ask the agent to keep a word list" asks it to write each new term and its meaning to
  `.mc/glossary.jsonl` in its folder (`{"term", "meaning", "by", "ts"}`, plus `"why"` when a meaning changes), to define
  new words the first time it uses them, and to pin that rule in AGENTS.md so it survives compactions.
- **Point at a word.** Underlined words in the chat open their meaning: who used it first and when, who defined it
  first, how often the main agent and each sub-agent use it, and any older meanings. Select any other word or phrase to
  ask what it means; one message asks about every waiting word, and each answer (`T1a2b3: meaning`) files itself.
- **Meanings that move.** A newer meaning from the same agent shows as "changed", with before and after. Different
  meanings from the main agent and a sub-agent show as "defined differently". "Used differently lately?" is an
  automatic hint from the words around a term, early compared with recent (and main agent compared with sub-agents);
  it can also mean the topic simply moved, so **Question this** sends the agent the quotes and asks.
- **Contract words are pinned.** When a word the contract uses gets a new meaning, that is an item waiting for you:
  accept the new meaning, or keep the pinned one (the agent is told).
- **Used often, never explained** lists frequent coinages nobody has defined. **I know this** hides a word on every
  session. New and changed words appear in the morning brief.

## Answer the agent's questions

When an agent asks something (Codex or Claude approval prompts, a numbered menu, a y/n question), the
session's "Needs you" card shows the question and one button per answer. Pressing one (and confirming)
types that answer into the session: the arrow keys to the option, then Enter. The screen is read again
first, so if the question changed in the meantime nothing is pressed. Questions that need a typed answer:
write it in the message box and use "Send anyway". From WSL: `mctl answer --goal NAME --choice 2 --sig SIG`
(the page fills in the question's signature).

## Teach the agents the protocol (one skill for Codex and Claude)

`skills/mission-control-protocol/` is an agent skill that both Codex and Claude Code load. It tells an agent what
mission control sees, how to keep `.mc/milestones.json`, `.mc/glossary.jsonl` and `DECISIONS.md`, how to ask for a
contract change in `.mc/requests.jsonl`, how to answer item ids (`I3fa21: fixed - ...`), word ids and memory checks,
and how to report to you (evidence first, plain words, no claims without a measured test). It ships a checker,
`scripts/check_mc_files.py` (Python 3.6, standard library only), that tells the agent when a file is one mission
control can't read.

Install it once on each node where your agents run (it copies into `~/.agents/skills` for Codex and
`~/.claude/skills` for Claude Code, nothing else):

```bash
git clone --depth 1 https://github.com/Hashan-Peiris/mission-control.git /tmp/mc-skill \
  && bash /tmp/mc-skill/tools/install-skill.sh && rm -rf /tmp/mc-skill
```

Run the same line again to update; `--uninstall` removes it. Agents pick it up by themselves when a message starts
with `[mission control]` or mentions milestones, the contract or an item id; you can also call it by name
(`$mission-control-protocol` in Codex, `/mission-control-protocol` in Claude Code). The skill asks each agent to add
a short "Mission control" section to AGENTS.md (and `@AGENTS.md` to CLAUDE.md), so the rules survive compactions.

## Session buttons

On an active tmux session page, open **Manage session** for **Interrupt** (presses Esc: the agent stops what it is doing and waits),
**Copy terminal command** (the ssh/tmux command that opens the session in your own terminal) and
**End session** (closes its tmux session after you type its name; the conversation stays in the agent's
logs, so `codex resume` or `claude --resume` can continue it).

## Desktop alerts

Turn on **Desktop alerts** at the top of the dashboard: while any mission control tab is open, a new red item
(an agent waiting for you, failing jobs, a lost connection) pops up as a notification.

## On your phone

Phone access goes through Tailscale, a private network of only your own devices; nothing is opened to
the internet. One-time setup:
1. Install Tailscale for Windows on the collecting PC (https://tailscale.com/download) and sign in.
2. Install the Tailscale app on your phone and sign in with the same account.
3. In WSL on that PC, run `mctl phone`. It shares the dashboard with your tailnet and prints the
   address to open on your phone (https://<pc-name>.<your-tailnet>.ts.net/). If Tailscale asks you to
   enable HTTPS for your tailnet, follow its link once.

The phone gets the same pages, including chat with the agents. Only your own Tailscale login is let
in; anything else from outside is refused. `tailscale serve reset` on that PC stops sharing.

## Every running agent, no configuration

Every Codex or Claude session that is running right now shows up on its own. You don't edit any files
when you start a new tmux session.
- Where it looks: every tmux session on the nodes in `NODES`, the Rockfish and Skipjack login nodes,
  this PC's WSL, and any node your connection script keeps a shared connection to on the Rockfish login
  node. Agents running outside tmux (screen, nohup, an IDE terminal) are found too and named
  "codex in <folder>".
- For an interactive `srun --pty` or `salloc` session, leave the agent visible in the active tmux pane.
  The login node matches its screen and the step's working folder to the most recently updated main
  transcript in the shared home. It checks the last four dates under `~/.codex*/sessions/` and the
  matching project under `~/.claude*/projects/`. No compute-node connection or extra job step is needed.
  If you change folders inside the allocation or two panes match the same log, the conversation may
  be unavailable. Send and Answer still use the login-node pane.
- `dashboard.html` is the overview: one card per session, grouped by host, with what the agent is doing
  now (working, sleeping until a check, waiting for you, silent) and its latest words.
- The bar at the top of every page lists all sessions with a status dot; one click switches between them.
- Each session page opens with the agent's latest words. Every agent message shows the model and
  reasoning level that wrote it. Click the goal or the folder in the header to see them in full.
  "Full conversation" shows the whole history, colour-coded: you, the agent, sub-agents, events and
  Codex's approval reviewer (hidden by default). Search and filters sit at the top.
- Each goal has its own contract, `contract/<tmux session name>.md`. It keeps itself up to date (see
  "The contract keeps itself current" below).
- To watch only some sessions, set `GOALS="MY_GOAL OTHER"` instead of `auto`.
  `LOGIN_DIGESTS=0` and `AUTO_NODES=0` turn off the login-node and auto-node searches.
- If a node goes down, its goals stay on the overview as "node unreachable" until it's back.

## More machines: other servers, HPC nodes, your PCs

`HOSTS` in config.env adds machines to watch, the same way as the Rockfish nodes:
- `HOSTS="myserver"`: an ssh alias your connection script keeps a shared connection to on this PC.
- `HOSTS="node12@gateway"`: a machine reached from another host (here `gateway`) through the shared
  connection your script left there, the way the Rockfish nodes are reached from the login node.
- `/15` after a name checks it only every 15 minutes, e.g. `HOSTS="myserver/15 node12@gateway"`.
- These are optional: one that is offline (say its VPN is down) just doesn't show, with no alarms.
- `mctl hosts` lists what is watched and the live shared connections you could add;
  `mctl hosts add NAME` and `mctl hosts remove NAME` edit `HOSTS` for every machine.
- Your other PCs: a PC that stands by (not collecting) publishes its own WSL sessions to the shared folder
  (`state/pcs/`), so your laptops' sessions show up on the dashboard too, and you can message,
  answer, interrupt and start sessions on them. Those requests go straight to the other PC over Tailscale
  (under a second). When Tailscale can't get through (a VPN such as Proton or a university VPN in the way,
  Tailscale off, the PC asleep), they go through the shared folder instead (`state/inbox/` and
  `state/outbox/`, about a minute, as fast as OneDrive syncs). The reply says which way it went.
  The same route lets a laptop's dashboard act through the PC that has the connections.
  Each PC's collector shares its server with your own Tailscale devices by itself (the same as
  `mctl phone`); `RELAY_TAILSCALE=0` in config.env keeps everything on the shared folder.
  `PUBLISH_PC=0` in a machine's config turns publishing off.
- New session lists every watched host with its own accounts, models and starting folder.
- Hide anything you don't need: hover over a block and click its x (that browser only; the
  "Hidden here" bar at the top brings it back). `mctl hide` lists the block names, and
  `mctl hide screen watchdog` or `mctl hide "codex in my-folder"` hides them on every machine;
  `mctl unhide NAME` undoes it.
- An ended session's card stays for a day. **Remove** on the card (or **Remove from dashboard** on its
  page) takes it off on every machine; nothing is sent to the node, and it comes back by itself if a
  session of that name runs again (`state/goals_forgot.json` holds the removals for 8 days).

## The contract keeps itself current

Every collection, each goal's contract is brought up to date by itself, under one rule: **automatic
changes only add or tighten**. Anything that would loosen a rule waits under "Waiting for your OK" and in
the "Needs you" card, with Approve and Reject buttons.
- **The goal's own instructions**: `START_GOAL.md`, `START_TASK.md` or `GOAL.md` in the agent's folder,
  and the Codex goal text, are read every cycle. Settings (`ENCUT = 520`, `PREC = Accurate`), allowed and
  forbidden clusters ("Rockfish Slurm only", "no Skipjack"), budgets ("100,000 SU ceiling"), CPU caps
  ("node CPU at or below 50%") and result targets ("below 2 meV/atom") become contract lines tagged
  `# from START_GOAL.md`.
- **The run files**: the input files are scanned for VASP (INCAR, POTCAR pseudopotentials), DeePMD
  (training input.json) and LAMMPS settings. A value every recent input file agrees on (5 files or more,
  over two collections) is locked, tagged `# learned`. Settings that differ by structure are left alone.
- **The goal text** follows the Codex goal while it is the auto-filled copy; one you wrote yourself is
  kept, with a note when the Codex goal changes.
- **Compute** always lists the hosts mission control watches and the ones it never contacts.
- **Old copies** (contracts of sessions gone for 3 days) move to `contract/old/` and come back if the
  session returns.
- Breaks of an automatic rule show amber with "Keep the rule" and "Allow" buttons; breaks of your own
  rules show red. Jobs on a cluster the contract doesn't allow, budget use and CPU caps are checked too.

Changing it from the page, in the Scientific integrity card: Lock, Unlock or Keep each setting, add a
rule or an acceptance criterion, and press "Make binding" next to any instruction you sent (or right after
sending one). A rule you unlock or remove is never locked again automatically. Each change you make is
also sent to the agent as a short message ("ENCUT is no longer locked; you may choose its value..."), so
it plans with the new rule; `CONTRACT_TELL_AGENT=0` in config.env turns that off.

**The agent asks permission**: "Tell the agent how to ask" sends it the protected settings and the way to
ask: one JSON line in `.mc/requests.jsonl` in its folder, e.g.
`{"id": "R1", "param": "ENCUT", "value": "600", "why": "cutoff convergence check"}`. The request shows up
in "Needs you" with Approve and Reject; either way the agent gets a message with your answer.

You can still edit the file by hand any time (the OneDrive phone app works too); remove a line's `# ...`
tag to make it yours.

## Daily use

| Command | What it does |
|---|---|
| `mctl status` | One-screen text summary of all goals (`--goal NAME` for one) |
| `mctl goals` | List the goals mission control sees |
| `mctl campaigns` | List the calculation campaigns in `campaigns.conf` and how their last read went |
| `mctl open` | Open the dashboard |
| `mctl peek mlip` | Live tmux screen of a goal (read-only; any unique prefix of the session name works) |
| `mctl amend --goal mlip "force target applies to bcc too"` | Add a dated amendment to that goal's contract |
| `mctl promote U1a2b3c` | Make one of your TUI instructions binding (it knows which goal it came from) |
| `mctl referee [goal]` | Second-model review (all goals if none named) |
| `mctl doctor` | Re-check every connection |
| `mctl restart` | Restart the collector |

With a single goal running, you can leave out `--goal`.

## What it checks

- **Goal**: Is the agent alive in tmux? Is it waiting for your approval, quiet, or stalled?
  It also shows the agent's own plan, context compactions (a known cause of goal drift),
  quota and token budget.
- **Science**: Each goal's contract lists watched parameters, kept current from the goal's instructions
  and its run files (see above). Mission control then flags:
  - every agent edit that breaks a rule
  - every recent input file that breaks a rule
  - "shortcut" wording such as "to save time", "placeholder" or "loosened"

  An instruction you typed in the TUI that names the new value counts as permission.
- **Results**: Write targets in plain English under "Acceptance criteria" in the contract, for
  example `- DeePMD test energy RMSE below 20 meV/atom` or `- force RMSE under 100 meV/Å`. Targets
  stated in your goal are picked up automatically. Each target is checked against real `dp test`
  output, from the agent's own commands or from `*test*.log` files, with lcurve.out as a fallback.
  Mission control also flags:
  - an agent saying a target is met when the test output says it isn't
  - an agent reporting a better number than any test produced
  - testing on systems that are in the model's training data
  - tests on fewer than 50 frames

  For any other number, add `- custom: label | regex with one (number) group | <= value`.
  Targets that aren't numbers go to the referee.
- **Compute**: Running and pending jobs come from Slurm, not from what the agents say. It also flags:
  - share of idle or failed core-hours over 48 h
  - bursts of quick failures while they may still be happening (cleared once a later job runs fine),
    duplicate submissions (tasks of one array job don't count) and long-pending jobs (jobs on hold
    are shown as a note, jobs waiting on another job are left alone, and jobs whose dependency failed
    are flagged because they can never start).
  - low CPU efficiency
  - idle GPUs that are holding memory
  - which agent submitted each job

The main Compute tab shows the account queue. A session's Compute tab includes its interactive allocation
when the step or agent footer identifies the job on that cluster. Other jobs are linked by a recorded
submission or the most specific matching working folder. Jobs with ambiguous ownership appear only
on the main dashboard.

## Optional extras (edit `config.env`)

- **Phone pushes**: set `NTFY_TOPIC` to a long random name and subscribe to it in the free ntfy
  app. You'll get new red/amber alerts plus a morning brief. Topics on ntfy.sh are public by name,
  so pick something known only to you/team.
- **Referee**: set `REFEREE_CMD="claude -p"` (or `codex exec -`) and `REFEREE_EVERY_H=6`. A second
  model then reviews the contract, your instructions and the evidence every 6 h. Its verdict appears
  on the dashboard.
- **Agent decision notes**: paste `AGENT_INSTRUCTIONS.md` into the TUI once (or install the agent skill
  above, which includes it). The agents' reasons then show up in the timeline.

## Safety

Mission control reads session logs, the tmux screen (`capture-pane`), `squeue`/`sacct`/`sinfo`
and node load. It acts only when you press a button on its pages (or run the matching `mctl` command):
it types a message you send, presses Esc for Interrupt, starts a session you set up in the New session
dialog, or ends a session after you type its name. It never submits or cancels jobs, never logs in by
itself and never contacts a host listed in `NEVER_CONTACT`. Each cycle sends a few hundred KB. A calculation campaign adds one read-only call
per campaign every 30 minutes (about 30 to 100 KB).

## Developing

Work in a clone outside OneDrive (git and OneDrive syncing the same `.git` folder don't mix), then
deploy into the shared folder the machines run from:

```bash
git clone https://github.com/Hashan-Peiris/mission-control.git ~/src/mission-control
cd ~/src/mission-control
git config core.hooksPath tools/hooks   # once: blocks commits of collected data, settings or credentials
# ...edit...
tools/check.sh                          # syntax checks (also run by the hook and by deploy)
tools/deploy.sh                         # copies the code into the shared folder
git commit -am "what changed" && git push
```

`tools/deploy.sh` copies code and docs only: your settings, contracts and collected data in the
shared folder are never touched. Every machine picks up the new code within about 5 minutes.
See SECURITY.md for what must never be committed.
