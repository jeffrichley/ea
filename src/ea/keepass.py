"""A minimal KeePass (KDBX 4) reader: entry titles and passwords, password-only keys.

Written here, not taken from `pykeepass`, because every KeePass library on PyPI is
GPL. It reads the formats KeePass 2.35+ and KeePassXC write by default: Argon2 key
derivation, AES-256 or ChaCha20 for the body, and a ChaCha20 inner stream for protected
values. Anything else is refused with a message, never guessed at.
"""

import base64
import gzip
import hashlib
import hmac
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from argon2.low_level import Type, hash_secret_raw
from cryptography.hazmat.primitives.ciphers import (
    Cipher,
    CipherContext,
    algorithms,
    modes,
)

SIGNATURE = bytes.fromhex("03d9a29a67fb4bb5")
AES256 = bytes.fromhex("31c1f2e6bf714350be5805216afc5aff")
CHACHA20 = bytes.fromhex("d6038a2b8b6f4cb5a524339a31dbb59a")
MAJOR = 4
CHACHA20_STREAM = 3
ARGON2 = {
    bytes.fromhex("ef636ddf8c29444b91f7a9a403e30a0c"): Type.D,
    bytes.fromhex("9e298b1956db4773b23dfc3ec6f0a1e6"): Type.ID,
}


class KeepassError(Exception):
    """The file can't be read: unsupported, damaged, or the wrong password."""


@dataclass(frozen=True)
class Entry:
    """A KeePass entry: its title and its password (never shown, only imported)."""

    title: str
    password: str


def _variants(data: bytes) -> dict[str, bytes | int]:
    """Decode a KDBX VariantDictionary (the KDF parameters)."""
    out: dict[str, bytes | int] = {}
    pos = 2
    while data[pos] != 0:
        kind = data[pos]
        name_size = struct.unpack_from("<I", data, pos + 1)[0]
        name = data[pos + 5 : pos + 5 + name_size].decode()
        pos += 5 + name_size
        size = struct.unpack_from("<I", data, pos)[0]
        raw = data[pos + 4 : pos + 4 + size]
        pos += 4 + size
        if kind in (0x04, 0x05, 0x0C, 0x0D):
            out[name] = int.from_bytes(raw, "little")
        else:
            out[name] = raw
    return out


def _fields(data: bytes, pos: int) -> tuple[dict[int, bytes], int]:
    """Read id/size/data header fields up to the end marker (id 0)."""
    fields: dict[int, bytes] = {}
    while True:
        field_id = data[pos]
        size = struct.unpack_from("<I", data, pos + 1)[0]
        fields[field_id] = data[pos + 5 : pos + 5 + size]
        pos += 5 + size
        if field_id == 0:
            return fields, pos


def _chacha(key: bytes, nonce: bytes) -> CipherContext:
    return Cipher(algorithms.ChaCha20(key, b"\0" * 4 + nonce), mode=None).decryptor()


def read_entries(data: bytes, password: str) -> list[Entry]:
    """Every entry in a KDBX 4 file that has a password, in file order."""
    try:
        return _read(data, password)
    except KeepassError:
        raise
    except (IndexError, struct.error, ValueError, ET.ParseError, OSError) as error:
        raise KeepassError("not a readable KeePass 2 file") from error


def _read(data: bytes, password: str) -> list[Entry]:
    if data[:8] != SIGNATURE:
        raise KeepassError("not a KeePass 2 file")
    major = struct.unpack_from("<H", data, 10)[0]
    if major != MAJOR:
        raise KeepassError("only KDBX 4 files (KeePass 2.35+) are supported")
    fields, pos = _fields(data, 12)
    header = data[:pos]
    if hashlib.sha256(header).digest() != data[pos : pos + 32]:
        raise KeepassError("the file is damaged")
    kdf = _variants(fields[11])
    argon = ARGON2.get(bytes(kdf.get("$UUID", b"")))
    if argon is None:
        raise KeepassError("only Argon2 key derivation is supported")
    composite = hashlib.sha256(hashlib.sha256(password.encode()).digest()).digest()
    transformed = hash_secret_raw(
        composite,
        bytes(kdf["S"]),
        time_cost=int(kdf["I"]),
        memory_cost=int(kdf["M"]) // 1024,
        parallelism=int(kdf["P"]),
        hash_len=32,
        type=argon,
        version=int(kdf.get("V", 0x13)),
    )
    seed = fields[4]
    hmac_base = hashlib.sha512(seed + transformed + b"\x01").digest()
    header_key = hashlib.sha512(b"\xff" * 8 + hmac_base).digest()
    wanted = hmac.new(header_key, header, hashlib.sha256).digest()
    if not hmac.compare_digest(wanted, data[pos + 32 : pos + 64]):
        raise KeepassError("wrong password")
    body = _blocks(data, pos + 64, hmac_base)
    cipher_id, iv = fields[2], fields[7]
    master = hashlib.sha256(seed + transformed).digest()
    if cipher_id == AES256:
        decryptor = Cipher(algorithms.AES(master), modes.CBC(iv)).decryptor()
        plain = decryptor.update(body) + decryptor.finalize()
        plain = plain[: -plain[-1]]
    elif cipher_id == CHACHA20:
        decryptor = _chacha(master, iv)
        plain = decryptor.update(body)
    else:
        raise KeepassError("unsupported cipher")
    if struct.unpack("<I", fields[3])[0] == 1:
        plain = gzip.decompress(plain)
    inner, pos = _fields(plain, 0)
    if struct.unpack("<I", inner[1])[0] != CHACHA20_STREAM:
        raise KeepassError("only the ChaCha20 inner stream is supported")
    digest = hashlib.sha512(inner[2]).digest()
    return _entries(plain[pos:], _chacha(digest[:32], digest[32:44]))


def _blocks(data: bytes, pos: int, hmac_base: bytes) -> bytes:
    """Join the body's HMAC-checked blocks."""
    out = b""
    index = 0
    while True:
        mac = data[pos : pos + 32]
        size = struct.unpack_from("<I", data, pos + 32)[0]
        block = data[pos + 36 : pos + 36 + size]
        key = hashlib.sha512(struct.pack("<Q", index) + hmac_base).digest()
        wanted = hmac.new(
            key, struct.pack("<QI", index, size) + block, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(wanted, mac):
            raise KeepassError("the file is damaged")
        if size == 0:
            return out
        out += block
        pos += 36 + size
        index += 1


def _entries(xml: bytes, stream: CipherContext) -> list[Entry]:
    root = ET.fromstring(xml)
    for value in root.iter("Value"):  # document order: the stream's order
        if value.get("Protected", "").lower() == "true":
            raw = base64.b64decode(value.text or "")
            value.text = stream.update(raw).decode()
    found: list[Entry] = []

    def walk(group: ET.Element) -> None:
        for child in group:
            if child.tag == "Group":
                walk(child)
            elif child.tag == "Entry":
                strings = {
                    s.findtext("Key"): s.findtext("Value") or ""
                    for s in child.findall("String")
                }
                if strings.get("Password"):
                    found.append(
                        Entry(strings.get("Title") or "", strings["Password"] or "")
                    )

    top = root.find("Root")
    walk(top if top is not None else root)
    return found
