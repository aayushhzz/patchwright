# Unverified Runner Fields

Confirm these Claude Code hook/settings details on the local Claude Code version before relying on them in production:

- UNVERIFIED: `tool_response` key in the `PostToolUse` payload (`harness/hooks/trace.py` tolerates its absence).
- UNVERIFIED: `$CLAUDE_PROJECT_DIR` expansion in hook `command` strings (fallback: relative path from repo root; `trace.py` and `gate.py` also honor payload `cwd` for git worktrees).
- UNVERIFIED: `permissions.ask` key behavior in `.claude/settings.json`.
- UNVERIFIED: Rule syntax `Tool(specifier)` (`Edit(src/**)`, `Bash(python3:*)`, etc.).
