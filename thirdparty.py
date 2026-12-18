"""Cross-checks Citadel, Citadel Securities and Two Sigma using public third-party listings.
The companies' own sites use bot checks, so they are never fetched here. Only pages that each
third-party site's robots.txt allows are read (builtin.com, not builtinnyc.com category pages)."""
import datetime as dt, html, json, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "thirdparty.json"
CO = {"citadel": dict(bi="citadel", biid=64897, wsq="citadel", hft=None, name="citadel"),
      "citsec": dict(bi="citadel-securities", biid=88836, wsq="citadel-securities", hft=None, name="citadel securities"),
      "twosigma": dict(bi="two-sigma", biid=92788, wsq="two-sigma", hft="two-sigma", name="two sigma")}
BICATS = ("finance", "data-analytics", "ai-machine-learning", "operations")
OFFICIAL = re.compile(r"https?://(?:www\.citadel(?:securities)?\.com/careers/details/[\w-]+|careers\.twosigma\.com/careers/JobDetail/[^\"'\\ ?<]+|twosigma\.avature\.net/careers/JobDetail/\d+)")
STOP = {"us", "usa", "the", "of", "for", "and", "a", "in", "amp", "united", "states", "2026", "2027", "summer"}

NONUS = re.compile(r"\((Europe|Asia|EMEA|APAC|UK|London|Hong Kong|Singapore)[^)]*\)", re.I)
# Built In pages found earlier by search, kept so that their removal date is recorded
SEEDS = {"citsec": ["/job/trade-support-analyst/11451587", "/job/trading-risk-analyst/8870137"]}
words = lambda slug: re.sub(r"\bfp a\b", "FP&A", re.sub(r"\bai\b", "AI", slug.replace("-", " ")))
def reuse(cached, link):
    """Listing pages prove a role is still up, so its detail page is re-read only every 7 days."""
    c = cached.get(link)
    return c if c and c["state"] == "open" and c.get("fetched", "") > (dt.date.today() - dt.timedelta(7)).isoformat() else None
def canon(s):
    s = html.unescape(s).lower().replace("operations", "operation").replace("internship", "intern")
    return "t:" + " ".join(sorted(set(re.findall(r"[a-z0-9]+", s)) - STOP))
def keys(title, url):
    k = {canon(title)}
    m = re.search(r"/JobDetail/(?:.*/)?(\d+)$", url or "");  s = re.search(r"/details/([\w-]+)", url or "")
    if m: k.add("id:" + m[1])
    if s: k.add(canon(s[1]))
    return k
def ld_jobs(page):
    for m in re.findall(r"<script[^>]*ld(?:\+|&#x2B;)json[^>]*>(.*?)</script>", page, re.S):
        try: d = json.loads(m)
        except ValueError:
            try: d = json.loads(m, strict=False)
            except ValueError: continue
        for x in (d.get("@graph") or [d]) if isinstance(d, dict) else d:
            if x.get("@type") == "JobPosting": return x
    return None
def place(jp):
    out = []
    for l in (lambda v: v if isinstance(v, list) else [v])(jp.get("jobLocation") or []):
        a = (l or {}).get("address") or {}
        if isinstance(a, str): out.append(a); continue
        c = a.get("addressCountry"); c = c.get("name") if isinstance(c, dict) else c
        out.append(", ".join(x for x in (a.get("addressLocality"), a.get("addressRegion"), c) if x))
    return "; ".join(dict.fromkeys(x for x in out if x))
def rec(src, title, url, **kw):
    return dict(dict(src=src, title=html.unescape(title).strip(), link=url, official="", state="open", fetched=dt.date.today().isoformat(), date="", posted="", loc="", html="", pay=""), **kw)

def tolerant(one, src, base, titles, cached, misses):
    """One unreadable detail page must not discard the whole source: fall back to the last copy, or to a bare
    'listed today' record when the role is on the listing page."""
    def run(path):
        try: return one(path)
        except Exception:
            misses.append(path); old = cached.get(base + path)
            if path in titles: return old or rec(src, titles[path].title(), base + path, path=path, fetched="", bare=True)
            return old
    return run

class Lane:
    """One polite, shared lane for Built In: spaced requests, a per-run page budget, and a full stop when refused."""
    lock, left, stopped = threading.Lock(), 30, False
    @classmethod
    def get(cls, get, url, detail=True):
        with cls.lock:
            if detail and (cls.stopped or cls.left <= 0): raise RuntimeError("Built In budget used")
            time.sleep(0.7)
            try: page = get(url, retry=0)
            except Exception:
                cls.stopped = True; raise
            cls.left -= detail
            return page

def builtin(cid, get, relevant, cached):
    c, urls = CO[cid], {}
    pages = [f"https://builtin.com/company/{c['bi']}/jobs"] + [f"https://builtin.com/jobs/{k}?companyId={c['biid']}&allLocations=true" for k in BICATS]
    for p in pages:
        for path, slug in re.findall(r'href="(?:https://builtin\.com)?(/job/([a-z0-9-]+)/\d+)"', Lane.get(get, p, False)): urls[path] = words(slug)
    if not urls: raise RuntimeError("Built In returned no jobs")
    todo = {u for u, s in urls.items() if relevant(s)} | {c["path"] for c in cached.values() if c["state"] == "open" or c["date"] > (dt.date.today() - dt.timedelta(45)).isoformat()} | set(SEEDS.get(cid, []))
    def one(path):
        if path in urls and reuse(cached, "https://builtin.com" + path): return reuse(cached, "https://builtin.com" + path)
        h = Lane.get(get, "https://builtin.com" + path); jp = ld_jobs(h)
        if not jp: return None
        if (jp.get("hiringOrganization") or {}).get("name", "").lower() != c["name"]: return None
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)); gone = re.search(r"this job was removed at .{5,30}? on \w+, (\w{3} \d{1,2}, \d{4})", t)
        v = (jp.get("baseSalary") or {}).get("value") or {}
        if (v.get("minValue") or 0) < 30000 and re.search(r"per week|weekly", jp.get("description") or "", re.I) and v.get("maxValue"): weekly = f"${v['minValue']:,.0f} - ${v['maxValue']:,.0f} / 周"
        else: weekly = ""
        pay = f"${v['minValue']:,.0f} - ${v['maxValue']:,.0f}" if v.get("unitText") == "YEAR" and (v.get("minValue") or 0) >= 30000 and v.get("maxValue") not in (None, 99999) else weekly
        r = rec("Built In", jp["title"], "https://builtin.com" + path, posted=(jp.get("datePosted") or "")[:10], loc=place(jp), html=jp.get("description") or "", pay=pay, path=path, slug=path.split("/")[2])
        if gone: r.update(state="removed", date=dt.datetime.strptime(gone[1], "%b %d, %Y").date().isoformat())
        return r
    misses = []; run = tolerant(one, "Built In", "https://builtin.com", urls, cached, misses)
    first = re.compile(r"analyst|associate|intern|trad|operations|risk|treasury|graduate")   # entry-level roles get details first
    out = [r for r in map(run, sorted(todo, key=lambda p: (p in urls, not first.search(p), p))) if r]
    if misses: print(f"  note: {cid} Built In: {len(misses)} of {len(todo)} roles confirmed from the listing page only")
    return out

def wallstreetquants(cid, get, relevant, cached):
    slug = CO[cid]["wsq"]; h = get(f"https://www.thewallstreetquants.com/quant-jobs/{slug}")
    links = dict(re.findall(rf'href="(/jobs/([a-z0-9-]+)-at-{slug}-[0-9a-f-]{{36}})"', h))
    if not links: raise RuntimeError("The Wall Street Quants returned no jobs")
    def one(path):
        if reuse(cached, "https://www.thewallstreetquants.com" + path): return reuse(cached, "https://www.thewallstreetquants.com" + path)
        p = get("https://www.thewallstreetquants.com" + path); jp = ld_jobs(p)
        if not jp: return None
        o = OFFICIAL.search(p)
        return rec("Wall Street Quants", jp["title"], "https://www.thewallstreetquants.com" + path, official=o[0] if o else "", posted=(jp.get("datePosted") or "")[:10], loc=place(jp), html=jp.get("description") or "")
    with ThreadPoolExecutor(3) as ex: return [r for r in ex.map(tolerant(one, "Wall Street Quants", "https://www.thewallstreetquants.com", {u: words(s) for u, s in links.items()}, cached, []), [u for u, s in links.items() if relevant(words(s))]) if r]

def hftjobs(cid, get, relevant, cached):
    slug = CO[cid]["hft"]
    if not slug: return []
    links = dict(re.findall(rf'href="(/jobs/\d+/([a-z0-9-]+)-{slug}-[a-z-]+)"', get(f"https://www.hft-jobs.com/companies/{slug}")))
    if not links: raise RuntimeError("HFT Jobs returned no jobs")
    def one(path):
        if reuse(cached, "https://www.hft-jobs.com" + path): return reuse(cached, "https://www.hft-jobs.com" + path)
        p = get("https://www.hft-jobs.com" + path); t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style).*?</\1>", "", p, flags=re.S))))
        o, d = OFFICIAL.search(p), re.search(r"Date added: (\d{4}-\d\d-\d\d)", t); m = re.search(r"Back to listings (.+?) Two Sigma · (.+?) Apply at", t)
        return rec("HFT Jobs", m[1], "https://www.hft-jobs.com" + path, official=o[0] if o else "", posted=d[1] if d else "", loc=m[2]) if m else None
    with ThreadPoolExecutor(3) as ex: return [r for r in ex.map(tolerant(one, "HFT Jobs", "https://www.hft-jobs.com", {u: words(s) for u, s in links.items()}, cached, []), [u for u, s in links.items() if relevant(words(s))]) if r]

def simplify(cid, data, relevant):
    day = lambda n: dt.date.fromtimestamp(n).isoformat()
    out = []
    for x in data:
        if x["company_name"].lower() == CO[cid]["name"] and x.get("is_visible", True) and relevant(x["title"]):
            out.append(rec("Simplify", x["title"], "https://github.com/SimplifyJobs", official=(OFFICIAL.search(x["url"]) or [""])[0], posted=day(x["date_posted"]), loc="; ".join(x["locations"]).replace("NYC", "New York, NY"),
                state="open" if x["active"] else "removed", date="" if x["active"] else day(x["date_updated"])))
    return out

def collect(get, relevant):
    """-> ({company: [merged jobs]}, {company: [failed source names]})"""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    today = dt.date.today().isoformat(); fails = {c: [] for c in CO}; jobs = {}
    def data():
        out = []
        for r in ("New-Grad-Positions", "Summer2027-Internships"): out += json.loads(get(f"https://raw.githubusercontent.com/SimplifyJobs/{r}/dev/.github/scripts/listings.json"))
        return out
    with ThreadPoolExecutor(4) as ex:
        sd = ex.submit(data); fut = {}
        for cid in CO:
            for name, fn in (("Built In", builtin), ("Wall Street Quants", wallstreetquants), ("HFT Jobs", hftjobs)): fut[cid, name] = ex.submit(fn, cid, get, relevant, {r["link"]: r for r in cache.get(f"{cid}|{name}", {}).get("rows", [])})
            fut[cid, "Simplify"] = ex.submit(lambda c: simplify(c, sd.result(), relevant), cid)
        for (cid, name), f in fut.items():
            try: cache[f"{cid}|{name}"] = dict(day=today, rows=f.result())
            except Exception as e: fails[cid].append(name); print("THIRD-PARTY FAIL", cid, name, str(e)[:120])
    CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    for cid in CO:
        groups = []
        for name in ("Wall Street Quants", "HFT Jobs", "Simplify", "Built In"):
            c = cache.get(f"{cid}|{name}", {})
            for r in c.get("rows", []):
                if NONUS.search(r["title"]): continue
                r["seen"] = c["day"]; k = keys(r["title"], r["official"])
                if r.get("slug"): k.add(canon(r["slug"]))
                hit = [g for g in groups if g["k"] & k]
                g = hit[0] if hit else dict(k=set(), r=[])
                if not hit: groups.append(g)
                for o in hit[1:]: g["k"] |= o["k"]; g["r"] += o["r"]; groups.remove(o)
                g["k"] |= k; g["r"].append(r)
        out = []
        for g in groups:
            ev = {}
            for r in g["r"]:       # one verdict per source; an open listing beats an older removed one
                if r["src"] not in ev or (ev[r["src"]]["state"] == "removed" and (r["state"] == "open" or r["date"] > ev[r["src"]]["date"])): ev[r["src"]] = r
            E = list(ev.values()); live = [r for r in E if r["state"] == "open"]; gone = [r for r in E if r["state"] == "removed"]
            # Simplify flips its flag once and never rechecks: two live listings outweigh an older removal
            newest = max([r["posted"] for r in live] or [""]); clash = [r for r in gone if len(live) < 2 or r["date"] > newest]
            pick = live or gone; best = max(pick, key=lambda r: len(r["html"])); off = next((r["official"] for r in pick if r["official"]), "")
            num = re.search(r"/JobDetail/(?:.*/)?(\d+)$", off)
            out.append(dict(id=(num[1] if num else (off.rsplit("/", 1)[-1] if off else canon(best["title"])[2:].replace(" ", "-")))[:80], title=next((r["title"] for r in pick if r is best or not r.get("bare")), best["title"]), dept="",
                loc=max((r["loc"] for r in pick), key=len), posted=min([r["posted"] for r in pick if r["posted"]] or [""]), url=off or best["link"], html=best["html"], pay=next((r["pay"] for r in pick if r["pay"]), ""),
                xv="closed" if not live else "conflict" if clash else "multi" if len(live) > 1 else "single", closed=max([r["date"] for r in gone] or [""]), official=bool(off),
                xs=[dict(src=r["src"], link=r["link"], state=r["state"], date=r["date"] or r["posted"], seen=r["seen"]) for r in E]))
        jobs[cid] = out
    return jobs, fails
