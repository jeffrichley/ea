"""`ea secret import-keepass`: titles shown, ticked entries imported, original untouched."""

import hashlib
import shutil
from pathlib import Path

import pytest

from ea.keepass import KeepassError, read_entries
from ea.vault import Vault
from helpers import FakeKeyStore

FIXTURE = Path(__file__).parent / "fixtures" / "pepper.kdbx"
PASSWORD = "correct horse"
VALUES = ["mail-VALUE-1", "gh-VALUE-2", "cal-VALUE-3"]


@pytest.fixture
def keepass(tmp_path):
    """A read-only copy of the fixture file, so any write to it fails loudly."""
    path = tmp_path / "pepper.kdbx"
    shutil.copy(FIXTURE, path)
    path.chmod(0o444)
    return path


@pytest.fixture
def keys():
    return FakeKeyStore()


@pytest.fixture
def box(make_daemon, agent_cli, tmp_path, keys):
    for agent in ("assistant", "scout"):
        (tmp_path / "agents" / agent).mkdir(parents=True)
    daemon = make_daemon(keys=keys)
    return daemon, agent_cli(daemon)


def stored(daemon):
    return daemon.app.state.credentials.grants()


def test_ticked_entries_are_imported_each_with_its_grants(box, keepass):
    daemon, principal = box

    result = principal(
        "secret",
        "import-keepass",
        str(keepass),
        input=f"{PASSWORD}\n1,3\nassistant\nassistant, scout\n",
    )

    assert result.exit_code == 0, result.output
    assert stored(daemon) == {
        "pepper-mail": ["assistant"],
        "calendar-key": ["assistant", "scout"],
    }


def test_the_imported_value_is_the_entrys_password(box, keepass, keys, tmp_path):
    daemon, principal = box
    principal(
        "secret", "import-keepass", str(keepass), input=f"{PASSWORD}\n1\nassistant\n"
    )

    value = Vault(tmp_path / "ea-home" / "vault.enc", keys).value("pepper-mail")

    assert value == VALUES[0]


def test_only_titles_are_shown_never_a_value(box, keepass):
    _, principal = box

    result = principal(
        "secret", "import-keepass", str(keepass), input=f"{PASSWORD}\nall\n\n\n\n"
    )

    assert "Pepper mail" in result.output
    assert not [v for v in VALUES if v in result.output + result.stderr]
    assert PASSWORD not in result.output


def test_unticked_entries_are_not_imported(box, keepass):
    daemon, principal = box

    result = principal(
        "secret", "import-keepass", str(keepass), input=f"{PASSWORD}\n\n"
    )

    assert result.exit_code == 0
    assert stored(daemon) == {}


def test_the_original_file_is_never_written(box, keepass):
    _, principal = box
    before = (hashlib.sha256(keepass.read_bytes()).digest(), keepass.stat().st_mtime_ns)

    principal(
        "secret", "import-keepass", str(keepass), input=f"{PASSWORD}\nall\na\na\na\n"
    )

    after = (hashlib.sha256(keepass.read_bytes()).digest(), keepass.stat().st_mtime_ns)
    assert after == before


def test_a_wrong_password_imports_nothing(box, keepass):
    daemon, principal = box

    result = principal("secret", "import-keepass", str(keepass), input="nope\n")

    assert result.exit_code == 1
    assert stored(daemon) == {}


def test_an_agent_session_cannot_import(box, keepass, agent_cli):
    daemon, _ = box
    session = daemon.tokens.issue(
        "assistant", daemon.store.create_thread("t", "assistant").id
    )

    result = agent_cli(daemon, session)(
        "secret", "import-keepass", str(keepass), input=f"{PASSWORD}\n"
    )

    assert result.exit_code == 4
    assert stored(daemon) == {}


def test_a_file_that_is_not_keepass_is_refused(tmp_path):
    with pytest.raises(KeepassError):
        read_entries(b"not a keepass file at all", PASSWORD)


def test_the_import_that_makes_the_vault_prints_its_recovery_key_once(box, keepass):
    _, principal = box
    first = principal(
        "secret", "import-keepass", str(keepass), input=f"{PASSWORD}\n1\nassistant\n"
    )
    second = principal(
        "secret", "import-keepass", str(keepass), input=f"{PASSWORD}\n3\nassistant\n"
    )

    keys_shown = [
        x for x in first.output.splitlines() if x.startswith("recovery key: ")
    ]
    assert len(keys_shown) == 1
    assert keys_shown[0].removeprefix("recovery key: ").strip()
    assert "recovery key" not in second.output
