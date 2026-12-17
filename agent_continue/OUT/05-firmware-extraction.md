# 05 — Firmware extraction: Xiaomi Pad 7 (uke) UEFI binaries

**Status: DONE — 114/116 refs extracted (2 refs are absent from the firmware, see §4).**
Script: `scripts/extract_uefi_binaries.py` (stdlib-only, deterministic, exit 2 on unknown format).
Tree: `out/extract/Binaries_uke/` — 62 driver dirs (`.inf`+`.efi`[+`.depex`]) + 52 `RawFiles/`.

## 1. Container format (solved)

`uefi_a.img` is **not** an LZMA-alone blob. The earlier "0x5D candidates" were false
positives: ARM64 branch encodings inside code (`5d 13 00 94` = BL, `5d 00 00 14` = B),
which is why every FORMAT_ALONE attempt failed. Actual structure:

```
ELF64 (entry 0xa7000000)
└─ PT_LOAD: file 0x1000..0x2ae000, vaddr 0xa7000000, 0x2ad000 bytes
   └─ Firmware Volume @ seg+0   ← whole segment is one FV
      Signature "_FVH" @ +40, rev 2, HeaderLength 0x48, hdr checksum valid
      FileSystemGuid 8C8CE578-8A3D-4F1C-9935-896185C32DD3 (FFS3, in-memory LE bytes
      78 e5 8c 8c 3d 8a 1c 4f 99 35 89 61 85 c3 2d d3 @ seg+0x10)
      FvLength 0x2AD000 == segment size
      (first 4 bytes of the FV "ZeroVector" hold the SEC entry branch: da 39 00 14
       = B 0xE768 — normal for Qualcomm images)
      5 FFS files:
        0x48     pad
        0xfe8    SEC core: RAW(0xf34) + TE image(0x4e0cc, machine 0xAA64, entry 0xd768)
        0x50000  "uefiplat.cfg" (UI-named RAW, 0xf25)
        0x50f60  FV image: GUIDed section, GUID 1D301FE9-BE79-4353-91C2-D23BC959AE0C
        0x192948 FV image: same GUID, size 0x1198e4
```

The GUID `1D301FE9-BE79-4353-91C2-D23BC959AE0C` is the **GZIP GUID-defined section
extraction GUID** (see LongSoft/UEFITool `common/ffs.h`:
`EFI_GUIDED_SECTION_GZIP`), attrs = PROCESSING_REQUIRED, DataOffset = 0x18.

Evidence (payload starts, file offsets = seg+0x1000):
- `@0x51f90: 1f 8b 08 00 00 00 00 00 00 03 ec bd 79 78 54 45` — plain gzip stream
- `@0x193978: 1f 8b 08 00 ...` — same
- Exactly 2 gzip magic hits in the whole 5 MB file; no LZMA GUID sections
  (`EE4E5898…` appears once, inside the SEC/TE image — it is the SEC's supported
  decompression-GUID list, not a compressed section).

Both streams decompress with stdlib `gzip`:
- FV#1: 3 895 304 B → RAW pad + FV_IMAGE (FFS3, 0x3b7000): **59 files** — DxeCore,
  runtime/core drivers, 52 QC drivers.
- FV#2: 3 252 232 B → FV_IMAGE (FFS3, 0x31a000): **101 files** — QC drivers +
  UI-named FREEFORM RAW files (panel XMLs, cfgs).

Totals: 165 FFS files, 157 UI-named, **98 PE32 images (100 % machine 0xAA64)**,
75 DXE_DEPEX sections, 59 RAW payloads.

Secondary target `xbl_a.img` (ELF32): only two tiny PT_LOADs (0x1000 + 0x28c B),
no `_FVH`, no gzip GUID, no `Xhci` strings — nothing extractable there.

## 2. What was extracted

`out/extract/Binaries_uke/` (5.5 MB, 231 files):
- `QcomPkg/Drivers/<Dir>/<Base>.inf` — wrapper, `[Binaries.AARCH64]` with
  `PE32|<Base>.efi` + `DXE_DEPEX|<Base>.depex` (when the FFS file has one).
  `FILE_GUID` = the original FFS file GUID (traceable back to the FV).
- 62 × `.efi` (raw PE32+ section payload, ARM64), 55 × `.depex` (raw section bytes).
- `RawFiles/*` — 52 files (panel XMLs, PanelSimConfig.csv, QcomChargerCfg.cfg,
  SecParti.cfg, uefipil.cfg). Spot check: `Panel_truly_1080p_cmd.xml` begins
  `<?xml version="1.0"...?><PanelName>NT35695b</...` ✓.
- Also present in firmware but not required by refs: `uefiplat.cfg` (outer FV).

UI-name → ref-basename aliases applied (BASE_NAME ≠ inf filename in QC builds):
`ChipInfoDxe→ChipInfo, DALSYSDxe→DALSys, FvUtilsEnhancedDxe→FvDxe,
GpiDxe exact, HALIOMMUDxe→HALIOMMU, HSUartDxe→HSUART, HWIODxe→HWIODxeDriver,
I2CDxe→I2C, ParserEnhancedDxe→ParserDxe, PlatformInfoDxe→PlatformInfoDxeDriver,
PmicDxeLa→PmicDxe, SPIDxe→SPI, SPMIDxe→SPMI, TLMMDxe→DALTLMM, GLinkDxe→GlinkDxe`.

Usage: `python3 scripts/extract_uefi_binaries.py --input blobs/fw/uefi_a.img \
  --out-dir out/extract/Binaries_uke --refs tmp/needed_all.txt`
(without `--refs` it extracts every UI-named file into the same layout).
Determinism verified: two runs produce byte-identical trees.

## 3. Coverage

**114 / 116 refs written.** All 52 RawFiles ✓, 62/64 drivers ✓.

## 4. Missing: XhciDxe, XhciPciEmulationDxe (absent from firmware — not a format issue)

- Full enumeration of all 165 FFS files / 157 UI names contains **no** Xhci* module;
  the byte-string `Xhci` occurs **0 times** in both decompressed FVs (7 MB scanned).
- Only 4 files lack UI names: 2× FFS pad, 2× NV-var store template — no hidden drivers.
- No other compressed containers exist: 1 `_FVH` per decompressed FV, only 2 gzip
  streams in the whole image, SEC/TE image has no inner compressed FV.
- xbl_a.img carries nothing relevant (see §1).
- Sibling device **muyu** (same SM8635 SoC, Renegade Device-Binaries) also has **no**
  `XhciDxe`/`XhciPciEmulationDxe` in its Binaries tree — consistent with these two
  not being built for this platform generation.

Recommendation: drop/annotate those 2 refs for uke in `needed_all.txt` (or source the
expectation from a device that actually ships XHCI-over-PCIe). They cannot be satisfied
from this firmware dump.

## 5. Confidence & next steps

- Container parse: **high** (valid FV header checksum, 165/165 FFS files walked,
  98/98 PE images valid MZ/PE with machine 0xAA64, 0 parse anomalies).
- Raw-file content: **high** (UTF-8 XML/cfg text decodes cleanly).
- `FvUtilsEnhancedDxe ← FvDxe` alias: **medium** — names differ across QC releases;
  depex/PE sizes are sane; if the Mu build complains, compare FILE_GUID against muyu's
  `FvUtilsEnhancedDxe.efi`.
- Wrapper `.inf` ENTRY_POINT is a placeholder (`<Base>Entry`); binary modules don't
  link, so this only matters cosmetically.
- Next steps: feed tree into the Mu-Silicium-uke build; add `*.patched.efi` handling
  for TzDxeLA/PmicDxeLa when patching lands; keep `tmp/fv/f4.bin`, `tmp/fv/f5.bin`
  (decompressed FVs) for follow-up analysis.
