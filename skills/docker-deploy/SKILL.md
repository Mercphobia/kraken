---
name: docker-deploy
description: Compose a stack, expose it, watch logs, roll back
---

# Docker deploy with compose

## Steps

1. Write `compose.yaml`: pin image tags, `restart: unless-stopped`,
   named volumes for state, one network, `env_file: .env`.
2. Keep secrets out of the image: `.env` (chmod 600) or a secret store.
3. Up: `docker compose pull && docker compose up -d`, then
   `docker compose ps` and `docker compose logs -f --tail=50`.
4. Add a `healthcheck` to each service, so `ps` says `healthy` for a
   real reason.
5. Put a reverse proxy in front (Caddy is one line); publish only 80/443.
6. Update: `docker compose pull && docker compose up -d`. Roll back by
   restoring the previous digest (`docker image ls`, then tag it back).
7. Watch: `docker stats --no-stream`, `journalctl -u docker --since "1h ago"`.

## Output

The compose file, the env keys (never their values), the URLs, and the
one-line rollback.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
