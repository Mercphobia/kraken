---
name: systemd-service
description: Write, enable, and debug a systemd unit
---

# systemd unit

## Unit file

```
[Unit]
Description=my app
After=network-online.target
Wants=network-online.target

[Service]
User=app
WorkingDirectory=/srv/app
ExecStart=/srv/app/venv/bin/python app.py
Restart=on-failure
RestartSec=3
EnvironmentFile=/srv/app/.env
NoNewPrivileges=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
```

## Commands

- Install: copy to `/etc/systemd/system/my.service`, then
  `systemctl daemon-reload` and `systemctl enable --now my`.
- Check: `systemctl status my`, `journalctl -u my -n 100 --no-pager`,
  `systemd-analyze verify /etc/systemd/system/my.service`.
- While debugging the command line use `ExecStart=/bin/sh -c 'exec ...'`
  so quoting is visible; simplify once it works.

## Debug

- `EnvironmentFile` does not run shell syntax; quote values only when
  they contain spaces.
- `systemctl show my -p ExecMainPID`, then `strace -p <pid>` when it dies
  before writing a log line.

## Output

Unit installed, enabled, running, with the log line that proves it.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
