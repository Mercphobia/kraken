---
name: hardware-rfid
description: RFID/NFC clone, Proxmark3, lock picking, badge copy
---

# Hardware and physical access

## RFID / NFC

- Identify the card: `hf 14a info` (MIFARE Classic UID + SAK),
  `lf search` (125 kHz HID/EM4100). Proxmark3 commands: `hf search`,
  `lf search`, `hf mf autopwn` (default keys dictionary).
- Clone: `hf mf dump` then `hf mf restore` onto a magic card; for LF
  `lf em 410x clone --id <hex>`.
- Mifare Classic with unknown keys: `hf mf chk --1k` with the standard
  key list; hardnested if some keys exist (`hf mf hardnested`).
- MIFARE DESFire / iClass: check for downgrade config (`hf iclass
  info`) and use known default keys; otherwise dump is not trivial.
- NFC relay: two phones with a relay app (e.g. NFCGate) to bridge a
  badge tap to a reader without copying the card.

## Lock picking

- Tension wrench + rake (BOK) first: rake the pins, light tension.
- Single pin picking (SPP): feel binding order, set each pin to the
  shear line; apply light tension, listen for the click.
- Wafer locks: a jiggle key or a wafer rake.
- Shimming: kaba/brinks wafer padlocks -- slide a shim past the latch.

## Door bypass

- Electrical strike: short `+`/`-` at the push-to-exit button or use a
  voltage bump on the strike (12 VDC).
- Crash bars: a wire or a mica sheet between the door and frame.

## Output

Card type, keys/clone result, or the bypass that opened the lock.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `list`, `search`.
- Done means the Output section above is filled from real command output, not
  summarised.
