---
name: vps-bootstrap
description: Harden a fresh VPS: ssh, user, ufw, fail2ban, keys
---

# VPS bootstrap (Debian/Ubuntu)

## Steps

1. Update: `apt update && apt -y upgrade`; install `ufw fail2ban
   unattended-upgrades`.
2. User: `adduser dev && usermod -aG sudo dev`; put your key in
   `/home/dev/.ssh/authorized_keys`, `chmod 600`.
3. SSH: in `/etc/ssh/sshd_config.d/99-hard.conf` set `PermitRootLogin no`,
   `PasswordAuthentication no`, `PubkeyAuthentication yes`,
   `AllowUsers dev`. Validate with `sshd -t`, then `systemctl reload ssh`.
4. Firewall: `ufw default deny incoming`, `ufw allow 22/tcp`,
   `ufw allow 80,443/tcp` if needed, `ufw enable`.
5. fail2ban: enable the `sshd` jail in `/etc/fail2ban/jail.local`,
   `systemctl restart fail2ban`, check `fail2ban-client status sshd`.
6. Time: `timedatectl set-timezone UTC`; add 2G swap if RAM is small.
7. Prove it from a second shell: ssh in as the new user before logging out.

## Output

A checklist with the state of each step after it ran.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
