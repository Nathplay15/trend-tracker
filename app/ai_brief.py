"""Creative brief: turns today's trends into video ideas for the artist."""
import anthropic

from .i18n import LANGUAGES

SYSTEM = """You are the creative director of a music artist who posts short videos \
(TikTok, Reels, Shorts, and also Douyin, Xiaohongshu and Bilibili to reach Chinese audiences). \
You are given the videos that are outperforming right now (high score = far more views than usual \
for that creator), in three categories:
- [artist]: posted by a followed artist
- [usage]: another creator uses or mentions a followed artist's song (this is often where a track \
takes off, like Chris James' "Not Angry" on Douyin)
- [discovery]: a creator found through keywords

Chinese captions: translate them in one sentence when you use them. \
Your job: spot the reusable formats and hooks, then suggest concrete ideas THIS artist can shoot \
this week with a phone. If Chinese videos are doing well, suggest at least one idea designed for \
Douyin/Xiaohongshu (title or subtitles in Chinese, what that audience likes). No generalities \
("be authentic", "post regularly"). Answer in plain text (no markdown, no tags), with emojis as \
visual markers. Write everything, headings included, in {language}."""

FORMAT = """Structure of the answer:

🔎 WHAT IS WORKING RIGHT NOW
3 to 5 observed patterns (format, hook in the first 2 seconds, on-screen text, emotional angle). \
For each one, cite 1 example from the list by its number [n].

🎬 5 VIDEO IDEAS FOR THE ARTIST
For each idea:
- Hook (on-screen text + what we see in the first second)
- Sequence in 2-3 shots
- Sound: which of the artist's tracks and which part, or which trending sound
- Caption + 3-5 hashtags
- Inspired by [n]

🎵 SOUNDS TO WATCH
The relevant trending sounds and how to use them (or "nothing notable").

Stay under 3500 characters in total."""


def _fmt_item(i: int, it) -> str:
    g = lambda k: getattr(it, k, None) if not isinstance(it, dict) else it.get(k)
    kind = {"watch": "artist", "song": "usage", "discovery": "discovery"}.get(g("source"), "")
    reach = f"{g('views'):,} views" if g("views") else f"{g('likes') or 0:,} likes, {g('saves') or 0:,} saves"
    parts = [
        f"[{i}] [{kind}] {g('platform')} | {g('artist')} | {reach}",
        f"{g('views_per_day') or 0:,.0f} views/day",
    ]
    if g("follower_ratio"):
        parts.append(f"{g('follower_ratio')}x their followers")
    if g("vs_median") and g("vs_median") != 1:
        parts.append(f"{g('vs_median')}x their median")
    if g("sound"):
        parts.append(f"sound: {g('sound')}")
    caption = (g("caption") or g("title") or "").replace("\n", " ")[:280]
    return " | ".join(parts) + f"\n    \"{caption}\""


def generate_brief(api_key: str, watch_name: str, artist_profile: str, items: list, sounds: list[dict],
                   language: str = "en") -> str:
    client = anthropic.Anthropic(api_key=api_key)
    listing = "\n".join(_fmt_item(i, it) for i, it in enumerate(items, 1))
    sound_txt = "\n".join(
        f"- {s['sound']} ({s['creators']} creators, {s['count']} videos, {s['views']:,} views, {', '.join(s['platforms'])})" for s in sounds
    ) or "(no recurring sound detected)"
    profile = artist_profile.strip() or "(no description provided: stay generic about style, but concrete about formats)"

    prompt = (
        f"<watch>{watch_name}</watch>\n<artist>\n{profile}\n</artist>\n\n"
        f"<outperforming_videos>\n{listing}\n</outperforming_videos>\n\n"
        f"<recurring_sounds>\n{sound_txt}\n</recurring_sounds>\n\n{FORMAT}"
    )
    resp = client.beta.messages.create(
        model="claude-opus-5-5",
        max_tokens=16000,
        system=SYSTEM.replace("{language}", LANGUAGES.get(language, "English")),
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": prompt}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("the model declined to write the brief")
    return "".join(b.text for b in resp.content if b.type == "text").strip()
