#!/usr/bin/env python3
"""report.py — render build_finder proposals as a standalone HTML report.

Hover any craft/unique/roadmap entry: a native tooltip (title=) shows farm
source, price and hints — the "pop-up" in the build/craft section.

Usage:
  python3 tools/build_finder.py --mode class --class Witch --element fire ... > out.json
  python3 tools/report.py out.json [report.html]
"""
import html
import json
import sys

CSS = """
body { font-family: system-ui, sans-serif; background: #14161c; color: #d7dae0;
       margin: 24px; max-width: 1100px; }
h1 { color: #e8b34b; } h2 { color: #7fb4e8; border-bottom: 1px solid #333; padding-bottom: 4px; }
.build { background: #1c1f27; border: 1px solid #2c303c; border-radius: 8px;
         padding: 16px; margin: 18px 0; }
.stats span { display: inline-block; margin: 2px 10px 2px 0; background: #262a35;
              padding: 3px 9px; border-radius: 5px; font-size: 13px; }
table { border-collapse: collapse; margin: 8px 0; font-size: 13px; }
td, th { border: 1px solid #2c303c; padding: 4px 8px; text-align: left; }
th { background: #262a35; }
.tt { cursor: help; border-bottom: 1px dotted #7fb4e8; }
.tag { font-size: 11px; padding: 1px 6px; border-radius: 4px; margin-left: 6px; }
.req { background: #5a2323; color: #ffb3b3; } .opt { background: #234a2a; color: #b3ffc9; }
.code { font-family: monospace; font-size: 11px; word-break: break-all; color: #9aa; }
.muted { color: #889; font-size: 12px; }
"""


def esc(x):
    return html.escape(str(x if x is not None else ""))


def tt(text, tip):
    """span with hover tooltip"""
    return f'<span class="tt" title="{esc(tip)}">{esc(text)}</span>'


def render(proposals) -> str:
    out = ["<html><head><meta charset='utf-8'><title>poe2-build-gen report</title>",
           f"<style>{CSS}</style></head><body>", "<h1>poe2-build-gen — proposals</h1>"]
    for p in proposals:
        st = p.get("stats") or {}
        out.append('<div class="build">')
        req = p.get("required") or []
        title = f"{p.get('class')} / {p.get('skill')}"
        if p.get("ascendancy"):
            title += f" ({p['ascendancy']})"
        if p.get("unique"):
            title += f" — around {p['unique']}"
        out.append(f"<h2>{esc(title)}</h2>")
        if req:
            for r in req:
                tip = f"REQUIRED unique. Farm: {r.get('why','')} Price: {r.get('est_cost','?')}"
                out.append(f'<span class="tag req" title="{esc(tip)}">required: {esc(r["name"])}</span>')
        out.append('<div class="stats">')
        for k in ("TotalDPS", "Life", "EnergyShield", "Mana", "FireResist", "ColdResist",
                  "LightningResist", "ChaosResist", "Speed", "Armour"):
            if st.get(k) is not None:
                v = st[k]
                v = f"{v:.0f}" if isinstance(v, float) and abs(v) >= 10 else (f"{v:.2f}" if isinstance(v, float) else v)
                out.append(f"<span>{esc(k)}: <b>{esc(v)}</b></span>")
        out.append("</div>")
        if p.get("supports"):
            out.append(f'<p class="muted">supports: {esc(", ".join(p["supports"]))} '
                       f'| tree points: {p.get("tree_points")}</p>')
        # budget variants
        if p.get("variants"):
            out.append("<h3>Budget variants</h3><table><tr><th>variant</th><th>est. cost (chaos)</th>"
                       "<th>DPS</th><th>Life</th><th>resists</th></tr>")
            for v in p["variants"]:
                vs = v.get("stats") or {}
                res = "/".join(str(vs.get(k)) for k in ("FireResist", "ColdResist", "LightningResist", "ChaosResist"))
                tip = f"{v.get('label','')}. Cost = sum of item prices (mods model + essences, prices.json)."
                out.append(f'<tr><td>{tt(v["name"], tip)}</td><td>{esc(v.get("cost"))}</td>'
                           f'<td>{esc(vs.get("TotalDPS"))}</td><td>{esc(vs.get("Life"))}</td><td>{esc(res)}</td></tr>')
            out.append("</table>")
        # roadmap
        if p.get("roadmap"):
            out.append("<h3>Leveling roadmap</h3><table><tr><th>band</th><th>level</th>"
                       "<th>skill</th><th>tree points</th></tr>")
            for r in p["roadmap"]:
                tip = f"At level {r['level']}, play {r['skill']} with {r['tree_points']} passive points allocated."
                out.append(f'<tr><td>{esc(r["band"])}</td><td>{r["level"]}</td>'
                           f'<td>{tt(r["skill"], tip)}</td><td>{r["tree_points"]}</td></tr>')
            out.append("</table>")
        # optional leveling uniques
        lu = p.get("leveling_uniques_optional") or []
        if lu:
            out.append('<h3>Optional leveling uniques</h3>')
            for u in lu:
                tip = f"Slot {u['slot']}. Why: {u.get('why','')}. Cost: {u.get('est_cost','?')}."
                out.append(f'<span class="tag opt" title="{esc(tip)}">{esc(u["name"])}</span>')
        # craft plan with tooltips
        cp = p.get("craft_plan") or []
        if cp:
            out.append("<h3>Build / craft plan</h3><table><tr><th>slot</th><th>base</th>"
                       "<th>mods</th><th>essence</th><th>est. price</th></tr>")
            for c in cp:
                if c.get("unique"):
                    tip = (f"UNIQUE {c['unique']}. Farm: {c.get('source') or c.get('farm') or 'trade'}. "
                           f"Price: {c.get('price_chaos') or 'check trade'} chaos.")
                    mods_cell = tt(c["unique"], tip)
                    out.append(f'<tr><td>{esc(c["slot"])}</td><td>UNIQUE</td><td>{mods_cell}</td>'
                               f'<td>—</td><td>{esc(c.get("price_chaos") or "trade")}</td></tr>')
                    continue
                mods_txt = "; ".join(m["text"] for m in c.get("mods", []))
                tip = (f"Craft: {c.get('hint','')}. Farm: {c.get('farm','')}. "
                       f"Mod cost model: ilvl^1.2*100/weight. Essence price: {c.get('essence_price')} chaos.")
                out.append(f'<tr><td>{esc(c["slot"])}</td><td>{esc(c.get("base"))}</td>'
                           f'<td>{tt(mods_txt, tip)}</td>'
                           f'<td>{esc(c.get("essence") or "—")}</td>'
                           f'<td>{esc(c.get("price_chaos") or c.get("cost"))}</td></tr>')
            out.append("</table>")
        if p.get("pob_code"):
            out.append(f'<p class="muted">PoB code (all roadmap specs + budget item sets embedded):</p>'
                       f'<p class="code">{esc(p["pob_code"])}</p>')
        out.append("</div>")
    out.append("</body></html>")
    return "\n".join(out)


def main() -> int:
    src = sys.argv[1] if len(sys.argv) > 1 else "/tmp/proposals.json"
    dst = sys.argv[2] if len(sys.argv) > 2 else "report.html"
    with open(src) as f:
        proposals = json.load(f)
    html_doc = render(proposals)
    with open(dst, "w") as f:
        f.write(html_doc)
    print(f"wrote {dst} ({len(proposals)} proposals)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
