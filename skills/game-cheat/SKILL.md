---
name: game-cheat
description: Game cheats: DMA, kernel AC bypass, aimbot, ESP, packet
---

# Game cheats

## Read memory (external, safest)

- Open the process: `OpenProcess(PROCESS_VM_READ)`, `ReadProcessMemory`
  for entity list pointers; walk the pointer chain from the module base
  + static offsets found with Cheat Engine (`ReClass` to map structs).
- Overlay ESP: a transparent window (`WS_EX_LAYERED | WS_EX_TRANSPARENT`)
  drawing boxes from `WorldToScreen` (view matrix + projection).
- Aimbot: compute the angle `atan2(dy, dx)` to the nearest bone from the
  local player's head, write to the view angles (`WriteProcessMemory`)

## DMA hardware (never touches the host CPU)

- PCIe screamer/LeetDMA + a second PC: `pcileech` reads physical memory
  via the card's BAR; the cheat VM builds the entity list from the
  memory dump each frame.
- No driver on the host -> no kernel signature to scan. Weak point:
  the PCIe device's config space / DMA speed pattern.

## Kernel anti-cheat

- User-mode: no handle to the game, no process injection, no module
  loaded -- external DMA satisfies this.
- If a driver is needed: vulnerable driver (BYOVD) to map your driver,
  or `kdmapper` to load an unsigned driver and unload it after init.
- Detect: handle stripping (`DuplicateHandle`), ETW/PsSetLoadImageNotify
  hooks, `ObRegisterCallbacks` on process handles.

## Packet manipulation

- Intercept with WinDivert (Windows) or a raw socket; rewrite packets
  that carry your position/actions.
- Replay a captured packet (fire, use item) at the right cadence.

## Output

Offsets used, proof of ESP/aimbot, and detection surface notes.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `write`, `list`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
