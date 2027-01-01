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
from .discover import discover
from .sources import DETAILS, READERS

ROOT = Path(__file__).parents[1]
UA = "Mozilla/5.0 (compatible; FresherRadar/1.0; personal job search, checks public careers feeds)"
TARGET_YEAR = 2027
RULES = 5  # raise this when the rules change, so every description is read again
LIMITS = {"greenhouse": 6, "ashby": 8, "lever": 6, "smartrecruiters": 8, "workday": 10, "oracle": 8, "eightfold": 2,
          "workable": 6, "recruitee": 6, "breezy": 6, "bamboohr": 6, "personio": 6}
DETAIL_LIMITS = {"bamboohr": 4, "workday": 10, "greenhouse": 8, "smartrecruiters": 8, "oracle": 8, "eightfold": 3, "google": 3, "apple": 3, "rippling": 4}
LIST_SHARE = 0.7    # share of the run for reading job lists; descriptions get the rest
RECHECK = timedelta(days=3)      # re-read a description this often, because employers edit them
KEEP_UNSEEN = timedelta(hours=72)  # if a site can't be read, its jobs stay this long, marked "not re-checked"


def now():
    return datetime.now(timezone.utc)


def stamp(d=None):
    return (d or now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else datetime(2000, 1, 1, tzinfo=timezone.utc)


class Net:
    """HTTP client that respects rate limits. Requests to one employer's Workday host are spaced out,
    and when a host answers 429 (too many requests) only that host waits, so other employers carry on."""

    GAP = {"myworkdayjobs.com": 0.7, "myworkdaysite.com": 0.7}  # seconds between requests to one such host

    def __init__(self):
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=12), follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "en"},
                                        limits=httpx.Limits(max_connections=100, max_keepalive_connections=50))
        self.next_ok = {}  # host -> monotonic time before which no request is sent
        self.locks = {}
        self.busy = 0      # how many 429 answers this run (shown in the run summary)
        self.pace = {}     # family -> shared seconds between requests; grows on 429, shrinks on success
        self.streak = {}   # family -> 429 answers in a row

    @staticmethod
    def gap(host):
        return next((v for k, v in Net.GAP.items() if host.endswith(k)), 0)

    @staticmethod
    def family(host):
        return next((k for k in Net.GAP if host.endswith(k)), None)

    async def _wait_turn(self, host):
        # Two waits: the host's own spacing, and (for Workday) a shared pace across all Workday hosts,
        # because Workday appears to limit by caller as well as by employer.
        fam = self.family(host)
        for key, gap in ((host, self.gap(host)), *(((fam, self.pace.get(fam, 0.15)),) if fam else ())):
            lock = self.locks.setdefault(key, asyncio.Lock())
            async with lock:
                delay = self.next_ok.get(key, 0) - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
                self.next_ok[key] = max(self.next_ok.get(key, 0), time.monotonic() + gap)

    def _ease(self, host, ok):
        fam = self.family(host)
        if fam:
            p = self.pace.get(fam, 0.15)
            self.pace[fam] = min(3.0, p * 1.6 + 0.1) if not ok else max(0.15, p * 0.97)
            self.streak[fam] = 0 if ok else self.streak.get(fam, 0) + 1

    def tripped(self, host_family):
        """After many refusals in a row, stop asking that system for the rest of the run: more requests
        only prolong the block, and the time is better spent on other sites."""
        return self.streak.get(host_family, 0) >= 25

    def _cool(self, host, seconds):
        self.next_ok[host] = max(self.next_ok.get(host, 0), time.monotonic() + seconds)

    async def _go(self, url, body=None, headers=None):
        host = httpx.URL(url).host
        tries = 4
        for attempt in range(tries):
            await self._wait_turn(host)
            try:
                r = await (self.client.post(url, json=body, headers=headers) if body is not None else self.client.get(url, headers=headers))
                self._ease(host, r.status_code != 429)
                if r.status_code == 429 and attempt < tries - 1:
                    self.busy += 1
                    wait = r.headers.get("retry-after", "")
                    self._cool(host, min(45, float(wait) if wait.isdigit() else 8 * (attempt + 1)))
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
    if info.get("error") == "HTTP 429":
        gap = 1  # the site was only busy: try again next run
    elif info.get("fails", 0) >= 3:
        gap = 72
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
    todo = sorted((c for c in companies if due(c, info.get(company_key(c), {}), t)), key=lambda c: (c["tier"], when(info.get(company_key(c), {}).get("ok"))))  # least recently read first
    found, complete, seen = {}, set(), set()
    prev_ok = {k: v.get("ok") for k, v in info.items()}
    for j in jobs.values():  # one-time repair: Workday always gives a posting date, so never date its jobs by first sight
        if not j.get("posted") and j.get("src", "").startswith("workday:"):
            j["baseline"] = True
    ghosts = state.setdefault("ghosts", {})  # jobs removed earlier: id -> first_seen, so they never come back as "new"

    async def check(c):
        k = company_key(c)
        rec = info.setdefault(k, {})
        async with sem.get(c["ats"], one):
            if left() < minutes * 60 * (1 - LIST_SHARE) + (0 if c["tier"] == 1 else minutes * 60 * 0.15):
                return
            rec["tried"] = stamp()
            # Workday lists newest first. Between full reads (one a day) only the first pages are read,
            # which finds every new posting with a fraction of the requests.
            short = c["ats"] == "workday" and rec.get("full") and t - when(rec["full"]) < timedelta(hours=24)
            if c["ats"] == "workday" and getattr(net, "tripped", lambda f: False)("myworkdayjobs.com"):
                rec["error"] = "HTTP 429"  # Workday is refusing everyone right now; try next run
                return
            cc = dict(c, _facet=rec.get("facet"), **({"_pages": 2 if (rec.get("india") or 0) > 150 else 1} if short else {}))
            try:
                rows, whole = await asyncio.wait_for(READERS[c["ats"]](cc, net), 420)
                if cc.get("_found_facet") is not None:
                    rec["facet"] = cc["_found_facet"]
            except Exception as e:  # noqa: BLE001  one broken site must not stop the rest
                code = getattr(getattr(e, "response", None), "status_code", None)
                busy = code == 429 or isinstance(e, asyncio.TimeoutError)  # site asked us to slow down: not the board's fault
                if code in (400, 422):
                    rec.pop("facet", None)  # the remembered India filter may have changed: look it up again next time
                rec.update(error=f"HTTP {code}" if code else type(e).__name__ + (f": {str(e)[:80]}" if str(e) else ""), fails=rec.get("fails", 0) + (0 if busy else 1))
                return
        rec.update(ok=stamp(), india=len(rows) if whole or not rec.get("india") else max(len(rows), rec["india"]), fails=0, rules=RULES)
        rec.pop("error", None)
        own = next((r["employer"] for r in rows if r["employer"]), None)
        rec["name"] = own or rec.get("name") or pretty(c["name"])
        rec["mismatch"] = not same_employer(c["name"], own)
        found[k] = (c, rows)
        if whole:
            complete.add(k)
            rec["full"] = stamp()

    try:  # hard stop for the list stage, so descriptions and saving always get their share of the time
        await asyncio.wait_for(asyncio.gather(*(check(c) for c in todo)), timeout=minutes * 60 * LIST_SHARE)
    except asyncio.TimeoutError:
        print(f"list stage stopped at its time limit; {len(found)} boards read", file=sys.stderr)

    # Boards that were only refused for being busy get another try, one at a time, while list time remains.
    again = [c for c in todo if info.get(company_key(c), {}).get("error") == "HTTP 429" and company_key(c) not in found]
    if again and left() > minutes * 60 * (1 - LIST_SHARE) * 0.6:
        slow = asyncio.Semaphore(2)

        async def retry(c):
            async with slow:
                await check(c)
        try:
            await asyncio.wait_for(asyncio.gather(*(retry(c) for c in again)), timeout=max(30, left() - minutes * 60 * (1 - LIST_SHARE) * 0.6))
        except asyncio.TimeoutError:
            pass
        print(f"second try for busy boards: {sum(company_key(c) in found for c in again)} of {len(again)} read", file=sys.stderr)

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
            if not old:
                ghost = ghosts.pop(jid, None)
                fresh = not first_run and info[k].get("seen_before") and prev_ok.get(k) and t - when(prev_ok[k]) < timedelta(hours=36)
                j = {"id": jid, "first_seen": ghost or stamp(), **({} if fresh and not ghost else {"baseline": True})}
            else:
                j = old
            j.update(title=r["title"], url=r["url"] if not old else j.get("url") or r["url"], src=k, last_seen=stamp(),
                     company=c["name"] if c["tier"] == 1 and not bad else (info[k].get("name") or pretty(c["name"])),
                     tags=c["tags"] if not bad else [], tier=c["tier"])
            if not old or not j.get("location"):
                j["location"] = r["location"]
            p_new = r["posted"] or None
            if p_new and p_new.startswith("~"):  # "30+ days ago": an upper bound, keep the earliest seen
                j["posted_approx"] = True
                p_new = min(p_new[1:], (j.get("posted") or p_new[1:]))
            elif p_new:
                j.pop("posted_approx", None)
            j["posted"] = j.get("posted_exact") or p_new or j.get("posted")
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

    dsem = {k: asyncio.Semaphore(v) for k, v in DETAIL_LIMITS.items()}

    async def read(c, j, r):
        async with dsem.get(c["ats"], one):
            if left() < 90:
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

    try:
        await asyncio.wait_for(asyncio.gather(*(read(*x) for x in need[:max_details])), timeout=max(30, left() - 60))
    except asyncio.TimeoutError:
        pass

    # Close what is gone. Only a full, successful read of the employer's list can close a job.
    closed = 0
    known = {company_key(c) for c in companies}
    today = now().astimezone(IST).strftime("%Y-%m-%d")
    for jid, j in list(jobs.items()):
        gone = j["src"] not in known or j["src"] in complete and jid not in seen
        board = info.get(j["src"], {})
        # A job unseen for 3 days is dropped only if its board couldn't be read either; on a short read older
        # postings aren't listed, and the next full read of that board decides whether they are gone.
        unseen = t - when(j["last_seen"])
        # A board that couldn't be read says nothing about its jobs: keep them (up to 3 weeks). Jobs missing from
        # a full read are handled by `gone` above.
        stale = unseen > timedelta(days=21) or unseen > KEEP_UNSEEN and board.get("ok") and t - when(board["ok"]) < timedelta(hours=24) and t - when(board.get("full")) < KEEP_UNSEEN
        late = j.get("deadline") and j["deadline"][:10] < today
        if gone or stale or late or j.get("verdict") == "no" and stale:
            ghosts[jid] = j.get("first_seen")
            del jobs[jid]
            closed += 1
    for g, fs in list(ghosts.items()):
        if t - when(fs) > timedelta(days=60):
            del ghosts[g]
    stats.update(checked=len(todo), ok=len(found), closed=closed, jobs=len(jobs), seconds=round(time.monotonic() - t0), waiting=max(0, len(need) - stats["details"] - stats["detail_errors"]), busy=getattr(net, "busy", 0))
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
    keep = ("id", "title", "company", "location", "url", "posted", "posted_approx", "first_seen", "last_seen", "deadline", "verdict", "reason", "evidence", "kind", "field", "flags", "read", "pay", "skills", "tags", "tier", "baseline")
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
           "discovery": state.get("last_discovery"), "totals": {"listed": len(companies), "readable": sum(bool(i.get("ok")) for i in vals), "with_india": sum(bool(i.get("india")) for i in vals),
                      "ruled_out": sum(j.get("verdict") == "no" for j in state["jobs"].values()),
                      "discovered": len(state.get("discovered", []))}, "run": state.get("last_run")}
    out.mkdir(parents=True, exist_ok=True)
    (out / "jobs.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    return doc


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--only")
    a.add_argument("--state", default=str(ROOT / "state.json"))
    a.add_argument("--minutes", type=float, default=40)
    a.add_argument("--no-discover", action="store_true")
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
            if not a.only and not a.no_discover:
                from .discover import more_names
                names = json.loads((ROOT / "data/candidates.json").read_text())["names"]
                names += [n for n in await more_names(state, net) if n not in names]
                d = await discover(names, companies, state, net, seconds=min(300, a.minutes * 60 * 0.12))
                print("discovery:", json.dumps(d), file=sys.stderr)
                state["last_discovery"] = d
            everyone = companies + [c for c in state.get("discovered", []) if not a.only]
            return await run(everyone, state, net, a.minutes - (min(300, a.minutes * 60 * 0.12) / 60 if not a.only and not a.no_discover else 0))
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
    doc = publish(companies + state.get("discovered", []), manual, state, ROOT / "site/data")
    top = [c for c in doc["companies"] if c["tier"] == 1]
    bad = [f"{c['name']} ({c.get('error') or c['status']})" for c in top if c["status"] in ("error", "name")]
    print(f"{len(doc['jobs'])} openings published. Priority companies read: {len(top) - len(bad)} of {len(top)}.")
    if bad:
        print("Not read: " + ", ".join(bad))
    if len(bad) > len(top) * 0.6:
        sys.exit("Most priority companies could not be read; check the log above.")


if __name__ == "__main__":
    main()
