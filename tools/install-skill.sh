#!/usr/bin/env bash
# Install the mission-control-protocol agent skill for Codex and Claude Code on the machine you run this on
# (the node where your goal sessions run). Copies files into your home folder only; nothing else changes.
#
#   bash tools/install-skill.sh               install or update for both agents
#   bash tools/install-skill.sh --uninstall   remove it again
#
# Codex reads user skills from ~/.agents/skills, Claude Code from ~/.claude/skills.
# Older Codex releases read ~/.codex/skills instead: if `/skills` in Codex doesn't list the skill after a restart,
# set CODEX_SKILLS_DIR=~/.codex/skills and run this again.
set -euo pipefail
name=mission-control-protocol
src="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/skills/$name"
[ -f "$src/SKILL.md" ] || { echo "Can't find $src/SKILL.md" >&2; exit 1; }
dirs=("${CODEX_SKILLS_DIR:-$HOME/.agents/skills}" "${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}")

if [ "${1:-}" = "--uninstall" ]; then
  for d in "${dirs[@]}"; do
    [ -d "$d/$name" ] && rm -rf "${d:?}/$name" && echo "Removed $d/$name"
  done
  exit 0
fi

for d in "${dirs[@]}"; do
  mkdir -p "$d"
  tmp="$d/.$name.new.$$"
  rm -rf "$tmp"
  cp -R "$src" "$tmp"
  chmod +x "$tmp/scripts/"*.py 2> /dev/null || true
  rm -rf "${d:?}/$name" && mv "$tmp" "$d/$name"   # swap in whole, so an agent never reads a half-copied skill
  echo "Installed $d/$name"
done
echo "New sessions see it at once (Codex: /skills or \$$name; Claude Code: /$name)."
echo "Running sessions: Codex picks up new skills by itself; restart Claude Code sessions, or ask them to read"
echo "  ${dirs[1]}/$name/SKILL.md"
