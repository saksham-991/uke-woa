# 03 - Council verification rubric: accepting a `boot.img`

Status: proposal for the uke council
Scope: independent acceptance of a candidate Android boot image (`boot.img`) for
the Xiaomi Pad 7 (`uke`, Qualcomm SM7675, Adreno 732) before it is flashed to
`boot_a`.
Verifier tool: `scripts/verify_bootimg.py` (this repo), report via `--json`.
Related: `02-bootimg-assembly.md` (image shape), `04-ci-architecture.md` (where
the candidate comes from).

Device facts this rubric relies on (from `02-bootimg-assembly.md`):

| Fact | uke value |
|---|---|
| Boot header | v4, 4096-byte pages |
| Kernel payload | `gzip(BootShim.bin || SILICIUM_UEFI.fd) || uke.dtb` |
| Ramdisk | 5-byte placeholder `dummy` (intentional) |
| DTB delivery | appended raw to the kernel payload (not a `dtb` section) |
| UEFI FD | base `0xD6500000`, size `0x300000` (3 MiB) |
| Target partition | `boot_a`, 96 MiB = `100663296` bytes |
| Typical image size | ~1.6-1.7 MiB |

---

## 1. Council setup and independence

- **N verifier agents**, N odd: 5 by default, allowed 3, 5 or 7.
- Every agent receives the *same* inputs and nothing else:
  1. the candidate `boot.img` (byte-for-byte),
  2. the build manifest: image SHA-256 (if recorded), git commit, KMI,
     variant, and the build config (which artifact delivers the DTB),
  3. the partition table / size of `boot_a`,
  4. this rubric and `scripts/verify_bootimg.py`.
- Agents run in **separate processes or hosts** and must not see each other's
  intermediate output, scores or notes before submitting their own report.
- Each agent first runs the harness self-check on its own copy:
  `python3 scripts/verify_bootimg.py --selftest`
  A failing self-check invalidates that agent's run (harness problem, not a
  candidate verdict).
- Each agent records: agent id, host, tool version, image SHA-256, timestamp.

## 2. Criteria

Six criteria. Each agent votes **PASS**, **FAIL** or **N/A** per criterion and
must attach machine-readable evidence (the relevant `verify_bootimg.py --json`
fields). `WARN` from the tool counts as FAIL for the criterion it touches;
`INFO` is not scored.

Default command per agent (adjust the hash to the manifest):

```bash
python3 scripts/verify_bootimg.py boot.img --json \
    --max-size 96M \
    --expect-sha256 "$(jq -r .sha256 manifest.json)"
```

### C1 - Hash match (gate, weight 25, can be N/A)
- **PASS** iff the candidate SHA-256 equals the SHA-256 recorded in the build
  manifest (`checks[name=sha256]` is PASS and `sha256` equals the manifest).
- **N/A** iff the manifest records no hash. Then this criterion is excluded
  from the vote for this candidate (not silently passed).
- **FAIL** on any mismatch. A candidate whose bytes differ from the manifest is
  a different artifact; this is never a "minor" failure.

### C2 - Header sanity (gate, weight 15)
- **PASS** iff all of: magic `ANDROID!`; header version 4; page size 4096;
  `header_size >= 1584` and `<= 4096`; `kernel_size > 0`;
  `ramdisk_size > 0` (the 5-byte `dummy` ramdisk is expected); OS version
  decodes from a sane value; cmdline is printable; `image_size` matches the
  header exactly (no truncation, no trailing bytes); padding is all zero
  (`checks` for `magic`, `header_version`, `page_size`, `kernel_size`,
  `ramdisk_size`, `os_version`, `cmdline`, `image_size`, `padding`).
- **FAIL** if any of the above fails. A tool `WARN` on page size, reserved
  bytes or cmdline is a FAIL here.

### C3 - DTB presence (gate for uke, weight 10)
- uke delivers the DTB appended to the kernel, so the evidence is
  `payload_scan.kernel.fdt`.
- **PASS** iff an FDT is found with magic `0xd00dfeed`, a plausible
  `totalsize` (`>= 1 KiB`, `<= kernel_size - offset`) and
  `offset + totalsize == kernel_size` (the DTB is the last thing in the kernel
  payload, as produced by `build_uefi.py`).
- **FAIL** if no FDT is found, or the FDT does not end at the end of the kernel
  payload (extra trailing bytes).
- **N/A** only if the build config for this candidate explicitly says the DTB
  is delivered by `vendor_boot`/`dtbo` *and* that artifact is verified in the
  same council run. Not the case for the default uke build.

### C4 - UEFI FD payload presence (gate, weight 20)
- WoA cannot boot without the UEFI firmware volume in the kernel payload.
- **PASS** iff `payload_scan.kernel.efi_fv_uncompressed` (or `efi_fv` for an
  uncompressed payload) contains at least one EFI firmware volume with
  `_FVH` at offset `0x28` of the volume and `FvLength >= 1 MiB` (the uke FD is
  3 MiB).
- **FAIL** if no firmware volume is found, or only volumes smaller than 1 MiB.
- Note: the uke kernel starts with `BootShim.bin`, so the volume offset inside
  the decompressed payload is > 0; that is expected.

### C5 - 4x repack determinism (gate, weight 20)
- **PASS** iff `determinism.ok` is true with `iterations == 4`: every
  unpack -> repack is byte-identical to the previous repack and to the
  original image.
- **FAIL** on the first difference. The report includes the byte offset and
  the expected/actual hex context; that evidence goes into the agent report.
- This catches non-zero padding, wrong size fields, misaligned payloads and
  nondeterministic packing tools.

### C6 - Size vs partition limit (gate, weight 10)
- **PASS** iff the image size is `<=` the `boot_a` partition size
  (`100663296` bytes = 96 MiB) and `<=` the `--max-size` given to the tool
  (`checks[name=max_size]`).
- **FAIL** if larger. A size above 90 MiB (90%) is still a PASS but must be
  flagged as low headroom in the agent notes.

### Weight summary

| Criterion | Gate | Weight | N/A allowed |
|---|---|---|---|
| C1 hash match | yes | 25 | yes (no manifest hash) |
| C2 header sanity | yes | 15 | no |
| C3 dtb presence | yes (uke) | 10 | only with vendor_boot config |
| C4 UEFI FD presence | yes | 20 | no |
| C5 4x repack determinism | yes | 20 | no |
| C6 size vs partition | yes | 10 | no |

Agent score (reported, not used for the decision): sum of the weights of the
criteria voted PASS, renormalised over the non-N/A weights to 0-100.

## 3. Per-agent verdict

Each agent ends with exactly one of:

- **CLEAN** - every applicable criterion is PASS.
- **SUSPECT** - no criterion is FAIL, but at least one is N/A on a required
  gate or there is a low-headroom note; the council must resolve it.
- **REJECT** - at least one criterion is FAIL.

A lone FAIL is never silently dropped: the agent re-runs the failing check once
on a fresh copy of the image. If it reproduces, the failure is marked
`reproduced: true` in the report.

## 4. Majority vote

For each criterion `c`:

```
votes   = [agent.c for agent in agents if agent.c != N/A]
m       = len(votes)
majority = floor(m / 2) + 1
PASS     if count(PASS) >= majority
FAIL     otherwise            # includes ties (fail-closed)
N/A      if m == 0
```

A tie can only happen with an even number of non-N/A votes (for example N=5
with one N/A and a 2-2 split); it resolves to FAIL, never to PASS.

The candidate is then classified:

```
if C1 is applicable and outcome(C1) != PASS:            REJECT
elif any required gate has outcome == FAIL:             REJECT
elif any required gate has outcome == N/A:              SUSPECT  (no evidence)
elif clean_votes < floor(N/2) + 1:                      SUSPECT
elif any agent has a reproduced gate FAIL:              SUSPECT
else:                                                  CLEAN
```

`clean_votes` is the number of agents whose overall verdict is CLEAN.

Meaning:

- **CLEAN** - a majority of agents independently verified every gate, and a
  majority voted CLEAN. This is the only state that authorises flashing.
- **SUSPECT** - no majority failure, but disagreement or missing evidence.
  The council lead must resolve it: re-run with fresh agents on the same
  candidate, or reject.
- **REJECT** - at least one gate failed by majority (or the hash mismatched by
  majority). The candidate must not be flashed.

Notes:

- **Dissent protocol.** A single agent's FAIL does not override the majority,
  but if it reproduces it downgrades CLEAN to SUSPECT. Acceptance requires
  positive agreement, not merely the absence of majority failure.
- **Hash special case.** If C1 is applicable and fails by majority, the result
  is REJECT even if every other gate passes: the council is then verifying a
  different artifact than the one that was built.
- **All N/A is not a pass.** N/A on a required gate is SUSPECT, never CLEAN.

## 5. Worked examples (N=5)

1. Manifest hash present, all five agents PASS all six criteria and vote CLEAN
   -> every criterion PASS -> **CLEAN**.
2. No manifest hash (C1 N/A). Four agents PASS C2, one agent FAILs C2 and the
   failure reproduces -> C2 PASS by majority (4/5) but a reproduced dissent
   exists -> **SUSPECT**.
3. C5 determinism: three agents FAIL, two PASS -> outcome FAIL -> **REJECT**.
4. C6 size: four agents FAIL (image 100 MiB), one PASS -> outcome FAIL ->
   **REJECT**.
5. N=3, C3 dtb: two PASS, one FAIL, the failing agent cannot reproduce after
   re-run -> C3 PASS, two CLEAN votes -> **CLEAN** (dissent recorded).

## 6. Report format

Per agent (`out/verification/<agent-id>.json`, `out/` is not committed):

```json
{
  "agent": "verifier-1",
  "host": "termux-tablet",
  "tool": "verify_bootimg.py 1.0.0",
  "candidate": "Mu-uke.img",
  "image_sha256": "4355...",
  "manifest_sha256": "4355...",
  "criteria": {
    "hash_match":          {"verdict": "PASS", "evidence": "sha256 == manifest"},
    "header_sanity":       {"verdict": "PASS", "evidence": "v4, page 4096, image_size 1708032"},
    "dtb_presence":        {"verdict": "PASS", "evidence": "kernel FDT offset 12345, totalsize 98765, ends at kernel_size"},
    "uefi_fd_presence":    {"verdict": "PASS", "evidence": "kernel[gunzip] FV at 2048, FvLength 3145728"},
    "repack_determinism":  {"verdict": "PASS", "evidence": "4/4 identical"},
    "size_vs_partition":   {"verdict": "PASS", "evidence": "1708032 <= 100663296"}
  },
  "score": 100,
  "overall": "CLEAN",
  "reproduced_failures": []
}
```

Council summary (`out/verification/council.json`):

```json
{
  "n": 5,
  "criteria": {"hash_match": "PASS", "header_sanity": "PASS", "dtb_presence": "PASS",
               "uefi_fd_presence": "PASS", "repack_determinism": "PASS", "size_vs_partition": "PASS"},
  "clean_votes": 5,
  "result": "CLEAN"
}
```
