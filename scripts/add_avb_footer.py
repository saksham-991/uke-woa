#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Append an AOSP AVB 1.0 SHA256_RSA2048 hash footer to a Mu-Silicium UEFI boot.img.

Pure-python port of MuxYang/uke-woa-tools scripts/add_avb_footer.py (MIT) --
binary-format logic vendored 1:1; RSA-2048 + PKCS#1 v1.5 implemented inline so
the script runs anywhere with stdlib only (no `cryptography`, no openssl CLI).

Xiaomi Pad 7 (uke, SM7675) stock vbmeta chains `boot` (rollback_loc 3), so ABL
requires a valid AVB hash footer (`AVBf` + `AVB0` VBMeta) at the end of the 96 MiB
`boot_b` partition even with an unlocked bootloader.

Deterministic: the RSA test key is derived from a fixed SHA-256-DRBG seed, so
the same input always produces the same image (required by the 4x repack
verification ladder). TEST SIGNING ONLY -- accepted by the unlocked bootloader,
never used for production.
"""
from __future__ import annotations

import argparse
import hashlib
import struct
from pathlib import Path

BOOT_PARTITION_SIZE = 100_663_296  # 96 MiB (24576 * 4096)
FIXED_SEED = b"uke-woa-boot-b-avb-test-seed-v1"  # test key: fixed, deterministic

# ---------------------------------------------------------------- RSA (pure)

class Drbg:
    """SHA-256 counter-mode DRBG (NIST SP 800-90A style, simplified)."""
    def __init__(self, seed: bytes):
        self.seed = seed
        self.ctr = 0
        self.buf = b""

    def _refill(self) -> None:
        self.buf += hashlib.sha256(self.seed + struct.pack(">Q", self.ctr)).digest()
        self.ctr += 1

    def read(self, n: int) -> bytes:
        while len(self.buf) < n:
            self._refill()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


def is_probable_prime(n: int, rng: Drbg, rounds: int = 40) -> bool:
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = int.from_bytes(rng.read(16), "big") % (n - 3) + 2
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def gen_prime(bits: int, rng: Drbg) -> int:
    while True:
        cand = int.from_bytes(rng.read(bits // 8), "big") | (1 << (bits - 1)) | 1
        if is_probable_prime(cand, rng):
            return cand


def egcd(a: int, b: int) -> tuple[int, int, int]:
    if b == 0:
        return a, 1, 0
    g, x, y = egcd(b, a % b)
    return g, y, x - (a // b) * y


def gen_key(seed: bytes = FIXED_SEED) -> tuple[int, int, int]:
    """Deterministic RSA-2048: returns (n, e, d). e = 65537."""
    rng = Drbg(hashlib.sha256(seed).digest())
    e = 65537
    while True:
        p = gen_prime(1024, rng)
        q = gen_prime(1024, rng)
        if p == q:
            continue
        n = p * q
        lam = (p - 1) * (q - 1) // __import__("math").gcd(p - 1, q - 1)
        if __import__("math").gcd(e, lam) != 1:
            continue
        d = egcd(e, lam)[1] % lam
        return n, e, d


def i2b(x: int, size: int = 256) -> bytes:
    return x.to_bytes(size, "big")


def b2i(b: bytes) -> int:
    return int.from_bytes(b, "big")


# PKCS#1 v1.5 DigestInfo prefix for SHA-256
_SHA256_DI = bytes.fromhex("3031300d060960864801650304020105000420")


def pkcs1_v15_sign(msg: bytes, n: int, d: int) -> bytes:
    digest = hashlib.sha256(msg).digest()
    t = _SHA256_DI + digest
    em_len = 256
    em = b"\x00\x01" + b"\xff" * (em_len - len(t) - 3) + b"\x00" + t
    assert len(em) == em_len
    return i2b(pow(b2i(em), d, n))


def pkcs1_v15_verify(msg: bytes, sig: bytes, n: int, e: int) -> bool:
    em = i2b(pow(b2i(sig), e, n))
    digest = hashlib.sha256(msg).digest()
    t = _SHA256_DI + digest
    expect = b"\x00\x01" + b"\xff" * (256 - len(t) - 3) + b"\x00" + t
    return em == expect


# ---------------------------------------------------------------- AVB format

def pad_to(data: bytes, align: int) -> bytes:
    rem = len(data) % align
    return data if rem == 0 else data + b"\x00" * (align - rem)


def encode_avb_rsa2048_pubkey(n: int, e: int) -> bytes:
    num_bits = 2048
    b = 1 << 32
    n0inv = (b - pow(n % b, -1, b)) % b
    r = 1 << num_bits
    rr = pow(r, 2, n)
    return (
        struct.pack(">II", num_bits, n0inv)
        + n.to_bytes(256, "big")
        + rr.to_bytes(256, "big")
    )


def make_hash_descriptor(part_name: str, image_data: bytes, salt: bytes) -> bytes:
    digest = hashlib.sha256(salt + image_data).digest()
    pn_bytes = part_name.encode("ascii")
    alg_bytes = b"sha256".ljust(32, b"\x00")
    body = (
        struct.pack(
            ">Q32sIIII60s",
            len(image_data),
            alg_bytes,
            len(pn_bytes),
            len(salt),
            len(digest),
            0,
            b"\x00" * 60,
        )
        + pn_bytes
        + salt
        + digest
    )
    body = pad_to(body, 8)
    return struct.pack(">QQ", 2, len(body)) + body


def make_prop_descriptor(key: str, value: str) -> bytes:
    kb = key.encode("utf-8")
    vb = value.encode("utf-8")
    body = struct.pack(">QQ", len(kb), len(vb)) + kb + b"\x00" + vb + b"\x00"
    body = pad_to(body, 8)
    return struct.pack(">QQ", 0, len(body)) + body


def build_avb_image(
    src_path: Path,
    dst_path: Path,
    part_name: str = "boot",
    part_size: int = BOOT_PARTITION_SIZE,
    os_version: str = "14",
    security_patch: str = "2026-10-01",
) -> None:
    raw = src_path.read_bytes()
    if raw[:8] != b"ANDROID!":
        raise SystemExit(f"{src_path} does not start with ANDROID! magic")
    orig_data = pad_to(raw, 4096)

    n, e, d = gen_key()
    pub_blob = encode_avb_rsa2048_pubkey(n, e)

    salt = hashlib.sha256(b"uke-woa-boot-b-avb-salt").digest()
    descriptors = (
        make_hash_descriptor(part_name, orig_data, salt)
        + make_prop_descriptor("com.android.build.boot.os_version", os_version)
        + make_prop_descriptor("com.android.build.boot.security_patch", security_patch)
    )

    desc_sz = len(descriptors)
    aux_block = pad_to(descriptors + pub_blob, 64)
    aux_sz = len(aux_block)
    auth_sz = 320  # pad_to(32 hash + 256 sig, 64)

    rel_bytes = b"avbtool 1.4.0".ljust(48, b"\x00")
    header = struct.pack(
        ">4sIIQQIQQQQQQQQQQQII48s80s",
        b"AVB0",
        1,              # required_libavb_version_major
        0,              # required_libavb_version_minor
        auth_sz,
        aux_sz,
        1,              # AVB_ALGORITHM_TYPE_SHA256_RSA2048
        0,              # hash_offset
        32,             # hash_size
        32,             # signature_offset
        256,            # signature_size
        desc_sz,        # public_key_offset (within aux block)
        len(pub_blob),  # public_key_size
        0, 0,           # public_key_metadata
        0,              # descriptors_offset
        desc_sz,        # descriptors_size
        0,              # rollback_index
        0,              # flags
        0,              # rollback_index_location
        rel_bytes,
        b"\x00" * 80,
    )
    assert len(header) == 256

    signed_payload = header + aux_block
    vbmeta_sig = pkcs1_v15_sign(signed_payload, n, d)
    assert pkcs1_v15_verify(signed_payload, vbmeta_sig, n, e), "self-verify failed"
    vbmeta_hash = hashlib.sha256(signed_payload).digest()
    auth_block = pad_to(vbmeta_hash + vbmeta_sig, 64)
    assert len(auth_block) == auth_sz

    vbmeta_blob = header + auth_block + aux_block
    vbmeta_off = len(orig_data)
    vbmeta_sz = len(vbmeta_blob)
    if vbmeta_off + vbmeta_sz + 64 > part_size:
        raise SystemExit("Image + VBMeta exceeds partition size")

    footer = struct.pack(
        ">4sIIQQQ28s",
        b"AVBf",
        1, 0,
        len(orig_data),
        vbmeta_off,
        vbmeta_sz,
        b"\x00" * 28,
    )
    assert len(footer) == 64

    with dst_path.open("wb") as f:
        f.write(orig_data)
        f.write(vbmeta_blob)
        pad_len = part_size - (vbmeta_off + vbmeta_sz) - 64
        f.write(b"\x00" * pad_len)
        f.write(footer)

    assert dst_path.stat().st_size == part_size
    print(
        f"AVB_SIGNED_OK: {dst_path} ({part_size} B, orig={len(orig_data)} B, "
        f"vbmeta_off={vbmeta_off}, vbmeta_sz={vbmeta_sz}, sha256={hashlib.sha256(orig_data).hexdigest()[:16]})"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--partition-size", type=int, default=BOOT_PARTITION_SIZE)
    args = ap.parse_args()
    build_avb_image(args.input, args.output, part_size=args.partition_size)


if __name__ == "__main__":
    main()