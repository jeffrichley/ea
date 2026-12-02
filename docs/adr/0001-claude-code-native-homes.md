# Agent homes are written natively for Claude Code

ea v1 runs every agent on Claude Code, so an agent's home is written in Claude Code's own formats (layered CLAUDE.md, `.claude/` hooks and deny rules, skills, settings), not in a neutral format that ea translates per agent CLI. A neutral format would cost effort now for users who don't exist yet and would weaken hooks-first rule enforcement, which has no clean equivalent in other CLIs. The daemon's session launcher is the only seam to other CLIs; a later Codex or Gemini launcher brings its own translation or its own homes, written against a real target. Decided in [Model layer: how other models plug in](https://github.com/jeffrichley/ea/issues/11).

## Consequences

Supporting a second agent CLI is weeks of work per CLI (homes, rules, hooks, compaction parity), not just a new launcher.
