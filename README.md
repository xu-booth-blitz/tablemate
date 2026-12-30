# Tablemate 餐桌小管家 🎄🍽️

A personal agent for a tableware seller, built for **Fly.io Hack-mas 2026**
(Dec 26, 2026 – Jan 1, 2027). It lives on a Fly.io **Sprite**, wears an
ugly Christmas sweater, and helps its owner launch new tableware products:
feed it a product and it drafts a bilingual listing, prices it with shown
math, writes a Xiaohongshu seeding note, and files the draft in GitHub
through a **Sprites connector** — so the GitHub credential never enters
the Sprite.

Zero dependencies: Python 3 standard library only. No model subscription
required; the copy engine is deterministic rules written from three years
of tableware e-commerce operations.

## What it does

Input: product name (中文 + English), cost, shipping, platform fee %,
target margin %, spec, material, selling points, scene, target platform
（小红书 / 淘宝 / 得物 / Amazon / Etsy).

Output:

- **Bilingual listing** — Chinese title/bullets/description and an English
  version, toned per platform.
- **Pricing with the formula shown** —
  `price = (cost + shipping) / (1 − fee% − margin%)`, charm-rounded to
  x.9, with per-unit profit, actual margin and break-even price.
- **Xiaohongshu note draft** — title, body, hashtags.
- **Save to GitHub** — writes `listings/<product>.md` to your repo through
  the Sprites connector gateway. Three built-in example products make the
  demo one click.

## How the connector works (the Hack-mas requirement)

The GitHub OAuth credential is stored by your Fly.io organization, not on
the Sprite. Inside the Sprite, Tablemate discovers it exactly as the
[Sprites 2 connector docs](https://docs.fly.io/sprites/sprites-2/connectors)
describe:

```sh
sprite-env connectors find github --json
```

- `match: connected` → Tablemate calls `connector.gateway_base_url` +
  the GitHub API path (e.g. `PUT /repos/{owner}/{repo}/contents/{path}`)
  with **no credential header at all**. The Sprites gateway identifies
  the calling Sprite, checks the access policy, and attaches the stored
  credential.
- `restricted` / `available` / not on a Sprite → the UI shows the exact
  `next_step` from discovery and saves the draft locally under `data/`.
  It never fakes a GitHub save, and the codebase contains no provider
  key and reads none from the environment — a unit test enforces this
  (`tests/test_tablemate.py::NoSecretsTests`), and another test runs the
  save flow against a mock gateway and asserts no credential header is
  sent.

## Run it on a Sprite

Prerequisites: a Fly.io account (the Free plan's welcome credit covers
Hack-mas; no card needed to start), `flyctl` ≥ 0.5.34, and a GitHub repo
to receive drafts (default `xu-booth-blitz/tablemate`, override with
`TABLEMATE_REPO=owner/name`).

1. **Create the Sprite** (name it `tablemate`):

   ```sh
   fly sprites create tablemate --skip-console
   ```

2. **Connect GitHub**: Fly dashboard → your organization → **Connectors**
   → **Add connection** → **GitHub** → approve the OAuth consent. Open
   the connector's detail page → **Access Configuration**: grant access
   to the `tablemate` Sprite (name prefix or label) and **Save**.
   Connectors are deny-by-default; skipping this leaves the agent
   locked out, and the UI will tell you so.

3. **Put the code on the Sprite and register the service** (inside the
   Sprite, e.g. `fly sprites console -s tablemate`):

   ```sh
   git clone https://github.com/xu-booth-blitz/tablemate.git
   cd tablemate
   sprite-env connectors find github        # expect match: connected
   sprite-env service register http --port 8080 -- python3 app.py
   ```

   The `http` service is the Sprite's main web server on port 8080.
   Get the URL with `fly sprites url tablemate`; make it public from
   the dashboard if you want judges to open it without signing in.

4. **Demo**: open the URL → click 示例 1 （小羊浮雕陶瓷餐盘） → 生成文案
   → check the pricing math → 存到 GitHub → the draft appears as
   `listings/小羊浮雕陶瓷餐盘.md` in the repo, committed by the
   connector, with no token ever touching the Sprite.

## Run it locally (no Sprite)

```sh
python3 app.py            # http://localhost:8080
python3 -m unittest discover -s tests -v
```

Locally there is no `sprite-env`, so the connector badge honestly reports
`unavailable` with setup instructions, and saves fall back to `data/`.
For a local end-to-end run against a gateway-shaped endpoint, set
`TABLEMATE_GATEWAY_BASE_URL` to that endpoint's base URL (URL only —
still no key).

## API

| Route | What |
|---|---|
| `GET /` | Bilingual ugly-sweater UI |
| `GET /api/examples` | Three demo products |
| `GET /api/connector` | Live connector discovery status + next step |
| `POST /api/generate` | Product JSON → listing + pricing + note |
| `POST /api/save` | Generate and save via connector (or locally) |
| `GET /healthz` | Liveness |

## License

MIT — see `LICENSE`. All copy and presentation are original.
