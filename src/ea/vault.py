"""The vault: one encrypted file of secrets per install, owned by the daemon.

The file holds `{name: value}` encrypted with a Fernet key. The key lives in the OS
keyring (Keychain on macOS), or, where there is none, in a principal-only key file;
never beside the vault file. The file also holds that key sealed under a recovery key,
shown to the principal once and kept nowhere: a copy of the vault opens with it on a
fresh install. Only `ea.credentials` reads a value, and only to hand it to the call
that uses it (ADR 0005). The Claude login is never stored here.
"""

import json
import os
import stat
import threading
from pathlib import Path
from typing import Protocol

import keyring
from cryptography.fernet import Fernet, InvalidToken
from keyring.errors import KeyringError

KEYRING_SERVICE = "ea"


_NO_KEYRING = (
    "no OS keyring is available for the vault's key: "
    "unlock the keyring or install one, then run the command again"
)


class VaultError(Exception):
    """The vault cannot be opened; the message names what to do next."""


class KeyStore(Protocol):
    """Where the vault's key is kept: the OS keyring, or a fake in tests."""

    def key(self) -> bytes:
        """The key, made and kept on first use."""
        ...

    def store(self, key: bytes) -> None:
        """Keep `key` as this install's key, replacing any other."""
        ...


class KeyringKeyStore:
    """The vault key in the OS keyring, under one entry per install."""

    def __init__(self, install: str) -> None:
        """Name the keyring entry for the install at `install` (its data dir)."""
        self._install = install

    def key(self) -> bytes:
        """The key from the keyring, made there on first use."""
        try:
            stored = keyring.get_password(KEYRING_SERVICE, self._install)
            if stored is None:
                stored = Fernet.generate_key().decode()
                keyring.set_password(KEYRING_SERVICE, self._install, stored)
        except KeyringError as error:
            raise VaultError(_NO_KEYRING) from error
        return stored.encode()

    def store(self, key: bytes) -> None:
        """Keep `key` in the keyring."""
        try:
            keyring.set_password(KEYRING_SERVICE, self._install, key.decode())
        except KeyringError as error:
            raise VaultError(_NO_KEYRING) from error


class FileKeyStore:
    """The vault key in a file only the principal can read, for hosts with no keyring."""

    def __init__(self, path: Path) -> None:
        """Keep the key at `path` (mode 0600)."""
        self._path = path

    def exists(self) -> bool:
        """Whether the key file is there."""
        return self._path.exists()

    def key(self) -> bytes:
        """The key from the file, made there on first use; refused if others can read."""
        if not self._path.exists():
            self.store(Fernet.generate_key())
        if stat.S_IMODE(self._path.stat().st_mode) & 0o077:
            raise VaultError(
                f"the vault's key file {self._path} is readable by others: "
                f"run `chmod 600 {self._path}`, then run the command again"
            )
        return self._path.read_bytes()

    def store(self, key: bytes) -> None:
        """Write `key` to the file, readable only by the principal."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key)
        temp.replace(self._path)


class FallbackKeyStore:
    """The keyring's key, or the key file's where there is no keyring.

    A key file that exists wins: it was made because the keyring was missing, and a
    keyring that comes back must not hand out a different key.
    """

    def __init__(self, primary: KeyStore, fallback: FileKeyStore) -> None:
        """Use `primary` unless `fallback`'s file exists or `primary` is unavailable."""
        self._primary = primary
        self._fallback = fallback

    def key(self) -> bytes:
        """The key from the key file if there is one, else the keyring, else a new file."""
        if self._fallback.exists():
            return self._fallback.key()
        try:
            return self._primary.key()
        except VaultError:
            return self._fallback.key()

    def store(self, key: bytes) -> None:
        """Keep `key` in the file if it is the one in use, else the keyring, else a file."""
        if self._fallback.exists():
            self._fallback.store(key)
            return
        try:
            self._primary.store(key)
        except VaultError:
            self._fallback.store(key)


class Vault:
    """The encrypted secrets file: set a secret, list names, read a value."""

    def __init__(self, path: Path, keys: KeyStore) -> None:
        """Keep the vault at `path`, encrypted with the key `keys` holds."""
        self._path = path
        self._keys = keys
        self._lock = threading.Lock()

    def _read(self) -> tuple[bytes, str | None] | None:
        """The vault file's sealed secrets and sealed key (None for a first-run file)."""
        try:
            blob = self._path.read_bytes()
        except FileNotFoundError:
            return None
        if not blob.startswith(b"{"):  # a vault from before the recovery key
            return blob, None
        envelope = json.loads(blob)
        return envelope["data"].encode(), envelope["recovery"]

    def _load(self) -> dict[str, str]:
        read = self._read()
        if read is None:
            return {}
        try:
            plain = Fernet(self._keys.key()).decrypt(read[0])
        except InvalidToken as error:
            raise VaultError(
                "the vault does not open with the key this machine holds: "
                "run `ea secret recover` with the recovery key, "
                "or set the secrets again"
            ) from error
        loaded: dict[str, str] = json.loads(plain)
        return loaded

    def _save(self, secrets: dict[str, str]) -> str | None:
        """Write `secrets`; returns a new recovery key when this made the vault."""
        key = self._keys.key()
        read = self._read()
        recovery_key: str | None = None
        sealed_key = read[1] if read else None
        if sealed_key is None:
            recovery_key = Fernet.generate_key().decode()
            sealed_key = Fernet(recovery_key.encode()).encrypt(key).decode()
        data = Fernet(key).encrypt(json.dumps(secrets).encode()).decode()
        self._write(json.dumps({"recovery": sealed_key, "data": data}).encode())
        return recovery_key

    def _write(self, blob: bytes) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(blob)
        temp.replace(self._path)

    def recover(self, recovery_key: str) -> None:
        """Open a copied vault with its recovery key and keep its key on this machine.

        A wrong key raises VaultError and changes nothing.
        """
        refused = VaultError("that is not this vault's recovery key: nothing changed")
        read = self._read()
        if read is None or read[1] is None:
            raise VaultError("there is no vault here with a recovery key to open")
        try:
            key = Fernet(recovery_key.strip().encode()).decrypt(read[1].encode())
            Fernet(key).decrypt(read[0])
        except (InvalidToken, ValueError) as error:
            raise refused from error
        with self._lock:
            self._keys.store(key)

    def set(self, name: str, value: str) -> str | None:
        """Store `value` under `name`, replacing what was there.

        Returns the recovery key if this made the vault, to show once; else None.
        """
        with self._lock:
            secrets = self._load()
            secrets[name] = value
            return self._save(secrets)

    def names(self) -> list[str]:
        """The names of the stored secrets, sorted."""
        with self._lock:
            return sorted(self._load())

    def value(self, name: str) -> str | None:
        """The value stored under `name`, or None. Only `ea.credentials` calls this."""
        with self._lock:
            return self._load().get(name)
