"""Decide whether a 2027 graduate with no work experience can apply for a job.

Every decision carries the sentence it was based on, so the website can show
the evidence instead of asking you to trust a label.

Verdicts
  yes    the posting itself points to students, freshers or your graduation year
  unlikely  no number of years is given, but the wording expects experience
  maybe  nothing rules you out, but nothing confirms it either (or it asks for about 1 year)
  no     the posting rules you out (2+ years, another batch, PhD only, senior title ...)
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta, timezone

NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
       "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15}
N = r"(\d{1,2}(?:\.\d)?|" + "|".join(NUM) + r")"

# ---------------------------------------------------------------- text helpers


def to_text(raw: str | None) -> str:
    """HTML (even double-escaped) to plain text that keeps one item per line."""
    if not raw:
        return ""
    t = str(raw)
    for _ in range(2):
        if re.search(r"&(lt|gt|amp|nbsp|#\d+|quot|rsquo|bull);", t):
            t = html.unescape(t)
    t = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|ul|ol|section)>|<(li|p|h[1-6]|div)\b[^>]*>", "\n", t)
    t = re.sub(r"<[^>]{1,2000}>", " ", t)
    t = t.replace("\u00a0", " ").replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"[\u2010-\u2015\u2212]", "-", t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\s*\n\s*", "\n", t).strip()


def _sentences(text: str):
    for line in text.split("\n"):
        for s in re.split(r"(?<=[.;!?])\s+(?=[A-Z0-9\u2022*-])|\s[\u2022\u00b7]\s", line):
            s = s.strip(" \u2022\u00b7*-\t")
            if s:
                yield s


def _clip(s: str, at: int = 0, width: int = 190) -> str:
    if len(s) <= width:
        return s
    a = max(0, at - width // 2)
    a = 0 if a < 12 else a
    out = s[a:a + width]
    return ("\u2026" if a else "") + out.strip() + ("\u2026" if a + width < len(s) else "")


def _num(s: str) -> float:
    s = s.lower()
    return float(NUM[s]) if s in NUM else float(s)


# ---------------------------------------------------------------- title rules

SENIOR_TITLE = re.compile(
    r"\b(senior|sr|snr|staff|principal|lead|leader|manager|mgr|director|head|vp|avp|svp|evp|"
    r"vice[- ]president|president|chief|architect|expert|fellow|distinguished|supervisor|"
    r"experienced|mid[- ]?level|mid[- ]?senior|team[- ]?lead|partner|consultant ii|specialist ii)\b", re.I)
# "Product Manager Intern" or "Management Trainee" are still student roles.
LEVEL_TITLE = re.compile(
    r"(?:\b(?:engineer|engr|eng|archt/engr|developer|scientist|analyst|associate|technician|consultant|researcher|sde|swe|sdet|mts|"
    r"designer|specialist|administrator|programmer|tester|qa|support|operations|science|engineering|development)\s*[-,(/]?\s*"
    r"(?:level\s*|l)?(ii|iii|iv|v|vi|[2-9])\b)|\b(?:level|grade|band)\s*(ii|iii|iv|[2-9])\b|\b(?:sde|swe|mts|sdet)[- ]?([2-9])\b", re.I)
STUDENT_TITLE = re.compile(
    r"\b(intern|interns|internship|internships|apprentice|apprentices|apprenticeship|trainee|trainees|fresher|freshers|"
    r"new[- ]?grad(?:uate)?s?|graduate (?:engineer|trainee|program(?:me)?|analyst|software|developer|technical|apprentice|scheme)|"
    r"(?:engineering|software|technology|technical|campus|university|early)[- ]graduates?|campus|university (?:graduate|grad|hire|hiring)|"
    r"early[- ]careers?|early[- ]talent|entry[- ]level|co[- ]?op|summer analyst|summer associate|winter analyst|"
    r"full[- ]time analyst|student|students|thesis|20(?:26|27) (?:graduate|grad|batch|start)|batch (?:of )?2027|class of 2027)\b", re.I)
JUNIOR_TITLE = re.compile(
    r"\b(junior|jr)\b|\b(?:engineer|developer|scientist|analyst|sde|swe|sdet|mts|researcher)\s*[-,(]?\s*(?:i|1)\b|\bassociate (?:software|data|engineer|developer|"
    r"machine|ml|ai|systems?|product engineer|analyst|scientist|research|member|quality|cloud|security|devops|backend|frontend|full)", re.I)
INTERNISH = re.compile(r"\b(interns?|internships?|co[- ]?op|summer analyst|summer associate|winter analyst|thesis)\b", re.I)
APPRENTICE = re.compile(r"\b(apprentices?|apprenticeship)\b", re.I)


def job_kind(title: str, employment_type: str = "") -> str:
    if APPRENTICE.search(title):
        return "apprenticeship"
    if INTERNISH.search(title) or re.search(r"\bintern", employment_type or "", re.I):
        return "internship"
    return "full-time"


# ---------------------------------------------------------------- field

FIELDS = [
    ("quant", r"\b(quant|quants|quantitative|algo(?:rithmic)? trad\w*|trader|trading|strategist|market mak\w*|alpha research\w*)\b"),
    ("ai", r"\b(ai|a\.i\.|ml|ai/ml|machine[- ]learning|deep[- ]learning|data scien\w+|data science|nlp|llms?|gen ?ai|genai|generative|"
           r"computer vision|applied scien\w+|artificial intelligence|agentic|reinforcement learning|speech|perception|research scien\w+|mlops)\b"),
    ("data", r"\b(data|analytics|analyst|business intelligence|bi|insights|decision science)\b"),
    ("software", r"\b(software|sde|swe|sdet|developer|programmer|full[- ]?stack|back[- ]?end|front[- ]?end|web|mobile|android|ios|java|python|"
                 r"golang|devops|sre|site reliability|cloud|platform|infrastructure|kernel|compiler|security|cyber\w*|application|applications|"
                 r"technology|technical|computer|it|information technology|systems?|automation|qa|test|testing|quality engineer|network|"
                 r"engineer|engineering|mts|member of technical staff|product engineer|solutions? engineer|api|react|node|sde|c\+\+)(?!\w)"),
    ("research", r"\b(research|researcher|scientist)\b"),
]
HARDWARE = re.compile(
    r"\b(asic|rtl|vlsi|silicon|soc|fpga|analog|mixed[- ]signal|physical design|layout|dft|design verification|verification engineer|"
    r"hardware|semiconductor|circuit|embedded|firmware|rf|photonics|cad|eda)\b", re.I)
NOT_TECH = re.compile(
    r"\b(sales|marketing|financial analyst|finance|treasury|accountant|accounting|accounts?|tax|audit\w*|payroll|legal|counsel|recruit\w*|talent acquisition|human resources|hr|"
    r"nurse|clinical|medical|pharma\w*|mechanical|civil|structural|electrical|chemical|hvac|construction|warehouse|driver|technician|"
    r"customer (?:care|service|support|success)|collections?|business development|relationship|administrative|receptionist|"
    r"facilities|procurement|supply chain|logistics|content|copywriter|graphic|video|promotions?|seo|search engine optimi\w+|photograph\w*|social media|events?|teacher|"
    r"chef|hotel|retail store|store|merchandis\w*|field service|manufacturing|production|maintenance|safety|"
    r"actuarial|underwrit\w*|claims|insurance|translator|localization|data entry|data rater|rater|annotator)\b", re.I)


# Titles that contain "data", "AI", "analyst" or "engineer" but are not the kind of work meant by those words
BACK_OFFICE = re.compile(
    r"\b(data rater|rater|annotat\w+|ai trainers?|quality control specialist|kyc|anti[- ]money|aml|reference data|operations? (?:support )?analyst|"
    r"client onboard\w*|transaction analyst|payments? processing|clearing|settlement|human capital|middle office|fund accounting|wealth management|"
    r"asset management|private credit|credit asset|custody|compliance|inventory|reconciliation|financial (?:control|planning|reporting)|impairment|"
    r"media analyst|data center (?:security|technician|operations)|data entry|deal registration|service desk|"
    r"bearing|rotor|structur(?:es|al)|retrofit|package design|turbine|welding|piping|hydraulic\w*|aerodynamic\w*|stress engineer|flight physics|"
    r"technical specialist|genius|retail|dceo|data center engineering|quoteless|cost engineer|sales (?:engineer|specialist)|field (?:service|application)|process engineer|quality control)\b", re.I)


def job_field(title: str) -> str:
    t = re.sub(r"[_/|]", " ", title)
    t = re.sub(r"talent acquisition", " ", t, flags=re.I)  # Amazon puts the recruiting team in its titles
    if BACK_OFFICE.search(t):
        return "other"
    strong_ai = re.search(FIELDS[1][1], t, re.I)
    if re.search(r"\bcyber|\binformation security\b", t, re.I) and not strong_ai:
        return "software"
    if re.search(FIELDS[0][1], t, re.I):
        return "quant"
    if HARDWARE.search(t):
        return "ai" if strong_ai else "hardware"
    if strong_ai:
        return "ai"
    if NOT_TECH.search(t) and not re.search(r"\b(software|developer|sde|swe|react|data (?:engineer|analy\w+)|programmer|machine learning)\b", t, re.I):
        return "other"
    for name, rx in FIELDS[2:]:
        if re.search(rx, t, re.I):
            return name
    return "other"


# ---------------------------------------------------------------- experience

YEARS = r"(?:years?|yrs?|yoe)"
EXP_RANGE = re.compile(rf"(?<![\w./]){N}\s*\+?\s*(?:-|to|\u2013|/)\s*{N}\s*\+?\s*{YEARS}\b", re.I)
EXP_PLUS = re.compile(rf"(?<![\w./-]){N}\s*(?:\(\d+\)\s*)?(\+|plus|or more|and above)?\s*{YEARS}\b\.?'?(\s*(?:\+|or more|and above|plus))?", re.I)
EXP_LESS = re.compile(rf"\b(?:less than|under|up ?to|upto|maximum(?: of)?|max\.?|no more than|below|within)\s+{N}\s*\+?\s*{YEARS}\b", re.I)
EXP_WORD = re.compile(r"\bexperience[ds]?\b|\bexp\b|\bexpertise\b|\bhands[- ]on\b|\bworking (?:with|in|as|on|knowledge)\b|\bbackground in\b|\btrack record\b|"
                      r"\byoe\b|\bindustry\b|\bprofessional(?:ly)?\b|\bpost[- ]qualification\b", re.I)
NOT_EXP = re.compile(
    r"\byears? (?:of age|old)\b|\b(?:founded|established|history|legacy|heritage|anniversary|bond|contract|agreement|program(?:me)?|rotation\w*|"
    r"vesting|vest|warranty|celebrat\w*|serving|trusted|for (?:over|more than|nearly))\b|"
    r"\b(?:last|past|next|coming|within the|every|per|first|previous|over the) (?:\w+ )?(?:\d+|two|three|five|ten|few) years?\b|"
    r"\b(?:degree|course|diploma|b\.?tech|bachelor'?s?)\s+(?:of|with)\s+(?:minimum\s+)?(?:3|4|three|four) years?\b|"
    r"\b(?:3|4|5|three|four|five)[- ]years?\s+(?:full[- ]time\s+)?(?:degree|bachelor|course|program|b\.?tech|ug|integrated|undergraduate|academic|engineering degree)", re.I)
SOFT = re.compile(
    r"\b(?:is a plus|a plus\b|plus point|preferred|preferably|nice[- ]to[- ]have|good to have|bonus|desirable|desired|advantage\w*|would be great|"
    r"ideally|beneficial|optional|not mandatory|not required|added advantage|great if)\b", re.I)
SOFT_HEAD = re.compile(
    r"^(?:additional (?:or )?)?(?:preferred|nice[- ]to[- ]haves?|good to have|bonus|desirable|desired|plus points|what would (?:make|set)|brownie|"
    r"additional (?:or preferred )?qualifications?|extra credit|ideally)\b.{0,60}$", re.I)
HARD_HEAD = re.compile(
    r"^(?:(?:minimum|basic|required|key|must[- ]have|essential|mandatory)\b.{0,50}|(?:qualifications?|requirements?|responsibilities|eligibility|"
    r"what (?:you|we).{0,40}|who you are.{0,20}|skills.{0,30}|about .{0,40}|education.{0,30}|experience.{0,20}|your .{0,40}|key .{0,40}|"
    r"job (?:description|responsibilities|requirements).{0,20}|benefits.{0,30}|additional information))\s*:?$", re.I)
FRESHER = re.compile(
    r"\b(?:freshers?|fresh graduates?|recent(?:ly)? graduat\w+|new (?:college )?grad(?:uate)?s?|entry[- ]level(?! (?:understanding|knowledge|familiarity|experience with))|no (?:prior |previous |work |professional )*experience (?:is )?(?:required|needed|necessary)|"
    r"final[- ]year (?:students?|of)|pre[- ]?placement|campus hir\w+|university (?:hire|hiring)|"
    r"currently (?:pursuing|enrolled|studying)|pursuing (?:a |an |your |their )?(?:full[- ]time )?(?:bachelor|master|b\.?\s?tech|m\.?\s?tech|b\.?e\b|m\.?s\b|degree|undergraduate|graduate|ph\.?d)|"
    r"(?:enrolled|enrollment) in (?:a |an )?(?:\w+ ){0,3}(?:bachelor|master|degree|university|college|undergraduate|graduate|m\.?tech|b\.?tech)|"
    r"or be expecting to achieve|expect(?:ed|ing) to graduate)\b", re.I)
BOASTS = re.compile(r"\b(?:our|the|as|these) (?:interns?|new grad\w*|freshers?)|\b(?:mentor|coach|guide|train|supervis|onboard|lead)\w*\b.{0,40}\b(?:interns?|freshers?|graduates?|entry[- ]level)", re.I)
NEEDS_EXP = re.compile(
    r"\b(?:proven|extensive|significant|demonstrated|demonstrable|substantial|considerable|prior|previous|strong|solid)(?:,? (?:hands[- ]on|practical|professional|industry|working|work|technical|relevant))* experience\b|"
    r"\b(?:several|many|multiple) years of\b|\b(?:seeking|looking for|seasoned|ideal for|as) (?:an? |the )?(?:\w+,? ){0,4}?experienced (?:\w+ ){0,3}(?:engineer|developer|analyst|professional|scientist)s?\b|"
    r"\b(?:proven|strong|demonstrated) track record\b|\bseasoned\b", re.I)
NO_FRESHER = re.compile(r"\b(?:not (?:for|open to|suitable for)|no|non)\s+freshers?\b|freshers? (?:please )?(?:do not|don't|need not|are not)", re.I)


def _experience(text: str):
    """Return (required_years|None, evidence, zero_evidence)."""
    soft_section = False
    hard: list[tuple[float, str]] = []
    zero = None
    lines = text.split("\n")
    for raw in lines:
        line = raw.strip(" \u2022\u00b7*-\t")
        if not line:
            continue
        head = line.rstrip(":").strip()
        if len(head) < 90 and SOFT_HEAD.match(head):
            if _raw_years(head) is None:
                soft_section = True
            continue  # "Preferred: 3+ years" on one line is soft as a whole
        if len(head) < 70 and HARD_HEAD.match(head):
            soft_section = False
            if _raw_years(head) is None:
                continue
            # "Experience: 5-7 years" is a heading and a rule in one line
        for s in _sentences(line):
            got = _years_in(s)
            if got is None:
                continue
            years, at = got
            ev = _clip(s, at)
            if years == 0:
                zero = zero or ev
            if soft_section or SOFT.search(s):
                continue
            hard.append((years, ev))
    if not hard:
        return None, None, zero
    years, ev = max(hard, key=lambda x: x[0])
    return years, ev, zero


def _required(text: str):
    """Sentences outside any "preferred" or "nice to have" section."""
    soft = False
    for raw in text.split("\n"):
        head = raw.strip(" \u2022\u00b7*-\t").rstrip(":").strip()
        if len(head) < 90 and SOFT_HEAD.match(head):
            soft = True
        elif len(head) < 70 and HARD_HEAD.match(head):
            soft = False
        if not soft:
            yield from _sentences(raw)


def _years_in(s: str):
    """Lowest number of years that satisfies this sentence, or None if it isn't about experience."""
    if not EXP_WORD.search(s):
        # "2-4 years" alone on a line after "Experience:" still counts
        if not re.fullmatch(rf"(?:minimum |at least |min\.? )?{N}\s*(?:\+|-|to)?\s*(?:{N})?\s*\+?\s*{YEARS}\.?", s, re.I):
            return None
    # Alternatives by degree: "Bachelor's and 3 years OR Master's and 1 year". You will hold a Master's.
    parts = re.split(r"\bOR\b|;\s*or\s|\bor (?=(?:a |an )?(?:master|m\.?s\b|m\.?tech|ph\.?d|advanced degree|bachelor|b\.?s\b))", s)
    if len(parts) > 1:
        vals = []
        for p in parts:
            if re.search(r"ph\.?\s?d|doctora", p, re.I) and not re.search(r"master|m\.?tech|bachelor", p, re.I):
                continue
            y = _raw_years(p)
            if y is not None:
                vals.append((y[0], s.find(p) + y[1]))
            elif re.search(r"\bmaster'?s?\b|m\.?tech\b", p, re.I) and any(_raw_years(q) for q in parts):
                vals.append((0.0, max(0, s.find(p))))
        if vals:
            return min(vals)
    return _raw_years(s)


def _raw_years(s: str):
    best = None
    for m in EXP_LESS.finditer(s):
        if not _ignored(s, m):
            return (0.0, m.start())
    taken = []
    for m in EXP_RANGE.finditer(s):
        if _ignored(s, m):
            continue
        lo = min(_num(m.group(1)), _num(m.group(2)))
        taken.append((m.start(), m.end()))
        if lo <= 15 and (best is None or lo > best[0]):
            best = (lo, m.start())
    for m in EXP_PLUS.finditer(s):
        if any(a <= m.start() < b for a, b in taken) or _ignored(s, m):
            continue
        y = _num(m.group(1))
        if y <= 20 and (best is None or y > best[0]):
            best = (y, m.start())
    return best


def _ignored(s: str, m: re.Match) -> bool:
    a, b = max(0, m.start() - 34), min(len(s), m.end() + 26)
    win = s[a:b]
    x = NOT_EXP.search(win)
    if not x:
        return False
    # "5 years of experience ... contract" keeps counting when 'experience' directly follows the number
    return not re.match(r"\s*(?:of\s+)?(?:\w+\s+){0,3}experience", s[m.end():], re.I)


# ---------------------------------------------------------------- graduation year

GRAD_CTX = re.compile(r"\b(graduat\w*|batch(?:es)?|pass(?:ing)?[- ]?outs?|passed[- ]out|class of|completing|completion of (?:your |their |the )?(?:degree|studies|course)|"
                      r"degree (?:by|in|before)|finish(?:ing)? (?:your |their )?(?:degree|studies)|year of passing|yop)\b", re.I)
YEAR = re.compile(r"\b(20[2-3]\d)\b")


def _grad_years(text: str, target: int):
    """Return (True|False|None, evidence): does the posting name the target graduation year?"""
    verdicts = []
    for s in _sentences(text):
        for c in GRAD_CTX.finditer(s):
            win_a, win_b = max(0, c.start() - 45), min(len(s), c.end() + 90)
            win = s[win_a:win_b]
            ys = [(int(m.group(1)), m.start()) for m in YEAR.finditer(win)]
            if not ys:
                continue
            years = [y for y, _ in ys]
            ev = _clip(s, c.start())
            # "Summer 2027 internship ... graduating" needs the year to belong to graduation
            rng = re.search(r"\b(20[2-3]\d)\b\s*(?:-|to|through|and|until)\s*(?:\w+\s+){0,2}(20[2-3]\d)\b", win, re.I)
            lo, hi = min(years), max(years)
            if target in years:
                before = re.search(rf"\b(?:before|prior to)\s+(?:\w+\s+)?{target}\b", win, re.I)
                verdicts.append((None if before else True, ev))
            elif rng and lo < target < hi:
                verdicts.append((True, ev))
            elif re.search(r"\b(?:or later|or after|and later|onwards?|and above|and beyond|\+|and after|or above)\b", win, re.I) and lo <= target:
                verdicts.append((True, ev))
            elif re.search(r"\b(?:or earlier|or before|and earlier|and before|and below)\b", win, re.I) and hi >= target:
                verdicts.append((True, ev))
            elif re.search(r"\b(?:after|later than|since)\s+(?:\w+\s+)?20[2-3]\d", win, re.I) and lo < target and not re.search(r"no later than|not later than", win, re.I):
                verdicts.append((True, ev))
            elif re.search(r"\b(?:by|no later than|not later than|before|on or before)\s+(?:\w+\s+){0,3}20[2-3]\d", win, re.I) and hi > target:
                verdicts.append((True, ev))
            else:
                verdicts.append((False, ev))
    for v in verdicts:
        if v[0] is True:
            return v
    for v in verdicts:
        if v[0] is False:
            return v
    return None, None


PENULT = re.compile(r"\b(penultimate|pre[- ]?final)[- ](?:academic )?(?:year)\b|\b(?:second|third|2nd|3rd)[- ]year (?:student|b\.?\s?tech|undergraduate)", re.I)
FINALYR = re.compile(r"\bfinal[- ](?:academic )?(?:year|semester)\b|\blast (?:year|semester) of\b", re.I)
PHD_ONLY = re.compile(
    r"(?:(?:currently |actively )?(?:pursuing|enrolled in|completing|working towards?|obtaining|have|hold|holding|possess)\s+(?:a |an |your |their )?ph\.?\s?d|"
    r"ph\.?\s?d\.?(?: degree)? (?:is )?(?:required|mandatory|student|candidate)|^ph\.?\s?d\b)", re.I)
OTHER_DEGREE = re.compile(r"\b((?i:bachelor|master|b\.?\s?tech|m\.?\s?tech|undergraduate)|B\.?E\b|M\.?E\b|B\.?S\.?c?\b|M\.?S\.?c?\b)")
MBA_ONLY = re.compile(r"\b(?:mba|pgdm|chartered accountant|c\.?a\.? (?:qualified|inter)|ca/cpa)\b", re.I)
WOMEN_ONLY = re.compile(r"\b(?:only (?:for )?women|women[- ]only|exclusively for women|female candidates only|only female)\b", re.I)


# ---------------------------------------------------------------- the decision


def assess(title: str, description: str | None, *, target_year: int = 2027, employment_type: str = "", level_hint: str = "") -> dict:
    text = to_text(description)
    student_title = bool(STUDENT_TITLE.search(title))
    kind = job_kind(title, employment_type)
    out = {"verdict": "maybe", "reason": "", "evidence": "", "kind": kind, "field": job_field(title),
           "years": None, "flags": [], "read": len(text) > 200}

    def done(verdict, reason, evidence=""):
        out.update(verdict=verdict, reason=reason, evidence=evidence or "")
        return out

    # 1. The title alone rules it out
    if re.search(r"\bph\.?\s?d\b|\bpost[- ]?doc\w*", title, re.I) and not re.search(r"\b(ms|master'?s?|m\.?tech|bs|bachelor'?s?)\b", title, re.I):
        return done("no", "For PhD candidates", title)
    if re.search(r"\bmba\b|\bchartered accountant\b", title, re.I) or re.search(r"\bCA\b(?!,)", title):
        return done("no", "For MBA or CA candidates", title)
    if not student_title and not INTERNISH.search(title):
        m = SENIOR_TITLE.search(title)
        if m:
            return done("no", "Senior or experienced title", title)
        if LEVEL_TITLE.search(title):
            return done("no", "Above entry level", title)
    ty = [int(y) for y in re.findall(r"\b(20[2-3]\d)\b", title)]
    if re.search(r"\b(batch|class of|graduates?|grads?)\b", title, re.I) and ty and target_year not in ty:
        return done("no", f"For {ty[0]} graduates", title)
    unpaid = re.search(r"\bunpaid\b|\bno stipend\b|\bwithout (?:a )?stipend\b", title + "\n" + text, re.I)
    if unpaid and not re.search(r"unpaid (?:leave|time|overtime|break)", text, re.I):
        return done("no", "Unpaid", _clip(next((x for x in _sentences(title + "\n" + text) if re.search(r"unpaid|stipend", x, re.I)), title)))
    if WOMEN_ONLY.search(text) or WOMEN_ONLY.search(title) or re.search(r"\b(women|girls)\b", title, re.I):
        out["flags"].append("Programme for women")

    lang = re.search(r"\b(french|german|italian|spanish|portuguese|japanese|mandarin|chinese|korean|arabic|dutch|russian|polish|turkish)\b", title, re.I)
    if lang:
        out["flags"].append(f"Asks for {lang.group(1).title()}")

    # 2. Graduation year named in the text
    grad, grad_ev = _grad_years(text, target_year)
    if grad is False:
        ys = sorted(set(YEAR.findall(grad_ev)))
        return done("no", "For another graduation year" + (f" ({', '.join(ys)})" if ys else ""), grad_ev)

    # 3. Year of study
    p = PENULT.search(text)
    if p and not FINALYR.search(text) and grad is not True:
        s = next((s for s in _sentences(text) if PENULT.search(s)), "")
        if not SOFT.search(s):
            return done("no", "For students a year or more from graduating", _clip(s))

    # 4. PhD / MBA only
    for s in _sentences(text):
        if PHD_ONLY.search(s) and not OTHER_DEGREE.search(re.sub(PHD_ONLY, "", s)) and not SOFT.search(s):
            if not re.search(r"\b(master'?s?|m\.?tech|bachelor'?s?|b\.?tech)\b", text, re.I):
                return done("no", "For PhD candidates", _clip(s))
    m = next((s for s in _sentences(text) if re.search(r"\b(?:pursuing|enrolled in|completing|obtained|obtaining|hiring|looking for|graduating (?:with|from)|candidates? (?:with|from)|must have|final[- ]year(?: of)?)\b.{0,60}\b(?:mba|pgdm)s?\b", s, re.I)
              and not OTHER_DEGREE.search(s) and not SOFT.search(s)), None)
    if m:
        return done("no", "For MBA or CA candidates", _clip(m))
    m = next((s for s in _sentences(text) if MBA_ONLY.search(s) and re.search(r"\b(required|must|from|pursuing|graduat\w+|qualif\w+)\b", s, re.I)), None)
    if m and not OTHER_DEGREE.search(text) and not re.search(r"\bengineering\b|\bcomputer science\b|any (?:degree|graduate)", text, re.I):
        return done("no", "For MBA or CA candidates", _clip(m))

    # 5. Experience
    years, exp_ev, zero_ev = _experience(text)
    in_title = _raw_years(to_text(title)) if re.search(r"\byears?\b|\byrs?\b", title, re.I) else None
    if in_title and (years is None or in_title[0] > years):
        years, exp_ev = in_title[0], title
    out["years"] = years
    if NO_FRESHER.search(text):
        s = next((s for s in _sentences(text) if NO_FRESHER.search(s)), "")
        return done("no", "Says it is not for freshers", _clip(s))
    if years is not None and years >= 2 and not (grad is True):
        # An internship that "asks" for years is usually describing its mentors; keep it but say so.
        if INTERNISH.search(title):
            out["flags"].append("Mentions years of experience")
            return done("maybe", f"Internship, but mentions {years:g} years", exp_ev)
        return done("no", f"Asks for {years:g}+ years of experience", exp_ev)

    # 6. Positive evidence, strongest first
    if grad is True:
        return done("yes", f"Open to {target_year} graduates", grad_ev)
    if student_title or kind in ("internship", "apprenticeship"):
        f = next((s for s in _sentences(text) if FRESHER.search(s) and not BOASTS.search(s)), "")
        word = {"internship": "Internship", "apprenticeship": "Apprenticeship"}.get(kind, "Graduate or trainee role")
        if years is not None and years >= 1:
            return done("maybe", f"{word}, but asks for about 1 year", exp_ev)
        if not out["read"]:
            return done("maybe", f"{word}; full description not read", title)
        return done("yes", f"{word}, no experience rule stated" if not f else f"{word} for students or new graduates", _clip(f) if f else title)
    if years is not None and 0 < years < 2:
        return done("maybe", f"Asks for about {years:g} year{'s' if years != 1 else ''}", exp_ev)
    if years == 0 or zero_ev:
        return done("yes", "Accepts 0 years of experience", exp_ev or zero_ev)
    f = next((s for s in _required(text) if FRESHER.search(s) and not BOASTS.search(s)), None)
    if f:
        return done("yes", "Says freshers or new graduates can apply", _clip(f, FRESHER.search(f).start()))
    if not out["read"]:
        return done("maybe", "Full description not read yet", "")
    if re.search(r"mid_senior|director|executive", level_hint or "", re.I):
        return done("unlikely", "Employer marks it mid-senior level", "")
    need = None if JUNIOR_TITLE.search(title) else next((x for x in _required(text) if NEEDS_EXP.search(x) and not SOFT.search(x) and not re.search(r"\b(candidate|user|customer|client|employee|your) experience|intern|academic|coursework|project work", x, re.I)), None)
    if need:
        return done("unlikely", "Expects experience but gives no number of years", _clip(need, NEEDS_EXP.search(need).start()))
    if JUNIOR_TITLE.search(title):
        return done("maybe", "Entry-level title, no experience rule stated", title)
    if re.search(r"entry|intern|graduate", level_hint or "", re.I):
        return done("maybe", "Employer marks it entry level", level_hint)
    return done("maybe", "No experience rule stated", "")


# ---------------------------------------------------------------- pay and deadline

CUR = r"(?:\u20b9|inr|rs\.?)"
AMT = r"(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)"


def _amount(num: str, unit: str) -> float:
    v = float(num.replace(",", ""))
    u = (unit or "").lower()
    if u in ("k",):
        return v * 1e3
    if u.startswith(("l", "lakh", "lac")):
        return v * 1e5
    if u.startswith("cr"):
        return v * 1e7
    if u == "m":
        return v * 1e6
    return v


def stated_pay(text: str) -> dict | None:
    """Pay written in the posting itself. Estimates are never produced."""
    t = re.sub(rf"(?<![\d,.]){AMT}\s*(?:inr|rupees|rs\.?)(?![a-z])", r"INR \1", to_text(text), flags=re.I)
    rx = re.compile(
        rf"(?:{CUR}\s*{AMT}\s*(k|lakhs?|lacs?|lpa|l|cr(?:ore)?s?|m)?\s*(?:-|to|/)?\s*(?:{CUR}?\s*{AMT}\s*(k|lakhs?|lacs?|lpa|l|cr(?:ore)?s?|m)?)?|"
        rf"{AMT}\s*(?:-|to)?\s*{AMT}?\s*(lpa|lakhs? per annum|lakhs? p\.?a))"
        rf"([^\n]{{0,40}})", re.I)
    for m in rx.finditer(t):
        a, ua, b, ub, c, d, lp, tail = m.groups()
        if c:
            lo, hi, per = _amount(c, "lakh"), _amount(d or c, "lakh"), "year"
        else:
            # The word before decides: ignore revenue, funding, loan sizes, referral bonuses.
            ctx = t[max(0, m.start() - 70):m.start()].lower()
            if not re.search(r"stipend|salary|ctc|compensation|pay\b|package|remuneration|base|fixed|offer", ctx + " " + tail.lower()):
                continue
            unit = ub or ua or ""
            lo, hi = _amount(a, ua or ub), _amount(b, unit) if b else _amount(a, ua)
            tl = (tail or "").lower()
            if re.search(r"month|p\.?m\b|/m\b", tl) or "stipend" in ctx:
                per = "month"
            elif re.search(r"year|annum|p\.?a\b|annual|lpa", tl + " " + unit.lower() + " " + ctx):
                per = "year"
            else:
                per = "month" if hi < 2e5 else "year"
        if lo > hi:
            lo, hi = hi, lo
        if per == "month" and not 1500 <= hi <= 1e6:
            continue
        if per == "year" and not 5e4 <= hi <= 5e7:
            continue
        return {"min": round(lo), "max": round(hi), "per": per}
    return None


MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
DEADLINE = re.compile(
    r"(?:apply (?:by|before|on or before)|application (?:deadline|close[sd]?(?: date)?|window (?:will )?clos\w+(?: on)?|end date)|last date(?: to apply)?|"
    r"deadline(?: to apply| for applications?)?|closing date|applications? (?:will )?(?:close|be accepted until|are due)|posting end date|"
    r"accept(?:ing|ed)? applications? (?:until|through|till))\s*(?:is|:|-|on|by)?\s*([^\n]{4,40})", re.I)


def parse_date(s: str) -> str | None:
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s.strip(), flags=re.I)
    m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", s)
    if m:
        return _iso(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(rf"\b(\d{{1,2}})[\s-]+({MONTHS})[a-z]*\.?,?[\s-]+(20\d\d)\b", s, re.I)
    if m:
        return _iso(int(m[3]), _mon(m[2]), int(m[1]))
    m = re.search(rf"\b({MONTHS})[a-z]*\.?\s+(\d{{1,2}}),?\s+(20\d\d)\b", s, re.I)
    if m:
        return _iso(int(m[3]), _mon(m[1]), int(m[2]))
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d\d)\b", s)
    if m and (int(m[1]) > 12 or int(m[2]) > 12):  # only when day and month cannot be confused
        d, mo = (int(m[1]), int(m[2])) if int(m[1]) > 12 else (int(m[2]), int(m[1]))
        return _iso(int(m[3]), mo, d)
    return None


def _mon(x: str) -> int:
    return ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].index(x.lower()[:3]) + 1


def _iso(y, m, d):
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def stated_deadline(text: str) -> str | None:
    for m in DEADLINE.finditer(to_text(text)):
        d = parse_date(m.group(1))
        if d:
            return d
    return None


# ---------------------------------------------------------------- location

CITIES = ("bengaluru|bangalore|hyderabad|secunderabad|pune|gurugram|gurgaon|noida|greater noida|new delhi|delhi|ncr|mumbai|navi mumbai|thane|chennai|"
          "kolkata|ahmedabad|gandhinagar|kochi|cochin|jaipur|chandigarh|mohali|indore|coimbatore|trivandrum|thiruvananthapuram|lucknow|"
          "bhubaneswar|vadodara|nagpur|mysuru|mysore|mangalore|mangaluru|visakhapatnam|vizag|vijayawada|tirupati|madurai|hosur|sriperumbudur|"
          "sricity|karnataka|telangana|maharashtra|tamil nadu|haryana|uttar pradesh|west bengal|gujarat|kerala|andhra pradesh|rajasthan")
INDIA = re.compile(rf"\bindia\b|\bIND\b|\b(?:{CITIES})\b", re.I)
NOT_INDIA = re.compile(r"\b(pakistan|sindh|indianapolis|indiana|united states|usa|canada|ontario|delhi, (?:ny|on|ca|la))\b", re.I)


def in_india(location: str, country: str | None = None) -> bool:
    if country:
        c = country.strip().lower()
        if c in ("in", "ind", "india"):
            return True
        if len(c) in (2, 3) or c in ("united states", "pakistan"):
            return False
    loc = location or ""
    if re.search(r"\bindia\b", loc, re.I):
        return True
    return bool(INDIA.search(loc)) and not NOT_INDIA.search(loc)


def iso_day(v) -> str | None:
    """Any source's date to YYYY-MM-DDTHH:MM:SSZ or YYYY-MM-DD; None if unknown."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        v = v / 1000 if v > 1e11 else v
        return datetime.fromtimestamp(v, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    s = str(v).strip()
    m = re.match(r"^(20\d\d-\d\d-\d\d)T(\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?$", s)
    if m:
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo:
                dt = dt.astimezone(timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return m.group(1)
    return parse_date(s)


IST = timezone(timedelta(hours=5, minutes=30))


def closing_day(v) -> str | None:
    """The last calendar day in India on which you can apply.

    Employers send closing moments such as 2026-12-17T18:30Z, which is midnight at the
    end of 17 December in India. Reading that as 18 December would cost you the job."""
    d = iso_day(v)
    if not d or len(d) == 10:
        return d
    t = datetime.fromisoformat(d.replace("Z", "+00:00"))
    t = (t - timedelta(seconds=1)).astimezone(IST)
    if t.hour < 12:  # closes in the Indian morning: the day before is the last safe day
        t -= timedelta(days=1)
    return t.date().isoformat()


def day_before(v) -> str | None:
    """Workday's end date is the moment the posting disappears, not the last day to apply:
    with "End Date: December 18" the page counts down to midnight at the end of the 17th."""
    d = iso_day(v)
    return (date.fromisoformat(d[:10]) - timedelta(days=1)).isoformat() if d else None
