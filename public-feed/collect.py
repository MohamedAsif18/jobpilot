"""Publish a neutral public Oracle DBA job list. Never reads private runner state."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

BOARDS = [
    ("smart", "Inetum2", "Inetum"), ("smart", "Avaloq1", "Avaloq"),
    ("smart", "Eurofins", "Eurofins"), ("smart", "SopraSteria1", "Sopra Steria"),
    ("smart", "BoschGroup", "Bosch"), ("green", "sonicwall", "SonicWall"),
    ("green", "stratainformationgroup", "Strata Information Group"),
    ("smart", "ghobashgroup", "Ghobash Group"), ("smart", "VAMS", "VAM Systems"),
    ("smart", "AspireSystems1", "Aspire Systems"),
    ("smart", "RootshellEnterpriseTechnologies", "Rootshell Enterprise Technologies"),
    ("smart", "SQUIRCLEITCONSULTINGSERVICESPVTLTD", "Squircle IT Consulting"),
    ("smart", "SISLInfotechPvtLtd", "SISL Infotech"),
    ("arbeit", "visa_sponsorship", "Arbeitnow sponsorship feed"),
]
ROLE = re.compile(r"\b(?:dba|database\s+(?:admin(?:istrator|istration)?|engineer|specialist|sre)|datenbankadministrator|administrateur.{0,24}bases? de donn[ée]es|administrador.{0,24}bases? de datos)\b", re.I)
ORACLE = re.compile(r"\boracle\b", re.I)
YEARS = re.compile(r"\b(\d{1,2})\s*(?:[-–—]\s*(\d{1,2})|(?:to|bis|à)\s+(\d{1,2}))?\s*\+?\s*(?:years?|yrs?|jahren?|ans|a[nñ]os)\b", re.I)
def tidy(s):
    return " ".join(re.sub(r"<[^>]+>", " ", unescape(str(s or ""))).split())

def get(url):
    req = Request(url, headers={"User-Agent":"JobPilotReadOnlyPreview/1.0","Accept":"application/json"})
    with urlopen(req, timeout=12) as r:
        return json.load(r)

def official_link(url, fallback, host):
    p = urlsplit(url or "")
    return url if p.scheme == "https" and p.netloc.lower() in host else fallback

def read_board(spec):
    kind, slug, company = spec
    found, errors, scanned = {}, 0, 0
    if kind == "arbeit":
        for page in (1, 2, 3):
            try:
                rows = get("https://www.arbeitnow.com/api/job-board-api?" +
                           urlencode({"visa_sponsorship":"true","page":page}))["data"]
            except (OSError, ValueError, KeyError):
                errors += 1
                continue
            if not rows:
                break
            scanned += len(rows)
            for j in rows:
                title = tidy(j.get("title"))
                link = official_link(j.get("url"), "", {"www.arbeitnow.com","arbeitnow.com"})
                if not link or not ROLE.search(title):
                    continue
                found[link] = dict(title=title, company=tidy(j.get("company_name")),
                    location=tidy(j.get("location")), remote=j.get("remote") is True,
                    description=tidy(j.get("description")), url=link, listed_at=j.get("created_at"))
    elif kind == "green":
        base = "https://boards-api.greenhouse.io/v1/boards/" + slug
        try:
            data = get(base + "/jobs?content=true")["jobs"]
        except (OSError, ValueError, KeyError):
            return company, [], 0, 1
        scanned = len(data)
        for j in data:
            title = tidy(j.get("title"))
            if not ROLE.search(title):
                continue
            key = str(j["id"])
            fallback = "https://job-boards.greenhouse.io/" + slug + "/jobs/" + key
            link = official_link(j.get("absolute_url"), fallback, {"job-boards.greenhouse.io","boards.greenhouse.io"})
            found[key] = dict(title=title, company=company, location=tidy((j.get("location") or {}).get("name")),
                              description=tidy(j.get("content")), url=link, listed_at=j.get("first_published") or j.get("updated_at"))
    else:
        base = "https://api.smartrecruiters.com/v1/companies/" + slug + "/postings"
        listings = {}
        for term in ("DBA", "database", "Oracle"):
            try:
                data = get(base + "?" + urlencode({"q":term,"limit":100}))["content"]
                for j in data:
                    listings[str(j["id"])] = j
            except (OSError, ValueError, KeyError):
                errors += 1
        scanned = len(listings)
        for key, j in listings.items():
            title = tidy(j.get("name"))
            if not ROLE.search(title):
                continue
            loc = j.get("location") or {}
            label = ", ".join(str(loc.get(k)) for k in ("city","region","country") if loc.get(k))
            try:
                d = get(base + "/" + quote(key, safe=""))
            except (OSError, ValueError):
                errors += 1
                continue
            sections = (d.get("jobAd") or {}).get("sections") or {}
            desc = " ".join(tidy(value.get("text")) for value in sections.values() if isinstance(value,dict) and value.get("text"))
            if not desc:
                errors += 1
                continue
            fallback = "https://jobs.smartrecruiters.com/" + slug + "/" + key
            link = official_link(d.get("postingUrl"), fallback, {"jobs.smartrecruiters.com","careers.smartrecruiters.com"})
            found[key] = dict(title=title, company=company, location=label, country=loc.get("country"),
                              remote=loc.get("remote") is True, description=desc, url=link, listed_at=d.get("releasedDate") or j.get("releasedDate"))
    return company, list(found.values()), scanned, errors


TECH = ("Oracle Database","Oracle 19c","Oracle RAC","RMAN","Data Guard","GoldenGate",
        "Exadata","OCI","ASM","Oracle E-Business Suite","PL/SQL","Linux","Performance Tuning",
        "Backup and Recovery","PostgreSQL","Shell Scripting","Kubernetes","Azure","AWS")
TRUSTED={"job-boards.greenhouse.io","boards.greenhouse.io","jobs.smartrecruiters.com",
         "careers.smartrecruiters.com","www.arbeitnow.com","arbeitnow.com"}
AGE=60*86400

def expiry(value,now):
    try:
        if isinstance(value,(int,float)):
            ts=float(value)
        else:
            dt=datetime.fromisoformat(str(value).replace("Z","+00:00"))
            ts=(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
        if now-AGE<=ts<=now+86400:
            return datetime.fromtimestamp(ts,timezone.utc).date().isoformat()
    except (ValueError,TypeError,OverflowError,OSError):
        pass
    return ""

def normalized(j,now):
    title=tidy(j.get("title")); description=tidy(j.get("description"))
    if not ROLE.search(title) or not ORACLE.search(title+" "+description):
        return None
    published=expiry(j.get("listed_at"),now)
    if not published:
        return None
    link=str(j.get("url") or "")
    p=urlsplit(link)
    if p.scheme!="https" or p.netloc.lower() not in TRUSTED or re.search(r"[\s<>]",link):
        return None
    company=tidy(j.get("company")) or "Employer not listed"
    place=tidy(j.get("location")) or "Location not listed"
    terms=[word for word in TECH if re.search(r"(?<!\w)"+re.escape(word)+r"(?!\w)",title+" "+description,re.I)]
    exp=[]
    for m in YEARS.finditer(description):
        near=description[max(0,m.start()-38):m.end()+46]
        if re.search(r"experience|erfahrung|expérience|experiencia|minimum|at least|oracle|database|administration|dba|mindestens",near,re.I):
            t=m.group(0)
            if t not in exp:
                exp.append(t)
    # Only original role metadata and factual tokens; never republish descriptions,
    # support applicant profiles, or export a ranking/decision from the private runner.
    summary="Role: "+title[:180]+"\nEmployer: "+company[:140]+"\nLocation: "+place[:140]+"\n"
    if exp:
        summary+="Experience mentioned: "+", ".join(exp[:4])+".\n"
    if terms:
        summary+="Technical terms in the posting: "+", ".join(terms[:14])+".\n"
    summary+="Read the complete original posting for requirements, and paste it into Résumé Studio for more detail."
    return {"title":title[:180],"company":company[:140],"location":place[:140],"url":link,
            "description":summary,"listed_at":published}

def collect(now=None):
    now=now if now is not None else datetime.now(timezone.utc).timestamp()
    records={}
    feed_count=0
    errors=0
    data_seen=0
    with ThreadPoolExecutor(max_workers=6) as pool:
        for company,jobs,count,e in pool.map(read_board,BOARDS):
            feed_count+=1
            errors+=e
            data_seen+=count
            for j in jobs:
                item=normalized(j,now)
                if item:
                    records[item["url"]]=item
    if errors and not data_seen:
        raise RuntimeError("Public sources returned no usable responses; preserving the existing feed.")
    ordered=sorted(records.values(),key=lambda r:(r["listed_at"],r["company"],r["title"]),reverse=True)[:60]
    return {"updated_at":datetime.fromtimestamp(now,timezone.utc).isoformat(),"listings":ordered}, (feed_count,errors)

if __name__=="__main__":
    feed,(sources,err)=collect()
    target=Path("public-jobs.json")
    target.write_text(json.dumps(feed,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"Public feed: {len(feed['listings'])} jobs, {sources} sources, {err} source request errors.")
