#!/usr/bin/env python3
"""
MBOX Redaction Tool for School Districts  (version 2.0)
========================================================

Removes private information from .mbox email archives (for example a Google
Takeout / Vault export or a Thunderbird mailbox) so the mail can be reviewed
and released for public records requests.

Everything runs on your own computer using only the Python standard library.
Nothing is uploaded anywhere and nothing extra has to be installed.

QUICK START
    python3 redact_mbox.py                    guided mode (recommended)
    python3 redact_mbox.py /path/to/folder    every .mbox file in a folder and its subfolders
    python3 redact_mbox.py inbox.mbox         one file
    python3 redact_mbox.py --setup            change the district settings

The first run asks for your district's details and saves them to
district_config.json next to this script. Every later run shows those saved
settings and asks you to confirm them before anything is processed.

IMPORTANT
    This tool ASSISTS with redaction. It does not decide what the law
    requires you to withhold or release, and it does not redact inside
    attachments such as PDFs, Word files or images. A person must review the
    output, starting with review_report.txt, before anything is released.

See README.md for the full guide.
"""

import argparse
import bisect
import csv
import datetime as dt
import functools
import json
import mailbox
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from email import charset as email_charset
from email.header import Header, decode_header, make_header
from email.utils import getaddresses

VERSION = "2.0"
TOOL_TITLE = "MBOX REDACTION TOOL"
CONFIG_FILENAME = "district_config.json"

PH_NAME = "[NAME REDACTED]"
PH_EMAIL = "[EMAIL REDACTED]"
PH_ID = "[ID REDACTED]"
PH_DOB = "[DOB REDACTED]"
PH_PHONE = "[PHONE REDACTED]"
FILENAME_PH = "REDACTED"
FROM_LINE_PH = "redacted@redacted.invalid"
PLACEHOLDER_RE = re.compile(r"\[(?:NAME|EMAIL|ID|DOB|PHONE) REDACTED\]")

DEFAULT_CONFIG = {
    "config_version": 1,
    "district_name": "",
    "domains": [],
    "student_domains": [],
    "student_email_template": "",
    "people_files": [],
    "name_scope": "all",
    "keep_words": [],
    "redact_outside_emails": False,
    "redact_ids": True,
    "short_id_min_length": 6,
    "redact_dob": True,
    "date_order": "MDY",
    "redact_phones": False,
    "phone_keep": [],
    "flag_addresses": True,
}

try:  # make box-drawing characters safe on older Windows consoles
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

INTERACTIVE = sys.stdin.isatty()


# ════════════════════════════════════════════════════════════════════════════
#  Word lists
# ════════════════════════════════════════════════════════════════════════════

# Names that are also ordinary English words. Standing alone, these are only
# redacted after a greeting or title ("Hi Will,", "Mr. Brown") or when they sit
# alone on a line followed by a comma. Written as full names ("Will Brown")
# they are always redacted.
COMMON_WORDS = set("""
will may june april august march summer autumn winter spring dawn sky rain
river brook forest hunter chase mark grant hope faith joy grace rose lily daisy
iris ivy holly hazel violet heather jasmine olive pearl ruby amber crystal jade
coral ginger honey sugar candy cherry apple berry clay rock stone cliff dale glen
heath moss reed sage fern willow aspen birch ash oak pine cedar rowan laurel art
bill bob rob pat sue jack frank earl guy max page ray sunny sandy rusty misty
angel bishop deacon king prince princess duke major royal noble sterling star
storm wren robin raven jay finch drake fox wolf bear lion buck colt hart dove
swan crane hawk eagle brown white black green gray grey young long short little
small strong rich good best hill wood woods field fields banks rivers waters
mills park lane street ford bridge wall walls castle church hall house case
price cook baker carpenter mason fisher shepherd porter cash gold silver love
trust honor justice liberty harmony melody journey story legend saint christian
english french west north south east holland georgia virginia carolina dakota
montana austin dallas houston jordan lincoln washington madison don dot kit nick
rod mike chip chuck hank lance ward gene gale bay heath less hale lord law bond
bush wade pierce noel easter monday tuesday wednesday thursday friday saturday
sunday precious destiny essence genesis heaven trinity miracle serenity infinity
nova echo blue shadow hall bell ball hand hood day night sharp keen hardy fair
bright free frost snow hale bliss lucky happy merry rich more moore? major
miles bass pike trout salmon rice bean beans pepper basil clove mint rosemary
cotton linen silk wolf west gay hart fort post marsh lake shore beach bay sea
ocean wave tide may june autumn haven harbor harbour port ridge crest summit
""".replace("?", "").split())

# Words that make a following common-word name count as a name.
TRIGGER_WORDS = set("""
hi hello hey dear thanks congrats congratulations morning afternoon evening
welcome bye cheers mr mrs ms miss mx dr coach prof professor sr sra srta
""".split())
HONORIFICS = set("mr mrs ms miss mx dr coach prof professor sr sra srta".split())

# Words that are never treated as a missed name in the review report.
FLAG_STOP_WORDS = set("""
all everyone everybody team folks families family parents parent staff teachers
teacher students student class guys there again so sir madam colleagues friends
board committee the mr mrs ms miss dr coach principal superintendent both you
yall y'all ladies gentlemen neighbors community members member admin administrators
counselor counselors nurse office again back thank thanks hello hi hey dear
team all good great happy welcome sorry please yes no ok okay just
january february march april may june july august september october november
december monday tuesday wednesday thursday friday saturday sunday i we
id ids number email phone account dob pin name names info information
""".split())

# Words in a display name that show it is a group or system, not a person.
GROUP_WORDS = set("""
team office staff district school schools department dept admin administration
support classroom calendar noreply no-reply reply notifications notification
parents students teachers all board committee library nurse attendance
counseling front desk help it tech technology google microsoft zoom foundation
pta pto association club class grade union services service center program hr
payroll business transportation food nutrition info news newsletter alerts alert
system mailer daemon postmaster the and of for group list kindergarten elementary
middle high academy drive docs sheets forms meet teams outlook account accounts
security bot robot
""".split())

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
MONTH_RE = (r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
            r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|"
            r"Nov(?:ember)?|Dec(?:ember)?)")


# ════════════════════════════════════════════════════════════════════════════
#  Small helpers
# ════════════════════════════════════════════════════════════════════════════

@functools.lru_cache(maxsize=262144)
def nkey(s):
    """Comparison key for names: accents removed, case-folded."""
    if s.isascii():
        return s.lower()
    s = unicodedata.normalize("NFKD", (s or "").replace("’", "'"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.casefold()


def fmt(n):
    return f"{n:,}"


def has_surrogates(s):
    return any("\udc80" <= c <= "\udcff" for c in s)


def make_spans(pairs):
    pairs = sorted(pairs)
    return ([a for a, _ in pairs], [b for _, b in pairs])


def in_spans(spans, pos):
    if not spans or not spans[0]:
        return False
    starts, ends = spans
    i = bisect.bisect_right(starts, pos) - 1
    return i >= 0 and pos < ends[i]


TAG_RE = re.compile(r"<!--.*?-->|<(script|style)\b.*?</\1\s*>|<[^>]+>", re.S | re.I)


def tag_spans(text):
    return make_spans([m.span() for m in TAG_RE.finditer(text)])


def visible_before(text, pos, n=40):
    """The last n visible characters before pos (HTML tags removed)."""
    seg = text[max(0, pos - 400):pos]
    seg = TAG_RE.sub(" ", seg)
    seg = re.sub(r"&nbsp;|&#160;|&#xa0;", " ", seg, flags=re.I)
    return seg[-n:]


def visible_after(text, pos, n=20):
    seg = text[pos:pos + 300]
    seg = TAG_RE.sub(" ", seg)
    return seg[:n]


def decode_hdr(value):
    if isinstance(value, Header):
        return str(value)
    value = str(value)
    if "=?" in value:
        try:
            return str(make_header(decode_header(value)))
        except Exception:
            return value
    return value


def html_to_text(s):
    s = TAG_RE.sub(" ", s)
    return re.sub(r"&nbsp;|&#160;", " ", s, flags=re.I)


# ════════════════════════════════════════════════════════════════════════════
#  Dates
# ════════════════════════════════════════════════════════════════════════════

def two_digit_year(yy):
    pivot = dt.date.today().year % 100
    return 2000 + yy if yy <= pivot else 1900 + yy


def safe_date(y, m, d):
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def parse_date_value(s, order="MDY"):
    """Parse a birth date from a CSV cell. Returns (date or None, note)."""
    s = (s or "").strip()
    if not s:
        return None, None
    if re.fullmatch(r"\d{5}(?:\.0+)?", s):  # Excel serial number
        n = int(float(s))
        if 1 < n < 80000:
            return dt.date(1899, 12, 30) + dt.timedelta(days=n), "excel_serial"
    s2 = re.sub(r"[T ]\d{1,2}:\d{2}(:\d{2})?.*$", "", s)  # drop a time part
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        return safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3))), None
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})", s2)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y = two_digit_year(y)
        if order == "DMY":
            return safe_date(y, b, a), None
        return safe_date(y, a, b), None
    m = re.fullmatch(MONTH_RE + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", s2, re.I)
    if m:
        return safe_date(int(m.group(3)), MONTHS[m.group(1)[:3].lower()], int(m.group(2))), None
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[\s\-]+" + MONTH_RE + r"\.?,?[\s\-]+(\d{4})", s2, re.I)
    if m:
        return safe_date(int(m.group(3)), MONTHS[m.group(2)[:3].lower()], int(m.group(1))), None
    return None, "unreadable"


def detect_date_order(values):
    """Look at numeric dates like 12/08/2019 and guess MDY vs DMY."""
    mdy = dmy = 0
    for v in values:
        m = re.match(r"\s*(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}", v or "")
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12:
            dmy += 1
        elif b > 12:
            mdy += 1
    if dmy and not mdy:
        return "DMY"
    if mdy and not dmy:
        return "MDY"
    return None


NUM_DATE_RE = re.compile(r"(?<![\d/.\-])(\d{1,4})([/.\-])(\d{1,2})\2(\d{2,4})(?![\d/\-]|\.\d)")
SHORT_NUM_DATE_RE = re.compile(r"(?<![\d/.\-])(\d{1,2})/(\d{1,2})(?![\d/]|\.\d)")
WORD_DATE_MDY_RE = re.compile(r"\b" + MONTH_RE + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4})\b)?", re.I)
WORD_DATE_DMY_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + MONTH_RE + r"\b\.?(?:,?\s+(\d{4})\b)?", re.I)
SENTENCE_BREAK_RE = re.compile(r"(?<!\b[A-Za-z])[.!?;]\s+|\n|\[[A-Z ]+REDACTED\]")
DOB_CONTEXT_RE = re.compile(r"(?i)\b(?:dob|d\.o\.b|birth\s*date|date\s+of\s+birth|birthdate|birthday|bday|b-day|born|birth)\b")


def find_dates(text, order):
    """Yield (start, end, date-or-None, has_year)."""
    found = []
    for m in NUM_DATE_RE.finditer(text):
        a, b, c = m.group(1), int(m.group(3)), m.group(4)
        if len(a) == 4:
            d = safe_date(int(a), b, int(c)) if len(c) <= 2 else None
        else:
            y = int(c)
            if len(c) == 3:
                continue
            if y < 100:
                y = two_digit_year(y)
            d = safe_date(y, b, int(a)) if order == "DMY" else safe_date(y, int(a), b)
        if d:
            found.append((m.start(), m.end(), d, True))
    for m in SHORT_NUM_DATE_RE.finditer(text):
        a, b = int(m.group(1)), int(m.group(2))
        mon, day = (b, a) if order == "DMY" else (a, b)
        if 1 <= mon <= 12 and 1 <= day <= 31:
            found.append((m.start(), m.end(), (mon, day), False))
    for m in WORD_DATE_MDY_RE.finditer(text):
        mon = MONTHS[m.group(1)[:3].lower()]
        day = int(m.group(2))
        if m.group(3):
            d = safe_date(int(m.group(3)), mon, day)
            if d:
                found.append((m.start(), m.end(), d, True))
        elif 1 <= day <= 31:
            found.append((m.start(), m.end(), (mon, day), False))
    for m in WORD_DATE_DMY_RE.finditer(text):
        mon = MONTHS[m.group(2)[:3].lower()]
        day = int(m.group(1))
        if m.group(3):
            d = safe_date(int(m.group(3)), mon, day)
            if d:
                found.append((m.start(), m.end(), d, True))
        elif 1 <= day <= 31:
            found.append((m.start(), m.end(), (mon, day), False))
    found.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    result, last_end = [], -1
    for f in found:
        if f[0] >= last_end:
            result.append(f)
            last_end = f[1]
    return result


# ════════════════════════════════════════════════════════════════════════════
#  Student email format
# ════════════════════════════════════════════════════════════════════════════

TEMPLATE_TOKENS = {
    "first": r"(?P<first>[a-z][a-z'\-]*?)",
    "last": r"(?P<last>[a-z][a-z'\-]*?)",
    "f1": r"(?P<f1>[a-z])",
    "f2": r"(?P<f2>[a-z]{2})",
    "f3": r"(?P<f3>[a-z]{3})",
    "l1": r"(?P<l1>[a-z])",
    "m1": r"(?P<m1>[a-z])?",
    "digits": r"(?P<digits>\d+)",
}

TEMPLATE_PRESETS = [
    ("{f2}{last}{digits}", "First 2 letters of first name + last name + digits", "jadoe23"),
    ("{f1}{last}{digits}", "First initial + last name + digits", "jdoe23"),
    ("{first}.{last}{digits}", "first.last + digits", "jane.doe23"),
    ("{first}.{last}", "first.last", "jane.doe"),
    ("{last}{f1}{digits}", "Last name + first initial + digits", "doej23"),
    ("{first}{l1}{digits}", "First name + last initial + digits", "janed23"),
    ("{digits}", "Student ID number only", "123456"),
]


def compile_template(template):
    """Return (regex or None, can_split_names, error)."""
    if not template:
        return None, False, None
    out, pos, seen = "^", 0, set()
    for m in re.finditer(r"\{(\w+)\}", template):
        out += re.escape(template[pos:m.start()].lower())
        name = m.group(1).lower()
        if name not in TEMPLATE_TOKENS:
            return None, False, f"unknown part {{{name}}}"
        if name in seen:
            return None, False, f"{{{name}}} is used twice"
        seen.add(name)
        out += TEMPLATE_TOKENS[name]
        pos = m.end()
    out += re.escape(template[pos:].lower()) + "$"
    if not seen:
        return None, False, "the format has no {parts} in it"
    can_split = ("first" in seen or "last" in seen) and not re.search(
        r"\{first\}\{last\}|\{last\}\{first\}", template.lower())
    return re.compile(out), can_split, None


def derive_names(local, rx, can_split):
    if not rx or not can_split:
        return None, None
    m = rx.match(local.lower())
    if not m:
        return None, None
    g = m.groupdict()
    first = g.get("first")
    last = g.get("last")
    return (first.title() if first else None), (last.title() if last else None)


# ════════════════════════════════════════════════════════════════════════════
#  People lists (CSV)
# ════════════════════════════════════════════════════════════════════════════

FIELD_ORDER = ["first", "last", "full", "preferred", "email",
               "school_id", "district_id", "state_id", "dob", "role", "org_unit"]
ID_FIELDS = ["school_id", "district_id", "state_id"]
FIELD_LABELS = {
    "first": "First name", "last": "Last name",
    "full": "Full name (only if no first/last columns)",
    "preferred": "Preferred name / nickname", "email": "Email address",
    "school_id": "School ID", "district_id": "District ID", "state_id": "State ID",
    "dob": "Birth date", "role": "Role / user type", "org_unit": "Org unit path",
}
FIELD_ALIASES = {
    "first": ["firstname", "givenname", "first", "legalfirstname", "studentfirstname",
              "stufirstname", "fname"],
    "last": ["lastname", "familyname", "surname", "last", "legallastname",
             "studentlastname", "stulastname", "lname"],
    "full": ["fullname", "name", "studentname", "displayname", "lastfirst"],
    "preferred": ["preferredname", "preferredfirstname", "nickname", "goesby", "knownas"],
    "email": ["emailaddress", "email", "primaryemail", "workemail", "studentemail",
              "schoolemail", "mail"],
    "school_id": ["schoolid", "studentnumber", "studentid", "localid", "localstudentid",
                  "studentno", "schoolstudentid", "stunumber"],
    "district_id": ["districtid", "districtstudentid", "districtnumber",
                    "districtstudentnumber", "leaid"],
    "state_id": ["stateid", "ssid", "statestudentid", "statestudentnumber", "stateidnumber",
                 "sasid", "suid", "statestudentidentifier", "stateuniqueid", "stn", "nsid"],
    "dob": ["birthdate", "dateofbirth", "dob", "birthday", "studentbirthdate", "studentdob"],
    "role": ["role", "usertype", "accounttype", "persontype", "type"],
    "org_unit": ["orgunitpath", "orgunit", "ou", "organizationalunit"],
}


def norm_header(h):
    h = re.sub(r"\[[^\]]*\]", "", h or "")
    return re.sub(r"[^a-z0-9]", "", h.lower())


def detect_columns(headers):
    mapping, used = {}, set()
    for field in FIELD_ORDER:
        mapping[field] = None
        for alias in FIELD_ALIASES[field]:
            for h in headers:
                if h not in used and norm_header(h) == alias:
                    mapping[field] = h
                    used.add(h)
                    break
            if mapping[field]:
                break
    return mapping


def read_csv(path):
    """Return (headers, rows as dicts)."""
    raw = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with open(path, newline="", encoding=enc) as f:
                raw = f.read()
            break
        except UnicodeDecodeError:
            continue
    if raw is None:
        raise ValueError("could not read the file's text encoding")
    try:
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(raw.splitlines(), dialect=dialect)
    headers = [h for h in (reader.fieldnames or []) if h is not None]
    return headers, list(reader)


def id_key(value):
    if value.isdigit():
        return value.lstrip("0") or "0"
    v = re.sub(r"\s+", "", (value or "")).upper()
    if re.fullmatch(r"\d+\.0+", v):
        v = v.split(".")[0]
    if v.isdigit():
        v = v.lstrip("0") or "0"
    return v


class Person:
    __slots__ = ("first", "last", "preferred", "email", "ids", "dob", "is_student", "source")

    def __init__(self):
        self.first = self.last = self.preferred = self.email = ""
        self.ids = []
        self.dob = None
        self.is_student = False
        self.source = ""


class PeopleData:
    def __init__(self):
        self.people = []
        self.file_info = []   # one dict per CSV
        self.warnings = []


def load_people(config, student_rx=None):
    data = PeopleData()
    student_domains = [d.lower() for d in config.get("student_domains", [])]
    order = config.get("date_order", "MDY")
    by_email, by_name = {}, {}

    for entry in config.get("people_files", []):
        path = entry.get("path", "")
        info = {"path": path, "ok": False, "rows": 0, "people": 0, "students": 0,
                "ids": Counter(), "dob": 0, "columns": {}, "problems": []}
        data.file_info.append(info)
        if not os.path.exists(path):
            info["problems"].append("FILE NOT FOUND")
            continue
        try:
            headers, rows = read_csv(path)
        except Exception as e:
            info["problems"].append(f"could not read: {e}")
            continue
        saved = entry.get("columns") or {}
        if saved and all((v is None or v in headers) for v in saved.values()):
            cols = {f: saved.get(f) for f in FIELD_ORDER}
        else:
            cols = detect_columns(headers)
        info["columns"] = cols
        if not ((cols["first"] and cols["last"]) or cols["full"]):
            info["problems"].append("no first/last name columns found - run setup to pick them")
            continue
        info["ok"] = True
        sci = serial = bad_dob = 0
        for row in rows:
            info["rows"] += 1
            get = lambda f: (row.get(cols[f]) or "").strip() if cols.get(f) else ""
            p = Person()
            p.source = os.path.basename(path)
            p.first, p.last = get("first"), get("last")
            if not (p.first or p.last) and get("full"):
                full = get("full")
                if "," in full:
                    p.last, p.first = [x.strip() for x in full.split(",", 1)]
                else:
                    bits = full.split()
                    if len(bits) >= 2:
                        p.first, p.last = " ".join(bits[:-1]), bits[-1]
            p.preferred = get("preferred")
            p.email = get("email").lower()
            for f in ID_FIELDS:
                v = get(f)
                if not v:
                    continue
                if re.search(r"\d[.,]?\d*E\+\d+", v, re.I):
                    sci += 1
                    continue
                p.ids.append((f, v))
                info["ids"][f] += 1
            if get("dob"):
                d, note = parse_date_value(get("dob"), order)
                if d:
                    p.dob = d
                    info["dob"] += 1
                    if note == "excel_serial":
                        serial += 1
                else:
                    bad_dob += 1
            role = get("role").lower()
            ou = get("org_unit").lower()
            if entry.get("all_students"):
                p.is_student = True
            elif "student" in role or "student" in ou:
                p.is_student = True
            elif role and any(w in role for w in ("staff", "teacher", "admin", "employee")):
                p.is_student = False
            elif p.email and "@" in p.email:
                local, dom = p.email.rsplit("@", 1)
                if student_domains and any(dom == d or dom.endswith("." + d) for d in student_domains):
                    p.is_student = True
                elif not student_domains and student_rx and student_rx.match(local):
                    p.is_student = True
            if p.ids or p.dob:
                p.is_student = True
            if not (p.first or p.last or p.email or p.ids):
                continue
            # merge with someone already loaded (same email, or same name)
            key_n = (nkey(p.first), nkey(p.last))
            existing = by_email.get(p.email) if p.email else None
            if existing is None and key_n != ("", "") and not p.email:
                existing = by_name.get(key_n)
            if existing is not None:
                for f, v in p.ids:
                    if (f, v) not in existing.ids:
                        existing.ids.append((f, v))
                existing.dob = existing.dob or p.dob
                existing.preferred = existing.preferred or p.preferred
                existing.is_student = existing.is_student or p.is_student
                continue
            data.people.append(p)
            if p.email:
                by_email[p.email] = p
            if key_n != ("", ""):
                by_name.setdefault(key_n, p)
            info["people"] += 1
            info["students"] += int(p.is_student)
        if sci:
            info["problems"].append(f"{sci} ID value(s) look like 1.23E+09 (damaged by Excel) and were skipped")
        if serial:
            info["problems"].append(f"{serial} birth date(s) were Excel serial numbers and were converted")
        if bad_dob:
            info["problems"].append(f"{bad_dob} birth date(s) could not be read")
    return data


# ════════════════════════════════════════════════════════════════════════════
#  Name matching
# ════════════════════════════════════════════════════════════════════════════

WORD_RE = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")
GAP_SPACE = re.compile(r"[ \t]+")
GAP_COMMA = re.compile(r"[ \t]*,[ \t]*")
GAP_INITIAL = re.compile(r"\.?[ \t]+")


class NameIndex:
    def __init__(self, keep):
        self.singles = {}        # key -> {"first": bool, "last": bool}
        self.pairs = set()       # (first key, last key)
        self.phrases = set()     # multi-word names
        self.keep = keep
        self.phrase_re = None

    @staticmethod
    def is_common(k):
        return len(k) <= 2 or k in COMMON_WORDS

    def _clean(self, name):
        name = re.sub(r"\s+", " ", (name or "").strip(" \t'\"()[]"))
        if not name or re.search(r"[\d@]", name):
            return ""
        return name

    def add_token(self, tok, kind):
        k = nkey(tok)
        if len(k) < 2 or not WORD_RE.fullmatch(tok):
            return
        info = self.singles.setdefault(k, {"first": False, "last": False})
        info[kind] = True
        if "-" in tok:
            for part in tok.split("-"):
                if len(part) >= 3:
                    self.add_token(part, kind)

    def add_name(self, name, kind):
        name = self._clean(name)
        if not name:
            return
        words = [w for w in name.split(" ") if not re.fullmatch(r"\w\.?", w)]
        if len(words) > 1:
            self.phrases.add(" ".join(words))
            for w in words:
                if len(w) >= 3:
                    self.add_token(w, kind)
        elif words:
            self.add_token(words[0], kind)

    def add_person(self, first, last, preferred=""):
        for f in (first, preferred):
            if f:
                self.add_name(f, "first")
        if last:
            self.add_name(last, "last")
        for f in (first, preferred):
            f, l = self._clean(f), self._clean(last)
            if f and l:
                fw, lw = f.split(" "), l.split(" ")
                for a in {fw[0], fw[-1]}:
                    for b in {lw[0], lw[-1]}:
                        self.pairs.add((nkey(a), nkey(b)))

    def finalize(self):
        if self.phrases:
            pats = sorted(self.phrases, key=len, reverse=True)
            alt = "|".join(r"\s+".join(re.escape(w) for w in p.split(" ")) for p in pats)
            self.phrase_re = re.compile(r"(?<![^\W_])(?:" + alt + r")(?![^\W_])", re.I)

    def _trigger(self, toks, keys, i, text):
        if i > 0:
            gap = text[toks[i - 1][2]:toks[i][0]]
            prev = keys[i - 1]
            if prev in HONORIFICS and re.fullmatch(r"\.?[ \t]+", gap):
                return True
            if re.fullmatch(r"[ \t]*,?[ \t]*(?:\r?\n[ \t]*)?", gap):
                if prev in TRIGGER_WORDS:
                    return True
                if prev == "you" and i > 1 and keys[i - 2] == "thank":
                    return True
        s, e = toks[i][0], toks[i][2]
        line_start = text.rfind("\n", 0, s) + 1
        if text[line_start:s].strip() == "" and re.match(r"[ \t]*,[ \t]*(?:\r?\n|$)", text[e:e + 10]):
            return True
        return False

    def redact(self, text, span_fn=None, placeholder=PH_NAME):
        count = 0
        if self.phrase_re is not None:
            spans = span_fn(text) if span_fn else None

            def sub_phrase(m):
                nonlocal count
                if spans and in_spans(spans, m.start()):
                    return m.group(0)
                count += 1
                return placeholder
            text = self.phrase_re.sub(sub_phrase, text)

        spans = span_fn(text) if span_fn else None
        ph = make_spans([m.span() for m in PLACEHOLDER_RE.finditer(text)])
        toks = []
        for m in WORD_RE.finditer(text):
            s, e = m.span()
            if (spans and in_spans(spans, s)) or in_spans(ph, s):
                continue
            tok = m.group()
            base_end = e
            if len(tok) > 2 and tok[-2] in "'’" and tok[-1] in "sS":
                base_end = e - 2
            toks.append((s, base_end, e, text[s:base_end]))
        if not toks:
            return text, count
        keys = [nkey(t[3]) for t in toks]
        marks = [False] * len(toks)
        n = len(toks)
        for i in range(n):
            k = keys[i]
            if i + 1 < n:
                gap = text[toks[i][2]:toks[i + 1][0]]
                nxt = keys[i + 1]
                if GAP_SPACE.fullmatch(gap) and (k, nxt) in self.pairs:
                    marks[i] = marks[i + 1] = True
                elif GAP_COMMA.fullmatch(gap) and (nxt, k) in self.pairs:
                    marks[i] = marks[i + 1] = True
                elif (i + 2 < n and len(toks[i + 1][3]) == 1 and GAP_SPACE.fullmatch(gap)
                      and GAP_INITIAL.fullmatch(text[toks[i + 1][2]:toks[i + 2][0]])
                      and (k, keys[i + 2]) in self.pairs):
                    marks[i] = marks[i + 1] = marks[i + 2] = True
            if marks[i]:
                continue
            info = self.singles.get(k)
            if not info or k in self.keep:
                continue
            base = toks[i][3]
            if self.is_common(k):
                if base[:1].isupper() and self._trigger(toks, keys, i, text):
                    marks[i] = True
            elif info["first"]:
                marks[i] = True
            elif base[:1].isupper():
                marks[i] = True

        out, pos, i = [], 0, 0
        while i < n:
            if not marks[i]:
                i += 1
                continue
            j = i
            while (j + 1 < n and marks[j + 1] and toks[j][2] == toks[j][1]
                   and GAP_INITIAL.fullmatch(text[toks[j][2]:toks[j + 1][0]])):
                j += 1
            out.append(text[pos:toks[i][0]])
            out.append(placeholder)
            count += 1
            pos = toks[j][1]
            i = j + 1
        out.append(text[pos:])
        return "".join(out), count


# ════════════════════════════════════════════════════════════════════════════
#  The redaction engine
# ════════════════════════════════════════════════════════════════════════════

ANY_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
ID_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]*\d[A-Za-z0-9]*(?![A-Za-z0-9])")
ID_LABEL_RE = re.compile(r"(?i)(?:\bid\b|\bids\b|#|\bnumber\b|\bno\.|\bnum\b|\bsid\b|\bssid\b|\bsasid\b|\bstudent\b|\bpin\b|\blunch\b)")
PHONE_RE = re.compile(r"(?<![\w+])(?:\+?1[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\w)")
ADDRESS_RE = re.compile(
    r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][a-zA-Z]+\.?\s+){1,4}"
    r"(?:St|Street|Ave|Avenue|Rd|Road|Dr|Drive|Ln|Lane|Ct|Court|Blvd|Boulevard|Way|Pl|"
    r"Place|Ter|Terrace|Cir|Circle|Hwy|Highway|Pkwy|Parkway|Trl|Trail)\b\.?")
GREETING_FLAG_RE = re.compile(
    r"\b(?:Hi|Hello|Hey|Dear|Thanks|Thank you|Congratulations|Congrats|"
    r"Good (?:morning|afternoon|evening))[ ,]+([A-Z][a-zA-Z'\-]+)")
STUDENT_FLAG_RE = re.compile(
    r"\b(?i:student|son|daughter|child|kid|grandson|granddaughter|stepson|"
    r"stepdaughter|nephew|niece)\s+([A-Z][a-zA-Z'\-]+)")

FULL_HEADERS = set("""
from to cc bcc reply-to sender subject thread-topic delivered-to x-original-to
envelope-to return-path resent-from resent-to resent-cc resent-bcc resent-sender
disposition-notification-to x-gmail-labels x-original-from x-forwarded-to
x-forwarded-for x-sender x-receiver x-original-sender comments keywords
""".split())
ADDRESS_HEADERS = ["From", "To", "Cc", "Bcc", "Reply-To", "Sender",
                   "Resent-From", "Resent-To", "Resent-Cc", "X-Original-From"]
UNTOUCHED_HEADERS = set("message-id in-reply-to references mime-version date "
                        "dkim-signature x-gm-thrid x-gm-message-state".split())


class Context:
    def __init__(self):
        self.present = set()
        self.tokens = set()


class Redactor:
    def __init__(self, config, people_data):
        self.cfg = config
        self.people = people_data.people
        self.domains = [d.lower() for d in config.get("domains", [])]
        self.student_domains = [d.lower() for d in config.get("student_domains", [])]
        self.template = config.get("student_email_template", "")
        self.student_rx, self.can_split, _ = compile_template(self.template)
        self.scope = config.get("name_scope", "all")
        self.order = config.get("date_order", "MDY")
        self.min_id = int(config.get("short_id_min_length", 6) or 6)
        self.counts = Counter()
        self.keep = set()
        for w in config.get("keep_words", []):
            for t in WORD_RE.findall(w):
                self.keep.add(nkey(t))
        self.names = NameIndex(self.keep)
        self.name_sources = Counter()

        alt = "|".join(re.escape(d) for d in self.domains) or r"(?!x)x"
        self.district_email_re = re.compile(
            r"[A-Za-z0-9._%+'\-]+(?:@|%40|&#64;|&#x40;)(?:[A-Za-z0-9\-]+\.)*(?:" + alt +
            r")(?![A-Za-z0-9\-]|\.[A-Za-z0-9])", re.I)

        # people lookups
        self.email_to_person = {}
        self.id_map = defaultdict(set)
        self.id_literals = {}
        self.dob_map = defaultdict(set)
        self.pair_people = defaultdict(set)
        self.last_keys = {}
        self.short_ids = 0
        for idx, p in enumerate(self.people):
            if p.email:
                self.email_to_person[p.email] = idx
            for _f, v in p.ids:
                k = id_key(v)
                if not k:
                    continue
                if re.fullmatch(r"[A-Z0-9]+", k):
                    self.id_map[k].add(idx)
                    if len(k) < self.min_id:
                        self.short_ids += 1
                else:
                    self.id_literals[v.strip()] = idx
            if p.dob:
                self.dob_map[p.dob].add(idx)
            self.last_keys[idx] = {nkey(w) for w in WORD_RE.findall(p.last or "")}
            for f in (p.first, p.preferred):
                fw, lw = WORD_RE.findall(f or ""), WORD_RE.findall(p.last or "")
                if fw and lw:
                    for a in {fw[0], fw[-1]}:
                        for b in {lw[0], lw[-1]}:
                            self.pair_people[(nkey(a), nkey(b))].add(idx)
            if self.scope == "all" or p.is_student:
                self.names.add_person(p.first, p.last, p.preferred)
                self.name_sources["people lists"] += 1
        self.id_literal_re = None
        if self.id_literals:
            alt = "|".join(re.escape(v) for v in sorted(self.id_literals, key=len, reverse=True))
            self.id_literal_re = re.compile(r"(?<![A-Za-z0-9])(?:" + alt + r")(?![A-Za-z0-9])", re.I)
        self.phone_keep = {re.sub(r"\D", "", x)[-10:] for x in config.get("phone_keep", [])}
        self._harvested = set()

    # ── address helpers ──────────────────────────────────────────────────
    def is_district_domain(self, dom):
        dom = dom.lower()
        return any(dom == d or dom.endswith("." + d) for d in self.domains)

    def is_student_address(self, addr):
        addr = addr.lower()
        if "@" not in addr:
            return False
        local, dom = addr.rsplit("@", 1)
        idx = self.email_to_person.get(addr)
        if idx is not None and self.people[idx].is_student:
            return True
        if self.student_domains:
            return any(dom == d or dom.endswith("." + d) for d in self.student_domains)
        if self.student_rx and self.is_district_domain(dom):
            return bool(self.student_rx.match(local))
        return False

    # ── pass 1: learn names from the mailboxes ───────────────────────────
    def _consider(self, display, addr):
        addr = (addr or "").strip().lower()
        if "@" not in addr:
            return
        local, dom = addr.rsplit("@", 1)
        if not self.is_district_domain(dom):
            return
        key = (display or "", addr)
        if key in self._harvested:
            return
        self._harvested.add(key)
        student = self.is_student_address(addr)
        if student and self.student_rx and self.can_split:
            first, last = derive_names(local, self.student_rx, self.can_split)
            if last and len(last) >= 3:
                self.names.add_name(last, "last")
                self.name_sources["student email addresses"] += 1
            if first and len(first) >= 3:
                self.names.add_name(first, "first")
        if display and (self.scope == "all" or student):
            parsed = clean_display_name(display)
            if parsed:
                first, last = parsed
                self.names.add_person(first, last)
                self.name_sources["email headers"] += 1

    def harvest_message(self, msg):
        for part in msg.walk():
            for h in ADDRESS_HEADERS:
                vals = part.get_all(h) or []
                if not vals:
                    continue
                try:
                    for name, addr in getaddresses([decode_hdr(v) for v in vals]):
                        self._consider(name, addr)
                except Exception:
                    pass
            if not part.is_multipart() and part.get_content_maintype() == "text":
                body, _ = decode_body(part)
                for m in self.district_email_re.finditer(body):
                    self._consider("", m.group(0).replace("%40", "@").replace("&#64;", "@").replace("&#x40;", "@"))

    def finalize(self):
        self.names.finalize()

    # ── presence of specific students in one message ─────────────────────
    def detect_present(self, text):
        ctx = Context()
        keys = [nkey(t) for t in WORD_RE.findall(text)]
        ctx.tokens = set(keys)
        if self.pair_people:
            for i in range(len(keys) - 1):
                for pair in ((keys[i], keys[i + 1]), (keys[i + 1], keys[i])):
                    if pair in self.pair_people:
                        ctx.present |= self.pair_people[pair]
        if self.email_to_person:
            for e in ANY_EMAIL_RE.findall(text):
                idx = self.email_to_person.get(e.lower())
                if idx is not None:
                    ctx.present.add(idx)
        if self.id_map:
            for t in ID_TOKEN_RE.findall(text):
                k = id_key(t)
                if k in self.id_map and len(k) >= self.min_id:
                    ctx.present |= self.id_map[k]
        return ctx

    # ── individual redaction steps ───────────────────────────────────────
    def redact_emails(self, text):
        text, n = self.district_email_re.subn(PH_EMAIL, text)
        self.counts["email"] += n
        if self.cfg.get("redact_outside_emails"):
            text, n = ANY_EMAIL_RE.subn(PH_EMAIL, text)
            self.counts["email"] += n
        return text

    def redact_ids(self, text, span_fn=None, placeholder=PH_ID):
        if not (self.cfg.get("redact_ids", True) and (self.id_map or self.id_literal_re)):
            return text
        if self.id_literal_re:
            text, n = self.id_literal_re.subn(placeholder, text)
            self.counts["id"] += n
        spans = span_fn(text) if span_fn else None

        def sub(m):
            if spans and in_spans(spans, m.start()):
                return m.group(0)
            k = id_key(m.group(0))
            if k not in self.id_map:
                return m.group(0)
            if len(k) < self.min_id and not ID_LABEL_RE.search(visible_before(text, m.start(), 30)):
                return m.group(0)
            self.counts["id"] += 1
            return placeholder
        return ID_TOKEN_RE.sub(sub, text)

    def redact_dates(self, text, ctx, flags, span_fn=None):
        if not self.cfg.get("redact_dob", True):
            return text
        spans = span_fn(text) if span_fn else None
        out, pos = [], 0
        for s, e, d, has_year in find_dates(text, self.order):
            if spans and in_spans(spans, s):
                continue
            before = SENTENCE_BREAK_RE.split(visible_before(text, s, 40))[-1]
            after = SENTENCE_BREAK_RE.split(visible_after(text, e, 20))[0]
            labeled = bool(DOB_CONTEXT_RE.search(before) or DOB_CONTEXT_RE.search(after))
            redact = False
            if labeled:
                redact = True
            elif has_year and d in self.dob_map:
                owners = self.dob_map[d]
                if owners & ctx.present:
                    redact = True
                elif any(self.last_keys.get(i, set()) & ctx.tokens for i in owners):
                    flags.append(("possible_birth_date",
                                  f"{text[s:e]} matches a student's birth date and that student's last name appears"))
            if redact:
                out.append(text[pos:s])
                out.append(PH_DOB)
                pos = e
                self.counts["dob"] += 1
        out.append(text[pos:])
        return "".join(out)

    def redact_phones(self, text, span_fn=None):
        if not self.cfg.get("redact_phones"):
            return text
        spans = span_fn(text) if span_fn else None

        def sub(m):
            if spans and in_spans(spans, m.start()):
                return m.group(0)
            if re.sub(r"\D", "", m.group(0))[-10:] in self.phone_keep:
                return m.group(0)
            self.counts["phone"] += 1
            return PH_PHONE
        return PHONE_RE.sub(sub, text)

    def redact_names(self, text, span_fn=None, placeholder=PH_NAME):
        text, n = self.names.redact(text, span_fn, placeholder)
        self.counts["name"] += n
        return text

    # ── combined pipeline ────────────────────────────────────────────────
    def pipeline(self, text, ctx, flags, html=False):
        span_fn = tag_spans if html else None
        text = self.redact_emails(text)
        text = self.redact_ids(text, span_fn)
        text = self.redact_dates(text, ctx, flags, span_fn)
        text = self.redact_phones(text, span_fn)
        text = self.redact_names(text, span_fn)
        if html:
            def attr(m):
                return m.group(1) + self.redact_names(m.group(2)) + m.group(3)
            text = re.sub(r'(\b(?:alt|title)\s*=\s*")([^"]*)(")', attr, text, flags=re.I)
        return text

    def redact_filename(self, name):
        new = self.redact_ids(name, placeholder=FILENAME_PH)
        new = self.redact_names(new, placeholder=FILENAME_PH)
        return new

    # ── headers ──────────────────────────────────────────────────────────
    def redact_headers(self, part, ctx, flags):
        items = part._headers
        new_items, changed = [], False
        for name, value in items:
            low = name.lower()
            if low in UNTOUCHED_HEADERS or low.startswith("content-"):
                new_items.append((name, value))
                continue
            if low in FULL_HEADERS:
                decoded = decode_hdr(value)
                new = self.pipeline(decoded, ctx, flags)
                if new != decoded:
                    changed = True
                    if has_surrogates(new) or all(ord(c) < 128 for c in new):
                        new_items.append(part.policy.header_store_parse(name, new))
                    else:
                        new_items.append(part.policy.header_store_parse(
                            name, Header(new, "utf-8", header_name=name)))
                else:
                    new_items.append((name, value))
            else:
                raw = str(value)
                new = self.redact_emails(raw)
                if new != raw:
                    changed = True
                    new_items.append(part.policy.header_store_parse(name, new))
                else:
                    new_items.append((name, value))
        if changed:
            part._headers = new_items

    def redact_attachment_name(self, part):
        fn = part.get_filename()
        if not fn:
            return None
        new = self.redact_filename(fn)
        if new != fn:
            value = new if all(ord(c) < 128 for c in new) else ("utf-8", "", new)
            if part.get_param("filename", header="content-disposition") is not None:
                part.set_param("filename", value, header="Content-Disposition")
            if part.get_param("name") is not None:
                part.set_param("name", value)
        return new

    # ── one message ──────────────────────────────────────────────────────
    def process_message(self, msg):
        flags = []
        parts = list(msg.walk())
        bodies, texts = {}, []
        for i, part in enumerate(parts):
            if not part.is_multipart() and part.get_content_maintype() == "text":
                bodies[i] = decode_body(part)
                texts.append(bodies[i][0])
            for h in ("Subject", "From", "To", "Cc", "Bcc", "Reply-To", "Sender"):
                for v in part.get_all(h) or []:
                    texts.append(decode_hdr(v))
        ctx = self.detect_present("\n".join(texts))

        if isinstance(msg, mailbox.mboxMessage):
            frm = msg.get_from() or ""
            new = self.district_email_re.sub(FROM_LINE_PH, frm)
            if self.cfg.get("redact_outside_emails"):
                new = ANY_EMAIL_RE.sub(FROM_LINE_PH, new)
            if new != frm:
                msg.set_from(new)

        unscanned = []
        for i, part in enumerate(parts):
            self.redact_headers(part, ctx, flags)
            if part.is_multipart():
                continue
            if i in bodies:
                text, cs = bodies[i]
                is_html = part.get_content_subtype() == "html"
                new = self.pipeline(text, ctx, flags, html=is_html)
                if new != text:
                    set_body(part, new, cs)
                self.text_flags(html_to_text(new) if is_html else new, flags)
            else:
                fn = self.redact_attachment_name(part)
                disp = part.get_content_disposition()
                if disp == "attachment" or (fn and not part.get("Content-ID")):
                    unscanned.append(f"{fn or '(no file name)'} [{part.get_content_type()}]")
        for u in unscanned:
            flags.append(("attachment_not_scanned", u))
        return msg, flags

    def text_flags(self, text, flags):
        seen = set()
        for rx, label in ((GREETING_FLAG_RE, "after a greeting"), (STUDENT_FLAG_RE, "after 'student/son/daughter'")):
            for m in rx.finditer(text):
                w = m.group(1)
                k = nkey(w)
                if k in FLAG_STOP_WORDS or k in self.keep or k in seen:
                    continue
                if text[m.end(1):m.end(1) + 9] == " REDACTED":
                    continue
                seen.add(k)
                snippet = re.sub(r"\s+", " ", text[max(0, m.start() - 20):m.end() + 25]).strip()
                flags.append(("possible_name", f"'{w}' {label}: ...{snippet}..."))
        if self.cfg.get("flag_addresses", True):
            for m in ADDRESS_RE.finditer(text):
                flags.append(("street_address", re.sub(r"\s+", " ", m.group(0)).strip().rstrip(".")))


def clean_display_name(display):
    n = re.sub(r"\(.*?\)|\[.*?\]", " ", display or "")
    n = re.sub(r"\s+(?:via|on behalf of)\s+.*$", "", n, flags=re.I)
    n = n.strip(" '\"\t")
    if not n or re.search(r"[\d@]", n):
        return None
    if "," in n:
        last, first = [x.strip() for x in n.split(",", 1)]
        n = f"{first} {last}"
    words = [w for w in n.split() if not re.fullmatch(r"\w\.?", w)]
    if len(words) < 2 or len(words) > 4:
        return None
    if any(nkey(w) in GROUP_WORDS for w in words):
        return None
    if not all(WORD_RE.fullmatch(w) for w in words):
        return None
    return " ".join(words[:-1]), words[-1]


def decode_body(part):
    payload = part.get_payload(decode=True) or b""
    cs = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(cs, errors="replace"), cs
    except (LookupError, UnicodeDecodeError):
        return payload.decode("utf-8", errors="replace"), "utf-8"


def set_body(part, text, cs_name):
    try:
        cs = email_charset.Charset(cs_name)
        text.encode(str(cs.output_charset or cs_name))
    except Exception:
        cs = email_charset.Charset("utf-8")
    cs.body_encoding = email_charset.QP
    del part["Content-Transfer-Encoding"]
    part.set_payload(text, cs)


# ════════════════════════════════════════════════════════════════════════════
#  Running a batch
# ════════════════════════════════════════════════════════════════════════════

def progress(msg):
    if sys.stdout.isatty():
        print("\r  " + msg.ljust(70), end="", flush=True)


def find_mbox_files(path):
    """Return (list of .mbox files, base folder).

    A file path returns just that file. A folder is searched completely,
    including every subfolder, except folders named 'redacted' (the tool's
    own output) and hidden folders.
    """
    path = os.path.abspath(path)
    if os.path.isfile(path):
        return [path], os.path.dirname(path)
    found = []
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d.lower() != "redacted" and not d.startswith("."))
        for f in sorted(files):
            if f.lower().endswith(".mbox"):
                found.append(os.path.join(root, f))
    return found, path


def output_name(path, base):
    rel = os.path.relpath(path, base)
    stem, ext = os.path.splitext(rel.replace(os.sep, "__"))
    return f"{stem}_redacted{ext or '.mbox'}"


def run_batch(config, people_data, files, base):
    started = dt.datetime.now()
    out_dir = os.path.join(base, "redacted", "run_" + started.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out_dir, exist_ok=True)
    R = Redactor(config, people_data)

    print("\n  Step 1 of 2 - learning names from email headers")
    for fi, path in enumerate(files, 1):
        mb = mailbox.mbox(path, create=False)
        for mi, msg in enumerate(mb, 1):
            if mi % 200 == 0:
                progress(f"[{fi}/{len(files)}] {os.path.basename(path)[:40]} - {fmt(mi)} messages")
            try:
                R.harvest_message(msg)
            except Exception:
                pass
        mb.close()
    R.finalize()
    if sys.stdout.isatty():
        print()
    print(f"  Names known: {fmt(len(R.names.singles))} name words, {fmt(len(R.names.pairs))} full-name pairs")

    print("\n  Step 2 of 2 - redacting")
    items, totals, errors = [], Counter(), 0
    unredacted_box = None
    file_rows = []
    address_counter = Counter()
    for fi, path in enumerate(files, 1):
        fname = os.path.basename(path)
        out_path = os.path.join(out_dir, output_name(path, base))
        mb_in = mailbox.mbox(path, create=False)
        mb_out = mailbox.mbox(out_path)
        n_msgs = n_err = 0
        for mi, msg in enumerate(mb_in, 1):
            n_msgs += 1
            if mi % 50 == 0:
                progress(f"[{fi}/{len(files)}] {fname[:40]} - {fmt(mi)} messages")
            date = msg.get("Date", "")
            try:
                original_bytes = msg.as_bytes()
            except Exception:
                original_bytes = None
            try:
                new_msg, flags = R.process_message(msg)
                mb_out.add(new_msg)
                subj = decode_hdr(new_msg.get("Subject", "") or "")
            except Exception as e:
                n_err += 1
                errors += 1
                if unredacted_box is None:
                    rdir = os.path.join(out_dir, "UNREDACTED_needs_manual_redaction")
                    os.makedirs(rdir, exist_ok=True)
                    with open(os.path.join(rdir, "READ_ME_FIRST.txt"), "w", encoding="utf-8") as f:
                        f.write("The messages in this folder could NOT be processed automatically.\n"
                                "They are UNREDACTED copies. Do not release them. Redact them by hand.\n")
                    unredacted_box = mailbox.mbox(os.path.join(rdir, "unredacted_messages.mbox"))
                if original_bytes is not None:
                    unredacted_box.add(original_bytes)
                try:
                    subj = R.pipeline(decode_hdr(msg.get("Subject", "") or ""), Context(), [])
                except Exception:
                    subj = "(subject unavailable)"
                flags = [("error_not_redacted", f"{type(e).__name__}: {e} - copied to UNREDACTED folder")]
            for kind, detail in flags:
                if kind == "street_address":
                    address_counter[detail] += 1
                    continue
                items.append({"File": fname, "Message #": mi, "Date": date, "Subject": subj,
                              "Flag": kind, "Details": detail})
                totals[kind] += 1
        mb_out.flush()
        mb_out.close()
        mb_in.close()
        file_rows.append((fname, n_msgs, n_err, os.path.basename(out_path)))
        if sys.stdout.isatty():
            print()
        print(f"  [{fi}/{len(files)}] {fname}: {fmt(n_msgs)} messages" + (f", {n_err} could not be processed" if n_err else ""))
    if unredacted_box is not None:
        unredacted_box.flush()
        unredacted_box.close()

    finished = dt.datetime.now()
    write_reports(out_dir, config, people_data, R, files, file_rows, items, totals,
                  address_counter, errors, started, finished)
    return out_dir, R, totals, errors, file_rows


def write_reports(out_dir, config, people_data, R, files, file_rows, items, totals,
                  address_counter, errors, started, finished):
    with open(os.path.join(out_dir, "review_items.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["File", "Message #", "Date", "Subject", "Flag", "Details"])
        w.writeheader()
        for it in items:
            w.writerow(it)

    L = []
    add = L.append
    add("MBOX REDACTION - REVIEW REPORT")
    add("=" * 70)
    add(f"District  : {config.get('district_name')}")
    add(f"Started   : {started:%Y-%m-%d %H:%M:%S}")
    add(f"Finished  : {finished:%Y-%m-%d %H:%M:%S}  ({str(finished - started).split('.')[0]})")
    add(f"Tool      : {TOOL_TITLE} v{VERSION}")
    add("")
    add("THIS TOOL ASSISTS WITH REDACTION. A PERSON MUST REVIEW THE OUTPUT BEFORE")
    add("ANYTHING IS RELEASED. ATTACHMENTS (PDF, WORD, IMAGES...) WERE NOT REDACTED.")
    add("")
    add("FILES")
    add("-" * 70)
    total_msgs = 0
    for fname, n, nerr, outname in file_rows:
        total_msgs += n
        add(f"  {fname}  ->  {outname}   ({fmt(n)} messages" + (f", {nerr} FAILED" if nerr else "") + ")")
    add(f"  Total messages: {fmt(total_msgs)}")
    add("")
    if errors:
        add("!!! MESSAGES THAT COULD NOT BE PROCESSED")
        add("-" * 70)
        add(f"  {errors} message(s) were copied UNREDACTED into the folder")
        add("  'UNREDACTED_needs_manual_redaction'. Redact them by hand or leave them out.")
        add("")
    add("WHAT WAS REDACTED")
    add("-" * 70)
    labels = [("name", "Names"), ("email", "District email addresses" + (" + outside addresses" if config.get("redact_outside_emails") else "")),
              ("id", "Student ID numbers"), ("dob", "Birth dates"), ("phone", "Phone numbers")]
    for k, label in labels:
        add(f"  {label:<45} {fmt(R.counts[k])}")
    add("")
    add("WHERE THE NAMES CAME FROM")
    add("-" * 70)
    for k, v in R.name_sources.most_common():
        add(f"  {k:<45} {fmt(v)}")
    add(f"  Distinct name words in use                    {fmt(len(R.names.singles))}")
    add("")
    add("ITEMS TO CHECK (details in review_items.csv)")
    add("-" * 70)
    explain = {
        "attachment_not_scanned": "Attachments that were NOT redacted (check each one)",
        "possible_name": "Capitalized words after a greeting or 'student/son/daughter' that were not redacted (possible names not in your lists)",
        "possible_birth_date": "Dates that match a student's birth date where the student was only partly identified",
        "error_not_redacted": "Messages that failed and were copied unredacted",
    }
    if not totals:
        add("  Nothing flagged.")
    for k, v in totals.most_common():
        add(f"  {fmt(v):>7}  {explain.get(k, k)}")
    add("")
    if address_counter:
        add("STREET ADDRESSES SEEN (not redacted - most are probably school addresses)")
        add("-" * 70)
        for a, c in address_counter.most_common(60):
            add(f"  {c:>6} x  {a}")
        if len(address_counter) > 60:
            add(f"  ...and {len(address_counter) - 60} more")
        add("")
    common = sorted(k for k in R.names.singles if R.names.is_common(k) and k not in R.keep)
    if common:
        add("NAMES THAT ARE ALSO ORDINARY WORDS")
        add("-" * 70)
        add("  These were redacted as full names and after greetings/titles ('Hi Will,',")
        add("  'Mrs. Brown'), but NOT when they appeared alone. Search the output for them:")
        add("  " + ", ".join(w.title() for w in common[:150]) + (" ..." if len(common) > 150 else ""))
        add("")
    if R.keep:
        add("WORDS YOU CHOSE NEVER TO REDACT ON THEIR OWN")
        add("-" * 70)
        add("  " + ", ".join(sorted(w.title() for w in R.keep)))
        add("")
    if R.short_ids:
        add("SHORT ID NUMBERS")
        add("-" * 70)
        add(f"  {R.short_ids} ID(s) are shorter than {R.min_id} characters. They were only redacted")
        add("  when a label such as 'ID', '#' or 'student' appeared just before them.")
        add("")
    add("SUGGESTED REVIEW STEPS")
    add("-" * 70)
    add("  1. Open review_items.csv and work through each flagged message.")
    add("  2. Open every attachment listed and redact it with a PDF/Office tool.")
    add("  3. Spot-check a sample of messages in the redacted .mbox files.")
    add("  4. Search the output for the 'ordinary word' names listed above.")
    add("  5. Have your records officer or counsel confirm what must be withheld.")
    with open(os.path.join(out_dir, "review_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


# ════════════════════════════════════════════════════════════════════════════
#  Terminal interface
# ════════════════════════════════════════════════════════════════════════════

class QuitRequested(Exception):
    pass


def clear():
    if INTERACTIVE:
        os.system("cls" if os.name == "nt" else "clear")


def banner(subtitle=""):
    w = 66
    print("╔" + "═" * w + "╗")
    print("║" + f"{TOOL_TITLE}  v{VERSION}".center(w) + "║")
    print("║" + (subtitle or "Email redaction for school districts")[:w].center(w) + "║")
    print("╚" + "═" * w + "╝")


def screen(title, subtitle=""):
    clear()
    banner(subtitle)
    print(f"\n  {title}")
    print("  " + "-" * 64)


def ask(prompt, default=None, allow_blank=False):
    shown = f" [{default}]" if default not in (None, "") else ""
    while True:
        try:
            val = input(f"  {prompt}{shown}: ").strip()
        except EOFError:
            raise QuitRequested()
        if val.lower() in ("q", "quit", "exit"):
            raise QuitRequested()
        if val == "":
            if default not in (None, ""):
                return str(default)
            if allow_blank:
                return ""
            continue
        return val


def ask_yes_no(prompt, default=True):
    d = "Y/n" if default else "y/N"
    while True:
        try:
            val = input(f"  {prompt} ({d}): ").strip().lower()
        except EOFError:
            raise QuitRequested()
        if val in ("q", "quit"):
            raise QuitRequested()
        if val == "":
            return default
        if val in ("y", "yes"):
            return True
        if val in ("n", "no"):
            return False


def pause(msg="Press Enter to continue..."):
    try:
        input(f"\n  {msg}")
    except EOFError:
        pass


def clean_path(p):
    p = p.strip().strip("'\"")
    if os.name != "nt":
        p = p.replace("\\ ", " ")
    return os.path.abspath(os.path.expanduser(p))


def split_list(s):
    if s.strip() == "-":
        return []
    return [x.strip().lstrip("@").lower() for x in re.split(r"[,\s;]+", s) if x.strip()]


# ── config file ──────────────────────────────────────────────────────────────

def config_candidates():
    here = os.path.dirname(os.path.abspath(__file__))
    return [os.path.join(here, CONFIG_FILENAME),
            os.path.join(os.path.expanduser("~"), ".mbox_redaction_tool", CONFIG_FILENAME)]


def find_config_path(explicit=None):
    if explicit:
        return os.path.abspath(explicit)
    for c in config_candidates():
        if os.path.exists(c):
            return c
    first = config_candidates()[0]
    return first if os.access(os.path.dirname(first), os.W_OK) else config_candidates()[1]


def load_config(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(data)
    return cfg


def save_config(cfg, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


# ── intro ────────────────────────────────────────────────────────────────────

INTRO = """
  WHAT THIS TOOL DOES
    Makes redacted copies of .mbox email archives for public records
    requests. It replaces:
      - names of people in your user/student lists, plus names it finds
        attached to district email addresses        -> [NAME REDACTED]
      - every address at your district's domain(s)  -> [EMAIL REDACTED]
      - student ID numbers from your lists          -> [ID REDACTED]
      - birth dates (labeled, or matching a student
        named in the same email)                    -> [DOB REDACTED]
      - phone numbers (optional)                    -> [PHONE REDACTED]
    It writes a review report listing anything it was unsure about.

  WHAT IT DOES NOT DO
    - It does not redact inside attachments (PDF, Word, images...).
      Those are listed in the report for you to handle.
    - It cannot catch every name: nicknames, misspellings and people not
      in your lists can slip through.
    - It does not decide what the law requires. Your records officer or
      counsel makes that call. A person must review the output.

  REQUIREMENTS
    - Python 3.8 or newer (no extra packages)
    - Your .mbox files (e.g. from Google Takeout / Vault)
    - Recommended: a CSV list of staff and students (see users_sample.csv).
      Optional columns: School ID, District ID, State ID, Birth Date.

  Your original files are never changed. Settings are saved to:
    {config}
"""


# ── setup sections ───────────────────────────────────────────────────────────

def setup_district(cfg):
    screen("SETUP - District and email domains")
    print("  Press Enter to keep the value shown in [brackets].\n")
    cfg["district_name"] = ask("District name", cfg.get("district_name") or None)
    while True:
        print("\n  Email domain(s) used by your district, separated by commas.")
        print("  Example: example.org, students.example.org")
        doms = split_list(ask("District domain(s)", ", ".join(cfg.get("domains", [])) or None))
        doms = [d for d in doms if "." in d]
        if doms:
            cfg["domains"] = doms
            break
        print("  Please enter at least one domain such as district.org")
    print("\n  Do students have their OWN domain (different from staff)?")
    print("  Enter it here, or type - if students and staff share a domain.")
    cur = ", ".join(cfg.get("student_domains", [])) or "-"
    sd = split_list(ask("Student domain(s)", cur))
    cfg["student_domains"] = sd


def setup_template(cfg):
    while True:
        screen("SETUP - Student email address format")
        print("  If student addresses follow a pattern that contains the student's")
        print("  name, the tool can work out last names from addresses it sees,")
        print("  even for students missing from your CSV.\n")
        for i, (t, label, ex) in enumerate(TEMPLATE_PRESETS, 1):
            print(f"  [{i}] {label:<52} e.g. {ex}")
        print(f"  [C] Custom format (advanced)")
        print(f"  [N] None / not sure")
        cur = cfg.get("student_email_template", "")
        cur_idx = next((str(i) for i, p in enumerate(TEMPLATE_PRESETS, 1) if p[0] == cur), "C" if cur else "N")
        print(f"\n  Currently: {cur or 'none'}")
        choice = ask("Choose", cur_idx).upper()
        if choice == "N":
            cfg["student_email_template"] = ""
            return
        if choice == "C":
            print("\n  Build the format from these parts:")
            print("    {first} full first name   {last} full last name   {digits} numbers")
            print("    {f1} {f2} {f3} first 1/2/3 letters of first name   {l1} last initial")
            print("    {m1} optional middle initial.   Anything else is typed literally.")
            print("    Example: {f1}{last}.{digits}   matches  jdoe.2031")
            template = ask("Format", cur or None)
        elif choice.isdigit() and 1 <= int(choice) <= len(TEMPLATE_PRESETS):
            template = TEMPLATE_PRESETS[int(choice) - 1][0]
        else:
            continue
        rx, can_split, err = compile_template(template)
        if err:
            print(f"\n  That format has a problem: {err}")
            pause()
            continue
        if not can_split:
            print("\n  Note: this format can't be split into a name, so it will only be")
            print("  used to recognize which addresses belong to students.")
        print("\n  Type one example student address to test it (or press Enter to skip).")
        example = ask("Example address", allow_blank=True)
        if example:
            local = example.split("@")[0]
            if not rx.match(local.lower()):
                print(f"\n  '{example}' does NOT match {template}.")
                if not ask_yes_no("Use this format anyway?", False):
                    continue
            else:
                first, last = derive_names(local, rx, can_split)
                bits = []
                if first:
                    bits.append(f"first name '{first}'")
                if last:
                    bits.append(f"last name '{last}'")
                print(f"\n  Matches. From this address the tool would learn: {', '.join(bits) or 'nothing (no name parts)'}")
                if not ask_yes_no("Is that right?", True):
                    continue
        if not cfg.get("student_domains") and template in ("{first}.{last}",):
            print("\n  Warning: staff addresses may use this same format, so staff")
            print("  could be treated as students.")
            pause()
        cfg["student_email_template"] = template
        return


def show_columns(cols, headers):
    for f in FIELD_ORDER:
        print(f"    {FIELD_LABELS[f]:<44} {cols.get(f) or '-'}")


def edit_columns(cols, headers):
    print("\n  Column names in this file:")
    for i, h in enumerate(headers, 1):
        print(f"    [{i}] {h}")
    print("\n  For each item type the column number, - for none, or Enter to keep.")
    for f in FIELD_ORDER:
        cur = cols.get(f)
        cur_s = str(headers.index(cur) + 1) if cur in headers else "-"
        v = ask(f"{FIELD_LABELS[f]}", cur_s)
        if v == "-":
            cols[f] = None
        elif v.isdigit() and 1 <= int(v) <= len(headers):
            cols[f] = headers[int(v) - 1]
    return cols


def setup_one_csv(entry, cfg):
    while True:
        cur = entry.get("path") or None
        print("\n  Tip: you can drag the file into this window.")
        path = clean_path(ask("Path to the CSV file", cur))
        if not os.path.isfile(path):
            print(f"  File not found: {path}")
            continue
        try:
            headers, rows = read_csv(path)
        except Exception as e:
            print(f"  Could not read that file: {e}")
            continue
        break
    entry["path"] = path
    saved = entry.get("columns") or {}
    cols = ({f: saved.get(f) for f in FIELD_ORDER}
            if saved and all((v is None or v in headers) for v in saved.values())
            else detect_columns(headers))
    while True:
        screen("SETUP - Columns found in " + os.path.basename(path))
        print(f"  {fmt(len(rows))} rows. This is how the columns were matched:\n")
        show_columns(cols, headers)
        print("\n  Blank ID or birth date columns simply mean nothing of that kind")
        print("  is redacted. Staff rows can leave them empty.")
        if not ((cols["first"] and cols["last"]) or cols["full"]):
            print("\n  No name columns were found - please pick them.")
            cols = edit_columns(cols, headers)
            continue
        if ask_yes_no("\n  Is this correct?", True):
            break
        cols = edit_columns(cols, headers)
    entry["columns"] = cols
    has_role = bool(cols.get("role") or cols.get("org_unit"))
    print()
    if not has_role:
        print("  This file has no role or org-unit column.")
    entry["all_students"] = ask_yes_no("Does this file list ONLY students?", bool(entry.get("all_students", False)))
    if cols.get("dob"):
        values = [r.get(cols["dob"]) or "" for r in rows[:2000]]
        guess = detect_date_order(values)
        order = guess or cfg.get("date_order", "MDY")
        sample = next((v for v in values if v.strip()), "")
        print(f"\n  Birth dates look like: {sample or '(empty)'}")
        if guess:
            print(f"  They appear to be in {'month/day/year' if guess == 'MDY' else 'day/month/year'} order.")
        while True:
            d, _ = parse_date_value(sample, order) if sample else (None, None)
            if d:
                print(f"  Read as {order}: {sample} = {d:%B %d, %Y}")
            if ask_yes_no("Is that the right order?", True):
                break
            order = "DMY" if order == "MDY" else "MDY"
        cfg["date_order"] = order
    return entry


def setup_people(cfg):
    while True:
        screen("SETUP - People lists (CSV)")
        print("  A CSV of staff and students lets the tool redact their names,")
        print("  and optionally their ID numbers and birth dates.")
        print("  Google Workspace: Admin console > Directory > Users > Download.")
        print("  You can add a second CSV exported from your SIS with the IDs.\n")
        files = cfg.get("people_files", [])
        if files:
            for i, e in enumerate(files, 1):
                kind = "students only" if e.get("all_students") else "staff + students"
                exists = "" if os.path.exists(e.get("path", "")) else "   (FILE NOT FOUND)"
                print(f"  [{i}] {e.get('path')}  ({kind}){exists}")
        else:
            print("  No CSV files yet. Without one, only names attached to district")
            print("  addresses in the mail itself can be redacted.")
        print("\n  [A] Add a CSV   [number] Change that CSV   [R] Remove a CSV   [D] Done")
        c = ask("Choose", "D" if files else "A").upper()
        if c == "D":
            if not files and not ask_yes_no("Continue without any CSV?", False):
                continue
            cfg["people_files"] = files
            return
        if c == "A":
            files.append(setup_one_csv({}, cfg))
        elif c == "R" and files:
            n = ask("Number to remove")
            if n.isdigit() and 1 <= int(n) <= len(files):
                files.pop(int(n) - 1)
        elif c.isdigit() and 1 <= int(c) <= len(files):
            files[int(c) - 1] = setup_one_csv(files[int(c) - 1], cfg)
        cfg["people_files"] = files


def setup_scope(cfg):
    screen("SETUP - Whose names should be redacted?")
    print("  [1] Everyone in the lists and in district email headers (staff + students)")
    print("  [2] Students only - staff names stay visible")
    print("\n  Staff names in their work role are often public record in many")
    print("  states; student names are protected by FERPA. Check your state's")
    print("  rules. Option 2 needs the tool to tell students from staff (a role or")
    print("  org-unit column, a 'students only' CSV, a student domain or format).")
    cur = "2" if cfg.get("name_scope") == "students" else "1"
    c = ask("\n  Choose 1 or 2", cur)
    cfg["name_scope"] = "students" if c == "2" else "all"


def setup_keep(cfg):
    screen("SETUP - Words that should never be redacted on their own")
    print("  If a student's last name is the same as a school or town name")
    print("  (for example 'Lincoln' or 'Reed'), it would be removed everywhere.")
    print("  List school, town and district names here. Full names are still")
    print("  redacted, e.g. 'Amy Lincoln' becomes [NAME REDACTED].\n")
    default = cfg.get("keep_words") or [w for w in WORD_RE.findall(cfg.get("district_name", ""))
                                        if nkey(w) not in ("school", "district", "unified", "union", "public", "schools", "the", "of")]
    val = ask("Words, separated by commas (- for none)", ", ".join(default) or "-")
    cfg["keep_words"] = [] if val.strip() == "-" else [w.strip() for w in val.split(",") if w.strip()]


def setup_options(cfg):
    screen("SETUP - Optional redactions")
    cfg["redact_ids"] = ask_yes_no("Redact student ID numbers listed in your CSV?", cfg.get("redact_ids", True))
    if cfg["redact_ids"]:
        print("    IDs shorter than this many characters are only redacted when a")
        print("    label like 'ID' or '#' comes right before them (5-digit IDs can")
        print("    collide with ZIP codes, 4-digit ones with years).")
        v = ask("    Minimum length for automatic ID redaction", str(cfg.get("short_id_min_length", 6)))
        cfg["short_id_min_length"] = int(v) if v.isdigit() and int(v) > 0 else 6
    print()
    cfg["redact_dob"] = ask_yes_no("Redact birth dates (labeled, or matching a student in the same email)?",
                                   cfg.get("redact_dob", True))
    print()
    cfg["redact_outside_emails"] = ask_yes_no("Also redact OUTSIDE email addresses (gmail, yahoo...)?",
                                              cfg.get("redact_outside_emails", False))
    print()
    cfg["redact_phones"] = ask_yes_no("Redact phone numbers (US format)?", cfg.get("redact_phones", False))
    if cfg["redact_phones"]:
        print("    Numbers to KEEP (district office, school front desks), comma-separated.")
        val = ask("    Numbers to keep (- for none)", ", ".join(cfg.get("phone_keep", [])) or "-")
        cfg["phone_keep"] = [] if val.strip() == "-" else [x.strip() for x in val.split(",") if x.strip()]
    print()
    cfg["flag_addresses"] = ask_yes_no("List street addresses in the review report?", cfg.get("flag_addresses", True))


SECTIONS = [
    ("District and email domains", setup_district),
    ("Student email format", setup_template),
    ("People lists (CSV)", setup_people),
    ("Whose names to redact", setup_scope),
    ("Words never to redact", setup_keep),
    ("Optional redactions", setup_options),
]


def first_run_setup(cfg, config_path):
    screen("WELCOME")
    print(INTRO.format(config=config_path))
    pause("Press Enter to start setup (or Ctrl+C to quit)...")
    for _, fn in SECTIONS:
        fn(cfg)
    save_config(cfg, config_path)
    return cfg


def edit_menu(cfg, config_path):
    while True:
        screen("CHANGE SETTINGS")
        for i, (label, _) in enumerate(SECTIONS, 1):
            print(f"  [{i}] {label}")
        print("\n  [S] Save and go back")
        c = ask("Choose", "S").upper()
        if c == "S":
            save_config(cfg, config_path)
            return cfg
        if c.isdigit() and 1 <= int(c) <= len(SECTIONS):
            SECTIONS[int(c) - 1][1](cfg)


# ── summary ──────────────────────────────────────────────────────────────────

def summary_lines(cfg, pdata, config_path):
    L = []
    add = L.append
    add(f"  District            : {cfg.get('district_name')}")
    add(f"  District domain(s)  : {', '.join(cfg.get('domains', [])) or '(none!)'}")
    add(f"  Student domain(s)   : {', '.join(cfg.get('student_domains', [])) or 'same as staff'}")
    t = cfg.get("student_email_template", "")
    label = next((f"{p[1]} (e.g. {p[2]})" for p in TEMPLATE_PRESETS if p[0] == t), t or "none")
    add(f"  Student email format: {label}")
    add(f"  Names redacted      : {'students only' if cfg.get('name_scope') == 'students' else 'everyone (staff + students)'}")
    add(f"  Never redact alone  : {', '.join(cfg.get('keep_words', [])) or '-'}")
    add("")
    add("  People lists:")
    if not pdata.file_info:
        add("    none - only names found in email headers will be redacted")
    for info in pdata.file_info:
        add(f"    {info['path']}")
        if info["ok"]:
            add(f"      {fmt(info['people'])} people ({fmt(info['students'])} students)")
            idparts = [f"{FIELD_LABELS[f]} {fmt(info['ids'][f])}" if info["columns"].get(f)
                       else f"{FIELD_LABELS[f]} (no column)" for f in ID_FIELDS]
            add(f"      IDs: {', '.join(idparts)}")
            if info["columns"].get("dob"):
                order = "month/day/year" if cfg.get("date_order") == "MDY" else "day/month/year"
                add(f"      Birth dates: {fmt(info['dob'])} ({order})")
            else:
                add("      Birth dates: (no column)")
        for p in info["problems"]:
            add(f"      ! {p}")
    add("")
    yn = lambda b: "yes" if b else "no"
    add(f"  Redact student IDs  : {yn(cfg.get('redact_ids'))}"
        + (f" (IDs under {cfg.get('short_id_min_length')} characters only when labeled)" if cfg.get("redact_ids") else ""))
    add(f"  Redact birth dates  : {yn(cfg.get('redact_dob'))}")
    add(f"  Outside emails      : {'redacted' if cfg.get('redact_outside_emails') else 'left visible'}")
    add(f"  Phone numbers       : {('redacted, keeping ' + str(len(cfg.get('phone_keep', []))) + ' listed number(s)') if cfg.get('redact_phones') else 'left visible'}")
    add(f"  List addresses      : {yn(cfg.get('flag_addresses', True))}")
    add("")
    add(f"  Settings file: {config_path}")
    return L


def choose_source(default=None):
    while True:
        screen("WHICH EMAIL FILES?")
        print("  Enter a FOLDER (its subfolders are searched too), or the path to")
        print("  ONE .mbox file. Tip: you can drag it into this window.\n")
        p = clean_path(ask("Folder or file", default))
        if not os.path.exists(p):
            print(f"\n  Not found: {p}")
            pause()
            continue
        files, base = find_mbox_files(p)
        if not files:
            print(f"\n  No .mbox files found in {p}")
            pause()
            continue
        return files, base


# ── main ─────────────────────────────────────────────────────────────────────

def main():
    if sys.version_info < (3, 8):
        print("This tool needs Python 3.8 or newer.")
        sys.exit(1)
    parser = argparse.ArgumentParser(
        description="Redact names, district email addresses, student IDs and birth dates from .mbox files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run with no arguments for the guided mode. See README.md for details.")
    parser.add_argument("path", nargs="?", help="a folder of .mbox files, or one .mbox file")
    parser.add_argument("--setup", action="store_true", help="change the saved district settings")
    parser.add_argument("--config", help="use a specific settings file")
    parser.add_argument("--yes", "-y", action="store_true",
                        help="skip the confirmation screens (settings must already exist)")
    args = parser.parse_args()

    config_path = find_config_path(args.config)
    try:
        cfg = load_config(config_path)
        if cfg is None or args.setup:
            if not INTERACTIVE:
                print(f"No settings found at {config_path}. Run this tool in a terminal once to set it up.")
                sys.exit(1)
            if cfg is None:
                cfg = first_run_setup(dict(DEFAULT_CONFIG), config_path)
            else:
                cfg = edit_menu(cfg, config_path)

        while True:
            rx, _, _ = compile_template(cfg.get("student_email_template", ""))
            pdata = load_people(cfg, rx)
            if args.yes:
                print("\n".join(summary_lines(cfg, pdata, config_path)))
                break
            screen("SAVED SETTINGS - please check before continuing", cfg.get("district_name", ""))
            print("\n".join(summary_lines(cfg, pdata, config_path)))
            print("\n  [C] Continue with these settings   [E] Edit settings   [Q] Quit")
            c = ask("Choose", "C").upper()
            if c == "E":
                cfg = edit_menu(cfg, config_path)
                continue
            if c == "C":
                break

        if not cfg.get("domains"):
            print("  No district domains are set. Run with --setup first.")
            sys.exit(1)

        if args.path:
            if not os.path.exists(args.path):
                print(f"Not found: {args.path}")
                sys.exit(1)
            files, base = find_mbox_files(args.path)
            if not files:
                print(f"No .mbox files found in {args.path}")
                sys.exit(1)
        else:
            files, base = choose_source()

        if not args.yes:
            screen("READY TO START", cfg.get("district_name", ""))
            print(f"  {len(files)} .mbox file(s):")
            for f in files[:25]:
                print(f"    - {os.path.relpath(f, base)}")
            if len(files) > 25:
                print(f"    ...and {len(files) - 25} more")
            print(f"\n  Redacted copies will be saved in:\n    {os.path.join(base, 'redacted', 'run_<date_time>')}")
            print("  Your original files will NOT be changed.")
            if not ask_yes_no("\n  Start redaction?", True):
                print("\n  Cancelled. Nothing was changed.\n")
                return
            clear()
            banner(cfg.get("district_name", ""))

        out_dir, R, totals, errors, rows = run_batch(cfg, pdata, files, base)
        total = sum(r[1] for r in rows)
        print("\n" + "=" * 68)
        print("  DONE")
        print(f"  Messages processed : {fmt(total)}")
        print(f"  Names redacted     : {fmt(R.counts['name'])}")
        print(f"  Emails redacted    : {fmt(R.counts['email'])}")
        if R.counts["id"] or cfg.get("redact_ids"):
            print(f"  IDs redacted       : {fmt(R.counts['id'])}")
        if R.counts["dob"] or cfg.get("redact_dob"):
            print(f"  Birth dates        : {fmt(R.counts['dob'])}")
        if cfg.get("redact_phones"):
            print(f"  Phone numbers      : {fmt(R.counts['phone'])}")
        print(f"  Items to review    : {fmt(sum(totals.values()))}")
        if errors:
            print(f"\n  !!! {errors} message(s) could not be processed and were copied UNREDACTED")
            print("      into UNREDACTED_needs_manual_redaction. Do not release them as-is.")
        print(f"\n  Output folder: {out_dir}")
        print("  Next: open review_report.txt, then review_items.csv.")
        print("=" * 68 + "\n")
    except (QuitRequested, KeyboardInterrupt):
        print("\n\n  Stopped. Nothing further was changed.\n")
        sys.exit(0)


if __name__ == "__main__":
    main()
