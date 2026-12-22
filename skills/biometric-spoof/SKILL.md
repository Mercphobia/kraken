---
name: biometric-spoof
description: Fingerprint, face, iris, voice spoofing & bypass
---

# Biometric bypass

## Fingerprint

- Capacitive: lift the print (powder + tape / conductive graphite),
  or a photo-etched PCB / conductive silicone mould from a 3D-printed
  positive of the latent.
- Optical: a high-res print on transparency or a silicone cast works
  when the reader has no liveness check.
- Ultrasonic: same mould but needs thicker silicone matching the
  ridge depth; capture the print from the reader's scan.

## Face

- Photo/video replay on a phone camera: a fullscreen photo (with the
  right lighting) passes many 2D checks.
- 3D mask: 3D-print a face from a few photos (or a depth scan), add
  printed eyes and a cut-out for the eyes to trigger IR depth.
- Bypass checks: if liveness asks a blink or turn, play a video where
  the person does it; in a controlled test, inject a virtual camera
  driver and feed a synthetic stream.

## Iris

- Print a high-res iris image and place it behind a contact lens /
  on a screen for the camera; iris templates are not revocable, so a
  leaked template is replayable on some readers.

## Voice

- Clone: a few seconds of clear speech -> TTS model (XTTS/Coqui,
  ElevenLabs), then play at the right volume/device (phone close to
  the IVR mic).
- Replay: record the target saying "yes"/a passphrase; a replay through
  the phone speaker beats most IVR voiceprint checks (they check content
  not liveness).
- Antispoof defeat: background noise and a phone codec shift the
  spectrum; test with both.

## Output

The artifact (print/mask/TTS), the check it defeated, and the
replay/proof.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
