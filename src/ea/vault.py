"""The vault: one encrypted file of secrets per install, owned by the daemon.

The file holds `{name: value}` encrypted with a Fernet key. The key lives in the OS
keyring (Keychain on macOS), never beside the file. Only `ea.credentials` reads a
value, and only to hand it to the call that uses it (ADR 0005). The Claude login is
never stored here.
"""

import json
import os
import threading
from pathlib import Path
from typing import Protocol

import keyring
from cryptography.fernet import Fernet, InvalidToken
from keyring.errors import KeyringError

KEYRING_SERVICE = "ea"


class VaultError(Exception):
    """The vault cannot be opened; the message names what to do next."""


class KeyStore(Protocol):
    """Where the vault's key is kept: the OS keyring, or a fake in tests."""

    def key(self) -> bytes:
        """The key, made and kept on first use."""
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
            raise VaultError(
                "no OS keyring is available for the vault's key: "
                "unlock the keyring or install one, then run the command again"
            ) from error
        return stored.encode()


class Vault:
    """The encrypted secrets file: set a secret, list names, read a value."""

    def __init__(self, path: Path, keys: KeyStore) -> None:
        """Keep the vault at `path`, encrypted with the key `keys` holds."""
        self._path = path
        self._keys = keys
        self._lock = threading.Lock()

    def _load(self) -> dict[str, str]:
        try:
            blob = self._path.read_bytes()
        except FileNotFoundError:
            return {}
        try:
            plain = Fernet(self._keys.key()).decrypt(blob)
        except InvalidToken as error:
            raise VaultError(
                "the vault does not open with the key in the keyring: "
                "restore the key from the recovery key, or set the secrets again"
            ) from error
        loaded: dict[str, str] = json.loads(plain)
        return loaded

    def _save(self, secrets: dict[str, str]) -> None:
        blob = Fernet(self._keys.key()).encrypt(json.dumps(secrets).encode())
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(blob)
        temp.replace(self._path)

    def set(self, name: str, value: str) -> None:
        """Store `value` under `name`, replacing what was there."""
        with self._lock:
            secrets = self._load()
            secrets[name] = value
            self._save(secrets)

    def names(self) -> list[str]:
        """The names of the stored secrets, sorted."""
        with self._lock:
            return sorted(self._load())

    def value(self, name: str) -> str | None:
        """The value stored under `name`, or None. Only `ea.credentials` calls this."""
        with self._lock:
            return self._load().get(name)
