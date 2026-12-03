# Coding standards

Read this when **reviewing** a diff, with the ticket and the PR description beside it.
Every rule here is a judgement call: something a person has to weigh against the change
in front of them. A rule a tool can decide lives in the gate (`just check`) instead, and
leaves this file the day the gate learns it.

Hold the **diff** to these rules, not the code around it: older code predates them. A
breach is a finding; cite the rule by its bold name. The issue number after a rule is
where it was earned; `stagehand#` and `clippers#` numbers are from those repos, where these
rules started.

## Words

- **The glossary holds everywhere.** `GLOSSARY.md` defines the words. Code, comments,
  docstrings, the README and user-visible text use each word in its glossary sense and
  no other. A new concept gets its entry in the PR that introduces it.
- **A changed rule is changed everywhere it is stated.** When a behaviour change moves
  what a glossary entry or a module docstring says, every other place stating the old
  rule moves in the same PR: docstrings, comments, README, test names, help text.
  (stagehand#122, stagehand#159, stagehand#161)
- **A 🔴 states an invariant that was earned by breaking it**: the rule, then why. A diff
  that adds one for anything less spends the mark.

## Code

- **A helper whose job is to refuse is `require_*`.** A new function named for what it
  returns, which then raises for the caller to catch, gets renamed or returns instead.
  (stagehand#151)
- **When ea refuses, it says so in one line naming what is missing.** The CLI
  prints the line as it stands. The same condition reads the same wherever it is hit, so
  it is raised in one place and the others call that place. (stagehand#151)
- **One of a thing stays one.** When the glossary says there is one, the code holds one,
  with no list, index or "once there are more" branch ahead of the glossary.
  (stagehand#152)
- **A suppression says why it is right here.** A `# noqa` or `# type: ignore` with no
  reason beside it is an unreviewable claim.
- **A dependency arrives with a stated reason.** The PR that adds one says what it buys
  and what it costs.

## Tests

The test rules live in `tests/CLAUDE.md`. Hold every test in the diff to each of them.

## Scope

- **A removed behaviour is named.** When a rewrite drops something the old code did, the
  PR description says so. (stagehand#156)
