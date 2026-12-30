# Deploying on a server

GitHub builds and publishes the image on every code change. The server only downloads it.

```
git push ──▶ GitHub Actions (test + build) ──▶ ghcr.io ──▶ Arcane / Portainer / CasaOS
```

Image: `ghcr.io/nathplay15/trend-tracker` (PC and 64-bit Raspberry Pi)

| Tag | Content |
|---|---|
| `latest` | Latest state of `main` (the number is shown at the bottom of the menu) |
| `1.2.3`, `1.2` | Version published with a `v1.2.3` git tag |
| `a1b2c3d` | A specific commit, handy to roll back |

An image whose app does not start is never published.

## 1. Install

Paste [deploy/docker-compose.yml](deploy/docker-compose.yml) into your tool:

- **Arcane**: new project, then start it.
- **Portainer**: Stacks → Add stack → Web editor → Deploy the stack.
- **CasaOS**: App Store → "+" → Install a customized app → Import.
- **Terminal**: `docker compose up -d` in the folder of the file.

Then open `http://SERVER_IP:8787`. If 8787 is already taken, change the port **on the left** in
`ports:` (e.g. `"8790:8000"`).

On a new database, the account is `admin` with the value of `ADMIN_PASSWORD`. If it is empty, a
random password is shown in the container logs.

## 2. Automatic updates

### Arcane

**Settings → Automations**, then pick your machine:

1. Turn on **Image Update Watcher**: it checks for a new image (hourly by default).
2. Turn on **Auto Update** and set its schedule: it installs the new image.

Avoid the time of your Telegram recaps: an update restarts the app and interrupts a run in progress.
To block updates for this app, set the label `com.getarcaneapp.arcane.updater=false`.
Details: https://getarcane.app/docs/docker/auto-updates

### Portainer and CasaOS

Portainer: **Update the stack** with **Re-pull image and redeploy**.
Terminal: `docker compose pull && docker compose up -d`.

## 3. Bring existing data

The database is upgraded automatically at startup. Stop the old instance before copying it,
otherwise both would send the Telegram recap:

```bash
scp data/trends.db USER@SERVER_IP:/tmp/
```

Then on the server:

```bash
sudo mkdir -p /DATA/AppData/trend-tracker && sudo mv /tmp/trends.db /DATA/AppData/trend-tracker/
```

## 4. Access and security

- **Do not expose the port directly to the Internet.** Use a VPN such as Tailscale, or an HTTPS
  reverse proxy (Nginx Proxy Manager, Traefik, Caddy).
- Behind a proxy, set `FORWARDED_ALLOW_IPS=*` only if the app can be reached **only** through it.
- **Backups** are made every night in `/DATA/AppData/trend-tracker/backups`. To restore one, stop the
  app, replace `trends.db` with the copy, then start again. They contain your API keys: protect them.
- One instance at a time: two containers would send two recaps.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Port already in use | Change the port on the left in `ports:` |
| Everyone is signed out | The `.jwt_secret` file was not copied: just sign in again |
| "unhealthy" status | Check the container logs |
