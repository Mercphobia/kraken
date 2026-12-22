---
name: iot-firmware
description: Firmware dump, UART/JTAG, binwalk, MQTT attacks
---

# IoT firmware

## Get the image

- Vendor download or OTA URL (`http://fw.vendor/...bin`); or dump the
  SPI flash with `flashrom -p ch341a_spi -r dump.bin` after clipping.
- Analyze: `binwalk -Me dump.bin` -> extracted squashfs/ubifs rootfs;
  `grep -riE "password|admin|telnet" _extracted/`, read
  `/etc/init.d/*` for startup behavior.
- Architecture: `file bin`; emulate with
  `firmware-mod-kit` or `qemu-mips-static chroot`.

## Hardware access

- UART: find TX/RX/GND pads (often marked or near the SoC), 115200 8N1
  via USB-UART adapter; `screen /dev/ttyUSB0 115200`.
- JTAG/SWD: identify with `jtagulator` or per-board pinout; OpenOCD
  `openocd -f interface/ftdi.cfg -f target/<cpu>.cfg` then `dump_image`.
- Bootloader: interrupt U-Boot (`U-Boot>`) -> `printenv` gives firmware
  addresses; `tftpboot` loads your kernel.

## Protocol attacks

- MQTT: `mosquitto_sub -h broker -t '#' -v` (anonymous often), look at
  `$SYS/`, spoof a device by publishing its topic; `mosquitto_ctrl`
  for management if creds found.
- BLE: `bluetoothctl scan on`, `gatttool -b <mac> --char-write-req` or
  `bettercap -eval "ble.recon on"`; dump GATT values.
- Zigbee: `zigbee2mqtt`/`nRF` sniffer; replay a captured pairing frame.

## Output

Firmware findings (creds, endpoints), debug channel, protocol log.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
