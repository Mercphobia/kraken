---
name: airgap-ops
description: Air-gap: ultrasonic, HDD click, LED, BadUSB, van Eck
---

# Air-gap movement

## In (get code in)

- BadUSB / Rubber Ducky: HID device that types a shortcut or runs a
  stager; the host trusts keyboards.
- USB with an autorun trick (Windows: `setup.exe` in a folder named with
  a volume label; or a LNK with an icon path that runs).
- Supply chain: firmware in a peripheral, a compromised update file.

## Out (data out)

- Acoustic: modulate data in inaudible 18-22 kHz tones (speaker on the
  infected host); a phone or microphone on the other side decodes. Needs
  a speaker and a mic within range.
- HDD click: `hddtemp`-style control of actuator noise carries bits at
  1-2 bps with `AtaPassThru` or write patterns.
- Power LED / keyboard LED: read by a camera (LEDblink / a webcam on the
  other side), 1-5 bps.
- Thermal: CPU load pattern read by a thermal camera or a temp probe.
- RF: unintended EMI from USB/HDMI cables read with an SDR (van Eck);
  needs a near-field probe and a clean receiver.

## Practical order

1. Get the receiver within range first (phone, SDR, mic, camera).
2. Pick the channel that fits: speaker+mic (ultrasonic) is the easiest;
   LED+phone camera is the second.
3. Modulate (e.g. FSK with a preamble), send a small file, verify CRC.
4. In: HID keyboard or the same channel through an implanted device.

## Output

Channel, bitrate, the received bytes, and the setup that stood up.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
