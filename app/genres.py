from __future__ import annotations

from typing import Any

# =============================================================================
# QuantumFacts Studio V13 — Understanding Things (3D Cutaway / Zero-to-Build)
# & Multi-Genre Knowledge Studio Registry
# =============================================================================

VISUAL_STYLES: dict[str, dict[str, str]] = {
    "animated_100": {
        "id": "animated_100",
        "label": "🎬 100% AI-Animated Cinema & 3D Motion (Free Kaggle GPU + HF ZeroGPU!)",
        "short_label": "100% AI-Animated",
        "description": "Every scene gets real AI motion animation (Priority 1: Free Kaggle Dual-T4 Wan 2.2 -> Priority 2: HF ZeroGPU Wan 2.2) with crisp FLUX-2-Klein-4B keyframes!",
    },
    "realistic_cinema": {
        "id": "realistic_cinema",
        "label": "3D Cutaway & Realistic 4K Cinema + AI Motion Clips (Recommended)",
        "short_label": "3D Cutaway + Cinema",
        "description": "Crisp 4K 3D Blender cutaway diagrams & checklists for How-It-Works genres, and ARRI 35mm realistic cinema for POV Finance, History, Mystery & Science — fast, reliable & $0.00/mo!",
    },
    "stylized_3d_cinema": {
        "id": "stylized_3d_cinema",
        "label": "Full 3D Explainer / Isometric Cutaway Animation",
        "short_label": "3D Cutaway Style",
        "description": "Clean stylized 3D CGI cutaway cross-sections, exploded mechanical views, bright daylight/studio lighting and gamified build checklists across episodes.",
    },
    "realistic_lipsync": {
        "id": "realistic_lipsync",
        "label": "Realistic Cinema + Character Lip-Sync (For Story/Mystery)",
        "short_label": "Realistic + Lip-Sync",
        "description": "Realistic live-action cinema framing plus talking-head lip-sync on character close-ups (ideal for Mystery & Story episodes).",
    },
}

EPISODE_FORMATS: dict[str, dict[str, Any]] = {
    "auto_by_genre": {
        "id": "auto_by_genre",
        "label": "Auto by Genre (3-5m 3D Build/Explainer • 8-10m Finance/History)",
        "description": "Matches viral 3-5 min pacing for Zero-to-Build 3D explainers & Mystery stories, and full 8-10 min 3-Act breakdowns for POV Finance, Science & History.",
    },
    "shorts_focused": {
        "id": "shorts_focused",
        "label": "Shorts Series Focus (45-60s Vertical Part 1, 2, 3...)",
        "description": "Prioritizes crisp vertical 9:16 3D cutaway & explainer Shorts ideal for rapid daily channel growth.",
    },
    "focused_3_4m": {
        "id": "focused_3_4m",
        "label": "Focused Episode (3-5 min Long + 55s Short)",
        "description": "Fast, tight 3-5 minute Zero-to-Build structure matching viral Tamil 3D engineering explainers.",
    },
    "deep_8_10m": {
        "id": "deep_8_10m",
        "label": "Deep Episode / Full Breakdown (8-10 min Long + 55s Short)",
        "description": "Full 3-Act deep-dive explanation unlocking YouTube mid-roll ads.",
    },
}

MIXER_MODES: dict[str, dict[str, str]] = {
    "round_robin": {
        "id": "round_robin",
        "label": "Auto-Mixer: Round-Robin Rotation",
        "description": "Rotates evenly through all checked genres in sequence (e.g. Machines 3D -> Home Things 3D -> How It's Made -> Human Body -> POV Finance...).",
    },
    "weighted_mix": {
        "id": "weighted_mix",
        "label": "Auto-Mixer: Weighted Priority Mix",
        "description": "Repeats higher-weight genres more often (e.g. boost Zero-to-Build Machines 3D to 3x!).",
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

# Distinct free Gemini TTS & Edge-TTS role mappings for multi-character Mystery/Story dramas
CHARACTER_VOICE_ROLES: dict[str, dict[str, str]] = {
    "elder_male": {
        "gemini_voice": "Charon",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "-2Hz",
        "edge_rate": "+2%",
        "direction": "Authoritative, warm senior South Indian Tamil male voice (Senior Mentor, Chief Engineer, Father) with calm wisdom and commanding timing",
    },
    "authority_male": {
        "gemini_voice": "Orus",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "+0Hz",
        "edge_rate": "+5%",
        "direction": "Crisp, clear everyday South Indian male voice (Inspector, Host, Lead Narrator) with natural conversational rhythm",
    },
    "cheeky_male": {
        "gemini_voice": "Puck",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "+2Hz",
        "edge_rate": "+8%",
        "direction": "Lively, curious, expressive young South Indian Tamil male voice (Curious Explorer, Engineer, Student) with sharp energetic timing",
    },
    "normal_male": {
        "gemini_voice": "Iapetus",
        "edge_voice": "ta-IN-ValluvarNeural",
        "edge_pitch": "+1Hz",
        "edge_rate": "+5%",
        "direction": "Friendly relatable everyday South Indian Tamil man speaking natural colloquial Tamil",
    },
    "warm_female": {
        "gemini_voice": "Aoede",
        "edge_voice": "ta-IN-PallaviNeural",
        "edge_pitch": "+0Hz",
        "edge_rate": "+4%",
        "direction": "Warm, expressive natural South Indian Tamil female voice (Storyteller, Analyst, Mentor) with genuine clarity",
    },
    "energetic_female": {
        "gemini_voice": "Zephyr",
        "edge_voice": "ta-IN-PallaviNeural",
        "edge_pitch": "+2Hz",
        "edge_rate": "+7%",
        "direction": "Bright, sharp, witty South Indian Tamil young female voice (Journalist, Researcher, Scientist) with lively inflection",
    },
}

# 9 Full Production Genres — Understanding Things 3D Cutaways + Finance, Science, History, Tech & Mystery!
GENRE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "how_machines_build_3d",
        "name": "Zero-to-Build 3D: Machines & Vehicles (மெஷின் & வண்டி Build)",
        "icon": "🔧",
        "short_name": "Machines 3D Build",
        "pipeline_kind": "how_it_works_3d",
        "multi_speaker": False,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": True,
        "default_weight": 3,
        "default_category_id": "28",
        "default_playlist_title": "Zero-to-Build 3D Machines & Vehicles in Tamil | QuantumFacts",
        "default_playlist_desc": "How giant machines & vehicles really work! Build Borewell Rigs, Cranes, Ships, Trains, Submarines & Power Plants from ZERO with 3D cross-sections in Tamil.",
        "bgm_mood": "epic_cinematic",
        "hashtags": "#WhatsInsideTamil #3DExplainerTamil #EngineeringTamil #HowItWorksTamil #ZeroToBuild #QuantumFacts",
        "visual_world_cue": (
            "Clean 3D CGI mechanical & geological cutaway animation in daylight South Indian outdoor yard or bright engineering studio: "
            "cobalt-blue and construction-yellow heavy machinery, brushed steel pipes, cross-section sliced earth strata (sandy clay to grey granite bedrock), "
            "exploded 3D pistons, gears, valves and hydraulic assemblies"
        ),
        "default_character_bible": (
            "Pure 3D cutaway machines, sliced geological soil/rock cross-sections, exploded metallic components, valves, turbines and vehicles — zero talking heads"
        ),
        "description": "Viral 'Zero-to-Build' 3D cutaway engineering explainers (Borewell Rig, Concrete Mixer, Cargo Ship, Power Plant, Tower Crane, Submarine, Vande Bharat) with problem -> fail -> fix build checklists!",
    },
    {
        "id": "whats_inside_home_3d",
        "name": "What's Inside Everyday Home Things (வீட்டுக்குள்ள என்ன இருக்கு? 3D)",
        "icon": "🏠",
        "short_name": "Home Things 3D",
        "pipeline_kind": "how_it_works_3d",
        "multi_speaker": False,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": True,
        "default_weight": 2,
        "default_category_id": "27",
        "default_playlist_title": "What's Inside Everyday Home Things (3D Tamil) | QuantumFacts",
        "default_playlist_desc": "Slice open everyday home appliances in 3D! Discover what's hidden inside Refrigerators, ACs, LPG Cylinders, Pressure Cookers, Smartphones, RO Purifiers & Induction Stoves.",
        "bgm_mood": "warm_pov",
        "hashtags": "#WhatsInsideTamil #HomeScienceTamil #HowThingsWorkTamil #3DCutaway #QuantumFacts",
        "visual_world_cue": (
            "Clean 3D CGI sliced cutaway of everyday home appliances & devices in a bright modern isometric cross-section: "
            "half-transparent outer shell exposing glowing copper cooling coils, blue/red airflow arrows, valves, circuit boards, induction coils and water filter membranes"
        ),
        "default_character_bible": (
            "Pure sliced 3D home appliances, transparent cutaway casings, glowing internal coils, pipes, pressure valves and micro-components — zero talking heads"
        ),
        "description": "Open up everyday objects in 3D cross-section — Fridge, AC, Gas Cylinder, Pressure Cooker, Washing Machine, Smartphone, RO Purifier & Induction Stove explained simply!",
    },
    {
        "id": "how_things_made_3d",
        "name": "How Things Are Made from Zero (எப்படி உருவாகுது? 3D Factory)",
        "icon": "🏭",
        "short_name": "How It's Made 3D",
        "pipeline_kind": "how_it_works_3d",
        "multi_speaker": False,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": True,
        "default_weight": 2,
        "default_category_id": "27",
        "default_playlist_title": "How Everyday Things Are Made from Zero (3D Tamil) | QuantumFacts",
        "default_playlist_desc": "Step-by-step 3D factory & mega-project explainers in Tamil: How ₹500 notes, Bio-CNG from waste, microchips from sand, artificial islands & drinking water from the sea are built!",
        "bgm_mood": "epic_cinematic",
        "hashtags": "#HowItsMadeTamil #Factory3DTamil #TamilExplainer #ScienceTamil #QuantumFacts",
        "visual_world_cue": (
            "Clean 3D CGI industrial factory process & mega-engineering diorama cutaway: "
            "conveyor belts, automated precision rollers, cleanroom silicon wafers, glowing blast furnaces, waste-to-CNG digesters, ocean dredging ships and bright sunlit cross-sections"
        ),
        "default_character_bible": (
            "Pure 3D industrial factory stages, isometric cross-sections, conveyor machines, precision rollers and step-by-step material transformations — zero talking heads"
        ),
        "description": "Fascinating Zero-to-Finish 3D manufacturing & mega-build journeys: ₹500 currency notes, Waste-to-Bus Bio-CNG plant, Sand-to-Microchip, Sea Desalination, Artificial Islands & Undersea Cables!",
    },
    {
        "id": "human_body_science_3d",
        "name": "Inside the Human Body & Everyday Science (உடம்பு & அறிவியல் 3D)",
        "icon": "🫀",
        "short_name": "Body & Science 3D",
        "pipeline_kind": "how_it_works_3d",
        "multi_speaker": False,
        "is_series": True,
        "default_episode_mode": "focused_3_4m",
        "default_enabled_in_mixer": True,
        "default_weight": 1,
        "default_category_id": "27",
        "default_playlist_title": "Inside the Human Body & Everyday Science 3D Tamil | QuantumFacts",
        "default_playlist_desc": "Journey inside the human body & everyday biology in clean 3D animation! How your Heart, Kidneys, Lungs, Brain, Stomach Acid, Painkillers & Immune System work.",
        "bgm_mood": "warm_pov",
        "hashtags": "#HumanBodyTamil #Medical3DTamil #BiologyTamil #ScienceExplainedTamil #QuantumFacts",
        "visual_world_cue": (
            "Clean educational 3D medical & biological cutaway visualization with bright clinical studio lighting: "
            "translucent anatomical cross-sections of heart valves, glowing oxygen bloodstreams, microscopic alveoli, kidney nephron filters, neural synapses and clean color-coded pathways"
        ),
        "default_character_bible": (
            "Pure clean educational 3D anatomical cross-sections, microscopic cellular visualizations and non-gory bright studio medical diagrams — zero talking heads"
        ),
        "description": "Clean educational 3D journeys inside the human body & everyday science: Heart 4-valve pump, How Painkillers find pain, Kidney 180L filter, Stomach Acid shield, Sleep Brain Detox & Eye Optics!",
    },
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
        "id": "tamil_history_biographies",
        "name": "Untold Tamil & World History / Ancient Engineering",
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
        "default_playlist_desc": "Cinematic realistic stories of ancient Tamil empires, Chola engineering marvels like Kallanai & Thanjavur, inspiring Indian scientists, and world history.",
        "bgm_mood": "epic_cinematic",
        "hashtags": "#TamilHistory #CholaHistory #Kallanai #UntoldHistoryTamil #QuantumFacts",
        "visual_world_cue": (
            "Epic realistic historical cinema reenactment shot on 35mm anamorphic lens, majestic ancient South Indian granite temples "
            "like Thanjavur at golden sunrise, ancient maritime wooden ships, vintage 1920s Indian university laboratories, rich authentic period textures"
        ),
        "default_character_bible": (
            "Authentic realistic period-accurate Tamil artisans, ancient scholars, pioneering Indian scientists, and everyday historical witnesses"
        ),
        "description": "Cinematic historical stories covering Chola architecture, Kallanai dam engineering, C.V. Raman, Ramanujan, Kalam & world legends.",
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
]

GENRE_BY_ID: dict[str, dict[str, Any]] = {g["id"]: g for g in GENRE_CATALOG}


def get_genre(genre_id: str | None) -> dict[str, Any]:
    return GENRE_BY_ID.get(str(genre_id or "").strip(), GENRE_BY_ID["how_machines_build_3d"])


def is_multi_speaker_genre(genre_id: str | None) -> bool:
    return bool(get_genre(genre_id).get("multi_speaker", False))


def get_effective_episode_format(genre_id: str | None, episode_format: str | None) -> str:
    fmt = str(episode_format or "auto_by_genre").strip()
    if fmt == "animated_short_100":
        return "shorts_focused"
    if fmt in ("focused_3_4m", "deep_8_10m", "shorts_focused"):
        return fmt
    return str(get_genre(genre_id).get("default_episode_mode", "deep_8_10m"))
