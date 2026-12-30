#!/usr/bin/env python3
"""Tablemate 餐桌小管家 — a personal agent for a tableware seller.

Runs on a Fly.io Sprite. Zero dependencies (Python 3 standard library only).

What it does
------------
Give it a tableware product (name, cost, spec, material, selling points,
target platform) and it drafts:
  * a bilingual (Chinese / English) product listing,
  * a margin calculation with a suggested price (formula shown, no magic),
  * a Xiaohongshu (RED) seeding-note draft.

It then saves the draft to GitHub through a Sprites connector. The GitHub
credential lives in the Fly.io organization and is attached by the Sprites
gateway; this process never sees, reads, or stores any provider key. When
the connector is not connected yet, the UI says so honestly, shows the
exact next step, and saves the draft locally on the Sprite instead.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
PORT = int(os.environ.get("PORT", "8080"))
DEFAULT_REPO = os.environ.get("TABLEMATE_REPO", "xu-booth-blitz/tablemate")

# ---------------------------------------------------------------------------
# Example products (one-click demo)
# ---------------------------------------------------------------------------

EXAMPLES = [
    {
        "name": "小羊浮雕陶瓷餐盘",
        "name_en": "Lamb Relief Ceramic Dinner Plate",
        "cost": 28,
        "shipping": 6,
        "fee_pct": 5,
        "margin_pct": 35,
        "spec": "直径 21cm，深约 2.5cm，单只装",
        "material": "高温陶瓷，釉下彩",
        "points": "盘沿小羊浮雕, 奶油白釉面好搭配, 可进微波炉和洗碗机, 早餐盘甜品盘都合适",
        "platform": "小红书",
        "scene": "独居早餐",
    },
    {
        "name": "云朵高硼硅玻璃杯",
        "name_en": "Cloud Borosilicate Glass Cup",
        "cost": 12.5,
        "shipping": 5,
        "fee_pct": 5,
        "margin_pct": 40,
        "spec": "容量 350ml，耐温 -20~150℃",
        "material": "高硼硅玻璃",
        "points": "杯身云朵浮雕, 冷热饮都能装, 杯口圆润不挂唇, 拍照很出片",
        "platform": "淘宝",
        "scene": "下午茶",
    },
    {
        "name": "竹纤维编织餐垫四件套",
        "name_en": "Woven Bamboo-Fiber Placemats, Set of 4",
        "cost": 19,
        "shipping": 5.5,
        "fee_pct": 8,
        "margin_pct": 38,
        "spec": "45×30cm，四片装，三色可选",
        "material": "竹纤维混纺",
        "points": "隔热防烫, 卷起来不占抽屉, 擦一擦就干净, 原木风餐桌百搭",
        "platform": "Amazon",
        "scene": "家庭聚餐",
    },
]

# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------

def price_plan(cost, shipping, fee_pct, margin_pct):
    """Suggested price from cost + shipping, grossed up for platform fee
    and target margin.

        price = (cost + shipping) / (1 - fee% - margin%)

    The fee is charged on the selling price, and margin is the share of
    the selling price we want to keep after cost, shipping and fee.
    """
    cost = float(cost)
    shipping = float(shipping)
    fee = float(fee_pct) / 100.0
    margin = float(margin_pct) / 100.0
    if cost < 0 or shipping < 0:
        raise ValueError("cost and shipping must be non-negative")
    if fee < 0 or margin < 0 or fee + margin >= 1:
        raise ValueError("fee% + margin% must be between 0 and 100")

    landed = cost + shipping
    raw = landed / (1.0 - fee - margin) if landed else 0.0
    # Charm pricing: round up to the nearest x.9, never below the raw price.
    suggested = math.ceil(raw - 0.9) + 0.9 if raw > 0 else 0.0
    if suggested < raw:
        suggested = round(raw + 0.01, 2)
    fee_amount = suggested * fee
    profit = suggested - landed - fee_amount
    break_even = landed / (1.0 - fee) if fee < 1 else float("inf")
    return {
        "cost": round(cost, 2),
        "shipping": round(shipping, 2),
        "landed_cost": round(landed, 2),
        "fee_pct": float(fee_pct),
        "margin_pct": float(margin_pct),
        "formula": "price = (cost + shipping) / (1 - fee% - margin%)",
        "formula_zh": "建议售价 =（成本 + 运费）÷（1 − 平台扣点% − 目标毛利率%）",
        "raw_price": round(raw, 2),
        "suggested_price": round(suggested, 2),
        "fee_amount": round(fee_amount, 2),
        "profit_per_unit": round(profit, 2),
        "actual_margin_pct": round(profit / suggested * 100, 1) if suggested else 0.0,
        "break_even_price": round(break_even, 2),
    }


# ---------------------------------------------------------------------------
# Copy generation (rule engine, written like an operator, not a template)
# ---------------------------------------------------------------------------

def split_points(raw):
    parts = re.split(r"[,，;；、\n]+", str(raw or ""))
    return [p.strip(" 。.") for p in parts if p.strip(" 。.")]


PLATFORM_TONE = {
    "小红书": "种草向，先讲生活场景再讲产品",
    "淘宝": "搜索向，标题堆核心词，卖点条理清楚",
    "得物": "潮流向，强调颜值和礼赠属性",
    "Amazon": "benefit-led bullets, no hype words",
    "Etsy": "handmade feel, gift-ready, story first",
}

POINT_EN = [
    ("可进微波炉", "microwave safe"),
    ("洗碗机", "dishwasher safe"),
    ("拍照", "photographs beautifully"),
    ("出片", "photographs beautifully"),
    ("隔热", "heat-insulating"),
    ("防烫", "protects your table from hot dishes"),
    ("不占", "rolls up small for drawer storage"),
    ("好搭配", "pairs with almost any table setting"),
    ("百搭", "pairs with almost any table setting"),
    ("圆润", "smooth, lip-friendly rim"),
    ("冷热", "handles hot and cold drinks"),
    ("浮雕", "raised relief detail you can feel"),
    ("擦一擦", "wipes clean in seconds"),
    ("礼", "gift-ready"),
]


def point_to_en(point):
    hits = [en for zh, en in POINT_EN if zh in point]
    return "; ".join(dict.fromkeys(hits)) if hits else ""


def generate(p):
    name = str(p.get("name") or "未命名餐具").strip()
    name_en = str(p.get("name_en") or "").strip() or "Tableware Pick"
    spec = str(p.get("spec") or "").strip()
    material = str(p.get("material") or "").strip()
    scene = str(p.get("scene") or "日常餐桌").strip()
    platform = str(p.get("platform") or "小红书").strip()
    points = split_points(p.get("points"))
    if not points:
        points = ["日常好用", "颜值在线"]
    pricing = price_plan(p.get("cost", 0), p.get("shipping", 0),
                         p.get("fee_pct", 5), p.get("margin_pct", 35))
    price = pricing["suggested_price"]

    # --- Chinese listing ---
    title_zh = f"{name}｜{points[0]} {scene}餐具"
    if len(title_zh) > 30:
        title_zh = title_zh[:30]
    tails = ["——不是噱头，是每天用得上的那种好。",
             "，上手第一天就能感觉到差别。",
             "，用久了反而越用越顺手。",
             "，细节控会懂。"]
    bullets_zh = [f"· {pt}{tails[i % len(tails)]}" for i, pt in enumerate(points)]
    if material:
        bullets_zh.append(f"· 材质：{material}，{spec}。" if spec else f"· 材质：{material}。")
    desc_zh = (
        f"做餐具这几年，我越来越信一句话：餐桌上的幸福感，一半来自食物，一半来自盛它的器物。"
        f"这款{name}就是冲着{scene}去的——{points[0]}，"
        + (f"{points[1]}，" if len(points) > 1 else "")
        + f"摆上桌不用刻意摆盘，随手一拍就是生活气。"
        f"规格{spec or '见详情'}，材质{material or '见详情'}，日常养护不娇气。"
        f"建议售价 ¥{price:.1f}，这个价位买到的是天天用、天天顺眼。"
    )

    # --- English listing ---
    en_points = [e for e in (point_to_en(pt) for pt in points) if e]
    if not en_points:
        en_points = ["made for everyday meals", "looks good on any table"]
    title_en = f"{name_en} — {en_points[0].capitalize()}"
    bullets_en = [f"• {e.capitalize()}." for e in en_points]
    if material or spec:
        bullets_en.append(f"• Spec: {spec or 'see details'}. Material: {material or 'see details'}.")
    desc_en = (
        f"Half the pleasure of a meal is the plate it lands on. "
        f"The {name_en} is built for {scene} moments: {en_points[0]}"
        + (f", {en_points[1]}" if len(en_points) > 1 else "")
        + f". No styling needed — it just makes an ordinary Tuesday dinner look considered. "
        f"Suggested retail ¥{price:.1f} (approx. US${price / 7.2:.2f})."
    )

    # --- Xiaohongshu note ---
    xhs_title = f"被问爆的{name}，{scene}氛围感拉满🍽️"
    xhs_body = (
        f"姐妹们，这个{name}我先替你们试过了。\n\n"
        f"本来只是想给{scene}换个新盘子，结果{points[0]}，"
        + (f"还{points[1]}，" if len(points) > 1 else "")
        + f"随手拍都像探店图。\n\n"
        + "\n".join(f"✔ {pt}" for pt in points)
        + f"\n\n规格：{spec or '见详情'}｜材质：{material or '见详情'}\n"
        f"¥{price:.1f} 的快乐，独居也要好好吃饭呀。\n"
        f"链接放评论区，需要的自取～"
    )
    tags = ["#餐具分享", "#独居生活", "#餐桌美学", "#好物分享", f"#{scene}"]
    if "陶瓷" in material or "瓷" in name:
        tags.append("#陶瓷餐具")
    if "玻璃" in material:
        tags.append("#玻璃杯")

    return {
        "product": {"name": name, "name_en": name_en, "spec": spec,
                    "material": material, "scene": scene, "platform": platform,
                    "tone": PLATFORM_TONE.get(platform, "")},
        "pricing": pricing,
        "listing_zh": {"title": title_zh, "bullets": bullets_zh, "description": desc_zh},
        "listing_en": {"title": title_en, "bullets": bullets_en, "description": desc_en},
        "xiaohongshu": {"title": xhs_title, "body": xhs_body, "tags": tags},
    }


def to_markdown(result):
    p, pr = result["product"], result["pricing"]
    lines = [
        f"# {p['name']} / {p['name_en']}",
        "",
        f"- 平台 Platform: {p['platform']}（{p['tone']}）",
        f"- 规格 Spec: {p['spec']}",
        f"- 材质 Material: {p['material']}",
        f"- 场景 Scene: {p['scene']}",
        "",
        "## 定价 Pricing",
        f"- {pr['formula_zh']}",
        f"- 成本 ¥{pr['cost']} + 运费 ¥{pr['shipping']} = 落地成本 ¥{pr['landed_cost']}",
        f"- 平台扣点 {pr['fee_pct']}%（约 ¥{pr['fee_amount']}），目标毛利率 {pr['margin_pct']}%",
        f"- **建议售价 ¥{pr['suggested_price']}**，单件毛利约 ¥{pr['profit_per_unit']}"
        f"（实际毛利率 {pr['actual_margin_pct']}%），保本价 ¥{pr['break_even_price']}",
        "",
        "## 中文 Listing",
        f"### {result['listing_zh']['title']}",
        *result["listing_zh"]["bullets"],
        "",
        result["listing_zh"]["description"],
        "",
        "## English Listing",
        f"### {result['listing_en']['title']}",
        *result["listing_en"]["bullets"],
        "",
        result["listing_en"]["description"],
        "",
        "## 小红书笔记草稿",
        f"### {result['xiaohongshu']['title']}",
        "",
        result["xiaohongshu"]["body"],
        "",
        " ".join(result["xiaohongshu"]["tags"]),
        "",
        f"_Drafted by Tablemate on a Fly.io Sprite, {datetime.now(timezone.utc).isoformat()}._",
    ]
    return "\n".join(lines) + "\n"


def slugify(name):
    slug = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "-", str(name)).strip("-").lower()
    return slug or "listing"


# ---------------------------------------------------------------------------
# Sprites connector (GitHub) — the credential never enters this process.
# Discovery: `sprite-env connectors find github --json` inside the Sprite.
# Call: gateway_base_url + provider path, with NO credential header; the
# Sprites gateway identifies this Sprite and attaches the stored credential.
# ---------------------------------------------------------------------------

def discover_connector():
    override = os.environ.get("TABLEMATE_GATEWAY_BASE_URL", "").strip()
    if override:
        return {"match": "connected", "gateway_base_url": override.rstrip("/"),
                "source": "TABLEMATE_GATEWAY_BASE_URL override (URL only, no key)"}
    exe = shutil.which("sprite-env")
    if not exe:
        return {
            "match": "unavailable",
            "next_step": ("Not running on a Sprite (sprite-env not found), or the "
                          "connector is not set up yet. On the Sprite run: "
                          "sprite-env connectors find github --json — if match is "
                          "'available', open the setup link, connect GitHub, and "
                          "grant this Sprite access in the connector's Access "
                          "Configuration (deny-by-default), then save."),
        }
    try:
        out = subprocess.run([exe, "connectors", "find", "github", "--json"],
                             capture_output=True, text=True, timeout=20)
        data = json.loads(out.stdout or "{}")
    except Exception as exc:  # discovery failure is reported, never faked
        return {"match": "error", "next_step": f"connector discovery failed: {exc}"}
    connector = data.get("connector") or {}
    return {
        "match": data.get("match", "none"),
        "gateway_base_url": (connector.get("gateway_base_url") or "").rstrip("/"),
        "next_step": data.get("next_step", ""),
        "access_reason": connector.get("access_reason", ""),
        "manage_url": connector.get("manage_url", ""),
        "source": "sprite-env connectors find github --json",
    }


def gateway_request(base, method, path, payload=None):
    """Call the GitHub API through the Sprites connector gateway.

    Deliberately sends no credential header of any kind.
    """
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(base + urllib.parse.quote(path), data=body, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "tablemate-sprite-agent")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        return exc.code, {"error": detail}


def save_draft(repo, title, markdown):
    """Save via GitHub connector if connected; else save locally and say so."""
    path = f"listings/{slugify(title)}.md"
    status = discover_connector()
    if status.get("match") == "connected" and status.get("gateway_base_url"):
        base = status["gateway_base_url"]
        # Existing file? Need its sha to update.
        code, existing = gateway_request(base, "GET", f"/repos/{repo}/contents/{path}")
        payload = {
            "message": f"Tablemate draft: {title}",
            "content": base64.b64encode(markdown.encode()).decode(),
        }
        if code == 200 and isinstance(existing, dict) and existing.get("sha"):
            payload["sha"] = existing["sha"]
        code, resp = gateway_request(base, "PUT", f"/repos/{repo}/contents/{path}", payload)
        if code in (200, 201):
            return {"saved": "github", "repo": repo, "path": path,
                    "url": (resp.get("content") or {}).get("html_url", ""),
                    "connector": status}
        return {"saved": "failed", "repo": repo, "path": path,
                "error": f"gateway returned {code}: {resp.get('error', resp)}",
                "connector": status,
                "next_step": "Check the connector's allowed paths / OAuth scopes "
                             "in the Fly dashboard, then retry."}
    DATA_DIR.mkdir(exist_ok=True)
    local = DATA_DIR / f"{slugify(title)}.md"
    local.write_text(markdown, encoding="utf-8")
    return {"saved": "local", "path": str(local.relative_to(ROOT)),
            "connector": status,
            "next_step": status.get("next_step", "")}


# ---------------------------------------------------------------------------
# Web UI — ugly-sweater table theme, bilingual, mobile friendly
# ---------------------------------------------------------------------------

PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>餐桌小管家 Tablemate 🎄</title>
<style>
:root{--red:#b3001b;--green:#0b5d3b;--cream:#fff6e5;--gold:#e9b44c;--ink:#2b2118}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;
background:repeating-linear-gradient(45deg,#7a0c1d 0 28px,#0b5d3b 28px 56px);color:var(--ink)}
.sweater{max-width:980px;margin:0 auto;padding:18px 14px 48px}
.band{background:var(--cream);border:6px dashed var(--gold);border-radius:22px;padding:20px;margin:14px 0;
box-shadow:0 10px 30px rgba(0,0,0,.35)}
h1{margin:0;font-size:clamp(28px,6vw,46px);color:var(--red);letter-spacing:.02em}
.sub{color:#5a4a38;margin:6px 0 0}
.stitch{font-size:22px;letter-spacing:8px;text-align:center;margin:4px 0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:680px){.grid{grid-template-columns:1fr}}
label{display:block;font-size:13px;font-weight:700;margin:10px 0 4px}
input,select,textarea{width:100%;padding:10px;border:2px solid #d8c9a8;border-radius:10px;background:#fff;font-size:15px}
button{background:var(--red);color:#fff;border:0;border-radius:999px;padding:12px 22px;font-size:16px;
font-weight:800;cursor:pointer;margin:14px 8px 0 0}
button.alt{background:var(--green)}button.ghost{background:#fff;color:var(--red);border:2px solid var(--red)}
.examples button{background:var(--gold);color:var(--ink);font-size:14px;padding:8px 14px}
pre{white-space:pre-wrap;word-break:break-word;background:#fff;border:2px solid #e5d9bd;border-radius:12px;
padding:14px;font-size:14px;line-height:1.65}
.price{font-size:34px;font-weight:900;color:var(--red)}
.badge{display:inline-block;background:var(--green);color:#fff;border-radius:999px;padding:3px 12px;font-size:13px;font-weight:700}
.badge.warn{background:#b26a00}
.small{font-size:13px;color:#5a4a38}
</style></head><body><div class="sweater">
<div class="band"><div class="stitch">🎄🍽️🎅🍽️🎄</div>
<h1>餐桌小管家 Tablemate</h1>
<p class="sub">给餐具卖家的个人智能体 · A personal agent for a tableware seller, living on a Fly.io Sprite.
输入一款餐具，生成中英 listing、毛利定价和小红书笔记，并通过 Sprites connector 存进 GitHub——密钥从不进 Sprite。</p>
<p><span id="conn" class="badge warn">connector: checking…</span> <span class="small" id="connStep"></span></p>
<div class="examples" id="examples"></div></div>

<div class="band"><h2>🍽️ 新品上架 New product</h2>
<div class="grid">
<div><label>品名 Name</label><input id="name"></div>
<div><label>英文名 English name</label><input id="name_en"></div>
<div><label>成本价 ¥ Cost</label><input id="cost" type="number" step="0.1"></div>
<div><label>运费 ¥ Shipping</label><input id="shipping" type="number" step="0.1"></div>
<div><label>平台扣点 % Fee</label><input id="fee_pct" type="number" step="0.5"></div>
<div><label>目标毛利率 % Margin</label><input id="margin_pct" type="number" step="1"></div>
<div><label>规格 Spec</label><input id="spec"></div>
<div><label>材质 Material</label><input id="material"></div>
<div><label>场景 Scene</label><input id="scene"></div>
<div><label>目标平台 Platform</label><select id="platform">
<option>小红书</option><option>淘宝</option><option>得物</option><option>Amazon</option><option>Etsy</option></select></div>
</div>
<label>卖点 Selling points（逗号分隔）</label><textarea id="points" rows="2"></textarea>
<button onclick="gen()">生成文案 Generate</button>
<button class="alt" onclick="save()">存到 GitHub Save via connector</button>
<p class="small" id="saveMsg"></p></div>

<div class="band" id="out" hidden>
<h2>💰 定价 Pricing</h2><div class="price" id="price"></div><pre id="pricing"></pre>
<h2>🇨🇳 中文 Listing</h2><pre id="zh"></pre>
<h2>🇬🇧 English Listing</h2><pre id="en"></pre>
<h2>📕 小红书笔记 Xiaohongshu note</h2><pre id="xhs"></pre>
</div>
<div class="stitch">🧶🦌🧶🦌🧶</div>
<p class="small" style="color:#fff;text-align:center">Built for Fly.io Hack-mas 2026 · The GitHub credential stays in the Sprites gateway, never on this Sprite.</p>
</div>
<script>
let last=null, examples=[];
const F=["name","name_en","cost","shipping","fee_pct","margin_pct","spec","material","scene","platform","points"];
function fill(p){F.forEach(k=>document.getElementById(k).value=p[k]??"")}
function read(){const o={};F.forEach(k=>o[k]=document.getElementById(k).value);
["cost","shipping","fee_pct","margin_pct"].forEach(k=>o[k]=parseFloat(o[k]||0));return o}
async function gen(){const r=await fetch("/api/generate",{method:"POST",headers:{"Content-Type":"application/json"},
body:JSON.stringify(read())});last=await r.json();
document.getElementById("out").hidden=false;
const pr=last.pricing;
document.getElementById("price").textContent="¥"+pr.suggested_price;
document.getElementById("pricing").textContent=
pr.formula_zh+"\\n成本 ¥"+pr.cost+" + 运费 ¥"+pr.shipping+" = ¥"+pr.landed_cost+
"\\n扣点 "+pr.fee_pct+"% ≈ ¥"+pr.fee_amount+"，目标毛利率 "+pr.margin_pct+
"%\\n单件毛利 ≈ ¥"+pr.profit_per_unit+"（实际 "+pr.actual_margin_pct+"%），保本价 ¥"+pr.break_even_price;
document.getElementById("zh").textContent=last.listing_zh.title+"\\n"+last.listing_zh.bullets.join("\\n")+"\\n\\n"+last.listing_zh.description;
document.getElementById("en").textContent=last.listing_en.title+"\\n"+last.listing_en.bullets.join("\\n")+"\\n\\n"+last.listing_en.description;
document.getElementById("xhs").textContent=last.xiaohongshu.title+"\\n\\n"+last.xiaohongshu.body+"\\n\\n"+last.xiaohongshu.tags.join(" ");
document.getElementById("out").scrollIntoView({behavior:"smooth"})}
async function save(){if(!last)await gen();
const r=await fetch("/api/save",{method:"POST",headers:{"Content-Type":"application/json"},
body:JSON.stringify({product:read()})});const d=await r.json();
document.getElementById("saveMsg").textContent=
d.saved==="github"?("✅ 已通过 connector 存到 GitHub："+(d.url||d.repo+"/"+d.path)):
d.saved==="local"?("📁 connector 未连接，已本地保存 "+d.path+"。下一步："+(d.next_step||"")):
("⚠️ 保存失败："+(d.error||"")+" "+(d.next_step||""))}
fetch("/api/examples").then(r=>r.json()).then(d=>{examples=d.examples;
const box=document.getElementById("examples");
examples.forEach((e,i)=>{const b=document.createElement("button");b.textContent="示例 "+(i+1)+"："+e.name;
b.onclick=()=>{fill(e);gen()};box.appendChild(b)});fill(examples[0])});
fetch("/api/connector").then(r=>r.json()).then(d=>{
const el=document.getElementById("conn");
el.textContent="GitHub connector: "+d.match;
el.className="badge"+(d.match==="connected"?"":" warn");
document.getElementById("connStep").textContent=d.match==="connected"?"密钥在网关，不进 Sprite。":(d.next_step||"")});
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode() or "{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/api/examples":
            self._send(200, json.dumps({"examples": EXAMPLES}, ensure_ascii=False))
        elif self.path == "/api/connector":
            self._send(200, json.dumps(discover_connector(), ensure_ascii=False))
        elif self.path == "/healthz":
            self._send(200, json.dumps({"ok": True, "agent": "tablemate"}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        try:
            body = self._json_body()
            if self.path == "/api/generate":
                self._send(200, json.dumps(generate(body), ensure_ascii=False))
            elif self.path == "/api/save":
                product = body.get("product") or {}
                result = generate(product)
                repo = str(body.get("repo") or DEFAULT_REPO).strip()
                if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
                    raise ValueError("repo must look like owner/name")
                outcome = save_draft(repo, result["product"]["name"], to_markdown(result))
                self._send(200, json.dumps(outcome, ensure_ascii=False))
            else:
                self._send(404, json.dumps({"error": "not found"}))
        except (ValueError, json.JSONDecodeError) as exc:
            self._send(400, json.dumps({"error": str(exc)}, ensure_ascii=False))

    def log_message(self, *args):  # keep Sprite logs clean
        pass


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Tablemate listening on 0.0.0.0:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
