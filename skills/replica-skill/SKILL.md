---
name: replica-skill
description: Clone sites, APIs, disks, containers, whole systems
---

# Replica: clone a system, app, or dataset

## Website

- Static mirror: `wget --mirror --convert-links --page-requisites
  --no-parent https://site -P clone/`; or `httrack https://site -O
  clone/`.
- SPA: replay the app's XHR/JSON (see api-reverse) into a local mock; or
  save the HAR and serve fixtures with `msw`/`nock`.
- Auth flow: record cookies/headers from a real login (own account) and
  replay; `curl -c jar -b jar` or `storage_state` in Playwright.

## API

1. Capture with mitmproxy (`mitmdump -w flows.mitm`).
2. Extract endpoints + sample bodies, write an OpenAPI-ish table.
3. Stand up a mock: `prism mock api.yaml`, `json-server db.json`, or a
   small FastAPI that returns recorded fixtures keyed by path.
4. Compare the mock against the real: diff status/body per endpoint.

## System / disk

- Disk image: `dd if=/dev/sdX of=disk.img bs=4M status=progress` or
  `qemu-img convert -O qcow2 /dev/sdX disk.qcow2`; restore with
  `qemu-img convert` / `dd`.
- Filesystem copy that keeps everything: `rsync -aHAX --numeric-ids
  /src/ /dst/`; tar with xattrs `tar --xattrs --acls -cpf`.
- Whole VM: `qemu-img` snapshot or `virsh snapshot-create-as`;
  container: `docker commit` / `docker save -o img.tar`.
- Rebuild a host: capture `dpkg --get-selections` / `rpm -qa`, fstab,
  systemd units, cron, `/etc` tar, then replay on the clean OS.

## Data

- DB clone: `pg_dump -Fc` / `mysqldump --single-transaction`; schema
  first, then rows; verify with counts + checksums.
- Files: `rclone copy` with checksum (`--checksum`), record the
  manifest (path, size, sha256) so the copy can be verified.

## Output

The replica location, the manifest/checksum proof, and how to compare
it with the source (`diff -r`, `rsync -n -ci`).
