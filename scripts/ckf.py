#!/usr/bin/env python3
"""Calculation-Karuta Federation registry: issue intake, ranking, validation and Pages build."""
import argparse, copy, html, json, os, re, subprocess, sys, urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPO=os.getenv("GITHUB_REPOSITORY","ckf-ofcl/ckf-ofcl.github.io")
TOKEN=os.getenv("GITHUB_TOKEN","")
RANKS=["零段","初段","弐段","参段","四段","五段","六段","七段","八段","九段","十段"]
LIMITS=[0,20,35,50,65,80,100,120,145,170,200]
BASE="https://ckf-ofcl.github.io"

def api(method,path,data=None):
    body=None if data is None else json.dumps(data,ensure_ascii=False).encode()
    req=urllib.request.Request("https://api.github.com"+path,data=body,method=method,headers={
        "Authorization":"Bearer "+TOKEN,"Accept":"application/vnd.github+json",
        "X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json","User-Agent":"CKF-Registry"})
    with urllib.request.urlopen(req,timeout=30) as r:
        raw=r.read()
        return json.loads(raw) if raw else None

def load(name,default):
    p=ROOT/"data"/name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

def save(name,value):
    p=ROOT/"data"/name
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def fields(body):
    out={}; key=None; lines=[]
    for line in (body or "").splitlines():
        m=re.match(r"^###\s+(.+?)\s*$",line)
        if m:
            if key is not None: out[key]="\n".join(lines).strip()
            key=m.group(1); lines=[]
        elif key is not None: lines.append(line)
    if key is not None: out[key]="\n".join(lines).strip()
    return {k: ("" if v == "_No response_" else v) for k,v in out.items()}

def normalize_name(value):
    return " ".join(value.casefold().split())

def correction_snapshot(match):
    return {k:copy.deepcopy(v) for k,v in match.items() if k!="corrections"}

def ordered_issues(issues):
    return sorted(issues,key=lambda item:item["number"])

def need(f,k):
    v=f.get(k,"").strip()
    if not v or v=="_No response_": raise ValueError("「"+k+"」が入力されていません")
    return v

def integer(f,k):
    try: n=int(need(f,k))
    except ValueError as e: raise ValueError("「"+k+"」は整数で入力してください") from e
    if not 0<=n<=9: raise ValueError("取得枚数は0〜9で入力してください")
    return n

def make_match(f,comps,a=None,b=None,base=None):
    base=base or {}
    d=f.get("開催日","").strip()
    t=f.get("開始時刻","").strip()
    if d=="_No response_": d=""
    if t=="_No response_": t=""
    d=d or base.get("date","")
    t=t or base.get("time","")
    try:
        parsed_date=datetime.strptime(d,"%Y-%m-%d")
        parsed_time=datetime.strptime(t,"%H:%M")
        if parsed_date.strftime("%Y-%m-%d")!=d or parsed_time.strftime("%H:%M")!=t: raise ValueError
    except ValueError: raise ValueError("開催日はYYYY-MM-DD、開始時刻はHH:MMで入力してください")
    event_at=datetime.strptime(d+" "+t,"%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("Asia/Tokyo"))
    if event_at > datetime.now(ZoneInfo("Asia/Tokyo")): raise ValueError("未来の開催日時は登録できません")
    venue=f.get("開催地","").strip()
    if venue=="_No response_": venue=""
    venue=venue or base.get("venue","")
    if not venue or len(venue)>120: raise ValueError("開催地は1〜120文字で入力してください")
    a=a or need(f,"競技者Aの番号"); b=b or need(f,"競技者Bの番号")
    if a==b or a not in comps or b not in comps: raise ValueError("競技者番号が不正か、未登録です")
    rounds=[]
    old_rounds=base.get("rounds",[])
    for i in range(1,6):
        previous=old_rounds[i-1] if len(old_rounds)>=i else [None,None]
        pair=[]
        for side,label in enumerate(("A","B")):
            key=f"第{i}戦・{label}の取得枚数"
            raw=f.get(key,"").strip()
            pair.append(integer(f,key) if raw and raw!="_No response_" else previous[side])
        if any(x is None for x in pair): raise ValueError(f"第{i}戦の取得枚数が不足しています")
        if sum(pair)!=9: raise ValueError(f"第{i}戦の両者の取得枚数の合計は9でなければなりません")
        rounds.append(pair)
    sa=sum(x[0] for x in rounds); sb=sum(x[1] for x in rounds)
    if sa==sb: raise ValueError("各戦9枚・全5戦45点の条件では同点になりません。成績を確認してください")
    return {"date":d,"time":t,"venue":venue,"competitor_a":a,"competitor_b":b,
            "rounds":rounds,"score_a":sa,"score_b":sb,"winner":a if sa>sb else b,
            "result":"a_win" if sa>sb else "b_win"}

def award(rank,opp,outcome):
    diff=opp-rank
    if outcome=="loss": return 0
    if outcome=="draw": return 0 if diff<0 else 1 if diff==0 else 2 if diff==1 else 3
    return 1 if diff<=-2 else 2 if diff==-1 else 3 if diff==0 else 4 if diff==1 else 5

def replay(comps,matches,certs,meta):
    state={cid:{"rank":0,"points":0,"streak":0,"next":20,"mode":False,"history":[]} for cid in comps}
    promotions=[]
    ordered=sorted(((mid,m) for mid,m in matches.items() if m.get("status","valid")=="valid"),
                   key=lambda x:(x[1]["date"],x[1]["time"],x[1].get("created_at",""),x[0]))
    for mid,m in ordered:
        a,b=m["competitor_a"],m["competitor_b"]
        if a not in state or b not in state: raise ValueError("試合が未登録の競技者を参照しています")
        sa,sb=state[a],state[b]; ra,rb=sa["rank"],sb["rank"]
        result="a_win" if m["score_a"]>m["score_b"] else "b_win" if m["score_b"]>m["score_a"] else "draw"
        if result=="draw": raise ValueError("試合結果が同点です")
        pa=award(ra,rb,"win" if result=="a_win" else "loss")
        pb=award(rb,ra,"win" if result=="b_win" else "loss")
        m.update(rank_a_at_start=ra,rank_b_at_start=rb,points_a=pa,points_b=pb,result=result)
        for cid,gain in ((a,pa),(b,pb)):
            s=state[cid]; before=s["rank"]; s["points"]+=gain
            s["streak"]=s["streak"]+1 if gain==0 else 0
            if s["streak"]>=5:
                if s["rank"]>0:
                    old=s["rank"]; s["rank"]-=1
                    s["next"]=s["points"]+(LIMITS[old]-LIMITS[old-1]); s["mode"]=True
                s["streak"]=0
            while s["rank"]<10 and s["points"]>=s["next"]:
                s["rank"]+=1; promotions.append((cid,s["rank"],mid))
                if s["rank"]<10:
                    gap=LIMITS[s["rank"]+1]-LIMITS[s["rank"]]
                    s["next"]=s["points"]+gap if s["mode"] else LIMITS[s["rank"]+1]
                else: s["next"]=None
            if before!=s["rank"]:
                s["history"].append({"match_id":mid,"date":m["date"],"from":before,"to":s["rank"],"points":s["points"]})
    attained={}
    for cid,rank,mid in promotions: attained.setdefault((cid,rank),[]).append(mid)
    existing={(c["competitor_id"],c["rank"]):k for k,c in certs.items()}
    for (cid,rank),mids in attained.items():
        if (cid,rank) not in existing:
            n=meta["next_certificate"]; meta["next_certificate"]+=1
            certid=f"CKF-C-{n:06d}"
            first=sorted(mids,key=lambda mid:(matches[mid]["date"],matches[mid]["time"],matches[mid].get("created_at",""),mid))[0]
            certs[certid]={"certificate_id":certid,"competitor_id":cid,"rank":rank,"rank_name":RANKS[rank],
                "source_match_id":first,"date":matches[first]["date"],"status":"valid"}
    for cert in certs.values():
        cert["status"]="valid" if (cert["competitor_id"],cert["rank"]) in attained else "invalid"
    for cid,s in state.items():
        comps[cid].update(rank=s["rank"],rank_name=RANKS[s["rank"]],points=s["points"],
            zero_streak=s["streak"],next_promotion_at=s["next"],promotion_mode=s["mode"],rank_history=s["history"])
    return matches,certs

def validate():
    comps=load("competitors.json",{}); matches=load("matches.json",{}); certs=load("certificates.json",{}); meta=load("meta.json",{})
    for cid,c in comps.items():
        assert cid==c["competitor_id"] and 0<=c["rank"]<=10 and c["rank_name"]==RANKS[c["rank"]]
    for mid,m in matches.items():
        assert mid==m["match_id"] and m["status"] in ("valid","cancelled")
        if m["status"]=="valid":
            assert m["competitor_a"] in comps and m["competitor_b"] in comps and len(m["rounds"])==5
            assert all(len(p)==2 and sum(p)==9 and all(type(x)==int and 0<=x<=9 for x in p) for p in m["rounds"])
            assert sum(p[0] for p in m["rounds"])==m["score_a"] and sum(p[1] for p in m["rounds"])==m["score_b"]
            assert m["score_a"]!=m["score_b"]
    rc,rm,rr=copy.deepcopy(comps),copy.deepcopy(matches),copy.deepcopy(certs)
    replay(rc,rm,rr,copy.deepcopy(meta))
    for cid,c in comps.items():
        for k in ("rank","rank_name","points","zero_streak","next_promotion_at","promotion_mode","rank_history"):
            assert c.get(k)==rc[cid].get(k),f"{cid}:{k}"
    for mid,m in matches.items():
        if m["status"]=="valid":
            for k in ("rank_a_at_start","rank_b_at_start","points_a","points_b","result"): assert m.get(k)==rm[mid].get(k),f"{mid}:{k}"
    for certid,c in certs.items(): assert certid==c["certificate_id"] and c["competitor_id"] in comps and c["status"] in ("valid","invalid")
    for certid,c in certs.items(): assert c.get("status")==rr.get(certid,{}).get("status"),f"{certid}: certificate status"
    assert meta.get("schema_version")==1
    print("CKF data validation passed")

def git_commit(issue_no):
    subprocess.run(["git","config","user.name","github-actions[bot]"],check=True)
    subprocess.run(["git","config","user.email","41898282+github-actions[bot]@users.noreply.github.com"],check=True)
    subprocess.run(["git","add","data"],check=True)
    if subprocess.run(["git","diff","--cached","--quiet"]).returncode==0: return
    subprocess.run(["git","commit","-m",f"Process CKF submission #{issue_no}"],check=True)
    subprocess.run(["git","push","origin","HEAD:main"],check=True)

def notify(number,message,accepted):
    api("POST",f"/repos/{REPO}/issues/{number}/comments",{"body":("**受付完了**\n\n" if accepted else "**受付不受理**\n\n")+message})
    api("PATCH",f"/repos/{REPO}/issues/{number}",{"state":"closed","state_reason":"completed" if accepted else "not_planned"})

def process(number):
    issue=api("GET",f"/repos/{REPO}/issues/{number}")
    if not issue.get("title","").startswith("[CKF]"): return
    processed=load("processed.json",{})
    key=str(number)
    if key in processed:
        rec=processed[key]
        if not rec.get("notified"):
            notify(number,rec["message"],rec["status"]=="accepted")
            rec["notified"]=True; save("processed.json",processed); git_commit(number)
        return
    f=fields(issue.get("body","")); comps=load("competitors.json",{}); matches=load("matches.json",{})
    certs=load("certificates.json",{}); meta=load("meta.json",{})
    author=issue.get("user") or {}; actor=str(author.get("id","")); login=author.get("login","")
    now=datetime.now(timezone.utc).isoformat()
    try:
        if "氏名" in f and "競技者番号" not in f:
            name=need(f,"氏名").strip()
            norm=normalize_name(name)
            if not name or len(name)>80 or any(normalize_name(c["name"])==norm for c in comps.values()):
                raise ValueError("氏名が空欄・長すぎるか、同名の競技者が登録済みです")
            cid=f"CKF-P-{meta['next_competitor']:06d}"; meta["next_competitor"]+=1
            comps[cid]={"competitor_id":cid,"name":name,"registered_at":now,"organizer_id":actor,"organizer_login":login,"rank":0,"rank_name":"零段","points":0,"zero_streak":0,"next_promotion_at":20,"promotion_mode":False,"rank_history":[]}
            event={"type":"competitor_registered","competitor_id":cid}
            message=f"競技者番号：**{cid}**\n氏名：**{name}**"
        elif "競技者番号" in f and "新しい氏名" in f:
            cid=need(f,"競技者番号")
            if cid not in comps: raise ValueError("競技者番号が登録されていません")
            original_organizer=comps[cid].get("organizer_id")
            if not original_organizer:
                registration=next((e for e in load("events.json",[])
                                   if e.get("type")=="competitor_registered" and e.get("competitor_id")==cid),None)
                original_organizer=str(registration.get("actor_id","")) if registration else ""
            if not original_organizer or original_organizer!=actor:
                raise ValueError("競技者情報を訂正できるのは、登録時の主催者本人だけです")
            name=need(f,"新しい氏名").strip()
            if not name or len(name)>80: raise ValueError("氏名は1〜80文字です")
            if any(k!=cid and normalize_name(c["name"])==normalize_name(name) for k,c in comps.items()): raise ValueError("同じ氏名の競技者が既に登録されています")
            old=comps[cid]["name"]; comps[cid]["name"]=name
            comps[cid].setdefault("corrections",[]).append({"old":old,"new":name,"reason":need(f,"訂正理由"),"issue":number,"actor":login,"at":now})
            event={"type":"competitor_corrected","competitor_id":cid}
            message=f"競技者 **{cid}** の氏名を **{old}** から **{name}** に訂正しました。"
        elif "競技者Aの番号" in f:
            m=make_match(f,comps)
            for old in matches.values():
                if old.get("status")=="valid" and old["date"]==m["date"] and old["time"]==m["time"] and ({old["competitor_a"],old["competitor_b"]}&{m["competitor_a"],m["competitor_b"]}):
                    raise ValueError("同一競技者による同時刻の試合が登録済みです")
            mid=f"CKF-M-{meta['next_match']:06d}"; meta["next_match"]+=1
            m.update(match_id=mid,status="valid",organizer_id=actor,organizer_login=login,issue=number,created_at=now,corrections=[])
            matches[mid]=m; event={"type":"match_registered","match_id":mid}
            message=f"試合番号：**{mid}**\n勝者：**{m['winner']}**\n得点：**{m['score_a']} - {m['score_b']}**"
        elif "対象試合番号" in f:
            mid=need(f,"対象試合番号")
            if mid not in matches: raise ValueError("試合番号が存在しません")
            m=matches[mid]
            if str(m.get("organizer_id"))!=actor: raise ValueError("試合を訂正できるのは元の報告者本人だけです")
            action=need(f,"処理").lstrip("-• ").strip(); reason=need(f,"訂正理由")
            if m.get("status")!="valid": raise ValueError("取消済みの試合は訂正・取消できません")
            before=correction_snapshot(m)
            if action=="取消": m["status"]="cancelled"
            elif action=="訂正":
                nf=dict(f); nf["競技者Aの番号"]=m["competitor_a"]; nf["競技者Bの番号"]=m["competitor_b"]
                new=make_match(nf,comps,m["competitor_a"],m["competitor_b"],m)
                for other_id,other in matches.items():
                    if other_id!=mid and other.get("status")=="valid" and other["date"]==new["date"] and other["time"]==new["time"] and ({other["competitor_a"],other["competitor_b"]}&{m["competitor_a"],m["competitor_b"]}):
                        raise ValueError("訂正後の日時に同じ競技者の試合が登録済みです")
                for k,v in new.items(): m[k]=v
            else: raise ValueError("処理は訂正または取消を選択してください")
            m.setdefault("corrections",[]).append({"before":before,"reason":reason,"issue":number,"actor":login,"at":now})
            event={"type":"match_"+("cancelled" if action=="取消" else "corrected"),"match_id":mid}
            message=f"試合 **{mid}** を{action}しました。全試合の段位・ポイントを再計算しました。"
        else: raise ValueError("CKFの受付フォームではありません")
        old_ranks={cid:c.get("rank",0) for cid,c in comps.items()}
        matches,certs=replay(comps,matches,certs,meta)
        ev=load("events.json",[])
        for cid,c in comps.items():
            if old_ranks.get(cid,0)!=c["rank"]:
                ev.append({"type":"rank_changed","competitor_id":cid,"from":old_ranks.get(cid,0),"to":c["rank"],"issue":number,"at":now})
        ev.append({"at":now,"issue":number,"actor_id":actor,"actor_login":login,**event})
        save("events.json",ev); save("competitors.json",comps); save("matches.json",matches)
        save("certificates.json",certs); save("meta.json",meta)
        processed[key]={"status":"accepted","message":message,"notified":False,"at":now}
        save("processed.json",processed); validate(); git_commit(number)
        notify(number,message,True)
        processed[key]["notified"]=True; save("processed.json",processed); git_commit(number)
    except ValueError as e:
        processed[key]={"status":"rejected","message":str(e)+"\n入力内容を確認し、新しいフォームを提出してください。","notified":False,"at":now}
        save("processed.json",processed); git_commit(number)
        notify(number,processed[key]["message"],False)
        processed[key]["notified"]=True; save("processed.json",processed); git_commit(number)

def reconcile():
    page=1; pending=[]
    while True:
        issues=api("GET",f"/repos/{REPO}/issues?state=open&per_page=100&page={page}&sort=created&direction=asc")
        if not issues: break
        pending.extend(issue for issue in issues
                       if "pull_request" not in issue and issue.get("title","").startswith("[CKF]"))
        if len(issues)<100: break
        page+=1
    failures=[]
    for issue in ordered_issues(pending):
        try: process(issue["number"])
        except Exception as exc:
            failures.append((issue["number"],repr(exc)))
            print(f"ERROR processing issue #{issue['number']}: {exc}",file=sys.stderr)
    if failures: raise RuntimeError("再照合で処理できないIssueがあります: "+", ".join(f"#{n}" for n,_ in failures))

def page(title,body):
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)} | 算取かるた連盟</title><style>:root{{--n:#14243a;--g:#b69a61;--p:#f6f5f1;--l:#e2e0d8}}*{{box-sizing:border-box}}body{{margin:0;background:var(--p);color:#202a36;font:16px/1.8 sans-serif}}header,footer{{background:var(--n);color:white;padding:18px max(20px,calc((100% - 1000px)/2))}}a{{color:var(--n)}}main{{max-width:1000px;margin:auto;padding:45px 22px 75px}}h1,h2{{color:var(--n)}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}}.card{{background:white;border:1px solid var(--l);padding:18px}}table{{border-collapse:collapse;width:100%;background:white}}td,th{{padding:10px;border-bottom:1px solid var(--l);text-align:left}}.muted{{color:#687587}}.button{{display:inline-block;background:var(--n);color:white;padding:9px 14px;text-decoration:none;margin:4px}}</style><header><a style="color:white" href="/">算取かるた</a>　<a style="color:white" href="/rule/">競技規則</a></header><main>{body}</main><footer>算取かるた連盟 · Calculation-Karuta Federation</footer></html>'''

def build():
    import shutil
    import qrcode
    from qrcode.image.svg import SvgPathImage
    out=ROOT/"_site"
    if out.exists(): shutil.rmtree(out)
    out.mkdir()
    shutil.copy2(ROOT/"index.html",out/"index.html")
    shutil.copytree(ROOT/"rule",out/"rule")
    comps=load("competitors.json",{}); matches=load("matches.json",{}); certs=load("certificates.json",{})
    index=(out/"index.html").read_text(encoding="utf-8")
    nav='<section><h2>連盟システム</h2><div class="grid"><p><a href="/competitors/">競技者一覧</a></p><p><a href="/matches/">試合記録</a></p><p><a href="/ranks/">段位一覧</a></p><p><a href="/certificates/">証明書照会</a></p><p><a href="/organizers/">主催者向け</a></p></div></section>'
    if "連盟システム" not in index: index=index.replace("</main>",nav+"</main>")
    (out/"index.html").write_text(index,encoding="utf-8")
    (out/"data").mkdir()
    for n in ("competitors.json","matches.json","certificates.json","meta.json"): shutil.copy2(ROOT/"data"/n,out/"data"/n)
    def write(path,content):
        p=out/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding="utf-8")
    rows=[]
    for cid,c in sorted(comps.items()):
        rows.append(f'<tr><td><a href="/competitors/{cid}/">{cid}</a></td><td>{html.escape(c["name"])}</td><td>{c["rank_name"]}</td><td>{c["points"]}</td></tr>')
        hist="".join(f'<tr><td>{h["date"]}</td><td>{RANKS[h["from"]]} → {RANKS[h["to"]]}</td></tr>' for h in c.get("rank_history",[]))
        detail=f'<h1>{html.escape(c["name"])}</h1><p class="muted">{cid}</p><div class="grid"><div class="card"><h2>{c["rank_name"]}</h2>現在の段位</div><div class="card"><h2>{c["points"]}</h2>累積ポイント</div></div><h2>段位履歴</h2><table><tr><th>日付</th><th>変更</th></tr>{hist}</table>'
        write(f"competitors/{cid}/index.html",page(c["name"],detail))
    write("competitors/index.html",page("競技者一覧",f'<h1>競技者一覧</h1><table><tr><th>番号</th><th>氏名</th><th>段位</th><th>累積ポイント</th></tr>{"".join(rows) or "<tr><td colspan=4>登録競技者はいません。</td></tr>"}</table>'))
    mrows=[]
    for mid,m in sorted(matches.items()):
        if m["status"]!="valid": continue
        mrows.append(f'<tr><td><a href="/matches/{mid}/">{mid}</a></td><td>{m["date"]} {m["time"]} JST</td><td>{m["competitor_a"]}</td><td>{m["competitor_b"]}</td><td>{m["score_a"]} - {m["score_b"]}</td></tr>')
        rounds="".join(f'<tr><td>{i}</td><td>{x[0]}</td><td>{x[1]}</td></tr>' for i,x in enumerate(m["rounds"],1))
        detail=f'<h1>{mid}</h1><p>{m["date"]} {m["time"]} JST · {html.escape(m["venue"])}</p><div class="grid"><div class="card">{m["competitor_a"]}<h2>{m["score_a"]}</h2>獲得ポイント {m.get("points_a",0)}</div><div class="card">{m["competitor_b"]}<h2>{m["score_b"]}</h2>獲得ポイント {m.get("points_b",0)}</div></div><h2>各戦の結果</h2><table><tr><th>戦</th><th>A</th><th>B</th></tr>{rounds}</table><p>主催者：{html.escape(m.get("organizer_login",""))}</p>'
        write(f"matches/{mid}/index.html",page(mid,detail))
    write("matches/index.html",page("試合記録",f'<h1>試合記録</h1><table><tr><th>番号</th><th>日時</th><th>競技者A</th><th>競技者B</th><th>得点</th></tr>{"".join(mrows) or "<tr><td colspan=5>試合記録はありません。</td></tr>"}</table>'))
    rankrows=[]
    for r in range(10,-1,-1):
        names="、".join(f'<a href="/competitors/{cid}/">{html.escape(c["name"])}</a>' for cid,c in sorted(comps.items()) if c["rank"]==r) or "該当者なし"
        rankrows.append(f'<tr><td>{RANKS[r]}</td><td>{names}</td></tr>')
    write("ranks/index.html",page("段位一覧",f'<h1>段位一覧</h1><table><tr><th>段位</th><th>競技者</th></tr>{"".join(rankrows)}</table>'))
    certrows=[]
    for certid,c in sorted(certs.items()):
        person=comps[c["competitor_id"]]["name"]; status="有効" if c["status"]=="valid" else "無効"
        certrows.append(f'<tr><td><a href="/certificates/{certid}/">{certid}</a></td><td>{html.escape(person)}</td><td>{c["rank_name"]}</td><td>{c["date"]}</td><td>{status}</td></tr>')
        qr=qrcode.QRCode(box_size=5,border=2); qr.add_data(f"{BASE}/certificates/{certid}/"); qr.make(fit=True)
        qp=out/"certificates"/certid/"qr.svg"; qp.parent.mkdir(parents=True,exist_ok=True)
        qr.make_image(image_factory=SvgPathImage).save(str(qp))
        write(f"certificates/{certid}/index.html",page(certid,f'<h1>段位証明書</h1><div class="card"><h2>{c["rank_name"]}</h2><h2>{html.escape(person)}</h2><p>競技者番号：{c["competitor_id"]}</p><p>取得日：{c["date"]}</p><p>証明書番号：{certid}</p><p>発行者：算取かるた連盟</p><p>状態：{status}</p><img src="qr.svg" alt="証明書照会用QRコード" width="150"><p>オンライン照会ページです。印刷機能からPDF保存できます。</p></div>'))
    write("certificates/index.html",page("証明書照会",f'<h1>段位証明書照会</h1><table><tr><th>番号</th><th>氏名</th><th>段位</th><th>取得日</th><th>状態</th></tr>{"".join(certrows) or "<tr><td colspan=5>証明書はありません。</td></tr>"}</table>'))
    forms=[("competitor-registration.yml","競技者登録"),("competitor-correction.yml","競技者情報訂正"),("match-report.yml","試合成績報告"),("match-correction.yml","試合成績訂正・取消")]
    links="".join(f'<p><a class="button" href="https://github.com/{REPO}/issues/new?template={f}">{label}</a></p>' for f,label in forms)
    write("organizers/index.html",page("主催者向け",f'<h1>主催者向け</h1><p>GitHubアカウントでログインして各フォームを提出してください。事前登録・入会は不要です。</p><p>提出内容、氏名、主催者のGitHubユーザー名は公開されます。パスワードや秘密情報は入力しないでください。</p>{links}'))
    print("Pages site built")

def self_test():
    assert award(2,0,"win")==1 and award(2,4,"win")==5
    c={"x":{"competitor_id":"x","name":"X"},"y":{"competitor_id":"y","name":"Y"}}
    m={}
    for i in range(7):
        mid=f"m{i+1:02d}";m[mid]={"match_id":mid,"date":f"2026-01-{i+1:02d}","time":"12:00","competitor_a":"x","competitor_b":"y","score_a":30,"score_b":15,"rounds":[[6,3]]*5,"status":"valid"}
    for i in range(5):
        mid=f"m{i+8:02d}";m[mid]={"match_id":mid,"date":f"2026-01-{i+8:02d}","time":"12:00","competitor_a":"x","competitor_b":"y","score_a":15,"score_b":30,"rounds":[[3,6]]*5,"status":"valid"}
    replay(c,m,{},{"next_certificate":1})
    assert c["x"]["rank"]==0 and c["x"]["points"]==21 and c["x"]["next_promotion_at"]==41
    base={"date":"2026-02-01","time":"13:00","venue":"Test venue","rounds":[[6,3],[5,4],[7,2],[4,5],[8,1]]}
    partial={"開催日":"","開始時刻":"","開催地":"","第2戦・Aの取得枚数":"6","第2戦・Bの取得枚数":"3"}
    corrected=make_match(partial,{"x":{},"y":{}},"x","y",base)
    assert corrected["date"]==base["date"] and corrected["time"]==base["time"]
    assert corrected["venue"]==base["venue"] and corrected["rounds"][1]==[6,3]
    assert corrected["rounds"][0]==base["rounds"][0]
    blank_fields=fields("### 開催日\n_No response_\n### 開始時刻\n_No response_\n### 開催地\n_No response_")
    assert blank_fields=={"開催日":"","開始時刻":"","開催地":""}
    no_response={k:"_No response_" for k in ("開催日","開始時刻","開催地")}
    no_response.update({f"第{i}戦・{side}の取得枚数":"_No response_" for i in range(1,6) for side in ("A","B")})
    preserved=make_match(no_response,{"x":{},"y":{}},"x","y",base)
    assert preserved["date"]==base["date"] and preserved["time"]==base["time"] and preserved["venue"]==base["venue"]
    assert preserved["rounds"]==base["rounds"]
    try:
        make_match({**no_response,"開催日":"2026-2-1"},{"x":{},"y":{}},"x","y",base)
        raise AssertionError("non-zero-padded date was accepted")
    except ValueError: pass
    snap=correction_snapshot({"match_id":"m","corrections":[{"before":{"old":1}}],"venue":"A"})
    assert "corrections" not in snap and snap["venue"]=="A"
    assert [x["number"] for x in ordered_issues([{"number":9},{"number":2},{"number":5}])]==[2,5,9]
    print("CKF self-tests passed")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("command",choices=["process","reconcile","validate","build","test"]);p.add_argument("number",nargs="?");a=p.parse_args()
    if a.command=="process": process(int(a.number))
    elif a.command=="reconcile": reconcile()
    elif a.command=="validate": validate()
    elif a.command=="build": build()
    else: self_test()
