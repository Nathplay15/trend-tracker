# Trend Tracker

Self-hosted tool for music teams: spot the short music videos that **outperform**, in the West
(TikTok, Instagram Reels, YouTube Shorts) and in China (Douyin, Xiaohongshu, Bilibili), and turn
them into video ideas for your artists.

- **Watches**: follow an artist or a style, each with its own platforms, keywords, filters and
  daily Telegram recap.
- **Outperformance score**: videos are ranked against the creator's usual numbers, not by raw likes.
- **Take-off alerts**: light checks every few hours follow the view curves and warn you on Telegram as
  soon as a video takes off, once per video.
- **AI video ideas** (optional): Claude suggests 5 concrete ideas on every run.
- **Teams**: accounts, roles, personal favorites, shared watches.
- **6 languages**: English, French, Simplified Chinese, Brazilian Portuguese, Italian, Spanish.

## Quick start

```bash
curl -O https://raw.githubusercontent.com/Nathplay15/trend-tracker/main/deploy/docker-compose.yml
docker compose up -d
docker compose logs trend-tracker
```

Open http://localhost:8787 and sign in as `admin`. The password is the value of `ADMIN_PASSWORD`,
or, if it is empty, a random one shown once in the logs on first start.

The data folder is `/DATA/AppData/trend-tracker` by default: change it under `volumes:` if needed.
Servers and automatic updates (Arcane, Portainer, CasaOS): see **[DEPLOY.md](DEPLOY.md)**.

To build from the source code, run `docker compose up -d --build` in the repository
(http://localhost:8000).

## Concepts

Each watch collects three kinds of videos:

- **Followed artist**: posted by the artists of the watch.
- **Song usage**: other creators using a followed artist's song (field "Song keyword (China)",
  e.g. `Chris James Not Angry`). This is how a track takes off on Douyin.
- **Discovery**: new creators found through keywords and hashtags.

**Score** = views per day × (views / the creator's usual views, or views / followers) × engagement.

**Taking off** = a video gaining views at least 2× faster than before (and at least 10,000 more), or
less than 2 days old and already at 5× the creator's usual views. The sensitivity is set per watch.
Checks cover the followed artists (TikTok, YouTube, Bilibili) and the recent YouTube and Bilibili
videos already found. They use neither Apify nor YouTube searches: Instagram, Douyin, Xiaohongshu
and TikTok hashtag videos are only measured on full runs.

## Roles

| Role | Can |
|---|---|
| Viewer | Browse, filter, manage their favorites |
| Editor | + create, edit and run watches, delete their own |
| Admin | + manage users and API keys, delete any watch |

## Sources

| Platform | How | Cost |
|---|---|---|
| YouTube Shorts | YouTube Data API v3 | Free (10,000 units/day, one watch ≈ 1,100) |
| TikTok profiles | yt-dlp | Free |
| Bilibili | Public search API | Free |
| TikTok hashtags, Instagram, Douyin, Xiaohongshu | Apify | ~$5 / 1,000 videos, free monthly credit |
| Video ideas | Claude (Anthropic) | A few cents per run |

Instagram, Douyin and Xiaohongshu block direct scraping: without an Apify token they stay empty,
and the interface says so. "Max videos per keyword" in *API keys & sources* caps the bill.

## Production

- Put the app behind an HTTPS reverse proxy (Caddy, Traefik, Nginx).
- For larger teams, use PostgreSQL through `DATABASE_URL`.
- Back up the data folder (or the PostgreSQL database).
- Run a single process (no `--workers`): the scheduler lives in the app, several processes would
  send every recap several times.

## Translations

English is the source language and the English text is the key. To fix a translation, edit
`app/static/i18n/<language>.json`. To add a language, copy one of these files, then declare it in
`app/static/js/i18n.js`, `app/i18n.py` and the `language` field of `app/routes/watches.py`.

## Development and tests

```bash
docker build -t trend-tracker:test .
docker run --rm -v "$PWD/tests:/app/tests:ro" trend-tracker:test python -m unittest discover -t . tests
```

GitHub runs them before publishing any image, and looks every week for known flaws in the
dependencies (pip-audit) and risky patterns in the code (CodeQL). The image is also rebuilt weekly,
to keep yt-dlp up to date.

## License

[MIT](LICENSE). Independent project, not affiliated with the platforms mentioned. Users are
responsible for complying with the platforms' terms of service.
