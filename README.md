# Fresher Radar

Finds openings in India that a 2027 graduate can apply for, read directly from employers' own careers sites every hour.

## Set it up (about 10 minutes)

1. On GitHub, create a **public** repository called `fresher-radar`. Leave it empty. (Free accounts can only publish a website from a public repository.)
2. Choose **uploading an existing file**, then drag in everything inside this folder, including the `.github` folder, and press **Commit changes**.
   On a Mac, press Command + Shift + . in Finder to see `.github`.
3. Open **Settings → Pages**. Under "Source", choose **GitHub Actions**.
4. Open **Actions → Check careers sites → Run workflow**. The first check can take up to 45 minutes.
5. Your website is at `https://YOUR-USERNAME.github.io/fresher-radar/`. It updates itself from then on.

Your saved and applied jobs stay in your own browser. They are not uploaded, so they don't follow you to another device.

## How it decides

| Label | Meaning |
| --- | --- |
| Looks eligible | The posting names 2027 graduates, freshers, students or 0 years, or it is an internship or graduate role with nothing against you |
| Check first | Nothing rules you out, but nothing confirms it, or it asks for about 1 year |
| Probably needs experience | No number of years is given, but the wording expects experience. Hidden until you tick it |
| Not shown | 2+ years required, another graduation year, PhD or MBA only, senior title, unpaid, or past its deadline |

- Each label shows the sentence it came from.
- Pay appears only when the posting states it. It is never estimated.
- A job disappears as soon as the employer removes it. If a site can't be read, its jobs stay for 72 hours and then go.
- The **Companies** page lists every priority company that could not be read, so a gap is never hidden.

The rules read ordinary English and will sometimes be wrong. Confirm on the employer's page before applying.

## Change things

- **Add a company:** open its careers page and look at the address. Add a line to `data/companies.json` copied from a company on the same system, with `"tier": 1`.

| Address contains | `ats` | `slug` |
| --- | --- | --- |
| `greenhouse.io/NAME` | `greenhouse` | NAME |
| `jobs.lever.co/NAME` | `lever` | NAME |
| `jobs.ashbyhq.com/NAME` | `ashby` | NAME |
| `smartrecruiters.com/NAME` | `smartrecruiters` | NAME |
| `NAME.wd5.myworkdayjobs.com/SITE` | `workday` | NAME, plus `"wd": "wd5", "site": "SITE"` |

- **Graduation year:** `TARGET_YEAR` in `collector/run.py`.
- **Eligibility rules:** `collector/eligibility.py`. Add the posting that went wrong to `tests/test_eligibility.py` first, then run `python -m pytest`.
- **Check one company on your computer:** `pip install httpx`, then `python -m collector.run --only citi`.

## Good to know

- GitHub can start the hourly check late, and pauses scheduled checks in public repositories after 60 days without activity. If that happens, press **Enable workflow** on the Actions page.
- LinkedIn, Naukri and similar sites are left out because they don't allow automated reading.
- The wider company pool started from board addresses in public job trackers on GitHub (mainly `jobs-fresher-india`). Each address is re-checked by the collector; the code here is original.

## Keeping it fresh

- **Refresh** (top of the page) loads the newest results right away. An open page also looks for new results every 5 minutes.
- **Check sites now** starts a brand-new check of every careers site. It opens a GitHub issue titled "Refresh"; press *Submit* and a check starts (about 40 minutes). If a check finished in the last 15 minutes, the request is closed without starting another. Needs a free GitHub account.
- Checks are scheduled every 20 minutes. GitHub sometimes starts scheduled runs late, so the gap can be longer.
- Results are saved to the `data` branch as soon as a check finishes, and the website reads them from there, so a failed website publish no longer leaves the page stale.

## Finding more companies by itself

`data/candidates.json` holds about 1,400 company names. Every run tries the likely board names for some of them on
Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee, Breezy HR, BambooHR and Personio. Y Combinator's public list of
about 5,000 companies is added automatically each week (India-based and hiring companies first). Boards that exist and have openings in India are added automatically
(shown as "companies found automatically"). To grow the list, just add names to that file.
