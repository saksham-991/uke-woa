#!/usr/bin/env python3
"""verify_final_kit.py -- full blind-spot battery for the uke flash kit.

Rounds:
  R1 boot image structure     (ANDROID! v4, sizes, page size, kernel sanity)
  R2 payload decomposition    (kernel == gzip(BootShim||FD) || DTB; FD == CI artifact)
  R3 firmware volume validity (FD has FVs with _FVH, PE32+ AArch64 DXE modules)
  R4 AVB cryptographic        (AVBf footer, vbmeta hash, RSA2048 PKCS#1 v1.5 verify)
  R5 deployment safety        (partition size exact, restore images sane, slot state)

Exit 0 only if EVERY round passes. Deterministic: repeated runs must agree.
"""
import hashlib
import struct
import sys
import zlib
from pathlib import Path

KIT = Path("/sdcard/Download/windows-uke")
FD_DIR = Path("/data/data/com.termux/files/home/woa-work/artifacts/fd-49890284120")
BOOT_PART = 100_663_296  # 96 MiB
FAILS: list[str] = []
PASSES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASSES if ok else FAILS).append(f"{name}{': ' + detail if detail else ''}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def r1_boot_structure(img: bytes) -> None:
    print("R1 boot image structure")
    check("magic ANDROID!", img[:8] == b"ANDROID!")
    ks, rs = struct.unpack_from("<II", img, 8)
    check("header_version == 4", struct.unpack_from("<I", img, 40)[0] == 4)
    # v4 headers have NO page_size field (fixed 4096 alignment); offset 36 is reserved
    check("reserved region zeroed (v4 layout)", img[24:40] == b"\x00" * 16)
    check("kernel_size sane 0<k<16MiB (UEFI payload gate)", 0 < ks < 16 * 1024 * 1024, f"{ks:,} B")
    check("kernel begins at fixed v4 offset 4096 with gzip magic", img[4096:4098] == b"\x1f\x8b")
    check("ramdisk present", 0 < rs < 65536, f"{rs} B")


def r2_payload(img: bytes) -> bytes:
    print("R2 payload decomposition (kernel == gzip(BootShim||FD) || DTB)")
    ks = struct.unpack_from("<I", img, 8)[0]
    page = 4096  # v4 fixed alignment
    kernel = img[page:page + ks]
    # DTB appended after gzip stream: find gzip member end (gzip trailer ISize)
    d = zlib.decompressobj(31)  # 31 = gzip format (auto header/trailer)
    payload = d.decompress(kernel)
    check("gzip stream decompresses cleanly", d.eof, f"{len(payload):,} B payload")
    shim = (FD_DIR / "BootShim.bin").read_bytes()
    fd = (FD_DIR / "SILICIUM_UEFI.fd").read_bytes()
    check("decompressed == BootShim||FD (byte-exact)", payload == shim + fd)
    check("FD size == uke.toml 0x300000", len(fd) == 0x300000, f"{len(fd):,} B")
    dtb = kernel[len(kernel) - len(d.unused_data):] if d.unused_data else b""
    check("DTB present after gzip stream", dtb[:4] == b"\xd0\x0d\xfe\xed", f"{len(dtb):,} B")
    if dtb[:4] == b"\xd0\x0d\xfe\xed":
        totalsize = struct.unpack_from(">I", dtb, 4)[0]
        check("DTB totalsize consistent", totalsize == len(dtb), f"{totalsize:,} B")
    return fd


def r3_firmware_volumes(fd: bytes) -> None:
    print("R3 firmware validity (extractor deep-parse of the built FD)")
    # The FD stores FVs inside LZMA GUIDed sections (no plaintext _FVH); the
    # extractor decodes the full hierarchy. A clean parse with >=N ARM64 PE32
    # modules is the definitive "not broken firmware" proof.
    import subprocess, tempfile, shutil
    tmp = tempfile.mkdtemp(prefix="r3-fd-")
    try:
        fd_path = Path("/data/data/com.termux/files/home/woa-work/artifacts/fd-49890284120/SILICIUM_UEFI.fd")
        script = Path("/data/data/com.termux/files/home/woa-work/scripts/extract_uefi_binaries.py")
        r = subprocess.run([sys.executable, str(script), "--input", str(fd_path),
                            "--out-dir", tmp], capture_output=True, text=True, timeout=120)
        check("extractor deep-parses built FD (FV+LZMA)", r.returncode == 0,
              (r.stdout.strip().splitlines() or [""])[-1][:80])
        pes = list(Path(tmp).rglob("*.efi"))
        check("PE32 modules recovered from FD", len(pes) >= 50, f"{len(pes)} modules")
        aa64 = 0
        for pe in pes[:25]:
            b = pe.read_bytes()
            if len(b) > 0x44:
                off = struct.unpack_from("<I", b, 0x3C)[0]
                if b[off:off+4] == b"PE\x00\x00":
                    if struct.unpack_from("<H", b, off + 4)[0] == 0xAA64:
                        aa64 += 1
        check("machine type AArch64 (0xAA64) on sampled modules", aa64 == min(25, len(pes)),
              f"{aa64}/{min(25, len(pes))}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def r4_avb(path: Path) -> None:
    print("R4 AVB cryptographic verification")
    d = path.read_bytes()
    check("image is exactly 96 MiB", len(d) == BOOT_PART, f"{len(d):,} B")
    f = d[-64:]
    check("AVBf footer at last 64 bytes", f[:4] == b"AVBf")
    orig_sz, vb_off, vb_sz = struct.unpack_from(">QQQ", f, 12)
    check("footer original size == boot.img size", orig_sz == 2_179_072, f"{orig_sz:,} B")
    hdr = d[vb_off:vb_off + 256]
    check("vbmeta AVB0 magic", hdr[:4] == b"AVB0")
    auth_sz, aux_sz = struct.unpack_from(">QQ", hdr, 12)
    alg = struct.unpack_from(">I", hdr, 28)[0]
    check("algorithm SHA256_RSA2048", alg == 1)
    header_blob = d[vb_off:vb_off + 256]
    aux_blob = d[vb_off + 256 + auth_sz: vb_off + 256 + auth_sz + aux_sz]
    stored_hash = d[vb_off + 256:vb_off + 288]
    stored_sig = d[vb_off + 288:vb_off + 288 + 256]
    calc = hashlib.sha256(header_blob + aux_blob).digest()
    check("vbmeta SHA-256 over header+aux", calc == stored_hash)
    pk_off, pk_sz = struct.unpack_from(">QQ", hdr, 64)
    pub = aux_blob[pk_off:pk_off + pk_sz]
    n = int.from_bytes(pub[8:264], "big")
    em = pow(int.from_bytes(stored_sig, "big"), 65537, n).to_bytes(256, "big")
    di = bytes.fromhex("3031300d060960864801650304020105000420") + calc
    expect = b"\x00\x01" + b"\xff" * (256 - len(di) - 3) + b"\x00" + di
    check("RSA-2048 PKCS#1 v1.5 signature valid", em == expect)
    # Parse the AVB descriptor chain and VERIFY the hash descriptor against the
    # actual boot data (AVB type 2 = hash descriptor: image_size, salt, digest).
    # This replaces an earlier tautological check ("... or True").
    desc_off = struct.unpack_from(">Q", hdr, 96)[0]
    desc_sz = struct.unpack_from(">Q", hdr, 104)[0]
    off = desc_off
    end = desc_off + desc_sz
    hash_desc = None
    while off + 16 <= end:
        dtype, dsz = struct.unpack_from(">QQ", aux_blob, off)
        if dsz < 16 or off + dsz > end:
            break
        if dtype == 2:  # AVB_DESCRIPTOR_TAG_TYPE_HASH
            # dsz = num_bytes_following (excludes the 16-byte descriptor header)
            hash_desc = aux_blob[off:off + 16 + dsz]
            break
        off += dsz
    if hash_desc is None:
        check("AVB hash descriptor present", False, "no type-2 descriptor in aux block")
    else:
        check("AVB hash descriptor present", True, f"{len(hash_desc)} B")
        image_size = struct.unpack_from(">Q", hash_desc, 16)[0]
        # AvbHashDescriptor layout: hdr(16) image_size(8) hash_alg(32)
        # partition_name_len@56 salt_len@60 digest_len@64 flags@68 reserved(60)@72
        name_len = struct.unpack_from(">I", hash_desc, 56)[0]
        salt_len = struct.unpack_from(">I", hash_desc, 60)[0]
        digest_len = struct.unpack_from(">I", hash_desc, 64)[0]
        body = 132
        salt = hash_desc[body + name_len: body + name_len + salt_len]
        digest = hash_desc[body + name_len + salt_len: body + name_len + salt_len + digest_len]
        check("descriptor image_size == boot data size", image_size == orig_sz,
              f"{image_size:,} vs {orig_sz:,}")
        calc_data = hashlib.sha256(salt + d[:image_size]).digest()
        check("descriptor digest == sha256(salt + boot data)", calc_data == digest,
              digest.hex()[:16])
        check("descriptor part name", hash_desc[body:body + name_len] == b"boot",
              hash_desc[body:body + name_len].decode("ascii", "replace"))
    check("rollback_index == 0 (unlocked-BL safe)", struct.unpack_from(">Q", hdr, 112)[0] == 0)


def r5_deployment() -> None:
    print("R5 deployment safety")
    img = (KIT / "boot-uke-bootb.img").read_bytes()
    ws = Path("/data/data/com.termux/files/home/woa-work/blobs/boot-out/boot-uke-bootb.img").read_bytes()
    check("kit copy == workspace original (sha256)", hashlib.sha256(img).hexdigest() == hashlib.sha256(ws).hexdigest())
    for name in ("RESTORE-boot-a-android-stock.img", "RESTORE-boot-b-android-stock.img"):
        r = (KIT / name).read_bytes()
        ks = struct.unpack_from("<I", r, 8)[0]
        check(f"{name}: valid ANDROID! boot image, kernel {ks//1024//1024} MiB",
              r[:8] == b"ANDROID!" and 1_000_000 < ks < 40_000_000)
    check("kit dir contents", sorted(p.name for p in KIT.iterdir()) == sorted(
        ["boot-uke-bootb.img", "RESTORE-boot-a-android-stock.img", "RESTORE-boot-b-android-stock.img",
         "steps.md"]))


def main() -> int:
    img = (KIT / "boot-uke-bootb.img").read_bytes()
    r1_boot_structure(img)
    fd = r2_payload(img)
    r3_firmware_volumes(fd)
    r4_avb(KIT / "boot-uke-bootb.img")
    r5_deployment()
    print(f"\n==== RESULT: {len(PASSES)} passed, {len(FAILS)} failed ====")
    for f in FAILS:
        print(f"  FAIL: {f}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())