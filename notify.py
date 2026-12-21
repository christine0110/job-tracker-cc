"""Writes new-roles.md for the daily GitHub issue. Prints the issue title, or nothing when there is nothing new."""
import datetime as dt, json, sys
from pathlib import Path
R = Path(__file__).resolve().parent
J = json.loads((R/"site/jobs.json").read_text(encoding="utf8")); M = json.loads((R/"site/meta.json").read_text(encoding="utf8"))
day, C = M["day"], {c["id"]: c for c in M["companies"]}
SP = dict(yes="提供 sponsor", policy="岗位未写明，公司称支持 sponsor", varies="岗位未写明，公司称视岗位而定", unknown="sponsor 未说明", no="不提供 sponsor", stem="仅为 STEM 学位提供 sponsor")
XV = dict(multi="，多个来源显示开放", single="，仅一个来源，待核实", conflict="，来源说法不一，待核实")
new = [j for j in J if j["open"] and not j["senior"] and not j["phd"] and j["match"] != "low" and ((j["first"] == day and day > M["started"]) or j.get("reopened") == day)
       and (not j["posted"] or j["posted"] >= (dt.date.fromisoformat(day) - dt.timedelta(7)).isoformat())]
pcf = R/"pc.json"; pc = json.loads(pcf.read_text(encoding="utf8"))["companies"] if pcf.exists() else {}
done = {c for c, d in pc.items() if d["day"] == day}   # these are announced by the run that their upload starts
if "--all" not in sys.argv: new = [j for j in new if (j["co"] in done) == ("--pc" in sys.argv)]
new.sort(key=lambda j: (j["cat"] != "Fund Flow", j["match"] != "high", j["co"]))
if new:
    out = ["这里可能包含你已经投过的岗位，网页上会自动隐藏。", ""]
    for label, bank in (("Buy side", False), ("Banks", True)):
        g = [j for j in new if bool(C[j["co"]].get("bank")) == bank]
        if g: out += [f"## {label}（{len(g)}）", ""]
        for j in g:
            t = j["title"].replace("[", "(").replace("]", ")").replace("@", "＠")
            out.append(f"- **{C[j['co']]['name']}** [{t}]({j['url']})：{j['place']}，{j['exp']}" + (f"，{j['pay']}" if j["pay"] else "") + f"，{SP[j['sp']]}{XV.get(j.get('xv'), '')}" + ("，**高匹配**" if j["match"] == "high" else ""))
        out.append("")
    (R/"new-roles.md").write_text("\n".join(out)[:60000], encoding="utf8")
    names = list(dict.fromkeys(C[j["co"]]["name"] for j in new))
    print(("Fund Flow 岗位开放！" if new[0]["cat"] == "Fund Flow" else "") + f"{day} 新增 {len(new)} 个岗位：" + "、".join(names[:6]) + (" 等" if len(names) > 6 else ""))
