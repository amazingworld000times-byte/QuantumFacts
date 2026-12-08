from __future__ import annotations

import hashlib
import logging
import random
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import feedparser
import httpx
from bs4 import BeautifulSoup

from app.genres import get_genre
from app.worker.genre_seeds import GENRE_STORY_SEEDS

logger = logging.getLogger("tamil_studio.news")

AMAZING_KEYWORDS = (
    "discover", "breakthrough", "first", "record", "ancient", "space", "nasa",
    "ai", "robot", "ocean", "mystery", "secret", "world", "giant", "fastest",
    "quantum", "mars", "earth", "billion", "scientist", "future", "incredible",
    "unusual", "rare", "tunnel", "bridge", "energy", "fusion", "india", "isro",
)

FINANCE_KEYWORDS = (
    "salary", "rupee", "crore", "lakh", "emi", "loan", "sip", "mutual fund",
    "gold", "rent", "house", "inflation", "tax", "credit card", "savings",
    "middle class", "rbi", "nifty", "sensex", "startup", "business", "dubai",
    "abroad", "insurance", "retirement", "pension", "car", "job", "layoff",
)

# High-retention Tamil POV Life & Money story seeds (POV Panam / Margin Machi style)
POV_VIRAL_STORY_SEEDS: list[dict[str, str]] = [
    {
        "slug": "pov_hometown_24k_vs_dubai_1_5l",
        "title": "₹24,000 Hometown Salary vs Dubai ₹1.5 Lakh — Who Really Won After 10 Years? (POV)",
        "summary": (
            "Two close college friends from Tirunelveli take opposite paths in 2016: one takes a ₹24,000 private job "
            "near home living with parents, investing ₹8,000/month in SIP and building a side skill; the other flies "
            "to Dubai for ₹1.5 Lakh/month, pays high rent, sends money home, faces lifestyle inflation and homesickness. "
            "Compare real 10-year net worth, family time, hidden costs, and the 5 golden money rules."
        ),
    },
    {
        "slug": "pov_own_house_emi_vs_rent_sip",
        "title": "₹60 Lakh Own House Loan EMI vs ₹15,000 Rent + SIP — 15 Year Shocking Math (POV)",
        "summary": (
            "A 28-year-old Tamil IT employee earning ₹75,000/month faces family pressure to buy a ₹65 Lakh flat on a "
            "20-year home loan (₹52,000 EMI). Compare his stressed life over 15 years versus his colleague who rented "
            "for ₹16,000 and invested the ₹36,000 difference in index SIPs at 12% CAGR. Total interest paid to bank "
            "exceeds ₹65 Lakh! Reveal real numbers and smart rules for buying a first home."
        ),
    },
    {
        "slug": "pov_chennai_80k_vs_coimbatore_45k",
        "title": "Chennai ₹80,000 Salary vs Coimbatore ₹45,000 — Who Actually Saves More Every Month? (POV)",
        "summary": (
            "Two brothers working in software: Elder moves to Chennai OMR for ₹80,000/month but loses ₹22,000 on rent, "
            "₹12,000 on commute/food, and weekend mall spending; Younger stays in Coimbatore for ₹45,000/month, eats "
            "home food, commutes 15 mins, and invests ₹20,000 every single month. 8-year savings & health comparison."
        ),
    },
    {
        "slug": "pov_new_car_emi_trap_50k_salary",
        "title": "₹50,000 Salary-la ₹12 Lakh New Car EMI — 5 Years Later What Happened? (POV)",
        "summary": (
            "A young Tamil engineer buys a ₹12 Lakh SUV on 7-year EMI (₹18,500/month) just for status at relatives' "
            "weddings. Add ₹8,000 fuel, ₹2,500 insurance/service = ₹29,000/month gone on a depreciating asset. Compare "
            "with buying a reliable ₹3.5 Lakh used car and investing the rest. Show the 20/4/10 car rule."
        ),
    },
    {
        "slug": "pov_credit_card_minimum_due_trap",
        "title": "Credit Card Minimum Due ₹2,500 Only... How ₹60,000 Became a ₹3.4 Lakh Nightmare! (POV)",
        "summary": (
            "First-person POV of a 25-year-old getting his first credit card, buying an iPhone & gadgets on EMI, paying "
            "only the 5% minimum due thinking he is safe, while 42% annual compounding interest silently destroys his "
            "CIBIL score and salary. Teach the 4 iron rules to use credit cards like the rich."
        ),
    },
    {
        "slug": "pov_parotta_kadai_vs_it_salary",
        "title": "Evening Parotta Kadai vs ₹45,000 IT Job — Real Daily Profit & Hidden Struggle! (POV)",
        "summary": (
            "Realistic South Indian street business economics POV: break down an evening Tamil Nadu parotta & kothu "
            "shop selling 450 parottas, 60 salna/egg dishes daily. Revenue ₹14,000/day minus maida, oil, gas, rent, "
            "2 masters' wages = ₹4,200/day net (~₹1.1 Lakh/month) — plus the brutal heat, 0 holidays, and how scaling "
            "beats working alone."
        ),
    },
    {
        "slug": "pov_govt_job_45k_vs_private_it_1_2l",
        "title": "TNPSC Govt Job ₹45,000 vs Private IT ₹1.2 Lakh — 12 Years Later Who Sleeps Peacefully? (POV)",
        "summary": (
            "Two Tamil Nadu friends after engineering: one spends 2 years cracking TNPSC Group 2 for ₹45,000 starting "
            "salary with job security and calm evenings; the other enters IT, jumps to ₹1.2 Lakh/month, faces 2024 "
            "layoff anxiety and late-night US calls, but builds ₹85 Lakh corpus through disciplined investing."
        ),
    },
    {
        "slug": "pov_gold_jewellery_vs_gold_etf_sip",
        "title": "₹10 Lakh Gold Jewellery vs Nifty SIP — 10 Year Shocking Value Comparison! (POV)",
        "summary": (
            "Two Tamil families save ₹10,000/month for 10 years: Family A buys gold chains/bangles paying 14% making "
            "charges + 3% GST every time; Family B splits 70% Nifty 50 SIP + 30% Sovereign Gold/ETF. Compare exact "
            "realization value after 10 years and show the smart middle-class gold buying formula."
        ),
    },
    {
        "slug": "pov_no_health_insurance_hospital_bill",
        "title": "₹800/Month Health Insurance Skip Panninen... Oru Night-la ₹9.5 Lakh Savings Pochi! (POV)",
        "summary": (
            "Heart-wrenching middle-class Tamil POV: a 34-year-old father relies only on his company ₹3 Lakh insurance "
            "and skips personal family health insurance to save ₹10,000/year. One sudden ICU emergency wipes out 7 "
            "years of savings and forces a personal loan. Clear 5-step financial protection shield every family needs."
        ),
    },
    {
        "slug": "pov_tea_shop_economics_tamilnadu",
        "title": "₹12 Tea Kadai Oru Month-la Evlo Earn Pannudhu? Real Middle-Class Business Math! (POV)",
        "summary": (
            "Step inside a busy junction tea & vadai shop in Madurai/Chennai. 600 cups of tea at ₹12 + 300 vadais/bonda "
            "at ₹10 = ₹10,200/day gross. Deduct milk, tea powder, sugar, gas, shop rent ₹25,000, helper salary = "
            "₹75,000–₹95,000 monthly net profit! Plus the 4 mistakes that shut down 50% of new tea shops."
        ),
    },
    {
        "slug": "pov_20_lakh_wedding_loan_vs_simple_marriage",
        "title": "₹20 Lakh Grand Wedding Loan vs ₹3 Lakh Simple Wedding — 7 Years Later! (POV)",
        "summary": (
            "For 'ooru enna sollum' (what will relatives say), a Tamil middle-class family takes a ₹15 Lakh personal "
            "loan for a 2-day grand mandapam wedding. 5 years later, nobody remembers the biryani, only the ₹34,000 "
            "monthly EMI remains! Compare with a classy ₹3 Lakh wedding + investing ₹15 Lakh for the couple's future."
        ),
    },
    {
        "slug": "pov_30k_salary_1_crore_blueprint",
        "title": "₹30,000 Salary-la 1 Crore Possible-aa? Step-by-Step 15-Year Realistic Math! (POV)",
        "summary": (
            "Everyone says ₹30,000 salary is only enough to survive. Watch a realistic Tamil middle-class guy apply "
            "the 50-30-20 rule, start a ₹6,000 Step-Up SIP (increasing 10% every year with salary hikes), avoid EMI "
            "traps, and watch compounding explode after Year 10 past ₹1 Crore!"
        ),
    },
    {
        "slug": "pov_bangalore_1l_vs_singapore_2_5l",
        "title": "Bengaluru ₹1 Lakh vs Singapore ₹2.6 Lakh — Real Savings After Rent & Tax! (POV)",
        "summary": (
            "A Tamil developer gets an offer in Singapore for S$4,200 (~₹2.6 Lakh) while earning ₹1 Lakh in Bengaluru. "
            "Looks like 2.6x jump — until HDB room rent (₹75,000), food (₹35,000), transport, and flights hit! Break "
            "down exact net savings, career upside, PR reality, and when moving abroad truly wins."
        ),
    },
    {
        "slug": "pov_chit_fund_vs_rd_vs_sip",
        "title": "Monthly ₹10,000: Chit Fund vs Bank RD vs Mutual Fund SIP — 10 Years Real Winner! (POV)",
        "summary": (
            "Three neighbors in Salem save ₹10,000 every single month for 10 years (₹12 Lakh invested each). Neighbor 1 "
            "puts in local chit fund (risk + ~8%), Neighbor 2 in SBI RD (6.8% taxed -> ₹16.2L), Neighbor 3 in Nifty "
            "Index SIP (12% -> ₹23.2L). Clear honest pros, risks, and exact tax impact."
        ),
    },
    {
        "slug": "pov_quit_job_for_cafe_startup",
        "title": "₹90,000 IT Job Quit Panni ₹15 Lakh Cafe Start Panninen... 18 Months Real Story! (POV)",
        "summary": (
            "Honest founder POV: leaving a safe IT job to open a trendy coffee & snacks cafe. ₹6 Lakh interior, ₹4 "
            "Lakh deposit, ₹2 Lakh kitchen — first 4 months full excitement, then rent ₹55,000 + Zomato 28% commission "
            "+ staff attrition hit hard! The 5 brutal business lessons before quitting your salary."
        ),
    },
    {
        "slug": "pov_iphone_emi_vs_invested_apple_nifty",
        "title": "₹1.3 Lakh iPhone on 24-Month EMI vs Buying ₹18K Phone + Investing ₹1.1L! (POV)",
        "summary": (
            "A 23-year-old fresher earning ₹28,000 buys a ₹1.3 Lakh flagship phone on 'No-Cost EMI' to impress office "
            "friends. Hidden processing fee + 18% GST + zero emergency fund! Compare 5 years later when the phone is "
            "worth ₹15,000 vs ₹2.1 Lakh in invested cash + total peace of mind."
        ),
    },
    {
        "slug": "pov_zero_savings_at_35_turnaround",
        "title": "Age 35, Bank Balance ₹12,000, ₹8 Lakh Debt — 5 Years-la Life Epdi Turn Around Aachu! (POV)",
        "summary": (
            "Relatable emotional comeback POV of a Tamil family man waking up at 35 realizing he earned ₹60 Lakh over "
            "12 years yet owns nothing but loans. Step-by-step Debt Snowball, expense audit, weekend upskilling, and "
            "automating SIP on salary day to reach ₹25 Lakh positive net worth by age 40."
        ),
    },
    {
        "slug": "pov_land_plot_vs_stock_market_10_years",
        "title": "Outskirts ₹10 Lakh Land Plot vs ₹10 Lakh Index Fund — 10 Years Later Reality! (POV)",
        "summary": (
            "Two uncles invest ₹10 Lakh in 2015: Uncle A buys a DTCP plot on highway outskirts (registration fees, "
            "encroachment fear, hard to sell fast, 3x return = ₹30L); Uncle B puts ₹10L in Nifty 50 Index Fund "
            "(instant liquidity, zero maintenance, ~3.4x = ₹34L). Honest comparison for Tamil families."
        ),
    },
    {
        "slug": "pov_freelance_side_hustle_while_working",
        "title": "₹35,000 Day Job + 2 Hours Night Skill — How My Side Income Crossed My Salary! (POV)",
        "summary": (
            "Instead of scrolling reels 3 hours every night after a ₹35,000 office job, a Tamil youngster spends 90 "
            "minutes learning video editing / UI design / Excel automation. First 3 months = ₹0. Month 6 = ₹12,000. "
            "Year 2 = ₹55,000/month side income. The realistic 5-step night-shift wealth formula."
        ),
    },
    {
        "slug": "pov_middle_class_inflation_silent_thief",
        "title": "2015-la ₹50,000 Rich Life... 2026-la Same Life Costs ₹1.05 Lakh! Inflation Trap (POV)",
        "summary": (
            "Show real Tamil Nadu household bills side by side: petrol, school fees, milk, groceries, house rent from "
            "2015 vs 2026. Why keeping ₹5 Lakh idle in a 3% savings account actually LOSES purchasing power every year "
            "against 7% real family inflation — and how to beat it safely."
        ),
    },
    {
        "slug": "pov_parents_retirement_sandwich_generation",
        "title": "Age 30, Salary ₹65,000: Parents Medical + Kid School + Own Future — How to Balance? (POV)",
        "summary": (
            "The unspoken reality of India's sandwich generation: a Tamil son supporting retired parents with zero "
            "pension while raising a child on ₹65,000/month. Practical bucket system: Senior health buffer, Term "
            "insurance, PPF/SIP split, and honest family money talk without guilt."
        ),
    },
    {
        "slug": "pov_tier2_small_business_vs_mnc_career",
        "title": "Madurai ₹4 Lakh Small Wholesale Shop vs Chennai MNC ₹70,000 Job — 10 Year POV",
        "summary": (
            "Compare a steady MNC career path (predictable salary hikes, PF, health cover, ceiling at 45) vs starting "
            "a humble B2B supply business in a Tier-2 Tamil Nadu city (tough first 2 years, credit recovery stress, "
            "but unlimited compounding after Year 4). Who should choose which?"
        ),
    },
    {
        "slug": "pov_fd_safety_illusion_tax_math",
        "title": "Bank FD 7% Safe-nu Nambinen... Tax + Inflation Subtract Panna Real Return 0%! (POV)",
        "summary": (
            "Why traditional Tamil families love Bank FDs — and the shocking math nobody shows at the bank counter: "
            "7% interest minus 20-30% income tax leaves ~5.2%, while real household inflation is 6.5%. Show where FD "
            "IS essential (emergency fund!) and where long-term money belongs."
        ),
    },
    {
        "slug": "pov_college_education_loan_us_ms_vs_india",
        "title": "₹55 Lakh US Masters Loan vs Staying in India & Switching Jobs — 6 Year Reality! (POV)",
        "summary": (
            "Two final-year Tamil CSE students: one takes a ₹55 Lakh education loan at 11% for MS in USA facing "
            "tough job market & H1B lottery tension; the other grinds DSA/cloud in India, starts at ₹6 LPA, switches "
            "twice to ₹24 LPA debt-free. Compare real net worth & mental peace after 6 years."
        ),
    },
    {
        "slug": "pov_lifestyle_creep_salary_hike_trap",
        "title": "Salary ₹25K -> ₹60K -> ₹1.2L Aachu... Aana Month End-la Still ₹0 Balance! Why? (POV)",
        "summary": (
            "Every time salary doubled, rent jumped from ₹7K to ₹25K, bike became SUV EMI, filter coffee became ₹350 "
            "cafe visits. Visual POV breakdown of Lifestyle Creep — and the simple 'Save 50% of Every Hike' trick "
            "that builds ₹50 Lakh effortlessly."
        ),
    },
    {
        "slug": "pov_emergency_fund_layoff_survival",
        "title": "Friday 4 PM HR Call: 'Today Is Your Last Day' — Why 6 Months Cash Saved My Family! (POV)",
        "summary": (
            "Two colleagues get laid off the exact same Friday: Friend A has ₹45,000 EMI and ₹18,000 in bank — forced "
            "to borrow at 24% interest and accept a lowball job in panic; Friend B built a 6-month ₹3.5 Lakh liquid "
            "emergency fund — stays calm, preps 2 months, lands a 30% higher package!"
        ),
    },
]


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


def _heuristic_score(title: str, summary: str, keywords: tuple[str, ...] = AMAZING_KEYWORDS) -> float:
    blob = f"{title} {summary}".lower()
    score = 1.0
    for kw in keywords:
        if kw in blob:
            score += 1.4
    if 35 <= len(title) <= 130:
        score += 1.0
    if len(summary) > 100:
        score += 0.8
    return score


async def fetch_wikimedia_images(query: str, limit: int = 4) -> list[str]:
    """Fetch free public-domain / CC-licensed images from Wikimedia Commons."""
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
            "User-Agent": "QuantumFactsStudio/4.0 (https://quantumfacts.ddnsfree.com; admin@quantumfacts.ddnsfree.com) httpx"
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
    keywords: tuple[str, ...] = AMAZING_KEYWORDS,
) -> list[NewsStory]:
    covered_set = set(covered_hashes or [])
    blocked = [b.strip().lower() for b in blocked_keywords.split(",") if b.strip()]
    candidates: list[NewsStory] = []
    seen_hashes: set[str] = set()

    async with httpx.AsyncClient(
        timeout=15.0,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 (compatible; QuantumFactsStudio/4.0)"},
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
                        score=_heuristic_score(title, summary, keywords=keywords),
                    )
                    candidates.append(story)
            except Exception as exc:
                logger.warning("RSS feed failed (%s): %s", feed_url, exc)

    candidates.sort(key=lambda s: s.score, reverse=True)
    return candidates


def _pick_pov_story_seed(covered_hashes: list[str], blocked_keywords: str) -> NewsStory:
    covered_set = set(covered_hashes or [])
    blocked = [b.strip().lower() for b in blocked_keywords.split(",") if b.strip()]

    uncovered: list[dict[str, str]] = []
    for seed in POV_VIRAL_STORY_SEEDS:
        u_hash = compute_url_hash(f"pov://{seed['slug']}", seed["title"])
        blob = f"{seed['title']} {seed['summary']}".lower()
        if any(b in blob for b in blocked):
            continue
        if u_hash not in covered_set:
            uncovered.append({**seed, "url_hash": u_hash})

    if uncovered:
        # Pick among top 5 uncovered seeds for high-impact variety while still progressing through the library
        pick = random.choice(uncovered[: min(5, len(uncovered))])
    else:
        raw = random.choice(POV_VIRAL_STORY_SEEDS)
        pick = {**raw, "url_hash": compute_url_hash(f"pov://{raw['slug']}_v2", raw["title"])}

    return NewsStory(
        title=pick["title"],
        summary=pick["summary"],
        url=f"pov://{pick['slug']}",
        source="QuantumFacts POV Story Engine",
        url_hash=pick["url_hash"],
        image_urls=[],
        score=10.0,
    )


def _pick_genre_story_seed(
    genre_id: str,
    seeds: list[dict[str, str]],
    covered_hashes: list[str],
    blocked_keywords: str,
    episode_number: int = 0,
) -> NewsStory:
    covered_set = set(covered_hashes or [])
    blocked = [b.strip().lower() for b in blocked_keywords.split(",") if b.strip()]
    g = get_genre(genre_id)

    uncovered: list[dict[str, str]] = []
    for seed in seeds:
        u_hash = compute_url_hash(f"{genre_id}://{seed['slug']}", seed["title"])
        blob = f"{seed['title']} {seed['summary']}".lower()
        if any(b in blob for b in blocked):
            continue
        if u_hash not in covered_set:
            uncovered.append({**seed, "url_hash": u_hash})

    if uncovered:
        # Series genres progress in crisp curated order; non-series genres add light top-5 variety
        pick = uncovered[0] if g.get("is_series") else random.choice(uncovered[: min(5, len(uncovered))])
    else:
        idx = (max(1, episode_number) - 1) % len(seeds) if episode_number > 0 else random.randrange(len(seeds))
        raw = seeds[idx]
        part_tag = f"_ep{episode_number}" if episode_number > 0 else f"_v{random.randint(2, 99)}"
        pick = {**raw, "url_hash": compute_url_hash(f"{genre_id}://{raw['slug']}{part_tag}", raw["title"] + part_tag)}

    title = pick["title"]
    if g.get("is_series") and episode_number > 0 and f"part {episode_number}" not in title.lower():
        title = f"{title} - Part {episode_number}"

    return NewsStory(
        title=title,
        summary=pick["summary"],
        url=f"{genre_id}://{pick['slug']}",
        source=f"QuantumFacts {g['short_name']} Engine",
        url_hash=pick["url_hash"],
        image_urls=[],
        score=10.0,
    )


async def pick_best_story(
    *,
    rss_feeds: list[str],
    covered_hashes: list[str],
    blocked_keywords: str,
    custom_topic: str = "",
    content_mode: str = "pov_life_finance",
    episode_number: int = 0,
) -> NewsStory:
    g = get_genre(content_mode)
    if custom_topic.strip():
        clean_topic = custom_topic.strip()
        if g.get("is_series") and episode_number > 0 and f"part {episode_number}" not in clean_topic.lower():
            clean_topic_title = f"{clean_topic} - Part {episode_number}"
        else:
            clean_topic_title = clean_topic
        return NewsStory(
            title=clean_topic_title,
            summary=(
                f"Create an authentic, high-retention Tamil {g['name']} episode ({g['pipeline_kind']}) about: {clean_topic}. "
                f"Style context: {g['description']}"
            ),
            url="",
            source=f"Custom Topic ({g['short_name']})",
            url_hash=compute_url_hash(f"custom://{content_mode}/{episode_number}", clean_topic),
            image_urls=[],
            score=10.0,
        )

    # Curated Genre Seed Banks (Court Comedy, Everyday/Family Comedy, Christmas Stories, Christmas Info, Mystery, History, AI Tech!)
    if content_mode in GENRE_STORY_SEEDS:
        # AI & Tech can occasionally blend trending tech RSS if available, otherwise curated seeds
        return _pick_genre_story_seed(
            content_mode,
            GENRE_STORY_SEEDS[content_mode],
            covered_hashes,
            blocked_keywords,
            episode_number=episode_number,
        )

    # Default Flagship Mode: POV Life & Finance Stories
    if content_mode == "pov_life_finance":
        if rss_feeds and len(covered_hashes) % 4 == 3:
            fin_feeds = [f for f in rss_feeds if any(k in f.lower() for k in ("india", "finance", "business", "salary", "money"))] or rss_feeds
            candidates = await fetch_candidate_stories(
                rss_feeds=fin_feeds,
                covered_hashes=covered_hashes,
                blocked_keywords=blocked_keywords,
                keywords=FINANCE_KEYWORDS,
            )
            if candidates and candidates[0].score >= 3.0:
                best = candidates[0]
                best.summary = (
                    f"Turn this real trending Indian finance/economy update into a relatable middle-class Tamil POV "
                    f"story with concrete rupee math and life rules. News context: {best.title}. {best.summary}"
                )
                return best
        return _pick_pov_story_seed(covered_hashes, blocked_keywords)

    # World Amazing Science / Tech / Global News in Realistic Documentary Style
    candidates = await fetch_candidate_stories(
        rss_feeds=rss_feeds,
        covered_hashes=covered_hashes,
        blocked_keywords=blocked_keywords,
        keywords=AMAZING_KEYWORDS,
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
