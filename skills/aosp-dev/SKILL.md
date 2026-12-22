---
name: aosp-dev
description: AOSP: repo sync, soong, lunch, build, flash, fastboot
---

# AOSP development

## Get the source

```
repo init -u https://android.googlesource.com/platform/manifest -b android-15.0.0_r1
repo sync -c -j$(nproc) --force-sync
```

- Branch names: `android-14.0.0_r*`, `android-15.0.0_r*`; mirrors
  (`--mirror`) for repeated builds; `repo forall -c` for a command
  across projects.
- Disk: 250-400 GB; ccache: `export USE_CCACHE=1 CCACHE_DIR=~/.ccache`,
  `ccache -M 100G`.

## Build

```
source build/envsetup.sh
lunch aosp_arm64-userdebug        # or aosp_cf_x86_64_phone for Cuttlefish
m -j$(nproc)                      # full build
m nothing                         # parse check
mm / mma / mmma <dir>             # module builds
```

- Soong: `Android.bp` (`cc_binary`, `cc_library_shared`, `android_app`,
  `prebuilt_etc`, `apex`); `Android.mk` is legacy. `m help`, `m
  out/.../Android.bp` to see what a module produces.
- Fast iteration: `m installclean && m systemimage`; `-j` = nproc+2 with
  enough RAM; errors are in `out/error.log`.
- Emulator: `emulator -avd <name> -no-snapshot`; Cuttlefish:
  `launch_cvd --daemon`, `adb connect localhost:6520`.

## Flash and test

- `adb reboot bootloader`; `fastboot devices`; `fastboot flashall -w`
  (userspace), `fastboot flash boot out/target/product/<dev>/boot.img`.
- `atest <TestName>` / `atest <dir>` for a single test; `cts-tradefed`
  for the compatibility suite; `adb shell dumpsys` for service state.
- GSI: `fastboot flash system system.img` after wiping.

## Reading the code

- `cs.android.com` mirrors the tree; locally use `git grep <symbol>`
  inside `frameworks/base` and `repo start <branch> <proj>` before
  editing; `git diff --stat`, `repo upload .` for Gerrit.

## Output

An image built, booted on device/emulator, with the changed behavior
shown in logcat.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
