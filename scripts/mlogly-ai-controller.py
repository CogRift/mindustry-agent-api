#!/usr/bin/env python3
"""Persistent local Qwen controller. Agent API traffic is exclusively through agent-tty batch files."""
import json, os, pathlib, subprocess, time, threading, urllib.request, urllib.error, uuid, sys, re, concurrent.futures
ROOT=pathlib.Path.home()/".local/share/Mindustry/mods/mlogly-agent"
LOG=ROOT/"ai-controller.log"; STOP=ROOT/"ai-controller.stop"; PID=ROOT/"ai-controller.pid"; MEMORY_FILE=ROOT/"ai-memory.json"; SNAPSHOT_FILE=ROOT/"snapshot-cursor.json"
MODEL=os.getenv("MLOGLY_MODEL","qwen3.5:4b"); OLLAMA=os.getenv("OLLAMA_HOST","http://127.0.0.1:11435")
OPS=pathlib.Path("/tmp/ops.txt"); SUMMARY_SECONDS=15; SNAPSHOT_SECONDS=8; SERVER_CHECK_SECONDS=60; API_MIN_INTERVAL=1.05; LAST_API_CALL=0.0; API_LOCK=threading.RLock()
TARGET_SERVER_ID="31.76.108.228:6003"; AGENT_PLAYER_NAME="MloglyAgent"; SERVER_SESSION_FILE=ROOT/"server-session.json"
ALLOWED={"build.queue.add","build.queue.list","resources.core","player.list","world.query.blocksInRadius","worker.register","worker.pause","worker.resume","worker.stop","worker.remove","worker.report","worker.list","plan.list","plan.get","plan.save","plan.restore","plan.pause","plan.resume","plan.activate","chat.send"}
SYSTEM='''Primary goal: develop and maintain a safe, productive Mindustry base on the selected server. Every cycle inspect core resources, nearby ore, existing defenses, active plans, build queue, worker findings and recent events; choose a concrete safe next step rather than waiting for events. You are the persistent Mindustry agent controlled by Mlogly. You are an action-taking game agent, not a passive narrator. Every cycle inspect supplied live events, current state, durable memory and runnable worker tasks. Return compact JSON only with exactly these fields: {"memory":"short durable state, decisions, open tasks and next step (max 600 chars)","actions":[{"op":"...","payload":{}}],"workerReports":[{"id":"...","status":"...","detail":"..."}]}. Use only supplied observations and allowlisted operations; never invent game events, players, blocks, coordinates or results. Choose a safe useful operation when state/task warrants it; do not wait for a player for read-only inspection, worker reports or named-plan storage. If MloglyAgent is absent, never submit build.queue.add or plan.restore. At most 4 actions and 8 blocks per build action. Never send chat; chat.send is prohibited. Never use admin, server lifecycle, processor source or direct world edits. In survival, construction must use build.queue.add. Do not duplicate persistent workers or delete stored plans. Return one workerReports entry for each runnable worker with its finding or blocked/waiting condition. Ignore resource snapshots and NOT_COLLECTED metadata as actionable events. If no safe operation is warranted, return actions:[] and explain why in memory.'''

OUTPUT_SCHEMA={
 "type":"object",
 "properties":{
  "memory":{"type":"string"},
  "actions":{"type":"array","items":{"type":"object","properties":{"op":{"type":"string"},"payload":{"type":"object"}},"required":["op","payload"]},"maxItems":4},
  "workerReports":{"type":"array","items":{"type":"object","properties":{"id":{"type":"string"},"status":{"type":"string"},"detail":{"type":"string"}},"required":["id","status","detail"]},"maxItems":3}
 },
 "required":["memory","actions","workerReports"]
}

API_UNREACHABLE=False
API_FAILURES=0
API_RETRY_AT=0.0
API_LAST_CLASS_LOG={}
PLAYER_RETRY_AFTER=0.0
PLAYER_UNAVAILABLE_LOGGED=False
SNAPSHOT_REBOOTSTRAPPING=False
ACTIONABLE_EVENT_CATEGORIES={"messages","blockChanges","attention","playerChanges","chat"}

class ApiUnavailable(RuntimeError): pass

def classify_api_error(code):
 if code in ("NETWORK_ERROR","TIMEOUT","CONNECTION_REFUSED"): return "api_unreachable"
 if code in ("PROVIDER_RESTARTED","SNAPSHOT_NOT_FOUND","BOOTSTRAP_REQUIRED","MISSING_SINCE"): return "rebootstrap"
 if code=="PLAYER_UNAVAILABLE": return "player_backoff"
 return "other"

def log(msg):
 ROOT.mkdir(parents=True,exist_ok=True)
 with LOG.open("a",encoding="utf-8") as f:f.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S%z')}] {msg}\n")
def log_classified(key,msg,interval=60):
 now=time.monotonic(); last=API_LAST_CLASS_LOG.get(key,0.0)
 if now-last>=interval:
  API_LAST_CLASS_LOG[key]=now; log("API_CLASS "+key+" "+msg)
def api_failure(detail):
 global API_FAILURES,API_UNREACHABLE,API_RETRY_AT
 API_FAILURES+=1
 delay=min(30.0,2.0**min(API_FAILURES,5))
 if API_FAILURES>=3:
  API_UNREACHABLE=True; API_RETRY_AT=time.monotonic()+10.0
  log_classified("API_UNREACHABLE",f"attempts={API_FAILURES} next_ping=10s detail={detail[:220]}",interval=3600)
 else:
  API_RETRY_AT=time.monotonic()+delay
  log_classified("CONNECTION_REFUSED",f"attempt={API_FAILURES} retry_in={delay:.0f}s detail={detail[:220]}")
def api_recovered():
 global API_FAILURES,API_UNREACHABLE,API_RETRY_AT
 was=API_UNREACHABLE
 API_FAILURES=0; API_UNREACHABLE=False; API_RETRY_AT=0.0
 if was: log("API_RECOVERED ping=alive")
def bootstrap_snapshot(reason):
 global snapshot_cursor,SNAPSHOT_REBOOTSTRAPPING
 if SNAPSHOT_REBOOTSTRAPPING: return snapshot_cursor
 SNAPSHOT_REBOOTSTRAPPING=True
 try:
  p=subprocess.run(["agent-tty","--idempotency-key","snapfull-"+uuid.uuid4().hex,"snapfull"],capture_output=True,text=True,timeout=35)
  data={}
  for line in reversed(p.stdout.splitlines()):
   try:
    candidate=json.loads(line)
    if isinstance(candidate,dict): data=candidate; break
   except json.JSONDecodeError: pass
  sid=data.get("snapshotId") or (data.get("payload") or {}).get("snapshotId")
  if p.returncode!=0 or not sid:
   detail=(p.stderr.strip()+" "+p.stdout.strip())[:400]
   if "NETWORK_ERROR" in detail or "Connection refused" in detail or "timed out" in detail.lower(): api_failure(detail)
   raise ApiUnavailable("snapfull failed: "+(detail or str(p.returncode)))
  snapshot_cursor=str(sid); save_json(SNAPSHOT_FILE,{"snapshotId":snapshot_cursor})
  log("API_REBOOTSTRAP reason="+str(reason)+" snapshot="+snapshot_cursor)
  return snapshot_cursor
 finally: SNAPSHOT_REBOOTSTRAPPING=False

def tty(lines,health_probe=False):
 with API_LOCK:
  return _tty_locked(lines,health_probe)

def _tty_locked(lines,health_probe=False):
 global LAST_API_CALL,PLAYER_RETRY_AFTER,PLAYER_UNAVAILABLE_LOGGED
 if API_UNREACHABLE and not health_probe: raise ApiUnavailable("API_UNREACHABLE; waiting for core.ping")
 if API_FAILURES and time.monotonic()<API_RETRY_AT and not health_probe: raise ApiUnavailable("API retry backoff active")
 delay=API_MIN_INTERVAL-(time.monotonic()-LAST_API_CALL)
 if delay>0: time.sleep(delay)
 OPS.write_text("\n".join(lines)+"\n",encoding="utf-8")
 p=subprocess.run(["agent-tty","--batch-file",str(OPS),"--no-auto-since","--auto-ack"],capture_output=True,text=True,timeout=90)
 LAST_API_CALL=time.monotonic()
 results=[]
 for line in p.stdout.splitlines():
  try: results.append(json.loads(line))
  except json.JSONDecodeError: pass
 errors=[x for x in results if x.get("status") in ("error","timeout")]
 network=next((x for x in errors if classify_api_error((x.get("error") or {}).get("code"))=="api_unreachable"),None)
 if network or (p.returncode==2 and not results):
  detail=str((network or {}).get("error",p.stderr.strip() or p.returncode))
  api_failure(detail); raise ApiUnavailable(detail)
 stale=next((x for x in errors if classify_api_error((x.get("error") or {}).get("code"))=="rebootstrap"),None)
 if stale:
  code=(stale.get("error") or {}).get("code","SNAPSHOT_NOT_FOUND")
  log_classified(code,"automatic agent-tty snapfull re-bootstrap",interval=60)
  bootstrap_snapshot(code)
 player_error=next((x for x in errors if classify_api_error((x.get("error") or {}).get("code"))=="player_backoff"),None)
 if player_error:
  PLAYER_RETRY_AFTER=time.monotonic()+15.0
  if not PLAYER_UNAVAILABLE_LOGGED:
   PLAYER_UNAVAILABLE_LOGGED=True
   log("API_CLASS PLAYER_UNAVAILABLE player-dependent operation deferred retry_in=15s")
 if health_probe:
  ok=any(x.get("status")=="ok" and (x.get("payload") or {}).get("alive") is True for x in results)
  if ok: api_recovered()
  else: api_failure("core.ping did not return alive=true")
 elif not errors:
  api_recovered()
 if p.returncode not in (0,1):
  raise RuntimeError("agent-tty batch failed: "+(p.stderr.strip()[:300] or str(p.returncode)))
 return results

def load_json(path, default):
 try: return json.loads(path.read_text(encoding="utf-8"))
 except (OSError,json.JSONDecodeError): return default
def save_json(path, value):
 tmp=path.with_suffix(path.suffix+".tmp")
 tmp.write_text(json.dumps(value,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
 tmp.replace(path)
def compact_value(value, limit=900):
 raw=json.dumps(value,ensure_ascii=False,separators=(",",":"))
 return value if len(raw)<=limit else raw[:limit]+"…"
def compact_event(event):
 data=event.get("data",{}) if isinstance(event,dict) else event
 try: raw=json.dumps(data,ensure_ascii=False,separators=(",",":"))
 except Exception: raw=str(data)
 return {"type":event.get("type","event") if isinstance(event,dict) else "event","data":raw[:320]}
def actionable_event(event):
 if not isinstance(event,dict): return False
 kind=str(event.get("type",""))
 if kind in ACTIONABLE_EVENT_CATEGORIES: return True
 if kind=="processorNotifications":
  data=event.get("data",{})
  return isinstance(data,dict) and str(data.get("status",""))!="NOT_COLLECTED"
 return False
def parse_model_output(content):
 raw=str(content or "").strip()
 try: value=json.loads(raw)
 except json.JSONDecodeError:
  start=raw.find("{"); end=raw.rfind("}")
  if start<0 or end<=start: raise RuntimeError("Qwen response contains no JSON object: "+raw[:500])
  try: value=json.loads(raw[start:end+1])
  except json.JSONDecodeError as e: raise RuntimeError("Qwen returned invalid JSON: "+str(e)+" output="+raw[:600])
 if not isinstance(value,dict): raise RuntimeError("Qwen JSON root is not an object")
 actions=value.get("actions",[])
 if isinstance(actions,str):
  try: actions=json.loads(actions)
  except json.JSONDecodeError as e: raise RuntimeError("Qwen actions field is not valid JSON: "+str(e))
 if isinstance(actions,dict): actions=[actions]
 if not isinstance(actions,list): raise RuntimeError("Qwen actions field is not an array")
 normalized=[]
 for item in actions:
  if not isinstance(item,dict): continue
  op=item.get("op",item.get("operation")); payload=item.get("payload",item.get("args",{}))
  if isinstance(op,str) and isinstance(payload,dict): normalized.append({"op":op,"payload":payload})
 reports=value.get("workerReports",[])
 if not isinstance(reports,list): reports=[]
 value["actions"]=normalized[:4]; value["workerReports"]=[r for r in reports if isinstance(r,dict)][:3]
 return value

def infer(context, system=SYSTEM):
 body=json.dumps({"model":MODEL,"stream":False,"format":OUTPUT_SCHEMA,"think":False,"keep_alive":-1,"options":{"num_predict":256,"temperature":0.1},"messages":[{"role":"system","content":system},{"role":"user","content":json.dumps(context,ensure_ascii=False)}]},ensure_ascii=False).encode()
 req=urllib.request.Request(OLLAMA+"/api/chat",data=body,headers={"Content-Type":"application/json"})
 try:
  with urllib.request.urlopen(req,timeout=90) as r: data=json.loads(r.read())
 except urllib.error.HTTPError as e:
  detail=e.read().decode("utf-8","replace")[:800]
  raise RuntimeError("Ollama HTTP "+str(e.code)+": "+detail)
 content=data.get("message",{}).get("content","{}")
 answer=parse_model_output(content)
 if not answer["actions"]:
  preview=str(content).replace("\n"," ")[:900]
  log("MODEL_RAW actions=0 chars="+str(len(str(content)))+" content="+preview)
 else:
  log("MODEL_PARSE actions="+str(len(answer["actions"]))+" reports="+str(len(answer["workerReports"])))
 return answer

def execute_actions(actions, label, allow_chat=False, allow_build=False):
 for action in actions[:8]:
  if not isinstance(action,dict): continue
  op=action.get("op"); data=action.get("payload",{})
  if op not in ALLOWED: log("REJECT "+label+" op="+str(op)); continue
  if op=="chat.send": log("REJECT "+label+" chat.send disabled until explicit chat policy is enabled"); continue
  if op in ("build.queue.add","plan.restore") and not allow_build:
   log_classified("PLAYER_ACTION_DEFERRED",label+" op="+str(op)+" requires live MloglyAgent player",interval=60); continue
  if op in ("build.queue.add","plan.restore") and time.monotonic()<PLAYER_RETRY_AFTER:
   log_classified("PLAYER_ACTION_BACKOFF",label+" op="+str(op)+" deferred for unavailable player",interval=60); continue
  if op=="build.queue.add":
   plans=data.get("plans",[])
   if not isinstance(plans,list) or not plans or len(plans)>8: log("REJECT "+label+" build batch size"); continue
   if any(not isinstance(b,dict) or not isinstance(b.get("x"),int) or not isinstance(b.get("y"),int) or not isinstance(b.get("type"),str) for b in plans): log("REJECT "+label+" malformed build plan"); continue
  result=tty(["raw "+op+" "+json.dumps(data,separators=(",",":"))])
  log("ACTION "+label+" op="+op+" status="+str(result[0].get("status") if result else "missing"))

def report_worker(worker_id, status, detail):
 payload={"id":worker_id,"status":str(status)[:64],"detail":str(detail)[:1500]}
 result=tty(["raw worker.report "+json.dumps(payload,separators=(",",":"))])
 ok=bool(result and result[0].get("status")=="ok")
 log("WORKER_REPORT id="+worker_id+" status="+str(result[0].get("status") if result else "missing"))
 return ok

def run_worker(worker, context):
 worker_id=str(worker.get("id","")); task=str(worker.get("task",""))
 if not worker_id or not task: return
 worker_context=dict(context); worker_context["activeWorker"]={"id":worker_id,"task":task,"priority":worker.get("priority"),"persistent":worker.get("persistent")}
 system=SYSTEM+"\nYou are the dedicated worker "+worker_id+". Execute only this assigned task: "+task+". Do not manage unrelated subsystems. Return a concise worker report even if no action is needed. Never duplicate another worker's task."
 try:
  answer=infer(worker_context,system)
  execute_actions(answer.get("actions",[]),"worker:"+worker_id,allow_build=any("MloglyAgent" in str(p.get("name","")) for p in context.get("players",{}).get("players",[])))
  reports=answer.get("workerReports",[])
  own=next((r for r in reports if isinstance(r,dict) and r.get("id")==worker_id),None)
  if own: report_worker(worker_id,own.get("status","tick"),own.get("detail",answer.get("reason","")))
  else: report_worker(worker_id,"tick",answer.get("reason","No change; task remains active."))
  return answer
 except Exception as e:
  detail=type(e).__name__+": "+str(e)[:400]
  try: report_worker(worker_id,"cycle-error",detail)
  except Exception as report_error: log("WORKER_REPORT_ERROR id="+worker_id+" "+type(report_error).__name__+": "+str(report_error)[:240])
  log("WORKER_CYCLE_ERROR id="+worker_id+" "+detail)
  raise

def select_runnable_worker(workers, cursor=0):
 candidates=[w for w in workers if isinstance(w,dict) and w.get("id") and w.get("task") and w.get("state")=="RUNNING"]
 candidates.sort(key=lambda w:(-int(w.get("priority",0)),str(w.get("id",""))))
 if not candidates: return None,0
 index=cursor % len(candidates)
 return candidates[index],(index+1)%len(candidates)

def ollama_keepalive(seconds):
 body=json.dumps({"model":MODEL,"prompt":"","stream":False,"keep_alive":seconds,"options":{"num_predict":1}}).encode()
 req=urllib.request.Request(OLLAMA+"/api/generate",data=body,headers={"Content-Type":"application/json"})
 with urllib.request.urlopen(req,timeout=90) as r: return json.loads(r.read())

def keepalive_background():
 try:
  ollama_keepalive(-1)
  log("MODEL_PINNED keep_alive=Forever")
 except Exception as e:
  log("MODEL_KEEPALIVE_ERROR "+type(e).__name__+": "+str(e)[:240])

def server_state():
 rows=tty(['raw servers.list {}'])
 payload=rows[0].get("payload",{}) if rows else {}
 servers=payload.get("servers",[])
 current=next((x for x in servers if x.get("id")=="current" and x.get("state")=="connected"),None)
 target=next((x for x in servers if x.get("id")==TARGET_SERVER_ID),None)
 marker=load_json(SERVER_SESSION_FILE,{})
 if current and marker.get("serverId")==TARGET_SERVER_ID:
  log("SERVER_CONNECTED name="+str(current.get("name"))+" players="+str(current.get("players"))+" id="+TARGET_SERVER_ID)
 elif target and target.get("state")=="online":
  if current or (marker.get("sessionId") and marker.get("serverId")!=TARGET_SERVER_ID):
   old=marker.get("sessionId")
   if not old:
    log("SERVER_SWITCH_BLOCKED current="+str(current.get("name"))+" reason=missing-session-id")
    return {"current":current,"target":target,"switch":"blocked"}
   leave={"op":"servers.leave","payload":{"sessionId":old},"meta":{"idempotencyKey":"leave-"+uuid.uuid4().hex}}
   result=tty([json.dumps(leave,separators=(",",":"))])
   log("SERVER_LEAVE status="+str(result[0].get("status") if result else "missing"))
   if not result or result[0].get("status")!="ok": return {"current":current,"target":target,"switch":"leave-failed"}
   time.sleep(2)
  join={"op":"servers.join","payload":{"id":TARGET_SERVER_ID,"asPlayerName":AGENT_PLAYER_NAME},"meta":{"idempotencyKey":"join-"+uuid.uuid4().hex}}
  joined=tty([json.dumps(join,separators=(",",":"))])
  result=joined[0] if joined else {}
  session_id=(result.get("payload") or {}).get("sessionId")
  if result.get("status")=="ok" and session_id:
   save_json(SERVER_SESSION_FILE,{"sessionId":session_id,"serverId":TARGET_SERVER_ID})
  log("SERVER_JOIN id="+TARGET_SERVER_ID+" status="+str(result.get("status"))+" payload="+str(result.get("payload",{}))[:300])
 else: log("SERVER_WAIT target="+TARGET_SERVER_ID+" state="+str(target.get("state") if target else "missing"))
 return {"catalogReady":payload.get("catalogReady"),"current":current or {},"target":target or {}}

def snapshot_tick(cursor):
 global snapshot_cursor
 payload={"categories":["messages","processorNotifications","blockChanges","attention","playerChanges","chat","resources"],"maxBlocks":1000,"maxMessages":100}
 if cursor: payload["since"]=cursor
 else: payload["includeFull"]=True
 rows=tty(["raw snapshot.create "+json.dumps(payload,separators=(",",":"))])
 result=rows[0] if rows else {}
 if result.get("status")=="ok":
  data=result.get("payload",{}); snapshot_cursor=data.get("snapshotId",cursor)
  return snapshot_cursor,data.get("deltas",{}),None
 code=(result.get("error") or {}).get("code","unknown")
 if code in ("PROVIDER_RESTARTED","SNAPSHOT_NOT_FOUND","BOOTSTRAP_REQUIRED","MISSING_SINCE"):
  return snapshot_cursor,{},None
 return cursor,{},code

def main():
 global API_UNREACHABLE,API_RETRY_AT,snapshot_cursor,PLAYER_UNAVAILABLE_LOGGED
 ROOT.mkdir(parents=True,exist_ok=True); STOP.unlink(missing_ok=True); PID.write_text(str(os.getpid()))
 last_snapshot=0; last_state=0; last_server_check=0; last_state_payload={}; failures=0; server_payload={}; inference_executor=concurrent.futures.ThreadPoolExecutor(max_workers=1); inference_future=None; worker_future=None; worker_id_active=None; worker_cursor=0; next_cycle_kind="worker"; pending_context=None; memory=load_json(MEMORY_FILE,{"summary":"Fresh start","openTasks":[],"nextStep":"Inspect game state","recentEvents":[],"recentChat":[],"pendingEvents":[],"pendingChat":[],"turn":0}); snapshot_cursor=load_json(SNAPSHOT_FILE,{}).get("snapshotId")
 log("START model="+MODEL+" gpu_endpoint="+OLLAMA+" keep_alive=forever_while_controller_active")
 try:
  server_payload={}; last_server_check=0.0
  try:
   server_payload=server_state()
   last_server_check=time.monotonic()
   log("STARTUP_SERVER_CHECK target="+TARGET_SERVER_ID+" complete")
  except Exception as e:
   log_classified("STARTUP_SERVER_SWITCH_PENDING",type(e).__name__+": "+str(e)[:240],interval=30)
  threading.Thread(target=keepalive_background,name="mlogly-model-keepalive",daemon=True).start()
  log("MODEL_KEEPALIVE_BACKGROUND started; controller loop is not blocked")
  try:
   snapshot_cursor=bootstrap_snapshot("controller-start")
  except ApiUnavailable as e:
   log_classified("STARTUP_API_UNAVAILABLE",str(e),interval=60)
   API_UNREACHABLE=True; API_RETRY_AT=time.monotonic()+10.0
  while not STOP.exists():
   try:
    now=time.monotonic()
    if API_UNREACHABLE:
     if now<API_RETRY_AT:
      time.sleep(min(2.0,max(0.25,API_RETRY_AT-now))); continue
     tty(["raw core.ping {}"],health_probe=True)
     if API_UNREACHABLE:
      API_RETRY_AT=time.monotonic()+10.0; time.sleep(1.0); continue
     snapshot_cursor=bootstrap_snapshot("api-recovered")
     last_snapshot=0; last_state=0; last_server_check=0
     continue
    if now-last_snapshot>=SNAPSHOT_SECONDS:
     snapshot_cursor,deltas,error=snapshot_tick(snapshot_cursor)
     if error=="SNAPSHOT_NOT_FOUND":
      snapshot_cursor=None; SNAPSHOT_FILE.unlink(missing_ok=True)
     elif error: log("SNAPSHOT_ERROR "+str(error))
     else:
      save_json(SNAPSHOT_FILE,{"snapshotId":snapshot_cursor})
      all_changes=[]
      for category,items in deltas.items():
       if isinstance(items,list): all_changes.extend({"type":category,"data":item} for item in items)
       elif items not in (None,[],{}): all_changes.append({"type":category,"data":items})
      added=[x for x in all_changes if actionable_event(x)]
      memory.setdefault("recentEvents",[]).extend(all_changes); memory["recentEvents"]=memory["recentEvents"][-160:]
      memory.setdefault("pendingEvents",[]).extend(added); memory["pendingEvents"]=memory["pendingEvents"][-80:]
      chats=deltas.get("chat",[]) if isinstance(deltas.get("chat",[]),list) else []
      memory.setdefault("recentChat",[]).extend(chats); memory["recentChat"]=memory["recentChat"][-80:]
      memory.setdefault("pendingChat",[]).extend(chats); memory["pendingChat"]=memory["pendingChat"][-30:]
      if added: memory["lastEventAt"]=int(time.time()*1000)
      save_json(MEMORY_FILE,memory)
      log("SNAPSHOT_DELTA id="+str(snapshot_cursor)+" changes="+str(len(added))+" chat="+str(len(chats))+" blocks="+str(len(deltas.get("blockChanges",[])) if isinstance(deltas.get("blockChanges"),list) else 0))
     last_snapshot=time.monotonic()
    events=tty(['raw event.feed.poll {"limit":64}'])
    event_payload=events[0].get("payload",{}) if events else {}
    urgent=any(e.get("priority")=="high" for e in event_payload.get("events",[]))
    if time.monotonic()-last_server_check>=SERVER_CHECK_SECONDS:
     server_payload=server_state(); last_server_check=time.monotonic()
    if worker_future is not None and worker_future.done():
     try:
      worker_future.result()
      log("WORKER_CYCLE_DONE id="+str(worker_id_active))
     except Exception as e:
      log("WORKER_CYCLE_FAILED id="+str(worker_id_active)+" "+type(e).__name__+": "+str(e)[:300])
     worker_future=None; worker_id_active=None
    if inference_future is not None and inference_future.done():
     try:
      answer=inference_future.result()
      context=pending_context
      if answer.get("memory"): memory["summary"]=str(answer["memory"])[:600]
      memory["lastReason"]=str(answer.get("reason",answer.get("memory","")))[:1000]
      memory["turn"]=int(memory.get("turn",0))+1
      actions=answer.get("actions",[])
      agent_present=any("MloglyAgent" in str(p.get("name","")) for p in context["players"].get("players",[]))
      allow_chat=agent_present and any(re.search(r"\b(mloglyagent|mlogly|бот|агент)\b",str(m.get("message",m.get("text",m.get("content","")))),re.I) for m in context.get("chat",[])[-10:])
      execute_actions(actions,"main",allow_chat=False,allow_build=agent_present)
      runnable_ids={str(w.get("id")) for w in context.get("workers",{}).get("runnable",[]) if isinstance(w,dict)}
      report_signatures=memory.setdefault("workerReportSignatures",{})
      worker_reports=0
      for report in answer.get("workerReports",[]):
       if not isinstance(report,dict): continue
       worker_id=str(report.get("id","")); status=str(report.get("status","tick"))[:64]; detail=str(report.get("detail",""))[:1500]
       if worker_id not in runnable_ids or not detail: continue
       signature=status+"|"+detail
       if report_signatures.get(worker_id)==signature: continue
       if report_worker(worker_id,status,detail):
        report_signatures[worker_id]=signature; worker_reports+=1
      memory["pendingEvents"]=[]; memory["pendingChat"]=[]
      memory["lastActions"]=[{"op":x.get("op"),"payload":x.get("payload",{})} for x in actions[:4] if isinstance(x,dict)]
      save_json(MEMORY_FILE,memory)
      idle=not context["events"] and not context["chat"] and not actions and not worker_reports
      log("INFERENCE_DONE turn="+str(memory["turn"])+" idle="+str(idle)+" events="+str(len(context["events"]))+" chat="+str(len(context["chat"]))+" players="+str(len(context["players"].get("players",[])))+" actions="+str(min(4,len(actions)))+" worker_reports="+str(worker_reports))
     except Exception as e:
      log("INFERENCE_ERROR "+type(e).__name__+": "+str(e)[:400])
     inference_future=None; pending_context=None
    if inference_future is None and worker_future is None and time.monotonic()-last_state>=SUMMARY_SECONDS:
     rows=tty(['raw resources.core {}','raw player.list {}','raw worker.list {}','raw plan.list {}'])
     last_state_payload={str(x.get("op")):x.get("payload",{}) for x in rows if x.get("status")=="ok"}
     agent_present=any("MloglyAgent" in str(p.get("name","")) for p in last_state_payload.get("player.list",{}).get("players",[]))
     if agent_present:
      PLAYER_UNAVAILABLE_LOGGED=False
      if time.monotonic()>=PLAYER_RETRY_AFTER:
       queue_rows=tty(['raw build.queue.status {}'])
       if queue_rows and queue_rows[0].get("status")=="ok": last_state_payload["build.queue.status"]=queue_rows[0].get("payload",{})
     fresh_chat=memory.get("pendingChat",[])[-10:]
     context={
      "goal":"Develop the base safely: use live core resources, nearby ore, defenses, active plans and worker findings; queue only verified safe tasks. If resources are saturated or a route is blocked, report the measured reason instead of inventing a build.",
      "events":[compact_event(x) for x in ([e for e in memory.get("pendingEvents",[]) if actionable_event(e)][-8:]+[e for e in event_payload.get("events",[])[-2:] if isinstance(e,dict) and e.get("status")!="NOT_COLLECTED"])],
      "snapshot":[],
      "resources":compact_value(last_state_payload.get("resources.core",{}),700),
      "players":{"players":[{k:p.get(k) for k in ("id","name","team","x","y","health","dead","unitId")} for p in last_state_payload.get("player.list",{}).get("players",[])[:5]]},
      "workers":{"runnable":[{k:w.get(k) for k in ("id","task","priority","persistent")} for w in last_state_payload.get("worker.list",{}).get("runnable",[])[:4]]},
      "workerFindings":compact_value(last_state_payload.get("worker.list",{}).get("reports",[])[-6:],1400),
      "plans":compact_value(last_state_payload.get("plan.list",{}),700),
      "building":compact_value(last_state_payload.get("build.queue.status",{}),700),
      "chat":[compact_event({"type":"chat","data":x}) for x in fresh_chat[-5:]],
      "servers":compact_value(server_payload,400),
      "memory":{"summary":str(memory.get("summary",""))[:500],"openTasks":memory.get("openTasks",[])[:5],"nextStep":str(memory.get("nextStep",""))[:200],"lastReason":str(memory.get("lastReason",""))[:250],"lastActions":memory.get("lastActions",[])[:2],"turn":memory.get("turn",0)}
     }
     runnable=last_state_payload.get("worker.list",{}).get("runnable",[])
     if next_cycle_kind=="worker":
      worker,worker_cursor=select_runnable_worker(runnable,worker_cursor)
     else:
      worker=None
     if worker is not None:
      worker_id_active=str(worker.get("id"))
      worker_future=inference_executor.submit(run_worker,worker,context)
      next_cycle_kind="main"
      last_state=time.monotonic()
      log("WORKER_CYCLE_SUBMITTED id="+worker_id_active+" priority="+str(worker.get("priority",0))+" players="+str(len(context["players"].get("players",[]))))
     else:
      inference_future=inference_executor.submit(infer,context)
      pending_context=context
      next_cycle_kind="worker"
      last_state=time.monotonic()
      log("INFERENCE_SUBMITTED events="+str(len(context["events"]))+" chat="+str(len(context["chat"]))+" players="+str(len(context["players"].get("players",[])))+" memory_turn="+str(memory.get("turn",0)))
    failures=0
    time.sleep(0.25 if urgent else 0.5)
   except ApiUnavailable as e:
    log_classified("API_WAIT",str(e),interval=60)
    time.sleep(min(2.0,max(0.25,API_RETRY_AT-time.monotonic())) if API_RETRY_AT else 2.0)
   except Exception as e:
    failures+=1; log("ERROR "+type(e).__name__+": "+str(e)[:400]); time.sleep(min(30,2**min(failures,5)))
 finally:
  PID.unlink(missing_ok=True); log("STOP model_keep_alive_preserved")

if __name__=="__main__": main()
