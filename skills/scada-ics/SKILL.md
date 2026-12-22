---
name: scada-ics
description: Modbus/DNP3 read-write, PLC ladder, HMI default creds
---

# SCADA / ICS

## Find the devices

- `nmap -p 502,102,44818,20000,47808 --open -sV <range>` (Modbus 502,
  S7 102, EtherNet/IP 44818, DNP3 20000, BACnet 47808).
- `plcscan`, `mbpoll` for discovery; HMI web pages often on 80/443 with
  default creds (admin/admin, moxa, siemens).

## Modbus (no auth by design)

- Read: `mbpoll -a 1 -m tcp -r 0 -c 10 <ip>` (coils/discrete inputs with
  `-t 0`/`-t 1`, registers with `-t 4` holding / `-t 3` input).
- Write a single coil: `mbpoll -a 1 -m tcp -r <addr> -t 0 <ip> 1`;
  holding register `-t 4 -r <addr> <value>`.
- Map first: read every block (0-9999), diff over time, label the
  addresses that move -> they are sensors/setpoints.
- A write that changes the physical process is the proof -- small values,
  reversible, log every change.

## S7 / DNP3 / EtherNet/IP

- S7: `s7scan`, `snap7` client for read/write DB blocks; PLC stop/start
  via the same `plc.stop()` call.
- DNP3: `dotnet` or python-dnp3 lib; unsolicited responses leak points.
- EtherNet/IP: `cpppo` or `nmap NSE` to list tags; CIP write on tag value.

## HMI / engineering workstation

- Default creds -> browse tags, download project (`.prj`), or connect to
  the programming port and push a modified ladder.

## Output

Device list, protocol, the point you changed, and the observed effect.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`, `list`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
