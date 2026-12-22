---
name: firmware-uefi
description: UEFI/SPI: flashrom, UEFITool, SecureBoot, bootkit
---

# UEFI and SPI firmware

## Dump and inspect

- SPI dump with a CH341A clip: `flashrom -p ch341a_spi -r dump.bin`;
  dump twice and compare; `-v` verifies.
- UEFITool / UEFITool-NE walks volumes: DXE drivers, `Setup` NVRAM,
  AMI sections. `binwalk` and `strings -n 8 dump.bin | grep -iE
  "password|setup|lock"`.

## Modify

- Replace a DXE driver with a patched build (same GUID and size, or fix
  the FV length); Boot Guard / verified boot refuses a modified image
  unless disabled by jumper or an unlocked `flashrom -p internal`.
- `UEFIPatch` applies known patches; `uefi-firmware-parser` for scripted
  extraction; `me_cleaner` for the ME region.

## Variables and SecureBoot

- NVRAM: `efivar -l` on Linux, `GetFirmwareEnvironmentVariable` on
  Windows; `SecureBoot`, `Setup`, `BootOrder`.
- Secure Boot off: `mokutil --disable-validation` (needs physical
  presence) or via a root shell; `sbctl status`, `KeyTool` in the UEFI
  shell, `fwupd` for dbx updates.
- Bypass: a bootloader signed by a trusted key (shim) can load your
  kernel when custom keys are allowed; `MokManager` enrolls with
  physical presence.

## Bootkit (lab)

- Patch a DXE driver that runs before ExitBootServices (e.g. the OS
  loader read) or abuse a signed driver with a vulnerable signature check
  (BlackLotus-style) -- the pre-boot environment is not protected.

## Output

SPI dump hash, the region changed, and proof (boot log / variable value).

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `shell`, `read`.
- Done means the Output section above is filled from real command output, not
  summarised.
