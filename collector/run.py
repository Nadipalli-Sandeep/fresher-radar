"""Check every company that is due, work out which openings fit, and write the website's data.

  python -m collector.run                 normal run
  python -m collector.run --only citi     one company, prints what it found (for checking)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .eligibility import INTERNISH, IST, STUDENT_TITLE, assess, stated_deadline, stated_pay, to_text
from .sources import DETAILS, READERS

ROOT = Path(__file__).parents[1]
UA = "Mozilla/5.0 (compatible; FresherRadar/1.0; personal job search, checks public careers feeds)"
TARGET_YEAR = 2027
RULES = 5  # raise this when the rules change, so every description is read again
LIMITS = {"greenhouse": 6, "ashby": 8, "lever": 6, "smartrecruiters": 8, "workday": 4, "oracle": 8, "eightfold": 2}
RECHECK = timedelta(days=3)      # re-read a description this often, because employers edit them
KEEP_UNSEEN = timedelta(hours=72)  # if a site can't be read, its jobs stay this long, marked "not re-checked"


def now():
    return datetime.now(timezone.utc)


def stamp(d=None):
    return (d or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else datetime(2000, 1, 1, tzinfo=timezone.utc)


class Net:
    """HTTP client that respects rate limits: requests to one hiring system are spaced out,
    and when a site answers 429 (too many requests) every request to that host waits."""

    GAP = {"myworkdayjobs.com": 0.8, "myworkdaysite.com": 0.8}  # seconds between requests to these hosts

    def __init__(self):
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=12), follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "en"},
                                        limits=httpx.Limits(max_connections=80, max_keepalive_connections=40))
        self.next_ok = {}  # host group -> monotonic time before which no request is sent
        self.locks = {}

    @staticmethod
    def group(url):
        host = httpx.URL(url).host
        return next((g for g in Net.GAP if host.endswith(g)), host)

    async def _wait_turn(self, g):
        lock = self.locks.setdefault(g, asyncio.Lock())
        async with lock:
            delay = self.next_ok.get(g, 0) - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self.next_ok[g] = max(self.next_ok.get(g, 0), time.monotonic() + self.GAP.get(g, 0))

    def _cool(self, g, seconds):
        self.next_ok[g] = max(self.next_ok.get(g, 0), time.monotonic() + seconds)

    async def _go(self, url, body=None, headers=None):
        g = self.group(url)
        tries = 4
        for attempt in range(tries):
            await self._wait_turn(g)
            try:
                r = await (self.client.post(url, json=body, headers=headers) if body is not None else self.client.get(url, headers=headers))
                if r.status_code == 429 and attempt < tries - 1:
                    wait = r.headers.get("retry-after", "")
                    self._cool(g, min(60, float(wait) if wait.isdigit() else 10 * (attempt + 1)))
                    continue
                if r.status_code in (500, 502, 503, 504) and attempt < 3:
                    await asyncio.sleep(2 * 3 ** attempt)
                    continue
                r.raise_for_status()
                return r
            except (httpx.TransportError, httpx.TimeoutException):
                if attempt >= 3:
                    raise
                await asyncio.sleep(2 * 3 ** attempt)

    async def json(self, url, body=None, headers=None):
        return (await self._go(url, body, {"Accept": "application/json", **(headers or {})})).json()

    async def text(self, url):
        return (await self._go(url)).text


def company_key(c):
    return ":".join(str(x) for x in (c["ats"], c["slug"], c.get("site")) if x).lower()


def words(s):
    return set(re.findall(r"[a-z0-9]+", s.lower())) - {"the", "inc", "llc", "ltd", "limited", "private", "pvt", "india", "group", "careers", "technologies", "company", "corp", "and", "of"}


def pretty(name):
    if "oraclecloud" in name:
        return "Employer not named in feed"
    return re.sub(r"[-_]+", " ", name).title() if name == name.lower() else name


def same_employer(expected, actual):
    if not actual:
        return True
    a, b = words(expected), words(actual)
    ja, jb = "".join(re.findall(r"[a-z0-9]+", expected.lower())), "".join(re.findall(r"[a-z0-9]+", actual.lower()))
    return bool(a & b) or ja[:5] == jb[:5]


def careers_link(c):
    s = c["slug"]
    return {"greenhouse": f"https://job-boards.greenhouse.io/{s}", "lever": f"https://jobs.lever.co/{s}", "lever-eu": f"https://jobs.eu.lever.co/{s}",
            "ashby": f"https://jobs.ashbyhq.com/{s}", "smartrecruiters": f"https://careers.smartrecruiters.com/{s}",
            "workday": f"https://{s}.{c.get('wd')}.myworkdayjobs.com/{c.get('site')}" if c.get("wd") else f"https://{c.get('host')}/recruiting/{s}/{c.get('site')}",
            "oracle": f"https://{c.get('host')}/hcmUI/CandidateExperience/en/sites/{c.get('site')}/jobs?location=India",
            "eightfold": f"https://{c.get('host')}/careers?location=India", "amazon": "https://www.amazon.jobs/en/search?loc_query=India",
            "google": "https://www.google.com/about/careers/applications/jobs/results/?location=India", "uber": "https://www.uber.com/in/en/careers/list/?location=IND",
            "apple": "https://jobs.apple.com/en-in/search?location=india-INDC", "rippling": f"https://ats.rippling.com/{s}/jobs"}.get(c["ats"], "")


def due(c, info, t):
    if c["tier"] == 1 or info.get("ok") and info.get("india") and info.get("rules") != RULES:
        return True
    last = when(info.get("tried"))
    if info.get("fails", 0) >= 3:
        gap = 72
    elif info.get("error") == "HTTP 429":
        gap = 1  # the site was only busy: try again next run
    elif info.get("error"):
        gap = 8
    elif info.get("india"):
        gap = 3
    else:
        gap = 24 if info.get("ok") else 0
    return t - last >= timedelta(hours=gap - 0.3)


async def run(companies, state, net, minutes=40, max_details=15000):
    t0, t = time.monotonic(), now()
    left = lambda: minutes * 60 - (time.monotonic() - t0)  # noqa: E731
    info, jobs = state.setdefault("companies", {}), state.setdefault("jobs", {})
    first_run = not jobs
    sem = {k: asyncio.Semaphore(v) for k, v in LIMITS.items()}
    one = asyncio.Semaphore(4)
    todo = sorted((c for c in companies if due(c, info.get(company_key(c), {}), t)), key=lambda c: (c["tier"], when(info.get(company_key(c), {}).get("tried"))))
    found, complete, seen = {}, set(), set()

    async def check(c):
        k = company_key(c)
        rec = info.setdefault(k, {})
        async with sem.get(c["ats"], one):
            if c["tier"] == 2 and left() < minutes * 60 * 0.45 or left() < minutes * 60 * 0.3:
                return
            rec["tried"] = stamp()
            try:
                rows, whole = await asyncio.wait_for(READERS[c["ats"]](c, net), 420)
            except Exception as e:  # noqa: BLE001  one broken site must not stop the rest
                code = getattr(getattr(e, "response", None), "status_code", None)
                busy = code == 429 or isinstance(e, asyncio.TimeoutError)  # site asked us to slow down: not the board's fault
                rec.update(error=f"HTTP {code}" if code else type(e).__name__ + (f": {str(e)[:80]}" if str(e) else ""), fails=rec.get("fails", 0) + (0 if busy else 1))
                return
        rec.update(ok=stamp(), india=len(rows), fails=0, rules=RULES)
        rec.pop("error", None)
        own = next((r["employer"] for r in rows if r["employer"]), None)
        rec["name"] = own or rec.get("name") or pretty(c["name"])
        rec["mismatch"] = not same_employer(c["name"], own)
        found[k] = (c, rows)
        if whole:
            complete.add(k)

    try:  # hard stop for the list stage, so descriptions and saving always get their share of the time
        await asyncio.wait_for(asyncio.gather(*(check(c) for c in todo)), timeout=minutes * 60 * 0.65)
    except asyncio.TimeoutError:
        print(f"list stage stopped at its time limit; {len(found)} boards read", file=sys.stderr)

    need = []
    for k, (c, rows) in found.items():
        bad = info[k].get("mismatch")
        for r in rows:
            jid = f"{c['ats']}:{c['slug']}:{re.sub(r'-[0-9]$', '', r['key'])}".lower()
            seen.add(jid)
            old = jobs.get(jid)
            quick = assess(r["title"], None, target_year=TARGET_YEAR, employment_type=r["type"])
            if quick["verdict"] == "no" or quick["field"] == "other" and not STUDENT_TITLE.search(r["title"]):
                jobs.pop(jid, None)
                continue
            j = old or {"id": jid, "first_seen": stamp(), **({"baseline": True} if first_run or not info[k].get("seen_before") else {})}
            j.update(title=r["title"], url=r["url"] if not old else j.get("url") or r["url"], src=k, last_seen=stamp(),
                     company=c["name"] if c["tier"] == 1 and not bad else (info[k].get("name") or pretty(c["name"])),
                     tags=c["tags"] if not bad else [], tier=c["tier"])
            if not old or not j.get("location"):
                j["location"] = r["location"]
            j["posted"] = j.get("posted_exact") or r["posted"] or j.get("posted")
            j["_type"], j["_level"] = r["type"], r["level"]
            if r["deadline"]:
                j["deadline"] = r["deadline"]
            jobs[jid] = j
            if r["desc"]:
                judge(j, r["desc"])
            elif r["detail"] and (not j.get("read_at") or t - when(j["read_at"]) > RECHECK or j.get("title_read") != r["title"] or j.get("rules") != RULES):
                need.append((c, j, r))
                if "verdict" not in j:
                    judge(j, None)
            elif "verdict" not in j:
                judge(j, None)
        info[k]["seen_before"] = True

    # Read full descriptions: new postings first, student roles before others, priority companies before the pool
    need.sort(key=lambda x: (bool(x[1].get("read_at")), x[0]["tier"], not (STUDENT_TITLE.search(x[1]["title"]) or INTERNISH.search(x[1]["title"])),
                             -(when(x[1].get("posted")).timestamp())))
    stats = {"details": 0, "detail_errors": 0}

    async def read(c, j, r):
        async with sem.get(c["ats"], one):
            if left() < 60:
                return
            try:
                d = await asyncio.wait_for(DETAILS[c["ats"]](r, net), 90)
            except Exception as e:  # noqa: BLE001
                stats["detail_errors"] += 1
                if getattr(getattr(e, "response", None), "status_code", None) in (404, 410):  # taken down since the list was read
                    jobs.pop(j["id"], None)
                return
        stats["details"] += 1
        if not d.get("desc") and not d.get("closed"):
            stats["empty_" + c["ats"]] = stats.get("empty_" + c["ats"], 0) + 1
        if d.get("closed"):
            jobs.pop(j["id"], None)
            return
        if d.get("posted"):
            j["posted"] = j["posted_exact"] = d["posted"]
        for f in ("deadline", "location", "url"):
            if d.get(f):
                j[f] = d[f]
        j["_type"] = d.get("type") or j.get("_type")
        if d.get("desc"):
            judge(j, d["desc"])
            j["title_read"], j["rules"] = r["title"], RULES

    await asyncio.gather(*(read(*x) for x in need[:max_details]))

    # Close what is gone. Only a full, successful read of the employer's list can close a job.
    closed = 0
    known = {company_key(c) for c in companies}
    today = now().astimezone(IST).strftime("%Y-%m-%d")
    for jid, j in list(jobs.items()):
        gone = j["src"] not in known or j["src"] in complete and jid not in seen
        stale = t - when(j["last_seen"]) > KEEP_UNSEEN
        late = j.get("deadline") and j["deadline"][:10] < today
        if gone or stale or late or j.get("verdict") == "no" and stale:
            del jobs[jid]
            closed += 1
    stats.update(checked=len(todo), ok=len(found), closed=closed, jobs=len(jobs), seconds=round(time.monotonic() - t0), waiting=max(0, len(need) - max_details))
    state["last_run"] = {"at": stamp(), **stats}
    return stats


def judge(j, desc):
    r = assess(j["title"], desc, target_year=TARGET_YEAR, employment_type=j.get("_type") or "", level_hint=j.get("_level") or "")
    j.update(verdict=r["verdict"], reason=r["reason"], evidence=r["evidence"], kind=r["kind"], field=r["field"], flags=r["flags"], read=r["read"])
    if desc:
        j["read_at"] = stamp()
        j["pay"] = stated_pay(desc)
        j["deadline"] = j.get("deadline") or stated_deadline(desc)
        t = to_text(desc).lower()
        j["skills"] = [n for n, rx in SKILLS if re.search(rx, t)][:8]


SKILLS = [("Python", r"\bpython\b"), ("C++", r"\bc\+\+"), ("Java", r"\bjava\b"), ("SQL", r"\bsql\b"), ("PyTorch", r"\bpytorch\b"), ("TensorFlow", r"\btensorflow\b"),
          ("Machine learning", r"\bmachine learning\b|\bml\b"), ("Deep learning", r"\bdeep learning\b"), ("LLMs", r"\bllms?\b|large language model"), ("NLP", r"\bnlp\b|natural language"),
          ("Computer vision", r"\bcomputer vision\b"), ("Statistics", r"\bstatistic"), ("AWS", r"\baws\b"), ("Azure", r"\bazure\b"), ("GCP", r"\bgcp\b|google cloud"),
          ("Docker", r"\bdocker\b"), ("Kubernetes", r"\bkubernetes\b|\bk8s\b"), ("Spark", r"\bspark\b"), ("React", r"\breact\b"), ("JavaScript", r"\bjavascript\b"), ("Go", r"\bgolang\b"), ("R", r"\br programming\b|python,? (?:or|and|/) r\b"),
          ("Verilog", r"\bverilog\b"), ("Embedded C", r"\bembedded c\b")]


def publish(companies, manual, state, out: Path):
    keep = ("id", "title", "company", "location", "url", "posted", "first_seen", "last_seen", "deadline", "verdict", "reason", "evidence", "kind", "field", "flags", "read", "pay", "skills", "tags", "tier", "baseline")
    jobs = [{k: j[k] for k in keep if j.get(k) not in (None, [], "", False)} for j in state["jobs"].values() if j.get("verdict") != "no"]
    jobs.sort(key=lambda j: j.get("posted") or j["first_seen"][:10], reverse=True)
    rows = []
    for c in companies:
        i = state["companies"].get(company_key(c), {})
        if c["tier"] == 2 and not i.get("india"):
            continue
        st = "waiting" if not i.get("tried") else "name" if i.get("mismatch") else "error" if i.get("error") else "ok" if i.get("india") else "empty"
        rows.append({"name": c["name"] if c["tier"] == 1 and not i.get("mismatch") else i.get("name") or c["name"], "tags": c["tags"], "tier": c["tier"], "status": st, "ok": i.get("ok"),
                     "india": i.get("india", 0), "error": i.get("error"), "link": careers_link(c)})
    vals = state["companies"].values()
    doc = {"generated": stamp(), "target_year": TARGET_YEAR, "jobs": jobs, "companies": rows, "manual": manual,
           "totals": {"listed": len(companies), "readable": sum(bool(i.get("ok")) for i in vals), "with_india": sum(bool(i.get("india")) for i in vals),
                      "ruled_out": sum(j.get("verdict") == "no" for j in state["jobs"].values())}, "run": state.get("last_run")}
    out.mkdir(parents=True, exist_ok=True)
    (out / "jobs.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    return doc


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--only")
    a.add_argument("--state", default=str(ROOT / "state.json"))
    a.add_argument("--minutes", type=float, default=40)
    a = a.parse_args()
    companies = json.loads((ROOT / "data/companies.json").read_text())
    manual = json.loads((ROOT / "data/manual.json").read_text())
    p = Path(a.state)
    state = json.loads(p.read_text()) if p.exists() and not a.only else {}
    if a.only:
        companies = [dict(c, tier=1) for c in companies if a.only.lower() in c["name"].lower()]

    async def go():
        net = Net()
        try:
            return await run(companies, state, net, a.minutes)
        finally:
            await net.client.aclose()

    stats = asyncio.run(go())
    print(json.dumps(stats))
    if a.only:
        for c in companies:
            print(c["name"], "|", state["companies"].get(company_key(c)))
        for j in sorted(state["jobs"].values(), key=lambda j: j["verdict"], reverse=True):
            print(f"{j['verdict']:6}{j['company']} | {j['title']} | {j.get('posted')} | {j['reason']} | {j.get('evidence','')[:110]}")
        return
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")))
    tmp.replace(p)
    doc = publish(companies, manual, state, ROOT / "site/data")
    top = [c for c in doc["companies"] if c["tier"] == 1]
    bad = [f"{c['name']} ({c.get('error') or c['status']})" for c in top if c["status"] in ("error", "name")]
    print(f"{len(doc['jobs'])} openings published. Priority companies read: {len(top) - len(bad)} of {len(top)}.")
    if bad:
        print("Not read: " + ", ".join(bad))
    if len(bad) > len(top) * 0.6:
        sys.exit("Most priority companies could not be read; check the log above.")


if __name__ == "__main__":
    main()
