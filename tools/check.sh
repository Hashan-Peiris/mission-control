#!/usr/bin/env bash
# Quick checks before committing or deploying: syntax of every script, Python 3.6 compatibility of the
# code that runs on the cluster nodes, and pyflakes when it is installed.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
bash -n mctl lib/*.sh tools/*.sh tools/hooks/pre-commit tools/hooks/pre-push
python3 - skills/*/SKILL.md <<'EOF'
# Agent skills (skills/<name>/SKILL.md) must load in both Codex and Claude Code: the stricter rules of the two apply.
import ast, glob, os, re, sys
for f in sys.argv[1:]:
    d = os.path.dirname(f)
    txt = open(f, encoding="utf-8").read()
    m = re.match(r"---\n(.*?)\n---\n(.*)$", txt, re.S)
    assert m, "%s: needs YAML frontmatter between --- lines" % f
    fm = dict(re.match(r"^([a-z_-]+):\s*(.*)$", x).groups() for x in m.group(1).splitlines() if x.strip())
    name, desc = fm.get("name", ""), fm.get("description", "")
    assert set(fm) == {"name", "description"}, "%s: frontmatter keeps only name and description" % f
    assert re.match(r"^[a-z0-9-]{1,64}$", name) and name == os.path.basename(d), "%s: name must match the folder, a-z 0-9 -" % f
    assert not re.search(r"anthropic|claude", name), "%s: name can't contain anthropic or claude" % f
    assert 0 < len(desc) <= 1024 and not re.search(r"[<>]", desc), "%s: description 1-1024 characters, no < or >" % f
    assert len(m.group(2).splitlines()) < 500, "%s: body must stay under 500 lines" % f
    for link in re.findall(r"\]\(([^)#]+)\)", m.group(2)):
        assert os.path.exists(os.path.join(d, link)), "%s: broken link %s" % (f, link)
    for py in glob.glob(os.path.join(d, "scripts", "*.py")):   # skill scripts run on the nodes (Python 3.6)
        ast.parse(open(py, encoding="utf-8").read(), feature_version=(3, 6))
EOF
python3 - lib/*.py <<'EOF'
import ast, sys
for f in sys.argv[1:]:
    src = open(f, encoding="utf-8").read()
    compile(src, f, "exec")
# remote_digest.py and question.py run on the cluster nodes, which have Python 3.6
for f in ("lib/remote_digest.py", "lib/question.py", "lib/campaign_read.py"):   # these run on the nodes too
    ast.parse(open(f, encoding="utf-8").read(), feature_version=(3, 6))
EOF
if python3 -m pyflakes --version > /dev/null 2>&1; then
  python3 -m pyflakes lib/*.py
fi
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
echo "checks passed"
