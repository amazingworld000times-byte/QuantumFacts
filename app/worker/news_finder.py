from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import feedparser
import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("tamil_studio.news")

AMAZING_KEYWORDS = (
    "discover", "breakthrough", "first", "record", "ancient", "space", "nasa",
    "ai", "robot", "ocean", "mystery", "secret", "world", "giant", "fastest",
    "quantum", "mars", "earth", "billion", "scientist", "future", "incredible",
    "unusual", "rare", "tunnel", "bridge", "energy", "fusion", "india", "isro",
)


@dataclass
class NewsStory:
    title: str
    summary: str
    url: str
    source: str
    published: str = ""
    url_hash: str = ""
    image_urls: list[str] = field(default_factory=list)
    score: float = 0.0


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def compute_url_hash(url: str, title: str) -> str:
    key = (url.strip() or title.strip()).lower()
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _extract_feed_images(entry: Any) -> list[str]:
    urls: list[str] = []
    for media in entry.get("media_content", []) or []:
        u = media.get("url")
        if u and u.startswith("http"):
            urls.append(u)
    for thumb in entry.get("media_thumbnail", []) or []:
        u = thumb.get("url")
        if u and u.startswith("http"):
            urls.append(u)
    return list(dict.fromkeys(urls))


def _heuristic_score(title: str, summary: str) -> float:
    blob = f"{title} {summary}".lower()
    score = 1.0
    for kw in AMAZING_KEYWORDS:
        if kw in blob:
            score += 1.2
    if 35 <= len(title) <= 130:
        score += 1.0
    if len(summary) > 100:
        score += 0.8
    return score


async def fetch_wikimedia_images(query: str, limit: int = 4) -> list[str]:
    """Fetch free public-domain / CC-licensed real images from Wikimedia Commons."""
    clean_q = re.sub(r"[^a-zA-Z0-9\s]", " ", query).strip()
    words = [w for w in clean_q.split() if len(w) > 3][:5]
    if not words:
        return []
    search_term = " ".join(words)
    url = (
        "https://commons.wikimedia.org/w/api.php"
        f"?action=query&generator=search&gsrnamespace=6&gsrsearch={quote(search_term)}"
        f"&gsrlimit={limit}&prop=imageinfo&iiprop=url|mime&iiurlwidth=1280&format=json"
    )
    try:
        headers = {
            "User-Agent": "TamilAINewsStudio/1.0 (https://github.com/tamil-ai-news-studio; news-bot@localhost) httpx"
        }
        async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json()
            pages = data.get("query", {}).get("pages", {})
            results: list[str] = []
            for p in pages.values():
                info = (p.get("imageinfo") or [{}])[0]
                mime = info.get("mime", "")
                thumb = info.get("thumburl") or info.get("url", "")
                if thumb and mime in ("image/jpeg", "image/png", "image/webp"):
                    results.append(thumb)
            return results[:limit]
    except Exception as exc:
        logger.debug("Wikimedia lookup skipped: %s", exc)
        return []


async def fetch_candidate_stories(
    rss_feeds: list[str],
    covered_hashes: list[str] | None = None,
    blocked_keywords: str = "",
    max_per_feed: int = 8,
) -> list[NewsStory]:
    covered_set = set(covered_hashes or [])
    blocked = [b.strip().lower() for b in blocked_keywords.split(",") if b.strip()]
    candidates: list[NewsStory] = []
    seen_hashes: set[str] = set()

    async with httpx.AsyncClient(
        timeout=15.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; TamilAINewsStudio/1.0)"},
    ) as client:
        for feed_url in rss_feeds:
            try:
                resp = await client.get(feed_url)
                if resp.status_code != 200:
                    continue
                parsed = feedparser.parse(resp.text)
                feed_title = parsed.feed.get("title", feed_url)
                for entry in (parsed.entries or [])[:max_per_feed]:
                    title = _clean_html(entry.get("title", ""))
                    link = (entry.get("link") or "").strip()
                    summary = _clean_html(entry.get("summary") or entry.get("description") or "")
                    if not title:
                        continue
                    blob = f"{title} {summary}".lower()
                    if any(b in blob for b in blocked):
                        continue
                    u_hash = compute_url_hash(link, title)
                    if u_hash in covered_set or u_hash in seen_hashes:
                        continue
                    seen_hashes.add(u_hash)
                    story = NewsStory(
                        title=title,
                        summary=summary[:1200],
                        url=link,
                        source=str(feed_title)[:80],
                        published=str(entry.get("published", "")),
                        url_hash=u_hash,
                        image_urls=_extract_feed_images(entry),
                        score=_heuristic_score(title, summary),
                    )
                    candidates.append(story)
            except Exception as exc:
                logger.warning("RSS feed failed (%s): %s", feed_url, exc)

    candidates.sort(key=lambda s: s.score, reverse=True)
    return candidates


async def pick_best_story(
    *,
    rss_feeds: list[str],
    covered_hashes: list[str],
    blocked_keywords: str,
    custom_topic: str = "",
) -> NewsStory:
    if custom_topic.strip():
        wiki_imgs = await fetch_wikimedia_images(custom_topic, limit=4)
        return NewsStory(
            title=custom_topic.strip(),
            summary=f"Deep-dive global explainer about: {custom_topic.strip()}",
            url="",
            source="Custom Topic",
            url_hash=compute_url_hash("", custom_topic.strip()),
            image_urls=wiki_imgs,
            score=10.0,
        )

    candidates = await fetch_candidate_stories(
        rss_feeds=rss_feeds,
        covered_hashes=covered_hashes,
        blocked_keywords=blocked_keywords,
    )
    if not candidates:
        fallback_title = "How Modern Deep-Sea & Space Discoveries Are Reshaping Our World"
        wiki_imgs = await fetch_wikimedia_images("space telescope earth discovery", limit=3)
        return NewsStory(
            title=fallback_title,
            summary="An exploration of the latest global scientific breakthroughs transforming technology and humanity.",
            url="https://www.nasa.gov",
            source="Curated Fallback",
            url_hash=compute_url_hash("fallback", fallback_title),
            image_urls=wiki_imgs,
            score=1.0,
        )

    best = candidates[0]
    wiki_imgs = await fetch_wikimedia_images(best.title, limit=4)
    best.image_urls = list(dict.fromkeys(best.image_urls + wiki_imgs))
    return best
