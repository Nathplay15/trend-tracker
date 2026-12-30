# Trend Tracker

Self-hosted tool for music teams: spot the short music videos that **outperform**, in the West
(TikTok, Instagram Reels, YouTube Shorts) and in China (Douyin, Xiaohongshu, Bilibili), and turn
them into video ideas for your artists.

- **Watches**: follow an artist or a style, each with its own platforms, keywords, filters and
  daily Telegram recap.
- **Outperformance score**: videos are ranked against the creator's usual numbers, not by raw likes.
- **Take-off alerts**: light checks every few hours follow the view curves and warn you on Telegram as
  soon as a video takes off, once per video.
- **Format radar**: which kinds of videos are rising, and which work in China but are still rare in
  the West (or the reverse).
- **Votes**: 👍 / 👎 teach each watch what you like. A disliked video disappears for you.
- **Production board**: from the idea to the published video, with an AI shooting plan, then the
  results of your artist's videos, inspired ones against the others.
- **From your phone**: share a video link with the Telegram bot, it joins the watch.
- **Why it works**: the AI looks at the first seconds of a video and reads its comments.
- **Questions on Telegram**: ask the bot about the trends, or for ideas, and the AI answers from your data.
- **Learns from your artist**: what worked for them guides the AI ideas and the ranking, next to similar artists.
- **When to post**: best day, time and length per platform, when the difference is clear.
- **Calendar and weekly report**: shooting and publishing dates, Chinese and Western holidays.
- **AI of your choice** (optional): Claude, your ChatGPT plan without an API key, Ollama on your own server, OpenAI, Gemini, Mistral,
  DeepSeek, Muse, OpenRouter or any OpenAI-compatible server. Writes video ideas and shooting plans.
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
  the artist name followed by the song title). This is how a track takes off on Douyin.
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
| Instagram followed artists | Meta's official API (Business Discovery) | Free, needs a professional account |
| Bilibili | Public search API | Free |
| TikTok and Instagram hashtags, Douyin, Xiaohongshu | Apify | ~$5 / 1,000 videos, free monthly credit |
| Ideas, shooting plans | The AI you choose | Free with Ollama |

Douyin, Xiaohongshu and hashtag pages block direct access: without an Apify token they stay empty,
and the interface says so. To make a free Apify plan last:

- the monthly budget (900 results by default) is spread over the days, and the keywords take turns;
- a TikTok creator found once, by hashtag or by link, is then followed through their public profile;
- creators who link their TikTok or Instagram on YouTube are followed there too;
- a search that brings nothing new is only repeated one day out of four, and two watches never pay for
  the same search twice in a day;
- videos can be added by their links, several at once.

**Without Apify at all**, China is covered by Bilibili and by the public charts of QQ Music (including
the sounds used on Douyin) and NetEase: the Western songs rising there are searched automatically.

**Ollama**: in *API keys & sources*, choose Ollama and its address. On the same machine as the app, use
`http://host.docker.internal:11434/v1`. Ollama must listen on the network (`OLLAMA_HOST=0.0.0.0`): keep
its port closed to the Internet.

## Telegram bot

- **Links**: send the bot a TikTok, Instagram, YouTube, Douyin, Xiaohongshu or Bilibili link. In a group,
  bots do not see ordinary messages by default: write to the bot in private instead. This works for the
  members of a watch's group (make the bot an admin of the group so that it can check).
- **Questions**: ask it "What is taking off in China this week?", "3 ideas for this weekend?" or "Why does this work?"
  with a link. The AI answers from the videos, trends, dates and ideas of the watch, and links the videos it cites. In
  a group, start with `/ask` or reply to one of the bot's messages. It cannot change anything in the app. 30 questions
  a day by default (*API keys & sources*). Not available with a ChatGPT plan, which only serves its owner.
- **Buttons**: under the videos of the recap, the alerts and the answers, tap a number, then 📌 to put the video on the
  production board, or 👍 / 👎 to rate it. Members of the group only.
- `/id` gives the ID of a chat, to paste in the watch.
- Only one program can read a bot. If yours is used elsewhere, turn the option off in *API keys & sources*.
- Telegram is blocked in mainland China: the team needs a VPN there. Everything else works without it.

## Video analysis

The video is downloaded in low quality to a temporary folder, up to 7 pictures of its first 15 seconds are
sent to your AI with up to 50 comments, then it is deleted. Works for TikTok, YouTube and Bilibili; for the
others, only the thumbnail and the caption are used. Choose a model that reads pictures (with Ollama, for
example `qwen2.5vl`). Three videos are analysed per run by default: set it to *None* in the watch to save money.

## Backup model and AI use

*API keys & sources* > *AI* takes a **backup model** of the same provider: it answers when the first one is overloaded,
has reached its limit or was retired. For Gemini, `gemini-3.8-flash` with `gemini-3.5-flash-lite` as the backup works
well. Not available with Claude or a ChatGPT plan.

*AI use* shows the requests, tokens and estimated cost of the month. The prices come from the public list of
OpenRouter, which receives nothing about you or your requests. On a free plan, the real cost is zero.

## My artist

Add the artist's accounts to the watch, and the link of each published video to its idea on the board. From 5 videos
that are at least 3 days old, the AI knows what worked best and least, compared with the artist's usual views. An idea
that did well counts as two 👍 for the video that inspired it, and two 👎 when it did not.

The comparison shows the followed artists over 4 weeks. TikTok profiles and Bilibili do not give the followers; the
progression appears after about a week of runs.

## ChatGPT without an API key

In *API keys & sources* > *AI*, choose ChatGPT and sign in with your own account (OpenAI's official
[Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source)).

- The last page of the sign-in does not open (`127.0.0.1`): this is normal. Copy its whole address and paste it
  in Trend Tracker. It contains a code that works once: do not send it to anyone.
- OpenAI only allows a plan to serve its owner. Trend Tracker uses it for the automatic runs and for the person
  who connected it, not for the other users. For a team, use an API key or Ollama.
- The requests count in the limits of your plan. Set a weekly limit for Trend Tracker in the
  [ChatGPT settings](https://chatgpt.com/settings/usage).
- The connection is kept in `data/.chatgpt.json`, readable by the app only and left out of the backups. Protect the
  `data` folder. After 30 days without use, sign in again.
- ChatGPT is not available in every country.

## Production

- Put the app behind an HTTPS reverse proxy (Caddy, Traefik, Nginx).
- For larger teams, use PostgreSQL through `DATABASE_URL`.
- The database is copied every night to `backups/` in the data folder, and before each upgrade (last 7
  kept). Copy that folder to another machine too. With PostgreSQL, use your own backups.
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

## Versions

The number is shown at the bottom of the menu; the changes are in [CHANGELOG.md](CHANGELOG.md). To
publish a version, change `app/version.py`, add its section to the changelog, then:

```bash
git tag v1.2.3 && git push origin main v1.2.3
```

GitHub then publishes the `1.2.3` and `1.2` images and the release page.

## License

[MIT](LICENSE). Independent project, not affiliated with the platforms mentioned. Users are
responsible for complying with the platforms' terms of service.
