# ipados/ -- XNU / iPadOS evidence archive

Curated from `work-unixnu/UniXNU-uke` (repo `https://github.com/Dev-Sak/UniXNU-uke.git`,
HEAD at handoff: see `PIN.txt`) -- the separate iPadOS/XNU-on-uke effort. Kept here
so the panic/boot evidence survives the tablet wipe.

| File | What it is |
|---|---|
| `A5E3-TICKET-PANIC-20261111.md` | panic ticket (A5E3 = SoC/CPU error code) |
| `CPU-GPU-POOL-PANIC-20261111.md` | CPU/GPU pool exhaustion panic |
| `CPU-STALL-ROOT-PANIC-20261114.md` | root-caused CPU stall panic |
| `CPU-STALL-SHENG-AUDIT-20261114.md` | audit of the stall against the sheng layout |
| `CPU-TIMEOUT-TRACE-20261114.md`, `CPU-TRACE-READBACK-20261115.md` | CPU timeout traces |
| `CED0-TWO-BOOT-20261111.md` | two-boot experiment notes |
| `CURRENT-DEVICE-STATUS-20261115.md` | device state at that point |
| `IPADOS27-BASELINE.md`, `IPADOS27-SLEEP-SWAP-20261122.md`, `IPADOS27-UPSTREAM-BATCH-20261111.md` | iPadOS 27 baseline / sleep-swap / upstream batch |
| `GPU-IOS27.md`, `GPU-IPADOS-PARITY.md` | GPU status vs iPadOS |
| `MACOS-BUILD.md` | macOS build notes |
| `README.md`, `STATUS.md` | repo readme + status at capture time |
| `PIN.txt` | repo URL, branch, HEAD commit |
| `unixnu_nsr.txt` | repo file listing (from `woa-work/tmp/unixnu_nsr.txt`) |

This is evidence only -- no binaries, no firmware. The full XNU repo is public at
the URL in `PIN.txt`.
