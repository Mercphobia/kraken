---
name: aviation-maritime
description: AIS/ADS-B spoof, ACARS, GPS hijack, VHF airband
---

# Aviation and maritime

## Listen

- Airband VHF (118-137 MHz AM): `rtl_fm -M am -f <freq> -s 24000 -r 48k
  - | ffplay -f s16le -ar 48000 -`. Frequencies: tower/ground/approach
  from the airport's AIP.
- ADS-B 1090 MHz: `dump1090 --net` then `curl localhost:8080/data/
  aircraft.json` -- ICAO, callsign, altitude, lat/lon.
- AIS: `rtl_ais -n` gives NMEA; `pynmea2`/`libais` to parse the vessel
  MMSI, name, position, speed.
- ACARS: 131.525/131.725 MHz AM, ACARS demodulators (`acarsdec`) ->
  text messages, positions.

## Spoof / inject

- ADS-B: build a frame for a chosen ICAO: `pymodes.adsb.position`
  encodes CPR; parity must be valid. Transmit at 1090 MHz (HackRF or
  BladeRF) with the right preamble -- receivers do not authenticate.
- AIS: craft `!AIVDM,1,1,,A,<payload>,<fill>*<crc>`; encode the 6-bit
  payload (`libais`), modulate GMSK 9600 baud at 161.975 MHz.
- GPS: `gps-sdr-sim` with a route file; grab an ephemeris first
  (`-e brdc`). A stronger signal pulls the receiver to the fake track.

## Output

Decoded traffic (callsign/MMSI/position), the injected frame, and how
the receiver displayed it.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
