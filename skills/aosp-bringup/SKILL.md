---
name: aosp-bringup
description: Port AOSP to a device: device tree, HALS, SELinux
---

# AOSP bring-up for a new device

## Device tree layout

```
device/<vendor>/<codename>/
  AndroidProducts.mk        PRODUCT_MAKEFILES
  BoardConfig.mk            ARCH, board config, partition sizes, kernel
  device.mk                 PRODUCT_PACKAGES, PRODUCT_COPY_FILES
  <device>.mk               inherit (device.mk)
  vendorsetup / AndroidProducts  -> lunch <vendor>_<device>-userdebug
  proprietary-files.txt     blob list (extract-files.sh / extract_utils)
  sepolicy/                 vendor rules
  rootdir/                  init.<target>.rc, fstab
  Android.bp                soong modules (prebuilt kernel, etc.)
```

- Blobs: pull from a factory image or a donor ROM (`ln -s` an
  existing tree if it is close); `extract_utils` generates
  `Android.bp` + `.mk` + `proprietary-files.txt`; keep the blob list
  minimal (vintf fragments, HALs, firmware images).

## Kernel and boot image

- Kernel: `make O=out ARCH=arm64 CC=clang LLVM=1 <defconfig>`, then
  `make O=out ... boot.img` (GKI devices split
  boot/vendor_boot/init_boot/dtbo).
- Boot image: `mkbootimg`/`mkbootimg.py --header_version 4 --kernel
  Image --ramdisk ... --dtb`; AVB: `avbtool add_hash_footer`; vbmeta
  disable for bring-up: `fastboot --disable-verity --disable-verification
  flash vbmeta vbmeta.img`.
- Test: `fastboot boot boot.img` (no flash) is the fastest loop;
  vendor_boot has the ramdisk for vendor modules.

## HALs and VINTF

- AIDL HAL for new devices (`aidl_interface`, `hal_aidl`); HIDL for
  older. Manifest fragments land in `/vendor/etc/vintf/manifest.xml`.
- Verify: `adb shell lshal`, `adb shell dumpsys <service>`, `vintf
  check` in `out/`; a missing service is FATAL in logcat.

## First boot debugging

- `adb logcat -b all -v time | grep -E "FATAL|avc|init:"`; early boot
  before adbd: serial UART (115200) or `pstore` (`/sys/fs/pstore/`,
  `console-ramoops`) after a crash.
- SELinux: boot with `androidboot.selinux=permissive` on the cmdline
  to see what rules are missing; then `audit2allow` output into
  `sepolicy/`.
- Common blockers: fstab/mount (dm-verity on userdata), missing firmware
  in `/vendor/firmware`, mismatched vendor/odm VNDK version, wrong
  dtb, AVB mismatch -> red state, bootloader unlock required.

## Output

Booted to home screen with logcat clean of FATAL and avc denials
on the main path.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `shell`, `list`.
- Done means the Output section above is filled from real command output, not
  summarised.
