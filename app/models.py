from datetime import datetime

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint,
)

from .database import Base

PLATFORMS = ["tiktok", "instagram", "youtube", "douyin", "xiaohongshu", "bilibili"]
ROLES = ["admin", "editor", "viewer"]

DEFAULT_BLACKLIST = (
    "choreography,shuffle,museum,movie,soundtrack,the voice,audition,interview,podcast,"
    "reaction,review,karaoke,lesson,how to play,tutorial,vevo,compilation,nostalgia,roast,"
    "music theory,tour film,trailer,kpop,story behind,explains,year-old,top 5,top 10,most painful,"
    "fan edit,fancam,playlist,歌单,合集,盘点,串烧,伴奏,教学"
)
DEFAULT_QUERIES = (
    "wrote this song about you,original song,POV you wrote a song,unreleased song,"
    "singing my song to strangers,song i wrote"
)
DEFAULT_HASHTAGS = "singersongwriter,originalsong,unreleasedmusic,newmusic,songwriter"
# Douyin / Xiaohongshu / Bilibili searches: foreign artists breaking through in China
DEFAULT_CN_KEYWORDS = "外国歌手,老外唱中文,欧美宝藏歌手,欧美小众歌曲,英文歌推荐"


def utcnow():
    return datetime.utcnow()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    display_name = Column(String, default="")
    hashed_password = Column(String)
    is_admin = Column(Boolean, default=False)  # legacy field, replaced by role
    role = Column(String, default="viewer")     # admin | editor | viewer
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)
    last_login_at = Column(DateTime, nullable=True)
    token_version = Column(Integer, default=0)  # incremented = signs out every session


class AppSettings(Base):
    """Global settings (admin): API keys shared by every watch."""
    __tablename__ = "app_settings"
    id = Column(Integer, primary_key=True, default=1)
    youtube_api_key = Column(String, default="")
    apify_token = Column(String, default="")
    anthropic_api_key = Column(String, default="")
    telegram_bot_token = Column(String, default="")
    # Maximum results per keyword on the paid Apify scrapers (~$5 / 1,000 results)
    apify_max_per_query = Column(Integer, default=20)
    # Spread over the month, so that a free plan lasts (0 = no limit)
    apify_monthly_limit = Column(Integer, default=900)
    apify_month = Column(String, default="")  # month of the counter below
    apify_used = Column(Integer, default=0)
    # Instagram through Meta's official API
    instagram_token = Column(String, default="")
    instagram_user_id = Column(String, default="")
    # anthropic, or openai for any compatible server (Ollama, OpenAI, Gemini, Mistral...)
    ai_provider = Column(String, default="anthropic")
    ai_base_url = Column(String, default="")
    ai_model = Column(String, default="")
    ai_api_key = Column(String, default="")
    ai_backup_model = Column(String, default="")  # same server, when the first one is overloaded
    telegram_inbox = Column(Boolean, default=True)  # read the messages sent to the bot
    questions_per_day = Column(Integer, default=30)  # answered by the AI on Telegram (0 = none)
    questions_day = Column(String, default="")  # day of the counter below
    questions_used = Column(Integer, default=0)


class Watch(Base):
    """A watch: an artist (or a theme) + its sources + its filters + its Telegram delivery."""
    __tablename__ = "watches"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, default="My watch")
    description = Column(Text, default="")  # artist profile, used for the AI ideas
    language = Column(String, default="en")  # language of the Telegram recap and AI ideas
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    platforms = Column(String, default=",".join(PLATFORMS))
    # [{"name","tiktok","instagram","youtube","bilibili","cn_keyword"}]
    artists_json = Column(Text, default="[]")
    yt_queries = Column(Text, default=DEFAULT_QUERIES)
    hashtags = Column(Text, default=DEFAULT_HASHTAGS)
    cn_keywords = Column(Text, default=DEFAULT_CN_KEYWORDS)
    regions = Column(String, default="US,GB")
    min_followers = Column(Integer, default=0)
    max_followers = Column(Integer, default=1000000)
    max_age_days = Column(Integer, default=14)
    self_promo_only = Column(Boolean, default=True)
    blacklist_words = Column(Text, default=DEFAULT_BLACKLIST)
    excluded_artists = Column(Text, default="taylor swift,ed sheeran,billie eilish,the weeknd,dua lipa")
    top_n = Column(Integer, default=10)
    schedule_enabled = Column(Boolean, default=True)
    scheduled_hour = Column(Integer, default=9)
    scheduled_minute = Column(Integer, default=0)
    telegram_chat_id = Column(String, default="")
    # Light checks between two runs, to spot videos taking off
    alerts_enabled = Column(Boolean, default=True)
    alert_sensitivity = Column(String, default="normal")  # low | normal | high
    check_hours = Column(Integer, default=3)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow)
    last_run_at = Column(DateTime, nullable=True)
    # The artist's own accounts, to measure their results: {"name","tiktok","instagram","youtube","bilibili"}
    own_json = Column(Text, default="{}")
    source_health = Column(Text, default="{}")  # {platform: runs in a row without any result}
    apify_cursor = Column(Integer, default=0)   # where the keyword rotation stopped
    apify_yield = Column(Text, default="{}")    # {search: [results asked, new useful videos]}
    follow_charts = Column(Boolean, default=True)  # search the Western songs of the Chinese charts
    chart_cursor = Column(Integer, default=0)
    weekly_report = Column(Boolean, default=True)  # on Monday, on Telegram
    auto_analyze = Column(Integer, default=3)      # best videos explained by the AI, per run


class TrendItem(Base):
    __tablename__ = "trend_items"
    __table_args__ = (UniqueConstraint("watch_id", "url", name="uq_watch_url"),)
    id = Column(Integer, primary_key=True, index=True)
    watch_id = Column(Integer, ForeignKey("watches.id"), index=True, nullable=True)
    platform = Column(String, index=True)
    source = Column(String, default="")  # watch | song | discovery | manual | own
    title = Column(String)
    caption = Column(Text, default="")
    artist = Column(String)
    creator_subscribers = Column(Integer, default=0)
    likes = Column(Integer, default=0)
    views = Column(Integer, default=0)
    comments = Column(Integer, default=0)
    shares = Column(Integer, default=0)
    saves = Column(Integer, default=0)
    region = Column(String, default="")
    url = Column(String, index=True)
    thumbnail = Column(String, default="")
    sound = Column(String, default="")
    published_at = Column(DateTime, nullable=True)
    duration = Column(Integer, default=0)  # seconds, 0 = unknown
    views_per_day = Column(Float, default=0)
    follower_ratio = Column(Float, default=0)
    vs_median = Column(Float, default=0)
    engagement = Column(Float, default=0)
    score = Column(Float, default=0, index=True)
    rank_score = Column(Float, nullable=True, index=True)  # score adjusted to the team's votes
    format = Column(String, default="", index=True)
    thumb_file = Column(String, default="")  # local copy of a thumbnail that expires
    starred = Column(Boolean, default=False)  # legacy global favorite, replaced by Favorite
    growth_day = Column(Float, default=0)     # views gained per day at the current pace
    acceleration = Column(Float, default=0)   # current pace / average pace before
    rising_at = Column(DateTime, nullable=True, index=True)  # last time it was taking off
    rising_reason = Column(String, default="")  # growth | breakout
    alerted_at = Column(DateTime, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    scraped_at = Column(DateTime, default=utcnow, index=True)
    first_seen_at = Column(DateTime, default=utcnow)


class VideoSnapshot(Base):
    """Numbers of a video at a given time, to draw its curve and measure its growth."""
    __tablename__ = "video_snapshots"
    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("trend_items.id"), index=True)
    at = Column(DateTime, default=utcnow, index=True)
    reach = Column(Integer, default=0)  # views, or an estimate when the platform hides them
    views = Column(Integer, default=0)
    likes = Column(Integer, default=0)


class Favorite(Base):
    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("user_id", "video_id", name="uq_fav"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    video_id = Column(Integer, ForeignKey("trend_items.id"), index=True)
    created_at = Column(DateTime, default=utcnow)


class VideoFeedback(Base):
    __tablename__ = "video_feedback"
    __table_args__ = (UniqueConstraint("user_id", "video_id", name="uq_feedback"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    video_id = Column(Integer, ForeignKey("trend_items.id"), index=True)
    value = Column(Integer)  # 1 or -1
    telegram_user = Column(String, default="")  # voted from Telegram: no user_id


class VideoAnalysis(Base):
    """Why a video works, explained by the AI."""
    __tablename__ = "video_analyses"
    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("trend_items.id"), unique=True, index=True)
    content = Column(Text, default="")
    pictures = Column(Integer, default=0)  # what the AI was given
    comments = Column(Integer, default=0)
    created_at = Column(DateTime, default=utcnow)


IDEA_STATUSES = ["idea", "to_shoot", "shot", "published"]


class Idea(Base):
    """A card of the production board."""
    __tablename__ = "ideas"
    id = Column(Integer, primary_key=True)
    watch_id = Column(Integer, ForeignKey("watches.id"), index=True)
    video_id = Column(Integer, ForeignKey("trend_items.id"), nullable=True, index=True)  # inspiration
    title = Column(String, default="")
    notes = Column(Text, default="")
    plan = Column(Text, default="")  # shooting plan written by the AI, editable
    status = Column(String, default="idea", index=True)
    assignee_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    result_url = Column(String, default="")  # the published video
    shoot_on = Column(String, default="")    # YYYY-MM-DD
    publish_on = Column(String, default="")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow)


class ChartEntry(Base):
    """A Western song in a Chinese music chart."""
    __tablename__ = "chart_entries"
    __table_args__ = (UniqueConstraint("chart", "key", name="uq_chart_song"),)
    id = Column(Integer, primary_key=True)
    chart = Column(String, index=True)
    key = Column(String)
    title = Column(String)
    artist = Column(String)
    rank = Column(Integer)
    previous_rank = Column(Integer, nullable=True)
    first_seen_at = Column(DateTime, default=utcnow)
    seen_at = Column(DateTime, default=utcnow)


class Creator(Base):
    """An account a YouTube creator links to: a free way to find them on TikTok and Instagram."""
    __tablename__ = "creators"
    __table_args__ = (UniqueConstraint("watch_id", "platform", "handle", name="uq_creator"),)
    id = Column(Integer, primary_key=True)
    watch_id = Column(Integer, ForeignKey("watches.id"), index=True)
    platform = Column(String)
    handle = Column(String)
    name = Column(String, default="")
    created_at = Column(DateTime, default=utcnow)


class FollowerCount(Base):
    """Followers of the artist (empty name) and of the followed ones, once per day."""
    __tablename__ = "follower_counts"
    __table_args__ = (UniqueConstraint("watch_id", "platform", "artist", "day", name="uq_followers"),)
    id = Column(Integer, primary_key=True)
    watch_id = Column(Integer, ForeignKey("watches.id"), index=True)
    platform = Column(String)
    artist = Column(String, default="")
    day = Column(String)  # YYYY-MM-DD
    followers = Column(Integer, default=0)


class ChannelCache(Base):
    __tablename__ = "channel_cache"
    key = Column(String, primary_key=True)
    channel_id = Column(String)
    title = Column(String, default="")


class AIUsage(Base):
    """Requests to the AI, per month, model and kind of work."""
    __tablename__ = "ai_usage"
    __table_args__ = (UniqueConstraint("month", "provider", "model", "task", name="uq_ai_usage"),)
    id = Column(Integer, primary_key=True)
    month = Column(String, index=True)  # YYYY-MM
    provider = Column(String)  # claude | chatgpt | local | api
    model = Column(String)
    task = Column(String)
    requests = Column(Integer, default=0)
    tokens_in = Column(Integer, default=0)
    tokens_out = Column(Integer, default=0)


class Brief(Base):
    __tablename__ = "briefs"
    id = Column(Integer, primary_key=True, index=True)
    watch_id = Column(Integer, ForeignKey("watches.id"), index=True, nullable=True)
    content = Column(Text)
    sounds_json = Column(Text, default="[]")
    created_at = Column(DateTime, default=utcnow)


class RunLog(Base):
    __tablename__ = "run_logs"
    id = Column(Integer, primary_key=True, index=True)
    watch_id = Column(Integer, ForeignKey("watches.id"), index=True, nullable=True)
    triggered_by = Column(String, default="auto")
    kind = Column(String, default="run")  # run | check
    started_at = Column(DateTime, default=utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String, default="running")  # running | ok | error
    found = Column(Integer, default=0)
    log = Column(Text, default="")
