"""Find more companies automatically.

data/candidates.json lists company names. For each name the collector tries the likely board names on
Greenhouse, Lever, Ashby and SmartRecruiters (all public job-board APIs). A board that exists and has
openings in India is added to the run as a pool company; one that exists without India openings is
tried again after a month; one that does not exist is not tried again for 90 days.
Each run tries a few hundred, so the whole list is covered over a day or two and kept fresh after that.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

from .sources import READERS

SYSTEMS = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable", "recruitee", "breezy", "bamboohr", "personio")
RETRY_EMPTY = timedelta(days=30)
RETRY_MISSING = timedelta(days=90)


def slugs(name: str) -> list[str]:
    """Board names a company is likely to use: acme, acme-labs, acmelabs, acmehq, acmeindia ..."""
    base = re.sub(r"\(.*?\)|[.,&'’]", " ", name.lower())
    words = [w for w in re.split(r"[^a-z0-9]+", base) if w]
    if not words:
        return []
    joined, dashed = "".join(words), "-".join(words)
    out = [joined, dashed] if len(words) > 1 else [joined]
    out += [joined + "hq", joined + "india", joined + "careers"]
    for tail in ("ai", "labs", "technologies", "tech", "inc"):
        if words[-1] == tail and len(words) > 1:
            out.append("".join(words[:-1]))
    seen, keep = set(), []
    for s in out:
        if s not in seen and 2 < len(s) < 50:
            seen.add(s)
            keep.append(s)
    return keep


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else datetime(2000, 1, 1, tzinfo=timezone.utc)


async def exists(ats: str, slug: str, net) -> str | None:
    """Return the board's display name if the board exists and has any openings, else None."""
    try:
        if ats == "greenhouse":
            d = await net.json(f"https://boards-api.greenhouse.io/v1/boards/{slug}")
            return d.get("name") or slug
        if ats == "lever":
            d = await net.json(f"https://api.lever.co/v0/postings/{slug}?mode=json&limit=1")
            return slug if isinstance(d, list) and d else None
        if ats == "ashby":
            d = await net.json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
            return slug if d.get("jobs") else None
        if ats == "smartrecruiters":
            d = await net.json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=1")
            rows = d.get("content") or []
            if not d.get("totalFound"):
                return None
            return ((rows[0].get("company") or {}).get("name") if rows else None) or slug
        if ats == "workable":
            d = await net.json(f"https://apply.workable.com/api/v3/accounts/{slug}/jobs", body={"query": "", "location": [], "department": [], "worktype": [], "remote": []})
            return slug if d.get("total") or d.get("results") else None
        if ats == "recruitee":
            d = await net.json(f"https://{slug}.recruitee.com/api/offers/")
            return slug if d.get("offers") else None
        if ats == "breezy":
            d = await net.json(f"https://{slug}.breezy.hr/json")
            return slug if isinstance(d, list) and d else None
        if ats == "bamboohr":
            d = await net.json(f"https://{slug}.bamboohr.com/careers/list")
            return slug if d.get("result") else None
        if ats == "personio":
            t = await net.text(f"https://{slug}.jobs.personio.de/xml")
            return slug if "<position>" in t else None
    except Exception:  # noqa: BLE001  404 and friends: no such board
        return None
    return None


def pretty(slug: str) -> str:
    s = re.sub(r"(hq|india|careers)$", "", slug)
    return re.sub(r"[-_]+", " ", s).title()


async def discover(names: list[str], known: list[dict], state: dict, net, limit: int = 8000, seconds: float = 300) -> dict:
    now = datetime.now(timezone.utc)
    probe = state.setdefault("probe", {})
    if state.get("probe_v") != 2:  # Workable was probed with an endpoint that misses most boards: try those again
        for k in [k for k, v in probe.items() if k.startswith("workable:") and not v.get("exists")]:
            del probe[k]
        state["probe_v"] = 2
    found = state.setdefault("discovered", [])
    have = {(c["ats"].replace("-eu", ""), c["slug"].lower()) for c in known} | {(c["ats"], c["slug"].lower()) for c in found}

    def norm(x):
        return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(inc|ltd|limited|llc|india|technologies|group|corp|pvt|private)\b", "", x.lower()))
    taken = {norm(c["name"]) for c in known} | {norm(c.get("found_for", "")) for c in found}
    names = [n for n in names if norm(n) not in taken]  # companies already in the list keep their known board

    todo = []
    for rank in range(8):  # first the plain name on every system, then the other spellings
        if rank >= 2 and len(names) > 3000:
            break  # for very long lists only the two likeliest spellings
        for n in names:
            s = slugs(n)
            if rank >= len(s):
                continue
            for ats in SYSTEMS:
                key = f"{ats}:{s[rank]}"
                if (ats, s[rank]) in have:
                    continue
                p = probe.get(key)
                if p and now - when(p["at"]) < (RETRY_EMPTY if p.get("exists") else RETRY_MISSING):
                    continue
                todo.append((n, ats, s[rank], key))
    todo = todo[:limit]
    stats = {"tried": 0, "boards": 0, "added": 0}
    sem = {a: asyncio.Semaphore(16) for a in SYSTEMS}
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    async def one(name, ats, slug, key):
        async with sem[ats]:
            stats["tried"] += 1
            title = await exists(ats, slug, net)
            probe[key] = {"at": stamp, "exists": bool(title)}
            if not title:
                return
            stats["boards"] += 1
            c = {"name": title if title != slug else name, "ats": ats, "slug": slug, "tier": 2, "tags": ["discovered"], "found_for": name}
            try:
                rows, _ = await asyncio.wait_for(READERS[ats](c, net), 90)
            except Exception:  # noqa: BLE001
                return
            if rows and (ats, slug) not in have:
                have.add((ats, slug))
                found.append(c)
                stats["added"] += 1

    try:
        await asyncio.wait_for(asyncio.gather(*(one(*x) for x in todo)), timeout=seconds)
    except asyncio.TimeoutError:
        pass
    stats["left"] = max(0, len(todo) - stats["tried"])
    return stats


YC_LIST = "https://yc-oss.github.io/api/companies/all.json"


async def more_names(state: dict, net) -> list[str]:
    """Y Combinator's public company list (about 5,000 names), refreshed weekly. Companies with an India
    presence and those hiring come first, since they are the likeliest to have openings here."""
    cache = state.get("yc_names") or {}
    if cache.get("at") and datetime.now(timezone.utc) - when(cache["at"]) < timedelta(days=7):
        return cache["names"]
    try:
        rows = await net.json(YC_LIST)
    except Exception:  # noqa: BLE001  the list is a bonus; discovery works without it
        return cache.get("names", [])
    def rank(x):
        where = " ".join(map(str, (x.get("regions") or []) + [x.get("all_locations") or ""]))
        return (0 if "India" in where else 1, 0 if x.get("isHiring") else 1, 0 if x.get("status") == "Active" else 1)
    names = [x["name"] for x in sorted(rows, key=rank) if x.get("name") and x.get("status") != "Inactive"]
    state["yc_names"] = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "names": names}
    return names
