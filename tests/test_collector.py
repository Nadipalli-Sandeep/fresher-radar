"""Runs the whole collector against replies shaped exactly like the real feeds (recorded 17 Dec 2026)."""
import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parents[1]))
from collector import run as R  # noqa: E402
from collector import sources as S  # noqa: E402

PAD = " We build products for customers around the world." * 8


class Fake:
    """Answers from a dict of url-fragment -> reply; a missing url is a 404."""
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    async def json(self, url, body=None, headers=None):
        self.calls.append((url, body))
        for k, v in sorted(self.replies.items(), key=lambda x: -len(x[0])):
            if k in url:
                v = v(url, body) if callable(v) else v
                if isinstance(v, Exception):
                    raise v
                return v
        raise httpx.HTTPStatusError("404", request=httpx.Request("GET", url), response=httpx.Response(404))

    text = json


def go(c):
    return asyncio.run(c)


GH = {"name": "Groww", "ats": "greenhouse", "slug": "groww", "tags": ["india"], "tier": 1}


def gh(*jobs, company="Groww"):
    return {"jobs": [{"id": i, "title": t, "location": {"name": loc}, "absolute_url": f"https://x/{i}", "first_published": "2026-12-16T05:00:00-05:00", "company_name": company}
                     for i, t, loc in jobs]}


def test_workday_uses_the_india_filter():
    c = {"name": "PayPal", "ats": "workday", "slug": "paypal", "wd": "wd1", "site": "jobs"}
    post = {"title": "Data Science Intern", "externalPath": "/job/Chennai/Data-Science-Intern_R0139639", "locationsText": "Chennai, Tamil Nadu, India", "postedOn": "Posted Today"}

    def reply(url, body):
        if not body["appliedFacets"]:
            return {"total": 900, "jobPostings": [], "facets": [{"facetParameter": "locationMainGroup", "values": [
                {"facetParameter": "locationCountry", "descriptor": "Country", "values": [{"descriptor": "India", "id": S.INDIA_WD, "count": 1}]}]}]}
        assert body["appliedFacets"] == {"locationCountry": [S.INDIA_WD]}
        return {"total": 1, "jobPostings": [post] if body["offset"] == 0 else []}
    jobs, whole = go(S.workday(c, Fake({"/jobs": reply})))
    assert whole and jobs[0]["key"] == "R0139639" and jobs[0]["url"] == "https://paypal.wd1.myworkdayjobs.com/jobs/job/Chennai/Data-Science-Intern_R0139639"


def test_oracle_and_amazon_and_eightfold_shapes():
    o = {"items": [{"TotalJobsCount": 2, "requisitionList": [
        {"Id": "26017301", "Title": "Analyst-Data Science", "PostedDate": "2026-12-17", "PostingEndDate": None, "PrimaryLocationCountry": "IN", "PrimaryLocation": "Gurugram, HR, India", "secondaryLocations": []},
        {"Id": "9", "Title": "Analyst", "PostedDate": "2026-12-17", "PrimaryLocationCountry": "US", "PrimaryLocation": "Phoenix, AZ, United States", "secondaryLocations": []}]}]}
    jobs, whole = go(S.oracle({"host": "h", "site": "CX_1"}, Fake({"recruitingCEJobRequisitions": o})))
    assert [j["key"] for j in jobs] == ["26017301"] and whole and "ById;Id=%2226017301%22" in jobs[0]["detail"]
    a = {"hits": 1, "jobs": [{"id_icims": "10627794", "title": "SDE I Intern, Amazon University Talent Acquisition", "job_path": "/en/jobs/10627794/sde-i-intern", "posted_date": "December 14, 2026",
                              "locations": ['{"normalizedCityName":"Bengaluru"}'], "basic_qualifications": "Year of Graduation 2028", "description": "d", "preferred_qualifications": ""}]}
    j = go(S.amazon({}, Fake({"amazon.jobs": a})))[0][0]
    assert j["posted"] == "2026-12-14" and j["location"] == "Bengaluru"
    e = {"data": {"count": 1, "positions": [{"id": 1, "name": "Applied Sciences Intern", "locations": ["India, Karnataka, Bangalore"], "standardizedLocations": ["Bengaluru, KA, IN"],
                                              "postedTs": 1797341049, "positionUrl": "/careers/job/1"}]}}
    j = go(S.eightfold({"host": "h", "domain": "d"}, Fake({"pcsx/search": e})))[0][0]
    assert j["url"] == "https://h/careers/job/1" and j["posted"].startswith("2026-12-1")


def test_google_page():
    page = ('<h2>Jobs search results</h2><a class="x" href="jobs/results/139460656104383174-customer-intern?location=India&amp;page=1" '
            'aria-label="Learn more about Customer Intern, BS/MS, Summer 2027 (English)">')
    jobs, whole = go(S.google({}, Fake({"page=1": page, "page=2": "<h2>Jobs search results</h2>"})))
    assert whole and jobs[0]["title"] == "Customer Intern, BS/MS, Summer 2027 (English)"


def test_full_cycle_open_change_close():
    detail = {"content": "&lt;p&gt;Freshers can apply. Open to 2026 and 2027 graduates.&lt;/p&gt;" + PAD, "first_published": "2026-12-16T05:00:00-05:00"}
    old = {"content": "&lt;li&gt;3+ years of experience in Java&lt;/li&gt;" + PAD}
    net = Fake({"groww/jobs": gh((1, "ML Engineer", "Bengaluru"), (2, "Backend Engineer", "Bengaluru"), (3, "ML Engineer", "New York"), (4, "Senior ML Engineer", "Bengaluru")),
                "groww/jobs/1": detail, "groww/jobs/2": old})
    st = {}
    go(R.run([GH], st, net))
    assert {k: v["verdict"] for k, v in st["jobs"].items()} == {"greenhouse:groww:1": "yes", "greenhouse:groww:2": "no"}
    assert st["jobs"]["greenhouse:groww:1"]["posted"] == "2026-12-16T10:00:00Z"
    # the site fails: nothing may disappear
    go(R.run([GH], st, Fake({"groww/jobs": httpx.ConnectError("down")})))
    assert "greenhouse:groww:1" in st["jobs"] and st["companies"]["greenhouse:groww"]["error"].startswith("ConnectError")
    # the employer removes it: it closes at once
    go(R.run([GH], st, Fake({"groww/jobs": gh((2, "Backend Engineer", "Bengaluru"))})))
    assert "greenhouse:groww:1" not in st["jobs"]


def test_wrong_board_never_borrows_the_famous_name(tmp_path):
    st = {}
    c = dict(GH, name="Stripe", tags=["pay"])
    go(R.run([c], st, Fake({"groww/jobs": gh((1, "ML Intern", "Pune"), company="Joe's Pizza"), "groww/jobs/1": {"content": PAD * 2}})))
    j = st["jobs"]["greenhouse:groww:1"]
    assert j["company"] == "Joe's Pizza" and j["tags"] == []
    doc = R.publish([c], [], st, tmp_path)
    assert doc["companies"][0]["status"] == "name"


def test_past_deadline_is_dropped():
    st = {}
    go(R.run([GH], st, Fake({"groww/jobs": gh((1, "ML Intern", "Pune")), "groww/jobs/1": {"content": "Application deadline: 1 December 2025." + PAD}})))
    assert not st["jobs"]


def test_every_company_has_a_reader_and_unique_key():
    import json
    cs = json.loads((R.ROOT / "data/companies.json").read_text())
    assert all(c["ats"] in S.READERS for c in cs)
    keys = [R.company_key(c) for c in cs]
    assert len(keys) == len(set(keys))
    assert all(R.careers_link(c).startswith("https://") and "None" not in R.careers_link(c) for c in cs)


def test_structured_experience_field_is_read():
    from collector.eligibility import assess
    assert assess("Associate - Data Scientist", "<p>Experience required: 3-6 years.</p>")["verdict"] == "no"


def test_discovery_board_names():
    from collector.discover import slugs
    assert slugs("Urban Company")[:2] == ["urbancompany", "urban-company"]
    assert "sarvam" in slugs("Sarvam AI")
    assert slugs("D. E. Shaw")[0] == "deshaw"


def test_workday_old_postings_are_dated_not_new():
    from collector.sources import _wd_posted
    assert _wd_posted("Posted 30+ Days Ago").startswith("~")
    assert not _wd_posted("Posted 3 Days Ago").startswith("~")
    assert _wd_posted("Posted Today") and _wd_posted("nonsense") is None


def test_new_hiring_systems_read_india_jobs():
    import asyncio
    from collector import sources

    class Fake:
        def __init__(self, data): self.data = data
        async def json(self, url, body=None, headers=None): return self.data[url.split("?")[0]]
        async def text(self, url): return self.data[url]

    wk = Fake({"https://apply.workable.com/api/v1/widget/accounts/acme": {"name": "Acme", "jobs": [
        {"shortcode": "A1", "title": "Data Science Intern", "url": "https://apply.workable.com/acme/j/A1", "published_on": "2026-12-30",
         "locations": [{"city": "Bengaluru", "country": "India", "countryCode": "IN"}]},
        {"shortcode": "A2", "title": "Engineer", "url": "u2", "locations": [{"city": "Berlin", "country": "Germany", "countryCode": "DE"}]}]}})
    rows, whole = asyncio.run(sources.workable({"slug": "acme"}, wk))
    assert whole and [r["key"] for r in rows] == ["A1"] and rows[0]["posted"] == "2026-12-30"

    rc = Fake({"https://acme.recruitee.com/api/offers/": {"offers": [
        {"id": 7, "title": "ML Engineer", "careers_url": "u", "published_at": "2026-12-31 10:00:00 UTC", "locations": [{"city": "Pune", "country_code": "IN"}]}]}})
    rows, _ = asyncio.run(sources.recruitee({"slug": "acme"}, rc))
    assert rows and rows[0]["key"] == "7"

    bz = Fake({"https://acme.breezy.hr/json": [{"id": "b1", "name": "Analyst", "url": "u", "published_date": "2026-12-29",
                                                "location": {"city": "Hyderabad", "country": {"id": "IN", "name": "India"}}}]})
    rows, _ = asyncio.run(sources.breezy({"slug": "acme"}, bz))
    assert rows and rows[0]["location"]

    ps = Fake({"https://acme.jobs.personio.de/xml": "<workzag-jobs><position><id>9</id><name>Data Analyst</name><office>Mumbai, India</office>"
               "<createdAt>2026-12-28T10:00:00+00:00</createdAt><jobDescriptions><jobDescription><name>Role</name><value>SQL</value></jobDescription></jobDescriptions></position></workzag-jobs>"})
    rows, _ = asyncio.run(sources.personio({"slug": "acme"}, ps))
    assert rows and rows[0]["key"] == "9"
