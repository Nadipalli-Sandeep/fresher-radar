"""One reader per hiring system. Each talks to the employer's own careers feed.

A reader returns (jobs, complete). `complete` is True only when the whole India
list was read, because only then does a missing job mean the job was closed.
Job dict: key, title, location, url, posted, desc, detail, employer, type, deadline, level
"""
from __future__ import annotations

import html
import json
import re

from .eligibility import closing_day, day_before, in_india, iso_day, to_text

INDIA_WD = "c4f78be1a8f14da0ab49ce1162348a5e"  # Workday uses one id for India on every employer's site


def job(key, title, location, url, posted=None, desc=None, detail=None, employer=None, type="", deadline=None, level=""):
    return {"key": str(key), "title": re.sub(r"\s+", " ", html.unescape(title or "")).strip(), "location": (location or "").strip(" ,;"),
            "url": url, "posted": iso_day(posted), "desc": desc, "detail": detail, "employer": (employer or "").strip() or None,
            "type": type or "", "deadline": closing_day(deadline), "level": level or ""}


# ------------------------------------------------------------------ Greenhouse
async def greenhouse(c, net):
    d = await net.json(f"https://boards-api.greenhouse.io/v1/boards/{c['slug']}/jobs")
    if c.get("tier") == 1 and d["jobs"] and not any(in_india((j.get("location") or {}).get("name") or "") for j in d["jobs"]):
        # Some employers write only "Hybrid" here and keep the city under "offices" (Cloudflare does)
        d = await net.json(f"https://boards-api.greenhouse.io/v1/boards/{c['slug']}/jobs?content=true")
    out = []
    for j in d["jobs"]:
        loc = (j.get("location") or {}).get("name") or ""
        if not in_india(loc):
            here = [o.get("location") or o.get("name") or "" for o in j.get("offices") or [] if in_india(o.get("location") or "") or in_india(o.get("name") or "")]
            loc = "; ".join(here[:4]) or loc
        if in_india(loc):
            out.append(job(j["id"], j["title"], loc, j["absolute_url"], j.get("first_published"), employer=j.get("company_name"),
                           detail=f"https://boards-api.greenhouse.io/v1/boards/{c['slug']}/jobs/{j['id']}", deadline=j.get("application_deadline")))
    return out, True


async def greenhouse_detail(j, net):
    d = await net.json(j["detail"])
    return {"desc": d.get("content"), "posted": iso_day(d.get("first_published")), "deadline": closing_day(d.get("application_deadline"))}


# ------------------------------------------------------------------ Lever
async def lever(c, net):
    host = "api.eu.lever.co" if c["ats"] == "lever-eu" else "api.lever.co"
    out, skip = [], 0
    while True:
        rows = await net.json(f"https://{host}/v0/postings/{c['slug']}?mode=json&limit=100&skip={skip}")
        for j in rows:
            cat = j.get("categories") or {}
            locs = cat.get("allLocations") or [cat.get("location") or ""]
            here = [x for x in locs if in_india(x)]
            if here or j.get("country") == "IN":
                body = [j.get("descriptionPlain") or ""]
                for part in j.get("lists") or []:
                    body += [part.get("text") or "", to_text(part.get("content"))]
                body.append(j.get("additionalPlain") or "")
                out.append(job(j["id"], j["text"], "; ".join(here or locs), j["hostedUrl"], j.get("createdAt"), "\n".join(body), type=cat.get("commitment") or ""))
        if len(rows) < 100:
            return out, True
        skip += 100


# ------------------------------------------------------------------ Ashby
async def ashby(c, net):
    d = await net.json(f"https://api.ashbyhq.com/posting-api/job-board/{c['slug']}?includeCompensation=true")
    out = []
    for j in d["jobs"]:
        if j.get("isListed") is False:
            continue
        places = [(j.get("location"), j.get("address"))] + [(x.get("location"), x.get("address")) for x in j.get("secondaryLocations") or []]
        here = [n for n, a in places if in_india(n or "", ((a or {}).get("postalAddress") or {}).get("addressCountry"))]
        if here:
            pay = (j.get("compensation") or {}).get("compensationTierSummary") or ""
            out.append(job(j.get("id") or j["jobUrl"].rstrip("/").split("/")[-1], j["title"], "; ".join(dict.fromkeys(x or "" for x in here)), j["jobUrl"],
                           j.get("publishedAt"), (j.get("descriptionPlain") or j.get("descriptionHtml") or "") + (f"\nSalary: {pay}" if pay else ""),
                           type=j.get("employmentType") or ""))
    return out, True


# ------------------------------------------------------------------ SmartRecruiters
async def smartrecruiters(c, net):
    base, out, off = f"https://api.smartrecruiters.com/v1/companies/{c['slug']}/postings", [], 0
    while True:
        d = await net.json(f"{base}?country=in&limit=100&offset={off}")
        for j in d["content"]:
            co, loc = j.get("company") or {}, j.get("location") or {}
            url = f"https://jobs.smartrecruiters.com/{co.get('identifier') or c['slug']}/{j['id']}"
            out.append(job(j["id"], j["name"], re.sub(r",\s*,", ",", loc.get("fullLocation") or loc.get("city") or "India"), url, j.get("releasedDate"),
                           employer=co.get("name"), detail=f"{base}/{j['id']}", type=(j.get("typeOfEmployment") or {}).get("label") or "",
                           level=(j.get("experienceLevel") or {}).get("id") or ""))
        off += 100
        if off >= d.get("totalFound", 0) or not d["content"]:
            return out, True
        if off >= 2000:
            return out, False


async def smartrecruiters_detail(j, net):
    d = await net.json(j["detail"])
    s = (d.get("jobAd") or {}).get("sections") or {}
    if d.get("active") is False:
        return {"closed": True}
    return {"desc": "\n".join((s.get(k) or {}).get("text") or "" for k in ("jobDescription", "qualifications", "additionalInformation"))}


# ------------------------------------------------------------------ Workday
def _wd(c):
    if c.get("host"):
        return (f"https://{c['host']}/wday/cxs/{c['slug']}/{c['site']}", f"https://{c['host']}/recruiting/{c['slug']}/{c['site']}")
    h = f"https://{c['slug']}.{c['wd']}.myworkdayjobs.com"
    return f"{h}/wday/cxs/{c['slug']}/{c['site']}", f"{h}/{c['site']}"


def _find_india(facets, parent=None):
    """Find which filter on this employer's site means 'country = India'."""
    for f in facets or []:
        name = f.get("facetParameter") or parent
        for v in f.get("values") or []:
            if v.get("id") == INDIA_WD and "ountry" in (v.get("facetParameter") or name or ""):
                return (v.get("facetParameter") or name), [INDIA_WD]
            if v.get("values") or v.get("facetParameter"):
                hit = _find_india([v], name)
                if hit:
                    return hit
        for v in f.get("values") or []:
            if v.get("id") == INDIA_WD:
                return name, [INDIA_WD]
    # no country filter: collect the Indian cities in the location filter instead
    ids, param = [], None
    for f in facets or []:
        name = f.get("facetParameter") or parent
        for v in f.get("values") or []:
            if v.get("id") and not v.get("values") and "ocation" in (name or "") and in_india(v.get("descriptor") or ""):
                ids.append(v["id"])
                param = name
    return (param, ids) if ids else None


def _wd_posted(text):
    """Workday says "Posted Today", "Posted 3 Days Ago" or "Posted 30+ Days Ago". The last becomes a date
    31 days back, marked approximate with a leading "~", so such jobs never look new."""
    from datetime import datetime, timedelta, timezone
    t = (text or "").lower()
    n = 0 if "today" in t else 1 if "yesterday" in t else None
    m = re.search(r"(\d+)(\+?) days? ago", t)
    if m:
        n = int(m.group(1)) + (1 if m.group(2) else 0)
    if n is None:
        return None
    d = (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y-%m-%d")
    return "~" + d if m and m.group(2) else d


async def workday(c, net):
    api, web = _wd(c)
    hit = c.get("_facet")  # remembered from an earlier run: saves one request per board
    if not hit:
        first = await net.json(f"{api}/jobs", body={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""})
        hit = _find_india(first.get("facets"))
        c["_found_facet"] = hit
    if not hit:
        # The filter lists every country with openings, so no India entry means no India jobs.
        rows = [p for p in first.get("jobPostings", []) if in_india(p.get("locationsText") or "")]
        return [_wd_job(p, api, web) for p in rows], not rows
    out, seen, off, total = [], set(), 0, None
    while True:
        d = await net.json(f"{api}/jobs", body={"appliedFacets": {hit[0]: hit[1]}, "limit": 20, "offset": off, "searchText": ""})
        total = total or d.get("total") or 0
        rows = d.get("jobPostings") or []
        for p in rows:
            if p.get("externalPath") and p["externalPath"] not in seen:
                seen.add(p["externalPath"])
                out.append(_wd_job(p, api, web))
        off += 20
        if not rows or off >= total:
            return out, len(out) >= total
        if off >= 1000 or c.get("_pages") and off >= 20 * c["_pages"]:
            return out, False  # newest first, so a short read still catches every new posting


def _wd_job(p, api, web):
    path = p.get("externalPath") or ""
    loc = p.get("locationsText") or ""
    return job(path.rsplit("_", 1)[-1] if "_" in path else path, p.get("title"), loc if not re.match(r"\d+ locations", loc, re.I) else f"India ({loc.lower()})",
               web + path, _wd_posted(p.get("postedOn")), detail=api + path)


async def workday_detail(j, net):
    i = (await net.json(j["detail"])).get("jobPostingInfo") or {}
    if i.get("posted") is False or i.get("canApply") is False:
        return {"closed": True}
    locs = [x for x in [i.get("location")] + (i.get("additionalLocations") or []) if x]
    here = [x for x in locs if in_india(x)] or locs
    return {"desc": i.get("jobDescription"), "posted": iso_day(i.get("startDate")), "deadline": day_before(i.get("endDate")),
            "location": "; ".join(here[:4]), "type": i.get("timeType") or "", "url": i.get("externalUrl")}


# ------------------------------------------------------------------ Oracle
async def oracle(c, net):
    base = f"https://{c['host']}/hcmRestApi/resources/latest"
    web = f"https://{c['host']}/hcmUI/CandidateExperience/en/sites/{c['site']}/job"
    out, off = [], 0
    while True:
        d = await net.json(f"{base}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                           f"&finder=findReqs;siteNumber={c['site']},limit=100,offset={off},sortBy=POSTING_DATES_DESC,location=India")
        it = (d.get("items") or [{}])[0]
        rows = it.get("requisitionList") or []
        for r in rows:
            sec = r.get("secondaryLocations") or []
            if in_india(r.get("PrimaryLocation") or "", r.get("PrimaryLocationCountry")) or any(x.get("CountryCode") == "IN" or in_india(x.get("Name") or "") for x in sec):
                locs = [r.get("PrimaryLocation") or ""] + [x.get("Name") or "" for x in sec]
                out.append(job(r["Id"], r["Title"], "; ".join([x for x in locs if in_india(x)][:4]) or locs[0], f"{web}/{r['Id']}", r.get("PostedDate"),
                               detail=f"{base}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%22{r['Id']}%22,siteNumber={c['site']}",
                               deadline=r.get("PostingEndDate")))
        off += 100
        if len(rows) < 100 or off >= (it.get("TotalJobsCount") or 0):
            return out, True
        if off >= 1000:
            return out, False


async def oracle_detail(j, net):
    it = ((await net.json(j["detail"])).get("items") or [None])[0]
    if not it:
        return {"closed": True}
    extra = []
    for f in it.get("requisitionFlexFields") or []:  # e.g. EXL's "Experience (In Years): 3-6"
        prompt, value = str(f.get("Prompt") or ""), str(f.get("Value") or "")
        m = re.fullmatch(r"\s*(\d+)\s*(?:-|to)\s*(\d+)\s*", value) or re.fullmatch(r"\s*(\d+)\s*\+?\s*", value)
        if "experience" in prompt.lower() and m:
            extra.append(f"<p>Experience required: {value.strip()} years.</p>")
    return {"desc": "\n".join(extra + [it.get(k) or "" for k in ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr")]),
            "posted": iso_day(it.get("ExternalPostedStartDate")), "deadline": closing_day(it.get("ExternalPostedEndDate"))}


# ------------------------------------------------------------------ Eightfold (Microsoft, Qualcomm, Netflix ...)
async def eightfold(c, net):
    h, out, start, count = f"https://{c['host']}", [], 0, None
    while True:
        d = (await net.json(f"{h}/api/pcsx/search?domain={c['domain']}&query=&location=India&start={start}&sort_by=timestamp"))["data"]
        rows, count = d.get("positions") or [], d.get("count") or 0
        for p in rows:
            std, locs = p.get("standardizedLocations") or [], p.get("locations") or []
            if any(x == "IN" or x.endswith(", IN") and x.count(",") >= 2 for x in std) or any(in_india(x) for x in locs):
                out.append(job(p["id"], p["name"], "; ".join([x for x in locs if in_india(x)][:4]), h + p["positionUrl"], p.get("postedTs"),
                               detail=f"{h}/api/pcsx/position_details?position_id={p['id']}&domain={c['domain']}&hl=en"))
        start += len(rows)
        if not rows or start >= count:
            return out, True
        if start >= 2000:
            return out, False


async def eightfold_detail(j, net):
    d = (await net.json(j["detail"])).get("data") or {}
    return {"desc": d.get("jobDescription") or d.get("job_description")}


# ------------------------------------------------------------------ Amazon
async def amazon(c, net):
    out, off = [], 0
    while True:
        d = await net.json(f"https://www.amazon.jobs/en/search.json?normalized_country_code%5B%5D=IND&sort=recent&result_limit=100&offset={off}")
        rows = d.get("jobs") or []
        for j in rows:
            locs = [json.loads(x).get("normalizedCityName") or "" for x in j.get("locations") or [] if isinstance(x, str) and x.startswith("{")]
            out.append(job(j["id_icims"], j["title"], ", ".join(dict.fromkeys(x for x in locs if x)) or j.get("normalized_location"), "https://www.amazon.jobs" + j["job_path"],
                           j.get("posted_date"), "\n".join(["Basic qualifications", j.get("basic_qualifications") or "", "About the role", j.get("description") or "",
                                                            "Preferred qualifications", j.get("preferred_qualifications") or ""])))
        off += 100
        if len(rows) < 100 or off >= d.get("hits", 0):
            return out, True
        if off >= 3000:
            return out, False


# ------------------------------------------------------------------ Google (reads the public results pages)
async def google(c, net):
    base = "https://www.google.com/about/careers/applications/"
    out, seen, page = [], set(), 1
    while page <= 25:
        t = await net.text(f"{base}jobs/results/?location=India&sort_by=date&target_level=EARLY&target_level=INTERN_AND_APPRENTICE&page={page}")
        found = re.findall(r'href="(?:\./|/about/careers/applications/)?jobs/results/(\d+)-([\w-]+)[^"]*"[^>]*?aria-label="Learn more about ([^"]+)"', t) or \
            [(b, s, a) for a, b, s in re.findall(r'aria-label="Learn more about ([^"]+)"[^>]*?href="(?:\./|/about/careers/applications/)?jobs/results/(\d+)-([\w-]+)', t)]
        new = [f for f in found if f[0] not in seen]
        if not new:
            if page == 1 and "Jobs search results" not in t:
                raise ValueError("page layout changed")
            return out, True
        for i, slug, title in new:
            seen.add(i)
            u = f"{base}jobs/results/{i}-{slug}"
            out.append(job(i, title, "India", u, detail=u))
        page += 1
    return out, False


async def google_detail(j, net):
    t = await net.text(j["detail"])
    m = re.search(r"(?is)Minimum qualifications.*?(?=Information collected and processed|Google is proud to be an equal)", t)
    if not m:
        return {"closed": True} if re.search(r"job (?:not found|is no longer)|no longer accepting", t, re.I) else {}
    cities = re.findall(r"([A-Z][A-Za-z ]+, [A-Z][A-Za-z ]+, India)", html.unescape(t))
    return {"desc": m.group(0), "location": "; ".join(list(dict.fromkeys(cities))[:4]) or "India"}


# ------------------------------------------------------------------ Apple and Rippling
async def apple(c, net):
    out, seen, page = [], set(), 1
    while page <= 30:
        t = await net.text(f"https://jobs.apple.com/en-in/search?location=india-INDC&sort=newest&page={page}")
        m = re.search(r'__staticRouterHydrationData\s*=\s*JSON\.parse\("(.*?)"\);', t, re.S)
        if not m:
            raise ValueError("page layout changed")
        s = (json.loads(json.loads('"' + m.group(1) + '"')).get("loaderData") or {}).get("search") or {}
        rows = [r for r in s.get("searchResults") or [] if r.get("positionId") not in seen]
        if not rows:
            return out, True
        for r in rows:
            seen.add(r["positionId"])
            locs = r.get("locations") or []
            if any(in_india(x.get("name") or "", x.get("countryName")) for x in locs):
                u = f"https://jobs.apple.com/en-in/details/{r['positionId']}/{r.get('transformedPostingTitle') or ''}"
                out.append(job(r["positionId"], r["postingTitle"], "; ".join(x.get("name") or "" for x in locs), u, r.get("postDateInGMT") or r.get("postingDate"), detail=u))
        page += 1
    return out, False


def _hydration(t):
    m = re.search(r'__staticRouterHydrationData\s*=\s*JSON\.parse\("(.*?)"\);', t, re.S)
    return json.loads(json.loads('"' + m.group(1) + '"')) if m else {}


async def apple_detail(j, net):
    t = await net.text(j["detail"])
    found = {}

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(v, str) and len(v) > 20 and re.search(r"qualification|responsibilit|^description$|jobsummary", k, re.I):
                    found.setdefault(k, v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(_hydration(t).get("loaderData"))
    soft = [v for k, v in found.items() if "prefer" in k.lower()]
    hard = [v for k, v in found.items() if "prefer" not in k.lower()]
    if hard:
        return {"desc": "\n".join(hard + (["Preferred qualifications"] + soft if soft else []))}
    m = re.search(r"(?is)Minimum Qualifications.*?(?=Apple is an equal|Submit (?:Resume|CV)|$)", to_text(t))
    return {"desc": m.group(0)[:12000]} if m else {}


async def rippling(c, net):
    rows, out = await net.json(f"https://api.rippling.com/platform/api/ats/v1/board/{c['slug']}/jobs"), []
    for j in rows:
        loc = (j.get("workLocation") or {}).get("label") or ""
        if in_india(loc):
            out.append(job(j["uuid"], j["name"], loc, j.get("url") or f"https://ats.rippling.com/{c['slug']}/jobs/{j['uuid']}",
                           detail=f"https://api.rippling.com/platform/api/ats/v1/board/{c['slug']}/jobs/{j['uuid']}"))
    return out, True


async def rippling_detail(j, net):
    d = await net.json(j["detail"])
    t = d.get("description") or {}
    return {"desc": "\n".join(t.get(k) or "" for k in ("role", "company")) if isinstance(t, dict) else str(t), "posted": iso_day(d.get("createdOn"))}


# ------------------------------------------------------------------ Workable
async def workable(c, net):
    try:
        d = await net.json(f"https://apply.workable.com/api/v1/widget/accounts/{c['slug']}?details=true")
    except Exception:  # noqa: BLE001  newer careers pages use the v3 API
        d, token = {"jobs": []}, None
        while True:
            body = {"query": "", "location": [], "department": [], "worktype": [], "remote": [], **({"token": token} if token else {})}
            r = await net.json(f"https://apply.workable.com/api/v3/accounts/{c['slug']}/jobs", body=body)
            for j in r.get("results") or []:
                loc = j.get("location") or {}
                d["jobs"].append({"shortcode": j.get("shortcode"), "title": j.get("title"), "published_on": j.get("published"),
                                  "url": f"https://apply.workable.com/{c['slug']}/j/{j.get('shortcode')}/",
                                  "locations": [{"city": loc.get("city"), "region": loc.get("region"), "country": loc.get("country"), "countryCode": loc.get("countryCode")}]
                                  + [{"city": x.get("city"), "country": x.get("country"), "countryCode": x.get("countryCode")} for x in j.get("locations") or []],
                                  "employment_type": j.get("type")})
            token = r.get("nextPage")
            if not token:
                break
    out = []
    for j in d.get("jobs") or []:
        locs = [", ".join(x for x in (l.get("city"), l.get("region"), l.get("country")) if x) for l in j.get("locations") or []] or \
               [", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)]
        codes = [l.get("countryCode") for l in j.get("locations") or []] + [j.get("country_code") or j.get("countryCode")]
        here = [x for x in locs if in_india(x)]
        if here or "IN" in codes:
            out.append(job(j.get("shortcode") or j.get("id") or j["url"], j["title"], "; ".join(here or locs), j.get("url") or j.get("application_url"),
                           j.get("published_on") or j.get("created_at"), j.get("description"), employer=d.get("name"),
                           type=j.get("employment_type") or ""))
    return out, True


# ------------------------------------------------------------------ Recruitee
async def recruitee(c, net):
    d = await net.json(f"https://{c['slug']}.recruitee.com/api/offers/")
    out = []
    for j in d.get("offers") or []:
        locs = [x.get("name") or ", ".join(y for y in (x.get("city"), x.get("country")) if y) for x in j.get("locations") or []] or [j.get("location") or ""]
        codes = [x.get("country_code") for x in j.get("locations") or []] + [j.get("country_code")]
        here = [x for x in locs if in_india(x or "")]
        if here or "IN" in codes:
            out.append(job(j["id"], j["title"], "; ".join(here or locs), j.get("careers_url") or j.get("url"), j.get("published_at") or j.get("created_at"),
                           (j.get("description") or "") + "\n" + (j.get("requirements") or ""), employer=j.get("company_name"),
                           type=j.get("employment_type_code") or ""))
    return out, True


# ------------------------------------------------------------------ Breezy HR
async def breezy(c, net):
    rows = await net.json(f"https://{c['slug']}.breezy.hr/json")
    out = []
    for j in rows if isinstance(rows, list) else []:
        loc = j.get("location") or {}
        name = loc.get("name") or ", ".join(x for x in (loc.get("city"), (loc.get("state") or {}).get("name") if isinstance(loc.get("state"), dict) else loc.get("state"),
                                                       (loc.get("country") or {}).get("name") if isinstance(loc.get("country"), dict) else loc.get("country")) if x)
        code = (loc.get("country") or {}).get("id") if isinstance(loc.get("country"), dict) else None
        if in_india(name or "", code):
            out.append(job(j.get("id") or j["url"], j["name"], name, j["url"], j.get("published_date"), employer=j.get("company", {}).get("name") if isinstance(j.get("company"), dict) else None,
                           type=(j.get("type") or {}).get("name") if isinstance(j.get("type"), dict) else j.get("type") or ""))
    return out, True


# ------------------------------------------------------------------ BambooHR
async def bamboohr(c, net):
    d = await net.json(f"https://{c['slug']}.bamboohr.com/careers/list")
    out = []
    for j in d.get("result") or []:
        loc, ats = j.get("location") or {}, j.get("atsLocation") or {}
        name = ", ".join(x for x in (loc.get("city") or ats.get("city"), loc.get("state") or ats.get("state"), ats.get("country")) if x)
        if in_india(name, ats.get("countryCode") or ats.get("country")):
            out.append(job(j["id"], j.get("jobOpeningName") or "", name, f"https://{c['slug']}.bamboohr.com/careers/{j['id']}", None,
                           detail=f"https://{c['slug']}.bamboohr.com/careers/{j['id']}/detail", type=j.get("employmentStatusLabel") or ""))
    return out, True


async def bamboohr_detail(j, net):
    d = (await net.json(j["detail"])).get("result") or {}
    o = d.get("jobOpening") or {}
    return {"desc": o.get("description"), "posted": iso_day(o.get("datePosted"))}


# ------------------------------------------------------------------ Personio
async def personio(c, net):
    import xml.etree.ElementTree as ET
    out = []
    for host in (f"https://{c['slug']}.jobs.personio.de/xml", f"https://{c['slug']}.jobs.personio.com/xml"):
        try:
            root = ET.fromstring(await net.text(host))
        except Exception:  # noqa: BLE001  try the other domain
            continue
        for p in root.iter("position"):
            g = lambda k: (p.findtext(k) or "").strip()  # noqa: E731
            offices = [g("office")] + [o.text or "" for o in p.iter("additionalOffice")]
            here = [x for x in offices if in_india(x)]
            if here:
                desc = "\n".join((d.findtext("name") or "") + "\n" + (d.findtext("value") or "") for d in p.iter("jobDescription"))
                out.append(job(g("id"), g("name"), "; ".join(here), f"{host[:-4]}job/{g('id')}", g("createdAt"), desc, type=g("employmentType")))
        return out, True
    raise RuntimeError("no Personio board")


READERS = {"greenhouse": greenhouse, "lever": lever, "lever-eu": lever, "ashby": ashby, "smartrecruiters": smartrecruiters, "workday": workday,
           "oracle": oracle, "eightfold": eightfold, "amazon": amazon, "google": google, "rippling": rippling, "apple": apple,
           "workable": workable, "recruitee": recruitee, "breezy": breezy, "bamboohr": bamboohr, "personio": personio}
DETAILS = {"greenhouse": greenhouse_detail, "smartrecruiters": smartrecruiters_detail, "workday": workday_detail, "oracle": oracle_detail,
           "eightfold": eightfold_detail, "google": google_detail, "apple": apple_detail, "rippling": rippling_detail, "bamboohr": bamboohr_detail}
