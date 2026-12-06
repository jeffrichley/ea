"""The vault's recovery key and key-file fallback: what comes back, what is refused."""

import shutil
import stat

import pytest
from keyring.errors import NoKeyringError

from ea import vault as vault_module
from ea.vault import FallbackKeyStore, FileKeyStore, KeyringKeyStore, Vault, VaultError
from helpers import FakeKeyStore

VALUE = "s3cr3t-token-VALUE-9f2c"


class Box:
    """A daemon with the `assistant` home, and a way to start another over a copy."""

    def __init__(self, make_daemon, agent_cli, tmp_path, keys):
        (tmp_path / "agents" / "assistant").mkdir(parents=True)
        self._make_daemon = make_daemon
        self._agent_cli = agent_cli
        self.tmp_path = tmp_path
        self.keys = keys
        self.vault_file = tmp_path / "ea-home" / "vault.enc"
        self.daemon = make_daemon(keys=keys)
        self.principal = agent_cli(self.daemon)

    def store(self, name="mail-pepper"):
        return self.principal(
            "secret", "set", name, "--for", "assistant", input=VALUE + "\n"
        )

    def fresh_install(self):
        """A second daemon holding a copy of the vault but a new, empty key store."""
        copy = self.tmp_path / "fresh" / "vault.enc"
        copy.parent.mkdir()
        shutil.copy(self.vault_file, copy)
        keys = FakeKeyStore()
        daemon = self._make_daemon(keys=keys, vault_path=copy)
        self.fresh = daemon
        return self._agent_cli(daemon), keys, copy


@pytest.fixture
def box(make_daemon, agent_cli, tmp_path):
    return Box(make_daemon, agent_cli, tmp_path, FakeKeyStore())


def recovery_key_of(result):
    """The recovery key the first `secret set` printed, on a line of its own."""
    lines = [x for x in result.output.splitlines() if x.startswith("recovery key: ")]
    assert len(lines) == 1, result.output
    return lines[0].removeprefix("recovery key: ").strip()


def test_the_first_set_shows_a_recovery_key_once(box):
    first = box.store("mail-pepper")
    second = box.store("mail-work")

    assert first.exit_code == 0, first.output
    assert recovery_key_of(first)
    assert second.exit_code == 0
    assert "recovery key" not in second.output


def test_the_recovery_key_is_not_stored_in_clear_where_ea_writes(box):
    key = recovery_key_of(box.store())

    written = [p for p in box.tmp_path.rglob("*") if p.is_file()]
    assert box.vault_file in written
    for path in written:
        assert key.encode() not in path.read_bytes(), path


def test_a_vault_copied_to_a_fresh_install_opens_with_the_recovery_key(box):
    key = recovery_key_of(box.store())
    principal, keys, copy = box.fresh_install()

    assert principal("secret", "list").exit_code == 1

    recovered = principal("secret", "recover", input=key + "\n")

    assert recovered.exit_code == 0, recovered.output
    assert principal("secret", "list", "--json").output.strip() == '["mail-pepper"]'
    assert Vault(copy, keys).names() == ["mail-pepper"]


def test_a_wrong_recovery_key_is_refused_and_the_vault_left_untouched(box):
    box.store()
    principal, keys, copy = box.fresh_install()
    before = copy.read_bytes()
    wrong = vault_module.Fernet.generate_key().decode()

    result = principal("secret", "recover", input=wrong + "\n")

    assert result.exit_code == 4
    assert copy.read_bytes() == before
    with pytest.raises(VaultError):
        Vault(copy, keys).names()


def test_an_agent_session_cannot_recover_the_vault(box):
    key = recovery_key_of(box.store())
    principal, keys, copy = box.fresh_install()
    session = box.fresh.tokens.issue("assistant", None)

    response = box.fresh.client.post(
        "/secrets/recover",
        headers={"Authorization": f"Bearer {session.token}"},
        json={"recovery_key": key},
    )

    assert response.status_code == 403
    with pytest.raises(VaultError):
        Vault(copy, keys).names()


def test_the_key_file_is_readable_only_by_the_principal(tmp_path):
    path = tmp_path / "vault.key"

    key = FileKeyStore(path).key()

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert FileKeyStore(path).key() == key


def test_a_key_file_others_can_read_is_refused(tmp_path):
    path = tmp_path / "vault.key"
    FileKeyStore(path).key()
    path.chmod(0o644)

    with pytest.raises(VaultError):
        FileKeyStore(path).key()


def test_with_no_keyring_the_key_goes_to_the_key_file_and_the_vault_works(
    tmp_path, monkeypatch
):
    def no_keyring(*_args):
        raise NoKeyringError

    monkeypatch.setattr(vault_module.keyring, "get_password", no_keyring)
    monkeypatch.setattr(vault_module.keyring, "set_password", no_keyring)
    keyfile = tmp_path / "vault.key"
    keys = FallbackKeyStore(KeyringKeyStore("install"), FileKeyStore(keyfile))
    vault = Vault(tmp_path / "vault.enc", keys)

    vault.set("mail-pepper", VALUE)

    assert keyfile.exists()
    assert Vault(tmp_path / "vault.enc", keys).value("mail-pepper") == VALUE


def test_once_a_key_file_holds_the_key_a_returning_keyring_does_not_replace_it(
    tmp_path, monkeypatch
):
    keyfile = tmp_path / "vault.key"
    fixed = FileKeyStore(keyfile).key()
    monkeypatch.setattr(vault_module.keyring, "get_password", lambda *_: "other")

    keys = FallbackKeyStore(KeyringKeyStore("install"), FileKeyStore(keyfile))

    assert keys.key() == fixed
