#!/usr/bin/env python3
"""Persistent local Qwen controller. Agent API traffic is exclusively through agent-tty batch files."""
import json, os, pathlib, subprocess, time, urllib.request, urllib.error, uuid, sys
ROOT=pathlib.Path.home()/".local/share/Mindustry/mods/mlogly-agent"
LOG=ROOT/"ai-controller.log"; STOP=ROOT/"ai-controller.stop"; PID=ROOT/"ai-controller.pid"
MODEL=os.getenv("MLOGLY_MODEL","qwen3.5:4b"); OLLAMA=os.getenv("OLLAMA_HOST","http://127.0.0.1:11434")
OPS=pathlib.Path("/tmp/ops.txt"); SUMMARY_SECONDS=15
ALLOWED={"build.queue.add","build.queue.list","resources.core","player.list","world.query.blocksInRadius","worker.register","worker.pause","worker.resume","worker.stop","worker.remove","worker.report","worker.list","plan.list","plan.get","plan.restore","plan.pause","plan.resume","plan.activate"}
SYSTEM='''You control a Mindustry base through Mlogly. Return ONLY JSON: {"reason":"...","actions":[{"op":"...","payload":{}}],"workerReports":[{"id":"...","status":"...","detail":"..."}]}. Never send chat. Never use admin, server, processor source, direct world edits, or any operation outside the allowlist. In survival use build.queue.add only. Keep actions bounded to at most 8 blocks per cycle. Use event urgency to prioritize defense. Workers are named persistent tasks; do not create duplicates. If data is insufficient, return no actions and explain why.'''
def log(msg):
 ROOT.mkdir(parents=True,exist_ok=True)
 with LOG.open("a",encoding="utf-8") as f:f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S%z')}] {msg}\n")
def tty(lines):
 OPS.write_text("\n".join(lines)+"\n",encoding="utf-8")
 p=subprocess.run(["bash","-lc","agent-tty --batch < /tmp/ops.txt"],capture_output=True,text=True,timeout=25)
 results=[]
 for line in p.stdout.splitlines():
  try: results.append(json.loads(line))
  except json.JSONDecodeError: pass
 if p.returncode not in (0,1): raise RuntimeError("agent-tty unavailable: "+(p.stderr.strip()[:300] or str(p.returncode)))
 return results

def infer(context):
 body=json.dumps({"model":MODEL,"stream":False,"format":"json","messages":[{"role":"system","content":SYSTEM},{"role":"user","content":json.dumps(context,ensure_ascii=False)}]},ensure_ascii=False).encode()
 req=urllib.request.Request(OLLAMA+"/api/chat",data=body,headers={"Content-Type":"application/json"})
 with urllib.request.urlopen(req,timeout=90) as r: data=json.loads(r.read())
 return json.loads(data.get("message",{}).get("content","{}"))

def main():
 ROOT.mkdir(parents=True,exist_ok=True); STOP.unlink(missing_ok=True); PID.write_text(str(os.getpid()))
 last_summary=0; last_state={}; failures=0
 log("START model="+MODEL)
 try:
  while not STOP.exists():
   try:
    rows=tty(['raw event.feed.poll {"limit":64}','raw event.feed.summary {"intervalMs":15000}','raw resources.core {}','raw player.list {}','raw worker.list {}','raw plan.list {}'])
    payload=[x.get("payload",{}) for x in rows if x.get("status")=="ok"]
    context={"events":payload[0].get("events",[]) if payload else [],"summary":payload[1].get("summary") if len(payload)>1 else None,"resources":payload[2] if len(payload)>2 else {},"players":payload[3] if len(payload)>3 else {},"workers":payload[4] if len(payload)>4 else {},"plans":payload[5] if len(payload)>5 else {},"lastState":last_state}
    urgent=any(e.get("priority")=="high" for e in context["events"])
    if context["events"] or time.time()-last_summary>=SUMMARY_SECONDS:
     answer=infer(context); last_state={"reason":str(answer.get("reason",""))[:500]}
     actions=answer.get("actions",[])
     for action in actions[:8]:
      op=action.get("op"); data=action.get("payload",{})
      if op not in ALLOWED: log("REJECT op="+str(op)); continue
      if op=="build.queue.add":
       plans=data.get("plans",[])
       if not isinstance(plans,list) or not plans or len(plans)>8: log("REJECT build batch size"); continue
       if any(not isinstance(b,dict) or not isinstance(b.get("x"),int) or not isinstance(b.get("y"),int) or not isinstance(b.get("type"),str) for b in plans): log("REJECT malformed build plan"); continue
      line="raw "+op+" "+json.dumps(data,separators=(",",":"))
      result=tty([line]); log("ACTION op="+op+" status="+str(result[0].get("status") if result else "missing"))
     for report in answer.get("workerReports",[])[:8]:
      if isinstance(report,dict) and isinstance(report.get("id"),str):
       tty(["raw worker.report "+json.dumps({"id":report["id"],"status":str(report.get("status","update"))[:64],"detail":str(report.get("detail",""))[:1500]},separators=(",",":"))])
     last_summary=time.time(); log("INFERENCE events="+str(len(context["events"]))+" actions="+str(min(8,len(actions))))
    failures=0
    time.sleep(0.25 if urgent else 1.0)
   except Exception as e:
    failures+=1; log("ERROR "+type(e).__name__+": "+str(e)[:400]); time.sleep(min(30,2**min(failures,5)))
 finally:
  PID.unlink(missing_ok=True); log("STOP")
if __name__=="__main__": main()
