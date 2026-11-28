# Anchor Presets

Default Tamil female anchor personas (`Priya`, `Ananya`, `Kavya`, `Meera`) are seeded automatically in SQLite (`data/studio.db`).

- If an anchor has no custom portrait URL, the worker automatically generates a high-resolution studio portrait using **Cloudflare Workers AI Free Flux** (or **Pollinations.ai** fallback).
- You can also upload a custom anchor portrait image directly in the Web Dashboard (**Tab 2: AI Tamil Anchors**), which saves it to `data/anchors/` and serves it to the GitHub Actions renderer.
