---
name: automotive-can
description: CAN bus injection, UDS, keyless RollJam, OBD-II
---

# Automotive security

## Getting on the bus

- OBD-II port: ELM327 (`can-utils`: `candump -L can0`), or a USB CAN
  adapter (`slcand -o -s6 /dev/ttyUSB0 can0`; `ip link set can0 up type
  can bitrate 500000`).
- Sniff: `candump can0` for a while, then `canplayer -I log` to replay.

## Find and send

- Identify frames that repeat when you press a button (door lock, etc.):
  `candump` around the action, compare before/after.
- Replay: `cansend can0 123#0011223344556677`; fuzz with a mask
  (`cansend` loops) and watch for a reaction (lights, lock, cluster).
- UDS (ISO 14229): `isotp` / `can-utils` `isotpsend`, `python-udsoncan`:
  `0x22` read data by id (VIN 0xF190, firmware 0xF189), `0x27`
  SecurityAccess -> brute/side-channel seed-key, `0x31` routines
  (erase/write), `0x34/0x36/0x37` upload (flashing).
- DoIP (Ethernet): port 13400, same UDS payloads; gateway -> ECU.

## Keyless (RollJam / relay)

- Relay: two transceivers (or a phone app) forward 315/433 MHz to the
  car's receiver; the car opens as if the key were there.
- RollJam: jam the key's first press, capture the code, then jam again,
  capture the next -- the first captured code is still valid, replay to
  the car.
- Fixed code (older cars): capture and replay the same frame.

## Output

Bus bitrate, the frame (or UDS exchange) that moved a function, and the
observed effect.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
