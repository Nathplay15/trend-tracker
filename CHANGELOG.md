# Changelog

Versions follow `MAJOR.MINOR.PATCH`: PATCH for fixes, MINOR for new features, MAJOR when an update
needs something from you.

## 1.2.0 - 2026-12-30

### New
- Getting started guide on the home page of a watch: what is left to set up, and why, with a link to the right place.
- Buttons under the videos sent on Telegram: put a video on the production board, or rate it, without opening the app.
- The AI learns from the artist's own results: what worked, what did not, and which formats. Published ideas that did
  well (or badly) also adjust the ranking of the trends.
- My artist: the formats that work for your artist, and a comparison with the followed artists (usual views, videos per
  week, best format, followers and their progression).
- Backup AI model: when the first one is overloaded or has reached its limit, the second one answers.
- AI use of the month in the settings: requests, tokens and estimated cost, per model and per kind of work.
- Ask the Telegram bot questions about the trends, the plans or a video: the AI answers from the data of the watch.

### Fixed
- The AI model is chosen in a real list, which scrolls on phones. Models that do not write text are hidden, and the
  first name of the alphabet is no longer picked.
- When the AI is overloaded, the request is tried again twice, then the message says so clearly.

## 1.1.1 - 2026-12-30

### Fixed
- On a phone, the account menu (sign out, language, theme) opened behind the sidebar.
- A wrong AI key (Gemini and others) is now reported as such, not as a server that cannot be reached.
- After an update, a browser can no longer show the previous interface.
- Browsers no longer fill the key fields with a saved password.

## 1.1.0 - 2026-12-30

### New
- Share a video link with the Telegram bot from your phone: it joins the watch. Short links from the
  Douyin, Xiaohongshu and Bilibili apps work.
- Why a video works: the AI looks at its first seconds and reads the comments (YouTube, Bilibili).
- ChatGPT as the AI with your own plan, without an API key.
- Best day, time and length per platform, only when the difference is clear.
- Calendar with shooting and publishing dates, and the Chinese and Western holidays.
- Weekly report on Telegram, on Monday.

### Fixed
- The "Send a test message" button stayed busy after a click.
- Publishing a version no longer collides with the build of `main`.

## 1.0.0 - 2026-12-30

First numbered version.

### New
- Format radar, with what works in China and is still rare in the West, or the reverse.
- Western songs rising in the public charts of QQ Music and NetEase.
- Votes that adapt the ranking, production board, shooting plans, results of your artist's videos.
- Choice of the AI: Claude, Ollama, OpenAI, Gemini, Mistral, DeepSeek, Muse, OpenRouter or compatible.
- Instagram through Meta's official API, creators followed for free once found, videos added by link.
- Monthly Apify budget, and no more repeated or useless paid searches.
- Backups every night and before upgrades, thumbnails kept, warning when a source stops working.
- Version number in the menu.

### Fixed
- A password reset also unlocks the sign-in.
- A new watch starts with the default blocked words.

### Security
- Hardened pages, sign-in and logs; dependencies checked automatically.
