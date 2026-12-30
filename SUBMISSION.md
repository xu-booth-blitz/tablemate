# Hack-mas submission drafts — Tablemate 餐桌小管家

> Drafts only. Nothing here has been published. Fill in the repo/demo
> links after deployment, and get the owner's sign-off before posting.

## One/two-sentence description (for the submission form)

Tablemate is a personal agent for a tableware seller that lives on a
Fly.io Sprite in an ugly Christmas sweater: give it a product and it
drafts a bilingual listing, prices it with the margin math shown, writes
a Xiaohongshu seeding note, and files the draft in GitHub through a
Sprites connector — the GitHub credential never enters the Sprite.

## Social demo post

### X / Bluesky (short)

🎄🍽️ Meet Tablemate, my personal agent for selling tableware. It lives
on a @flydotio Sprite, drafts bilingual listings + margin-checked prices
+ Xiaohongshu notes, and saves them to GitHub via a Sprites connector —
the token never touches the Sprite. Ugly sweater included. 🧶
Demo: <SPRITE_URL> Code: <REPO_URL> #Hackmas

### Reddit (r/flyio or similar, longer)

**Title:** Tablemate — a tableware seller's agent on a Sprite (Hack-mas)

I run tableware e-commerce, so for Hack-mas I built the agent I actually
need. Tablemate lives on a Sprite: I give it a product (cost, spec,
material, selling points) and it drafts a Chinese/English listing,
calculates a suggested price with the formula shown
(price = (cost + shipping) / (1 − fee% − margin%)), writes a
Xiaohongshu note, and commits the draft to my GitHub repo through a
Sprites connector. No credential header is ever sent by the agent — the
gateway attaches it — and there's a unit test that fails if the code
ever reads a key. If the connector isn't set up, the UI says so and
saves locally instead of faking it. Zero dependencies, Python stdlib.
Demo: <SPRITE_URL> · Code: <REPO_URL> · @flydotio

## 60-second demo script

- **0–8s** — Open the Sprite URL. "This is Tablemate, my tableware
  agent. It lives on a Fly.io Sprite. Yes, the sweater is load-bearing."
  Point at the connector badge: `GitHub connector: connected`.
- **8–20s** — Click 示例 1 （小羊浮雕陶瓷餐盘）. Show the prefilled form:
  cost ¥28, shipping ¥6, fee 5%, margin 35%. Click 生成文案.
- **20–35s** — Scroll the pricing card: "¥56.9 — that's (28+6) divided
  by (1 − 5% − 35%), charm-rounded, ¥20.05 profit a plate, break-even
  ¥35.79. The math is on screen, not in a black box."
- **35–48s** — Flick through the Chinese listing, English listing, and
  the Xiaohongshu note. "One product in, three channels out."
- **48–60s** — Click 存到 GitHub. Switch to the repo: the new
  `listings/小羊浮雕陶瓷餐盘.md` commit. "Saved through a Sprites
  connector. The GitHub token never entered the Sprite — my code
  doesn't even have a header to put it in." End on the sweater. 🧶

## Deployment checklist (after Fly.io account is ready)

1. Register Fly.io (skip the card; Free-plan welcome credit covers the
   hackathon window). Set a spend limit if the dashboard offers one.
2. Create GitHub repo `xu-booth-blitz/tablemate`, push this folder.
3. `fly sprites create tablemate --skip-console`
4. Dashboard → organization → Connectors → Add connection → GitHub →
   OAuth → Access Configuration: grant the `tablemate` Sprite → Save.
5. In the Sprite: clone repo, `sprite-env connectors find github`
   (expect `connected`), then
   `sprite-env service register http --port 8080 -- python3 app.py`.
6. `fly sprites url tablemate`; make the URL public for judges.
7. Run the 60-second demo end to end on the Sprite; record it.
8. Owner reviews post + submission text → publish demo post tagging
   @flydotio → submit code link + demo link + description before
   2027-01-02 16:00 Beijing time.
9. After prizes are announced (Jan 4–7): destroy the Sprite so nothing
   can accrue charges.
