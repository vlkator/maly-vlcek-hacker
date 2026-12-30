"""Build docs/demo.html: the game with canned demo answers, playable without a server."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills/maly-vlcek-hacker/scripts"))
sys.dont_write_bytecode = True
import scanner as sc  # noqa: E402
import vlcek_hacker as wb  # noqa: E402

scan = sc.DemoScanner()
scan.choose_shots(sc.MAX_SHOTS)
info, plan = dict(scan.info(), version=wb.VERSION), list(scan.plan.values())
shots = {}
for c in plan:
    res, wire = scan.recorded(scan.shoot, c["id"])
    shots[c["id"]] = {"result": res, "score": scan.score(), "wire": wire}
devices = scan.discover()
for c in devices:
    res, wire = scan.recorded(scan.shoot, c["id"])
    shots[c["id"]] = {"result": res, "score": scan.score(), "wire": wire}
report = wb.build_report(scan)
data = {"hello": info, "start": {"plan": plan}, "discover": {"plan": devices, "wire": []}, "access": scan.access(), "report": report, "shots": shots}
html = (ROOT / "skills/maly-vlcek-hacker/assets/game.html").read_text("utf-8")
start, end = html.index("async function api("), html.index("const el=(tag")
fake = ("const DEMO=%s,PENALTY=%s;let demoShots=%d,demoDone=[];\n" % (
    json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"), json.dumps(sc.PENALTY), sc.BASIC_SHOTS) + '''\
const demoScore=()=>Math.max(0,100-demoDone.reduce((n,r)=>n+PENALTY[r.severity],0));
async function api(action,data){
  await new Promise(r=>setTimeout(r,action==="discover"?1500:180));const x=structuredClone(action==="shoot"?DEMO.shots[data.id]:DEMO[action]||{});
  if(action==="start"){demoShots=data.shots;demoDone=[];const n={};x.plan=x.plan.filter(c=>(n[c.level]=(n[c.level]||0)+1)<=demoShots)}
  if(action==="shoot"){demoDone.push(x.result);x.score=demoScore()}
  if(action==="report"&&demoDone.length){const ids=demoDone.map(r=>r.id),s=demoScore();
    Object.assign(x,{results:x.results.filter(r=>ids.includes(r.id)),score:s,grade:s>=95?"A":s>=85?"B":s>=70?"C":s>=50?"D":"F",shots:demoShots,short:demoShots<7,tested:ids.length,planned:ids.length})}
  return x}
''')
html = html[:start] + fake + html[end:]
html = html.replace("</title>", '</title>\n<meta name="claude:search" content="A pixel-art browser game about home Wi-Fi security. '
                    'A small hacker bangs Enter and fires commands at a router; shots bounce off the firewall or fly through. '
                    'Five levels with a boss. This demo uses a made-up network and sends nothing. In Czech and English.">', 1)
(ROOT / "docs/demo.html").write_text(html, "utf-8")

if "DEMO.shots" not in html or "fetch(" in html:
    sys.exit("docs/demo.html still needs the server")
