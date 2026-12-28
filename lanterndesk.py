#!/usr/bin/env python3
"""LanternDesk: bounded, credential-free, read-only personal maintenance agent.
No LLM/API charge; GitHub content is treated solely as data. Standard library only.
"""
from __future__ import annotations
import argparse, datetime as dt, html, json, re, subprocess, sys
from dataclasses import dataclass, asdict
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

UTC=dt.timezone.utc
REPO=re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
STOP={"a","an","the","to","of","in","on","for","when","with","and","from","by","is","it","this","that","importing","import"}
SEVERITY={"security":12,"regression":9,"bug":6,"critical":12,"high priority":8,"documentation":1,"enhancement":1}
MAX_BYTES=1_500_000
@dataclass
class Item:
    number:int
    title:str
    score:int
    evidence:list[str]
    group:str
    action:str
    tokens:set[str]
    duplicate_of:int|None=None

def normalize(s:str)->set[str]:
    return set(x for x in re.findall(r"[a-z0-9]{2,}",s.casefold()) if x not in STOP)
def safe_text(v, n=180):
    v=re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", str(v or ""))
    v=re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[email omitted]", v)
    v=re.sub(r"https?://\S+", "[link omitted]", v)
    v=re.sub(r"(?:gh[pousr]_[A-Za-z0-9_]{12,}|github_pat_[A-Za-z0-9_]{12,})", "[secret-like text omitted]", v)
    return v[:n]
def parse_date(v):
    try:
        t=dt.datetime.fromisoformat(str(v).replace("Z","+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=UTC)
    except (ValueError,TypeError):
        return None
def validate_repo(v):
    if not isinstance(v,str) or not REPO.fullmatch(v) or any(p in {'.','..'} for p in v.split('/')):
        raise ValueError("Repository must be owner/repo.")
    return v

def classify(row:dict, now:dt.datetime)->Item|None:
    # Skip pull requests (including empty pull_request objects), closed or malformed records.
    n=row.get("number")
    if type(n) is not int or n<1 or "pull_request" in row or row.get("state")!="open": return None
    title=safe_text(row.get("title"),180)
    if not title: return None
    body=safe_text(row.get("body"),4000).lower()
    labels={safe_text(l.get("name"),100).strip().lower() for l in row.get("labels",[]) if isinstance(l,dict)} if isinstance(row.get("labels"),list) else set()
    s=0; evidence=[]
    sev=max([SEVERITY.get(x,0) for x in labels]+[0])
    if sev:
        s+=sev; evidence.append("Priority labels +%d"%sev)
    actionable=bool(re.search(r"steps to reproduce|expected|actual|reproducible|reproduction",body))
    if actionable:
        s+=4; evidence.append("Concrete reproduction / expected behavior +4")
    if labels & {"good first issue","help wanted"}:
        s+=3; evidence.append("Help-wanted or newcomer label +3")
    date=parse_date(row.get("updated_at"))
    days=max(0,(now-date).days) if date else None
    if days is not None and days>=14:
        s+=min(4,days//14+1); evidence.append(f"Stale {days} days +{min(4,days//14+1)}")
    raw=row.get("comments",0)
    activity=min(2,max(0,raw)//2) if type(raw) is int else 0
    if activity:
        s+=activity; evidence.append(f"Capped discussion activity +{activity}")
    if labels & {"bug","regression","critical","security"}:
        group="Fix first"; action="Reproduce locally; add a regression test before modifying code."
    elif labels & {"documentation","good first issue"}:
        group="Quick wins"; action="Check the documented workflow; then prepare a small, reviewable change."
    else:
        group="Clarify"; action="Confirm expected outcome and acceptance criteria before implementing."
    if not evidence: evidence.append("No reliable priority evidence available")
    return Item(n,title,s,evidence,group,action,normalize(title))

def plan(rows:list,now:dt.datetime,budget:int)->dict:
    if not isinstance(rows,list): raise ValueError("Expected a JSON array of issues.")
    unique={}
    for row in rows:
        if isinstance(row,dict):
            item=classify(row,now)
            if item is not None:
                existing=unique.get(item.number)
                if existing is None or item.score>existing.score: unique[item.number]=item
    candidates=sorted(unique.values(),key=lambda x:(-x.score,x.number))
    leaders=[]; duplicates=[]
    for item in candidates:
        for primary in leaders:
            a,b=item.tokens,primary.tokens
            similar=len(a&b)/len(a|b) if a and b else 0
            # Token overlap is only a suggestion; never auto-close or discard remotely.
            if min(len(a),len(b))>=3 and similar>=0.72:
                item.duplicate_of=primary.number
                break
        if item.duplicate_of is not None: duplicates.append(item)
        else: leaders.append(item)
    def pack(item):
        d=asdict(item); del d["tokens"]; return d
    return {
        "scanned":len(rows),"eligible":len(candidates),
        "recommended":[pack(x) for x in leaders[:budget]],
        "backlog":[pack(x) for x in leaders[budget:]],
        "duplicates":[pack(x) for x in duplicates],
        "guardrails":["Read-only GET requests, public repositories only", "No external model call", "No issue creation, comments, closure, or repo mutation", "All ranking criteria visible; duplicate suggestions require review"]
    }

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None
def validate_gateway(url:str)->str:
    u=urlsplit(url)
    if u.scheme!="http" or u.hostname!="sprite.internal" or u.username or u.password or u.port not in {None,80} or u.query or u.fragment or not u.path.startswith("/v1/gateway/"):
        raise ValueError("Refusal: expected a Sprites 2 internal connector gateway; no raw GitHub endpoint is accepted.")
    if ("%" in u.path or "\\" in u.path or any(x in {".",".."} for x in u.path.split("/"))): raise ValueError("Unsafe gateway path")
    return url.rstrip("/")
def get_gateway()->str:
    # Official Sprite command; no token ever read, printed, or stored.
    result=subprocess.run(["sprite-env","connectors","list"],capture_output=True,text=True,timeout=20,check=True)
    matches=[x for x in json.loads(result.stdout).get("connections",[])
             if x.get("provider")=="custom_api" and x.get("base_api_url")=="https://api.github.com"
             and x.get("provider_account_name")=="lanterndesk-public-issues-1229"]
    if len(matches)!=1:
        raise RuntimeError("Expected one scoped public GitHub API connector.")
    return validate_gateway(matches[0]["gateway_base_url"])

def get_json(url:str):
    req=Request(url,method="GET",headers={"Accept":"application/vnd.github+json","User-Agent":"LanternDesk-ReadOnly/0.3"})
    with build_opener(NoRedirect()).open(req,timeout=15) as res:
        raw=res.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES: raise RuntimeError("Response exceeded size limit; no partial report.")
    return json.loads(raw)

def fetch(gateway:str,repo:str)->list:
    gateway=validate_gateway(gateway); repo=validate_repo(repo)
    # Public repo confirmed by metadata before reading issue titles; no private repo can be mirrored.
    meta=get_json(gateway+"/repos/"+repo)
    if not isinstance(meta,dict) or meta.get("private") is not False or meta.get("visibility") not in {"public",None}:
        raise RuntimeError("Repository is not confirmed public; refused.")
    # User specifies exactly one repo; at most 100 issues, no pagination to limit cost.
    result=get_json(gateway+"/repos/"+repo+"/issues?"+urlencode({"state":"open","per_page":"100","sort":"updated","direction":"desc"}))
    if not isinstance(result,list): raise RuntimeError("Invalid issue response")
    return result

def report_html(result, repo, mode):
    esc=lambda x:html.escape(str(x),quote=True)
    def card(item):
        num=item['number']
        evidence="".join("<li>"+esc(e)+"</li>" for e in item["evidence"])
        return f'<article><header><span class="badge">{esc(item["group"])}</span><span class="score">{item["score"]} pts</span></header><h3>#{num} · {esc(item["title"])}</h3><ul>{evidence}</ul><p><b>Next action:</b> {esc(item["action"])}</p></article>'
    duplicates="".join(f'<li>#{x["number"]}: {esc(x["title"])} → compare with #{x["duplicate_of"]}</li>' for x in result["duplicates"]) or "<li>No close title matches found.</li>"
    items=result["recommended"]+result["backlog"]
    limit=len(result["recommended"])
    choices=sorted({n for n in (1,limit,5) if 0<n<=len(items)})
    controls=[]
    panels=[]
    for n in choices:
        checked=" checked" if n==limit else ""
        controls.append(f'<input type="radio" id="q{n}" name="queue"{checked}><label for="q{n}">{n} task{"s" if n!=1 else ""}</label>')
        later="".join(f'<li>#{x["number"]} · {esc(x["title"])} · {x["score"]} pts</li>' for x in items[n:])
        panels.append(f'<section class="view q{n}">'+ "".join(card(x) for x in items[:n])+(f'<details><summary>Later queue ({len(items)-n})</summary><ul>{later}</ul></details>' if later else '')+'</section>')
    cards="".join(controls+panels) or "<p>No eligible open issues.</p>"
    switches="".join(f'#q{n}:checked ~ .q{n}{{display:block}}' for n in choices)
    guard="".join("<li>"+esc(x)+"</li>" for x in result["guardrails"])
    status="SYNTHETIC FIXTURE • LOCAL PREVIEW • NOT A LIVE CONNECTOR RUN" if mode=="fixture" else "SPRITES CUSTOM API • PUBLIC GITHUB SNAPSHOT • READ-ONLY"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LanternDesk</title><style>
:root{{--bg:#101d25;--panel:#1c3039;--gold:#f1c06b;--text:#e7f2ef;--muted:#a9c3c6;--line:#34505b}}
*{{box-sizing:border-box}}body{{background:var(--bg);color:var(--text);font:16px/1.55 system-ui,sans-serif;margin:0}}main{{max-width:1000px;margin:auto;padding:42px 24px 70px}}.status{{font:700 12px/1.6 system-ui;letter-spacing:.12em;color:var(--gold);border-bottom:1px solid var(--line);padding-bottom:16px}}h1{{font-size:48px;letter-spacing:-.045em;margin:24px 0 0}}.sub{{color:var(--muted);margin:0 0 32px}}h2{{font-size:21px;margin:34px 0 14px;color:var(--gold)}}.stats{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}.stat,article,.box{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 20px}}.stat strong{{font-size:32px;display:block}}.stat small,ul{{color:var(--muted)}}article{{margin-bottom:12px}}header{{display:flex;justify-content:space-between;gap:12px}}.badge{{text-transform:uppercase;font-size:12px;letter-spacing:.09em;color:var(--gold);font-weight:700}}.score{{font-weight:800}}h3{{line-height:1.35;margin:9px 0;font-size:19px}}ul{{margin:8px 0 12px;padding-left:20px}}p{{margin:8px 0}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}footer{{border-top:1px solid var(--line);margin-top:36px;color:var(--muted);font-size:13px;padding-top:16px}}@media(max-width:640px){{main{{padding:24px 16px 40px}}h1{{font-size:38px}}.grid{{grid-template-columns:1fr}}.stats{{gap:6px}}.stat{{padding:12px}}}}
.view{{display:none;margin-top:20px}}input{{position:absolute;opacity:0}}label{{display:inline-block;padding:7px 15px;border:1px solid var(--line);border-radius:24px;margin:0 8px 6px 0;cursor:pointer}}input:focus-visible+label{{outline:2px solid white}}input:checked+label{{background:var(--gold);color:var(--bg)}}summary{{cursor:pointer;color:var(--gold)}}{switches}</style></head><body><main><div class="status">{status}</div><h1>◈ LanternDesk</h1><p class="sub">A calm, evidence-first personal issue triage agent · {esc(repo)} · {esc(result.get("generated_at","")[:16])} UTC</p><section class="stats"><div class="stat"><small>Records read</small><strong>{result["scanned"]}</strong></div><div class="stat"><small>Open issues</small><strong>{result["eligible"]}</strong></div><div class="stat"><small>Possible overlap</small><strong>{len(result["duplicates"])}</strong></div></section><h2>Today's focused queue</h2>{cards}<div><section><h2>Possible duplicates</h2><div class="box"><p>Review this suggestion; nothing has been closed.</p><ul>{duplicates}</ul></div></section></div><h2>Safety and cost boundaries</h2><div class="box"><ul>{guard}</ul></div><footer>LanternDesk v0.4 · The agent performs triage, never issue mutations. Each suggested task cites observable ranking evidence.</footer></main></body></html>"""

def main(argv=None):
    p=argparse.ArgumentParser()
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture",type=Path,help="Offline synthetic sample mode")
    group.add_argument("--repo",help="One user-approved GitHub owner/repo via connected Sprite")
    p.add_argument("--budget",type=int,default=3,choices=range(1,11))
    p.add_argument("--out",type=Path,default=Path("report"))
    p.add_argument("--now",help="Fixed ISO timestamp for fixture tests")
    a=p.parse_args(argv)
    now=dt.datetime.now(UTC)
    if a.now:
        if not a.fixture: p.error("--now allowed only with fixture")
        now=parse_date(a.now)
        if now is None: p.error("invalid --now")
    try:
        if a.fixture:
            if a.fixture.stat().st_size>MAX_BYTES: raise ValueError("Fixture too large.")
            rows=json.loads(a.fixture.read_text(encoding="utf-8")); repo="synthetic/lanterndesk"; mode="fixture"
        else:
            repo=validate_repo(a.repo); rows=fetch(get_gateway(),repo); mode="live"
        result=plan(rows,now,a.budget); result.update({"mode":mode,"repo":repo,"generated_at":now.isoformat()})
        a.out.mkdir(parents=True,exist_ok=True)
        (a.out/"report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        (a.out/"report.html").write_text(report_html(result,repo,mode),encoding="utf-8")
        print(f"Saved {mode} report: {result['eligible']} issues, {len(result['duplicates'])} possible overlap(s).")
        return 0
    except (OSError,ValueError,RuntimeError,KeyError,subprocess.SubprocessError,HTTPError,URLError):
        print("Stopped safely: connector authorization, input, or response was not valid. No fallback and no mutation.",file=sys.stderr)
        return 2

if __name__=="__main__": raise SystemExit(main())

