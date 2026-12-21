"""Bulge-bracket banks. Official public career sources only, within each site's robots.txt:
GS  - its Oracle career site for professionals; campus roles as higher.gs.com/roles pages (the only path robots allows), found through Simplify
MS  - Eightfold careers API (the tal.net campus board refuses Claude, so it is not read)
JPM - Oracle career site; when that is down, Simplify's list (marked partial, never used to close roles)
BofA - careers site search service; Citi - jobs.citi.com sitemap + job pages; Barclays, Deutsche - Workday; UBS - job board pages"""
import datetime as dt, html, json, re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "banks.json"          # job text, re-read every 14 days
R = lambda p: re.compile(p, re.I)
BLOCK = R(r"private client (investment|advis)|investment phone|private bank\b.{0,40}investment (professional|specialist)|national client team|forest|loan origination|credit ops underwriter|shareholder services|business banking|financial advis|advisor|client (service|associate|relationship)|registered client|\bbranch\b|teller|mortgage loan|home loan|\bbanker\b|relationship (manager|banker)|small business|consumer|merrill|call cent|contact cent|fraud|\bAML\b|\bKYC\b|sanctions|financial crime|onboarding|technology (analyst|associate|support|,)|full.?stack|front.?end|back.?end|\bjava\b|\bSRE\b|site reliability|devops|cloud|cyber|application support|production (support|management)|scrum|program manager|project manager|office manager|receptionist|executive assistant|business execution|corporate (services|security)|real estate services|returnship|apprentice|sophomore|wealth management (associate|analyst) -|marcus|loan (officer|servic|closer|processor)|collections|card|payments? (operations|processing)|private bank.*(analyst|associate) advis|people organization|fiduciary|trust officer|insurance (agent|sales)|technical (lead|program)|engineering manager|solutions? engineer|\bQA\b|tester|controls? (officer|testing)|SAFE act|registered wealth|documentation admin|check operations|credit assistance|credit support|\bHCM\b|sarbanes|financial planning|wealth management associate|treasury (product )?sales|virtual engagement|commercial real estate|account administrator|client experience|forward deployed|python|alumni|data modeler|merchant|retail bank|human capital|\bUX\b|account opening|trust analys|regulatory reporting|branch")
SENIOR = R(r"(?<!assistant )(?<!associate/)(?<!associate / )(?<!associate or )vice president|\bVP\b|\bSVP\b|\bC1[3-9]\b|director|managing|principal|\bhead\b|\bsenior (vice|manager|banker)|\bsenior\b|\bsr\b|\blead\b|manager\b|officer\b|executive|\bED\b|leader\b")
US_CITY = "new-york|jersey-city|long-island-city|brooklyn|wilmington|tampa|irving|dallas|jacksonville|chicago|san-francisco|los-angeles|miami|houston|boston|stamford|greenwich|getzville|buffalo|charlotte|atlanta|washington|philadelphia|palo-alto|fort-lauderdale|florence|o-fallon|sioux-falls|new-castle|rutherford|warren"

def load(): return json.loads(CACHE.read_text()) if CACHE.exists() else {}
class Store:
    def __init__(s): s.d = load(); s.today = dt.date.today()
    def get(s, key, fn):
        c = s.d.get(key)
        if c and c["at"] > (s.today - dt.timedelta(14)).isoformat(): c["seen"] = s.today.isoformat(); return c["v"]
        v = fn(); s.d[key] = dict(at=s.today.isoformat(), seen=s.today.isoformat(), v=v); return v
    def save(s):
        cut = (s.today - dt.timedelta(30)).isoformat()
        CACHE.write_text(json.dumps({k: v for k, v in s.d.items() if v["seen"] > cut}, ensure_ascii=False))

def sources(get, relevant, build_ld, known=()):
    """known: UBS job ids still open in our list (its board shows only the newest 50 per search)"""
    st = Store()
    want = lambda t: relevant(t) and not BLOCK.search(t) and not SENIOR.search(re.sub(r"assistant vice president|\bAVP\b", "", t, flags=re.I).replace("Associate/Vice President", "Associate"))
    def details(key, items, fn, n=4):
        def one(x):
            try: return dict(x, **st.get(f"{key}-{x['id']}", lambda: fn(x)))
            except Exception: return dict(x, html="", nodetail=True)
        with ThreadPoolExecutor(n) as ex: out = list(ex.map(one, items))
        bad = sum(1 for o in out if o.get("nodetail"))
        if bad: print(f"  note: {key}: {bad} of {len(out)} job texts could not be read")
        return out

    def simplify(pattern):
        out = []
        for r in ("New-Grad-Positions", "Summer2027-Internships"):
            for x in json.loads(get(f"https://raw.githubusercontent.com/SimplifyJobs/{r}/dev/.github/scripts/listings.json")):
                if re.search(pattern, x["company_name"], re.I) and x["active"] and x.get("is_visible", True): out.append(x)
        return out
    def oracle(key, host, site, link):
        api, off, total, rows = f"https://{host}/hcmRestApi/resources/latest", 0, 1, []
        while off < total:
            x = json.loads(get(f"{api}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations&finder=findReqs;siteNumber={site},limit=200,offset={off},sortBy=POSTING_DATES_DESC"))["items"][0]
            total = x["TotalJobsCount"]; rows += x["requisitionList"]; off += 200
            if not x["requisitionList"]: break
        items = []
        for r in rows:
            locs = [r["PrimaryLocation"]] + [s["Name"] for s in r.get("secondaryLocations") or [] if s.get("Name")]
            if any("United States" in l for l in locs) and want(r["Title"]):
                items.append(dict(id=str(r["Id"]), title=r["Title"], dept="", loc="; ".join(l for l in locs if "United States" in l), posted=r["PostedDate"], url=link.format(r["Id"])))
        def text(x):
            i = json.loads(get(f"{api}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%22{x['id']}%22,siteNumber={site}"))["items"][0]
            return dict(html="".join(i.get(k) or "" for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr", "CorporateDescriptionStr")))
        return details(key, items, text), len(rows)

    def gs():
        out, n = oracle("gs", "hdpc.fa.us2.oraclecloud.com", "LateralHiring", "https://higher.gs.com/roles/{}")
        ids, camp = {o["id"] for o in out}, []
        for x in simplify(r"goldman"):
            m = re.search(r"/roles/(\d+)|/job/(\d+)", x["url"]); rid = m and (m[1] or m[2])
            if rid and rid not in ids and "type=students" in x["url"]: ids.add(rid); camp.append(dict(id=rid, title=x["title"], dept="", loc="; ".join(x["locations"]), posted=dt.date.fromtimestamp(x["date_posted"]).isoformat(), url=f"https://higher.gs.com/roles/{rid}?type=students"))
        def role(x):
            r = json.loads(re.search(r'__NEXT_DATA__"[^>]*>(.*?)</script>', get(x["url"]), re.S)[1])["props"]["pageProps"]["role"]
            return dict(title=r["jobTitle"], html=r["descriptionHtml"], loc="; ".join(f"{l['city']}, {l['state']}, {l['country']}" for l in r["locations"]))
        return out + [c for c in details("gsc", camp, role, 2) if want(c["title"]) and "Engineering Division" not in c["title"]], n

    def jpm():
        link = "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001/job/{}"
        try: return oracle("jpm", "jpmc.fa.oraclecloud.com", "CX_1001", link)
        except Exception:
            out = []
            for x in simplify(r"jp ?morgan|j\.p\. ?morgan"):
                m = re.search(r"/job/(\d+)", x["url"]); us = [l.replace("NYC", "New York, NY") for l in x["locations"] if l == "NYC" or re.search(r", [A-Z]{2}$", l) and not l.endswith(("UK", "ON", "QC"))]
                if m and us and want(x["title"]): out.append(dict(id=m[1], title=x["title"], dept="", loc="; ".join(us), posted=dt.date.fromtimestamp(x["date_posted"]).isoformat(), url=link.format(m[1]), html="", partial="官网职位系统暂时打不开，这里只有 Simplify 收录的部分岗位", note="来自 Simplify，官网暂时没有核实到"))
            return out, len(out)

    def ms():
        api, start, total, pos = "https://morganstanley.eightfold.ai/api/pcsx", 0, 1, []
        def page(s): return json.loads(get(f"{api}/search?domain=morganstanley.com&query=&location=United%20States&start={s}"))["data"]
        first = page(0); size = len(first["positions"]) or 10
        with ThreadPoolExecutor(3) as ex: pages = [first] + list(ex.map(page, range(size, first["count"], size)))
        pos = {p["id"]: p for g in pages for p in g["positions"]}
        items = [dict(id=str(p["id"]), title=p["name"], dept=p.get("department") or "", loc="; ".join(p["locations"]), posted=dt.date.fromtimestamp(p["postedTs"]).isoformat(), url=f"https://morganstanley.eightfold.ai/careers/job/{p['id']}") for p in pos.values() if want(p["name"])]
        return details("ms", items, lambda x: dict(html=json.loads(get(f"{api}/position_details?position_id={x['id']}&domain=morganstanley.com&hl=en"))["data"].get("jobDescription") or ""), 3), len(pos)

    def bofa():
        base, rows = "https://careers.bankofamerica.com", []
        d = json.loads(get(f"{base}/services/jobssearchservlet?start=0&rows=4000&search=jobsByCountry&searchstring=United+States")); rows += d["jobsList"]   # it ignores start > 0
        if len(rows) < d["totalMatches"]: raise RuntimeError("job list was cut short")
        d = json.loads(get(f"{base}/services/campusjobssearchservlet?start=0&rows=200&search=getAllJobs")); rows = [x for x in rows + d["jobsList"] if x["country"] == "United States"]
        items = [dict(id=x["jobRequisitionId"], title=html.unescape(x["postingTitle"]), dept=x["lob"] or "", loc=f"{x['city']}, {x['state']}, United States", posted=dt.datetime.strptime(x["postedDate"], "%m/%d/%Y").date().isoformat(), url=base + x["jcrURL"]) for x in rows
                 if want(html.unescape(x["postingTitle"])) and (x["lob"] or "") not in ("Merrill Wealth Management", "Consumer & Small Business")]
        def text(x):
            jp = build_ld(get(x["url"])); return dict(html=html.unescape(jp.get("description") or ""))
        return details("bofa", items, text, 3), len(rows)

    def citi():
        sm = get("https://jobs.citi.com/sitemap.xml"); urls = re.findall(r"https://jobs\.citi\.com/job/([\w-]+)/([\w-]+)/287/(\d+)", sm)
        if not urls: raise RuntimeError("sitemap has no jobs")
        items = [dict(id=i, title=s.replace("-", " ").title(), dept="", loc=c, posted="", url=f"https://jobs.citi.com/job/{c}/{s}/287/{i}") for c, s, i in dict.fromkeys(urls) if re.fullmatch(US_CITY, c) and want(s.replace("-", " "))]
        def text(x):
            jp = build_ld(get(x["url"])); l = jp.get("jobLocation") or []; l = l if isinstance(l, list) else [l]
            loc = "; ".join(", ".join(str(a.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry") if a.get(k)) for a in ((y.get("address") or {}) for y in l))
            return dict(title=html.unescape(jp["title"]), html=html.unescape(jp.get("description") or ""), posted=(jp.get("datePosted") or "")[:10], loc=loc or x["loc"].replace("-", " "))
        return [x for x in details("citi", items, text, 3) if want(x["title"])], len(urls)

    def workday(key, host, tenant, site, facet):
        api = f"https://{host}/wday/cxs/{tenant}/{site}"
        facets = {}
        def walk(fs):
            for f in fs:
                if f.get("facetParameter") == facet[0]: facets[facet[0]] = [v["id"] for v in f["values"] if re.search(facet[1], v.get("descriptor") or "")]
                if "values" in f: walk(f["values"])
        d = json.loads(get(api + "/jobs", dict(appliedFacets={}, limit=20, offset=0, searchText=""))); walk(d.get("facets", []))
        if not facets.get(facet[0]): raise RuntimeError("US filter not found")
        off, total, posts = 0, 1, []
        while off < total:
            d = json.loads(get(api + "/jobs", dict(appliedFacets=facets, limit=20, offset=off, searchText=""))); total = d["total"] or total
            if not d["jobPostings"]: break
            posts += d["jobPostings"]; off += 20
        def text(x):
            i = json.loads(get(api + x["path"]))["jobPostingInfo"]
            return dict(html=i["jobDescription"], posted=i.get("startDate", ""), url=i["externalUrl"], loc="; ".join([i.get("location", "")] + (i.get("additionalLocations") or [])) + ", United States")
        items = [dict(id=re.sub(r"-\d$", "", p["bulletFields"][0]), path=p["externalPath"], title=p["title"], dept="", loc=p["locationsText"] + ", United States", posted="", url=f"https://{host}/{site}{p['externalPath']}") for p in posts if p.get("title") and want(p["title"])]
        return details(key, list({i["id"]: i for i in items}.values()), text), len(posts)

    def ubs():
        rows = {}
        def data(u):
            raw = get(u); s = raw[raw.index('preLoadJSON" type="hidden" value="') + 34:]; return json.loads(html.unescape(s[:s.index('"')]))
        n = 0
        for site, lid in ((5012, 15231), (5131, 15232), (5012, 6017), (5131, 6011)):
            d = data(f"https://jobs.ubs.com/TGnewUI/Search/home/HomeWithPreLoad?partnerid=25008&siteid={site}&PageType=searchResults&SearchType=linkquery&LinkID={lid}")["searchResultsResponse"]; n = max(n, d["JobsCount"])
            for x in (d["Jobs"] or {}).get("Job") or []:
                q = {a["QuestionName"]: html.unescape(a["Value"] or "") for a in x["Questions"]}
                if "United States" in q.get("formtext23", "") and want(q["jobtitle"]): rows[q["reqid"]] = dict(id=q["reqid"], title=q["jobtitle"].strip(), dept=q.get("formtext21", "").strip(), loc=q["formtext23"], posted=dt.datetime.strptime(q["lastupdated"], "%d-%b-%Y").date().isoformat(), html=q.get("jobdescription", ""), url=f"https://jobs.ubs.com/TGnewUI/Search/home/HomeWithPreLoad?partnerid=25008&siteid={site}&PageType=JobDetails&jobid={q['reqid']}")
        def text(x):
            d = data(x["url"])["Jobdetails"]; qs = d["JobDetailQuestions"]; return dict(html=" ".join(f"<p>{html.unescape(a.get('AnswerValue') or '')}</p>" for a in qs))
        def still(i):
            for site in (5012, 5131):
                u = f"https://jobs.ubs.com/TGnewUI/Search/home/HomeWithPreLoad?partnerid=25008&siteid={site}&PageType=JobDetails&jobid={i}"
                if data(u)["Jobdetails"]: return True
            return False
        gone = {i for i in known if i not in rows and not still(i)}
        keep = [i for i in known if i not in rows and i not in gone]
        return details("ubs", list(rows.values()), text, 2) + [dict(id=i, keep=True) for i in keep], n

    US = r", (AL|AZ|CA|CO|CT|DC|DE|FL|GA|IL|MA|MD|MI|MN|MO|NC|NJ|NV|NY|OH|OR|PA|TN|TX|UT|VA|WA|WI)\b|New York|Atlanta|Princeton|San Francisco|Wilmington|Boston|Chicago|Seattle|Miami|Dallas|Houston|Los Angeles|Santa Monica|Newport Beach|United States"
    return st, dict(blk=lambda: workday("blk", "blackrock.wd1.myworkdayjobs.com", "blackrock", "BlackRock_Professional", ("locations", US)), gs=gs, ms=ms, jpm=jpm, bofa=bofa, citi=citi, barclays=lambda: workday("barclays", "barclays.wd3.myworkdayjobs.com", "barclays", "External_Career_Site_Barclays", ("locations", r"New York|Whippany|Wilmington|San Francisco|Houston|Chicago|Boston|Menlo|Los Angeles|Dallas|Miami|Henderson|Seattle|United States")),
        db=lambda: workday("db", "db.wd3.myworkdayjobs.com", "db", "DBWebsite", ("Country", r"United States")), ubs=ubs)
