"""Each case is taken from a real posting read on the employer's own site in December 2026."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
from collector.eligibility import assess, in_india, iso_day, job_field, stated_deadline, stated_pay, to_text  # noqa: E402

PAD = "\nWe build products used around the world and care about the people who use them." * 4

CASES = [
    # title, description, expected verdict, words the reason must contain
    ("Data Science Intern",  # PayPal R0139639
     "<li>MS/PhD Degree in Statistics, Mathematics, Computer Science</li><li>3 to 4 years analytics/Internship experience is a plus.</li>"
     "<li>This is a University position (Intern) , graduating in 2028 or 2029.</li>", "no", "graduation year"),
    ("SDE I Intern, Amazon University Talent Acquisition",  # Amazon 10627794
     "Software Development Engineer 6 months Internship - 2027 (In-Person). start dates between July - December 2027<br/>"
     "- Currently enrolled in a Bachelor’s or Master’s Degree in Computer Science at time of application -Year of Graduation 2028", "no", "graduation year"),
    ("Customer and Partner Solutions Engineering Intern, BS/MS, Summer 2027 (English)",  # Google
     "<li>Currently pursuing a Bachelor's or Master's degree in Computer Science.</li><li>Enrolled in the Penultimate academic year of a Bachelor’s or Master’s degree.</li>",
     "no", "year or more"),
    ("Web Solutions Engineer I, YouTube",  # Google: 'I' title but 2 years
     "<li>Bachelor's degree in Computer Science</li><li>2 years of experience in full-stack software development.</li>", "no", "2+ years"),
    ("Software Engineer, Security/Privacy",  # Google
     "<li>1 year of experience with software development in one or more programming languages</li><li>1 year of experience with data structures and algorithms.</li>",
     "maybe", "1 year"),
    ("Software Development Trainee",  # Wabtec R0118376
     "<li>BE/B.Tech in Computer Science or Information Systems.</li><li>Candidates who graduated in 2025 and above are eligible to apply.</li>"
     "<li>Fresh graduates with 0-1 year of experience.</li>", "yes", "2027"),
    ("Graduate Engineer - India",  # Rotork REF3297K
     "<p>Keeping industries running for over 60 years. Our highly tailored two-year programme is designed to challenge.</p>"
     "<li>Have, or be expecting to achieve, a bachelor’s degree in Software Engineering, or a related subject.</li>", "yes", "Graduate"),
    ("AI Engineering and Research Intern",  # Domyn
     "<li>Strong background in computer science, AI, or machine learning</li><li>Strong Python programming skills</li>", "yes", "Internship"),
    ("Analyst II - SIEM/SecOps", "3–5 years of hands-on SOC experience", "no", "entry level"),  # Zeta
    ("Software Engineer, Backend (5-7 years)", "Experience: 5-7 years", "no", "5+ years"),  # PhonePe
    ("SOC Analyst",  # Zeta body, neutral title
     "<li><strong>3–5 years</strong>&nbsp;of hands-on SOC experience, with at least 1–2 years in an&nbsp;<strong>L2 analyst</strong>&nbsp;capacity</li>", "no", "3+ years"),
    ("Planning and Analytics Manager", "", "no", "Senior"),
    ("Account Director - Agentic AI Enterprise Sales", "8–15 years of experience in Enterprise SaaS", "no", "Senior"),
    # Degree alternatives (Qualcomm / Microsoft style): a Master's holder qualifies without years
    ("Engineer - Software",
     "Minimum Qualifications:\n• Bachelor's degree in Engineering and 2+ years of Software Engineering experience OR Master's degree in Engineering OR PhD in Engineering.", "yes", "0 years"),
    ("Engineer - Software",
     "Minimum Qualifications:\nBachelor's degree and 4+ years of work experience OR Master's degree and 3+ years of work experience OR PhD and 2+ years of work experience.", "no", "3+ years"),
    # Years that are not a requirement
    ("Software Engineer", "PayPal has been revolutionizing commerce globally for more than 25 years. You write code." , "maybe", "No experience rule"),
    ("Software Engineer", "Must be at least 18 years of age. Within the first two years you will own a service.", "maybe", "No experience rule"),
    ("Data Engineer", "Preferred qualifications\n3+ years of experience with Spark\nMinimum qualifications\nBachelor's degree", "maybe", "No experience rule"),
    ("Data Engineer", "Preferred qualifications\nSpark\nMinimum qualifications\n3+ years of experience with Spark", "no", "3+ years"),
    # Batches
    ("Software Engineer", "Open to 2026 and 2027 graduates. Freshers welcome.", "yes", "2027"),
    ("Graduate Trainee", "Eligible batch: 2024, 2025, 2026 batch only.", "no", "graduation year"),
    ("Software Engineer, New Grad", "You have or will have a degree, graduating by summer 2027.", "yes", "2027"),
    ("Software Engineer, University Graduate", "Graduating between December 2026 and August 2028.", "yes", "2027"),
    ("Research Intern, PhD", "Currently pursuing a PhD in machine learning.", "no", "PhD"),
    ("Research Scientist Intern", "Must be currently enrolled in a PhD program in computer science.", "no", "PhD"),
    ("Machine Learning Intern", "Currently pursuing a Bachelor's, Master's or PhD in computer science.", "yes", "Internship"),
    ("Software Engineer", "Experience required: 2-4 years. Freshers need not apply.", "no", ""),
    ("Software Engineer I", "You will write code with the team.", "maybe", "Entry-level title"),
    ("Associate Software Engineer", "Minimum 1 to 3 years of relevant experience.", "maybe", "1 year"),
    ("Associate Software Engineer", "0-2 years of experience in software development.", "yes", "0 years"),
    ("Services - Full Time Analyst, India, 2027", "You are graduating in 2027 with a bachelor's or master's degree.", "yes", "2027"),
]


@pytest.mark.parametrize("title,desc,verdict,word", CASES, ids=[f"{i}:{c[0][:38]}" for i, c in enumerate(CASES)])
def test_verdict(title, desc, verdict, word):
    r = assess(title, desc + PAD.replace("\n", "<br>") if "<" in desc else desc + PAD)
    assert r["verdict"] == verdict, r
    assert word.lower() in r["reason"].lower(), r


def test_unread_description_is_never_confirmed():
    assert assess("Software Engineering Intern", None)["verdict"] == "maybe"


def test_location():
    assert in_india("Bengaluru, KA, India")
    assert in_india("Hyderabad")
    assert in_india("Remote - India")
    assert not in_india("Indianapolis, IN")
    assert not in_india("Hyderabad, Sindh, Pakistan")
    assert not in_india("Delhi, NY", "US")
    assert not in_india("Remote")
    assert in_india("Chennai", "IN")


def test_pay():
    assert stated_pay("Stipend: 40,000 INR/month") == {"min": 40000, "max": 40000, "per": "month"}
    assert stated_pay("Stipend: ₹85,000 – ₹1,25,000/month") == {"min": 85000, "max": 125000, "per": "month"}
    assert stated_pay("CTC ₹18 LPA") == {"min": 1800000, "max": 1800000, "per": "year"}
    assert stated_pay("Salary: 8 to 12 LPA") == {"min": 800000, "max": 1200000, "per": "year"}
    # loan sizes are not pay (CRED posting)
    assert stated_pay("with loan offerings ranging from ₹50,000 to ₹5 Lakh, we're enabling instant personal loans") is None


def test_dates():
    assert stated_deadline("Application deadline: 24 December 2026") == "2026-12-24"
    assert stated_deadline("Apply by Dec 19, 2026.") == "2026-12-19"
    assert stated_deadline("Last date to apply 05/06/2027") is None  # ambiguous, so not guessed
    assert iso_day(1796910160012).startswith("2026-12-")
    assert iso_day("2026-10-28T05:19:59-04:00") == "2026-10-28T09:19:59Z"
    assert iso_day("December 14, 2026") == "2026-12-14"


def test_field():
    assert job_field("GenAI & Machine Learning Intern") == "ai"
    assert job_field("Quantitative Researcher, Intern") == "quant"
    assert job_field("ASIC Design Intern") == "hardware"
    assert job_field("Customer Care Professional") == "other"
    assert job_field("SDE Intern") == "software"
    assert job_field("Analyst-Data Science") == "ai"


def test_html():
    assert to_text("&lt;p&gt;Hi&amp;nbsp;there&lt;/p&gt;&lt;li&gt;2\u20134 years&lt;/li&gt;") == "Hi there\n2-4 years"


def test_field_fixes():
    assert job_field("SDE I Intern, Amazon University Talent Acquisition") == "software"
    assert job_field("C++ Intern") == "software"
    assert job_field("React Native Intern") == "software"
    assert job_field("Research & Promotions Intern") == "other"
    assert assess("Software Intern - Unpaid", None)["verdict"] == "no"


def test_closing_day_is_the_last_day_in_india():
    from collector.eligibility import closing_day
    assert closing_day("2026-12-17T18:30:00+00:00") == "2026-12-17"  # American Express 26014244
    assert closing_day("2026-12-17T12:00:00+00:00") == "2026-12-17"
    assert closing_day("2026-12-25T05:00:00+00:00") == "2026-12-24"  # 10:30 am in India, American Express 26017962
    assert closing_day("2026-12-19") == "2026-12-19"


def test_accounting_role():  # American Express 26014244
    r = assess("Financial Analyst", "• 1-3 years of experience in Legal Entity Controllership, accounting\n• Professional Accounting degree CA/CPA" + PAD)
    assert r["field"] == "other" and r["verdict"] != "yes"


# Mistakes found in the first live run, 17 Dec 2026
@pytest.mark.parametrize("title,desc,verdict,field", [
    ("Artemis - AI Data Rater Specialist", "An excellent starting point for entry-level candidates.", "yes", "other"),
    ("KYC Operations Analyst 1", "This is an entry-level position.", "yes", "other"),
    ("Pitch Bearing Design Engineer", "Minimum 0 to 2 years of relevant engineering experience", "yes", "other"),
    ("Associate Technical Support Engineer (French/German)", "Our interns and new graduates work on real projects that affect how our business runs.", "maybe", "software"),
    ("Cyber Risk Analyst I", "Entry-level understanding of Vulnerability Management practices.", "maybe", "software"),
    ("Operations Engineer", "Minimum educational qualification: University graduate with a bachelor's degree.", "maybe", "software"),
    ("Corporate Banking, Full Time Analyst, 2027", "You are currently pursuing an MBA from a premier institute.", "no", "data"),
    ("Wealth Management Analyst : CA Fresher", "", "no", "other"),
    ("Systems Engr II", "", "no", "software"),
    ("Mainframe Developer", "You should have strong hands-on experience with COBOL.", "unlikely", "software"),
    ("Analyst-Data Analytics", "0-4 years of relevant experience in analytical domain.", "yes", "data"),
])
def test_first_live_run(title, desc, verdict, field):
    r = assess(title, desc + PAD if desc else None)
    assert (r["verdict"], r["field"]) == (verdict, field), r


@pytest.mark.parametrize("title,desc,verdict", [
    ("Analyst-Data Science", "Right from targeting the right customer to managing their experience with Amex, every decision is advised by analytics.", "maybe"),
    ("Data Analyst", "Accelerate your career - Gain hands-on experience, mentorship, and world-class learning.", "maybe"),
    ("Data Analyst", "We are seeking an experienced Data Analyst with strong technical expertise.", "unlikely"),
    ("Software Engineer", "Proven experience in designing and executing system-level performance testing.", "unlikely"),
    ("Banking - Corporate Banking, Full Time Analyst, 2027", "* Obtained an MBA from a top academic institution in any discipline", "no"),
])
def test_second_live_run(title, desc, verdict):
    assert assess(title, desc + PAD)["verdict"] == verdict, assess(title, desc + PAD)


def test_workday_end_date_is_exclusive():  # Philips 590723 said "1 hour left to apply" at 11 pm on 17 December
    from collector.eligibility import day_before
    assert day_before("2026-12-18") == "2026-12-17"
    assert day_before(None) is None
