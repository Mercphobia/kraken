---
name: satellite-ops
description: GNSS spoofing, AIS/ADS-B injection, VSAT, SDR capture
---

# Satellite and RF

## Receive (SDR)

- Setup: RTL-SDR / HackRF + `gqrx` (GUI) or `rtl_sdr -f <hz> -s 2.4e6
  out.iq` then `inspectrum`.
- GPS L1: `gnss-sdr` or `gps-sdr-sim` for spoofing; capture with the
  HackRF. Look at the navigation message for a sanity decode.
- Weather: `noaa-apt` / `wxtoimg` for NOAA 15/18/19 APT (137 MHz);
  Meteor M2 LRPT (137 MHz) with `satdump`.
- Iridium: `iridium-toolkit` (gr-iridium) bursts at 1626 MHz -> ring
  alerts, pagers, some voice.
- ADS-B (1090 MHz): `dump1090` / `readsb` -> JSON aircraft; on 978 MHz
  UAT for US.
- AIS (161.975/162.025 MHz): `rtl_ais` -> vessel positions.

## Transmit (needs license / lab)

- ADS-B injection: craft a Mode-S frame (pyModeS for encode, HackRF or
  a dedicated TX) with a chosen ICAO/position; the receiver accepts it
  as long as the CRC (parity) is correct. `pyModeS` has an encoder for
  CPR positions.
- AIS spoofing: build a `!AIVDM` NMEA sentence, modulate GMSK 9600 baud
  at 161.975 MHz (`gnuradio` flowgraph), a receiver without an
  authentication check will show the ghost vessel.
- GNSS spoofing: `gps-sdr-sim` with a static or dynamic location;
  capture a live almanac first (`gps-sdr-sim -e brdc.nav`); the target
  receiver locks onto the stronger signal.

## Output

Frequency, capture file, decoded artifact (frame / image / track) or
the injection proof.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
