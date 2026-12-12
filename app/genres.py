from __future__ import annotations

from typing import Any

# =============================================================================
# QuantumFacts Studio V8 — Central Multi-Genre, Series & Visual Style Registry
# =============================================================================

VISUAL_STYLES: dict[str, dict[str, str]] = {
    "animated_100": {
        "id": "animated_100",
        "label": "🎬 100% AI-Animated Cinema (LongCat-Avatar-1.6 Full-Body + True Tamil Lip-Sync!)",
        "short_label": "100% AI-Animated Cinema",
        "description": "Every scene is 100% unified end-to-end audio-driven live-action AI cinema (Stage 0 RealVisXL Medium-Wide 3/4 Cinema Frames -> Stage 1 LongCat-Video-Avatar-1.6 INT8 8-Step + Whisper-Large Tamil speech sync on Lightning L40S — natural full-body acting, zero ping-pong, zero slides!).",
    },
    "realistic_cinema": {
        "id": "realistic_cinema",
        "label": "Realistic Tamil Cinema (Live-Action 4K + AI Motion Clips)",
        "short_label": "Realistic Cinema",
        "description": "Photorealistic ARRI 35mm live-action Tamil cinema framing across comedies, stories & facts (Court Comedy look) + AI motion clips.",
    },
    "realistic_lipsync": {
        "id": "realistic_lipsync",
        "label": "Realistic Cinema + Lip-Sync Close-Ups",
        "short_label": "Realistic + Lip-Sync",
        "description": "Realistic live-action cinema framing plus talking-head lip-sync on character close-ups.",
    },
    "stylized_3d_cinema": {
        "id": "stylized_3d_cinema",
        "label": "Consistent 3D Cinema Animation (Stylized Look)",
        "short_label": "3D Cinema",
        "description": "High-craft Pixar/3D cinema animated characters with rich warm lighting and super-consistent character design across episodes.",
    },
}

EPISODE_FORMATS: dict[str, dict[str, Any]] = {
    "auto_by_genre": {
        "id": "auto_by_genre",
        "label": "Auto by Genre (3-4m Comedy/Drama • 8-10m Finance/Info)",
        "description": "Matches reference Court Comedy (~3.5 min) for skits/dramas, and full 8-10 min 3-Act breakdowns for finance, facts & history.",
    },
    "shorts_focused": {
        "id": "shorts_focused",
        "label": "Shorts Series Focus (45-60s Vertical Part 1, 2, 3...)",
        "description": "Prioritizes crisp vertical 9:16 punchline episodes ideal for rapid daily series growth.",
    },
    "focused_3_4m": {
        "id": "focused_3_4m",
        "label": "Focused Episode (3-4 min Long + 50s Short)",
        "description": "Fast, tight 3-4 minute episode structure matching viral Tamil court comedy & short-film pacing.",
    },
    "deep_8_10m": {
        "id": "deep_8_10m",
        "label": "Deep Episode / Compilation (8-10 min Long + 55s Short)",
        "description": "Full 3-Act deep-dive or multi-act comedy/story compilation unlocking YouTube mid-roll ads.",
    },
}

MIXER_MODES: dict[str, dict[str, str]] = {
    "round_robin": {
        "id": "round_robin",
        "label": "Auto-Mixer: Round-Robin Rotation",
        "description": "Rotates evenly through all checked genres in sequence (e.g. Court Comedy -> Christmas Story -> POV Finance -> Christmas Info...).",
    },
    "weighted_mix": {
        "id": "weighted_mix",
        "label": "Auto-Mixer: Weighted Priority Mix",
        "description": "Repeats higher-weight genres more often (e.g. boost Christmas genres to 3x in December!).",
    },
    "random_mix": {
        "id": "random_mix",
        "label": "Auto-Mixer: Smart No-Repeat Shuffle",
        "description": "Randomly picks among checked genres without repeating the previous genre back-to-back.",
    },
    "single": {
        "id": "single",
        "label": "Single Fixed Genre (No Mixing)",
        "description": "Always runs the single default genre selected in Schedule settings.",
    },
}

# Distinct free Gemini TTS & Edge-TTS role mappings for multi-character realistic skits & dramas!
CHARACTER_VOICE_ROLES: dict[str, dict[str, str]] = {
    "elder_male": {
        "gemini_voice": "Charon",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "-2Hz",
        "edge_rate": "+2%",
        "direction": "Authoritative, warm senior South Indian Tamil male voice (Judge, Elder, Father, Senior Mentor) with calm wit and commanding timing",
    },
    "authority_male": {
        "gemini_voice": "Orus",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "+0Hz",
        "edge_rate": "+5%",
        "direction": "Crisp, clear everyday South Indian male voice (Policeman, Inspector, Boss, Lawyer, Narrator) with natural conversational rhythm",
    },
    "cheeky_male": {
        "gemini_voice": "Puck",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "+2Hz",
        "edge_rate": "+8%",
        "direction": "Lively, clever, expressive young South Indian Tamil male voice (Comedian, Accused, Clever Employee, Friend, Student) with sharp comic timing",
    },
    "normal_male": {
        "gemini_voice": "Iapetus",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "+1Hz",
        "edge_rate": "+5%",
        "direction": "Friendly relatable everyday South Indian Tamil man (Shopkeeper, Doctor, Tailor, Neighbor, Witness) speaking natural colloquial Tamil",
    },
    "warm_female": {
        "gemini_voice": "Aoede",
        "edge_voice": "ta-IN-PallaviNeural",
        "edge_pitch": "+0Hz",
        "edge_rate": "+4%",
        "direction": "Warm, expressive natural South Indian Tamil female voice (Mother, Wife, Nurse, Storyteller, Kind Stranger) with genuine emotion",
    },
    "energetic_female": {
        "gemini_voice": "Zephyr",
        "edge_voice": "ta-IN-PallaviNeural",
        "edge_pitch": "+2Hz",
        "edge_rate": "+7%",
        "direction": "Bright, sharp, witty South Indian Tamil young female voice (Lawyer, Teacher, Smart Daughter, Office Colleague) with lively inflection",
    },
}

# 10 Full Production Genres — ALL selectable in UI, ALL mixable, ALL playlist-mapped!
GENRE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "pov_life_finance",
        "name": "POV Life & Finance Stories",
        "icon": "💰",
        "short_name": "POV Finance",
        "pipeline_kind": "pov_narrative",
        "multi_speaker": False,
        "is_series": False,
        "default_episode_mode": "deep_8_10m",
        "default_enabled_in_mixer": True,
        "default_weight": 2,
        "default_category_id": "27",
        "default_playlist_title": "Tamil POV Life & Money Stories | QuantumFacts",
        "default_playlist_desc": "Relatable Tamil middle-class POV life, salary, savings, and smart financial wisdom stories.",
        "bgm_mood": "warm_pov",
        "hashtags": "#QuantumFacts #TamilFinance #POV #TamilStory #MoneyLessonsTamil",
        "visual_world_cue": (
            "Modern everyday South Indian Tamil Nadu & global metro settings (Chennai, Coimbatore, Tirunelveli, Dubai), "
            "natural daylight or warm golden hour, authentic everyday cotton shirts, polo tees and trousers"
        ),
        "default_character_bible": (
            "Karthik: 27-year-old South Indian Tamil man, warm brown skin, short neat black hair, light stubble, "
            "wearing a crisp sky-blue checkered cotton shirt and dark trousers. "
            "Arjun: 27-year-old Tamil friend, neat hair, wearing a warm mustard collared button shirt and silver wristwatch."
        ),
        "description": "Flagship relatable middle-class Tamil POV money, salary, career & life-economics stories with animated rupee charts.",
    },
    {
        "id": "tamil_court_comedy",
        "name": "Tamil Court Comedy Series (Unexpected தீர்ப்பு)",
        "icon": "⚖️",
        "short_name": "Court Comedy",
        "pipeline_kind": "comedy_skit",
        "multi_speaker": True,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": True,
        "default_weight": 2,
        "default_category_id": "23",
        "default_playlist_title": "Tamil Court Comedy Series - Unexpected Theerppu",
        "default_playlist_desc": "Hilarious Tamil courtroom siledai & kadi-joke comedy series featuring unforgettable surprise verdicts (Part 1, 2, 3...).",
        "bgm_mood": "comedy_jaunty",
        "hashtags": "#TamilCourtComedy #TamilComedy #SiledaiJokes #KadiJokes #AIComedyTamil #QuantumFacts",
        "visual_world_cue": (
            "Authentic warm wood-paneled Tamil Nadu district courtroom interior, carved teakwood judge bench with wooden gavel, "
            "soft warm cinematic overhead lighting, witnesses box, realistic South Indian facial expressions and gestures"
        ),
        "default_character_bible": (
            "Judge Sundaram: 55-year-old expressive South Indian Tamil judge, neat salt-and-pepper mustache, faint sandalwood tilak on forehead, "
            "wearing formal black judicial robe with white lawyer bands and gold wristwatch, seated at carved wooden courtroom bench with gavel. "
            "Constable Velu: 38-year-old mustachioed Tamil Nadu policeman in crisp khaki uniform and peaked cap standing beside witness box. "
            "Lawyer Meena: 31-year-old sharp South Indian female advocate in black coat and white neckband holding case file. "
            "Accused Mani: 28-year-old expressive young Tamil man with light beard in grey collared shirt making earnest comedic gestures."
        ),
        "description": "Fast-paced 4-character Tamil courtroom silēdai & kadijoke series with recurring Judge, Police, Lawyer & shocking twist verdicts (Part 1, 2, 3...).",
    },
    {
        "id": "tamil_everyday_comedy",
        "name": "Tamil Everyday Comedy Skits (Doctor, Office, Tailor, School)",
        "icon": "😂",
        "short_name": "Everyday Comedy",
        "pipeline_kind": "comedy_skit",
        "multi_speaker": True,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": True,
        "default_weight": 1,
        "default_category_id": "23",
        "default_playlist_title": "Tamil Everyday Comedy Skits - Doctor, Office & School",
        "default_playlist_desc": "Realistic Tamil comedy skits set in clinics, IT offices, tailor shops, schools, and local stores with clever wordplay twists.",
        "bgm_mood": "comedy_jaunty",
        "hashtags": "#TamilComedy #DoctorComedyTamil #OfficeComedyTamil #KadiJokes #TamilSkits #QuantumFacts",
        "visual_world_cue": (
            "Authentic colorful realistic Tamil Nadu everyday locations (neighbourhood doctor clinic, bustling Chennai IT office cubicle, "
            "traditional tailor shop with sewing machine, lively school classroom, local bakery or mobile shop), warm cinema film look"
        ),
        "default_character_bible": (
            "Senthil: 30-year-old witty South Indian Tamil man with expressive eyebrows, short black hair, wearing a light blue half-sleeve shirt. "
            "Murugan Sir: 48-year-old serious-looking Tamil senior professional (doctor coat / office manager shirt / master tailor tape around neck) with classic mustache and reading glasses. "
            "Divya: 28-year-old smart South Indian Tamil woman in neat pastel kurti with amused deadpan reactions."
        ),
        "description": "Realistic multi-character Tamil comedy series rotating across Doctor Clinic, IT Office, Tailor Shop, School & Local Store skits (Part 1, 2, 3...).",
    },
    {
        "id": "tamil_family_comedy",
        "name": "Tamil Family & Tea-Shop Comedy Series",
        "icon": "🏠",
        "short_name": "Family Comedy",
        "pipeline_kind": "comedy_skit",
        "multi_speaker": True,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": False,
        "default_weight": 1,
        "default_category_id": "23",
        "default_playlist_title": "Tamil Family & Tea-Shop Comedy Series",
        "default_playlist_desc": "Relatable Tamil family, husband-wife, father-son, and neighborhood tea-kadai comedy episodes packed with everyday humor.",
        "bgm_mood": "comedy_jaunty",
        "hashtags": "#TamilFamilyComedy #TeaKadaiComedy #TamilHumor #MiddleClassComedy #QuantumFacts",
        "visual_world_cue": (
            "Cozy sunlit Tamil Nadu middle-class home living room, veranda with steel filter coffee tumblers, or lively roadside Tamil tea shop "
            "with stainless steel boiler and wooden benches, natural warm daylight realistic cinematography"
        ),
        "default_character_bible": (
            "Appa Rajendran: 56-year-old expressive Tamil father with neat mustache, white cotton shirt and veshti, holding newspaper. "
            "Amma Lakshmi: 50-year-old warm witty Tamil mother in graceful cotton saree with sharp comic expressions. "
            "Praveen: 26-year-old energetic Tamil son in casual tee and jeans trying to outsmart his parents."
        ),
        "description": "Relatable South Indian household, husband-wife, parent-son & tea-shop bench comedy episodes with multi-speaker Tamil banter.",
    },
    {
        "id": "christmas_stories",
        "name": "Christmas Heartwarming & Miracle Stories",
        "icon": "🎄",
        "short_name": "Christmas Stories",
        "pipeline_kind": "story_drama",
        "multi_speaker": True,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": True,
        "default_weight": 2,
        "default_category_id": "24",
        "default_playlist_title": "Tamil Christmas Stories - Heartwarming & Miracle Tales",
        "default_playlist_desc": "Touching realistic Tamil Christmas Eve stories of kindness, family reunion, faith, and everyday miracles (Part 1, 2, 3...).",
        "bgm_mood": "christmas_warm",
        "hashtags": "#TamilChristmasStory #ChristmasStoriesTamil #ChristmasMiracle #Christmas2026 #QuantumFacts",
        "visual_world_cue": (
            "Warm magical December evening cinema lighting in South India & festive towns, glowing paper Christmas stars hanging on verandas, "
            "soft golden fairy lights, church bells and candlelit nativity glow, cozy bakeries, gentle winter night bokeh"
        ),
        "default_character_bible": (
            "Joseph: 46-year-old kind-hearted South Indian Tamil man with warm smile, gentle eyes, wearing a neat cream linen shirt and warm knit sweater. "
            "Mary: 40-year-old compassionate Tamil woman in soft festive maroon-gold cotton saree. "
            "Samuel: 10-year-old bright-eyed cheerful Tamil boy in cozy festive red sweater holding a glowing paper Christmas star."
        ),
        "description": "Emotional, cinematic realistic Tamil Christmas Eve tales of kindness, miracles, family warmth & hope with multi-speaker character voices.",
    },
    {
        "id": "christmas_info",
        "name": "Christmas Facts, History & Traditions Explained",
        "icon": "⭐",
        "short_name": "Christmas Info",
        "pipeline_kind": "documentary_info",
        "multi_speaker": False,
        "is_series": True,
        "default_episode_mode": "deep_8_10m",
        "default_enabled_in_mixer": True,
        "default_weight": 2,
        "default_category_id": "27",
        "default_playlist_title": "Christmas Facts, History & Traditions Explained in Tamil",
        "default_playlist_desc": "Fascinating real history, science, global traditions, and untold facts behind Christmas explained clearly in Tamil.",
        "bgm_mood": "christmas_warm",
        "hashtags": "#ChristmasFactsTamil #ChristmasHistory #TamilInfo #ChristmasTraditions #QuantumFacts",
        "visual_world_cue": (
            "Ultra-crisp 4K realistic National Geographic documentary cinema style, historic European winter streets, ancient Bethlehem starry night sky, "
            "glowing Tamil Nadu churches like San Thome & Velankanni lit up for Christmas, pine forests, candlelit libraries and festive markets"
        ),
        "default_character_bible": (
            "Realistic historical and modern human subjects from around the world and Tamil Nadu celebrating Christmas traditions, "
            "astronomers gazing at winter stars, artisans crafting wooden ornaments, and joyful families in warm candlelit scenes"
        ),
        "description": "Fascinating realistic Tamil documentaries on Christmas history, St. Nicholas, Star of Bethlehem science, 1914 Truce & global traditions.",
    },
    {
        "id": "world_amazing_realistic",
        "name": "Amazing World & Science Facts",
        "icon": "🌍",
        "short_name": "World Facts",
        "pipeline_kind": "documentary_info",
        "multi_speaker": False,
        "is_series": False,
        "default_episode_mode": "deep_8_10m",
        "default_enabled_in_mixer": False,
        "default_weight": 1,
        "default_category_id": "27",
        "default_playlist_title": "Amazing World & Science Facts in Tamil | QuantumFacts",
        "default_playlist_desc": "Mind-blowing global science breakthroughs, nature wonders, space discoveries, and engineering marvels explained in Tamil.",
        "bgm_mood": "epic_cinematic",
        "hashtags": "#TamilScience #AmazingFactsTamil #WorldFacts #SpaceTamil #QuantumFacts",
        "visual_world_cue": (
            "BBC Earth and IMAX 4K photorealistic documentary cinematography, breathtaking space vistas, deep ocean marvels, "
            "cutting-edge laboratories, mega-engineering bridges, natural dramatic sunlight"
        ),
        "default_character_bible": (
            "Realistic international and Indian scientists, explorers, and everyday observers experiencing awe-inspiring natural and scientific phenomena"
        ),
        "description": "High-resolution realistic documentaries exploring mind-blowing space, deep-ocean, engineering & world science discoveries.",
    },
    {
        "id": "tamil_mystery_thriller",
        "name": "Tamil Mystery & Plot-Twist Short Stories",
        "icon": "🕵️",
        "short_name": "Mystery Stories",
        "pipeline_kind": "story_drama",
        "multi_speaker": True,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": False,
        "default_weight": 1,
        "default_category_id": "24",
        "default_playlist_title": "Tamil Mystery & Plot-Twist Short Stories",
        "default_playlist_desc": "Gripping realistic Tamil suspense & detective mini-dramas with unpredictable twist endings (Part 1, 2, 3...).",
        "bgm_mood": "mystery_tension",
        "hashtags": "#TamilMystery #TamilThriller #SuspenseStoryTamil #PlotTwist #QuantumFacts",
        "visual_world_cue": (
            "Atmospheric Neo-Noir Tamil thriller cinema lighting, rain-slicked Chennai or hill-station streets at night, "
            "dim warm desk lamps, misty railway stations, antique mansions, dramatic shadows and realistic intense human expressions"
        ),
        "default_character_bible": (
            "Inspector Raghavan: 42-year-old sharp South Indian Tamil detective with intense observant eyes, neatly trimmed beard, "
            "wearing dark navy shirt with rolled sleeves and wristwatch. "
            "Anitha: 29-year-old composed Tamil forensic analyst/journalist in dark jacket holding a blank notebook."
        ),
        "description": "Realistic noir Tamil detective & suspense short stories with recurring Inspector Raghavan and jaw-dropping twist endings.",
    },
    {
        "id": "tamil_history_biographies",
        "name": "Untold Tamil & World History / Legends",
        "icon": "🏛️",
        "short_name": "History & Legends",
        "pipeline_kind": "documentary_info",
        "multi_speaker": False,
        "is_series": True,
        "default_episode_mode": "deep_8_10m",
        "default_enabled_in_mixer": False,
        "default_weight": 1,
        "default_category_id": "27",
        "default_playlist_title": "Untold Tamil & World History Stories | QuantumFacts",
        "default_playlist_desc": "Cinematic realistic stories of ancient Tamil empires, Chola marvels, inspiring Indian scientists, and forgotten world history.",
        "bgm_mood": "epic_cinematic",
        "hashtags": "#TamilHistory #CholaHistory #UntoldHistoryTamil #BiographiesTamil #QuantumFacts",
        "visual_world_cue": (
            "Epic realistic historical cinema reenactment shot on 35mm anamorphic lens, majestic ancient South Indian granite temples "
            "like Thanjavur at golden sunrise, ancient maritime wooden ships, vintage 1920s Indian university laboratories, rich authentic period textures"
        ),
        "default_character_bible": (
            "Authentic realistic period-accurate Tamil artisans, ancient scholars, pioneering Indian scientists, and everyday historical witnesses"
        ),
        "description": "Cinematic historical stories covering Chola architecture, Kallanai engineering, C.V. Raman, Ramanujan, Kalam & world legends.",
    },
    {
        "id": "ai_tech_future",
        "name": "AI, Tech & Future Explained",
        "icon": "🤖",
        "short_name": "AI & Tech",
        "pipeline_kind": "documentary_info",
        "multi_speaker": False,
        "is_series": False,
        "default_episode_mode": "deep_8_10m",
        "default_enabled_in_mixer": False,
        "default_weight": 1,
        "default_category_id": "28",
        "default_playlist_title": "AI, Tech & Future Explained in Tamil | QuantumFacts",
        "default_playlist_desc": "Practical realistic Tamil explainers on Artificial Intelligence, smartphones, future jobs, cyber safety & breakthrough gadgets.",
        "bgm_mood": "warm_pov",
        "hashtags": "#AITamil #TamilTech #FutureTech #TechExplainedTamil #QuantumFacts",
        "visual_world_cue": (
            "Crisp modern tech documentary cinematography, clean sunlit modern Indian startup workspace, sleek glowing hardware labs, "
            "autonomous EVs, robotics arms, everyday people using smart tech naturally in Bengaluru & Chennai"
        ),
        "default_character_bible": (
            "Vikram: 29-year-old modern South Indian tech engineer in charcoal crew-neck shirt working in a sunlit modern lab; "
            "Kavya: 27-year-old Tamil product designer testing future gadgets in natural light."
        ),
        "description": "Clear, realistic Tamil explainers on AI tools, future careers, cyber safety, robotics & breakthrough consumer tech.",
    },
]

GENRE_BY_ID: dict[str, dict[str, Any]] = {g["id"]: g for g in GENRE_CATALOG}


def get_genre(genre_id: str | None) -> dict[str, Any]:
    return GENRE_BY_ID.get(str(genre_id or "").strip(), GENRE_BY_ID["pov_life_finance"])


def is_multi_speaker_genre(genre_id: str | None) -> bool:
    return bool(get_genre(genre_id).get("multi_speaker", False))


def get_effective_episode_format(genre_id: str | None, episode_format: str | None) -> str:
    fmt = str(episode_format or "auto_by_genre").strip()
    if fmt == "animated_short_100":
        return "shorts_focused"
    if fmt in ("focused_3_4m", "deep_8_10m", "shorts_focused"):
        return fmt
    return str(get_genre(genre_id).get("default_episode_mode", "deep_8_10m"))
