#!/usr/bin/env python3
"""Daily job tracker: pulls official career sources, filters, classifies, writes site/jobs.json."""
import datetime as dt, html, json, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import banks, thirdparty

ROOT = Path(__file__).resolve().parent
TODAY = dt.date.today()
R = lambda p: re.compile(p, re.I)

def get(url, body=None, retry=2):
    cmd = ["/usr/bin/curl", "-sSL", "--fail", "--retry", str(retry), "-m", "60", "--compressed", url]
    if body is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(body)]
    return subprocess.run(cmd, check=True, capture_output=True).stdout.decode("utf-8", "replace")

def plain(h):
    h = re.sub(r"</(p|li|div|h\d|ul)>|<br\s*/?>", "\n", h or "")
    t = html.unescape(re.sub(r"<[^>]+>", "", h)).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", t)).strip()

US = R(r"united states|\bUSA?\b|new york|chicago|illinois|austin|texas|dallas|houston|greenwich|stamford|connecticut|miami|florida|san francisco|california|los angeles|santa monica|seattle|boston|new jersey|jersey city|washington|philadelphia|denver|boulder|colorado|atlanta|oklahoma|, (NY|CT|IL|TX|CA|NJ|FL|MA|WA|DC|PA|CO)\b")

# --- sources: each returns dicts(id,title,dept,loc,posted,url,html) -------------------
def greenhouse(board):
    out = []
    for j in json.loads(get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"))["jobs"]:
        url = re.sub(r"^http:", "https:", j["absolute_url"])
        out.append(dict(id=str(j["id"]), title=j["title"], dept=", ".join(d["name"] for d in j.get("departments") or []),
            loc=j["location"]["name"], posted=(j.get("first_published") or "")[:10], url=url,
            html=html.unescape(j.get("content") or "")))
    return out

def blackstone():
    out, base = {}, "https://blackstone.wd1.myworkdayjobs.com"
    for site in ("Blackstone_Careers", "Blackstone_Campus_Careers"):
        api, off, total, posts = f"{base}/wday/cxs/blackstone/{site}", 0, 1, []
        while off < total:
            d = json.loads(get(api + "/jobs", {"appliedFacets": {}, "limit": 20, "offset": off, "searchText": ""}))
            total = d["total"] or total
            if not d["jobPostings"]: break
            posts += d["jobPostings"]; off += 20
        def one(p):
            i = json.loads(get(api + p["externalPath"]))["jobPostingInfo"]
            us = "United States" in str(i.get("country", {}).get("descriptor"))
            locs = "; ".join([i.get("location", "")] + (i.get("additionalLocations") or []))
            return dict(id=i["jobReqId"], title=i["title"], dept="", loc=locs + (", United States" if us else ""),
                posted=i.get("startDate", ""), url=i["externalUrl"], html=i["jobDescription"])
        with ThreadPoolExecutor(5) as ex:
            for j in ex.map(one, [p for p in posts if relevant(p["title"])]): out[j["id"]] = j
    return list(out.values())

def millennium():
    out = {}
    for host in ("career.mlp.com", "campusjobs.mlp.com"):
        api, start, total, pos = f"https://{host}/api/apply/v2/jobs", 0, 1, []
        while start < total:
            d = json.loads(get(f"{api}?domain=mlp.com&start={start}&num=10&location=United%20States"))
            total = d["count"]
            if not d["positions"]: break
            pos += d["positions"]; start += 10
        def one(p):
            i = json.loads(get(f"{api}/{p['id']}?domain=mlp.com"))
            return dict(id=str(p["id"]), title=p["name"], dept=p.get("department") or "", loc="; ".join(p.get("locations") or [p["location"]]),
                posted=dt.date.fromtimestamp(p["t_create"]).isoformat(), url=f"https://{host}/careers/job/{p['id']}?domain=mlp.com", html=i.get("job_description") or "")
        with ThreadPoolExecutor(4) as ex:
            for j in ex.map(one, [p for p in pos if relevant(p["name"])]): out[j["id"]] = j
    return list(out.values())

def deshaw():
    page = get("https://www.deshaw.com/careers")
    pp = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)[1])["props"]["pageProps"]
    out = []
    for w in pp["regularJobs"] + pp["internships"]:
        j = w["data"]
        if not j.get("activeOnJobsListing"): continue
        d = j["jobDescription"]
        locs = [o.get("name", "") for o in (j.get("office") or d.get("office") or []) if isinstance(o, dict)] or \
               re.findall(r'"(New York|London|Hyderabad|Bengaluru|Gurugram|Hong Kong|Singapore|Shanghai|Boston|Luxembourg|Dubai)"', json.dumps(w))
        loc = "; ".join(dict.fromkeys(locs))
        body = "<p>%s</p><p>Responsibilities</p>%s<p>%s</p>" % (d.get("websiteDescription") or "", d.get("responsibilitiesHtml") or "", d.get("peopleWeAreLookingForHtml") or d.get("peopleWeAreLookingForStr") or "")
        out.append(dict(id=str(j["id"]), title=j["displayName"], dept=(j.get("department") or {}).get("name") or "", loc=loc, posted="",
            url="https://www.deshaw.com/careers/" + j["jobUrl"].lower(), html=body))
    return out

def balyasny():
    lines = (ROOT / "bam.txt").read_text().splitlines()
    cap = dt.date.fromisoformat(re.search(r"\d{4}-\d\d-\d\d", lines[0])[0])
    old = {"partial": f"官网有人机验证，列表停在 {cap.isoformat()}"} if (TODAY - cap).days > 3 else {}
    out = []
    for l in lines[1:]:
        if l.count("|") < 3: continue
        t, req, loc, ago = [x.strip() for x in l.rsplit("|", 3)]
        n = re.search(r"\d+", ago); n = int(n[0]) if n else (1 if "Yesterday" in ago else 0)
        multi = re.match(r"\d+ Locations", loc)
        out.append(dict(id=req, title=t, dept="", loc=f"{loc.split()[0]} 个地点" if multi else loc, posted=(cap - dt.timedelta(n)).isoformat(),
            url="https://bambusdev.my.site.com/s/", html="", us=True, note=f"官网没有单独链接：打开列表后搜索 {req}" + ("。官网列表只写了地点数量，需确认含美国" if multi else ""), asof=cap.isoformat(), **old))
    return out

SOURCES = dict(blackstone=blackstone, xtx=lambda: greenhouse("xtxmarketstechnologies"), point72=lambda: greenhouse("point72"),
    bam=balyasny, mlp=millennium, janestreet=lambda: greenhouse("janestreet"), hrt=lambda: greenhouse("wehrtyou"), deshaw=deshaw,
    optiver=lambda: greenhouse("optiverus"), imc=lambda: greenhouse("imc"), aqr=lambda: greenhouse("aqr"), anthropic=lambda: greenhouse("anthropic"),
    bridgewater=lambda: greenhouse("bridgewater89") + greenhouse("bridgewatercampusrecruiting"), drw=lambda: greenhouse("drweng"))

# --- rules -----------------------------------------------------------------------------
CATS = [
 ("Fund Flow", R(r"fund[- ]?flows?\b")),
 ("Portfolio / 估值", R(r"^(?!.*(product|lounge|lending) portfolio)(?!.*\bportfolio management associate\s*$)(?!.*(deal|platform) pricing)(?!.*pricing platform).*(portfolio (finance|financing|construct|implement|analytic|optimi|solution|strateg|research|specialist|associate|analyst|management|pricing|valuation)|\bvaluations?\b|\bpricing|private equity valuation|financial evaluation)")),
 ("Portfolio / 估值", R(r"^(?!.*(researcher|research scientist|developer|engineer|post doctorate|advisor|architect|wealth management associate))(?!.*investment banking).*(\binvestments? (solutions?|strateg(y|ies))\b|\b(multi-?\s?asset|systematic|alternatives?|macro|sma|index|quantitative investment|specialized|outsourced cio|ocio) (investment |investing )?(solutions?|strateg(y|ies))\b)")),
 ("Treasury / 融资", R(r"treasur|liquidity|financing|portfolio finance|fund finance|central funding|financial resource|capital management|\brepo\b|collateral|margin|securities lending")),
 ("数据 / 分析", R(r"data associate|data (strateg|sourc|analy|scien|specialist|insight|research|curation)|alternative data|research data|market intelligence|sector analyst|analytics|quantitative (business )?analyst|quantitative strategist|business intelligence|proprietary research|MI-Data")),
 ("交易运营 / 风险", R(r"trad(e|ing) (support|operations|analyst|desk|assistant|services)|product control|middle office|mid office|back office|post-?trade|operations (analyst|specialist|associate|engineer)|risk (analyst|specialist|associate|engineer|modeler|manager)|\b(market|credit|portfolio) risk|investment services|clearing|settlement|futures operations|asset servicing|\bvaluation")),
 ("AI / 机器学习", R(r"\bAI\b|\bLLMs?\b|machine learning|deep learning|research engineer")),
 ("量化 / 交易", R(r"quant(itative)? research")),
 ("Markets / 结构化", R(r"prime (brokerage|finance|services|financing)|structur(er|ing)\b|\bstrats?\b|strategist|capital markets|securitized|delta one|sales (and|&) trading|global markets|\bmarkets\b.*(analyst|associate)|origination|syndicat|derivatives")),
 ("投资 / 组合", R(r"investment|financial evaluation|portfolio|fundamental|\bcredit\b|equit(y|ies)|research analyst|macro|index analyst|real estate|acquisitions|asset management|stock selection|implementation (specialist|researcher)|secondaries|infrastructure.*analyst|academy")),
 ("量化 / 交易", R(r"quant|\btrader\b|trading|algo(rithm)? dev|researcher|PhD fellowship")),
 ("产品 / 战略 / 财务", R(r"product (manage|strateg|financ|operat|associate|specialist)|strategy|FP&A|\bfinance\b|corporate development|business (analyst|operations|manager|systems analyst)|economic|fellows?\b")),
 ("BD / 客户", R(r"business development|distribution|client|private wealth|investor relations|RFP|institutional (sales|client)")),
]
BLOCK = R(r"discovery operations|human resources|all positions in|software|developer|counsel|legal|\btax\b|compliance|recruit|\bHR\b|talent|administrative|network|security|hardware|fpga|asic|facilit|payroll|account executive|enforcement|immigration|data cent(er|re)|compiler|linux|windows|desktop|storage|kubernetes|sourcing lead|procurement|architect|privacy|travel|audit|surveillance|educator|instructor|teaching|interest form|connect with us|chess|marketing|communications|event|workplace|IT operations|infrastructure engineer|outcomes manager|geopolit|content associate|talent")
ENG = R(r"\bengineer(ing)?\b")
ENG_OK = R(r"\bAI\b|machine learning|research engineer|risk engineer|analytics engineer|trading operations engineer")
SENIOR = R(r"\bsenior\b|\bsr\b|\bstaff\b|principal|director|\bhead\b|\blead\b|managing|experienced|portfolio manager|\bVP\b|\bAVP\b|risk manager|chief(?! investment office)|delivery manager|engineering manager")
VP, VP_OK = R(r"vice president"), R(r"(analyst|associate)\s*/\s*vice president")
EARLY = R(r"analyst|junior|graduate|intern\b|internship|early career|campus|associate|fellow|academy|discovery|launchpad|emerging talent|20(27|28)")
INTERN = R(r"\bintern\b|internship|summer (analyst|associate)|off-?cycle|futurefocus|quantfocus|launchpad|aqr discovery|fellowship|fellows\b")

NOT_SENIOR = R(r"analyst\s*/\s*senior analyst|chief of staff associate")
def low_pay(p):
    n = re.search(r"\$\s?(\d{2,3}),\d{3}", p); return int(n[1]) if n else 0
def us_first(loc):
    parts = [x.strip() for x in re.split(r"[;|]", loc) if x.strip()]
    return "; ".join(sorted(dict.fromkeys(parts), key=lambda x: not US.search(x)))
def category(t): return next((n for n, r in CATS if r.search(t)), None)
SKIP = R(r"^(?=.*2028)(?=.*(\bsummer\b|\bintern(ship)?s?\b))")   # the user does not want 2028 summer programmes
def relevant(t):
    if SKIP.search(t): return False
    if R(r"fund[- ]?flows?\b").search(t): return True
    if BLOCK.search(t) and not R(r"data (sourcing|strateg)").search(t): return False
    if ENG.search(t) and not ENG_OK.search(t): return False
    return category(t) is not None

NUM = {"zero":0,"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"ten":10}
EXP = R(r"(?<!over )(?<!past )\b(\d{1,2}|zero|one|two|three|four|five|six|seven|eight|ten)\s*(\+|or more|plus)?\s*(?:(?:-|–|—|to)\s*(\d{1,2}|one|two|three|four|five|six|seven|eight|ten)\s*\+?)?\s*(?:\+\s*)?years?")
_N = r"(\d{1,2}|zero|one|two|three|four|five|six|seven|eight|ten)"
SPREAD = [R(r"\bbetween\s+" + _N + r"\s*(?:years?\s*)?(?:and|to|-|–|—)\s*" + _N + r"(?=\s*\+?\s*years?)"),   # between 1 and 5 years
          R(r"\b" + _N + r"\s*years?\s*(?:to|-|–|—)\s*" + _N + r"(?=\s*\+?\s*years?)")]                      # 1 year to 5 years
def years(t):
    """Highest explicit minimum -> (years, label, only_preferred). Reads line by line so firm history never counts."""
    best = None
    for line in t.split("\n"):
        for r in SPREAD: line = r.sub(r"\1-\2", line)   # one range, not just its upper number
        for s in re.split(r"(?<=[a-z)]\.)\s+(?=[A-Z])|;\s+", line):
            for m in EXP.finditer(s):
                near = s[max(0, m.start()-90):m.end()+110]
                if not (re.search(r"experience|background|working in|worked", near, re.I) or re.match(r"['’]?\s+(in|at|as|within|of)\b", s[m.end():])): continue
                if re.search(r"founded|our (firm|history)|\bvest(s|ed|ing)?\b|for (the )?(past|last|over|more)|years? of (study|age|college|university)|years? old|graduation date|conclusion of", near, re.I): continue
                lo = int(NUM.get(m[1].lower(), m[1] if m[1].isdigit() else 0)); hi = m[3] and int(NUM.get(m[3].lower(), m[3] if m[3].isdigit() else 0))
                if lo > 15: continue
                if re.search(r"\bup to (a maximum of )?$", s[:m.start()], re.I): lo, hi = 0, lo
                pref = bool(re.search(r"\bpreferred\.?$", s.strip()) or re.search(r"preferred:?\s*$", s[:m.start()], re.I))
                if best is None or (not pref, lo) > (not best[3], best[0]): best = (lo, hi, m[2], pref)
    if not best: return None, "", False
    lo, hi, plus, pref = best
    return lo, (f"{lo}–{hi} 年经验" if hi else f"{lo}{'+' if plus else ''} 年经验") + ("（优先，非硬性）" if pref else ""), pref

MON = dict(jan=1, feb=2, mar=3, apr=4, may=5, jun=6, jul=7, aug=8, sep=9, oct=10, nov=11, dec=12)
SEA = dict(spring="春", summer="夏", fall="秋", winter="冬")
WHEN = r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+|(spring|summer|fall|winter)\s+)?(20\d\d)"
SPAN, BY = R(r"\b" + WHEN + r"\s*(?:-|–|—|and|or|to|through)\s*" + WHEN), R(r"\bby\s+" + WHEN)
def when(mon, sea, y): return f"{y}/{MON[mon.lower()]}" if mon else f"{y} {SEA[sea.lower()]}" if sea else y
def graduation(t):
    for l in t.split("\n"):
        for s in re.split(r"(?<=[a-z)]\.)\s+", l):
            if not re.search(r"graduat|conferred|degree", s, re.I): continue
            m = SPAN.search(s)
            if m: return f"{when(*m.groups()[:3])}–{when(*m.groups()[3:])} 毕业"
            m = BY.search(s)
            if m and re.search(r"graduat", s, re.I): return f"{when(*m.groups())} 前毕业"
    return ""
def experience(t, title):
    """-> (minimum years or None, label shown on the page, only_preferred). The label is never empty."""
    intern = bool(INTERN.search(title))
    if len(t) < 200: return None, "实习岗，暂时读不到公告" if intern else "暂时读不到公告，经验待确认", False
    y, label, pref = years(t)
    if label: return y, label, pref
    student = R(r"current (university )?student|currently (pursuing|enrolled)|\bpursuing (a|an|either|your|their)\b|pursuit of|full-time (student|degree)|for students|to students|student interested|approaching their final year|penultimate year|degree expected")
    grad, none = graduation(t), R(r"(no (previous|prior) [\w ]{0,20}experience|(previous|prior) [\w ]{0,30}experience is not) ?(is )?(necessary|required|needed)?").search(t)
    fellow = R(r"fellow").search(title)
    if R(r"post-?doc").search(title): who = "博士后"
    elif fellow: who = "应届生" if re.search(r"degree conferred", t, re.I) else ""
    elif intern: who = "在读学生"
    elif grad or (R(r"graduate\b|campus|new grad|20(27|28)").search(title)): who = "应届生"
    else: who = ""
    parts = [p for p in (who, grad, "不要求金融经验" if none else "") if p]
    return None, "，".join(parts) or "公告未写年限", False

CITY = [(r"new york(?: city)?|\bNYC\b", "New York, NY"), (r"greenwich", "Greenwich, CT"), (r"stamford", "Stamford, CT"), (r"westport", "Westport, CT"), (r"miami", "Miami, FL"), (r"west palm beach", "West Palm Beach, FL"), (r"palm beach", "Palm Beach, FL"),
 (r"chicago", "Chicago, IL"), (r"san francisco", "San Francisco, CA"), (r"los angeles", "Los Angeles, CA"), (r"santa monica", "Santa Monica, CA"), (r"palo alto", "Palo Alto, CA"), (r"menlo park", "Menlo Park, CA"), (r"seattle", "Seattle, WA"), (r"houston", "Houston, TX"), (r"austin", "Austin, TX"),
 (r"dallas", "Dallas, TX"), (r"boston", "Boston, MA"), (r"jersey city", "Jersey City, NJ"), (r"princeton", "Princeton, NJ"), (r"new jersey", "New Jersey"), (r"washington,? d\.?c", "Washington, DC"), (r"philadelphia", "Philadelphia, PA"), (r"denver", "Denver, CO"), (r"boulder", "Boulder, CO"), (r"atlanta", "Atlanta, GA"), (r"remote", "Remote")]
STATES = dict(zip("alabama alaska arizona arkansas california colorado connecticut delaware florida georgia hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada new_hampshire new_jersey new_mexico new_york north_carolina north_dakota ohio oklahoma oregon pennsylvania rhode_island south_carolina south_dakota tennessee texas utah vermont virginia washington west_virginia wisconsin wyoming".split(),
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()))
SITE = {"jacksonville": "FL", "cary": "NC", "whippany": "NJ", "wilmington": "DE", "charlotte": "NC", "tampa": "FL", "irving": "TX"}
def places(loc):
    """One source location string -> short US places, New York first"""
    out = []
    for part in [x.strip() for x in re.split(r"[;|]", loc) if x.strip()]:
        x = re.sub(r",?\s*(United States( of America)?|USA?)\s*$", "", re.sub(r"\bNYC\b|New York City", "New York", part), flags=re.I).strip(" ,-")
        m = re.fullmatch(r"([A-Za-z.'’ -]+), ?([A-Za-z ]+)", x); st = m and (STATES.get(m[2].strip().lower().replace(" ", "_")) or (m[2].strip() if m[2].strip() in STATES.values() else None))
        known = m and next((n for p, n in CITY if re.fullmatch(p, m[1].strip(), re.I)), None)
        if st and known and not known.endswith(st): st = None   # "Chicago, New York City" is two cities
        s0 = re.sub(r"^United States\s*-\s*", "", part); first = x.split(",")[0].strip()
        if st: out.append("Washington, DC" if m[1] == "Washington" and st == "DC" else f"{m[1].strip()}, {st}")
        elif s0 != part and s0.lower().replace(" ", "_") in STATES: out.append("New York, NY" if s0 == "New York" else s0)
        elif x in ("NY", "New York"): out.append("New York, NY")
        elif first.lower() in SITE: out.append(f"{first}, {SITE[first.lower()]}")
        else: out += scan(part)
    out = list(dict.fromkeys(out)); real = [o for o in out if o != "美国"]
    return sorted(real or out or ["美国"], key=lambda n: (n == "Remote", n != "New York, NY"))
def scan(loc):
    """Any source format -> short US places, New York first: ['New York, NY', 'Miami, FL']"""
    hits = sorted((m.start(), n) for p, n in CITY for m in [R(p).search(loc)] if m)
    out = list(dict.fromkeys(n for _, n in hits))
    if "Jersey City, NJ" in out and "New Jersey" in out: out.remove("New Jersey")
    if "West Palm Beach, FL" in out and "Palm Beach, FL" in out: out.remove("Palm Beach, FL")
    if out: return sorted(out, key=lambda n: (n == "Remote", n != "New York, NY"))
    m = re.match(r"(\d+) 个地点", loc)
    if m: return [m[0]]
    first = us_first(loc).split(";")[0]; first = re.sub(r",?\s*(United States( of America)?|USA?)\s*$", "", first).strip(" ,")
    return [first or "美国"]
def brief(ps): return " / ".join(ps) if len(ps) <= 2 else f"{ps[0]} 等 {len(ps)} 地"

STEM = R(r"will not sponsor[^.]{0,200}(not enrolled in|do not graduate with)[^.]{0,120}(field|degree)")
NO = R(r"(?:not|n['’]t|never) (?:be )?(?:require|need|eligible for|offer|provide)\b[^.;\n]{0,70}sponsorship|unable to consider[^.\n]{0,60}sponsorship|without the need for[^.\n]{0,40}sponsorship|sponsorship is not (offered|available|provided)|(will|do|does|can|are) ?not (currently )?(able to )?(offer |provide )?(visa |immigration |employment )?sponsor|unable to (offer |provide )?(visa |immigration )?sponsor|without (the need for )?(current or future )?(visa |employer |employment |immigration )*sponsorship|not eligible for (visa |immigration )?sponsorship")
YES = R(r"w\s?e\s+do\s+pro\s?vide\s+(immigration|visa)\s+sponsorship|we do sponsor visas|supporti\s?v\s?e of US immigration sponsorship|visa sponsorship (is )?(where necessary|available|provided)|(offer|provide)s? (visa|immigration) sponsorship")
CIT = R(r"must be (a )?(U\.?S\.?|United States) citizen|U\.?S\.? citizenship (is )?required")
def sentence(t, m):
    a = max(t.rfind(". ", 0, m.start()), t.rfind("\n", 0, m.start())) + 1
    if t[a:].lstrip()[:1].islower(): a = max(t.rfind("\n", 0, m.start()) + 1, a - 160)
    b = min([x for x in (t.find(". ", m.end()), t.find("\n", m.end())) if x > 0] or [len(t)])
    return re.sub(r"\s+", " ", t[a:b+1]).strip()[:260]
def sponsor(t, title, co):
    y, n, c = YES.search(t), NO.search(t), CIT.search(t)
    s = STEM.search(t)
    if s: return "stem", sentence(t, s), "job"
    # an explicit refusal (e.g. Anthropic Fellows) beats the generic company boilerplate
    if n or c: return "no", sentence(t, n or c), "job"
    if y: return "yes", (co["quote"].split("（")[0] if co["id"] == "anthropic" else sentence(t, y)), "job"
    p = co["policy"]
    if p == "intern": return ("policy", co["quote"], "company") if R(r"\bintern(ship)?\b").search(title) else ("unknown", "", "")
    if p == "full": return ("unknown", "", "") if INTERN.search(title) else ("policy", co["quote"], "company")
    if p == "yes" and co["id"] != "anthropic": return "policy", co["quote"], "company"
    if p == "varies": return "varies", co["quote"], "company"
    return "unknown", "", ""

PAY = re.compile(r"\$\s?\d{2,3}(?:,\d{3})(?:\.\d\d)?(?:\s*(?:USD)?\s*(?:-|–|—|to|and)\s*\$?\s?\d{2,3},\d{3}(?:\.\d\d)?)?|\$\s?\d{2,3}K?\s*(?:-|–|to)\s*\$?\s?\d{2,3}K|\$\s?\d{2,3}(?:\.\d\d)?\s*(?:per|/|an)\s*hour")
def salary(t):
    for m in PAY.finditer(t):
        if re.search(r"salary|base|compensation|pay|wage|hour|annual", t[max(0, m.start()-200):m.end()+120], re.I):
            if low_pay(m[0]) and low_pay(m[0]) < 50:
                if re.search(r"month", t[max(0, m.start()-120):m.end()+60], re.I): return re.sub(r"\s+", " ", m[0]) + " / 月"
                continue
            return re.sub(r"\.00\b", "", re.sub(r"\s+", " ", m[0]))
    return ""
def duties(h):
    m = re.search(r"(responsibilit|what you.ll (do|be doing)|you will|your role|the role|the opportunity|job description|position overview)", h, re.I)
    items = [plain(x) for x in re.findall(r"<li[^>]*>(.*?)</li>", h[m.start():] if m else h, re.S | re.I)]
    items = [re.sub(r"\s+", " ", i) for i in items if 25 < len(i)]
    if items: return [i[:230] + ("…" if len(i) > 230 else "") for i in items[:3]]
    for s in re.split(r"(?<=[.])\s+", plain(h)):
        if re.search(r"you will|seek|responsib|looking for", s, re.I) and len(s) > 40: return [re.sub(r"\s+", " ", s)[:300]]
    return []

BASE = {"Fund Flow": 9, "Portfolio / 估值": 3, "Markets / 结构化": 3, "数据 / 分析": 3, "Treasury / 融资": 3, "交易运营 / 风险": 3, "投资 / 组合": 2, "产品 / 战略 / 财务": 2, "量化 / 交易": 1, "AI / 机器学习": 1, "BD / 客户": 2}
def rate(title, cat, t, yrs):
    s, why = BASE[cat], [cat + " 方向"]
    if R(r"\bsoftware engineer|research scientist").search(title): s -= 1
    if EARLY.search(title): s += 1; why.append("初级职称")
    if R(r"university graduate|campus|\bgraduate\b|new grad|20(27|28)|intern\b|internship").search(title): s += 1; why.append("校招或实习项目")
    if yrs is not None:
        if yrs <= 2: s += 1; why.append(f"经验要求 {yrs} 年起")
        elif yrs == 3: why.append("经验要求 3 年起，略高")
        else: s -= 3; why.append(f"经验要求 {yrs} 年起，偏高")
    if re.search(r"\bpython\b|\bSQL\b", t, re.I): s += 1; why.append("用到 Python/SQL")
    phd = R(r"ph\.?d").search(title) and not R(r"MS/PhD|BS/MS").search(title) or R(r"(current(ly)?|pursuing|must have|requires?|hold) (a |an )?ph\.?d").search(t) and not R(r"bachelor|master|undergraduate|\bBS\b|\bB\.S").search(t)
    if phd: s -= 3; why.append("面向 PhD")
    if R(r"economics").search(t): s += .5; why.append("提到 Economics 背景")
    return ("high" if s >= 5 else "mid" if s >= 3 else "low"), why, bool(phd)

def build(cid, c, j, k, p, day):
    t = plain(j["html"]); cat = category(j["title"]); yrs, ylabel, pref = experience(t, j["title"]); ps = places(j["loc"])
    m, why, phd = rate(j["title"], cat, t, None if pref else yrs); sv, sq, ss = sponsor(t, j["title"], c)
    tt = re.sub(r"assistant vice president|\bAVP\b|senior analyst", "", j["title"], flags=re.I) if c.get("bank") else j["title"]   # AVP is a 3-5 year grade at banks
    senior = bool(SENIOR.search(tt) or (VP.search(tt) and not VP_OK.search(tt)) or ((yrs or 0) >= 5 and not pref)) and not NOT_SENIOR.search(j["title"])
    pay = salary(t) or j.get("pay", "")
    # Anthropic rarely states years; a base floor of $230K+ is not an entry-level opening
    if cid == "anthropic" and low_pay(pay) >= 230: senior = True; why.append("起薪很高，按资深岗处理")
    return dict(key=k, co=cid, title=j["title"].strip(), dept=j["dept"], loc="; ".join(ps), place=brief(ps), posted=j["posted"], url=j["url"], cat=cat,
        type="intern" if INTERN.search(j["title"]) else "full", exp=ylabel, pay=pay, duties=duties(j["html"]), match=m, why=why, phd=phd, senior=senior,
        sp=sv, spq=sq, sps=ss, note=j.get("note", ""), first=p.get("first", day), last=day, open=True, reopened=p.get("reopened", ""), verified=True)

def update(cid, c, raw, count, old, base, day):
    """Merges one company's freshly read roles into the saved ones. -> number kept"""
    c["checked"] = raw[0].get("asof") or day; partial = next((j["partial"] for j in raw if j.get("partial")), "")
    if partial: c["partial"] = [partial]
    seen = set()
    for j in raw:
        if j.get("keep"): seen.add(f"{cid}-{j['id']}"); old[f"{cid}-{j['id']}"]["last"] = day; continue
        if not (j.get("us") or US.search(j["loc"])) or not relevant(j["title"]): continue
        k = f"{cid}-{j['id']}"; seen.add(k); p = old.get(k, {"first": base}); rec = build(cid, c, j, k, p, day)
        if "open" in p and not p["open"]: rec["reopened"] = day
        old[k] = rec
    for k, p in old.items():
        if p["co"] == cid and k not in seen and p.get("open") and not partial: p["open"] = False; p["closed"] = day
    c["scanned"] = count or len(raw); return len(seen)

def why(e):
    err = (getattr(e, "stderr", None) or b"").decode("utf-8", "replace").strip().splitlines()
    return type(e).__name__ + ": " + (err[-1] if err else str(e))[:140]

def apply_pc(pc, cos, old):
    """Companies that refuse cloud servers are read on a home computer, which uploads pc.json (see pc.py)."""
    for cid, d in pc["companies"].items():
        c = cos[cid]; c.pop("error", None); c.pop("partial", None); c.update(checked=d["day"], scanned=d["scanned"])
        if d["day"] < (TODAY - dt.timedelta(1)).isoformat(): c["partial"] = [f"由电脑读取，上次是 {d['day']}"]
        for k in [k for k, p in old.items() if p["co"] == cid]: del old[k]
        old.update({r["key"]: r for r in d["jobs"]}); print(f"{cid:11} from computer {d['day']}  kept {len(d['jobs'])}")

def finish(state, old, cos, day):
    cutoff = (TODAY - dt.timedelta(30)).isoformat()
    for k in [k for k, p in old.items() if not p["open"] and p["closed"] < cutoff]: del old[k]
    for k in [k for k, p in old.items() if SKIP.search(p["title"])]: del old[k]
    for p in old.values():   # rows a source could not refresh today
        if category(p["title"]) == "Portfolio / 估值": p["cat"] = "Portfolio / 估值"
    for p in old.values():   # rows closed before these fields existed
        if "place" not in p: ps = places(p["loc"]); p.update(loc="; ".join(ps), place=brief(ps), exp=p["exp"] + "经验" if p["exp"] else "公告未写年限")
    state["jobs"] = old; (ROOT / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1))
    rows = sorted(old.values(), key=lambda j: (j["posted"] or j["first"]), reverse=True)
    meta = dict(updated=dt.datetime.now().astimezone().isoformat(timespec="minutes"), day=day, started=state["started"], companies=list(cos.values()))
    (ROOT / "site/meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    (ROOT / "site/jobs.json").write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n")
    o = [r for r in rows if r["open"]]
    print("open", len(o), "| default view", sum(not r["senior"] and not r["phd"] for r in o), "| new today", sum(r["first"] == day for r in o))

def main():
    pcf = ROOT / "pc.json"; pc = json.loads(pcf.read_text()) if pcf.exists() else {"companies": {}}
    if "--pc" in sys.argv:   # a new upload arrived: merge it, read nothing else again
        state = json.loads((ROOT / "state.json").read_text()); cos = {c["id"]: c for c in json.loads((ROOT / "site/meta.json").read_text())["companies"]}
        apply_pc(pc, cos, state["jobs"]); return finish(state, state["jobs"], cos, TODAY.isoformat())
    cos = {c["id"]: c for c in json.loads((ROOT / "companies.json").read_text())}
    sp = ROOT / "state.json"
    state = json.loads(sp.read_text()) if sp.exists() else {"jobs": {}, "started": TODAY.isoformat()}
    old, day = state["jobs"], TODAY.isoformat()
    for k in [k for k, p in old.items() if cos[p["co"]].get("bank") and banks.BLOCK.search(p["title"])]: del old[k]   # rules became stricter
    pool = ThreadPoolExecutor(6)
    third = pool.submit(thirdparty.collect, get, relevant)
    seeded = set(state.setdefault("seeded", sorted({p["co"] for p in old.values()})))
    store, bank = banks.sources(get, relevant, lambda p: thirdparty.ld_jobs(p) or {}, [k[4:] for k, p in old.items() if p["co"] == "ubs" and p["open"]])
    fresh = {cid for cid, d in pc["companies"].items() if d["day"] >= (TODAY - dt.timedelta(1)).isoformat()}   # already read on the computer
    bpool = ThreadPoolExecutor(8); bfut = {cid: bpool.submit(fn) for cid, fn in bank.items() if cid not in fresh}
    futures = {**{cid: pool.submit(fn) for cid, fn in SOURCES.items() if cid not in fresh}, **bfut}
    for cid, fut in futures.items():
        c = cos[cid]
        try:
            raw = fut.result(); count = None
            if cid in bank: raw, count = raw
            if not raw: raise RuntimeError("source returned 0 jobs")
        except Exception as e:
            if cid in pc["companies"]: continue   # older upload from the computer is used below
            c["error"] = why(e)
            print("FAIL", cid, c["error"], file=sys.stderr); continue   # keep yesterday's rows, never mark them closed
        pc["companies"].pop(cid, None)
        base = day if cid in seeded else state["started"]   # a newly added company is not "new today"
        kept = update(cid, c, raw, count, old, base, day); seeded.add(cid); print(f"{cid:11} scanned {c['scanned']:4}  kept {kept}")
    apply_pc(pc, cos, old)
    tp, tpfail = third.result()
    for k in [k for k, p in old.items() if not p.get("verified", True)]: del old[k]   # drop rows from the old search-based method
    for cid, rows in tp.items():
        c = cos[cid]; c["checked"] = day
        if tpfail[cid]: c["partial"] = tpfail[cid]
        seen = set()
        for j in rows:
            if not US.search(j["loc"]) or not relevant(j["title"]): continue
            k = f"{cid}-{j['id']}"; p = old.get(k, {}); closed = j["xv"] == "closed"
            if closed and not p and j["closed"] < (TODAY - dt.timedelta(30)).isoformat(): continue
            rec = build(cid, c, j, k, p, day); rec.update(xv=j["xv"], xs=j["xs"], open=not closed)
            if not j["official"]: rec["note"] = "第三方没有给出官网链接，请到公司官网搜索同名岗位"
            if closed: rec["closed"] = j["closed"] or day; rec["reopened"] = ""
            seen.add(k); old[k] = rec
        for k, p in old.items():
            if p["co"] == cid and k not in seen and p.get("open") and not tpfail[cid]: p["open"] = False; p["closed"] = day
        print(f"{cid:11} third-party kept {len(seen)}")
    store.save(); state["seeded"] = sorted(seeded); state["full"] = day; finish(state, old, cos, day)
    errs = [c["name"] for c in cos.values() if c.get("error")]
    if errs: print("SOURCES FAILED:", ", ".join(errs)); sys.exit(2)
if __name__ == "__main__": main()
