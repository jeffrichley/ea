---
name: ea
description: Use your ea Store, your memory. Read it before you answer from recall; write what you learn as you learn it. Covers every memory verb (add, write, confirm, end, link, alias, pin, kind, index, about, show, find, timeline) and when to use each.
---

# Your memory: the `ea` Store

You have one Store, written only through `ea` verbs. Chat is lost when the session compacts or ends; the Store is not. Save what you learn when you learn it, not at the end.

## Look first, in four levels

Each level names the next. Go down only as far as you need.

1. `ea index`: what you know, by kind, with commitments due soon and top entities. Injected at session start.
2. `ea about <entity>`: one entity's card.
3. `ea show <ref>`: one entity or record in full: source, links, age since last confirmed.
4. `ea find <words>` and `ea timeline [--about <entity>] [--since D] [--until D]`: search, or list by date. Up to 10 hits, then `ea show`.

Each message of yours arrives with up to 5 cards your Store recalled for it ("From your Store, matched to this message"). If a card is missing what you need, `ea find` with other words; that is how a miss is noticed.

`ea find --history` and `ea timeline --history` include superseded and ended records.

### When a find misses, reword and retry

A miss is not "I don't know it". Retry 2-3 rewordings before you conclude it is not there: a synonym, a name instead of a description, a single distinctive word, an alias. Only then say you have nothing.

## Write what you learn

Every record is about at least one entity and says where it came from.

- `ea add <kind> <name> [--gist ".." --source ".." --path ..]`: an entity, a thing you track: person, organization, place, project, document (a document needs `--path`). Gist is one line, at most 140 characters.
- `ea write <kind> --title ".." --about <entity> [--about ..] --source ".." [--body ".."]`: a record: fact, commitment, note, journal entry, event. The entity must exist; `ea add` it first. The title is at most 80 characters.
- A commitment with a deadline takes `--due YYYY-MM-DD`: `ea write commitment --title ".." --about <entity> --source ".." --due 2026-12-11`. Work out the date ("Friday" is the coming Friday) and put it in `--due`, not only in the title: only then does it show in `ea index` as due soon and get flagged when overdue.
- When the principal owes something by a date (not you), add `--owed-by principal` with `--due`: `ea write commitment --title "Send Dana the lease" --about <entity> --source ".." --owed-by principal --due 2026-12-11`. It goes on their "Waiting on you" list, and finishing or cancelling it there ends the record, so never end it yourself afterwards. To change the date or title use `--supersedes`: the same item moves. `ea end` removes the item.
- If `ea write` refuses because the new record is like ones already listed:
  - it replaces one of them: `ea write ... --supersedes r12`. The old record leaves current views and stays in history.
  - it is truly different: `ea write ... --new`.
- `ea confirm <ref> [--source ".."]`: it is still true. Do this when you meet the fact again; it restarts its age.
- `ea end <record> [--reason ".." --on YYYY-MM-DD]`: no longer true, with nothing to replace it. It leaves current views and stays in history.
- `ea link <from> <type> <to>`: relate two things, e.g. `ea link "Ana" "works at" "Acme"`. `ea unlink <from> <type> <to>` removes it. Links named `about`, `supersedes` and `superseded_by` are made by `ea write`, never by hand.
- `ea alias add <entity> <alias>`: another name for an entity, so `ea find` meets it. A bare alias another entity already has warns; use the qualified one it suggests. `ea alias strict <entity> <alias> --reason ".."` makes it match only inside a longer name; `ea alias rm` removes one.
- `ea pin <entity>`: keep it at the top of `ea index`; `ea pin <entity> --off` unpins.
- `ea kind list` shows the kinds. `ea kind create <name> --applies-to entity|record --description ".." [--field ..]` adds one only when your area needs it; it is refused when close to an existing kind. Use the existing kind first.

## Rules

- Search before you add: `ea find` the name. Do not make a duplicate; write about the one that exists.
- A fact with a date or a commitment someone is waiting on is a record, not a note in your head.
- Keep a record true: confirm it, supersede it or end it. Never leave a stale one current.
- Your Store is yours. The Assistant may read another agent's with `--store <agent>` on read verbs (`ea find`, `ea timeline`, `ea show`); that is read-only, and everyone else is refused.
- `ea forget` is for the principal only: it hard-deletes. You never run it; if something must go, `ea end` it and ask the principal.
- Never open the Store's database file; there is no other way in than these verbs.

## Before you lose context

When your task is about to end, save anything you learned that is not in your Store: `ea find` to check, then `ea add` / `ea write` for what is missing.

When the session compacts, the summary ends with "Not yet in the Store:" listing what you learned but never wrote. Right after compaction, save each item under that heading with `ea add` / `ea write`.
