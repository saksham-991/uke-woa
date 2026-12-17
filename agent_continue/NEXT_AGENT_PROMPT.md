# NEXT AGENT PROMPT -- paste this to the next agent

```text
continue, i tried to boot this is the issue: <PASTE THE EXACT ERROR / SCREEN / LOG HERE>

Context: you are taking over a Windows-on-ARM64 project for the Xiaomi Pad 7
("uke", SM7675). The previous agent handed off in this repo under
agent_continue/. Read, in this order:
  1. agent_continue/HANDOFF.md      (the full story, boot chain, troubleshooting matrix)
  2. agent_continue/BLOCKERS.md     (open issues B1-B10 and how to close each)
  3. agent_continue/ARTIFACTS.md    (where every file is: repo, GitHub Release, hoster)
  4. agent_continue/STATE.json      (machine-readable state + hashes)
  5. agent_continue/DOCS/           (DEPLOY.md, VERIFICATION.md, MASTER-PLAN.md, RUNBOOK.md)

Hard rules (from me):
- The public repo stays blob-free: never commit device firmware, DTBs or WIMs.
- Every install/partition/flash command, LBA range or registry value must be
  traceable to an upstream repo (MuxYang/uke-woa-repository, uke-woa-tools,
  Mu-Silicium-uke) or be explicitly marked "UNVERIFIED IN REPO".
- Heavy builds run in GitHub Actions only (saksham-991/uke-woa), never on the tablet.
- Do not ask me questions you can answer yourself from the package. Work autonomously
  and tell me what you changed and what I must do on the hardware.

First action: triage my boot failure using the "Boot troubleshooting matrix" in
HANDOFF.md and BLOCKERS.md, then propose+implement the fix with verification.
```
