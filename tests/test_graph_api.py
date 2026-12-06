"""`GET /memory/graph`: the principal's read of the Stores as nodes and edges."""

import sqlite3

import pytest

from ea.memory.store import MemoryStore
from helpers import fixed_clock


@pytest.fixture
def known(memory_ea):
    """The Assistant's Store: two entities, a record about one, and a supersede."""
    for kind, name in (("person", "Dana"), ("organization", "Acme")):
        memory_ea("add", kind, name, "--gist", f"{name} gist", "--source", "chat")
    memory_ea("link", "Dana", "works at", "Acme")
    memory_ea(
        "write", "fact", "--title", "Dana is a nurse", "--body", "Night shifts.",
        "--about", "Dana", "--source", "chat",
    )  # fmt: skip
    memory_ea(
        "write", "fact", "--title", "Dana is a doctor", "--about", "Dana",
        "--source", "chat", "--supersedes", "r1",
    )  # fmt: skip
    return memory_ea


def graph(daemon, **params):
    response = daemon.client.get("/memory/graph", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_store_is_its_entities_and_records_as_nodes(known, daemon):
    body = graph(daemon, agent="assistant")

    by_ref = {node["ref"]: node for node in body["nodes"]}
    assert set(by_ref) == {"e1", "e2", "r1", "r2"}
    assert by_ref["e1"]["type"] == "entity"
    assert by_ref["e1"]["label"] == "Dana"
    assert by_ref["e1"]["card"]["text"] == "Dana gist"
    assert by_ref["r1"]["type"] == "record"
    assert by_ref["r1"]["label"] == "Dana is a nurse"
    assert by_ref["r1"]["card"]["text"] == "Night shifts."
    assert {n["agent"] for n in body["nodes"]} == {"assistant"}


def test_links_including_supersede_are_edges_each_pair_once(known, daemon):
    body = graph(daemon, agent="assistant")

    edges = {(e["from"], e["type"], e["to"]) for e in body["edges"]}
    assert ("assistant/e1", "works at", "assistant/e2") in edges
    assert ("assistant/r1", "about", "assistant/e1") in edges
    assert ("assistant/r2", "supersedes", "assistant/r1") in edges
    assert not any(type_ == "superseded_by" for _, type_, _ in edges)


def test_a_superseded_record_is_marked_not_current(known, daemon):
    body = graph(daemon, agent="assistant")

    current = {n["ref"]: n["current"] for n in body["nodes"]}
    assert current["r1"] is False
    assert current["r2"] is True
    assert current["e1"] is True


def test_without_an_agent_the_graph_spans_every_store(known, daemon, ea_home):
    other = MemoryStore.open(ea_home / "stores" / "scout.db", fixed_clock())
    with other.txn():
        other.db.execute(
            "INSERT INTO entities(kind, name, gist, source, created_at, last_confirmed)"
            " VALUES ('person', 'Dana', 'scout gist', 'chat', 'x', 'x')"
        )
    other.close()

    body = graph(daemon)

    assert body["agents"] == ["assistant", "scout"]
    ids = {n["id"] for n in body["nodes"]}
    assert {"assistant/e1", "scout/e1"} <= ids
    assert {n["agent"] for n in body["nodes"]} == {"assistant", "scout"}


def test_an_agent_names_one_store_only(known, daemon, ea_home):
    sqlite3.connect(ea_home / "stores" / "scout.db").close()

    body = graph(daemon, agent="assistant")

    assert body["agents"] == ["assistant", "scout"]
    assert {n["agent"] for n in body["nodes"]} == {"assistant"}


def test_an_agent_with_no_store_is_a_404_naming_the_next_step(daemon, ea_home):
    response = daemon.client.get("/memory/graph", params={"agent": "ghost"})

    assert response.status_code == 404
    assert "ea" in response.json()["detail"]


def test_no_stores_at_all_is_an_empty_graph(daemon):
    assert graph(daemon) == {"agents": [], "nodes": [], "edges": []}


def test_an_agent_name_cannot_reach_outside_the_stores(daemon):
    response = daemon.client.get("/memory/graph", params={"agent": "../ea"})

    assert response.status_code == 404
