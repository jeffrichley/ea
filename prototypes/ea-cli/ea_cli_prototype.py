#!/usr/bin/env python3
"""PROTOTYPE, throwaway. The `ea` CLI verb surface agents use, for Jeff to react to.

Answers: "What commands does the `ea` CLI give agents?"
(ticket: ea CLI: the verbs agents use, jeffrichley/ea#29)

Not production. No real SQLite, no daemon, no tokens. State lives in
PROTOTYPE_wipe_me.json next to this file (delete it to reset the demo seed).
The session token is faked by env vars:
    EA_AGENT=pepper   who this session is (default pepper)
    EA_THREAD=th1     the thread this chat session holds, if any
    EA_PRINCIPAL=1    pretend the caller is the principal (for forget)

Run:  uv run --with typer python prototypes/ea-cli/ea_cli_prototype.py --help
Exit codes: 0 ok, 2 usage, 3 needs your decision (similar items, kind guard),
            4 not allowed for this session, 5 a cap was hit.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Annotated, Optional

import typer

STATE = Path(__file__).with_name("PROTOTYPE_wipe_me.json")
TODAY = dt.date(2026, 12, 2)
GIST_MAX, TITLE_MAX, RESULT_GIST_MAX = 140, 80, 200
DEPTH_CAP = 3

BUILTIN_KINDS = {
    # entities (have a name + gist)
    "person": ("entity", ["email", "phone", "role"], "A human being."),
    "organization": ("entity", ["website"], "A company, school, agency, group."),
    "place": ("entity", ["address"], "A location."),
    "project": ("entity", ["status"], "A piece of work with an end."),
    "document": ("entity", ["path"], "A work product living in its real place (repo, Drive)."),
    "event": ("entity", ["starts", "ends"], "Something happening at a time."),
    # items (have a title, are about entities)
    "fact": ("item", [], "Something true about one or more entities."),
    "commitment": ("item", ["due", "owed_by", "owed_to"], "Someone promised something."),
    "note": ("item", [], "Free prose about entities."),
    "journal": ("item", [], "A dated entry, linked to date and session."),
}


# ----------------------------------------------------------------- state
def seed() -> dict:
    return {
        "next": 100,
        "kinds": {
            "bill": {
                "class": "entity",
                "fields": ["amount", "due", "payee", "autopay"],
                "description": "A recurring or one-off amount owed to a payee.",
                "owner": "pepper",
            }
        },
        "stores": {
            "pepper": {
                "e1": {"id": "e1", "kind": "person", "name": "Dana Lee", "gist": "Jeff's accountant at Lee & Co CPA",
                       "aliases": ["Dana"], "strict": [], "fields": {"email": "dana@leeco.example"},
                       "source": "email:8812", "written": "2026-11-20", "confirmed": "2026-11-28", "pinned": False},
                "e2": {"id": "e2", "kind": "organization", "name": "Lee & Co CPA", "gist": "Accounting firm doing 2026 taxes",
                       "aliases": ["Lee and Co"], "strict": [], "fields": {}, "source": "email:8812",
                       "written": "2026-11-20", "confirmed": "2026-11-20", "pinned": False},
                "e3": {"id": "e3", "kind": "project", "name": "2026 taxes", "gist": "Federal + state filing for tax year 2026",
                       "aliases": [], "strict": [], "fields": {"status": "gathering"}, "source": "session:s41",
                       "written": "2026-11-01", "confirmed": "2026-11-30", "pinned": True},
                "f1": {"id": "f1", "kind": "fact", "title": "Dana's office moved to 12 Elm St",
                       "about": ["e1", "e2"], "body": "", "fields": {}, "source": "email:8812",
                       "written": "2026-11-20", "confirmed": "2026-11-20", "valid_to": None,
                       "supersedes": None, "superseded_by": None},
                "c1": {"id": "c1", "kind": "commitment", "title": "Send Dana the 1099s",
                       "about": ["e1", "e3"], "body": "", "fields": {"due": "2026-12-15", "owed_by": "Jeff", "owed_to": "Dana"},
                       "source": "session:s41", "written": "2026-11-30", "confirmed": "2026-11-30", "valid_to": None,
                       "supersedes": None, "superseded_by": None},
            },
            "marlow": {},
        },
        "links": [{"from": "e1", "to": "e2", "as": "works_at"}, {"from": "e2", "to": "e3", "as": "handles"}],
        "tasks": {
            "t1": {"id": "t1", "title": "Collect 2026 1099s from Drive", "kind": "task", "to": "pepper", "by": "principal",
                   "status": "open", "due": "2026-12-12", "not_before": None, "parent": None, "blocked_by": [],
                   "thread": "th1", "brief": "Find every 1099 PDF for 2026 in Drive.", "refs": [], "result": None},
        },
        "threads": {
            "th1": {"id": "th1", "title": "Year-end taxes", "holder": "pepper", "past_holders": [], "mentioned": [],
                    "parent": None, "reports_back": False,
                    "items": [
                        {"id": "i1", "type": "message", "by": "principal", "gist": "Can you get the tax stuff moving?"},
                        {"id": "i2", "type": "message", "by": "pepper", "gist": "On it: collecting 1099s, will ask Dana for her list."},
                    ]},
        },
        "agents": {"pepper": {"area": "(Assistant) everything unowned", "status": "active"}},
    }


def load() -> dict:
    if not STATE.exists():
        save(seed())
    return json.loads(STATE.read_text())


def save(s: dict) -> None:
    STATE.write_text(json.dumps(s, indent=2))


def new_id(s: dict, prefix: str) -> str:
    s["next"] += 1
    return f"{prefix}{s['next']}"


def me() -> str:
    return os.environ.get("EA_AGENT", "pepper")


def store(s: dict, agent: str | None = None) -> dict:
    return s["stores"].setdefault(agent or me(), {})


def die(msg: str, code: int) -> None:
    typer.secho(msg, fg="red" if code != 3 else "yellow", err=True)
    raise typer.Exit(code)


def cap(text: str, n: int, what: str) -> str:
    if len(text) > n:
        die(f"{what} is {len(text)} chars; the cap is {n}. Shorten it: detail goes in --body or --ref.", 2)
    return text


def all_kinds(s: dict) -> dict:
    k = {n: {"class": c, "fields": f, "description": d, "owner": "built-in"} for n, (c, f, d) in BUILTIN_KINDS.items()}
    k.update(s["kinds"])
    return k


def age(d: str) -> str:
    days = (TODAY - dt.date.fromisoformat(d)).days
    return "today" if days == 0 else f"{days}d ago"


def resolve(s: dict, ref: str, agent: str | None = None) -> dict:
    """An id, a name or an alias. Ambiguity is never resolved silently."""
    st = store(s, agent)
    if ref in st:
        return st[ref]
    hits = [r for r in st.values() if "name" in r and (ref.lower() == r["name"].lower()
            or ref.lower() in [a.lower() for a in r["aliases"]])]
    if len(hits) == 1:
        return hits[0]
    if hits:
        die("Ambiguous: " + "; ".join(f"{h['id']} {h['name']} ({h['gist']})" for h in hits) + ". Use the id.", 3)
    die(f"No entity or item '{ref}' in {agent or me()}'s store. Try: ea find {ref!r}", 2)


def line(r: dict) -> str:
    if "name" in r:
        return f"{r['id']:<5} {r['kind']:<12} {r['name']}  ·  {r['gist']}  (confirmed {age(r['confirmed'])})"
    flag = " [superseded]" if r.get("superseded_by") else (" [ended]" if r.get("valid_to") else "")
    return f"{r['id']:<5} {r['kind']:<12} {r['title']}{flag}  (confirmed {age(r['confirmed'])})"


def words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if len(w) > 2}


app = typer.Typer(help="ea: what agents use to remember, hand off work and talk in threads. PROTOTYPE.",
                  no_args_is_help=True, rich_markup_mode=None)
JSON = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]
StoreOpt = Annotated[Optional[str], typer.Option("--store", help="Read another agent's store (Assistant only, read-only).")]


def reading(s: dict, other: str | None) -> str | None:
    if other and other != me() and me() != "pepper":
        die(f"Only the Assistant reads other stores. Ask {other} instead: ea task create --kind question --to {other} ...", 4)
    return other


# ====================================================================== STORE: writes
@app.command(rich_help_panel="Store: write")
def add(kind: str, name: str,
        gist: Annotated[str, typer.Option(help=f"Required one line, <= {GIST_MAX} chars.")],
        source: Annotated[str, typer.Option(help="Where you learned it: session:<id>, email:<id>, document:<id>.")],
        alias: Annotated[list[str], typer.Option(help="Other names. Repeatable.")] = [],
        field: Annotated[list[str], typer.Option(help="k=v for the kind's fields. Repeatable.")] = [],
        link: Annotated[list[str], typer.Option(help="<relation>:<entity>, e.g. works_at:e2. Repeatable.")] = []):
    """Add an ENTITY (person, organization, project, bill...): a thing with a name and a gist."""
    s = load()
    k = all_kinds(s).get(kind) or die(f"No kind '{kind}'. See: ea kind list", 2)
    if k["class"] != "entity":
        die(f"'{kind}' is an item kind; items are written about entities: ea write {kind} ...", 2)
    st = store(s)
    dup = [r for r in st.values() if r.get("name", "").lower() == name.lower()]
    if dup:
        die(f"Already have {dup[0]['id']} {dup[0]['name']}. Add an alias or field to it instead, "
            f"or re-run with a qualified name.", 3)
    eid = new_id(s, "e")
    st[eid] = {"id": eid, "kind": kind, "name": name, "gist": cap(gist, GIST_MAX, "gist"), "aliases": alias, "strict": [],
               "fields": dict(f.split("=", 1) for f in field), "source": source,
               "written": str(TODAY), "confirmed": str(TODAY), "pinned": False}
    for l in link:
        rel, to = l.split(":", 1)
        s["links"].append({"from": eid, "to": resolve(s, to)["id"], "as": rel})
    save(s)
    typer.echo(f"added {line(st[eid])}")


@app.command(rich_help_panel="Store: write")
def write(kind: str,
          title: Annotated[str, typer.Option(help=f"Required one line, <= {TITLE_MAX} chars.")],
          about: Annotated[list[str], typer.Option(help="Entity id/name this is about. Repeatable, at least one.")],
          source: Annotated[str, typer.Option(help="session:<id>, email:<id>, document:<id>.")],
          body: Annotated[str, typer.Option(help="Prose detail (capped ~4K).")] = "",
          field: Annotated[list[str], typer.Option(help="k=v. Repeatable.")] = [],
          valid_to: Annotated[Optional[str], typer.Option(help="YYYY-MM-DD when this stops being true.")] = None,
          new: Annotated[bool, typer.Option("--new", help="Similar items were shown; this is genuinely new.")] = False,
          supersedes: Annotated[Optional[str], typer.Option(help="Id of the item this replaces (double-linked).")] = None):
    """Write an ITEM (fact, commitment, note, journal...) about one or more entities.

    Shows similar current items on the same entities first; you then re-run with
    --supersedes <id> or --new."""
    s = load()
    k = all_kinds(s).get(kind) or die(f"No kind '{kind}'. See: ea kind list", 2)
    if k["class"] != "item":
        die(f"'{kind}' is an entity kind: ea add {kind} <name> ...", 2)
    if not about:
        die("No orphans: give at least one --about.", 2)
    ids = [resolve(s, a)["id"] for a in about]
    st = store(s)
    if not new and not supersedes:
        similar = [r for r in st.values() if r.get("kind") == kind and not r.get("superseded_by")
                   and not r.get("valid_to") and set(r["about"]) & set(ids)
                   and (len(words(r["title"]) & words(title)) >= 1 or set(r["about"]) == set(ids))]
        if similar:
            typer.secho("Similar current items on the same entities:", fg="yellow")
            for r in similar:
                typer.echo("  " + line(r))
            die("Nothing written. Re-run with --supersedes <id> if one is now wrong, or --new if this is different.", 3)
    iid = new_id(s, kind[0])
    st[iid] = {"id": iid, "kind": kind, "title": cap(title, TITLE_MAX, "title"), "about": ids, "body": body,
               "fields": dict(f.split("=", 1) for f in field), "source": source, "written": str(TODAY),
               "confirmed": str(TODAY), "valid_to": valid_to, "supersedes": supersedes, "superseded_by": None}
    if supersedes:
        resolve(s, supersedes)["superseded_by"] = iid
    save(s)
    typer.echo(f"wrote {line(st[iid])}" + (f"  (supersedes {supersedes})" if supersedes else ""))


@app.command(rich_help_panel="Store: write")
def confirm(ref: str, source: Annotated[str, typer.Option(help="What re-confirmed it.")]):
    """Mark an entity or item as still true today (resets its age; feeds ranking)."""
    s = load()
    r = resolve(s, ref)
    r["confirmed"] = str(TODAY)
    save(s)
    typer.echo(f"confirmed {line(r)}  via {source}")


@app.command(rich_help_panel="Store: write")
def end(ref: str, reason: Annotated[str, typer.Option()], on: Annotated[str, typer.Option()] = str(TODAY)):
    """Set valid_to on an item that has naturally ended (kept for history, out of current views)."""
    s = load()
    r = resolve(s, ref)
    r["valid_to"] = on
    save(s)
    typer.echo(f"ended {r['id']} on {on}: {reason}")


@app.command(rich_help_panel="Store: write")
def link(a: str, relation: str, b: str, source: Annotated[str, typer.Option()]):
    """Link two entities: ea link e1 works_at e2."""
    s = load()
    s["links"].append({"from": resolve(s, a)["id"], "to": resolve(s, b)["id"], "as": relation})
    save(s)
    typer.echo(f"linked {a} -{relation}-> {b}")


@app.command(rich_help_panel="Store: write")
def unlink(a: str, relation: str, b: str):
    """Remove a link."""
    s = load()
    s["links"] = [l for l in s["links"] if not (l["from"] == a and l["to"] == b and l["as"] == relation)]
    save(s)
    typer.echo(f"unlinked {a} -{relation}-> {b}")


@app.command(rich_help_panel="Store: write")
def pin(ref: str, off: Annotated[bool, typer.Option("--off")] = False):
    """Pin an entity so it always ranks into the session-start index (or --off)."""
    s = load()
    r = resolve(s, ref)
    r["pinned"] = not off
    save(s)
    typer.echo(f"{'un' if off else ''}pinned {r['name']}")


@app.command(rich_help_panel="Store: write")
def forget(ref: str, reason: Annotated[str, typer.Option()]):
    """Hard-delete with history. The principal's verb only; agents get refused."""
    if not os.environ.get("EA_PRINCIPAL"):
        die("forget is the principal's. If something should go, ask: "
            "ea ask approval --action forget --target <id> --why ...", 4)
    s = load()
    r = resolve(s, ref)
    del store(s)[r["id"]]
    save(s)
    typer.echo(f"forgot {r['id']} and its history: {reason}")


# ----------------------------------------------------------------- alias
alias_app = typer.Typer(help="Names an entity is known by (recall matches these).")
app.add_typer(alias_app, name="alias", rich_help_panel="Store: write")


@alias_app.command("add")
def alias_add(ref: str, alias: str, strict: Annotated[bool, typer.Option(help="Match only inside a longer name.")] = False):
    """Add an alias; warns if a bare alias is already taken and suggests a qualified one."""
    s = load()
    r = resolve(s, ref)
    taken = [x for x in store(s).values() if "aliases" in x and x is not r and alias.lower() in [a.lower() for a in x["aliases"]]]
    if taken:
        typer.secho(f"warning: '{alias}' already means {taken[0]['id']} {taken[0]['name']}. "
                    f"Consider '{alias} ({r['gist'].split()[0]}…)' or '{r['name']}'.", fg="yellow")
    r["aliases"].append(alias)
    if strict:
        r["strict"].append(alias)
    save(s)
    typer.echo(f"{r['name']} aliases: {', '.join(r['aliases'])}" + (f"  strict: {', '.join(r['strict'])}" if r["strict"] else ""))


@alias_app.command("strict")
def alias_strict(ref: str, alias: str):
    """Mark an existing alias strict after it fired wrongly (logged to the digest)."""
    s = load()
    r = resolve(s, ref)
    r["strict"].append(alias)
    save(s)
    typer.echo(f"'{alias}' on {r['name']} now matches only within a longer name")


@alias_app.command("rm")
def alias_rm(ref: str, alias: str):
    s = load()
    r = resolve(s, ref)
    r["aliases"] = [a for a in r["aliases"] if a != alias]
    save(s)
    typer.echo(f"{r['name']} aliases: {', '.join(r['aliases'])}")


# ----------------------------------------------------------------- kinds
kind_app = typer.Typer(help="Kinds: coarse categories of record with their own fields.")
app.add_typer(kind_app, name="kind", rich_help_panel="Store: write")


@kind_app.command("list")
def kind_list():
    """Every kind with its description: read this before creating one."""
    s = load()
    for n, k in all_kinds(s).items():
        cnt = sum(1 for r in store(s).values() if r["kind"] == n)
        typer.echo(f"{n:<14} {k['class']:<7} {cnt:>3}  {k['description']}  fields: {', '.join(k['fields']) or '-'}  [{k['owner']}]")


@kind_app.command("create")
def kind_create(name: str,
                description: Annotated[str, typer.Option()],
                field: Annotated[list[str], typer.Option(help="Field name. Repeatable.")],
                item: Annotated[bool, typer.Option("--item", help="Items (about entities) rather than entities.")] = False,
                override: Annotated[Optional[str], typer.Option(help="Reason this is genuinely different from the near-match (logged).")] = None):
    """Create a kind. Code-only duplicate guard: name match, spelling distance, >=70% field overlap."""
    s = load()
    kinds = all_kinds(s)
    norm = lambda x: re.sub(r"[^a-z]", "", x.lower()).rstrip("s")
    near = []
    for n, k in kinds.items():
        overlap = len(set(field) & set(k["fields"])) / max(1, len(set(field) | set(k["fields"])))
        if norm(n) == norm(name):
            near.append((n, "same name"))
        elif SequenceMatcher(None, norm(n), norm(name)).ratio() > 0.8:
            near.append((n, "spelled almost the same"))
        elif overlap >= 0.7:
            near.append((n, f"{overlap:.0%} field overlap"))
    if near and not override:
        for n, why in near:
            typer.secho(f"  {n}: {why}  ({kinds[n]['description']})", fg="yellow")
        die("Not created. If it's the same thing under a new name, use the existing kind. If it's a genuinely different "
            "grouping, re-run with --override \"<why it differs>\" (logged to the digest).", 3)
    s["kinds"][name] = {"class": "item" if item else "entity", "fields": field, "description": description, "owner": me()}
    save(s)
    typer.echo(f"created kind {name}" + (f" (override: {override})" if override else "") + ". Shows in the digest.")


# ====================================================================== STORE: read levels
@app.command(rich_help_panel="Store: read")
def index(store_: StoreOpt = None):
    """L0: what the SessionStart hook injects (~3K chars, 4K cap)."""
    s = load()
    st = store(s, reading(s, store_))
    counts = {}
    for r in st.values():
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    typer.echo("Kinds: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    typer.echo("Due in 7 days:")
    for r in st.values():
        if r["kind"] == "commitment" and not r.get("valid_to"):
            typer.echo(f"  {r['id']} {r['title']}  due {r['fields'].get('due')}")
    typer.echo("Top entities:")
    for r in sorted((r for r in st.values() if "name" in r), key=lambda r: (not r["pinned"], r["confirmed"]), reverse=False)[:10]:
        typer.echo(f"  {r['id']} {r['name']} · {r['gist']}")
    typer.echo("Next: ea about <name> · ea find <words> · ea timeline <name>")


@app.command(rich_help_panel="Store: read")
def about(ref: str, store_: StoreOpt = None, json_: JSON = False):
    """L1: a summary card for one entity (~1.5K chars)."""
    s = load()
    ag = reading(s, store_)
    r = resolve(s, ref, ag)
    st = store(s, ag)
    items = [x for x in st.values() if r["id"] in x.get("about", []) and not x.get("superseded_by") and not x.get("valid_to")]
    links = [l for l in s["links"] if r["id"] in (l["from"], l["to"])]
    if json_:
        typer.echo(json.dumps({"entity": r, "items": items, "links": links}, indent=2))
        return
    typer.echo(line(r))
    typer.echo(f"  aliases: {', '.join(r['aliases']) or '-'}   fields: {r['fields'] or '-'}")
    for l in links:
        typer.echo(f"  link: {l['from']} -{l['as']}-> {l['to']}")
    for x in items:
        typer.echo("  " + line(x))
    typer.echo(f"Next: ea show <id> · ea timeline {r['id']}")


@app.command(rich_help_panel="Store: read")
def show(ref: str, store_: StoreOpt = None):
    """L2: one record in full: body, source, supersede chain, history."""
    s = load()
    r = resolve(s, ref, reading(s, store_))
    typer.echo(json.dumps(r, indent=2))
    typer.echo("Next: ea about <entity> · ea find <words>")


@app.command(rich_help_panel="Store: read")
def find(query: str,
         kind: Annotated[Optional[str], typer.Option()] = None,
         since: Annotated[Optional[str], typer.Option(help="Date or phrase: 'last week', 2026-11-01.")] = None,
         about_: Annotated[Optional[str], typer.Option("--about")] = None,
         store_: StoreOpt = None, json_: JSON = False):
    """L3: search names, aliases and text (stemmed, typo-tolerant on names). 10 hits, one line each.

    On a miss, retry 2-3 rewordings before concluding it isn't known."""
    s = load()
    st = store(s, reading(s, store_))
    q = words(query)
    hits = []
    for r in st.values():
        text = " ".join([r.get("name", ""), r.get("title", ""), r.get("gist", ""), r.get("body", ""), *r.get("aliases", [])])
        score = len(q & words(text)) + max((SequenceMatcher(None, query.lower(), n.lower()).ratio()
                                             for n in [r.get("name", "")] + r.get("aliases", []) if n), default=0)
        if kind and r["kind"] != kind or (about_ and about_ not in r.get("about", [])):
            continue
        if score > 0.75:
            hits.append((score, r))
    hits.sort(key=lambda h: -h[0])
    if json_:
        typer.echo(json.dumps([h[1] for h in hits[:10]], indent=2))
        return
    if not hits:
        typer.echo(f"No hits for {query!r}. Try a rewording, a name, or --since.")
    for _, r in hits[:10]:
        typer.echo(line(r))


@app.command(rich_help_panel="Store: read")
def timeline(ref: Annotated[Optional[str], typer.Argument()] = None,
             since: Annotated[Optional[str], typer.Option()] = None, store_: StoreOpt = None):
    """L3: what was written/confirmed, newest first, for an entity or the whole store."""
    s = load()
    ag = reading(s, store_)
    st = store(s, ag)
    eid = resolve(s, ref, ag)["id"] if ref else None
    rows = [r for r in st.values() if not eid or r["id"] == eid or eid in r.get("about", [])]
    for r in sorted(rows, key=lambda r: r["written"], reverse=True):
        typer.echo(f"{r['written']}  {line(r)}")


# ====================================================================== LEDGER
task_app = typer.Typer(help="The ledger: tasks between agents and the principal.")
app.add_typer(task_app, name="task", rich_help_panel="Ledger")


def depth(s: dict, tid: str | None) -> list[str]:
    chain = []
    while tid:
        chain.append(tid)
        tid = s["tasks"][tid]["parent"]
    return chain


@task_app.command("create")
def task_create(title: str,
                to: Annotated[str, typer.Option(help="Agent name or 'principal'.")],
                brief: Annotated[str, typer.Option(help="What, why, done-when. Detail by --ref.")],
                kind: Annotated[str, typer.Option(help="task | question")] = "task",
                due: Annotated[Optional[str], typer.Option(help="Deadline, not a start time. Required when --to principal.")] = None,
                not_before: Annotated[Optional[str], typer.Option(help="Don't start before; needs --reason.")] = None,
                reason: Annotated[Optional[str], typer.Option()] = None,
                parent: Annotated[Optional[str], typer.Option(help="Make this a child task.")] = None,
                blocked_by: Annotated[list[str], typer.Option(help="Task ids. Repeatable.")] = [],
                thread: Annotated[Optional[str], typer.Option(help="Defaults to your session's thread.")] = None,
                ref: Annotated[list[str], typer.Option(help="Store ids, paths, URLs. Repeatable.")] = []):
    """Create a task. Starts the assignee's worker session as soon as it has no open blockers."""
    s = load()
    if to == "principal" and not due:
        die("Tasks for the principal need --due (ask them if you don't know). For a decision use ea ask choice.", 2)
    if not_before and not reason:
        die("--not-before needs --reason.", 2)
    chain = depth(s, parent)
    if len(chain) >= DEPTH_CAP:
        names = " <- ".join(f"{t} ({s['tasks'][t]['to']}: {s['tasks'][t]['title']})" for t in chain)
        die(f"Chain depth cap {DEPTH_CAP} hit. Chain: {names}. Not created; the principal has been notified "
            f"(Needs-you card). Do the work yourself or mark your task blocked.", 5)
    tid = new_id(s, "t")
    s["tasks"][tid] = {"id": tid, "title": title, "kind": kind, "to": to, "by": me(), "status": "open", "due": due,
                       "not_before": not_before, "parent": parent, "blocked_by": blocked_by,
                       "thread": thread or os.environ.get("EA_THREAD"), "brief": brief, "refs": ref, "result": None}
    save(s)
    open_blockers = [b for b in blocked_by if s["tasks"].get(b, {}).get("status") not in ("done", "cancelled")]
    starts = "no session (principal)" if to == "principal" else (
        f"waits on {', '.join(open_blockers)}" if open_blockers else f"{to}'s worker session starts now")
    typer.echo(f"created {tid} -> {to}: {title}  [{starts}]")


@task_app.command("list")
def task_list(mine: Annotated[bool, typer.Option("--mine")] = False,
              status: Annotated[Optional[str], typer.Option()] = None):
    s = load()
    for t in s["tasks"].values():
        if (mine and t["to"] != me()) or (status and t["status"] != status):
            continue
        typer.echo(f"{t['id']:<5} {t['status']:<8} {t['kind']:<9} {t['by']}->{t['to']:<10} {t['title']}"
                   + (f"  due {t['due']}" if t["due"] else "") + (f"  child of {t['parent']}" if t["parent"] else "")
                   + (f"  blocked by {','.join(t['blocked_by'])}" if t["blocked_by"] else ""))


@task_app.command("show")
def task_show(tid: str):
    typer.echo(json.dumps(load()["tasks"][tid], indent=2))


@task_app.command("done")
def task_done(tid: str,
              gist: Annotated[str, typer.Option(help=f"Required result, <= {RESULT_GIST_MAX} chars.")],
              ref: Annotated[list[str], typer.Option(help="Where the detail is. Repeatable.")] = []):
    """Finish a task with a capped gist + refs. Wakes whoever is waiting on it."""
    s = load()
    t = s["tasks"][tid]
    if t["to"] != me():
        die(f"{tid} is assigned to {t['to']}, not {me()}.", 4)
    t["status"], t["result"] = "done", {"gist": cap(gist, RESULT_GIST_MAX, "result gist"), "refs": ref}
    unblocked = [x["id"] for x in s["tasks"].values() if tid in x["blocked_by"] and x["status"] == "open"]
    save(s)
    typer.echo(f"done {tid}. Result goes to {t['by']}." + (f" Unblocked: {', '.join(unblocked)}" if unblocked else ""))


@task_app.command("block")
def task_block(tid: str, reason: Annotated[str, typer.Option()],
               on: Annotated[list[str], typer.Option(help="Task ids it now waits on. Repeatable.")] = []):
    """Mark your task blocked with a reason (never snooze). Optionally add blocked-by edges."""
    s = load()
    t = s["tasks"][tid]
    t["status"], t["blocked_reason"] = "blocked", reason
    t["blocked_by"] += on
    save(s)
    typer.echo(f"blocked {tid}: {reason}. {t['by']} is told.")


@task_app.command("depend")
def task_depend(tid: str, on: Annotated[list[str], typer.Option()]):
    """Add blocked-by edges to an existing task."""
    s = load()
    s["tasks"][tid]["blocked_by"] += on
    save(s)
    typer.echo(f"{tid} now waits on {', '.join(s['tasks'][tid]['blocked_by'])}")


@task_app.command("assign")
def task_assign(tid: str, to: Annotated[str, typer.Option()]):
    s = load()
    s["tasks"][tid]["to"] = to
    save(s)
    typer.echo(f"{tid} -> {to}")


@task_app.command("cancel")
def task_cancel(tid: str, reason: Annotated[str, typer.Option()]):
    """Cancel a task you created."""
    s = load()
    s["tasks"][tid]["status"] = "cancelled"
    save(s)
    typer.echo(f"cancelled {tid}: {reason}")


# ====================================================================== THREADS
thread_app = typer.Typer(help="Threads: conversations with the principal, held by one agent.")
app.add_typer(thread_app, name="thread", rich_help_panel="Threads")


def can_read(t: dict, s: dict) -> bool:
    a = me()
    kids = [x for x in s["threads"].values() if x["parent"] == t["id"]]
    par = s["threads"].get(t["parent"]) if t["parent"] else None
    return (a == t["holder"] or a in t["past_holders"] or a in t["mentioned"]
            or any(k["holder"] == a for k in kids) or (par and par["holder"] == a))


def post(s: dict, tid: str, item: dict) -> str:
    t = s["threads"][tid]
    iid = new_id(s, "i")
    t["items"].append({"id": iid, "by": me(), **item})
    return iid


def my_thread(thread: str | None) -> str:
    t = thread or os.environ.get("EA_THREAD")
    if not t:
        die("No thread: pass --thread or run inside a chat session.", 2)
    return t


@thread_app.command("read")
def thread_read(thread: str, since: Annotated[Optional[str], typer.Option(help="Item id; only what came after.")] = None):
    s = load()
    t = s["threads"].get(thread) or die(f"No thread {thread}.", 2)
    if not can_read(t, s):
        die(f"{me()} can't read {thread}: not its holder, a past holder, mentioned, or linked.", 4)
    typer.echo(f"{t['id']} {t['title']}  holder: {t['holder']}")
    seen = since is None
    for i in t["items"]:
        if seen:
            typer.echo(f"  {i['id']:<5} {i['type']:<16} {i['by']:<10} {i['gist']}")
        seen = seen or i["id"] == since


@thread_app.command("open")
def thread_open(title: str, gist: Annotated[str, typer.Option(help="The first item's gist (what you need).")],
                body: Annotated[str, typer.Option()] = ""):
    """Open a thread to the principal from a worker session; your first item is the opener. Then end."""
    s = load()
    tid = new_id(s, "th")
    s["threads"][tid] = {"id": tid, "title": title, "holder": me(), "past_holders": [], "mentioned": [],
                         "parent": None, "reports_back": False, "items": []}
    post(s, tid, {"type": "message", "gist": cap(gist, GIST_MAX, "gist"), "body": body})
    save(s)
    typer.echo(f"opened {tid} '{title}'. Pushed to the principal. Your chat session starts when they reply.")


@thread_app.command("child")
def thread_child(title: str, to: Annotated[str, typer.Option(help="Holder of the child thread.")],
                 brief: Annotated[str, typer.Option()], thread: Annotated[Optional[str], typer.Option()] = None):
    """Open a child thread for one part of this thread's work; it reports its result back here."""
    s = load()
    parent = my_thread(thread)
    tid = new_id(s, "th")
    s["threads"][tid] = {"id": tid, "title": title, "holder": to, "past_holders": [], "mentioned": [],
                         "parent": parent, "reports_back": True, "items": []}
    save(s)
    typer.echo(f"child thread {tid} '{title}' held by {to}; reports back to {parent}.")


@thread_app.command("split")
def thread_split(title: str, thread: Annotated[Optional[str], typer.Option()] = None):
    """Take the conversation in a new direction; linked both ways, owes nothing back."""
    s = load()
    parent = my_thread(thread)
    tid = new_id(s, "th")
    s["threads"][tid] = {"id": tid, "title": title, "holder": me(), "past_holders": [], "mentioned": [],
                         "parent": parent, "reports_back": False, "items": []}
    save(s)
    typer.echo(f"split {tid} '{title}' from {parent}.")


@app.command(rich_help_panel="Threads")
def mention(agent: str, question: str, thread: Annotated[Optional[str], typer.Option()] = None):
    """Ask another agent something inside your thread without handing it over (holder only)."""
    s = load()
    tid = my_thread(thread)
    t = s["threads"][tid]
    if t["holder"] != me():
        die(f"Only the holder ({t['holder']}) mentions in {tid}.", 4)
    t["mentioned"].append(agent)
    qid = new_id(s, "t")
    s["tasks"][qid] = {"id": qid, "title": question, "kind": "question", "to": agent, "by": me(), "status": "open",
                       "due": None, "not_before": None, "parent": None, "blocked_by": [], "thread": tid,
                       "brief": question, "refs": [], "result": None}
    save(s)
    typer.echo(f"mentioned {agent} in {tid} (task {qid}). Thread shows 'waiting on {agent}'; you're woken with the answer.")


# ----------------------------------------------------------------- post: typed items
post_app = typer.Typer(help="Post a typed item into a thread. Plain chat text is posted as a message automatically.")
app.add_typer(post_app, name="post", rich_help_panel="Threads")


@post_app.command("message")
def post_message(gist: str, body: Annotated[str, typer.Option()] = "",
                 attach: Annotated[list[str], typer.Option()] = [], thread: Annotated[Optional[str], typer.Option()] = None):
    """A message with attachments/refs (holder only). Usually unneeded: chat text posts itself."""
    s = load()
    tid = my_thread(thread)
    if s["threads"][tid]["holder"] != me():
        die("Only the holder posts messages.", 4)
    iid = post(s, tid, {"type": "message", "gist": cap(gist, GIST_MAX, "gist"), "body": body, "attachments": attach})
    save(s)
    typer.echo(f"posted {iid}")


@post_app.command("progress")
def post_progress(task: str, step: str, percent: Annotated[Optional[int], typer.Option()] = None,
                  thread: Annotated[Optional[str], typer.Option()] = None):
    """Update the one live progress item for a task (in place; never pushed)."""
    s = load()
    tid = thread or s["tasks"][task]["thread"]
    items = s["threads"][tid]["items"]
    live = next((i for i in items if i["type"] == "progress" and i.get("task") == task), None)
    if live:
        live.update(gist=step, percent=percent)
    else:
        post(s, tid, {"type": "progress", "task": task, "gist": step, "percent": percent})
    save(s)
    typer.echo(f"progress on {task}: {step}" + (f" ({percent}%)" if percent is not None else ""))


@post_app.command("handoff")
def post_handoff(to: str, reason: Annotated[str, typer.Option()], gist: Annotated[str, typer.Option(help="The brief's gist.")],
                 ref: Annotated[list[str], typer.Option()] = [], thread: Annotated[Optional[str], typer.Option()] = None):
    """Hand your thread to another agent with a brief. Your session stops after this."""
    s = load()
    tid = my_thread(thread)
    t = s["threads"][tid]
    if t["holder"] != me():
        die("Only the holder hands off.", 4)
    post(s, tid, {"type": "handoff", "to": to, "reason": reason, "gist": cap(gist, GIST_MAX, "gist"), "refs": ref})
    t["past_holders"].append(me())
    t["holder"] = to
    save(s)
    typer.echo(f"{tid} handed to {to}. Your session ends now.")


@post_app.command("answer")
def post_answer(task: str, gist: str, body: Annotated[str, typer.Option()] = ""):
    """Answer a mention you were asked (not taking over the thread)."""
    s = load()
    q = s["tasks"][task]
    if q["kind"] != "question" or q["to"] != me():
        die(f"{task} isn't a question to {me()}.", 4)
    post(s, q["thread"], {"type": "mention answer", "answers": task, "gist": cap(gist, GIST_MAX, "gist"), "body": body})
    q["status"], q["result"] = "done", {"gist": gist, "refs": []}
    save(s)
    typer.echo(f"answered in {q['thread']}; {q['by']} is woken with it.")


@post_app.command("result")
def post_result(outcome: Annotated[str, typer.Option(help="done | blocked")], gist: Annotated[str, typer.Option()],
                ref: Annotated[list[str], typer.Option()] = [], thread: Annotated[Optional[str], typer.Option()] = None):
    """Report a child thread's result into its parent (child's holder only)."""
    s = load()
    tid = my_thread(thread)
    t = s["threads"][tid]
    if not t["reports_back"] or t["holder"] != me():
        die("Only a child thread's holder posts a result.", 4)
    post(s, t["parent"], {"type": "child result", "from": tid, "outcome": outcome, "gist": cap(gist, GIST_MAX, "gist"), "refs": ref})
    save(s)
    typer.echo(f"result posted into {t['parent']}.")


# ----------------------------------------------------------------- ask: things only the principal answers
ask_app = typer.Typer(help="Ask the principal: each is a ledger task for them, face in the thread or on Home's Needs-you.")
app.add_typer(ask_app, name="ask", rich_help_panel="Threads")


def principal_task(s: dict, kind: str, title: str, thread: str | None, needed_by: str | None) -> str:
    tid = new_id(s, "t")
    s["tasks"][tid] = {"id": tid, "title": title, "kind": kind, "to": "principal", "by": me(), "status": "open",
                       "due": needed_by, "not_before": None, "parent": None, "blocked_by": [], "thread": thread,
                       "brief": title, "refs": [], "result": None}
    return tid


@ask_app.command("approval")
def ask_approval(action: Annotated[str, typer.Option(help="Action kind, e.g. email.send, calendar.accept, forget.")],
                 target: Annotated[str, typer.Option()],
                 why: Annotated[str, typer.Option(help="Why you want to.")],
                 gist: Annotated[str, typer.Option()],
                 payload: Annotated[Optional[str], typer.Option(help="@file or inline JSON: the exact action.")] = None,
                 as_: Annotated[str, typer.Option("--as", help="you (the principal) | me (this agent)")] = "me",
                 scope: Annotated[Optional[str], typer.Option(help="Proposed 'on its own next time' rule scope.")] = None,
                 needed_by: Annotated[Optional[str], typer.Option()] = None,
                 thread: Annotated[Optional[str], typer.Option()] = None):
    """Ask OK for ONE exact action. Your worker ends; a new one carries on with the approved payload."""
    s = load()
    th = thread or os.environ.get("EA_THREAD")
    tid = principal_task(s, "approval", gist, th, needed_by)
    item = {"type": "approval request", "task": tid, "gist": cap(gist, GIST_MAX, "gist"), "action": action, "target": target,
            "payload": payload, "as": as_, "why": why, "why_waited": "(daemon computes: level / rule / in-training / no rule)",
            "scope": scope, "state": "open"}
    where = f"in {th}" if th else "on Home's Needs-you"
    if th:
        post(s, th, item)
    save(s)
    typer.echo(f"approval {tid} {where}, pushed. End your session; you'll be restarted with the answer.")


@ask_app.command("choice")
def ask_choice(question: str,
               option: Annotated[list[str], typer.Option(help="'label::detail'. 2-6, repeatable.")],
               recommend: Annotated[int, typer.Option(help="1-based index of your pick.")],
               gist: Annotated[str, typer.Option()],
               other: Annotated[bool, typer.Option("--allow-other", help="Allow a free-text 'something else'.")] = False,
               needed_by: Annotated[Optional[str], typer.Option()] = None,
               thread: Annotated[Optional[str], typer.Option()] = None):
    """Ask the principal to pick. Also the shape of hygiene 'review items' (unthreaded -> Needs-you)."""
    if not 2 <= len(option) <= 6:
        die("A choice has 2-6 options.", 2)
    s = load()
    th = thread or os.environ.get("EA_THREAD")
    tid = principal_task(s, "choice", question, th, needed_by)
    if th:
        post(s, th, {"type": "choice", "task": tid, "gist": cap(gist, GIST_MAX, "gist"),
                     "options": option, "recommended": recommend, "other": other, "state": "open"})
    save(s)
    typer.echo(f"choice {tid} {'in ' + th if th else "on Home's Needs-you"}: {question}")
    for n, o in enumerate(option, 1):
        typer.echo(f"  {n}. {o}" + ("   <- recommended" if n == recommend else ""))


@ask_app.command("withdraw")
def ask_withdraw(task: str, reason: Annotated[str, typer.Option()]):
    """Withdraw an open approval or choice you asked."""
    s = load()
    s["tasks"][task]["status"] = "withdrawn"
    save(s)
    typer.echo(f"withdrew {task}: {reason}")


# ====================================================================== AGENTS & SELF
agent_app = typer.Typer(help="The workforce.")
app.add_typer(agent_app, name="agent", rich_help_panel="Workforce")


@agent_app.command("list")
def agent_list():
    for n, a in load()["agents"].items():
        typer.echo(f"{n:<10} {a['status']:<8} {a['area']}")


@agent_app.command("create")
def agent_create(name: str, area: Annotated[str, typer.Option()], why: Annotated[str, typer.Option()]):
    """Propose a new agent for an area. Needs the principal's approval (files one for you)."""
    s = load()
    tid = principal_task(s, "approval", f"Create agent {name} for {area}", os.environ.get("EA_THREAD"), None)
    save(s)
    typer.echo(f"approval {tid} filed: create {name} ({area}). Nothing happens until the principal says yes.")


@agent_app.command("retire")
def agent_retire(name: str, why: Annotated[str, typer.Option()]):
    """Propose retiring an agent (its area goes back to the Assistant). Needs approval."""
    s = load()
    tid = principal_task(s, "approval", f"Retire agent {name}", os.environ.get("EA_THREAD"), None)
    save(s)
    typer.echo(f"approval {tid} filed: retire {name}.")


@app.command(rich_help_panel="Workforce")
def whoami():
    """What the session token says: agent, session kind, thread, what you may post."""
    s = load()
    th = os.environ.get("EA_THREAD")
    holder = th and s["threads"].get(th, {}).get("holder") == me()
    typer.echo(f"agent: {me()}   session: {'chat' if th else 'worker'}   thread: {th or '-'}   "
               f"holder: {'yes' if holder else 'no'}   store: {me()} (write)"
               + ("   reads: every store (Assistant)" if me() == "pepper" else ""))


if __name__ == "__main__":
    app()
