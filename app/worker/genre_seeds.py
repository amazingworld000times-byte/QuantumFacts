from __future__ import annotations

# =============================================================================
# Curated Multi-Genre Seed Banks (Tamil Court Comedy, Everyday/Family Comedy,
# Christmas Stories, Christmas Info/History, Mystery, History & AI/Tech)
# =============================================================================

GENRE_STORY_SEEDS: dict[str, list[dict[str, str]]] = {
    "tamil_court_comedy": [
        {
            "slug": "court_stolen_chain_same_pawnshop",
            "title": "Unexpected Theerppu: Thief Pawns Stolen Gold at the SAME Pawnshop! (Tamil Court Comedy)",
            "summary": (
                "Constable Velu brings accused Mani to Judge Sundaram's courtroom: Mani stole a gold chain from a pawnshop "
                "and tried to pawn it back at the exact same counter! Mani insists 'Returning an item to the same shop isn't theft, "
                "it's express return delivery!' while Lawyer Meena exposes the pawnshop owner's shady fake bills (420 vs 916 hallmark). "
                "Judge delivers a jaw-dropping siledai verdict promising both 'free gold-rate hike and lifetime chains' — meaning 10 years in handcuffs!"
            ),
        },
        {
            "slug": "court_mango_tree_border_wifi",
            "title": "Unexpected Theerppu: Neighbour's Mango Branch & Free Wi-Fi War! (Tamil Court Comedy)",
            "summary": (
                "Two stubborn neighbours drag each other to Judge Sundaram: Neighbour A's mango tree drops mangoes into Neighbour B's yard, "
                "while Neighbour B's Wi-Fi signal crosses into Neighbour A's house! Lawyer Meena argues 'airspace tax' and Constable Velu "
                "accidentally admits he also uses the Wi-Fi on patrol. Judge's hilarious twist verdict swaps their bills and turns their own logic against both!"
            ),
        },
        {
            "slug": "court_3am_rooster_alarm_case",
            "title": "Unexpected Theerppu: 3 AM Rooster Crowing Noise Pollution Case! (Tamil Court Comedy)",
            "summary": (
                "An IT night-shift employee sues his neighbour's rooster for crowing at 3 AM before sunrise. The rooster owner proudly argues "
                "in court that his rooster follows 'US Eastern Time Zone' just like IT companies! Judge Sundaram grills both with razor-sharp Tamil wordplay "
                "and delivers a twist verdict involving a silent alarm clock and surprise community service."
            ),
        },
        {
            "slug": "court_tailor_pant_became_shorts",
            "title": "Unexpected Theerppu: Tailor Stitched Wedding Pants into Shorts! (Tamil Court Comedy)",
            "summary": (
                "A groom sues Master Tailor Mani because his costly wedding trousers came back knee-length! Mani defends himself with absurd "
                "logic: 'Summer heat in Chennai is 44 degrees, I upgraded it to AC-ventilation fashion for free!' Lawyer Meena cross-examines the measuring tape. "
                "Judge Sundaram delivers a twist verdict that leaves the entire courtroom roaring with laughter."
            ),
        },
        {
            "slug": "court_biryani_missing_leg_piece",
            "title": "Unexpected Theerppu: Missing Chicken Leg Piece in Online Biryani Order! (Tamil Court Comedy)",
            "summary": (
                "Customer drags a restaurant owner and delivery boy to court over a 'Special Chicken Biryani' that had only 2 boiled eggs and rice. "
                "The delivery boy argues the bike jumped a speed-breaker so hard the chicken flew away, while the hotel owner calls it 'Diet Invisible Chicken'! "
                "Judge Sundaram hands down an unforgettable surprise food-test verdict."
            ),
        },
        {
            "slug": "court_barber_too_short_haircut",
            "title": "Unexpected Theerppu: 'Just Trim 1 Inch' Became Full Bald Head! (Tamil Court Comedy)",
            "summary": (
                "A groom-to-be sues his neighbourhood barber after asking for a light trim before his engagement and walking out looking like a shiny coconut. "
                "Barber argues in Judge Sundaram's court: 'Your honour, his photo will glow with natural sunlight reflection—no ring light needed!' "
                "Judge delivers a hilarious mirror-justice twist verdict."
            ),
        },
        {
            "slug": "court_smart_tv_witness_alibi",
            "title": "Unexpected Theerppu: Smart Speaker Accidentally Becomes Star Witness! (Tamil Court Comedy)",
            "summary": (
                "Accused Mani claims he was innocently sleeping at 11 PM when his neighbour's scooter disappeared — until Constable Velu plays "
                "his own phone voice-assistant history in court asking 'Hey assistant, how to start scooter without key?' "
                "Mani tries to claim it was for a 'science project.' Judge Sundaram delivers a priceless tech-pun verdict!"
            ),
        },
        {
            "slug": "court_astrologer_wrong_lottery_case",
            "title": "Unexpected Theerppu: Customer Sues Astrologer for 'Guaranteed Crorepati' Prediction! (Tamil Court Comedy)",
            "summary": (
                "A man sues a local astrologer who promised he would touch ₹10 Lakh within 7 days — he got robbed of ₹10,000 instead! "
                "The astrologer argues with smooth siledai: 'I said money will move fast in your horoscope, I never specified incoming or outgoing!' "
                "Judge Sundaram tests the astrologer's future-sight on his own fine in a side-splitting finale."
            ),
        },
        {
            "slug": "court_unlimited_sambar_hotel_fight",
            "title": "Unexpected Theerppu: 'Unlimited Sambar' Restaurant Bucket Dispute! (Tamil Court Comedy)",
            "summary": (
                "A customer bought ONE ₹20 idli at an 'Unlimited Sambar' mess and then brought a 5-litre steel tiffin carrier to take sambar home! "
                "Hotel owner sues him; customer quotes the signboard wording word-for-word in Judge Sundaram's court. "
                "Judge's twist verdict turns 'unlimited' into the funniest courtroom twist ever."
            ),
        },
        {
            "slug": "court_helmet_for_wig_traffic_case",
            "title": "Unexpected Theerppu: Rider Argues His Thick Wig Counts as a Helmet! (Tamil Court Comedy)",
            "summary": (
                "Constable Velu fines a scooter rider for not wearing a helmet. The rider insists in court that his imported ₹15,000 thick curly wig "
                "has 'double-cushion shock absorption'! Lawyer Meena and Judge Sundaram run a hilarious verbal coconut-drop test and deliver a classic twist verdict."
            ),
        },
    ],
    "tamil_everyday_comedy": [
        {
            "slug": "everyday_doctor_google_patient",
            "title": "Doctor vs Google-Search Patient — Hilarious Tamil Clinic Comedy!",
            "summary": (
                "Patient Senthil walks into Dr. Murugan's clinic with a mild sneeze but brings a 12-page Google printout diagnosing himself with 4 rare diseases! "
                "Every question Dr. Murugan asks gets answered with bizarre siledai puns until the Doctor writes the funniest 'Wi-Fi-free' prescription ever."
            ),
        },
        {
            "slug": "everyday_it_boss_leave_excuse",
            "title": "IT Manager vs Employee's 1000-IQ Leave Excuse — Tamil Office Comedy!",
            "summary": (
                "Employee Senthil asks strict IT Manager Murugan Sir for Monday leave using a chain of hilarious excuses (grandmother's Wi-Fi wedding, "
                "pet fish's fever, Mars retrograde). Colleague Divya watches in disbelief as the Boss springs an unexpected work-from-home counter-twist!"
            ),
        },
        {
            "slug": "everyday_school_exam_viva_comedy",
            "title": "Strict Teacher vs Backbench Student Oral Exam — Tamil School Comedy!",
            "summary": (
                "During an oral science & history viva, clever student Senthil answers every tough question from Murugan Sir with outrageously literal "
                "Tamil wordplay ('Where was the declaration signed?' -> 'At the bottom of the page, Sir!'). Ends with a brilliant unexpected comeback."
            ),
        },
        {
            "slug": "everyday_mobile_repair_shop_comedy",
            "title": "Phone Fell in Sambar Bowl — Tamil Mobile Repair Shop Comedy!",
            "summary": (
                "Customer brings a phone soaked in hot hotel sambar to Murugan's mobile repair shop and complains 'Ever since yesterday, my phone only recommends food videos!' "
                "Technician and customer trade rapid-fire Tamil tech puns leading to a laugh-out-loud repair bill twist."
            ),
        },
        {
            "slug": "everyday_gym_trainer_day_one",
            "title": "Day 1 Gym Joining vs Biryani Lover — Tamil Gym Comedy!",
            "summary": (
                "Senthil joins a gym on Monday morning declaring he wants a 6-pack before his cousin's wedding on Sunday! "
                "Strict Trainer Murugan tries explaining calories while Senthil counts 'lifting mutton biryani spoon' as bicep curls — culminating in a hilarious membership twist."
            ),
        },
        {
            "slug": "everyday_bank_counter_lunch_time",
            "title": "'Come After Lunch' Bank Counter Loop — Tamil Everyday Comedy!",
            "summary": (
                "Senthil visits a bank at 11:30 AM to update his passbook and gets bounced between Counter 1, Counter 4, and 'Server Down / Lunch Time' "
                "with absurdly polite Tamil bureaucratic humour, until Divya reveals a twist that makes the manager himself sprint!"
            ),
        },
        {
            "slug": "everyday_driving_school_instructor",
            "title": "First-Time Car Learner vs Panicking Driving Instructor — Tamil Comedy!",
            "summary": (
                "Learner Senthil confuses the horn, wiper, and brake on a busy Tamil Nadu street while Master Murugan prays with both hands on the dashboard! "
                "Senthil's calm literal answers to every driving instruction build up to an unforgettable parking-test punchline."
            ),
        },
        {
            "slug": "everyday_restaurant_fancy_menu",
            "title": "5-Star Fancy Menu vs Local Tamil Uncle — Hotel Comedy!",
            "summary": (
                "Murugan Sir takes his family to a posh café where plain dosa is named 'Artisanal Fermented Rice Crepe ₹499' and water is 'Himalayan Mist ₹180.' "
                "Waiter Senthil's poetic explanations clash with Murugan's blunt Tamil logic in a hilarious bill-splitting twist."
            ),
        },
    ],
    "tamil_family_comedy": [
        {
            "slug": "family_tv_remote_cricket_vs_serial",
            "title": "8 PM Battle: IPL Final vs Mega Serial Climax — Tamil Family Comedy!",
            "summary": (
                "At 8:00 PM sharp, Appa Rajendran and Son Praveen need the TV for the last over of India's match, while Amma Lakshmi refuses to miss her serial's "
                "200th dramatic zoom-in twist! The whole house launches secret negotiations over the remote until a hilarious power-cut twist unites everyone."
            ),
        },
        {
            "slug": "family_tea_shop_expert_uncles",
            "title": "Morning Tea Kadai World-Expert Uncles — Tamil Tea-Shop Comedy!",
            "summary": (
                "At 7 AM at Annachi's tea shop, two uncles solve cricket selection, NASA rocket launches, and world economics over two ₹12 teas — "
                "while forgetting their own wives' grocery list! Pure gold colloquial Tamil tea-bench banter with a sharp twist ending."
            ),
        },
        {
            "slug": "family_son_salary_vs_neighbours_son",
            "title": "Appa's 'Sharma/Neighbour Son' Comparison Backfires — Tamil Family Comedy!",
            "summary": (
                "Appa Rajendran keeps praising the neighbour's son for waking up at 5 AM and buying a car, until Praveen flips the exact same comparison logic "
                "onto the neighbour's father's morning habits! Amma Lakshmi acts as hilarious referee in a classic middle-class Tamil living room clash."
            ),
        },
        {
            "slug": "family_relatives_surprise_visit_clean",
            "title": "10-Minute Warning: Strict Aunt Visiting Home! — Tamil Family Comedy!",
            "summary": (
                "Amma gets a call that ultra-neat Aunt is arriving in 10 minutes while the living room looks like a cyclone hit! "
                "Appa and Praveen execute an Olympic-level stuffing-everything-under-the-sofa operation — until the sofa betrays them at the worst moment."
            ),
        },
        {
            "slug": "family_wedding_gold_gift_notebook",
            "title": "Appa's Secret 1998 Moi-Panam Wedding Notebook — Tamil Family Comedy!",
            "summary": (
                "Before attending a cousin's wedding, Appa Rajendran opens his legendary 25-year-old ledger calculating exact moi-panam inflation down to ₹1! "
                "Amma and Praveen hilariously debate modern UPI vs crisp ₹501 envelope etiquette with a heartwarming funny punchline."
            ),
        },
        {
            "slug": "family_online_sale_delivery_boxes",
            "title": "Midnight Festival Sale vs Appa's Budget Audit — Tamil Family Comedy!",
            "summary": (
                "Seven mysterious delivery boxes arrive on Sunday morning while Appa Rajendran demands an official courtroom-style family audit! "
                "Amma and Praveen use classic '70% discount means we actually SAVED money' math — until Appa's own secret order arrives last!"
            ),
        },
    ],
    "christmas_stories": [
        {
            "slug": "xmas_story_midnight_bakery_miracle",
            "title": "December 24 Midnight Bakery — The Unforgettable Tamil Christmas Miracle Story",
            "summary": (
                "On a rainy December 24 night in Chennai, elderly baker Joseph has only one unsold plum cake left and barely enough rent money. "
                "When a shivering young boy Samuel peeks through the glass wanting a small piece for his sick mother, Joseph gifts him the entire cake and warm bread. "
                "What happens the next Christmas morning brings tears of joy and proves kindness always returns multiplied."
            ),
        },
        {
            "slug": "xmas_story_auto_driver_secret_santa",
            "title": "The Auto Driver's ₹500 Secret Santa — Heartwarming Tamil Christmas Story",
            "summary": (
                "All December, a humble Tamil auto driver saves ₹20 coins from every ride in a small tin box while passengers rush past chasing luxury gifts. "
                "On Christmas Eve, he surprises a quiet children's home with glowing paper stars, new slippers, and hot sweet cakes — and an unexpected passenger recognizes him years later."
            ),
        },
        {
            "slug": "xmas_story_estranged_father_son_star",
            "title": "The Paper Christmas Star That Reunited Father & Son After 7 Years (Tamil Story)",
            "summary": (
                "After a painful misunderstanding 7 years ago, a young engineer stops visiting his hometown. Every December, his ageing father still hangs "
                "two glowing handmade paper stars on the veranda hoping his son will see the light from the bus stop. A snowy/rainy Christmas Eve bus journey heals everything."
            ),
        },
        {
            "slug": "xmas_story_20_year_old_christmas_letter",
            "title": "The 20-Year-Old Undelivered Christmas Letter — Emotional Tamil Christmas Story",
            "summary": (
                "While renovating an old small-town Tamil Nadu post office in December, a young postman discovers a yellowed Christmas card stamped 2006 "
                "that slipped behind a wooden shelf. Determined to deliver it before midnight on December 24, his search uncovers a deeply moving family secret."
            ),
        },
        {
            "slug": "xmas_story_hospital_night_shift_nurse",
            "title": "Christmas Eve in Ward 4 — The Night-Shift Nurse's Quiet Miracle (Tamil Story)",
            "summary": (
                "Nurse Mary has to work the lonely Christmas Eve night shift away from her own child, caring for a grumpy elderly patient with no visitors. "
                "With a tiny paper star, warm carol hum, and genuine patience, she melts his decades-old heartbreak and receives an unforgettable Christmas blessing."
            ),
        },
        {
            "slug": "xmas_story_poor_tailor_warm_coat",
            "title": "The Village Tailor's Last Stitch Before Midnight — Tamil Christmas Tale",
            "summary": (
                "A kind elderly tailor in a misty hill town stays awake late on December 24 mending clothes for neighbours who couldn't afford new Christmas dresses, "
                "leaving nothing sewn for his own grandson. An unexpected midnight knock brings the warmest village surprise of his life."
            ),
        },
        {
            "slug": "xmas_story_lost_wallet_christmas_eve",
            "title": "₹18,000 Lost Wallet on December 24 — Honest Boy's Christmas Miracle (Tamil Story)",
            "summary": (
                "A teenage newspaper delivery boy struggling to buy Christmas clothes finds a thick wallet with ₹18,000 cash and a hospital discharge slip near the church gate. "
                "Choosing honesty over temptation on Christmas Eve changes both families' lives forever."
            ),
        },
        {
            "slug": "xmas_story_two_rival_shopkeepers_feast",
            "title": "Two Rival Shopkeepers & One Christmas Bell — Heartwarming Tamil Story",
            "summary": (
                "For 10 years, two neighbouring bakery and flower shop owners on a busy South Indian bazaar street refused to speak. "
                "When a sudden Christmas Eve storm ruins one shop's awning and orders, the rival's quiet midnight rescue turns bitter enemies into lifelong brothers."
            ),
        },
        {
            "slug": "xmas_story_lonely_grandma_carol_choir",
            "title": "The Dark House on Star Street — How Christmas Carols Changed One Life (Tamil Story)",
            "summary": (
                "Every house on the street sparkles with Christmas lights except one dark veranda where a lonely retired teacher lives alone. "
                "Young boy Samuel convinces the neighbourhood kids to sing their very first carol at her gate, lighting up a heart that had been silent for years."
            ),
        },
        {
            "slug": "xmas_story_fishermens_christmas_lighthouse",
            "title": "Stormy Christmas Eve at the Coast — The Lighthouse Prayer Miracle (Tamil Story)",
            "summary": (
                "On a rough December night along the Tamil Nadu coast, fishermen lose sight of the shore in heavy rain and fog. "
                "The entire coastal village gathers holding lanterns and glowing church stars along the beach, guiding every boat safely home for Christmas dawn."
            ),
        },
    ],
    "christmas_info": [
        {
            "slug": "xmas_info_true_history_st_nicholas_santa",
            "title": "Santa Claus Unmaiyil Yaar? The Shocking Real History of St. Nicholas Explained in Tamil!",
            "summary": (
                "Explore the fascinating true 4th-century history of Saint Nicholas of Myra (modern Turkey) — a real generous bishop who secretly tossed gold "
                "through windows to save poor daughters — and how Dutch 'Sinterklaas', Victorian poems, and 1930s red-coat art shaped modern Santa Claus."
            ),
        },
        {
            "slug": "xmas_info_why_december_25_history",
            "title": "Why Is Christmas Celebrated on December 25th? Real History & Astronomy Explained in Tamil!",
            "summary": (
                "Uncover the real historical records behind December 25: ancient Roman calendars, the Winter Solstice shift when daylight starts growing longer again, "
                "the first recorded 336 AD celebration in Rome, and why Eastern Orthodox churches celebrate on January 7!"
            ),
        },
        {
            "slug": "xmas_info_star_of_bethlehem_science",
            "title": "Star of Bethlehem — Was It a Supernova, Comet, or Rare Planetary Conjunction? (Tamil Science)",
            "summary": (
                "Dive into real astronomy & Kepler's calculations: how modern astronomers analyzed ancient Babylonian & Chinese sky records from 7 BC to 2 BC — "
                "examining the rare triple conjunction of Jupiter & Saturn, Venus-Jupiter alignment, and ancient comets."
            ),
        },
        {
            "slug": "xmas_info_1914_christmas_truce_ww1",
            "title": "The 1914 Christmas Truce — When Enemy Soldiers Stopped World War I to Play Football! (Tamil)",
            "summary": (
                "One of history's most astonishing true events: on December 24, 1914, amidst freezing trenches, German and British soldiers began singing 'Silent Night' "
                "across No Man's Land, laid down weapons, shared food, and played football together on Christmas Day."
            ),
        },
        {
            "slug": "xmas_info_christmas_tree_origin_story",
            "title": "How Did the Christmas Tree Tradition Begin? 500-Year Real History Explained in Tamil!",
            "summary": (
                "From ancient evergreen winter symbols to 16th-century Germany's paradise trees decorated with apples and candles, to Queen Victoria & Prince Albert's "
                "1848 newspaper illustration that sparked a worldwide tradition — plus how electric fairy lights were invented in 1882!"
            ),
        },
        {
            "slug": "xmas_info_tamil_nadu_christmas_heritage",
            "title": "Christmas in Tamil Nadu — 500+ Years of History: San Thome, Velankanni & Paper Stars Explained!",
            "summary": (
                "Celebrate the rich cultural history of Christmas across Tamil Nadu and South India: St. Thomas legacy at San Thome Basilica in Chennai, "
                "Velankanni coastal celebrations, glowing bamboo paper stars, midnight carol rounds, and traditional Tamil Christmas plum cake & kuswar sweets."
            ),
        },
        {
            "slug": "xmas_info_10_unique_world_traditions",
            "title": "10 Surprising Christmas Traditions Around the World You Won't Believe! (Tamil Info)",
            "summary": (
                "Take a global cinema tour of fascinating Christmas customs: Japan's famous Christmas Eve fried chicken bookings, Venezuela's roller-skating to church, "
                "Philippines' Giant Lantern Festival, Iceland's Yule Book Flood (gifting books on Dec 24), Australia's summer beach Christmas, and Norway's hidden brooms!"
            ),
        },
        {
            "slug": "xmas_info_story_behind_silent_night_carols",
            "title": "How a Broken Church Organ Created 'Silent Night' — Untold Stories of Famous Christmas Carols!",
            "summary": (
                "The true 1818 Austrian village story where a broken pipe organ forced a young priest and schoolteacher to compose 'Silent Night' for guitar in a few hours — "
                "plus the surprising true origins of 'Jingle Bells' (originally written for Thanksgiving!) and 'We Wish You a Merry Christmas'."
            ),
        },
        {
            "slug": "xmas_info_hidden_meaning_christmas_symbols",
            "title": "Why Red & Green? Hidden Meaning Behind Christmas Stars, Bells, Wreaths & Candy Canes! (Tamil)",
            "summary": (
                "Decode the real history and symbolism of every iconic Christmas visual: evergreen wreaths, red holly berries, church bells, stockings by the fireplace, "
                "gifting traditions, and how the J-shaped peppermint candy cane evolved over 350 years."
            ),
        },
        {
            "slug": "xmas_info_christmas_economics_global_impact",
            "title": "The Hidden Economics of Christmas — How December Moves Billions Across the World! (Tamil)",
            "summary": (
                "Mind-blowing real facts on the global December economy: how small artisans in India & China craft billions of lights and stars, why bakeries soak plum-cake "
                "fruits months ahead, winter travel peaks, and charity giving surges worldwide every December."
            ),
        },
    ],
    "tamil_mystery_thriller": [
        {
            "slug": "mystery_locked_clock_mansion",
            "title": "The Stopped Clock at 11:47 PM — Inspector Raghavan's Sharpest Tamil Mystery!",
            "summary": (
                "A priceless heirloom emerald vanishes from a locked hillside bungalow in Ooty during a thunderstorm — every guest has a solid alibi until "
                "Inspector Raghavan notices why the antique wall clock stopped 13 minutes early and exposes a brilliant acoustic trick."
            ),
        },
        {
            "slug": "mystery_platform_4_midnight_train",
            "title": "The Passenger Who Never Boarded Train 12637 — Tamil Suspense Short Story",
            "summary": (
                "A sealed briefcase is left with a station tea seller at Egmore Platform 4 by a nervous stranger who vanishes into the mist. "
                "Inspector Raghavan and analyst Anitha follow three tiny clues on a torn train ticket to an unexpected twist ending."
            ),
        },
        {
            "slug": "mystery_duplicate_signature_bank_vault",
            "title": "The Twin Signature Vault Mystery — Gripping Tamil Detective Thriller",
            "summary": (
                "₹40 Lakh is withdrawn from a quiet Madurai trust account using a flawless signature while the trustee was 500 km away. "
                "Inspector Raghavan spots one microscopic left-hand ink smudge that blows the entire conspiracy wide open."
            ),
        },
        {
            "slug": "mystery_lighthouse_missing_diary",
            "title": "The Coded Lighthouse Logbook — Tamil Coastal Mystery Story",
            "summary": (
                "A retired lighthouse keeper leaves behind a diary filled with strange tide numbers that don't match ocean records. "
                "When his granddaughter seeks Inspector Raghavan's help, decoding the numbers uncovers a hidden 40-year treasure of truth."
            ),
        },
        {
            "slug": "mystery_silent_witness_smartwatch",
            "title": "The Smartwatch Heartbeat Clue — Modern Chennai Detective Mystery (Tamil)",
            "summary": (
                "A tech founder's sudden disappearance from a locked high-rise office looks like voluntary escape — until Anitha checks his synced fitness step count "
                "and elevator floor timestamps, revealing the culprit was standing right beside them the entire time!"
            ),
        },
        {
            "slug": "mystery_rainy_bookstore_cipher",
            "title": "The Secret Message Inside a Used Bookshop Novel — Tamil Suspense Story",
            "summary": (
                "A college student buys a vintage Tamil novel in Triplicane and finds underlined letters spelling a warning with tomorrow's date. "
                "Inspector Raghavan races the clock to stop a clever heist with a jaw-dropping final twist."
            ),
        },
    ],
    "tamil_history_biographies": [
        {
            "slug": "history_brihadeeswarar_80_ton_stone",
            "title": "How Raja Raja Cholan Lifted an 80-Ton Granite Stone 216 Feet High in 1010 AD! (Tamil History)",
            "summary": (
                "Step back 1,000 years to Thanjavur: explore the breathtaking engineering genius of Brihadeeswarar Temple — zero mortar interlocking granite, "
                "earthquake resistance, precision acoustics, and the legendary ramp engineering that still amazes modern architects."
            ),
        },
        {
            "slug": "history_kallanai_2000_year_dam",
            "title": "Kallanai (Grand Anicut) — How Karikala Cholan Built a 2,000-Year-Old Unbreakable Dam! (Tamil)",
            "summary": (
                "Discover the fluid-dynamics brilliance of Kallanai across the Kaveri river: how ancient Tamil engineers sank boulders into shifting river sand "
                "so water pressure locked the foundation tighter, later inspiring Sir Arthur Cotton's modern Indian dams."
            ),
        },
        {
            "slug": "history_cv_raman_200_rupee_nobel",
            "title": "₹200 Equipment -> Nobel Prize! The Incredible True Story of Sir C.V. Raman (Tamil)",
            "summary": (
                "On a 1921 ship voyage across the Mediterranean, a simple question — 'Why is the deep sea blue?' — sparked Sir C.V. Raman's revolutionary discovery "
                "in a modest Kolkata lab using ₹200 of mirrors and prisms, making him Asia's first Physics Nobel laureate!"
            ),
        },
        {
            "slug": "history_ramanujan_lost_notebook",
            "title": "From Kumbakonam Slate to Cambridge Genius — The Untold Story of Srinivasa Ramanujan (Tamil)",
            "summary": (
                "How a self-taught Tamil clerk writing formulas on a chalk slate mailed a 9-page letter to G.H. Hardy in 1913, transforming modern mathematics, "
                "black-hole physics, and cryptography 100 years after his notebooks were written."
            ),
        },
        {
            "slug": "history_apj_abdul_kalam_rameswaram_wings",
            "title": "Rameswaram Newspaper Boy to Missile Man of India — Dr. A.P.J. Abdul Kalam's Real Journey!",
            "summary": (
                "Follow young Abdul Kalam catching bundled newspapers tossed from the moving Dhanushkodi train at 5 AM, overcoming early SLV-3 failure with "
                "Satish Dhawan's legendary leadership lesson, and inspiring millions of Indian students forever."
            ),
        },
        {
            "slug": "history_chola_maritime_navy_empire",
            "title": "When the Tamil Chola Navy Ruled the Indian Ocean — Forgotten Maritime Superpower! (Tamil)",
            "summary": (
                "Uncover Rajendra Cholan's 1025 AD ocean expedition across Southeast Asia: monsoon wind navigation, bronze shipbuilding, guild trade networks "
                "reaching Sumatra and China, and Tamil inscriptions still standing across Asia today."
            ),
        },
    ],
    "ai_tech_future": [
        {
            "slug": "tech_how_ai_actually_thinks_simple",
            "title": "AI Unmaiyil Epdi Yosikkudhu? Inside LLMs Explained in Super Simple Tamil!",
            "summary": (
                "Demystify Artificial Intelligence without jargon: tokens, neural weights, why AI hallucinates, and how everyday Indians can use free AI tools "
                "smartly for learning, coding, business, and saving 10 hours a week."
            ),
        },
        {
            "slug": "tech_upi_how_0_second_payment_works",
            "title": "₹10 Tea UPI Scan -> 1 Second-la Epdi Bank-ku Pogudhu? Hidden Tech Behind India's UPI! (Tamil)",
            "summary": (
                "Trace the exact millisecond journey of a ₹10 Tamil Nadu tea-shop QR scan through NPCI switches, encryption keys, zero-MDR rails, "
                "and why global countries are now adopting India's digital payment architecture."
            ),
        },
        {
            "slug": "tech_cyber_scam_shield_2026",
            "title": "Digital Arrest, Fake AI Voice & OTP Scams — 7 Cyber Safety Rules Every Tamil Family Must Know!",
            "summary": (
                "Break down how modern AI voice-cloning scams, fake courier links, and screen-sharing traps fool even educated professionals — "
                "and teach 7 crystal-clear family safety rules to protect parents' savings forever."
            ),
        },
        {
            "slug": "tech_solid_state_batteries_ev_future",
            "title": "5-Minute Charge, 1000 km Range! Are Solid-State Batteries About to Change Cars & Phones Forever?",
            "summary": (
                "Explain how lithium-ion batteries work, why they degrade and heat up, and how breakthrough solid-state and sodium-ion batteries "
                "will reshape electric two-wheelers, cars, and smartphones over the next 5 years."
            ),
        },
        {
            "slug": "tech_ai_jobs_future_skills_india",
            "title": "Will AI Replace IT Jobs? 5 High-Demand Skills That Will Grow 10x in the AI Era! (Tamil)",
            "summary": (
                "Cut through fear-mongering with real industry truth: which repetitive coding/support tasks AI automates today, which human-plus-AI roles "
                "are exploding in salary, and a practical 90-day upskilling roadmap for Tamil students and engineers."
            ),
        },
        {
            "slug": "tech_undersea_internet_cables_secret",
            "title": "99% of Your Internet Travels Under the Deep Ocean! Secret Subsea Cables Explained in Tamil!",
            "summary": (
                "Most people think the internet comes from satellites — in reality, hair-thin fiber optic cables buried 8 km beneath the ocean floor "
                "(including major landing stations right in Chennai!) carry 99% of global data at near light speed."
            ),
        },
    ],
}
