# uke-woa

Windows on ARM for the **Xiaomi Pad 7** (`uke`, Qualcomm SM7675, Adreno 732).

> **Handoff (2026-12-17):** start at [`agent_continue/HANDOFF.md`](agent_continue/HANDOFF.md)
> (blockers: `BLOCKERS.md`, artifact map: `ARTIFACTS.md`, download links: `RELEASE_LINKS.md`).

This repository is dedicated to Windows only. All heavy compilation happens on
GitHub Actions runners -- never on the tablet itself.

## Upstreams
- Drivers: https://github.com/MuxYang/uke-woa-repository
- UEFI / ACPI: https://github.com/MuxYang/Mu-Silicium-uke
- Image builder: https://github.com/Allenwdk/SharkyWoA-uke

## Layout
- `briefs/` -- work orders for the build agents
- `scripts/` -- local (light) tooling: verification, packing checks
- `out/` -- generated reports (not committed)
- `repos/` -- upstream checkouts (not committed)
