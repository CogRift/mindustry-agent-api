#!/usr/bin/env python3
"""Persistent local Qwen controller. Agent API traffic is exclusively through agent-tty batch files."""
import json, os, pathlib, subprocess, time, threading, urllib.request, urllib.error, uuid, sys, re, concurrent.futures
ROOT=pathlib.Path.home()/".local/share/Mindustry/mods/mlogly-agent"
LOG=ROOT/"ai-controller.log"; STOP=ROOT/"ai-controller.stop"; PID=ROOT/"ai-controller.pid"; MEMORY_FILE=ROOT/"ai-memory.json"; SNAPSHOT_FILE=ROOT/"snapshot-cursor.json"; FEEDBACK_FILE=ROOT/"action-feedback.json"; FEEDBACK_LOCK=threading.RLock()
MODEL=os.getenv("MLOGLY_MODEL","qwen3.5:4b"); OLLAMA=os.getenv("OLLAMA_HOST","http://127.0.0.1:11435")
OPS=pathlib.Path("/tmp/ops.txt"); SUMMARY_SECONDS=15; SNAPSHOT_SECONDS=2; SERVER_CHECK_SECONDS=60; API_MIN_INTERVAL=0.25; LAST_API_CALL=0.0; API_LOCK=threading.RLock(); OPERATION_HELP_CACHE={}
TARGET_SERVER_ID="31.76.108.228:6003"; AGENT_PLAYER_NAME=os.getenv("MLOGLY_AGENT_PLAYER_NAME","Surge Ylloy"); SERVER_SESSION_FILE=ROOT/"server-session.json"
ALLOWED={"unit.list","unit.getState","unit.command","unit.control","unit.controlMultiple","player.possess","player.unpossess","player.moveTo","build.queue.add","build.queue.list","build.queue.status","resources.core","resources.all","player.list","world.query.tile","world.query.blocksInRadius","world.query.blocksInRadiusNext","world.query.blocksInRect","world.query.worldSnapshot","world.query.links","worker.register","worker.pause","worker.resume","worker.stop","worker.remove","worker.report","worker.list","plan.list","plan.get","plan.save","plan.restore","plan.pause","plan.resume","plan.activate","chat.send"}
MODEL_ALLOWED=ALLOWED-{"world.query.blocksInRadiusNext","worker.register","worker.pause","worker.resume","worker.stop","worker.remove","worker.report","worker.list","resources.core","resources.all","player.list","plan.list","build.queue.status","build.queue.list"}
MAX_SCAN_PAGES=32
SCAN_BUDGET_WINDOW=60.0; SCAN_BUDGET_RATIO=0.30; SCAN_DURATION_SAMPLES=[]; SCAN_BUDGET_LOCK=threading.RLock(); ACTIVE_POSSESSIONS={}
CHAT_SEEN=set()
SYSTEM='''Mindustry chat markup: a tag like [red] or [#ff8800] changes the color of all following text; [] resets to the default color. Chat messages include raw text plus parsed textSegments with each segment color. Treat color as presentation metadata, not literal words. Primary goal: independently find and execute safe useful Mindustry work every cycle. Inspect live events, core resources, player, ore, unexplored terrain, defenses, plans, build queue and worker findings. You are an action-taking persistent agent, not a narrator. Return compact JSON only: {"memory":"durable state and next step, <=180 chars","actions":[{"op":"exact operation ID","payload":{}}],"workerReports":[{"id":"exact runnable worker id","status":"short status","detail":"<=220 chars"}]}. Use only observed facts and exact operation IDs from the allowlist appended below. NEVER invent operation names: workers.runnable is context data, NOT an operation; worker.find and worker.runnable do not exist. Worker state and runnable IDs are already supplied in context: do not call worker.list. The controller handles worker.report; never emit it as an action. For exploration use world.query.blocksInRadius with radius <=20; the controller automatically consumes returned cursors and attaches an ore summary to the worker report. Do not issue blocksInRadiusNext directly. Do not query radius above 20 in one request. Cover wider areas with multiple radius-20 sectors; the controller automatically reads up to 32 pages per query. If one task is blocked, select another safe inspection or exploration task. If the configured local agent player is absent, never submit build.queue.add, plan.restore or player.moveTo. For explicit player movement requests use player.moveTo with playerId equal to the configured agent player id; mode to requires target {x,y}, mode stop halts movement. The API controls only the local client player, so never target another player. In survival, construction must use build.queue.add, only for verified safe allied positions; max 8 blocks per build action. When a player sends a chat message, answer briefly in chat with chat.send using payload {"message":"..."}; never use payload.text. Do not set playerId: private chat requires unavailable server-side player access. Reply publicly or in team chat only when appropriate; for a greeting, greet back. Do not spam unsolicited chat. Use the Mindustry gameplay toolkit: unit.list to inspect allied units; unit.command to order allied commandable units to move/attack/patrol/follow/stop/mine; player.moveTo to move the configured local player; Routine workers must never use player.possess/unpossess; use player.moveTo. Possession is not a routine movement primitive on this multiplayer server. unit.control only when a player currently possesses that unit. Verify with unit.getState/player.list after commands. Never command enemy units. Never use admin/server lifecycle, edit processor source, or directly mutate world tiles. Do not manage worker lifecycle or duplicate persistent workers; worker inspection is supplied by the controller. Do not delete plans. Return reports only for exact IDs in context workers.runnable. Never report waiting/completed while safe exploration remains. Ignore resources and NOT_COLLECTED metadata as actionable events. Use plans and building queue state when supplied. Prefer a verified useful plan.activate or build.queue.add action over repeating read-only scans. Use recentScans.oreSamples as exact candidate ore tiles. A tile with teamId=-1 and block=air is an unowned empty tile, not an enemy structure; verify it with world.query.tile and check the full footprint before queueing. Never require empty ore tiles to have teamId equal to the player team. A read-only query is for resolving a missing fact, not a completed task. Never repeat a recent scan center; use recentScans to choose a new sector. If actionErrors is non-empty, read the attached exact API error and operation payload schema, correct the payload, and retry once when safe. If no safe operation is warranted, actions must be empty and memory must state the measured blocker.'''
SYSTEM += "\nExact allowed operation IDs (no aliases): " + ", ".join(sorted(MODEL_ALLOWED))
WORKER_SYSTEM = """You are one Mlogly gameplay execution worker. Return compact JSON only with memory, actions, and workerReports. Choose one concrete mutating gameplay action, not a scan-only task. Use only observed IDs, coordinates, resources and operation IDs. Routine workers must never use player.possess or player.unpossess. Movement: player.moveTo payload {playerId,mode:'to',target:{x,y}}. Construction: build.queue.add payload {plans:[{x,y,type,rotation?}],mode:'append'} only after checking the complete footprint and core resources; never duplicate an existing block. The controller performs independent world readback after every mutation. Never report completed without a mutating action and verified readback. If build.queue.add returns PLAYER_NOT_BUILDER, report blocked with the exact code; do not retry or scan. Never send chat from a worker. Allowed worker operations: player.moveTo, build.queue.add, world.query.tile, world.query.blocksInRect, world.query.blocksInRadius, build.queue.list, build.queue.status, plan.list, resources.core, unit.list, unit.getState."""

OUTPUT_SCHEMA={
 "type":"object",
 "properties":{
  "memory":{"type":"string","maxLength":180},
  "actions":{"type":"array","items":{"type":"object","properties":{"op":{"type":"string","enum":sorted(MODEL_ALLOWED)},"payload":{"type":"object"}},"required":["op","payload"]},"maxItems":4},
  "workerReports":{"type":"array","items":{"type":"object","properties":{"id":{"type":"string","maxLength":80},"status":{"type":"string","maxLength":48},"detail":{"type":"string","maxLength":220}},"required":["id","status","detail"]},"maxItems":3}
 },
 "required":["memory","actions","workerReports"]
}

COMPACT_OUTPUT_SCHEMA={
 "type":"object",
 "properties":{
  "memory":{"type":"string","maxLength":80},
  "actions":{"type":"array","items":{"type":"object","properties":{"op":{"type":"string","enum":sorted(MODEL_ALLOWED)},"payload":{"type":"object"}},"required":["op","payload"]},"maxItems":2},
  "workerReports":{"type":"array","items":{"type":"object","properties":{"id":{"type":"string","maxLength":48},"status":{"type":"string","maxLength":32},"detail":{"type":"string","maxLength":120}},"required":["id","status","detail"]},"maxItems":1}
 },
 "required":["memory","actions","workerReports"]
}

API_UNREACHABLE=False
API_FAILURES=0
API_RETRY_AT=0.0
API_LAST_CLASS_LOG={}
PLAYER_RETRY_AFTER=0.0
BUILD_RETRY_AFTER=0.0; BUILD_BLOCK_REASON=""
PLAYER_UNAVAILABLE_LOGGED=False
SNAPSHOT_REBOOTSTRAPPING=False
PRODUCTION_APPROACH_UNTIL=0.0
PRODUCTION_COOLDOWN_UNTIL=0.0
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
def is_agent_player(player):
 return isinstance(player,dict) and AGENT_PLAYER_NAME.casefold() in str(player.get("name","")).casefold()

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
 p=subprocess.run(["agent-tty","--batch-file",str(OPS),"--no-auto-since"],capture_output=True,text=True,timeout=90)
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

def compact_inference_context(context):
 active=context.get("activeWorker",{}) if isinstance(context,dict) else {}
 players=context.get("players",{}).get("players",[]) if isinstance(context,dict) else []
 workers=context.get("workers",{}).get("runnable",[]) if isinstance(context,dict) else []
 return {
  "goal":str(context.get("goal",""))[:180],
  "activeWorker":{"id":str(active.get("id","")),"task":str(active.get("task",""))[:360]} if isinstance(active,dict) else {},
  "coreWorldLocations":context.get("coreWorldLocations",[])[:24] if isinstance(context.get("coreWorldLocations",[]),list) else [],
  "agentPlayer":{k:context.get("agentPlayer",{}).get(k) for k in ("id","team","x","y","unitId")} if isinstance(context.get("agentPlayer"),dict) else {},
  "exploreTarget":context.get("exploreTarget",{}) if isinstance(context.get("exploreTarget",{}),dict) else {},
  "coreLocations":[{k:c.get(k) for k in ("x","y","teamId")} for c in context.get("coreLocations",[])[:24] if isinstance(c,dict)] if isinstance(context.get("coreLocations",[]),list) else [],
  "resources":compact_value(context.get("resources",{}),350),
  "workers":{"runnable":[{"id":w.get("id"),"priority":w.get("priority")} for w in workers[:3] if isinstance(w,dict)]},
  "plans":compact_value(context.get("plans",{}),700),
  "building":compact_value(context.get("building",{}),700),
  "actionErrors":compact_value(context.get("actionErrors",[])[-2:] if isinstance(context.get("actionErrors",[]),list) else [],900),
  "recentScans":[{k:scan.get(k) for k in ("x","y","radius","oreCounts","oreSamples")} for scan in context.get("recentScans",[])[-6:] if isinstance(scan,dict)] if isinstance(context.get("recentScans",[]),list) else [],
  "workerFindings":compact_value(context.get("workerFindings",[]),500),
  "players":{"players":[{k:p.get(k) for k in ("id","name","team","x","y","health","dead","unitId")} for p in players[:3] if isinstance(p,dict)]},
  "events":context.get("events",[])[-2:] if isinstance(context.get("events",[]),list) else [],
  "chat":context.get("chat",[])[-2:] if isinstance(context.get("chat",[]),list) else [],
  "memory":compact_value(context.get("memory",{}),350),
 }

def infer(context, system=SYSTEM, num_predict=256):
 def bounded_context(value, budget=7000):
  compact=compact_inference_context(value)
  active=compact.get("activeWorker",{})
  task=str(active.get("task", ""))
  # Keep only subsystem-relevant findings for dedicated workers.
  if re.search(r"defen|turret|perimeter|threat", task, re.I):
   compact["workerFindings"] = compact_value([x for x in value.get("workerFindings", []) if re.search(r"turret|enemy|threat|defen", json.dumps(x,ensure_ascii=False), re.I)][:4], 500)
  elif re.search(r"surge|production|factory|resource", task, re.I):
   compact["workerFindings"] = compact_value([x for x in value.get("workerFindings", []) if re.search(r"factory|surge|ore|resource|item|drill", json.dumps(x,ensure_ascii=False), re.I)][:4], 500)
  # Prioritize explicit HIGH/NORMAL events, then newest compact event rows.
  events=value.get("events", []) if isinstance(value.get("events", []), list) else []
  prioritized=[e for e in events if isinstance(e,dict) and str(e.get("priority", "")).upper() in ("HIGH","NORMAL")]
  compact["events"]=[compact_event(e) for e in (prioritized[-4:] or events[-2:])]
  raw=json.dumps(compact,ensure_ascii=False,separators=(",",":"))
  if len(raw)>budget:
   compact["workerFindings"]=[]; compact["events"]=compact["events"][-2:]
   compact["memory"]={"summary":str(value.get("memory",{}).get("summary", ""))[:160]}
   compact["coreLocations"]=compact_value(value.get("coreLocations",[]),250)
   raw=json.dumps(compact,ensure_ascii=False,separators=(",",":"))
  if len(raw)>budget:
   compact["goal"]=str(compact.get("goal", ""))[:80]
   compact["activeWorker"]["task"]=str(compact["activeWorker"].get("task", ""))[:120]
   compact["events"]=[]; compact["players"]={"players":[]}
  return compact
 def request_chat(request_context, request_system, schema):
  body=json.dumps({"model":MODEL,"stream":False,"format":schema,"think":False,"keep_alive":-1,"options":{"num_predict":num_predict,"temperature":0.1},"messages":[{"role":"system","content":request_system},{"role":"user","content":json.dumps(request_context,ensure_ascii=False)}]},ensure_ascii=False).encode()
  req=urllib.request.Request(OLLAMA+"/api/chat",data=body,headers={"Content-Type":"application/json"})
  try:
   with urllib.request.urlopen(req,timeout=90) as r: data=json.loads(r.read())
  except urllib.error.HTTPError as e:
   detail=e.read().decode("utf-8","replace")[:800]
   raise RuntimeError("Ollama HTTP "+str(e.code)+": "+detail)
  return data.get("message",{}).get("content","{}")
 safe_budget=max(3000, 10000-len(system))
 safe_context=bounded_context(context, budget=safe_budget)
 log("INFERENCE_CONTEXT worker="+str((context.get("activeWorker") or {}).get("id", "main"))+" approx_tokens="+str((len(system)+len(json.dumps(safe_context,ensure_ascii=False)) + 3)//4))
 try:
  content=request_chat(safe_context,system,OUTPUT_SCHEMA)
 except RuntimeError as first_error:
  if "Ollama HTTP 400" not in str(first_error): raise
  active=context.get("activeWorker",{}) if isinstance(context,dict) else {}
  worker_id=str(active.get("id", "")) if isinstance(active,dict) else ""
  log("INFERENCE_RETRY_TRUNCATED reason=http400 worker="+(worker_id or "main"))
  safe_context=bounded_context({"goal":str(context.get("goal", ""))[:100],"activeWorker":{"id":worker_id,"task":str(active.get("task", ""))[:100]},"coreLocations":context.get("coreLocations", []),"resources":context.get("resources", {}),"players":context.get("players", {"players":[]}),"workers":context.get("workers", {}),"events":[],"chat":context.get("chat", []),"workerFindings":[],"memory":context.get("memory", {})})
  retry_system=("Incoming chat interrupt. Reply briefly with one chat.send action using payload.message, never payload.text. If the message explicitly requests moving the configured agent player, add one player.moveTo action using agentPlayer.id and only coordinates or player targets supplied by context. Do not move on greetings or ambiguous requests. Mindustry color tags [color] affect following text until [] resets to default. Return compact JSON only. Exact operations: chat.send, player.moveTo.") if context.get("chat") else ("Return compact JSON only. One safe action maximum. Exact operation IDs only: "+", ".join(sorted(MODEL_ALLOWED)))
  content=request_chat(safe_context, retry_system, COMPACT_OUTPUT_SCHEMA)
  log("INFERENCE_RETRY_TRUNCATED_OK worker="+(worker_id or "main"))
 try:
  answer=parse_model_output(content)
 except RuntimeError as first_error:
  if "invalid JSON" not in str(first_error) and "contains no JSON object" not in str(first_error): raise
  active=context.get("activeWorker",{}) if isinstance(context,dict) else {}
  worker_id=str(active.get("id","")) if isinstance(active,dict) else ""
  if context.get("chat"):
   compact_system=("Incoming chat interrupt. Include one chat.send reply using payload.message, never payload.text. If an explicit movement request exists, include player.moveTo with agentPlayer.id and observed target only. Never invent coordinates. Mindustry [color] applies until [] reset. Return compact JSON: memory <=80 chars, actions <=2, workerReports <=1. Exact operations: chat.send, player.moveTo.")
  else:
   compact_system=("Return one compact valid JSON object only: memory <=80 chars, actions <=1, workerReports <=1, detail <=120 chars. "
    "Use only these exact operation IDs: "+", ".join(sorted(MODEL_ALLOWED))+". Never invent aliases; never use worker.list, worker.find, worker.runnable, chat.send or blocksInRadiusNext. "
    +(f"Dedicated worker {worker_id}: MUST issue one world.query.blocksInRadius action with radius <=20 at a new exact allied core sector from coreLocations; controller auto-paginates. Return one report for exact worker id {worker_id}. " if worker_id else "Choose one safe read-only world query when information is insufficient; otherwise actions must be empty. ")
    +"Never fabricate coordinates, ore or results.")
  log("INFERENCE_RETRY_COMPACT reason=invalid_json worker="+(worker_id or "main"))
  content=request_chat(bounded_context(context, budget=6500),compact_system,COMPACT_OUTPUT_SCHEMA)
  answer=parse_model_output(content)
  log("INFERENCE_RETRY_COMPACT_OK worker="+(worker_id or "main"))
 if not answer["actions"]:
  preview=str(content).replace("\n", " ")[:500]
  log("MODEL_RAW actions=0 chars="+str(len(str(content)))+" content="+preview)
 else:
  log("MODEL_PARSE actions="+str(len(answer["actions"]))+" reports="+str(len(answer["workerReports"])))
 return answer

def operation_help(op):
 if op not in OPERATION_HELP_CACHE:
  try:
   rows=tty(["raw core.getCapabilities {}"])
   payload=rows[0].get("payload",{}) if rows and isinstance(rows[0],dict) else {}
   OPERATION_HELP_CACHE.update(payload.get("operationSchemas",{}) if isinstance(payload,dict) else {})
  except Exception as e:
   log("ACTION_HELP_LOOKUP_ERROR op="+str(op)+" "+type(e).__name__+": "+str(e)[:180])
 return OPERATION_HELP_CACHE.get(op,{})

def remember_action_error(op, payload, row, label, local_reason=None):
 error={"op":str(op),"label":str(label),"payload":payload if isinstance(payload,dict) else {},
        "error":row.get("error",{}) if isinstance(row,dict) else {},
        "localReason":str(local_reason)[:240] if local_reason else None,
        "help":operation_help(op)}
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"actionErrors":[],"recentScans":[]})
  errors=feedback.setdefault("actionErrors",[])
  errors.append(error); del errors[:-8]
  save_json(FEEDBACK_FILE,feedback)
 log("ACTION_ERROR_HELP op="+str(op)+" label="+str(label)+" code="+str((error.get("error") or {}).get("code", "LOCAL_VALIDATION" if local_reason else "UNKNOWN")))

def clear_action_error(op):
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"actionErrors":[],"recentScans":[]})
  errors=feedback.get("actionErrors",[])
  remaining=[e for e in errors if not isinstance(e,dict) or e.get("op")!=op]
  if len(remaining)!=len(errors):
   feedback["actionErrors"]=remaining
   save_json(FEEDBACK_FILE,feedback)

def scan_center_conflicts(payload, max_age_seconds=900, min_distance=40):
 if not isinstance(payload,dict) or not isinstance(payload.get("x"),int) or not isinstance(payload.get("y"),int): return False
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"recentScans":[]})
 scans=feedback.get("recentScans",[]) if isinstance(feedback,dict) else []
 now=int(time.time()); x=payload["x"]; y=payload["y"]; radius=max(1,int(payload.get("radius",20)))
 for scan in scans:
  if not isinstance(scan,dict) or now-int(scan.get("at",0))>max_age_seconds: continue
  sx=scan.get("x"); sy=scan.get("y"); sr=max(1,int(scan.get("radius",20)))
  if not isinstance(sx,int) or not isinstance(sy,int): continue
  if abs(sx-x)<(sr+radius) and abs(sy-y)<(sr+radius): return True
 return False

def choose_fresh_scan_center(requested, core_locations):
 if not isinstance(requested,dict) or not isinstance(core_locations,list): return None
 x=requested.get("x"); y=requested.get("y")
 if not isinstance(x,int) or not isinstance(y,int): return None
 offsets=((41,0),(-41,0),(0,41),(0,-41),(41,41),(-41,41),(41,-41),(-41,-41),(82,0),(-82,0),(0,82),(0,-82),(82,82),(-82,82),(82,-82),(-82,-82),(123,0),(-123,0),(0,123),(0,-123),(164,0),(-164,0),(0,164),(0,-164))
 candidates=[]
 for core in core_locations[:24]:
  if not isinstance(core,dict) or not isinstance(core.get("x"),int) or not isinstance(core.get("y"),int): continue
  for dx,dy in offsets:
   cx=core["x"]+dx; cy=core["y"]+dy
   if not (0<=cx<=32767 and 0<=cy<=32767): continue
   candidate={"x":cx,"y":cy}
   if not scan_center_conflicts(candidate):
    distance=(cx-x)**2+(cy-y)**2
    candidates.append((distance,cx,cy))
 if not candidates: return None
 _,cx,cy=min(candidates)
 return {"x":cx,"y":cy}

def remember_scan(payload, label, scan):
 if not isinstance(payload,dict): return
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"actionErrors":[],"recentScans":[]})
  scans=feedback.setdefault("recentScans",[])
  radius=max(1,int(payload.get("radius",20)))
  scans.append({"x":payload.get("x"),"y":payload.get("y"),"radius":radius,
                "bounds":{"x1":payload.get("x")-radius,"y1":payload.get("y")-radius,"x2":payload.get("x")+radius,"y2":payload.get("y")+radius},
                "label":str(label),"oreCounts":scan.get("oreCounts",{}),"oreSamples":scan.get("oreSamples",{}),
                "read":scan.get("read"),"at":int(time.time())})
  del scans[:-40]
  save_json(FEEDBACK_FILE,feedback)

def normalize_action_payload(op, payload, chat_recipient_id=None):
 data=dict(payload) if isinstance(payload,dict) else {}
 if op=="chat.send":
  message=next((v for v in (data.get("message"),data.get("text"),data.get("content")) if isinstance(v,str) and v.strip()),None)
  if message is None: return {}
  # This API runs in the multiplayer client. Private/team sends require server context;
  # omit those fields so the client RPC Call.sendChatMessage is used.
  return {"message":message.strip()[:2048]}
 if op=="unit.list":
  if "team" not in data and isinstance(data.get("teamId"),int): data["team"]=data["teamId"]
  return {k:data[k] for k in ("team","radius","x","y") if k in data}
 if op=="unit.command":
  if "ids" not in data and isinstance(data.get("id"),int): data["ids"]=[data["id"]]
  if isinstance(data.get("target"),dict):
   data["target"]={k:int(v) for k,v in data["target"].items() if k in ("x","y") and isinstance(v,(int,float))}
  return {k:data[k] for k in ("ids","command","target","followId") if k in data}
 if op=="build.queue.add":
  if "plans" not in data:
   candidate=data.get("blocks",data.get("plan"))
   if isinstance(candidate,dict): candidate=[candidate]
   if isinstance(candidate,list): data["plans"]=candidate
  plans=[]
  for item in data.get("plans",[]) if isinstance(data.get("plans"),list) else []:
   if not isinstance(item,dict): continue
   row=dict(item)
   if "type" not in row and isinstance(row.get("block"),str): row["type"]=row.pop("block")
   plans.append({k:row[k] for k in ("x","y","type","rotation","config") if k in row})
  normalized={"plans":plans}
  if data.get("mode") in ("append","replace","preview"): normalized["mode"]=data["mode"]
  return normalized
 if op=="player.moveTo":
  return {k:data[k] for k in ("playerId","mode","target","offset","playerTarget","blockTarget") if k in data}
 if op=="player.possess":
  return {k:data[k] for k in ("playerId","target","targetId","targetPos") if k in data}
 if op=="player.unpossess":
  pid=data.get("playerId")
  if not isinstance(pid,int): return {}
  restore=data.get("restoreUnitId",ACTIVE_POSSESSIONS.get(pid))
  result={"playerId":pid}
  if isinstance(restore,int): result["restoreUnitId"]=restore
  return result
 return data

def scan_budget_available():
 now=time.monotonic(); cutoff=now-SCAN_BUDGET_WINDOW
 with SCAN_BUDGET_LOCK:
  SCAN_DURATION_SAMPLES[:]=[(t,d) for t,d in SCAN_DURATION_SAMPLES if t>=cutoff]
  return sum(d for _,d in SCAN_DURATION_SAMPLES)<SCAN_BUDGET_WINDOW*SCAN_BUDGET_RATIO

def record_scan_duration(duration):
 with SCAN_BUDGET_LOCK:
  SCAN_DURATION_SAMPLES.append((time.monotonic(),max(0.0,float(duration))))
  cutoff=time.monotonic()-SCAN_BUDGET_WINDOW
  SCAN_DURATION_SAMPLES[:]=[(t,d) for t,d in SCAN_DURATION_SAMPLES if t>=cutoff]

def execute_actions(actions, label, allow_chat=False, allow_build=False, allow_player=False, core_locations=None, chat_recipient_id=None):
 global BUILD_RETRY_AFTER, BUILD_BLOCK_REASON
 executed=[]; chat_action_seen=False
 for action in actions[:8]:
  if not isinstance(action,dict): continue
  op=action.get("op")
  if label.startswith("test") and op in {"chat.send","chat.sendServer","build.queue.add","plan.activate","plan.save","plan.restore","plan.delete","player.moveTo","player.possess","player.unpossess","unit.command","unit.control","unit.controlMultiple","world.edit.commit","world.place.line","world.place.square","world.place.circle"}:
   error={"code":"TEST_MUTATION_DISABLED","message":"Live mutations from test-labelled actions are disabled."}
   executed.append({"op":op,"status":"error","error":error}); log("REJECT "+label+" test-labelled mutation disabled op="+str(op)); continue
  data=normalize_action_payload(op,action.get("payload",{}),chat_recipient_id)
  if op=="plan.activate" and isinstance(data,dict) and isinstance(data.get("name"),str):
   plans=tty(['raw plan.list {}']); current=plans[0].get("payload",{}).get("plans",[]) if plans and plans[0].get("status")=="ok" else []
   active=next((x for x in current if x.get("name")==data["name"] and x.get("active") is True),None)
   if active:
    executed.append({"op":op,"payload":data,"status":"ok","response":{"active":True,"noOp":True},"readback":{"kind":"plan-active","verified":True},"verified":True,"stateChanged":False})
    log("ACTION_SKIPPED plan.activate already_active name="+data["name"])
    continue
  if op=="chat.send":
   if chat_action_seen:
    log("REJECT "+label+" duplicate chat.send in one incoming-message cycle"); continue
   chat_action_seen=True
  if op=="chat.send" and isinstance(data,dict):
   data=dict(data)
   message=next((v for v in (data.get("message"),data.get("text"),data.get("content")) if isinstance(v,str) and v.strip()),None)
   if allow_chat and message is None:
    message="Принял сообщение. Проверяю состояние игры и доступные действия."
    log("CHAT_INVALID_MODEL_PAYLOAD replaced_with_bounded_fallback")
   data={"message":message.strip()[:2048]} if isinstance(message,str) and message.strip() else {}
  if op=="unit.list" and isinstance(data,dict):
   data=dict(data)
   if "team" not in data and isinstance(data.get("teamId"),int): data["team"]=data["teamId"]
   data={k:v for k,v in data.items() if k in ("team","radius","x","y")}
  if op not in ALLOWED: log("REJECT "+label+" op="+str(op)); continue
  if op=="chat.send" and not allow_chat: log("REJECT "+label+" chat.send without incoming chat context"); continue
  if label.startswith("worker:") and op in ("player.possess","player.unpossess"):
   error={"code":"WORKER_POSSESSION_DISABLED","message":"Routine workers must use player.moveTo; possession replaces the current player unit on this server.","retryable":False}
   executed.append({"op":op,"payload":data,"status":"error","error":error}); continue
  if op in ("unit.command","unit.control","unit.controlMultiple","player.possess","player.unpossess","player.moveTo") and not allow_player:
   log("REJECT "+label+" "+str(op)+" without configured agent player"); continue
  if op=="player.moveTo" and not allow_player: log("REJECT "+label+" player.moveTo without configured agent player"); continue
  if op in ("build.queue.add","plan.restore") and not allow_build:
   log_classified("PLAYER_ACTION_DEFERRED",label+" op="+str(op)+" requires live configured agent player",interval=60); continue
  if op in ("build.queue.add","plan.restore") and time.monotonic()<PLAYER_RETRY_AFTER:
   log_classified("PLAYER_ACTION_BACKOFF",label+" op="+str(op)+" deferred for unavailable player",interval=60); continue
  if op in ("build.queue.add","plan.restore") and time.monotonic()<BUILD_RETRY_AFTER:
   reason=BUILD_BLOCK_REASON or "Local player is not controlling a builder unit."
   error={"code":"PLAYER_NOT_BUILDER","message":reason,"retryable":False}
   executed.append({"op":op,"payload":data,"status":"error","error":error})
   log_classified("BUILD_BLOCKED",label+" op="+str(op)+" reason="+reason,interval=60)
   continue
  if op=="world.query.blocksInRadius" and not scan_budget_available():
   reason="Rolling scan budget exhausted: exploration may consume at most 30% of the last 60 seconds. Choose a build, movement, unit command or readback task."
   row={"error":{"code":"SCAN_BUDGET_EXCEEDED","message":reason,"retryable":True}}
   remember_action_error(op,data,row,label,reason); executed.append({"op":op,"payload":data,"status":"error","error":row["error"]})
   log("REJECT "+label+" scan budget exceeded"); continue
  if op=="world.query.blocksInRadius" and scan_center_conflicts(data):
   original={"x":data.get("x"),"y":data.get("y")}
   fresh=choose_fresh_scan_center(data,core_locations or [])
   if fresh:
    data=dict(data); data.update(fresh)
    log("SCAN_CENTER_REDIRECT "+label+" from="+str(original)+" to="+str(fresh)+" reason=already-scanned")
   else:
    reason="This scan overlaps a sector already scanned in the last 15 minutes and no unscanned allied-core sector is available. Wait for the scan history window or inspect the supplied coreLocations."
    row={"error":{"code":"NO_FRESH_SCAN_CENTER","message":reason,"retryable":False}}
    remember_action_error(op,data,row,label,reason)
    executed.append({"op":op,"payload":data,"status":"error","error":row["error"]})
    log("REJECT "+label+" no fresh scan center x="+str(data.get("x"))+" y="+str(data.get("y")))
    continue
  if op=="build.queue.add":
   plans=data.get("plans",[])
   if not isinstance(plans,list) or not plans or len(plans)>8:
    reason="plans must contain 1..8 blocks"; log("REJECT "+label+" build batch size"); remember_action_error(op,data,{},label,reason); continue
   if any(not isinstance(b,dict) or not isinstance(b.get("x"),int) or not isinstance(b.get("y"),int) or not isinstance(b.get("type"),str) for b in plans):
    reason="each plan block needs integer x/y and string type"; log("REJECT "+label+" malformed build plan"); remember_action_error(op,data,{},label,reason); continue
  before_states=[]
  if op=="unit.command":
   for uid in data.get("ids",[])[:8]:
    br=tty(["raw unit.getState "+json.dumps({"id":uid},separators=(",",":"))]); before_states.append(br[0].get("payload",{}) if br and br[0].get("status")=="ok" else {})
  if op in ("player.moveTo","player.possess"):
   br=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); before_states=[br[0].get("payload",{}) if br and br[0].get("status")=="ok" else {}]
  if op=="player.possess":
   br=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); before_states=[br[0].get("payload",{}) if br and br[0].get("status")=="ok" else {}]
  scan_started=time.monotonic() if op=="world.query.blocksInRadius" else None
  result=tty(["raw "+op+" "+json.dumps(data,separators=(",",":"))])
  row=result[0] if result else {}
  status=row.get("status","missing") if isinstance(row,dict) else "missing"
  entry={"op":op,"payload":data,"status":status,"response":compact_value(row.get("payload",{}),700) if isinstance(row,dict) else {}}
  if status=="ok":
   clear_action_error(op)
   if op=="build.queue.add":
    agent_rows=tty(["raw player.list {}"]); agent_players=agent_rows[0].get("payload",{}).get("players",[]) if agent_rows and agent_rows[0].get("status")=="ok" else []
    agent_player=next((p for p in agent_players if is_agent_player(p)),None); agent_team=agent_player.get("team") if isinstance(agent_player,dict) else None
    readback={"queueTotal":0,"matched":[],"tiles":[]}; verified=False
    for attempt in range(12):
     qr=tty(["raw build.queue.list {}"]); qp=qr[0].get("payload",{}) if qr and qr[0].get("status")=="ok" else {}; queued=qp.get("plans",[]) if isinstance(qp,dict) else []
     matched=[any(isinstance(q,dict) and q.get("x")==b.get("x") and q.get("y")==b.get("y") and q.get("type")==b.get("type") for q in queued) for b in data.get("plans",[])]
     tiles=[]
     for b in data.get("plans",[])[:8]:
      tr=tty(["raw world.query.tile "+json.dumps({"x":b["x"],"y":b["y"]},separators=(",",":"))]); tp=tr[0].get("payload",{}) if tr and tr[0].get("status")=="ok" else {}; tiles.append({"x":b["x"],"y":b["y"],"type":tp.get("type"),"team":tp.get("team")})
     built=[tiles[i].get("type")==data["plans"][i].get("type") and (agent_team is None or tiles[i].get("team")==agent_team) for i in range(min(len(tiles),len(data.get("plans",[]))))]
     verified=bool(matched) and all(matched[i] or built[i] for i in range(len(matched)))
     readback={"queueTotal":qp.get("total"),"matched":matched,"tiles":tiles,"attempt":attempt+1,"builtForAgentTeam":built,"verified":verified}
     if verified: break
     if attempt<11: time.sleep(1)
    entry["readback"]=readback; entry["verified"]=verified; entry["stateChanged"]=bool(verified)
   elif op=="unit.command":
    time.sleep(1.5); after=[]
    for old in before_states:
     uid=old.get("id"); ar=tty(["raw unit.getState "+json.dumps({"id":uid},separators=(",",":"))]); v=ar[0].get("payload",{}) if ar and ar[0].get("status")=="ok" else {}; delta=round(((v.get("x",0)-old.get("x",0))**2+(v.get("y",0)-old.get("y",0))**2)**0.5,2) if v else 0
     after.append({"id":uid,"command":v.get("command"),"target":v.get("target"),"targetId":v.get("targetId"),"commandQueueLength":v.get("commandQueueLength"),"delta":delta})
    requested=data.get("command"); expected={"follow":"assist","attack":"move","stop":"move","patrol":"patrol"}.get(requested,requested)
    command_ok=bool(after) and all(x.get("command")==expected for x in after)
    target_ok=True
    if requested=="follow": target_ok=all(x.get("targetId")==data.get("followId") for x in after)
    elif isinstance(data.get("target"),dict):
     tx=data["target"].get("x"); ty=data["target"].get("y")
     target_ok=all(isinstance(x.get("target"),dict) and isinstance(tx,(int,float)) and isinstance(ty,(int,float)) and abs(float(x["target"].get("x",0))-float(tx))<2 and abs(float(x["target"].get("y",0))-float(ty))<2 for x in after)
    moved=any(x.get("delta",0)>0.25 for x in after)
    state_changed=any(x.get("command")!=old.get("command") or x.get("target")!=old.get("target") or x.get("targetId")!=old.get("targetId") for x,old in zip(after,before_states))
    entry["readback"]={"before":[{k:v.get(k) for k in ("id","team","x","y","command","target","targetId")} for v in before_states],"after":after,"commandVerified":command_ok,"targetVerified":target_ok,"movementVerified":moved}; entry["verified"]=bool(command_ok and target_ok and (moved or state_changed))
   elif op=="player.moveTo":
    time.sleep(2); ar=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); v=ar[0].get("payload",{}) if ar and ar[0].get("status")=="ok" else {}; old=before_states[0] if before_states else {}; dx=v.get("x",0)-old.get("x",0) if v and old else 0; dy=v.get("y",0)-old.get("y",0) if v and old else 0
    response=entry.get("response",{}) if isinstance(entry.get("response"),dict) else {}
    tx=response.get("targetX"); ty=response.get("targetY")
    moved=bool(v and old and (abs(dx)>0.5 or abs(dy)>0.5))
    approaching=None
    before_distance=after_distance=None
    if moved and isinstance(tx,(int,float)) and isinstance(ty,(int,float)):
     before_distance=((tx-old.get("x",0))**2+(ty-old.get("y",0))**2)**0.5
     after_distance=((tx-v.get("x",0))**2+(ty-v.get("y",0))**2)**0.5
     approaching=after_distance<before_distance
    entry["readback"]={"before":{"x":old.get("x"),"y":old.get("y")},"after":{"x":v.get("x"),"y":v.get("y")},"delta":{"x":round(dx,2),"y":round(dy,2)},"target":{"x":tx,"y":ty},"distanceBefore":before_distance,"distanceAfter":after_distance,"approachingTarget":approaching}
    entry["verified"]=bool(moved and (approaching is not False))
  if status=="ok" and op in ("player.possess","player.moveTo","player.unpossess","plan.activate"):
   if op=="player.possess":
    pid=data.get("playerId"); previous=before_states[0].get("unitId") if before_states else None
    if isinstance(pid,int) and isinstance(previous,int) and pid not in ACTIVE_POSSESSIONS: ACTIVE_POSSESSIONS[pid]=previous
   entry["readback"]=readback_action(entry)
   entry["verified"]=bool(entry["readback"].get("verified"))
   if op=="player.possess" and entry["verified"] and ACTIVE_POSSESSIONS.get(data.get("playerId"))==data.get("targetId"):
    ACTIVE_POSSESSIONS.pop(data.get("playerId"),None)
   if op=="player.unpossess" and entry["verified"]: ACTIVE_POSSESSIONS.pop(data.get("playerId"),None)
  if status!="ok":
   entry["error"]=row.get("error",{}) if isinstance(row,dict) else {"message":"missing API response"}
   if op in ("build.queue.add","plan.restore") and entry["error"].get("code")=="PLAYER_NOT_BUILDER":
    BUILD_BLOCK_REASON=str(entry["error"].get("message","Local player is not controlling a builder unit."))
    BUILD_RETRY_AFTER=time.monotonic()+300.0
    log("BUILD_CAPABILITY_BLOCKED retry_after_seconds=300 reason="+BUILD_BLOCK_REASON[:240])
   remember_action_error(op,data,row if isinstance(row,dict) else {},label)
  if op=="world.query.blocksInRadius" and status=="ok":
   payload=row.get("payload",{}) if isinstance(row,dict) else {}
   blocks=list(payload.get("blocks",[])) if isinstance(payload,dict) else []
   total=int(payload.get("total",len(blocks))) if isinstance(payload,dict) else len(blocks)
   cursor=payload.get("cursor") if isinstance(payload,dict) else None
   has_more=bool(payload.get("hasMore")) if isinstance(payload,dict) else False
   pages=1
   while has_more and cursor and pages<MAX_SCAN_PAGES:
    page_rows=tty(["raw world.query.blocksInRadiusNext "+json.dumps({"cursor":cursor},separators=(",",":"))])
    page=page_rows[0] if page_rows else {}
    if not isinstance(page,dict) or page.get("status")!="ok":
     entry["pageError"]=(page.get("error") if isinstance(page,dict) else "missing page response")
     break
    page_payload=page.get("payload",{})
    if not isinstance(page_payload,dict): break
    page_blocks=page_payload.get("blocks",[])
    if isinstance(page_blocks,list): blocks.extend(page_blocks)
    cursor=page_payload.get("cursor",cursor)
    has_more=bool(page_payload.get("hasMore"))
    pages+=1
   ore_counts={}; ore_samples={}
   for block in blocks:
    if not isinstance(block,dict): continue
    ore=block.get("oreItem")
    if ore:
     ore_counts[str(ore)]=ore_counts.get(str(ore),0)+1
     if len(ore_samples.setdefault(str(ore),[]))<3:
      ore_samples[str(ore)].append({"x":block.get("x"),"y":block.get("y"),"block":block.get("block",block.get("blockName",block.get("type"))),
                                    "teamId":block.get("teamId",block.get("team")),"oreItem":ore})
   entry["scan"]={"pages":pages,"total":total,"read":len(blocks),"hasMore":has_more,"oreCounts":ore_counts,"oreSamples":ore_samples}
   log(("WORLD_SCAN_COMPLETE " if not has_more and len(blocks)>=total else "WORLD_SCAN_PARTIAL ")+label+" pages="+str(pages)+" read="+str(len(blocks))+"/"+str(total)+" hasMore="+str(has_more)+" ores="+json.dumps(ore_counts,separators=(",",":")))
   remember_scan(data,label,entry["scan"])
  if scan_started is not None: record_scan_duration(time.monotonic()-scan_started)
  executed.append(entry)
  log("ACTION "+label+" op="+op+" status="+str(status))
 for pid,restore_unit_id in list(ACTIVE_POSSESSIONS.items()):
  payload={"playerId":pid,"target":"unit","targetId":restore_unit_id}
  rows=tty(["raw player.possess "+json.dumps(payload,separators=(",",":"))]); row=rows[0] if rows else {}
  entry={"op":"player.possess","payload":payload,"status":row.get("status","missing"),"response":row.get("payload",{})}
  if entry["status"]=="ok":
   entry["readback"]=readback_action(entry); entry["verified"]=bool(entry["readback"].get("verified"))
   if entry["verified"]: ACTIVE_POSSESSIONS.pop(pid,None)
  else: entry["error"]=row.get("error",{})
  executed.append(entry); log("AUTO_RESTORE_PLAYER_UNIT player="+str(pid)+" unit="+str(restore_unit_id)+" verified="+str(entry.get("verified",False)))
 return executed

def readback_action(entry):
 op=entry.get("op"); payload=entry.get("payload",{}); response=entry.get("response",{})
 if entry.get("status")!="ok": return {"verified":False,"kind":"action-error","error":entry.get("error",{})}
 if op=="build.queue.add":
  rows=tty(['raw build.queue.list {}']); queue=rows[0].get("payload",{}) if rows else {}
  actual=queue.get("plans",[]) if isinstance(queue,dict) else []; matched=[]
  for plan in payload.get("plans",[]) if isinstance(payload.get("plans"),list) else []:
   found=any(isinstance(q,dict) and all(q.get(k)==plan.get(k) for k in ("x","y","type")) for q in actual)
   tile_rows=tty(['raw world.query.tile '+json.dumps({"x":plan.get("x"),"y":plan.get("y")},separators=(",",":"))])
   tile=tile_rows[0].get("payload",{}) if tile_rows else {}
   built=isinstance(tile,dict) and tile.get("type")==plan.get("type")
   matched.append({"x":plan.get("x"),"y":plan.get("y"),"type":plan.get("type"),"queued":found,"built":built,"tile":tile})
  return {"kind":"build-queue+tile","queueTotal":queue.get("total",0) if isinstance(queue,dict) else None,"plans":matched,"verified":bool(matched) and all(x["queued"] or x["built"] for x in matched)}
 if op=="unit.command":
  states=[]
  for uid in payload.get("ids",[]) if isinstance(payload.get("ids"),list) else []:
   rows=tty(['raw unit.getState '+json.dumps({"id":uid},separators=(",",":"))]); states.append(rows[0].get("payload",{}) if rows else {})
  target=payload.get("target")
  ok=bool(target) and bool(states) and all(isinstance(st.get("target"),dict) and abs(float(st["target"].get("x",1e9))-float(target.get("x",-1e9)))<=2 and abs(float(st["target"].get("y",1e9))-float(target.get("y",-1e9)))<=2 for st in states)
  return {"kind":"unit-state","states":states,"targetApplied":ok,"verified":ok}
 if op=="plan.activate":
  name=payload.get("name"); rows=tty(['raw plan.list {}']); plans=rows[0].get("payload",{}).get("plans",[]) if rows and rows[0].get("status")=="ok" else []
  plan=next((x for x in plans if x.get("name")==name),{})
  return {"kind":"plan-activation","plan":plan,"verified":bool(plan.get("active") is True)}
 if op=="player.possess":
  pid=payload.get("playerId"); target_id=payload.get("targetId"); time.sleep(0.75)
  rows=tty(['raw player.get '+json.dumps({"id":pid},separators=(",",":"))]); player=rows[0].get("payload",{}) if rows else {}
  return {"kind":"player-possession","player":player,"expectedUnitId":target_id,"verified":bool(player.get("unitId")==target_id)}
 if op=="player.unpossess":
  pid=payload.get("playerId"); expected=payload.get("restoreUnitId"); time.sleep(0.75)
  rows=tty(['raw player.get '+json.dumps({"id":pid},separators=(",",":"))]); player=rows[0].get("payload",{}) if rows else {}
  restored=player.get("unitId")==expected if isinstance(expected,int) else player.get("controllerType")=="Player" and isinstance(player.get("unitId"),int)
  return {"kind":"player-restored","player":player,"expectedUnitId":expected,"verified":bool(restored)}
 if op=="player.moveTo":
  pid=payload.get("playerId"); time.sleep(1.5)
  rows=tty(['raw player.get '+json.dumps({"id":pid},separators=(",",":"))]); after=rows[0].get("payload",{}) if rows else {}
  sx=response.get("x"); sy=response.get("y"); tx=response.get("targetX"); ty=response.get("targetY")
  moved=isinstance(after,dict) and isinstance(sx,(int,float)) and isinstance(sy,(int,float)) and (float(after.get("x",sx))-sx)**2+(float(after.get("y",sy))-sy)**2>4
  closer=False
  if moved and isinstance(tx,(int,float)) and isinstance(ty,(int,float)):
   closer=(tx-after.get("x",sx))**2+(ty-after.get("y",sy))**2 < (tx-sx)**2+(ty-sy)**2
  return {"kind":"player-position","before":{"x":sx,"y":sy},"after":{"x":after.get("x"),"y":after.get("y")} if isinstance(after,dict) else {},"target":{"x":tx,"y":ty},"moved":moved,"approachingTarget":closer,"verified":bool(moved and closer)}
 if op=="chat.send":
  mid=response.get("messageId"); rows=tty(['raw chat.messages '+json.dumps({"limit":50},separators=(",",":"))])
  messages=rows[0].get("payload",{}).get("messages",[]) if rows else []
  found=next((m for m in messages if isinstance(m,dict) and m.get("id")==mid),None)
  return {"kind":"chat-history","messageId":mid,"found":bool(found),"message":found or {},"verified":bool(mid and found)}
 return {"verified":False,"kind":"unsupported"}

def report_worker(worker_id, status, detail):
 if str(status).casefold() in ("ok","success","complete","completed"):
  evidence=False
  try:
   parsed=json.loads(str(detail)); audit=parsed.get("audit",[]) if isinstance(parsed,dict) else []
   readonly={"world.query.blocksInRadius","world.query.blocksInRect","world.query.tile","unit.list","unit.getState","player.list","resources.core","plan.list","build.queue.list","build.queue.status"}
   evidence=any(isinstance(row,dict) and isinstance(row.get("action"),dict) and row["action"].get("op") not in readonly and isinstance(row.get("readback"),dict) and row["readback"].get("verified") is True and row.get("stateChanged") is True for row in audit)
  except Exception: evidence=False
  if not evidence:
   status="error"; detail="action=none; readback=not-run; change=none; success report rejected"
 payload={"id":worker_id,"status":str(status)[:64],"detail":str(detail)[:1500]}
 result=tty(["raw worker.report "+json.dumps(payload,separators=(",",":"))])
 ok=bool(result and result[0].get("status")=="ok")
 log("WORKER_REPORT id="+worker_id+" worker_status="+str(status)+" api_status="+str(result[0].get("status") if result else "missing"))
 return ok

def choose_production_build(context):
 players=context.get("players",{}).get("players",[])
 agent=next((p for p in players if is_agent_player(p)),None)
 if not isinstance(agent,dict): return None
 team=agent.get("team")
 queue_rows=tty(['raw build.queue.list {}'])
 queue=queue_rows[0].get("payload",{}) if queue_rows else {}
 queued=queue.get("plans",[]) if isinstance(queue,dict) else []
 cores=[c for c in context.get("coreLocations",[]) if isinstance(c,dict) and c.get("teamId")==team]
 scans=context.get("recentScans",[])
 try:
  with open(FEEDBACK_FILE,"r",encoding="utf-8") as fh: persisted_scans=json.load(fh).get("recentScans",[])
 except Exception: persisted_scans=[]
 scans=(scans if isinstance(scans,list) else [])+(persisted_scans if isinstance(persisted_scans,list) else [])
 for scan in reversed(scans):
  samples=scan.get("oreSamples",{}) if isinstance(scan,dict) else {}
  for ore in ("lead","copper","titanium","coal"):
   for sample in samples.get(ore,[]) if isinstance(samples,dict) and isinstance(samples.get(ore),list) else []:
    if not isinstance(sample,dict) or sample.get("block")!="air" or sample.get("oreItem")!=ore: continue
    x=sample.get("x"); y=sample.get("y")
    if not isinstance(x,int) or not isinstance(y,int) or sample.get("teamId") not in (-1,team): continue
    if any(isinstance(q,dict) and abs(int(q.get("x",-99999))-x)<2 and abs(int(q.get("y",-99999))-y)<2 for q in queued): continue
    rows=tty(['raw world.query.blocksInRect '+json.dumps({"start":{"x":x,"y":y},"end":{"x":x+1,"y":y+1}},separators=(",",":"))])
    payload=rows[0].get("payload",{}) if rows else {}
    blocks=payload.get("blocks",[]) if isinstance(payload,dict) else []
    if len(blocks)!=4 or payload.get("hasMore"): continue
    if not all(isinstance(b,dict) and b.get("type")=="air" and b.get("oreItem")==ore and b.get("team")==-1 for b in blocks): continue
    near_rows=tty(["raw world.query.blocksInRect "+json.dumps({"start":{"x":max(0,x-3),"y":max(0,y-3)},"end":{"x":x+4,"y":y+4}},separators=(",",":"))])
    near_payload=near_rows[0].get("payload",{}) if near_rows else {}; near_blocks=near_payload.get("blocks",[]) if isinstance(near_payload,dict) else []
    if near_payload.get("hasMore") or any(isinstance(b,dict) and b.get("type")=="mechanical-drill" and b.get("team")==team for b in near_blocks): continue
    log("WORKER_PLAN_SELECTED worker=surge-production action=build.queue.add type=mechanical-drill ore="+ore+" x="+str(x)+" y="+str(y))
    return {"x":x,"y":y,"type":"mechanical-drill","ore":ore}
 log("WORKER_PLAN_BLOCKED worker=surge-production reason=no_verified_empty_ore_footprint")
 return None

def run_worker(worker, context):
 global BUILD_RETRY_AFTER, BUILD_BLOCK_REASON
 worker_id=str(worker.get("id","")); task=str(worker.get("task",""))
 if not worker_id or not task: return
 worker_context={"coreLocations":context.get("coreLocations",[]),"buildCapability":context.get("buildCapability",{}),"goal":context.get("goal","")}
 if worker_id=="surge-production":
  live_build=tty(["raw build.queue.status {}"])
  live_cap=live_build[0].get("payload",{}) if live_build and live_build[0].get("status")=="ok" else {}
  if isinstance(live_cap,dict) and live_cap:
   worker_context["buildCapability"]=live_cap
   if isinstance(live_cap.get("buildingSpeed"),(int,float)) and live_cap.get("buildingSpeed")>0:
    BUILD_RETRY_AFTER=0.0; BUILD_BLOCK_REASON=""
 agent_players=[x for x in context.get("players",{}).get("players",[]) if is_agent_player(x)]
 worker_context["players"]={"players":agent_players[:1]}
 worker_context["events"]=context.get("events",[])[-3:]
 worker_context["workerFindings"]=compact_value(context.get("workerFindings",[])[-3:],500)
 worker_context["recentScans"]=compact_value(context.get("recentScans",[])[-4:],600)
 worker_context["actionErrors"]=[{"op":e.get("op"),"code":(e.get("error") or {}).get("code"),"message":(e.get("error") or {}).get("message"),"localReason":e.get("localReason")} for e in context.get("actionErrors",[])[-2:] if isinstance(e,dict)]
 worker_context["resources"]=compact_value(context.get("resources",{}),350)
 worker_context["plans"]=compact_value(context.get("plans",{}),300)
 worker_context["building"]=compact_value(context.get("building",{}),300)
 worker_context["workers"]={"runnable":[{"id":worker_id,"task":task,"priority":worker.get("priority")} ]}
 worker_context["chat"]=[]
 worker_context["servers"]={}
 memory_context=context.get("memory",{}) if isinstance(context.get("memory"),dict) else {}
 worker_context["memory"]={"summary":str(memory_context.get("summary",""))[:220],"nextStep":str(memory_context.get("nextStep",""))[:100],"lastReason":str(memory_context.get("lastReason",""))[:120],"turn":memory_context.get("turn",0)}
 worker_context["activeWorker"]={"id":worker_id,"task":task,"priority":worker.get("priority"),"persistent":worker.get("persistent")}
 worker_context["coreWorldLocations"]=[{"tileX":c.get("x"),"tileY":c.get("y"),"x":int(c["x"])*8+4,"y":int(c["y"])*8+4} for c in context.get("coreLocations",[]) if isinstance(c,dict) and isinstance(c.get("x"),int) and isinstance(c.get("y"),int)]
 if worker_id=="surge-production":
  build_error=worker_context.get("buildCapability",{}).get("error",{}) if isinstance(worker_context.get("buildCapability"),dict) else {}
  if build_error.get("code")=="PLAYER_NOT_BUILDER" or BUILD_RETRY_AFTER>time.monotonic():
   directive="Production is BLOCKED: live build.queue.status reports PLAYER_NOT_BUILDER. Do not repeat build.queue.add or scan for ore. Report the exact builder-unit blocker; choose one safe non-build gameplay action only if it can be verified, otherwise report blocked/error."
  else:
   directive="Production execution: do not scan as the task. Reuse recentScans. teamId=-1 plus type=air means empty neutral terrain, NOT enemy ownership; verify ore with world.query.tile and the full footprint with world.query.blocksInRect. Never require empty ore tiles to have teamId=1. For copper/lead use mechanical-drill only on a verified 2x2 ore patch. If no useful copper/lead sample exists, inspect a full 3x3 empty reachable footprint and place one surge-smelter when core stock supports it; do not duplicate an existing surge-smelter. Queue one block with build.queue.add plans:[{x,y,type}]. Do not touch occupied tiles. If no useful ore sample exists, use ore find at most once, then choose another action. If build queue says PLAYER_NOT_BUILDER, report that exact blocker; never report success."
 elif worker_id=="explore":
  agent_player=next((p for p in context.get("players",{}).get("players",[]) if is_agent_player(p)),None)
  if isinstance(agent_player,dict):
   worker_context["agentPlayer"]=agent_player
   own_cores=[c for c in context.get("coreLocations",[]) if isinstance(c,dict) and c.get("teamId")==agent_player.get("team") and isinstance(c.get("x"),int) and isinstance(c.get("y"),int)]
   core=min(own_cores,key=lambda c:(c["x"]*8+4-float(agent_player.get("x",0)))**2+(c["y"]*8+4-float(agent_player.get("y",0)))**2) if own_cores else None
   fresh=choose_fresh_scan_center(core,context.get("coreLocations",[])) if core else None
   if fresh:
    dx=fresh["x"]*8+4-float(agent_player.get("x",0)); dy=fresh["y"]*8+4-float(agent_player.get("y",0)); dist=max(1.0,(dx*dx+dy*dy)**0.5)
    worker_context["exploreTarget"]={"x":round(float(agent_player.get("x",0))+dx/dist*96),"y":round(float(agent_player.get("y",0))+dy/dist*96)}
  directive="Exploration is a player-movement job, not a scan. Do not use unit.command or possession: remote CommandAI targets are overwritten and possession can replace the builder unit. Use player.moveTo with the supplied fresh-sector exploreTarget and live agentPlayer.id. The controller verifies coordinate delta and progress toward target. If target is missing, report a blocker; do not scan."
 elif worker_id=="defense-perimeter":
  agent_player=next((p for p in context.get("players",{}).get("players",[]) if is_agent_player(p)),None)
  if isinstance(agent_player,dict):
   worker_context["agentPlayer"]=agent_player
   worker_context["defenseTarget"]={"x":int(float(agent_player.get("x",0))+96),"y":int(float(agent_player.get("y",0))+32)}
  directive="Defense perimeter: do not repeat scans without a fresh threat event. If a verified threat event exists, move the configured local player to its observed world position using player.moveTo. Otherwise make one short patrol move toward the supplied defenseTarget using player.moveTo. Do not use unit.command or player.possess/unpossess. Verify player.get position delta; no action means error, not success."
 else:
  directive="Choose one concrete safe world action. Read-only inspection alone is not task completion."
 system=WORKER_SYSTEM+"\nDedicated worker "+worker_id+": "+directive+" Execute task: "+task+". Reports require action plus independent readback. Never report ok/completed for scans, waiting, or no-op."
 try:
  if worker_id in ("surge-production","explore","defense-perimeter"):
   answer={"memory":"Deterministic world-state task selection; action will be read back.","actions":[],"workerReports":[]}
   log("WORKER_FASTPATH id="+worker_id+" inference=skipped")
  else:
   answer=infer(worker_context,system)
  actions=answer.get("actions",[])
  if worker_id=="explore":
   player=worker_context.get("agentPlayer",{}); target=worker_context.get("exploreTarget",{})
   actions=[{"op":"player.moveTo","payload":{"playerId":player.get("id"),"mode":"to","target":target}}] if isinstance(player,dict) and isinstance(target,dict) and isinstance(target.get("x"),int) and isinstance(target.get("y"),int) else []
  elif worker_id=="defense-perimeter":
   player=worker_context.get("agentPlayer",{}); target=worker_context.get("defenseTarget",{})
   actions=[{"op":"player.moveTo","payload":{"playerId":player.get("id"),"mode":"to","target":target}}] if isinstance(player,dict) and isinstance(target,dict) and isinstance(target.get("x"),int) and isinstance(target.get("y"),int) else []
  elif worker_id=="surge-production":
   candidate=choose_production_build(context)
   player=worker_context.get("players",{}).get("players",[{}])[0] if worker_context.get("players",{}).get("players") else {}
   if candidate and isinstance(player,dict):
    actions=[{"op":"build.queue.add","payload":{"plans":[{"x":candidate["x"],"y":candidate["y"],"type":candidate["type"]}],"mode":"append"}}]
  if worker_id in ("explore","defense-perimeter") and isinstance(actions,list):
   actions=[a for a in actions if not (isinstance(a,dict) and a.get("op") in ("player.possess","player.unpossess"))]
  if not actions:
   agent=worker_context.get("agentPlayer",{}); target=worker_context.get("exploreTarget" if worker_id=="explore" else "defenseTarget",{})
   if isinstance(agent,dict) and isinstance(agent.get("id"),int) and isinstance(target,dict) and isinstance(target.get("x"),(int,float)) and isinstance(target.get("y"),(int,float)):
    actions=[{"op":"player.moveTo","payload":{"playerId":agent["id"],"mode":"to","target":{"x":int(target["x"]),"y":int(target["y"])}}}]
    log("WORKER_FALLBACK_MOVE id="+worker_id+" reason=model_returned_no_usable_action")
  results=execute_actions(actions,"worker:"+worker_id,
   allow_build=any(is_agent_player(p) for p in context.get("players",{}).get("players",[])),
   allow_player=any(is_agent_player(p) for p in context.get("players",{}).get("players",[])),
   core_locations=context.get("coreLocations",[]))
  audit=[]; verified=False; movement_verified=False; unit_command_verified=False; build_verified=False; possession_verified=False; restore_verified=True
  readonly={"world.query.blocksInRadius","world.query.blocksInRect","world.query.tile","unit.list","unit.getState","player.list","resources.core","plan.list","build.queue.list","build.queue.status"}
  for entry in results:
   row={"action":{"op":entry.get("op"),"payload":entry.get("payload",{})},"apiStatus":entry.get("status"),"apiResult":entry.get("response",{}),"error":entry.get("error",{})}
   if entry.get("status")=="ok" and entry.get("op") not in readonly:
    rb=entry.get("readback") or readback_action(entry); row["readback"]=rb; row["stateChanged"]=bool(entry.get("stateChanged",rb.get("verified")))
    if rb.get("verified"):
     verified=True
     movement_verified=movement_verified or entry.get("op")=="player.moveTo"
     unit_command_verified=unit_command_verified or entry.get("op")=="unit.command"
     build_verified=build_verified or entry.get("op")=="build.queue.add"
     possession_verified=possession_verified or entry.get("op")=="player.possess"
   elif entry.get("scan"):
    row["readback"]={"kind":"scan-only","scan":entry.get("scan"),"verified":False}
   audit.append(row)
  if worker_id in ("explore","defense-perimeter"):
   agent_player=next((p for p in context.get("players",{}).get("players",[]) if is_agent_player(p)),None)
   restore_id=worker_context.get("restoreBuilder",{}).get("id")
   possessed_id=next((e.get("payload",{}).get("targetId") for e in results if e.get("op")=="player.possess" and isinstance(e.get("payload"),dict)),None)
   if isinstance(restore_id,int) and isinstance(possessed_id,int) and possessed_id!=restore_id:
    current_rows=tty(['raw player.get '+json.dumps({"id":agent_player.get("id")},separators=(",",":"))])
    current=current_rows[0].get("payload",{}) if current_rows else {}
    if isinstance(current,dict) and current.get("unitId")!=restore_id:
     restore=execute_actions([{"op":"player.possess","payload":{"playerId":agent_player.get("id"),"target":"unit","targetId":restore_id}}],"worker:explore-restore",allow_player=True)
     for entry in restore:
      rb=entry.get("readback") or (readback_action(entry) if entry.get("status")=="ok" else {"verified":False,"error":entry.get("error",{})})
      audit.append({"action":{"op":"player.possess","payload":entry.get("payload",{})},"apiStatus":entry.get("status"),"readback":rb,"stateChanged":bool(rb.get("verified"))})
      restore_verified=bool(rb.get("verified"))
      if restore_verified: ACTIVE_POSSESSIONS.pop(agent_player.get("id"),None)
  if worker_id=="surge-production":
   verified=build_verified or movement_verified
   if build_verified:
    PRODUCTION_APPROACH_UNTIL=0.0
    PRODUCTION_COOLDOWN_UNTIL=time.monotonic()+45.0
   elif movement_verified:
    PRODUCTION_APPROACH_UNTIL=time.monotonic()+20.0
   elif not actions:
    PRODUCTION_COOLDOWN_UNTIL=time.monotonic()+30.0
  elif worker_id in ("explore","defense-perimeter"):
   possessed=possession_verified and isinstance(possessed_id,int) and isinstance(restore_id,int) and possessed_id!=restore_id
   verified=unit_command_verified or (possessed and movement_verified and restore_verified) or (not possession_verified and movement_verified)
  if not results: audit.append({"error":"No action selected; task failed."})
  elif not verified: audit.append({"error":"Required world mutation was not confirmed by independent readback."})
  build_error=worker_context.get("buildCapability",{}).get("error",{}) if isinstance(worker_context.get("buildCapability"),dict) else {}
  build_blocked=worker_id=="surge-production" and (build_error.get("code")=="PLAYER_NOT_BUILDER" or BUILD_RETRY_AFTER>time.monotonic())
  status="blocked" if build_blocked else ("completed" if verified else "error")
  detail=json.dumps({"audit":audit,"reason":str(answer.get("reason",""))[:160],"blocker":BUILD_BLOCK_REASON if build_blocked else build_error},ensure_ascii=False,separators=(",",":"))[:1450]
  report_worker(worker_id,status,detail)
  return answer
 except Exception as e:
  detail=type(e).__name__+": "+str(e)[:400]
  try: report_worker(worker_id,"error",detail)
  except Exception as report_error: log("WORKER_REPORT_ERROR id="+worker_id+" "+type(report_error).__name__+": "+str(report_error)[:240])
  log("WORKER_CYCLE_ERROR id="+worker_id+" "+detail)
  raise

def select_runnable_worker(workers, cursor=0):
 candidates=[w for w in workers if isinstance(w,dict) and w.get("id") and w.get("task") and w.get("state")=="RUNNING"]
 candidates.sort(key=lambda w:(-int(w.get("priority",0)),str(w.get("id",""))))
 now=time.monotonic()
 if now<PRODUCTION_COOLDOWN_UNTIL:
  candidates=[w for w in candidates if w.get("id")!="surge-production"]
 elif now<PRODUCTION_APPROACH_UNTIL:
  production=[w for w in candidates if w.get("id")=="surge-production"]
  if production: candidates=production
 if not candidates: return None,0
 index=cursor % len(candidates)
 return candidates[index],(index+1)%len(candidates)

def ollama_keepalive(seconds):
 body=json.dumps({"model":MODEL,"prompt":"","stream":False,"think":False,"keep_alive":seconds,"options":{"num_predict":1}}).encode()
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

def parse_mindustry_text(value):
 raw=str(value or "")
 segments=[]; plain=[]; color=None; cursor=0
 for match in re.finditer(r"\[([A-Za-z0-9#]{1,16})\]|\[\]", raw):
  chunk=raw[cursor:match.start()]
  if chunk:
   segments.append({"text":chunk,"color":color or "default"}); plain.append(chunk)
  token=match.group(0)
  color=(match.group(1) if match.group(1) else None)
  cursor=match.end()
 tail=raw[cursor:]
 if tail:
  segments.append({"text":tail,"color":color or "default"}); plain.append(tail)
 return {"raw":raw,"plain":"".join(plain),"segments":segments}

def fast_chat_reply(messages):
 if not isinstance(messages,list) or len(messages)!=1: return None
 value=str(messages[0].get("textPlain", parse_mindustry_text(messages[0].get("text", ""))["plain"])).strip().casefold()
 if re.fullmatch(r"[\W_]*(привет|прив|здравствуй(?:те)?|доброе утро|добрый день|добрый вечер|hello|hi|hey|ку|здарова)[\W_]*", value, re.I):
  return "Привет! Я на связи. Что нужно сделать в игре?"
 if re.search(r"(кто ты|какой ты ии|ты кто|что ты умеешь|who are you)", value, re.I):
  return "Я игровой ИИ-агент Mindustry. Могу исследовать карту, следить за ресурсами, планировать производство и помогать с защитой базы."
 if re.search(r"(что такое|что значит|объясни).*?(surge alloy|сердж[ -]?аллой|серджевый сплав)", value, re.I):
  return "Surge Alloy (сердж-сплав) — продвинутый материал Mindustry для мощных турелей, построек и высокоуровневых юнитов. Его производят в Surge Smelter; для этого нужны несколько базовых и редких ресурсов."
 if re.search(r"(что такое|что значит|объясни).*?(бериллий|beryllium)", value, re.I):
  return "Бериллий — ресурс планеты Erekir. Он нужен для многих построек и производственных цепочек; его добывают буром на месторождениях бериллия. Могу просканировать сектор и найти ближайшее месторождение."
 return None

def normalize_chat_messages(items):
 normalized=[]
 for item in items if isinstance(items,list) else []:
  if not isinstance(item,dict): continue
  if isinstance(item.get("event"),dict): data=item["event"]
  else: data=item.get("data") if isinstance(item.get("data"),dict) else item
  nested=data.get("messages")
  if isinstance(nested,list): normalized.extend(normalize_chat_messages(nested)); continue
  text_value=data.get("text",data.get("message",data.get("content")))
  if text_value is None: continue
  row={k:data.get(k) for k in ("id","sequence","time","playerId","playerName","team","teamId","text","isAdmin") if data.get(k) is not None}
  parsed=parse_mindustry_text(row.get("text", "")); row["textRaw"]=parsed["raw"]; row["textPlain"]=parsed["plain"]; row["textSegments"]=parsed["segments"]
  name=parse_mindustry_text(row.get("playerName", "")); row["playerNamePlain"]=name["plain"]; row["playerNameSegments"]=name["segments"]
  normalized.append(row)
 return normalized

def recover_pending_chat(memory):
 # Chat is intentionally volatile: never replay old messages after restart.
 memory.pop("recentChat", None); memory.pop("pendingChat", None)
 return []

def append_chat_messages(memory, items):
 memory.pop("recentChat", None); memory.pop("pendingChat", None)
 added=[]
 for message in normalize_chat_messages(items):
  sender=str(message.get("playerName", ""))
  if AGENT_PLAYER_NAME and AGENT_PLAYER_NAME.casefold() in sender.casefold(): continue
  aliases=[str(message.get("id")),str(message.get("sequence")),str((message.get("playerName"),message.get("time"),message.get("text")))]
  aliases=[x for x in aliases if x and x!="None"]
  if any(key in CHAT_SEEN for key in aliases): continue
  CHAT_SEEN.update(aliases); message["_controllerReceivedMonotonic"]=time.monotonic(); added.append(message)
 if len(CHAT_SEEN)>4096: CHAT_SEEN.clear()
 return added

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
 error=(result.get("error") or {}).get("code")
 if error in ("SNAPSHOT_NOT_FOUND","BOOTSTRAP_REQUIRED","PROVIDER_RESTARTED"):
  return snapshot_cursor,{},error
 return snapshot_cursor,{},error or "SNAPSHOT_MISSING_RESPONSE"

def main():
 global API_UNREACHABLE,API_RETRY_AT,snapshot_cursor,PLAYER_UNAVAILABLE_LOGGED
 ROOT.mkdir(parents=True,exist_ok=True); STOP.unlink(missing_ok=True); PID.write_text(str(os.getpid()))
 last_snapshot=0; last_state=0; last_server_check=0; last_state_payload={}; failures=0; server_payload={}; inference_executor=concurrent.futures.ThreadPoolExecutor(max_workers=8); inference_future=None; chat_futures=[]; chat_inbox=[]; last_chat_submit=0.0; worker_futures={}; CHAT_SEEN.clear(); worker_cursor=0; pending_context=None; force_main=False; memory=load_json(MEMORY_FILE,{"summary":"Fresh start","openTasks":[],"nextStep":"Inspect game state","recentEvents":[],"pendingEvents":[],"turn":0}); recover_pending_chat(memory); save_json(MEMORY_FILE,memory); snapshot_cursor=load_json(SNAPSHOT_FILE,{}).get("snapshotId")
 log("START model="+MODEL+" gpu_endpoint="+OLLAMA+" think=false keep_alive=forever_while_controller_active")
 try:
  server_payload={}; last_server_check=0.0
  try:
   server_payload=server_state()
   last_server_check=time.monotonic()
   log("STARTUP_SERVER_CHECK target="+TARGET_SERVER_ID+" complete")
  except Exception as e:
   log_classified("STARTUP_SERVER_SWITCH_PENDING",type(e).__name__+": "+str(e)[:240],interval=30)
  threading.Thread(target=keepalive_background,name="mlogly-model-keepalive",daemon=True).start()
  log("MODEL_KEEPALIVE_BACKGROUND started; controller loop is not blocked; think=false")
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
      chats=append_chat_messages(memory,deltas.get("chat",[]))
      if chats: chat_inbox.extend(chats); log("CHAT_RECEIVED source=snapshot count="+str(len(chats))+" handoff=immediate")
      if added:
       memory["lastEventAt"]=int(time.time()*1000)
       if any(x.get("type") in ("messages","attention") for x in added if isinstance(x,dict)):
        force_main=True
      save_json(MEMORY_FILE,memory)
      log("SNAPSHOT_DELTA id="+str(snapshot_cursor)+" changes="+str(len(added))+" chat="+str(len(chats))+" blocks="+str(len(deltas.get("blockChanges",[])) if isinstance(deltas.get("blockChanges"),list) else 0))
     last_snapshot=time.monotonic()
    events=tty(['raw event.feed.poll {"limit":64}'])
    event_payload=events[0].get("payload",{}) if events else {}
    feed_events=event_payload.get("events",[]) if isinstance(event_payload,dict) else []
    urgent=any(e.get("priority")=="high" for e in feed_events if isinstance(e,dict))
    feed_chat=[]
    for envelope in feed_events:
     if not isinstance(envelope,dict): continue
     event=envelope.get("event",envelope.get("data",envelope))
     if isinstance(event,dict) and event.get("type") in ("chatBatch","chat","chatMessage"):
      feed_chat.extend(normalize_chat_messages([event]))
    new_feed_chat=append_chat_messages(memory,feed_chat)
    if new_feed_chat:
     chat_inbox.extend(new_feed_chat); log("CHAT_RECEIVED source=event-feed count="+str(len(new_feed_chat))+" handoff=immediate")
    if time.monotonic()-last_server_check>=SERVER_CHECK_SECONDS:
     server_payload=server_state(); last_server_check=time.monotonic()
    for worker_id,future in list(worker_futures.items()):
     if future.done():
      try:
       future.result()
       log("WORKER_CYCLE_DONE id="+str(worker_id))
      except Exception as e:
       log("WORKER_CYCLE_FAILED id="+str(worker_id)+" "+type(e).__name__+": "+str(e)[:300])
      del worker_futures[worker_id]
    if inference_future is not None and inference_future.done():
     try:
      answer=inference_future.result()
      context=pending_context
      if answer.get("memory"): memory["summary"]=str(answer["memory"])[:600]
      memory["lastReason"]=str(answer.get("reason",answer.get("memory","")))[:1000]
      memory["turn"]=int(memory.get("turn",0))+1
      actions=answer.get("actions",[])
      agent_present=any(is_agent_player(p) for p in context["players"].get("players",[]))
      allow_chat=agent_present and any(re.search(r"\b(mloglyagent|mlogly|бот|агент)\b",str(m.get("message",m.get("text",m.get("content","")))),re.I) for m in context.get("chat",[])[-10:])
      execute_actions(actions,"main",allow_chat=bool(context.get("chat")),allow_build=agent_present,allow_player=agent_present,core_locations=context.get("coreLocations",[]))
      runnable_ids={str(w.get("id")) for w in context.get("workers",{}).get("runnable",[]) if isinstance(w,dict)}
      report_signatures=memory.setdefault("workerReportSignatures",{})
      worker_reports=0
      for report in (answer.get("workerReports",[]) if context.get("activeWorker") else []):
       if not isinstance(report,dict): continue
       worker_id=str(report.get("id","")); status=str(report.get("status","tick"))[:64]; detail=str(report.get("detail",""))[:1500]
       if worker_id not in runnable_ids or not detail: continue
       signature=status+"|"+detail
       if report_signatures.get(worker_id)==signature: continue
       if report_worker(worker_id,status,detail):
        report_signatures[worker_id]=signature; worker_reports+=1
      event_count=int(context.get("_pendingEventCount",0))
      if event_count: del memory["pendingEvents"][:event_count]
      memory["lastActions"]=[{"op":x.get("op"),"payload":x.get("payload",{})} for x in actions[:4] if isinstance(x,dict)]
      save_json(MEMORY_FILE,memory)
      idle=not context["events"] and not context["chat"] and not actions and not worker_reports
      log("INFERENCE_DONE turn="+str(memory["turn"])+" idle="+str(idle)+" events="+str(len(context["events"]))+" chat="+str(len(context["chat"]))+" players="+str(len(context["players"].get("players",[])))+" actions="+str(min(4,len(actions)))+" worker_reports="+str(worker_reports))
     except Exception as e:
      log("INFERENCE_ERROR "+type(e).__name__+": "+str(e)[:400])
     inference_future=None; pending_context=None; force_main=False
    for chat_future,context,submitted_at in list(chat_futures):
     if chat_future.done():
      try:
       answer=chat_future.result(); actions=answer.get("actions",[])
       agent_present=any(is_agent_player(p) for p in context.get("players",{}).get("players",[]))
       recipient=next((m.get("playerId") for m in reversed(context.get("chat",[])) if isinstance(m,dict) and isinstance(m.get("playerId"),int)),None)
       chat_results=execute_actions(actions,"chat-interrupt",allow_chat=bool(context.get("chat")),allow_build=agent_present,allow_player=agent_present,chat_recipient_id=recipient)
       sent_entry=next((x for x in chat_results if x.get("op")=="chat.send" and x.get("status")=="ok"),None)
       sent=bool(sent_entry and readback_action(sent_entry).get("verified"))
       if sent_entry: log("CHAT_READBACK verified="+str(sent))
       if not sent and context.get("chat"):
        fallback=fast_chat_reply(context.get("chat",[])) or "Принял сообщение. Проверяю состояние игры и доступные действия."
        retry=execute_actions([{"op":"chat.send","payload":{"message":fallback}}],"chat-fallback",allow_chat=True,chat_recipient_id=recipient)
        retry_entry=next((x for x in retry if x.get("op")=="chat.send" and x.get("status")=="ok"),None)
        retry_verified=bool(retry_entry and readback_action(retry_entry).get("verified"))
        log("CHAT_FALLBACK_SENT verified="+str(retry_verified))
       if answer.get("memory"): memory["summary"]=str(answer["memory"])[:600]
       save_json(MEMORY_FILE,memory)
       log("CHAT_INFERENCE_DONE messages="+str(len(context.get("chat",[])))+" latency_ms="+str(int((time.monotonic()-submitted_at)*1000))+" actions="+str(len(actions)))
      except Exception as e: log("CHAT_INFERENCE_ERROR "+type(e).__name__+": "+str(e)[:400])
      chat_futures.remove((chat_future,context,submitted_at))
    while chat_inbox and len(chat_futures)<8:
     message=chat_inbox.pop(0)
     state_rows=tty(["raw player.list {}","raw resources.core {}","raw unit.list {}"])
     state_map={str(x.get("op")):x.get("payload",{}) for x in state_rows if x.get("status")=="ok"}
     context={"goal":"Handle this single incoming player message immediately. Interpret Mindustry color tags: [color] applies until [] reset. Reply directly. Use gameplay operations for explicit, safe game requests.","chat":[message],"players":state_map.get("player.list",{}),"agentPlayer":next((p for p in state_map.get("player.list",{}).get("players",[]) if is_agent_player(p)),{}),"resources":compact_value(state_map.get("resources.core",{}),700),"units":compact_value(state_map.get("unit.list",{}),2200),"memory":{"summary":str(memory.get("summary",""))[:500],"openTasks":memory.get("openTasks",[])[:5],"lastReason":str(memory.get("lastReason",""))[:300]}}
     chat_system=("You are the in-game Mindustry gameplay agent. Process exactly this one new message now; never wait to batch it. Always include one chat.send response with payload.message (never payload.text). Execute the requested safe gameplay action in the same response when possible. Available gameplay plugin operations: unit.list, unit.getState, unit.command, unit.control, unit.controlMultiple, player.moveTo, world.query.tile, world.query.blocksInRadius, resources.core, build.queue.add, plan.activate. Use only observed player/unit IDs and coordinates; command only allied units. [color] tags color following text; [] resets default. Return JSON with memory, actions, workerReports. Exact operations: chat.send, unit.list, unit.getState, unit.command, unit.control, unit.controlMultiple, player.moveTo, world.query.tile, world.query.blocksInRadius, resources.core, build.queue.add, plan.activate.")
     submitted_at=time.monotonic(); future=inference_executor.submit(infer,context,chat_system,160); chat_futures.append((future,context,submitted_at))
     log("CHAT_INFERENCE_SUBMITTED messages=1 immediate=true inflight="+str(len(chat_futures)))
    if inference_future is None and not chat_futures and not chat_inbox and (force_main or time.monotonic()-last_state>=SUMMARY_SECONDS):
     rows=tty(['raw resources.core {}','raw resources.all {}','raw player.list {}','raw worker.list {}','raw plan.list {}'])
     last_state_payload={str(x.get("op")):x.get("payload",{}) for x in rows if x.get("status")=="ok"}
     agent_present=any(is_agent_player(p) for p in last_state_payload.get("player.list",{}).get("players",[]))
     world_ready=agent_present and bool(last_state_payload.get("resources.all",{}).get("cores",[]))
     if agent_present:
      PLAYER_UNAVAILABLE_LOGGED=False
      if time.monotonic()>=PLAYER_RETRY_AFTER:
       queue_rows=tty(['raw build.queue.status {}'])
       if queue_rows:
        if queue_rows[0].get("status")=="ok":
         qpayload=queue_rows[0].get("payload",{}); last_state_payload["build.queue.status"]=qpayload
        else: last_state_payload["build.queue.status.error"]=queue_rows[0].get("error",{})
     pending_for_context=[e for e in memory.get("pendingEvents",[]) if actionable_event(e)][:4]
     context={
      "goal":"Execute one concrete gameplay task per cycle. Select a safe action, perform it, independently read back the world state, and report action/payload, readback and measured state change. Scanning is only a prerequisite, never a completed task; deduplicate areas and keep scan time under 30%. If construction is blocked by PLAYER_NOT_BUILDER, stop retrying and choose verified movement/defense. Never report success for empty actions or API ok without world readback.",
      "events":[compact_event(x) for x in (pending_for_context+[e for e in event_payload.get("events",[])[-1:] if isinstance(e,dict) and e.get("status")!="NOT_COLLECTED"])],
      "snapshot":[],
      "_pendingEventCount":len(pending_for_context),
      "_immediate_followup":bool(force_main),
      "resources":compact_value(last_state_payload.get("resources.core",{}),500),
      "coreLocations":[{"x":c.get("x"),"y":c.get("y"),"teamId":c.get("teamId")} for c in last_state_payload.get("resources.all",{}).get("cores",[])[:24] if isinstance(c,dict) and c.get("teamId")==next((p.get("team") for p in last_state_payload.get("player.list",{}).get("players",[]) if is_agent_player(p)),None)],
      "players":{"players":[{k:p.get(k) for k in ("id","name","team","x","y","health","dead","unitId")} for p in last_state_payload.get("player.list",{}).get("players",[])[:3]]},
      "workers":{"runnable":[{k:w.get(k) for k in ("id","task","priority","persistent")} for w in last_state_payload.get("worker.list",{}).get("runnable",[])[:4]]},
      "workerFindings":compact_value(last_state_payload.get("worker.list",{}).get("reports",[])[-3:],500),
      "plans":compact_value(last_state_payload.get("plan.list",{}),300),
      "building":compact_value(last_state_payload.get("build.queue.status",{}),300),
      "buildCapability":{"available":bool(last_state_payload.get("build.queue.status")) and not bool(last_state_payload.get("build.queue.status.error")),"error":last_state_payload.get("build.queue.status.error",{})},
      "actionErrors":[{"op":e.get("op"),"code":(e.get("error") or {}).get("code"),"message":(e.get("error") or {}).get("message"),"localReason":e.get("localReason")} for e in load_json(FEEDBACK_FILE,{"actionErrors":[]}).get("actionErrors",[])[-2:] if isinstance(e,dict)],
      "recentScans":compact_value(load_json(FEEDBACK_FILE,{"recentScans":[]}).get("recentScans",[])[-5:],650),
      "chat":[],
      "servers":compact_value(server_payload,250),
      "memory":{"summary":str(memory.get("summary",""))[:300],"openTasks":memory.get("openTasks",[])[:3],"nextStep":str(memory.get("nextStep",""))[:120],"lastReason":str(memory.get("lastReason",""))[:150],"lastActions":memory.get("lastActions",[])[:1],"turn":memory.get("turn",0)}
     }
     runnable=last_state_payload.get("worker.list",{}).get("runnable",[])
     if inference_future is None and world_ready and force_main:
      inference_future=inference_executor.submit(infer,context)
      pending_context=context; force_main=False
      log("INFERENCE_SUBMITTED events="+str(len(context["events"]))+" chat="+str(len(context["chat"]))+" players="+str(len(context["players"].get("players",[])))+" memory_turn="+str(memory.get("turn",0)))
     if runnable and world_ready and not worker_futures:
      worker,worker_cursor=select_runnable_worker(runnable,worker_cursor)
      if isinstance(worker,dict):
       wid=str(worker.get("id",""))
       if wid:
        worker_futures[wid]=inference_executor.submit(run_worker,worker,context)
        log("WORKER_CYCLE_SUBMITTED id="+wid+" priority="+str(worker.get("priority",0))+" players="+str(len(context["players"].get("players",[])))+" scheduler=round-robin-independent")
     last_state=time.monotonic()
    failures=0
    time.sleep(0.25 if urgent or new_feed_chat else 0.5)
   except ApiUnavailable as e:
    log_classified("API_WAIT",str(e),interval=60)
    time.sleep(min(2.0,max(0.25,API_RETRY_AT-time.monotonic())) if API_RETRY_AT else 2.0)
   except Exception as e:
    failures+=1; log("ERROR "+type(e).__name__+": "+str(e)[:400]); time.sleep(min(30,2**min(failures,5)))
 finally:
  PID.unlink(missing_ok=True); log("STOP model_keep_alive_preserved")

if __name__=="__main__": main()
