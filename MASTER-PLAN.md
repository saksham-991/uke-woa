# MASTER PLAN - Windows on ARM for uke (Xiaomi Pad 7)

Goal: fully bootable Windows 11 ARM64 images for `uke`, built ONLY on GitHub Actions
(`saksham-991/uke-woa`), verified 4-5x from the image side before the user flashes.

## Hard walls and the workaround for each

| Wall | Workaround |
|---|---|
| No Windows ARM64 ISO on hand | CI downloads the ARM64 Windows 11 Enterprise evaluation **VHD** from Microsoft Eval Center or builds media from **UUP dump** on a windows-latest runner. No ISO needed. |
| Drivers need MSVC + WDK | windows-latest runner; WDK/SDK installed in-job (winget/nuget), pinned versions. |
| Device firmware (WiFi/BT/binaries) must come from the user's own device | Workflow inputs (`workflow_dispatch`) taking an uploaded archive; never committed, never cached publicly. |
| Cannot prove on-device boot from here | Verification ladder below + QEMU TCG boot-path check + serial-trace signature matching. The final flash is the user's step (flashing the host tablet from inside the session would kill the session). |
| UEFI FD is built for real hardware addresses (FD base = `0xD6500000`, from `Resources/Configs/uke.toml` line 11 - NOT the UniXNU/iPadOS `0xa7100000`) | QEMU smoke test is best-effort: load FD at its base with `-device loader`, single-core TCG, capture serial; pass = reaches DXE/BDS or fails for a *known* missing-hardware reason, not a code exception. |
| Tablet must not do heavy work | Everything > few seconds runs in Actions; tablet only edits, pushes, reads logs. |

## Boot-failure symptom decoder (user's report)

`Mi logo -> black screen -> reboot -> fastboot` means ABL rejected or the payload died before display takeover:
1. boot header/img mismatch (pagesize 4096, header v4, dtb size) -> verified by repack determinism test;
2. kernel/payload exception before UART init -> serial trace absent -> QEMU check catches this class;
3. missing memory-map entry / FD loaded at wrong base -> compare FD base vs `boot_fdt` memory node;
4. fastboot fallback after crash -> check `last_uefi`/`bootlog` partition if present.

## Verification ladder (each level run 4x, then 5 independent verifier agents vote)

- L0 static: header magic, v4 fields, page size, sizes, SHA256, partition limit (96 MiB boot_a).
- L1 determinism: unpack -> repack 4 cycles, byte-identical each time.
- L2 payload: FD parse (FV/FFS walk), PE32+ AArch64 machine check for every DXE, DTBO/DTB magic,
  Windows WIM/VHD header check.
- L3 QEMU TCG single-core: FD smoke test (serial signature) and, once media exists,
  Windows media boot to WinPE under generic QEMU virt UEFI.
- L4 blind-spot checklist: ACPI tables present (DSDT/SSDT/MADT/GTDT/PCIe), UFS driver on the
  boot path, BCD entries, driver signing mode (testsigning), SecureBoot vars, AVB/verity
  disabled flags in vbmeta, slot A/B consistency.

`verity` note: for bring-up, vbmeta is flashed with verification disabled and dm-verity off;
that is standard for Renegade-class ports and will not be treated as a blocker.

## Orchestration

Waves of subagents, each with a disjoint scope, all confined to `~/woa-work/`.
Each wave's outputs are cross-reviewed by the next wave; decisions on real forks are
resolved by majority vote of the council. No stall: any blocked lane moves to its
workaround row above.

### Model policy (user mandate)

Labor subagents MUST run on the free non-Nvidia models:
- `opencode/subq-savant-1.4-free`
- `opencode/muse-ember-1.1-free#max`
Only the orchestrator (this session) stays on the main model for final judgment calls.
