"""The recall eval: `ea eval recall` over a store and a label file, the label format, the
semantic-search trigger, and proposed labels that become review items and, once
confirmed, labels.

Internals, with reason: a recall-log turn (message, follow-up find) is written with
`RecallLog` because the hook that makes one needs a live prompt and a warm daemon."""

import json
import shlex
from pathlib import Path

import pytest

from ea import exitcodes
from ea.home import EaHome
from ea.recall_log import RecallLog
from helpers import SOURCE

SYNTHETIC_LABELS = (
    Path(__file__).parent.parent / "docs/recall-eval/synthetic-labels.jsonl"
)


def label(query, kind, *expected):
    return json.dumps({"query": query, "type": kind, "expected": list(expected)})


def label_file(tmp_path, lines):
    path = tmp_path / "labels.jsonl"
    path.write_text("\n".join(lines) + "\n")
    return path


@pytest.fixture
def synthetic(cli, tmp_path):
    """The synthetic Store, written by `ea eval synth` to a path outside any install."""
    path = tmp_path / "synthetic.db"
    assert cli("eval", "synth", str(path)).exit_code == 0
    return path


def report(cli, store, labels):
    result = cli(
        "eval", "recall", "--store", str(store), "--labels", str(labels), "--json"
    )
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


# --- the report ----------------------------------------------------------------


def test_the_report_gives_recall_at_5_per_query_type(cli, synthetic):
    out = report(cli, synthetic, SYNTHETIC_LABELS)

    assert out["k"] == 5
    assert set(out["types"]) == {"name", "typo", "paraphrase", "date"}
    assert out["types"]["name"]["recall"] == 1.0
    assert out["types"]["typo"]["recall"] == 1.0
    assert out["types"]["date"]["recall"] == 1.0
    assert 0 < out["types"]["paraphrase"]["recall"] < 1
    assert {m["query"] for m in out["misses"]} >= {"who fixes my pipes"}


def test_the_text_report_lists_each_type_and_the_trigger(cli, synthetic):
    result = cli(
        "eval", "recall", "--store", str(synthetic), "--labels", str(SYNTHETIC_LABELS)
    )

    assert result.exit_code == 0
    for kind in ("name", "typo", "paraphrase", "date"):
        assert kind in result.output
    assert "trigger" in result.output.lower()


def test_the_eval_runs_against_any_store_path_and_label_path(cli, synthetic, tmp_path):
    moved = tmp_path / "elsewhere" / "other-name.db"
    moved.parent.mkdir()
    synthetic.rename(moved)
    labels = label_file(tmp_path, [label("Dana Reyes", "name", "e1")])

    assert report(cli, moved, labels)["types"]["name"]["recall"] == 1.0


def test_a_label_naming_two_ids_scores_the_share_found(cli, synthetic, tmp_path):
    labels = label_file(tmp_path, [label("Dana Reyes", "name", "e1", "e9")])

    assert report(cli, synthetic, labels)["types"]["name"]["recall"] == 0.5


def test_a_relative_date_is_asked_as_of_the_labels_moment(cli, synthetic, tmp_path):
    asked = json.dumps(
        {"query": "what happened last week", "type": "date", "expected": ["r5"]}
    )
    # Without `as_of` "last week" is the week before today, not the store's week.
    assert report(cli, synthetic, label_file(tmp_path, [asked]))["misses"]
    on_time = json.dumps({**json.loads(asked), "as_of": "2026-06-15"})

    assert report(cli, synthetic, label_file(tmp_path, [on_time]))["misses"] == []


def test_a_store_that_does_not_exist_is_refused_and_not_created(cli, tmp_path):
    missing = tmp_path / "none.db"

    result = cli(
        "eval", "recall", "--store", str(missing), "--labels", str(SYNTHETIC_LABELS)
    )

    assert result.exit_code == 1
    assert not missing.exists()


def test_an_agent_session_may_not_run_eval_recall_or_synth_on_a_path(
    memory_ea, synthetic, tmp_path
):
    ran = memory_ea(
        "eval", "recall", "--store", str(synthetic), "--labels", str(SYNTHETIC_LABELS)
    )
    made = memory_ea("eval", "synth", str(tmp_path / "other.db"))

    assert (ran.exit_code, made.exit_code) == (exitcodes.NOT_ALLOWED,) * 2
    assert not (tmp_path / "other.db").exists()


# --- the label format ----------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        json.dumps({"type": "name", "expected": ["e1"]}),
        json.dumps({"query": "x", "type": "vibes", "expected": ["e1"]}),
        json.dumps({"query": "x", "type": "name", "expected": []}),
        json.dumps({"query": "x", "type": "name", "expected": ["dana"]}),
        json.dumps({"query": "x", "type": "date", "expected": ["e1"], "as_of": "soon"}),
    ],
)
def test_a_malformed_label_is_refused_as_a_usage_error(cli, synthetic, tmp_path, bad):
    labels = label_file(tmp_path, [label("Dana Reyes", "name", "e1"), bad])

    result = cli("eval", "recall", "--store", str(synthetic), "--labels", str(labels))

    assert result.exit_code == 2
    assert ":2" in result.output  # names the line


def test_blank_lines_and_comments_in_a_label_file_are_ignored(cli, synthetic, tmp_path):
    labels = label_file(
        tmp_path, ["# a comment", "", label("Dana Reyes", "name", "e1")]
    )

    assert report(cli, synthetic, labels)["labels"] == 1


def test_a_missing_label_file_is_a_usage_error(cli, synthetic, tmp_path):
    result = cli(
        "eval", "recall", "--store", str(synthetic), "--labels", str(tmp_path / "x")
    )

    assert result.exit_code == 2


# --- the semantic-search trigger -----------------------------------------------


def trigger_for(cli, synthetic, tmp_path, *, paraphrase_misses, paraphrase_hits):
    lines = [label("Dana Reyes", "name", "e1")] * 40
    lines += [label("who fixes my pipes", "paraphrase", "e8")] * paraphrase_misses
    lines += [label("when do I pay the landlord", "paraphrase", "e4")] * paraphrase_hits
    return report(cli, synthetic, label_file(tmp_path, lines))["trigger"]


def test_too_few_labels_say_so_and_do_not_trigger(cli, synthetic, tmp_path):
    out = report(cli, synthetic, SYNTHETIC_LABELS)

    assert out["trigger"].startswith("not enough labels")
    assert "18" in out["trigger"]


def test_enough_labels_with_many_paraphrase_misses_trigger(cli, synthetic, tmp_path):
    verdict = trigger_for(
        cli, synthetic, tmp_path, paraphrase_misses=3, paraphrase_hits=9
    )

    assert verdict.startswith("TRIGGERED")


def test_enough_labels_with_few_paraphrase_misses_do_not_trigger(
    cli, synthetic, tmp_path
):
    verdict = trigger_for(
        cli, synthetic, tmp_path, paraphrase_misses=1, paraphrase_hits=13
    )

    assert verdict.startswith("not triggered")


def test_misses_between_ten_and_fifteen_percent_are_to_watch(cli, synthetic, tmp_path):
    verdict = trigger_for(
        cli, synthetic, tmp_path, paraphrase_misses=2, paraphrase_hits=12
    )

    assert verdict.startswith("watch")


def test_enough_labels_but_under_ten_paraphrase_is_not_enough(cli, synthetic, tmp_path):
    verdict = trigger_for(
        cli, synthetic, tmp_path, paraphrase_misses=9, paraphrase_hits=0
    )

    assert verdict.startswith("not enough labels")


# --- confirming a label --------------------------------------------------------


def test_a_confirmed_label_is_appended_to_the_eval_set(cli, tmp_path):
    path = tmp_path / "labels.jsonl"
    args = ("eval", "confirm", "--labels", str(path), "--query", "who fixes my pipes",
            "--type", "paraphrase", "--expect", "e8", "--expect", "r5")  # fmt: skip

    assert cli(*args).exit_code == 0

    stored = json.loads(path.read_text().splitlines()[-1])
    assert stored == {
        "query": "who fixes my pipes",
        "type": "paraphrase",
        "expected": ["e8", "r5"],
    }


def test_confirming_the_same_label_twice_adds_it_once(cli, tmp_path):
    path = tmp_path / "labels.jsonl"
    args = ("eval", "confirm", "--labels", str(path), "--query", "q", "--type", "name",
            "--expect", "e1")  # fmt: skip

    cli(*args)
    cli(*args)

    assert len(path.read_text().splitlines()) == 1


def test_a_confirmed_label_is_part_of_the_next_report(cli, synthetic, tmp_path):
    path = tmp_path / "labels.jsonl"
    cli("eval", "confirm", "--labels", str(path), "--query", "Dana Reyes", "--type", "name",
        "--expect", "e1")  # fmt: skip

    assert report(cli, synthetic, path)["types"]["name"]["labels"] == 1


def test_confirming_a_label_with_an_unknown_type_is_a_usage_error(cli, tmp_path):
    result = cli("eval", "confirm", "--labels", str(tmp_path / "l"), "--query", "q",
                 "--type", "vibes", "--expect", "e1")  # fmt: skip

    assert result.exit_code == 2


# --- proposed labels -----------------------------------------------------------


@pytest.fixture
def proposing(memory_ea, memory_db, daemon):
    """The Assistant's Store with two entities, and a recall log in the install's store."""
    memory_ea("add", "person", "Tom Hadley", "--gist", "the plumber", *SOURCE)
    memory_ea("add", "person", "Dana Reyes", "--gist", "my dentist", *SOURCE)
    log = RecallLog(daemon.store)

    def turn(message, followup=None, *, injected=()):
        log.record(agent="assistant", session="s1", message=message,
                   injected=list(injected), elapsed_ms=3, keep_days=90)  # fmt: skip
        if followup:
            assert log.follow_up("s1", followup)

    memory_ea.turn = turn
    return memory_ea


def review(ea):
    result = ea("eval", "propose", "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)["review"]


def test_a_find_that_found_what_the_injection_missed_is_proposed(proposing):
    proposing.turn("who fixes my pipes", "plumber")

    [item] = review(proposing)

    assert "Tom Hadley" in item["question"]
    assert "who fixes my pipes" in item["question"]


def test_a_proposal_is_a_choice_of_each_type_or_skip_with_a_recommendation(proposing):
    proposing.turn("who fixes my pipes", "plumber")

    [item] = review(proposing)

    assert 2 <= len(item["options"]) <= 6
    assert [o.partition(" | ")[0] for o in item["options"]] == [
        "Add as name", "Add as typo", "Add as paraphrase", "Add as date", "Skip",
    ]  # fmt: skip
    assert item["options"][item["recommend"] - 1].startswith("Add as paraphrase")


def test_a_message_with_a_date_is_recommended_as_a_date_query(proposing):
    proposing.turn("what did the plumber do last week", "plumber")

    [item] = review(proposing)

    assert item["options"][item["recommend"] - 1].startswith("Add as date")


def test_a_find_that_found_only_what_was_injected_is_not_proposed(proposing):
    proposing.turn("who fixes my pipes", "plumber", injected=["e1"])

    assert review(proposing) == []


def test_a_message_without_a_following_find_is_not_proposed(proposing):
    proposing.turn("who fixes my pipes")

    assert review(proposing) == []


def test_a_find_that_found_nothing_is_not_proposed(proposing):
    proposing.turn("who fixes my pipes", "zzzz")

    assert review(proposing) == []


def test_a_message_already_in_the_eval_set_is_not_proposed_again(proposing, memory_db):
    proposing.turn("who fixes my pipes", "plumber")
    labels = EaHome.from_env().root / "eval" / "recall-labels.jsonl"
    labels.parent.mkdir(parents=True)
    labels.write_text(label("who fixes my pipes", "paraphrase", "e1") + "\n")

    assert review(proposing) == []


def test_the_pick_a_review_item_names_adds_the_label_to_the_eval_set(proposing):
    proposing.turn("who fixes my pipes", "plumber")
    [item] = review(proposing)
    pick = item["options"][item["recommend"] - 1].partition(" | ")[2]
    assert pick.startswith("ea eval confirm")

    assert proposing(*shlex.split(pick)[1:]).exit_code == 0

    labels = EaHome.from_env().root / "eval" / "recall-labels.jsonl"
    stored = json.loads(labels.read_text().splitlines()[-1])
    assert (stored["query"], stored["type"], stored["expected"]) == (
        "who fixes my pipes", "paraphrase", ["e1"],
    )  # fmt: skip
    assert review(proposing) == []


def test_propose_prints_how_many_items_are_to_review(proposing):
    proposing.turn("who fixes my pipes", "plumber")

    result = proposing("eval", "propose")

    assert result.exit_code == 0
    assert result.output.split()[0] == str(len(review(proposing)))
