#!/usr/bin/env python3
"""Persistent local Qwen controller. Agent API traffic is exclusively through agent-tty batch files."""
import json, os, pathlib, subprocess, time, threading, urllib.request, urllib.error, uuid, sys, re, concurrent.futures
ROOT=pathlib.Path.home()/".local/share/Mindustry/mods/mlogly-agent"
LOG=ROOT/"ai-controller.log"; STOP=ROOT/"ai-controller.stop"; PID=ROOT/"ai-controller.pid"; MEMORY_FILE=ROOT/"ai-memory.json"; SNAPSHOT_FILE=ROOT/"snapshot-cursor.json"; FEEDBACK_FILE=ROOT/"action-feedback.json"; FEEDBACK_LOCK=threading.RLock()
MODEL=os.getenv("MLOGLY_MODEL","qwen3.5:4b"); OLLAMA=os.getenv("OLLAMA_HOST","http://127.0.0.1:11435")
WORKERS_ENABLED=False
OPS=pathlib.Path("/tmp/ops.txt"); SUMMARY_SECONDS=15; SERVER_CHECK_SECONDS=60; SERVER_JOIN_RETRY_SECONDS=300.0; SERVER_JOIN_RETRY_UNTIL=0.0; API_MIN_INTERVAL=0.25; LAST_API_CALL=0.0; API_LOCK=threading.RLock(); OPERATION_HELP_CACHE={}
TARGET_SERVER_ID="31.76.108.228:6003"; AGENT_PLAYER_NAME=os.getenv("MLOGLY_AGENT_PLAYER_NAME","Surge Ylloy"); SERVER_SESSION_FILE=ROOT/"server-session.json"
ALLOWED={"game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicSearch","game.schematicPlace","game.undo","game.redo","unit.list","unit.getState","unit.command","unit.control","unit.controlMultiple","player.possess","player.unpossess","player.moveTo","build.queue.add","build.queue.list","build.queue.status","build.queue.remove","build.queue.clear","resources.core","resources.all","player.list","world.info","world.query.tile","world.query.blocksInRadius","world.query.blocksInRadiusNext","world.query.blocksInRect","world.query.worldSnapshot","world.query.links","worker.register","worker.pause","worker.resume","worker.stop","worker.remove","worker.report","worker.list","plan.list","plan.get","plan.save","plan.delete","plan.restore","plan.pause","plan.resume","plan.activate","chat.send"}
BUILD_PLAN_OPERATIONS={"build.queue.add","game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicPlace","plan.restore"}
BUILD_QUEUE_MUTATIONS=BUILD_PLAN_OPERATIONS|{"game.undo","game.redo","build.queue.remove","build.queue.clear"}
MODEL_ALLOWED={"game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicSearch","game.schematicPlace","game.undo","game.redo","build.queue.remove","build.queue.clear","plan.save","plan.delete","plan.restore","player.moveTo","chat.send"}
READ_ONLY_OPERATIONS={"game.schematicSearch","world.info","world.query.tile","world.query.blocksInRadius","world.query.blocksInRadiusNext","world.query.blocksInRect","world.query.worldSnapshot","world.query.links","unit.list","unit.getState","player.list","resources.core","resources.all","build.queue.list","build.queue.status","plan.list","plan.get"}
MAX_SCAN_PAGES=32
SCAN_BUDGET_WINDOW=60.0; SCAN_BUDGET_RATIO=0.30; SCAN_DURATION_SAMPLES=[]; SCAN_BUDGET_LOCK=threading.RLock(); ACTIVE_POSSESSIONS={}
CHAT_SEEN={}
EVENT_SEEN={}
CHAT_DEDUPE_WINDOW=60.0
CHAT_ID_DEDUPE_WINDOW=600.0
WORLD_WIDTH=0; WORLD_HEIGHT=0; WORLD_READY=None
SYSTEM='''Mindustry agent: one Qwen inference executor, one action per turn. Use the event feed; never poll snapshots or scan tiles one by one. Prefer server-side macros: game.fillArea {x1,y1,x2,y2,type}; game.autodrill {x1,y1,x2,y2,ore:string,output:{x,y},maxDrills?} (drills plus bridge conveyors); game.powerRoute {from:{x,y},to:{x,y},nodeType?} (route nodes connect only to each other); game.conveyorRoute {start,end,type,allowBridges?}; game.schematicSearch {query,limit?}; game.schematicPlace {name,x,y,mode?}. Use mode=preview before writes. Check available resources after queued reservations. Named-plan selection is not construction: if a required saved plan is selected and the queue is empty, use plan.restore. Undo/redo count 1..32 queue edits only. A failed disposable plan does not block or cancel the user's goal. Verify builds with queue and batched world readback; report only verified facts. Move only via player.moveTo with observed world-unit coordinates. No unit controls, workers or planner. chat.send is only for incoming chat when no game action is needed; never send generic acknowledgements. Return compact memory and one action.'''
WORKER_SYSTEM = SYSTEM  # legacy alias; no worker inference executor exists
SYSTEM += "\nExact operations: " + ", ".join(sorted(MODEL_ALLOWED))

OUTPUT_SCHEMA={
 "type":"object",
 "properties":{
  "memory":{"type":"string","maxLength":100},
  "actions":{"type":"array","items":{"type":"object","properties":{"op":{"type":"string","enum":sorted(MODEL_ALLOWED)},"payload":{"type":"object"}},"required":["op","payload"]},"maxItems":1},
 },
 "required":["memory","actions"]
}

COMPACT_OUTPUT_SCHEMA={
 "type":"object",
 "properties":{
  "memory":{"type":"string","maxLength":80},
  "actions":{"type":"array","items":{"type":"object","properties":{"op":{"type":"string","enum":sorted(MODEL_ALLOWED)},"payload":{"type":"object"}},"required":["op","payload"]},"maxItems":1},
 },
 "required":["memory","actions"]
}
def schema_without_chat_send(schema):
 result=json.loads(json.dumps(schema))
 op_schema=result["properties"]["actions"]["items"]["properties"]["op"]
 op_schema["enum"]=[op for op in op_schema.get("enum",[]) if op!="chat.send"]
 return result

GAMEPLAY_OUTPUT_SCHEMA=schema_without_chat_send(OUTPUT_SCHEMA)
COMPACT_GAMEPLAY_OUTPUT_SCHEMA=schema_without_chat_send(COMPACT_OUTPUT_SCHEMA)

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
ACTIONABLE_EVENT_CATEGORIES={"messages","blockChanges","attention","chat"}
METRICS={"inference":0,"empty_inference":0,"blocked":0,"actions":0,"verified_actions":0}
METRICS_LOCK=threading.RLock()

def metric_add(key, amount=1):
 with METRICS_LOCK: METRICS[key]=METRICS.get(key,0)+amount

def metric_log(reason):
 with METRICS_LOCK: snapshot=dict(METRICS)
 log("METRICS reason="+str(reason)+" "+" ".join(k+"="+str(snapshot[k]) for k in ("inference","empty_inference","blocked","actions","verified_actions")))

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
 if kind=="blockChanges": return False  # bulk tile deltas are verified by readback, not sent to Qwen one tile at a time
 if kind in ACTIONABLE_EVENT_CATEGORIES: return True
 if kind=="processorNotifications":
  data=event.get("data",{})
  return isinstance(data,dict) and str(data.get("status",""))!="NOT_COLLECTED"
 return False

def inference_due(initial_pending, force_main, events, chat, cooldown_remaining):
 has_new_input=bool(events) or bool(chat) or bool(force_main)
 if float(cooldown_remaining or 0)>0 and not has_new_input:
  return False
 return bool(initial_pending or has_new_input)

def worker_goal_mismatch(goal, task):
 # The deterministic surge-production path only knows common-ore mechanical drills.
 # It must never pretend that such a drill advances a thorium-reactor goal.
 return bool(re.search(r"thorium|reactor|торий|реактор",str(goal or ""),re.I))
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
 value["actions"]=normalized[:1]; value["workerReports"]=[r for r in reports if isinstance(r,dict)][:3]
 return value

def compact_inference_context(context):
 memory=context.get("memory",{}) if isinstance(context.get("memory",{}),dict) else {}
 players=context.get("players",{}).get("players",[]) if isinstance(context.get("players",{}),dict) else []
 agent=context.get("agentPlayer",{}) if isinstance(context.get("agentPlayer",{}),dict) else {}
 if not agent: agent=next((p for p in players if is_agent_player(p)),{})
 cores=context.get("coreLocations",[]) if isinstance(context.get("coreLocations",[]),list) else []
 compact_memory={"summary":str(memory.get("summary",""))[:120],"nextStep":str(memory.get("nextStep",""))[:80],"lastActionResults":memory.get("lastActionResults",[])[:2],"turn":memory.get("turn",0)}
 for key in ("blockedGoal","blockedPlan","failedStrategy"):
  if isinstance(memory.get(key),dict) and memory.get(key): compact_memory[key]=compact_value(memory[key],180)
 return {
  "goal":str(context.get("goal",""))[:100],
  "agentPlayer":{k:agent.get(k) for k in ("id","team","x","y","tileX","tileY","unitId")},

  "coreLocations":[{k:c.get(k) for k in ("x","y","teamId")} for c in cores[:4] if isinstance(c,dict)],
  "resources":context.get("resources",{}),
  "buildCapability":{k:context.get("buildCapability",{}).get(k) for k in ("buildingSpeed","unitId","error") if isinstance(context.get("buildCapability"),dict)},
  "buildQueue":context.get("buildQueue",{}),
  "building":context.get("building",{}),
  "plans":context.get("plans",{}),
  "exploreTarget":context.get("exploreTarget",{}) if isinstance(context.get("exploreTarget",{}),dict) else {},
  "recentScans":[{k:scan.get(k) for k in ("x","y","radius","oreCounts","oreSamples")} for scan in context.get("recentScans",[])[-1:] if isinstance(scan,dict)] if isinstance(context.get("recentScans",[]),list) else [],
  "events":[compact_event(e) for e in context.get("events",[])[-2:] if isinstance(e,dict)] if isinstance(context.get("events",[]),list) else [],
  "chat":context.get("chat",[])[-2:] if isinstance(context.get("chat",[]),list) else [],
  "actionErrors":context.get("actionErrors",[])[-1:] if isinstance(context.get("actionErrors",[]),list) else [],
  "memory":compact_memory
 }

def choose_restore_plan_action(context,memory):
 if context.get("chat") or WORLD_READY is False: return None
 blocked=memory.get("blockedPlan",{}) if isinstance(memory.get("blockedPlan"),dict) else {}
 name=blocked.get("name")
 if isinstance(name,str) and name:
  capability=context.get("buildCapability",{}) if isinstance(context.get("buildCapability",{}),dict) else {}
  if capability and (not capability.get("available") or capability.get("error")): return None
  # Re-read live state: the inference context may contain a stale queue snapshot.
  queue_rows=tty(['raw build.queue.list {}'])
  queue=queue_rows[0].get("payload",{}) if queue_rows and queue_rows[0].get("status")=="ok" else {}
  if not isinstance(queue,dict): return None
  if queue.get("plans"): return None
  if queue.get("syncState")!="unitBuildQueue+previewSnapshot":
   blocked["status"]="WAITING_FOR_MOD_RELOAD";memory["blockedPlan"]=blocked
   memory["nextStep"]="The running Mindustry API still exposes the old local-only build queue. Do not retry the saved plan or clear the player's queue. Wait until build.queue.list reports syncState=playerPreviewSnapshot after the installed mod JAR is loaded, then submit only missing blocks through build.queue.add."
   log("PLAN_RESTORE_WAITING_FOR_MOD_RELOAD name="+name)
   return None
  rows=tty(['raw plan.get '+json.dumps({"name":name},separators=(",",":"))])
  payload=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}
  blocks=payload.get("blocks",[]) if isinstance(payload,dict) else []
  if not isinstance(blocks,list) or not blocks: return None
  missing=[]
  for block in blocks:
   if not isinstance(block,dict) or not isinstance(block.get("x"),int) or not isinstance(block.get("y"),int) or not isinstance(block.get("type"),str): continue
   tile_rows=tty(['raw world.query.tile '+json.dumps({"x":block["x"],"y":block["y"]},separators=(",",":"))])
   tile=tile_rows[0].get("payload",{}) if tile_rows and tile_rows[0].get("status")=="ok" else {}
   matches=isinstance(tile,dict) and tile.get("type")==block["type"]
   expected_config=block.get("config")
   if matches and expected_config is not None:
    actual_config=tile.get("config")
    if isinstance(expected_config,str): matches=actual_config==expected_config or (isinstance(actual_config,dict) and actual_config.get("name")==expected_config)
    elif isinstance(expected_config,dict): matches=isinstance(actual_config,dict) and all(actual_config.get(k)==v for k,v in expected_config.items())
    else: matches=actual_config==expected_config
   if not matches: missing.append({k:block[k] for k in ("x","y","type","rotation","config") if k in block})
  if not missing:
   blocked["status"]="COMPLETE";memory["blockedPlan"]=blocked
   memory["nextStep"]="All blocks in the previously failed plan are already present in the world; verify the active construction goal before selecting another task."
   log("PLAN_RESTORE_RECOVERY_ALREADY_BUILT name="+name)
   return None
  if blocked.get("directBuildAttempted"): return None
  blocked["directBuildAttempted"]=True;blocked["status"]="DIRECT_BUILD_ATTEMPTED";memory["blockedPlan"]=blocked
  memory["nextStep"]="The saved plan restore failed. A one-time direct build.queue.add is being submitted for only the missing blocks; inspect any immediate placement error and choose another feasible location if rejected."
  log("PLAN_RESTORE_DIRECT_BUILD name="+name+" missing="+str(len(missing)))
  return {"op":"build.queue.add","payload":{"plans":missing,"mode":"append"}}
 # Normal path for a selected plan with no previous restore failure.
 queue=context.get("buildQueue",{}) if isinstance(context.get("buildQueue",{}),dict) else {}
 if queue.get("plans"): return None
 named=context.get("namedPlanState",{}) if isinstance(context.get("namedPlanState",{}),dict) else {}
 name=named.get("selected") or named.get("active")
 plans=context.get("plans",{}) if isinstance(context.get("plans",{}),dict) else {}
 entries=plans.get("plans",[]) if isinstance(plans.get("plans",[]),list) else []
 if not isinstance(name,str) or not any(isinstance(p,dict) and p.get("name")==name for p in entries): return None
 capability=context.get("buildCapability",{}) if isinstance(context.get("buildCapability",{}),dict) else {}
 if capability and (not capability.get("available") or capability.get("error")): return None
 intent=str(memory.get("nextStep", ""))+" "+str(memory.get("summary", ""))
 if not re.search(r"restore|resume|стро|восстанов|постро",intent,re.I): return None
 return {"op":"plan.restore","payload":{"name":name}}

def choose_autodrill_action(context,memory):
 capability=context.get("buildCapability",{}) if isinstance(context.get("buildCapability"),dict) else {}
 if not isinstance(capability.get("buildingSpeed"),(int,float)) or capability.get("buildingSpeed",0)<=0: return None
 queue=context.get("buildQueue",{}) if isinstance(context.get("buildQueue"),dict) else {}
 queued=queue.get("plans",[]) if isinstance(queue.get("plans",[]),list) else []
 if queued: return None
 players=context.get("players",{}).get("players",[]) if isinstance(context.get("players",{}),dict) else []
 agent=next((p for p in players if is_agent_player(p)),None)
 if not isinstance(agent,dict): agent=context.get("agentPlayer",{}) if isinstance(context.get("agentPlayer"),dict) else None
 if not isinstance(agent,dict): return None
 cores=[c for c in context.get("coreLocations",[]) if isinstance(c,dict) and c.get("teamId")==agent.get("team") and isinstance(c.get("x"),int) and isinstance(c.get("y"),int)]
 if not cores: return None
 core=min(cores,key=lambda c:(c["x"]*8+4-float(agent.get("x",0)))**2+(c["y"]*8+4-float(agent.get("y",0)))**2)
 width=WORLD_WIDTH or 506;height=WORLD_HEIGHT or 706;attempted=memory.get("autodrillAttemptedAreas",[]) if isinstance(memory,dict) else []
 used={(a.get("x"),a.get("y")) for a in attempted if isinstance(a,dict)}
 candidates=[]
 for scan in context.get("recentScans",[]) if isinstance(context.get("recentScans",[]),list) else []:
  for sample in scan.get("oreSamples",[]) if isinstance(scan,dict) and isinstance(scan.get("oreSamples",[]),list) else []:
   if isinstance(sample,dict) and isinstance(sample.get("x"),int) and isinstance(sample.get("y"),int) and sample.get("oreItem"):
    candidates.append((sample["x"],sample["y"],sample.get("oreItem")))
 for dx,dy in ((0,0),(-12,-12),(12,-12),(-12,12),(12,12),(0,-20),(20,0),(0,20),(-20,0)):
  candidates.append((core["x"]+dx,core["y"]+dy,None))
 for x,y,ore in candidates:
  x1=max(0,min(width-1,x-3));y1=max(0,min(height-1,y-3));x2=max(0,min(width-1,x+3));y2=max(0,min(height-1,y+3))
  if (x1,y1) in used: continue
  payload={"x1":x1,"y1":y1,"x2":x2,"y2":y2,"output":{"x":core["x"],"y":core["y"]},"maxDrills":1}
  if ore: payload["ore"]=ore
  return {"op":"game.autodrill","payload":payload,"_fallbackArea":{"x":x1,"y":y1}}
 return None

def infer(context, system=SYSTEM, num_predict=128, think=False, record_empty=True):
 active=context.get("activeWorker",{}) if isinstance(context,dict) else {}
 if isinstance(active,dict) and active.get("id"):
  log("WORKER_INFERENCE_SUPPRESSED id="+str(active.get("id"))+" reason=single-agent-only")
  return {"memory":"Delegated worker inference disabled; main agent owns all tasks.","actions":[],"workerReports":[]}
 def bounded_context(value, budget=4500):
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
   compact["coreAnchor"]=compact_value(compact.get("coreAnchor",{}),100)
   raw=json.dumps(compact,ensure_ascii=False,separators=(",",":"))
  if len(raw)>budget:
   compact["goal"]=str(compact.get("goal", ""))[:80]
   active=compact.get("activeWorker")
   if isinstance(active,dict):
    active["task"]=str(active.get("task", ""))[:120]
   compact["events"]=[]; compact["chat"]=[]
  return compact
 def request_chat(request_context, request_system, schema):
  body=json.dumps({"model":MODEL,"stream":False,"format":schema,"think":bool(think),"keep_alive":-1,"options":{"num_predict":num_predict,"temperature":0.1},"messages":[{"role":"system","content":request_system},{"role":"user","content":json.dumps(request_context,ensure_ascii=False)}]},ensure_ascii=False).encode()
  req=urllib.request.Request(OLLAMA+"/api/chat",data=body,headers={"Content-Type":"application/json"})
  if request_context.get("chat"):
   received=[float(m.get("_controllerReceivedMonotonic",time.monotonic())) for m in request_context.get("chat",[]) if isinstance(m,dict)]
   age_ms=round(max(0,time.monotonic()-min(received))*1000) if received else 0
   log("CHAT_QWEN_HTTP_SUBMITTED count="+str(len(received))+" receive_to_http_ms="+str(age_ms))
  metric_add("inference")
  started=time.monotonic()
  try:
   with urllib.request.urlopen(req,timeout=90) as r: data=json.loads(r.read())
  except urllib.error.HTTPError as e:
   detail=e.read().decode("utf-8","replace")[:800]
   raise RuntimeError("Ollama HTTP "+str(e.code)+": "+detail)
  elapsed=time.monotonic()-started
  log("OLLAMA_TIMING elapsed_s="+str(round(elapsed,3))+" total_s="+str(round(data.get("total_duration",0)/1e9,3))+" prompt_eval_s="+str(round(data.get("prompt_eval_duration",0)/1e9,3))+" eval_s="+str(round(data.get("eval_duration",0)/1e9,3))+" prompt_tokens="+str(data.get("prompt_eval_count"))+" output_tokens="+str(data.get("eval_count")))
  return data.get("message",{}).get("content","{}")
 has_chat=bool(context.get("chat"))
 allowed_ops=sorted(MODEL_ALLOWED if has_chat else (MODEL_ALLOWED-{"chat.send"}))
 output_schema=OUTPUT_SCHEMA if has_chat else GAMEPLAY_OUTPUT_SCHEMA
 compact_schema=COMPACT_OUTPUT_SCHEMA if has_chat else COMPACT_GAMEPLAY_OUTPUT_SCHEMA
 system=system.replace("Exact operations: "+", ".join(sorted(MODEL_ALLOWED)),"Exact operations: "+", ".join(allowed_ops))
 if has_chat:
  num_predict=min(num_predict,128)
  system=system+"\nIncoming chat is a high-priority user instruction. If it requests a game action, execute one useful gameplay action; do not send an acknowledgement. Use chat.send only when a direct answer is needed and no game action is required."
 else:
  system=system+"\nNo incoming chat exists. chat.send is forbidden this turn; choose a gameplay action or no action."
 safe_budget=max(1800, 4500-len(system))
 safe_context=bounded_context(context, budget=safe_budget)
 log("INFERENCE_CONTEXT worker="+str((context.get("activeWorker") or {}).get("id", "main"))+" approx_tokens="+str((len(system)+len(json.dumps(safe_context,ensure_ascii=False)) + 3)//4))
 try:
  content=request_chat(safe_context,system,output_schema)
 except RuntimeError as first_error:
  if "Ollama HTTP 400" not in str(first_error): raise
  active=context.get("activeWorker",{}) if isinstance(context,dict) else {}
  worker_id=str(active.get("id", "")) if isinstance(active,dict) else ""
  log("INFERENCE_RETRY_TRUNCATED reason=http400 worker="+(worker_id or "main"))
  safe_context=bounded_context({"goal":str(context.get("goal", ""))[:100],"activeWorker":{"id":worker_id,"task":str(active.get("task", ""))[:100]},"coreLocations":[safe_context.get("coreAnchor",{})] if safe_context.get("coreAnchor") else [],"agentPlayer":safe_context.get("agentPlayer",{}),"exploreTarget":safe_context.get("exploreTarget",{}),"events":[],"chat":safe_context.get("chat", []),"workerFindings":[],"memory":safe_context.get("memory", {})})
  retry_system=SYSTEM+"\nRepair the previous HTTP-400 response. Incoming chat is a high-priority instruction; execute a game action if requested, otherwise answer directly. Never send a generic acknowledgement. No incoming chat means chat.send is forbidden. Return one action maximum. Follow the gameplay and failed-plan recovery rules above. Exact operation IDs: "+", ".join(allowed_ops)
  content=request_chat(safe_context, retry_system, compact_schema)
  log("INFERENCE_RETRY_TRUNCATED_OK worker="+(worker_id or "main"))
 try:
  answer=parse_model_output(content)
 except RuntimeError as first_error:
  if "invalid JSON" not in str(first_error) and "contains no JSON object" not in str(first_error): raise
  active=context.get("activeWorker",{}) if isinstance(context,dict) else {}
  worker_id=str(active.get("id","")) if isinstance(active,dict) else ""
  compact_system=SYSTEM+"\nRepair the malformed previous response; preserve its exact operation and payload whenever recognizable. Incoming chat is a high-priority instruction; perform the requested game action rather than acknowledging it. With no incoming chat, chat.send is forbidden. Return one compact valid action maximum. Follow the gameplay and failed-plan recovery rules above. Exact operation IDs: "+", ".join(allowed_ops)
  log("INFERENCE_RETRY_COMPACT reason=invalid_json worker="+(worker_id or "main"))
  retry_context=bounded_context(context, budget=6500)
  retry_context["previousMalformedOutput"]=str(content)[:1200]
  content=request_chat(retry_context,compact_system,compact_schema)
  answer=parse_model_output(content)
  log("INFERENCE_RETRY_COMPACT_OK worker="+(worker_id or "main"))
 if not answer["actions"]:
  if record_empty: metric_add("empty_inference")
  preview=str(content).replace("\n", " ")[:500]
  log(("MODEL_RAW" if record_empty else "PLANNER_RAW")+" actions=0 chars="+str(len(str(content)))+" content="+preview)
 else:
  log("MODEL_PARSE actions="+str(len(answer["actions"]))+" reports="+str(len(answer["workerReports"]))+" raw="+str(content).replace("\n"," ")[:1200])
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

def remember_action_error(op, payload, row, label, local_reason=None, strategy=None):
 error={"op":str(op),"label":str(label),"payload":payload if isinstance(payload,dict) else {},
        "strategy":strategy if isinstance(strategy,dict) else {},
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

def remember_pending_builds(payload, before_tiles, agent_team, strategy=None):
 plans=payload.get("plans",[]) if isinstance(payload,dict) else []
 if not isinstance(plans,list): return
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"actionErrors":[],"recentScans":[],"pendingBuilds":[]})
  pending=feedback.setdefault("pendingBuilds",[])
  for i,plan in enumerate(plans):
   if not isinstance(plan,dict) or i>=len(before_tiles): continue
   before=before_tiles[i] if isinstance(before_tiles[i],dict) else {}
   before_type=plan.get("beforeType",before.get("type"))
   if before_type!="air": continue
   row={"x":plan.get("x"),"y":plan.get("y"),"type":plan.get("type"),"team":agent_team,"beforeType":before_type,"at":int(time.time()),"strategy":strategy if isinstance(strategy,dict) else {}}
   pending=[x for x in pending if not (isinstance(x,dict) and x.get("x")==row["x"] and x.get("y")==row["y"])]
   pending.append(row)
  feedback["pendingBuilds"]=pending[-10000:]
  save_json(FEEDBACK_FILE,feedback)

LAST_BUILD_MOVE_AT=0.0
LAST_BUILD_MOVE_TARGET=None

def verify_pending_builds():
 global LAST_BUILD_MOVE_AT,LAST_BUILD_MOVE_TARGET
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"pendingBuilds":[]})
  pending=feedback.get("pendingBuilds",[]) if isinstance(feedback,dict) else []
 pending=[x for x in pending if isinstance(x,dict)]
 if not pending: return 0
 rows=tty(['raw build.queue.list {}'])
 if not rows or rows[0].get("status")!="ok": return 0
 queue_payload=rows[0].get("payload",{}); queued=queue_payload.get("plans",[]) if isinstance(queue_payload,dict) else []
 batch=pending[:256]
 verification=readback_build_plans(batch,queued)
 by_key={(p.get("x"),p.get("y"),p.get("type")):p for p in verification.get("plans",[])}
 remaining=list(pending[len(batch):]); queued_items=[]; verified_count=0
 queued_keys={(q.get("x"),q.get("y"),q.get("type")) for q in queued if isinstance(q,dict)}
 for item in pending:
  if (item.get("x"),item.get("y"),item.get("type")) in queued_keys: queued_items.append(item)
 for item in batch:
  state=by_key.get((item.get("x"),item.get("y"),item.get("type")),{})
  if state.get("built") and item.get("beforeType")=="air":
   verified_count+=1; metric_add("verified_actions")
   log("BUILD_READBACK_VERIFIED_ASYNC "+json.dumps({"x":item.get("x"),"y":item.get("y"),"type":item.get("type"),"team":item.get("team"),"before":"air","afterTeam":state.get("team")},separators=(",",":"))[:500])
   continue
  if state.get("queued"):
   remaining.append(item); continue
  reason="BUILD_READBACK_MISMATCH: queued plan disappeared before an air-to-allied-block world transition was observed."
  remember_action_error("build.queue.add",{"plans":[{"x":item.get("x"),"y":item.get("y"),"type":item.get("type")}]},{"error":{"code":"BUILD_READBACK_MISMATCH","message":reason,"retryable":False}},"async-readback",reason,item.get("strategy",{}))
  metric_add("blocked"); log("BUILD_READBACK_FAILED_ASYNC "+reason+" "+json.dumps(item,separators=(",",":"))[:400])
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"pendingBuilds":[]}); feedback["pendingBuilds"]=remaining; save_json(FEEDBACK_FILE,feedback)
 # A queued plan far from the player is not actionable until the builder approaches it.
 if queued_items:
  target=queued_items[0]; target_key=(target.get("x"),target.get("y"))
  now=time.monotonic()
  if LAST_BUILD_MOVE_TARGET!=target_key or now-LAST_BUILD_MOVE_AT>=4.0:
   player_rows=tty(['raw player.list {}']); players=player_rows[0].get("payload",{}).get("players",[]) if player_rows and player_rows[0].get("status")=="ok" else []
   agent=next((player for player in players if is_agent_player(player)),None)
   if isinstance(agent,dict) and isinstance(agent.get("id"),int) and isinstance(agent.get("x"),(int,float)) and isinstance(agent.get("y"),(int,float)):
    tx=int(target.get("x",0))*8+4; ty=int(target.get("y",0))*8+4; dx=tx-float(agent["x"]); dy=ty-float(agent["y"])
    if dx*dx+dy*dy>96*96:
     move=tty(['raw player.moveTo '+json.dumps({"playerId":agent["id"],"mode":"to","target":{"x":tx,"y":ty}},separators=(",",":"))])
     if move and move[0].get("status")=="ok": log("BUILD_AUTO_MOVE player="+str(agent["id"])+" targetTile="+str(target_key)+" worldTarget="+str((tx,ty))+" distance="+str(round((dx*dx+dy*dy)**0.5,1)))
     else: log_classified("BUILD_AUTO_MOVE_FAILED","targetTile="+str(target_key)+" result="+json.dumps(move[:1],ensure_ascii=False),interval=20)
    LAST_BUILD_MOVE_AT=now; LAST_BUILD_MOVE_TARGET=target_key
 if verified_count: metric_log("async_build_readback")
 return verified_count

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

def is_generic_ready_message(message):
 if not isinstance(message,str): return False
 plain=parse_mindustry_text(message)["plain"].strip().casefold()
 return plain.startswith(("ready for your ", "ready for your.", "ready for your!", "i'm ready for your ", "i am ready for your "))

def normalize_action_payload(op, payload, chat_recipient_id=None):
 global WORLD_WIDTH, WORLD_HEIGHT
 data=dict(payload) if isinstance(payload,dict) else {}
 if op=="game.schematicSearch":
  if not isinstance(data.get("query"),str) and isinstance(data.get("name"),str): data["query"]=data.pop("name")
  data.pop("mode",None)
  if not isinstance(data.get("limit"),int): data["limit"]=20
  return {k:data[k] for k in ("query","limit") if k in data}
 if op=="plan.restore":
  name=data.get("name",data.get("plan"))
  if not isinstance(name,str) or not name.strip(): return {}
  result={"name":name.strip()}
  if data.get("mode") in ("append","replace"): result["mode"]=data["mode"]
  return result
 if op=="game.fillArea":
  return {k:data[k] for k in ("x1","y1","x2","y2","type","rotation","mode") if k in data}
 if op=="game.conveyorRoute":
  return {k:data[k] for k in ("start","end","type","allowBridges","bridgeType","allowIntersections","avoid","mode") if k in data}
 if op=="game.powerRoute":
  return {k:data[k] for k in ("from","to","nodeType","mode") if k in data}
 if op=="game.schematicPlace":
  name=data.get("name",data.get("schematic"))
  if not isinstance(name,str) or not name.strip(): return {}
  return {k:data[k] for k in ("x","y","mode") if k in data} | {"name":name.strip()}
 if op in ("game.undo","game.redo"):
  count=data.get("count",1)
  return {"count":count} if isinstance(count,int) else {"count":1}
 if op in ("world.query.tile","world.query.blocksInRadius") and WORLD_WIDTH>0 and WORLD_HEIGHT>0:
  x=data.get("x"); y=data.get("y")
  if isinstance(x,(int,float)) and isinstance(y,(int,float)) and (x>=WORLD_WIDTH or y>=WORLD_HEIGHT) and x<WORLD_WIDTH*8 and y<WORLD_HEIGHT*8:
   data["x"]=int(x//8); data["y"]=int(y//8)
   log("WORLD_COORDINATE_UNITS_NORMALIZED from_world_units=True x="+str(x)+" y="+str(y)+" tileX="+str(data["x"])+" tileY="+str(data["y"]))
 if op=="chat.send":
  message=next((v for v in (data.get("message"),data.get("text"),data.get("content")) if isinstance(v,str) and v.strip()),None)
  if message is None and isinstance(data.get("message"),dict):
   nested=data["message"]
   message=next((nested.get(k) for k in ("text","content","message") if isinstance(nested.get(k),str) and nested.get(k).strip()),None)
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
   candidate=data.get("blocks",data.get("plan",data.get("block")))
   if isinstance(candidate,str) and isinstance(data.get("x"),int) and isinstance(data.get("y"),int):
    candidate={"x":data["x"],"y":data["y"],"type":candidate,"rotation":data.get("rotation",0),"config":data.get("config")}
   if candidate is None and isinstance(data.get("type"),str) and isinstance(data.get("x"),int) and isinstance(data.get("y"),int):
    candidate={"x":data["x"],"y":data["y"],"type":data["type"],"rotation":data.get("rotation",0),"config":data.get("config")}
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
 if op=="game.autodrill":
  ore=data.get("ore")
  output=data.get("output")
  # Older Qwen prompts emitted ore=true, output="thorium". In this API
  # ore is the item name; output is exclusively a destination tile {x,y}.
  if isinstance(ore,bool) and ore and isinstance(output,str) and output.strip():
   data["ore"]=output.strip()
   data.pop("output",None)
   log("AUTODRILL_LEGACY_PAYLOAD_NORMALIZED ore="+data["ore"]+" output_route=omitted")
  elif isinstance(ore,bool):
   data.pop("ore",None)
   log("AUTODRILL_INVALID_BOOLEAN_ORE ignored=true")
  return {k:data[k] for k in ("x1","y1","x2","y2","ore","output","maxDrills","mode") if k in data}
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
 global BUILD_RETRY_AFTER, BUILD_BLOCK_REASON, WORLD_WIDTH, WORLD_HEIGHT
 executed=[]; chat_action_seen=False
 for action in actions[:8]:
  if not isinstance(action,dict): continue
  op=action.get("op")
  if label.startswith("test") and op in {"chat.send","chat.sendServer","build.queue.add","build.queue.remove","build.queue.clear","plan.activate","plan.save","plan.restore","plan.delete","player.moveTo","world.edit.commit","world.place.line","world.place.square","world.place.circle"}:
   error={"code":"TEST_MUTATION_DISABLED","message":"Live mutations from test-labelled actions are disabled."}
   executed.append({"op":op,"status":"error","error":error}); log("REJECT "+label+" test-labelled mutation disabled op="+str(op)); continue
  source_payload=action.get("payload",{}) if isinstance(action.get("payload",{}),dict) else {}
  data=normalize_action_payload(op,source_payload,chat_recipient_id)
  if op=="plan.activate" and isinstance(data,dict) and isinstance(data.get("name"),str):
   plans=tty(['raw plan.list {}']); current=plans[0].get("payload",{}).get("plans",[]) if plans and plans[0].get("status")=="ok" else []
   active=next((x for x in current if x.get("name")==data["name"] and x.get("active") is True),None)
   if active:
    executed.append({"op":op,"payload":data,"status":"ok","response":{"active":True,"noOp":True},"readback":{"kind":"plan-active","verified":True},"verified":True,"stateChanged":False,"noOp":True,"dispatched":False})
    log("ACTION_SKIPPED plan.activate already_active name="+data["name"])
    continue
  if op=="chat.send":
   if chat_action_seen:
    log("REJECT "+label+" duplicate chat.send in one incoming-message cycle"); continue
   chat_action_seen=True
  if op=="chat.send" and isinstance(data,dict):
   data=dict(data)
   message=next((v for v in (data.get("message"),data.get("text"),data.get("content")) if isinstance(v,str) and v.strip()),None)
   data={"message":message.strip()[:2048]} if isinstance(message,str) and message.strip() else {}
   if allow_chat and message is None:
    log("CHAT_INVALID_MODEL_PAYLOAD rejected_without_service_reply")
   if is_generic_ready_message(data.get("message")):
    log("CHAT_GENERIC_READY_SUPPRESSED")
    continue
  if op=="unit.list" and isinstance(data,dict):
   data=dict(data)
   if "team" not in data and isinstance(data.get("teamId"),int): data["team"]=data["teamId"]
   data={k:v for k,v in data.items() if k in ("team","radius","x","y")}
  if op not in ALLOWED: log("REJECT "+label+" op="+str(op)); continue
  if op=="chat.send" and not allow_chat: log("REJECT "+label+" chat.send without incoming chat context"); continue
  if label.startswith("worker:") and op in ("player.possess","player.unpossess"):
   error={"code":"WORKER_POSSESSION_DISABLED","message":"Routine workers must use player.moveTo; possession replaces the current player unit on this server.","retryable":False}
   executed.append({"op":op,"payload":data,"status":"error","error":error}); continue
  if op in ("player.moveTo") and not allow_player:
   log("REJECT "+label+" "+str(op)+" without configured agent player"); continue
  if op=="player.moveTo" and not allow_player: log("REJECT "+label+" player.moveTo without configured agent player"); continue
  if op in BUILD_QUEUE_MUTATIONS and not allow_build:
   log_classified("PLAYER_ACTION_DEFERRED",label+" op="+str(op)+" requires live configured agent player",interval=60); continue
  if op in BUILD_QUEUE_MUTATIONS and time.monotonic()<PLAYER_RETRY_AFTER:
   log_classified("PLAYER_ACTION_BACKOFF",label+" op="+str(op)+" deferred for unavailable player",interval=60); continue
  if op in BUILD_QUEUE_MUTATIONS and time.monotonic()<BUILD_RETRY_AFTER:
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
  before_states=[]
  if op=="unit.command":
   unit_ids=data.get("ids",[])[:8]
   br=tty(["raw unit.getState "+json.dumps({"id":uid},separators=(",",":")) for uid in unit_ids]) if unit_ids else []
   before_states=[x.get("payload",{}) if x.get("status")=="ok" else {} for x in br]
  if op in ("player.moveTo","player.possess"):
   br=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); before_states=[br[0].get("payload",{}) if br and br[0].get("status")=="ok" else {}]
  if op=="player.possess":
   br=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); before_states=[br[0].get("payload",{}) if br and br[0].get("status")=="ok" else {}]
  scan_started=time.monotonic() if op=="world.query.blocksInRadius" else None
  before_queue=None
  if op in ("build.queue.remove","build.queue.clear","plan.restore"):
   qrows=tty(['raw build.queue.list {}']); qp=qrows[0].get("payload",{}) if qrows and qrows[0].get("status")=="ok" else {}; before_queue=qp.get("plans",[]) if isinstance(qp,dict) else []
  result=tty(["raw "+op+" "+json.dumps(data,separators=(",",":"))])
  row=result[0] if result else {}
  status=row.get("status","missing") if isinstance(row,dict) else "missing"
  raw_response=row.get("payload",{}) if isinstance(row,dict) else {}
  if op in BUILD_PLAN_OPERATIONS and isinstance(raw_response,dict):
   response_payload={k:raw_response[k] for k in ("accepted","alreadyPresent","rejected","preview","logistics","pendingCount","result","resourceCheck","total","syncState") if k in raw_response}
   if isinstance(response_payload.get("result"),dict): response_payload["result"]={k:v for k,v in response_payload["result"].items() if k!="queueReadback"}
  else: response_payload=compact_value(raw_response,700)
  entry={"op":op,"payload":data,"status":status,"response":response_payload,"dispatched":True}
  if op not in READ_ONLY_OPERATIONS: entry["verified"]=False
  if before_queue is not None: entry["beforeQueue"]=before_queue
  if status=="ok":
   clear_action_error(op)
   if op in BUILD_PLAN_OPERATIONS:
    pass
   elif op=="unit.command":
    time.sleep(0.55)
    unit_ids=[old.get("id") for old in before_states if old.get("id") is not None]
    ar=tty(["raw unit.getState "+json.dumps({"id":uid},separators=(",",":")) for uid in unit_ids]) if unit_ids else []
    after=[]
    for old,vrow in zip(before_states,ar):
     v=vrow.get("payload",{}) if vrow.get("status")=="ok" else {}; delta=round(((v.get("x",0)-old.get("x",0))**2+(v.get("y",0)-old.get("y",0))**2)**0.5,2) if v else 0
     after.append({"id":old.get("id"),"command":v.get("command"),"target":v.get("target"),"targetId":v.get("targetId"),"commandQueueLength":v.get("commandQueueLength"),"delta":delta})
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
    time.sleep(0.6); ar=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); v=ar[0].get("payload",{}) if ar and ar[0].get("status")=="ok" else {}; old=before_states[0] if before_states else {}; dx=v.get("x",0)-old.get("x",0) if v and old else 0; dy=v.get("y",0)-old.get("y",0) if v and old else 0
    if v and old and abs(dx)<=0.5 and abs(dy)<=0.5:
     time.sleep(0.6); ar=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); v=ar[0].get("payload",{}) if ar and ar[0].get("status")=="ok" else v; dx=v.get("x",0)-old.get("x",0) if v and old else 0; dy=v.get("y",0)-old.get("y",0) if v and old else 0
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
  if status=="ok" and op in ("build.queue.add","game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicPlace","game.undo","game.redo","player.moveTo","plan.activate","plan.save","plan.delete","plan.restore","build.queue.clear","build.queue.remove"):
   if op=="player.possess":
    pid=data.get("playerId"); previous=before_states[0].get("unitId") if before_states else None
    if isinstance(pid,int) and isinstance(previous,int) and pid not in ACTIVE_POSSESSIONS: ACTIVE_POSSESSIONS[pid]=previous
   entry["readback"]=readback_action(entry)
   entry["verified"]=bool(entry["readback"].get("verified"))
   if op in BUILD_PLAN_OPERATIONS and entry["verified"] and not (isinstance(entry.get("response"),dict) and isinstance(entry["response"].get("preview"),list)):
    response_payload=entry.get("response",{}) if isinstance(entry.get("response"),dict) else {}
    result_payload=response_payload.get("result",{}) if op=="plan.restore" and isinstance(response_payload.get("result"),dict) else response_payload
    pending_plans=list(result_payload.get("accepted",[])) if isinstance(result_payload.get("accepted",[]),list) else []
    if op=="game.autodrill":
     logistics=response_payload.get("logistics",{}) if isinstance(response_payload.get("logistics"),dict) else {}
     for route in logistics.get("routes",[]) if isinstance(logistics.get("routes"),list) else []:
      if isinstance(route,dict) and isinstance(route.get("path"),list): pending_plans.extend(route["path"])
    if pending_plans:
     agent_rows=tty(["raw player.list {}"]); agent_players=agent_rows[0].get("payload",{}).get("players",[]) if agent_rows and agent_rows[0].get("status")=="ok" else []
     agent_player=next((player for player in agent_players if is_agent_player(player)),None); agent_team=agent_player.get("team") if isinstance(agent_player,dict) else None
     if agent_team is not None:
      remember_pending_builds({"plans":pending_plans},[{"type":"air"} for _ in pending_plans],agent_team,{"strategy":op,"label":label})
      entry["pending"]=True
      verify_pending_builds()
   if op=="plan.restore":
    entry["stateChanged"]=entry["verified"]
    if not entry["verified"]:
     reason="PLAN_RESTORE_READBACK_PENDING: server has not yet echoed the submitted native build queue; pending-build verification will retry."
     entry["error"]={"code":"PLAN_RESTORE_READBACK_PENDING","message":reason,"retryable":True}
     log("PLAN_RESTORE_READBACK_PENDING name="+str(data.get("name"))+" readback="+json.dumps(entry["readback"],ensure_ascii=False,separators=(",",": "))[:700])
   if op=="player.possess" and entry["verified"] and ACTIVE_POSSESSIONS.get(data.get("playerId"))==data.get("targetId"):
    ACTIVE_POSSESSIONS.pop(data.get("playerId"),None)
   if op=="player.unpossess" and entry["verified"]: ACTIVE_POSSESSIONS.pop(data.get("playerId"),None)
  if status!="ok":
   entry["error"]=row.get("error",{}) if isinstance(row,dict) else {"message":"missing API response"}
   details=entry["error"].get("details",{}) if isinstance(entry["error"],dict) else {}
   if entry["error"].get("code")=="WORLD_COORDINATE_OUT_OF_BOUNDS" and isinstance(details,dict):
    if isinstance(details.get("worldWidth"),int) and isinstance(details.get("worldHeight"),int):
     WORLD_WIDTH=details["worldWidth"]; WORLD_HEIGHT=details["worldHeight"]
     log("WORLD_DIMENSIONS_LEARNED width="+str(WORLD_WIDTH)+" height="+str(WORLD_HEIGHT))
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
  if not (label.startswith("test") or label.endswith(":test")):
   record_kind="QUERY" if op in READ_ONLY_OPERATIONS else "ACTION"
   log(record_kind+" "+label+" op="+op+" payload="+json.dumps(data,ensure_ascii=False,separators=(",",":"))[:500]+" status="+str(status)+" verified="+str(entry.get("verified",False))+" dispatched=true")
 for pid,restore_unit_id in list(ACTIVE_POSSESSIONS.items()):
  payload={"playerId":pid,"target":"unit","targetId":restore_unit_id}
  rows=tty(["raw player.possess "+json.dumps(payload,separators=(",",":"))]); row=rows[0] if rows else {}
  entry={"op":"player.possess","payload":payload,"status":row.get("status","missing"),"response":row.get("payload",{})}
  if entry["status"]=="ok":
   entry["readback"]=readback_action(entry); entry["verified"]=bool(entry["readback"].get("verified"))
   if entry["verified"]: ACTIVE_POSSESSIONS.pop(pid,None)
  else: entry["error"]=row.get("error",{})
  entry["dispatched"]=True
  executed.append(entry)
  if not (label.startswith("test") or label.endswith(":test")):
   log("AUTO_RESTORE_PLAYER_UNIT player="+str(pid)+" unit="+str(restore_unit_id)+" verified="+str(entry.get("verified",False)))
 if not (label.startswith("test") or label.endswith(":test")):
  metric_add("actions",sum(1 for x in executed if x.get("dispatched") is True and x.get("op") not in READ_ONLY_OPERATIONS))
  metric_add("verified_actions",sum(1 for x in executed if x.get("verified") is True and x.get("stateChanged") is not False))
  metric_add("blocked",sum(1 for x in executed if x.get("status")=="error" or (x.get("status")=="ok" and x.get("verified") is False and not x.get("pending"))))
  metric_log("execute_actions:"+label)
 return executed

def readback_build_plans(expected, queue_plans):
 def config_matches(expected_config,actual_config):
  if expected_config is None: return True
  if isinstance(expected_config,str): return actual_config==expected_config or (isinstance(actual_config,dict) and actual_config.get("name")==expected_config)
  if isinstance(expected_config,dict) and isinstance(actual_config,dict): return all(actual_config.get(k)==v for k,v in expected_config.items())
  return expected_config==actual_config
 unique=[]; seen=set()
 for plan in expected if isinstance(expected,list) else []:
  if not isinstance(plan,dict) or not isinstance(plan.get("x"),int) or not isinstance(plan.get("y"),int) or not isinstance(plan.get("type"),str): continue
  key=(plan["x"],plan["y"],plan["type"])
  if key not in seen: seen.add(key); unique.append(plan)
 queued_map={(q.get("x"),q.get("y"),q.get("type")):q for q in queue_plans if isinstance(q,dict)}
 queued_keys={key for key,q in queued_map.items() if all(not p.get("config") or config_matches(p.get("config"),q.get("config")) for p in unique if (p["x"],p["y"],p["type"])==key)}
 missing=[p for p in unique if (p["x"],p["y"],p["type"]) not in queued_keys]
 world_keys={}
 if missing:
  x1=min(p["x"] for p in missing); y1=min(p["y"] for p in missing); x2=max(p["x"] for p in missing); y2=max(p["y"] for p in missing)
  types=sorted({p["type"] for p in missing})
  for offset in range(0,len(types),256):
   args={"start":{"x":x1,"y":y1},"end":{"x":x2,"y":y2},"types":types[offset:offset+256],"chunkSize":200}
   rows=tty(['raw world.query.blocksInRect '+json.dumps(args,separators=(",",":"))])
   page=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}
   while isinstance(page,dict):
    for tile in page.get("blocks",[]) if isinstance(page.get("blocks"),list) else []:
     if isinstance(tile,dict): world_keys[(tile.get("x"),tile.get("y"),tile.get("type"))]=tile
    cursor=page.get("cursor")
    if not page.get("hasMore") or not cursor: break
    next_rows=tty(['raw world.query.blocksInRadiusNext '+json.dumps({"cursor":cursor},separators=(",",":"))])
    page=next_rows[0].get("payload",{}) if next_rows and next_rows[0].get("status")=="ok" else {}
    if not page: break
 results=[]
 for plan in unique:
  key=(plan["x"],plan["y"],plan["type"]); tile=world_keys.get(key); team_ok=plan.get("team") is None or (isinstance(tile,dict) and tile.get("team")==plan.get("team"))
  config_ok=not plan.get("config") or (isinstance(tile,dict) and config_matches(plan.get("config"),tile.get("config")))
  results.append({"x":plan["x"],"y":plan["y"],"type":plan["type"],"queued":key in queued_keys,"built":bool(tile and team_ok and config_ok),"team":tile.get("team") if isinstance(tile,dict) else None,"configVerified":bool(config_ok)})
 return {"plans":results,"expected":len(unique),"matched":sum(1 for p in results if p["queued"] or p["built"]),"verified":bool(results) and all(p["queued"] or p["built"] for p in results)}

def readback_action(entry):
 op=entry.get("op"); payload=entry.get("payload",{}); response=entry.get("response",{})
 if entry.get("status")!="ok": return {"verified":False,"kind":"action-error","error":entry.get("error",{})}
 if op in ("build.queue.add","game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicPlace"):
  if isinstance(response,dict) and isinstance(response.get("preview"),list):
   return {"kind":"build-preview","previewCount":len(response["preview"]),"verified":True,"stateChanged":False,"noOp":True}
  expected=response.get("accepted",[]) if isinstance(response,dict) and isinstance(response.get("accepted"),list) else []
  actual=[]; queue={}
  for attempt in range(4):
   rows=tty(['raw build.queue.list {}']); queue=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}
   actual=queue.get("plans",[]) if isinstance(queue,dict) else []
   if not expected or all(any(isinstance(q,dict) and q.get("x")==p.get("x") and q.get("y")==p.get("y") and q.get("type")==p.get("type") for q in actual) for p in expected): break
   if attempt<3: time.sleep(0.15*(attempt+1))
  if isinstance(response,dict) and isinstance(response.get("alreadyPresent"),list): expected += response["alreadyPresent"]
  if op=="game.autodrill" and isinstance(response,dict):
   logistics=response.get("logistics",{}) if isinstance(response.get("logistics"),dict) else {}
   for route in logistics.get("routes",[]) if isinstance(logistics.get("routes"),list) else []:
    if isinstance(route,dict): expected += route.get("path",[]) if isinstance(route.get("path"),list) else []
  verification=readback_build_plans(expected,actual)
  logistics=response.get("logistics",{}) if isinstance(response,dict) and isinstance(response.get("logistics"),dict) else {}
  rejected=response.get("rejected",[]) if isinstance(response,dict) and isinstance(response.get("rejected"),list) else []
  unrouted=logistics.get("unrouted",[]) if isinstance(logistics.get("unrouted",[]),list) else []
  return {"kind":"macro-build-queue-readback","queueTotal":len(actual),"partial":bool(rejected or unrouted),"rejectedCount":len(rejected),"unroutedCount":len(unrouted),**verification}
 if op in ("game.undo","game.redo"):
  rows=tty(['raw build.queue.list {}']); queue=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}
  actual=queue.get("plans",[]) if isinstance(queue,dict) else []
  expected=(response.get("queueReadback") or {}).get("plans",[]) if isinstance(response,dict) else []
  same=len(actual)==len(expected) and all(any(isinstance(q,dict) and all(q.get(k)==p.get(k) for k in ("x","y","type")) for q in actual) for p in expected if isinstance(p,dict))
  return {"kind":"builder-queue-history","queueTotal":len(actual),"expectedCount":len(expected),"undoDepth":response.get("undoDepth"),"redoDepth":response.get("redoDepth"),"verified":bool(same or response.get("ok") is False),"stateChanged":response.get("ok") is True,"noOp":response.get("ok") is False}
 if op=="unit.command":
  states=[]
  for uid in payload.get("ids",[]) if isinstance(payload.get("ids"),list) else []:
   rows=tty(['raw unit.getState '+json.dumps({"id":uid},separators=(",",":"))]); states.append(rows[0].get("payload",{}) if rows else {})
  target=payload.get("target")
  ok=bool(target) and bool(states) and all(isinstance(st.get("target"),dict) and abs(float(st["target"].get("x",1e9))-float(target.get("x",-1e9)))<=2 and abs(float(st["target"].get("y",1e9))-float(target.get("y",-1e9)))<=2 for st in states)
  return {"kind":"unit-state","states":states,"targetApplied":ok,"verified":ok}
 if op=="plan.restore":
  result=response.get("result",{}) if isinstance(response,dict) else {}
  already=result.get("alreadyPresent",response.get("alreadyPresent",[])) if isinstance(result,dict) else response.get("alreadyPresent",[])
  already=already if isinstance(already,list) else []
  accepted=result.get("accepted",[]) if isinstance(result,dict) and isinstance(result.get("accepted",[]),list) else []
  actual=[]; queue={}
  for attempt in range(4):
   queue_rows=tty(['raw build.queue.list {}']); queue=queue_rows[0].get("payload",{}) if queue_rows and queue_rows[0].get("status")=="ok" else {}
   actual=queue.get("plans",[]) if isinstance(queue,dict) else []
   if not accepted or all(any(isinstance(q,dict) and q.get("x")==p.get("x") and q.get("y")==p.get("y") and q.get("type")==p.get("type") for q in actual) for p in accepted): break
   if attempt<3: time.sleep(0.15*(attempt+1))
  accepted_queue=[]
  for plan in accepted:
   accepted_queue.append(any(isinstance(q,dict) and all(q.get(k)==plan.get(k) for k in ("x","y","type")) for q in actual))
  def tile_matches(plan):
   args={"x":plan.get("x"),"y":plan.get("y")}
   rows=tty(['raw world.query.tile '+json.dumps(args,separators=(",",":"))])
   tile=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}
   if not isinstance(tile,dict) or tile.get("type")!=plan.get("type"): return False
   if plan.get("team") is not None and tile.get("team")!=plan.get("team"): return False
   expected_config=plan.get("config")
   if expected_config is not None:
    actual_config=tile.get("config")
    if isinstance(expected_config,str):
     if actual_config!=expected_config and not (isinstance(actual_config,dict) and actual_config.get("name")==expected_config): return False
    elif isinstance(expected_config,dict):
     if not isinstance(actual_config,dict) or not all(actual_config.get(k)==v for k,v in expected_config.items()): return False
    elif actual_config!=expected_config: return False
   return True
  accepted_world=[tile_matches(plan) if not queued else False for plan,queued in zip(accepted,accepted_queue)]
  already_world=[tile_matches(plan) for plan in already]
  queued_count=sum(accepted_queue)
  accepted_verified=all(queued or built for queued,built in zip(accepted_queue,accepted_world))
  already_verified=all(already_world)
  verified=bool(accepted or already) and accepted_verified and already_verified
  return {"kind":"plan-restore-readback","name":payload.get("name"),"pendingCount":response.get("pendingCount",len(accepted)) if isinstance(response,dict) else len(accepted),"queuedCount":queued_count,"acceptedWorldCount":sum(accepted_world),"alreadyPresent":len(already),"alreadyPresentVerified":sum(already_world),"queueTotal":len(actual),"verified":bool(verified)}
 if op in ("plan.save","plan.delete","plan.activate"):
  name=payload.get("name"); rows=tty(['raw plan.list {}']); listing=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}; plans=listing.get("plans",[]) if isinstance(listing,dict) else []
  plan=next((x for x in plans if x.get("name")==name),None)
  active=listing.get("active") if isinstance(listing,dict) else None
  verified=(plan is not None) if op=="plan.save" else (plan is None and (active!=name)) if op=="plan.delete" else bool(plan and active==name)
  return {"kind":"named-plan-readback","name":name,"present":plan is not None,"active":active,"plan":plan,"verified":verified}
 if op in ("build.queue.clear","build.queue.remove"):
  rows=tty(['raw build.queue.list {}']); queue=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}; after=queue.get("plans",[]) if isinstance(queue,dict) else []
  before=entry.get("beforeQueue",[]); indices=set(payload.get("indices",[])) if op=="build.queue.remove" else set(range(len(before)))
  expected=[x for i,x in enumerate(before) if i not in indices]
  def signature(x): return tuple(x.get(k) for k in ("x","y","type","rotation"))
  verified=len(expected)==len(after) and all(signature(a)==signature(b) for a,b in zip(expected,after))
  return {"kind":"builder-queue-readback","beforeTotal":len(before),"afterTotal":len(after),"plans":after,"verified":verified}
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
   readonly={"world.query.blocksInRadius","world.query.blocksInRect","world.query.tile","unit.getState","player.list","resources.core","plan.list","build.queue.list","build.queue.status"}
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
 if queued:
  log("WORKER_PLAN_BLOCKED worker=surge-production reason=build_queue_busy queued="+str(len(queued)))
  return None
 cores=[c for c in context.get("coreLocations",[]) if isinstance(c,dict) and c.get("teamId")==team]
 scans=context.get("recentScans",[])
 try:
  with open(FEEDBACK_FILE,"r",encoding="utf-8") as fh: persisted_scans=json.load(fh).get("recentScans",[])
 except Exception: persisted_scans=[]
 scans=(scans if isinstance(scans,list) else [])+(persisted_scans if isinstance(persisted_scans,list) else [])
 failed_positions=set()
 for error in context.get("actionErrors",[]) if isinstance(context.get("actionErrors"),list) else []:
  if not isinstance(error,dict) or error.get("op")!="build.queue.add" or error.get("code") not in ("BUILD_READBACK_MISMATCH","BUILD_TILE_OCCUPIED"):
   continue
  payload=error.get("payload",{}) if isinstance(error.get("payload"),dict) else {}
  for plan in payload.get("plans",[]) if isinstance(payload.get("plans"),list) else []:
   if isinstance(plan,dict) and isinstance(plan.get("x"),int) and isinstance(plan.get("y"),int): failed_positions.add((plan["x"],plan["y"]))
 for scan in reversed(scans):
  samples=scan.get("oreSamples",{}) if isinstance(scan,dict) else {}
  for ore in ("lead","copper","titanium","coal"):
   for sample in samples.get(ore,[]) if isinstance(samples,dict) and isinstance(samples.get(ore),list) else []:
    if not isinstance(sample,dict) or sample.get("block")!="air" or sample.get("oreItem")!=ore: continue
    x=sample.get("x"); y=sample.get("y")
    if not isinstance(x,int) or not isinstance(y,int) or sample.get("teamId") not in (-1,team): continue
    if (x,y) in failed_positions: continue
    if any(isinstance(q,dict) and abs(int(q.get("x",-99999))-x)<2 and abs(int(q.get("y",-99999))-y)<2 for q in queued): continue
    rows=tty(['raw world.query.blocksInRect '+json.dumps({"start":{"x":x,"y":y},"end":{"x":x+1,"y":y+1}},separators=(",",":"))])
    payload=rows[0].get("payload",{}) if rows else {}
    blocks=payload.get("blocks",[]) if isinstance(payload,dict) else []
    if len(blocks)!=4 or payload.get("hasMore"): continue
    if not all(isinstance(b,dict) and b.get("type")=="air" and b.get("oreItem")==ore and b.get("team")==-1 for b in blocks): continue
    near_rows=tty(["raw world.query.blocksInRect "+json.dumps({"start":{"x":max(0,x-3),"y":max(0,y-3)},"end":{"x":x+4,"y":y+4}},separators=(",",":"))])
    near_payload=near_rows[0].get("payload",{}) if near_rows else {}; near_blocks=near_payload.get("blocks",[]) if isinstance(near_payload,dict) else []
    if near_payload.get("hasMore") or any(isinstance(b,dict) and b.get("type")=="mechanical-drill" and b.get("team")==team for b in near_blocks): continue
    log("WORKER_PLAN_CANDIDATE worker=surge-production action=build.queue.add type=mechanical-drill ore="+ore+" x="+str(x)+" y="+str(y)+" executed=false")
    return {"x":x,"y":y,"type":"mechanical-drill","ore":ore}
 log("WORKER_PLAN_BLOCKED worker=surge-production reason=no_verified_empty_ore_footprint")
 return None

def run_worker(worker, context):
 if not WORKERS_ENABLED:
  worker_id=str(worker.get("id","unknown")) if isinstance(worker,dict) else "unknown"
  log("WORKER_EXECUTION_SUPPRESSED id="+worker_id+" reason=single-agent-only")
  return {"status":"disabled","workerId":worker_id,"actions":[]}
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
 active_goal=" ".join(str(memory_context.get(k,"")) for k in ("summary","nextStep","lastReason","openTasks"))+" "+str(context.get("goal",""))
 if worker_goal_mismatch(active_goal,task):
  worker_context["goalMismatch"]={"goal":active_goal[:180],"task":task[:180],"reason":"surge-production fallback only supports common-ore mechanical drills and cannot satisfy a thorium-reactor goal"}
  log("WORKER_GOAL_MISMATCH id="+worker_id+" goal=thorium-reactor strategy=mechanical-drill-rejected task="+task[:140])
 worker_context["memory"]={"summary":str(memory_context.get("summary",""))[:220],"nextStep":str(memory_context.get("nextStep",""))[:100],"lastReason":str(memory_context.get("lastReason",""))[:120],"turn":memory_context.get("turn",0)}
 worker_context["activeWorker"]={"id":worker_id,"task":task,"priority":worker.get("priority"),"persistent":worker.get("persistent")}
 worker_context["coreWorldLocations"]=[{"tileX":c.get("x"),"tileY":c.get("y"),"x":int(c["x"])*8+4,"y":int(c["y"])*8+4} for c in context.get("coreLocations",[]) if isinstance(c,dict) and isinstance(c.get("x"),int) and isinstance(c.get("y"),int)]
 if worker_id=="surge-production":
  build_error=worker_context.get("buildCapability",{}).get("error",{}) if isinstance(worker_context.get("buildCapability"),dict) else {}
  if worker_context.get("goalMismatch"):
   directive="BLOCKED: active goal is a thorium reactor, but this deterministic worker only supports common-ore mechanical drills. Do not select mechanical-drill, titanium or another substitute. Report WORKER_GOAL_MISMATCH."
  elif build_error.get("code")=="PLAYER_NOT_BUILDER" or BUILD_RETRY_AFTER>time.monotonic():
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
   if worker_context.get("goalMismatch"): actions=[]
   candidate=None if worker_context.get("goalMismatch") else choose_production_build(context)
   player=worker_context.get("players",{}).get("players",[{}])[0] if worker_context.get("players",{}).get("players") else {}
   if candidate and isinstance(player,dict):
    actions=[{"op":"build.queue.add","payload":{"plans":[{"x":candidate["x"],"y":candidate["y"],"type":candidate["type"]}],"mode":"append"}}]
  if worker_id in ("explore","defense-perimeter") and isinstance(actions,list):
   actions=[a for a in actions if not (isinstance(a,dict) and a.get("op") in ("player.unpossess"))]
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
  readonly={"world.query.blocksInRadius","world.query.blocksInRect","world.query.tile","unit.getState","player.list","resources.core","plan.list","build.queue.list","build.queue.status"}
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
  build_blocked=worker_id=="surge-production" and (bool(worker_context.get("goalMismatch")) or build_error.get("code")=="PLAYER_NOT_BUILDER" or BUILD_RETRY_AFTER>time.monotonic())
  status="blocked" if build_blocked else ("completed" if verified else "error")
  blocker=worker_context.get("goalMismatch") or (BUILD_BLOCK_REASON if build_blocked else build_error)
  detail=json.dumps({"audit":audit,"reason":str(answer.get("reason",""))[:160],"blocker":blocker},ensure_ascii=False,separators=(",",":"))[:1450]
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
 global SERVER_JOIN_RETRY_UNTIL
 rows=tty(['raw servers.list {}'])
 payload=rows[0].get("payload",{}) if rows else {}
 servers=payload.get("servers",[])
 current=next((x for x in servers if x.get("id")=="current" and x.get("state")=="connected"),None)
 target=next((x for x in servers if x.get("id")==TARGET_SERVER_ID),None)
 marker=load_json(SERVER_SESSION_FILE,{})
 if current and marker.get("serverId")==TARGET_SERVER_ID:
  log("SERVER_CONNECTED name="+str(current.get("name"))+" players="+str(current.get("players"))+" id="+TARGET_SERVER_ID)
 elif target and target.get("state")=="online":
  if not current and time.monotonic()<SERVER_JOIN_RETRY_UNTIL:
   log("SERVER_JOIN_BACKOFF retry_in="+str(max(1,int(SERVER_JOIN_RETRY_UNTIL-time.monotonic())))+"s id="+TARGET_SERVER_ID)
   return {"catalogReady":payload.get("catalogReady"),"current":{},"target":target,"joinBackoff":True}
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
   SERVER_JOIN_RETRY_UNTIL=0.0
  else:
   SERVER_JOIN_RETRY_UNTIL=time.monotonic()+SERVER_JOIN_RETRY_SECONDS
  log("SERVER_JOIN id="+TARGET_SERVER_ID+" status="+str(result.get("status"))+" payload="+str(result.get("payload",{}))[:220]+" error="+str(result.get("error",{}))[:220])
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

def filter_chat_turn_actions(actions):
 return [action for action in actions if isinstance(action,dict) and action.get("op")=="chat.send"] if isinstance(actions,list) else []

def try_fast_chat_reply(messages):
 reply=fast_chat_reply(messages)
 if not reply: return False
 results=execute_actions([{"op":"chat.send","payload":{"message":reply}}],"single-agent-chat-fast-reply",allow_chat=True)
 sent=next((x for x in results if x.get("op")=="chat.send" and x.get("status")=="ok"),None)
 verified=bool(sent and readback_action(sent).get("verified"))
 log("SINGLE_AGENT_CHAT_FASTPATH verified="+str(verified)+" messages="+str(len(messages) if isinstance(messages,list) else 0))
 return verified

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
 global CHAT_SEEN
 memory.pop("recentChat", None); memory.pop("pendingChat", None)
 added=[]; now=time.monotonic()
 # snapshot and event-feed expose the same chat row with different envelope IDs/timestamps.
 # Deduplicate on stable message IDs when present and on sender+normalized body across transports.
 for key,expires in list(CHAT_SEEN.items()):
  if expires<=now: CHAT_SEEN.pop(key,None)
 for message in normalize_chat_messages(items):
  sender=str(message.get("playerNamePlain",message.get("playerName", ""))).strip().casefold()
  if AGENT_PLAYER_NAME and AGENT_PLAYER_NAME.casefold() in sender: continue
  body=" ".join(str(message.get("textPlain",message.get("text",""))).split()).casefold()
  if not body: continue
  aliases=[]
  for field in ("id","sequence"):
   value=message.get(field)
   if value is not None: aliases.append(field+":"+str(value))
  aliases.append("body:"+sender+":"+body)
  if any(CHAT_SEEN.get(key,0)>now for key in aliases): continue
  for key in aliases:
   ttl=CHAT_ID_DEDUPE_WINDOW if key.startswith(("id:","sequence:")) else CHAT_DEDUPE_WINDOW
   CHAT_SEEN[key]=now+ttl
  message["_controllerReceivedMonotonic"]=now; added.append(message)
 if len(CHAT_SEEN)>8192:
  CHAT_SEEN={key:expires for key,expires in CHAT_SEEN.items() if expires>now}
 return added

def filter_new_feed_events(events):
 global EVENT_SEEN
 now=time.monotonic()
 for key,expires in list(EVENT_SEEN.items()):
  if expires<=now: EVENT_SEEN.pop(key,None)
 fresh=[]; duplicates=0
 volatile={"time","timestamp","createdAt","updatedAt","sequence","cursor","receivedAt"}
 for envelope in events if isinstance(events,list) else []:
  if not isinstance(envelope,dict): continue
  event=envelope.get("event",envelope.get("data",envelope))
  if not isinstance(event,dict): continue
  event_type=str(event.get("type") or envelope.get("type") or envelope.get("key") or "unknown")
  if event_type.lower().startswith(("block:","blockchange:","block-change:")) and envelope.get("priority")!="high":
   continue
  stable=envelope.get("eventId") or envelope.get("id") or event.get("eventId") or event.get("id")
  if stable is not None:
   fingerprint=event_type+":id:"+str(stable)
  else:
   stable_payload={k:v for k,v in event.items() if k not in volatile}
   event_key=str(envelope.get("key",""))
   fingerprint=event_type+":"+event_key+":"+json.dumps(stable_payload,sort_keys=True,ensure_ascii=False,separators=(",",":"),default=str)
  if EVENT_SEEN.get(fingerprint,0)>now:
   duplicates+=1; continue
  EVENT_SEEN[fingerprint]=now+120.0
  fresh.append(envelope)
 if len(EVENT_SEEN)>2048:
  EVENT_SEEN={key:expires for key,expires in EVENT_SEEN.items() if expires>now}
 return fresh,duplicates

def snapshot_tick(cursor):
 global snapshot_cursor
 payload={"categories":["messages","processorNotifications","blockChanges","attention","chat","resources"],"maxBlocks":1000,"maxMessages":100}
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

def prevent_readonly_loop(actions, context, memory):
 global WORLD_READY
 if not isinstance(actions,list) or not actions: return actions
 if WORLD_READY is False:
  kept=[a for a in actions if isinstance(a,dict) and a.get("op")=="chat.send"]
  if len(kept)!=len(actions): log("WORLD_ACTIONS_DEFERRED reason=world_or_local_player_unavailable count="+str(len(actions)-len(kept)))
  return kept
 if context.get("chat"): return actions
 if any(isinstance(action,dict) and action.get("op")=="build.queue.clear" for action in actions):
  metric_add("blocked")
  log("BUILD_QUEUE_CLEAR_SUPPRESSED reason=no_explicit_user_request")
  return []
 queue=context.get("buildQueue",{}) if isinstance(context.get("buildQueue",{}),dict) else {}
 queued=queue.get("plans",[]) if isinstance(queue.get("plans",[]),list) else []
 errors=context.get("actionErrors",[]) if isinstance(context.get("actionErrors"),list) else []
 failed_restore_names={str((e.get("payload") or {}).get("name")) for e in errors if isinstance(e,dict) and e.get("op")=="plan.restore" and e.get("code")=="PLAN_RESTORE_READBACK_MISMATCH" and isinstance(e.get("payload"),dict) and e.get("payload",{}).get("name")}
 for action in actions:
  blocked_plan=memory.get("blockedPlan",{}) if isinstance(memory.get("blockedPlan"),dict) else {}
  if isinstance(action,dict) and action.get("op")=="game.schematicSearch" and blocked_plan.get("name"):
   query=str((action.get("payload") or {}).get("query", "")).lower()
   blocked_query=str(blocked_plan.get("name", "")).replace("mlogly-", "").replace("-", " ").lower()
   if blocked_query and blocked_query in query:
    memory["nextStep"]="The saved plan's schematic search already failed and its reactor placement was rejected. Do not search this schematic again; use plan.get and direct build.queue.add for missing blocks, then find a suitable surface if rejected."
    metric_add("blocked")
    log("PLAN_SCHEMATIC_SEARCH_SUPPRESSED name="+str(blocked_plan.get("name")))
    return []
  if isinstance(action,dict) and action.get("op") in ("plan.activate","plan.restore"):
   name=(action.get("payload") or {}).get("name") if isinstance(action.get("payload"),dict) else None
   blocked_plan=memory.get("blockedPlan",{}) if isinstance(memory.get("blockedPlan"),dict) else {}
   if isinstance(name,str) and blocked_plan.get("name")==name:
    reason=str(blocked_plan.get("reason") or "Previous restore did not pass live readback")
    memory["nextStep"]="The saved plan '"+name+"' is blocked after failed live readback. Keep the construction goal active; use a different direct build strategy and do not activate or restore this plan again."
    metric_add("blocked")
    log("PLAN_RESTORE_SUPPRESSED name="+name+" reason=blocked_plan_memory")
    return []
   if isinstance(name,str) and name in failed_restore_names:
    reason="PLAN_RESTORE_READBACK_MISMATCH: saved plan '"+name+"' returned API ok but no matching world tile/queue change; do not retry this plan."
    memory["blockedPlan"]={"status":"FAILED","name":name,"reason":reason,"at":int(time.time())}
    memory["lastReason"]=reason
    memory["nextStep"]="Delete the failed named plan with plan.delete, verify it is absent, then choose a different strategy; the goal remains active."
    metric_add("blocked")
    log("PLAN_RESTORE_BLOCKED name="+name+" reason=previous_live_readback_mismatch")
    return []
  if isinstance(action,dict) and action.get("op")=="plan.activate" and not queued:
   name=(action.get("payload") or {}).get("name") if isinstance(action.get("payload"),dict) else None
   blocked=memory.get("blockedPlan",{}) if isinstance(memory.get("blockedPlan"),dict) else {}
   if isinstance(name,str) and name and blocked.get("name")!=name:
    log("PLAN_ACTIVATE_PROMOTED_TO_RESTORE name="+name+" reason=selection_is_not_construction")
    return [{"op":"plan.restore","payload":{"name":name}}]
   if isinstance(name,str) and blocked.get("name")==name:
    log("PLAN_ACTIVATE_SUPPRESSED name="+name+" reason=previous_restore_failed")
    return []
 readonly={"world.query.tile","world.query.blocksInRadius","world.query.blocksInRadiusNext","world.query.blocksInRect","world.query.worldSnapshot","unit.getState","player.list","resources.core","resources.all","plan.get"}
 previous=(memory.get("lastModelActions") or memory.get("lastActions",[])) if isinstance(memory,dict) else []
 repeated_readonly=bool(previous) and all(isinstance(a,dict) and a.get("op") in readonly for a in previous) and all(isinstance(a,dict) and a.get("op") in readonly for a in actions)
 build_actions=[a for a in actions if isinstance(a,dict) and a.get("op")=="build.queue.add"]
 errors=context.get("actionErrors",[]) if isinstance(context.get("actionErrors"),list) else []
 rejected_build=False
 for action in build_actions:
  plans=(action.get("payload") or {}).get("plans",[])
  for plan in plans if isinstance(plans,list) else []:
   for error in errors:
    if not isinstance(error,dict) or error.get("op")!="build.queue.add" or error.get("code") not in ("BUILD_TILE_OCCUPIED","BLOCK_TYPE_NOT_FOUND","INVALID_BLOCK_TYPE","BUILD_READBACK_MISMATCH"):
     continue
    reason=str(error.get("localReason") or error.get("message") or "")
    failed_payload=error.get("payload",{}) if isinstance(error.get("payload"),dict) else {}
    failed_plans=failed_payload.get("plans",[]) if isinstance(failed_payload.get("plans"),list) else []
    failed_strategy=error.get("strategy",{}) if isinstance(error.get("strategy"),dict) else {}
    requested_ore=(action.get("payload") or {}).get("ore") if isinstance(action.get("payload"),dict) else None
    same_strategy=any(isinstance(fp,dict) and fp.get("type")==plan.get("type") for fp in failed_plans) or (bool(requested_ore) and requested_ore==failed_strategy.get("ore")) or plan.get("type")==failed_strategy.get("type")
    if same_strategy or (str(plan.get("x")) in reason and str(plan.get("y")) in reason):
     rejected_build=True
 if not repeated_readonly and not rejected_build:
  return actions
 players=context.get("players",{}).get("players",[])
 agent=next((p for p in players if is_agent_player(p) and isinstance(p.get("id"),int)),None)
 if not isinstance(agent,dict): return actions
 capability=context.get("buildCapability",{}) if isinstance(context.get("buildCapability"),dict) else {}
 if rejected_build:
  failed_types=[]
  for error in errors:
   if not isinstance(error,dict) or error.get("op")!="build.queue.add" or error.get("code")!="BUILD_READBACK_MISMATCH": continue
   payload=error.get("payload",{}) if isinstance(error.get("payload"),dict) else {}
   failed_types.extend(str(p.get("type")) for p in payload.get("plans",[]) if isinstance(p,dict) and p.get("type"))
  goal=str(memory.get("summary",memory.get("nextStep",context.get("goal",""))))[:160] if isinstance(memory,dict) else str(context.get("goal",""))[:160]
  memory["failedStrategy"]={"status":"REJECTED","goal":goal,"reason":"BUILD_READBACK_MISMATCH; strategy/type rejected until a different verified plan is selected","failedTypes":sorted(set(failed_types)),"at":int(time.time())}
  memory["nextStep"]="Choose a different verified build strategy; the goal remains active."
  metric_add("blocked")
  log("MODEL_NO_PROGRESS_BLOCKED reason=build_strategy_rejected goal="+goal[:100]+" types="+",".join(sorted(set(failed_types))))
  return []
 if repeated_readonly:
  metric_add("blocked")
  log("MODEL_NO_PROGRESS_BLOCKED reason=repeated_readonly_no_verified_next_action; autodrill fallback disabled")
  return []
 return actions


def clear_deleted_plan_block(memory, action_results):
 if not isinstance(memory,dict) or not isinstance(action_results,list): return False
 deleted=False
 for entry in action_results:
  if not isinstance(entry,dict) or entry.get("op")!="plan.delete" or entry.get("status")!="ok" or entry.get("verified") is not True:
   continue
  readback=entry.get("readback",{}) if isinstance(entry.get("readback"),dict) else {}
  if readback.get("kind")!="named-plan-readback" or readback.get("present") is not False or readback.get("verified") is not True:
   continue
  payload=entry.get("payload",{}) if isinstance(entry.get("payload"),dict) else {}
  name=payload.get("name")
  if not isinstance(name,str) or not name: continue
  feedback=load_json(FEEDBACK_FILE,{"actionErrors":[]})
  errors=feedback.get("actionErrors",[]) if isinstance(feedback.get("actionErrors"),list) else []
  kept=[]
  for error in errors:
   error_payload=error.get("payload",{}) if isinstance(error,dict) and isinstance(error.get("payload"),dict) else {}
   error_data=error.get("error",{}) if isinstance(error,dict) and isinstance(error.get("error"),dict) else {}
   matches=(isinstance(error,dict) and error.get("op")=="plan.restore" and
            error_payload.get("name")==name and error_data.get("code")=="PLAN_RESTORE_READBACK_MISMATCH")
   if not matches: kept.append(error)
  if len(kept)!=len(errors):
   feedback["actionErrors"]=kept
   save_json(FEEDBACK_FILE,feedback)
  blocked_plan=memory.get("blockedPlan",{}) if isinstance(memory.get("blockedPlan"),dict) else {}
  plan_cleared=blocked_plan.get("name")==name
  if plan_cleared: memory.pop("blockedPlan",None)
  blocked=memory.get("blockedGoal",{}) if isinstance(memory.get("blockedGoal"),dict) else {}
  reason=str(blocked.get("reason",""))
  legacy_cleared=blocked.get("plan")==name or (blocked.get("goal")==name and "PLAN_RESTORE_READBACK_MISMATCH" in reason)
  if legacy_cleared: memory.pop("blockedGoal",None)
  if plan_cleared or legacy_cleared:
   memory["lastReason"]="Failed disposable plan '"+name+"' was deleted and its absence verified; the user's goal remains active."
   memory["nextStep"]="Choose a materially different strategy for the active goal; do not retry the deleted plan."
  deleted=True
  log("PLAN_DELETE_VERIFIED name="+name+" blocked_plan_cleared="+str(plan_cleared).lower()+" legacy_block_cleared="+str(legacy_cleared).lower())
 return deleted


def reject_goal_misaligned_builds(actions, memory, label="single-agent"):
 if not isinstance(actions,list) or not isinstance(memory,dict): return actions
 goal=" ".join(str(memory.get(k,"")) for k in ("summary","nextStep","lastReason","openTasks"))
 if not re.search(r"thorium|reactor|торий|реактор",goal,re.I): return actions
 kept=[]
 for action in actions:
  if not isinstance(action,dict) or action.get("op") not in ("build.queue.add","game.autodrill"):
   kept.append(action); continue
  op=action.get("op")
  payload=action.get("payload",{}) if isinstance(action.get("payload"),dict) else {}
  plans=payload.get("plans",[]) if isinstance(payload.get("plans"),list) else []
  if op=="game.autodrill":
   ore=payload.get("ore") or payload.get("oreItem")
   if ore is True and isinstance(payload.get("output"),str): ore=payload.get("output")
   bad=[{"type":"game.autodrill"}] if ore!="thorium" else []
  else:
   bad=[plan for plan in plans if isinstance(plan,dict) and (plan.get("type")=="mechanical-drill" or payload.get("ore")=="titanium" or payload.get("oreItem")=="titanium")]
  if not bad:
   kept.append(action); continue
  failed_types=sorted({str(plan.get("type")) for plan in bad if plan.get("type")})
  reason="WORKER_GOAL_MISMATCH: active thorium-reactor goal rejects mechanical-drill/titanium substitution; autodrill must explicitly target thorium."
  existing=memory.get("failedStrategy",{}) if isinstance(memory.get("failedStrategy"),dict) else {}
  if existing.get("reason")!=reason or existing.get("failedTypes")!=failed_types:
   remember_action_error(op,payload,{"error":{"code":"WORKER_GOAL_MISMATCH","message":reason,"retryable":False}},label,reason,{"type":failed_types,"ore":payload.get("ore") or payload.get("oreItem"),"goal":goal[:180]})
  memory["failedStrategy"]={"status":"REJECTED","goal":goal[:180],"reason":reason,"failedTypes":failed_types,"at":int(time.time())}
  memory["nextStep"]="Choose a different verified build strategy; the goal remains active."
  metric_add("blocked")
  log("GOAL_BUILD_REJECTED label="+str(label)+" goal=thorium-reactor types="+",".join(failed_types)+" ore="+str(payload.get("ore") or payload.get("oreItem") or "unspecified"))
 return kept

def reject_goal_misaligned_actions(actions, memory, label="single-agent"):
 if not isinstance(actions,list) or not isinstance(memory,dict): return actions
 goal=" ".join(str(memory.get(k,"")) for k in ("summary","nextStep","lastReason"))
 if not re.search(r"thorium|reactor|торий|реактор",goal,re.I) or re.search(r"unit task|unit control|defend|attack|escort|control units",goal,re.I):
  return actions
 kept=[]
 for action in actions:
  if not isinstance(action,dict):
   kept.append(action); continue
  op=action.get("op")
  if op not in ("player.moveTo","player.possess","player.unpossess","unit.command","unit.control","unit.controlMultiple"):
   kept.append(action); continue
  payload=action.get("payload",{}) if isinstance(action.get("payload"),dict) else {}
  reason="WORKER_GOAL_MISMATCH: active thorium-reactor source goal has no unit/player-control subtask; suppress unrelated movement/control."
  remember_action_error(op,payload,{"error":{"code":"WORKER_GOAL_MISMATCH","message":reason,"retryable":False}},label,reason,{"goal":goal[:180]})
  log("GOAL_ACTION_REJECTED op="+str(op)+" reason=unrelated_to_thorium_reactor_goal")
 return kept

def clear_recovered_bounds_block(memory, width, height):
 if not isinstance(memory,dict): return False
 blocked=memory.get("blockedGoal",{}) if isinstance(memory.get("blockedGoal"),dict) else {}
 coord=blocked.get("coordinate",{}) if isinstance(blocked.get("coordinate"),dict) else {}
 reason=str(blocked.get("reason","")).casefold()
 is_bounds_error="out of bounds" in reason or blocked.get("code")=="WORLD_COORDINATE_OUT_OF_BOUNDS"
 if is_bounds_error and (width<=0 or height<=0):
  memory.pop("blockedGoal",None)
  memory["nextStep"]="The world is not loaded and no local player is connected. Preserve the active construction goal and wait for a valid world/player snapshot before issuing game actions."
  memory["lastReason"]="The previous out-of-bounds diagnosis was produced while world.info reported zero dimensions; it was not a real map boundary."
  log("GOAL_BOUNDS_BLOCK_CLEARED_WORLD_UNAVAILABLE coordinate="+str(coord))
  return True
 if not is_bounds_error or not (isinstance(coord.get("x"),int) and isinstance(coord.get("y"),int) and 0<=coord["x"]<width and 0<=coord["y"]<height):
  return False
 memory.pop("blockedGoal",None)
 memory["nextStep"]="Continue the active production request; the previously rejected out-of-bounds coordinate is valid on the current map."
 memory["lastReason"]="Map bounds refreshed from live world.info; the prior out-of-bounds diagnosis is now stale."
 memory["summary"]="Live world bounds refreshed to "+str(width)+"x"+str(height)+"; resume the active production task without repeating the stale bounds scan."
 log("GOAL_BOUNDS_BLOCK_CLEARED_LIVE_TILE_OK x="+str(coord["x"])+" y="+str(coord["y"])+" width="+str(width)+" height="+str(height))
 return True

def mark_out_of_bounds_goal(memory):
 global WORLD_WIDTH,WORLD_HEIGHT,WORLD_READY
 if not isinstance(memory,dict): return False
 if WORLD_READY is False:
  memory["nextStep"]="The world is not loaded or the local player is disconnected. Preserve the active goal and wait for world.info dimensions and the agent player to return; do not mark coordinates out of bounds."
  memory["lastReason"]="World/player unavailable; coordinate validation deferred."
  log("GOAL_BOUNDS_CHECK_DEFERRED reason=world_or_player_unavailable")
  return False
 existing=memory.get("blockedGoal",{}) if isinstance(memory.get("blockedGoal"),dict) else {}
 coordinate=existing.get("coordinate",{}) if isinstance(existing.get("coordinate"),dict) else {}
 if not (isinstance(coordinate.get("x"),int) and isinstance(coordinate.get("y"),int)):
  goal=" ".join(str(memory.get(k,"")) for k in ("summary","nextStep","lastReason"))
  match=re.search(r"\((\d+)\s*,\s*(\d+)\)",goal)
  if not match: return False
  coordinate={"x":int(match.group(1)),"y":int(match.group(2))}
 x,y=coordinate["x"],coordinate["y"]
 rows=tty(["raw world.query.tile "+json.dumps({"x":x,"y":y},separators=(",",":"))])
 row=rows[0] if rows else {}
 if isinstance(row,dict) and row.get("status")=="ok":
  tile=row.get("payload",{}) if isinstance(row.get("payload"),dict) else {}
  goal=" ".join(str(memory.get(k,"")) for k in ("summary","nextStep","lastReason"))
  if re.search(r"thorium|reactor|торий|реактор",goal,re.I) and tile.get("type")=="air" and tile.get("oreItem") not in ("thorium",None):
   reason="Previous thorium-source target ("+str(x)+","+str(y)+") is air over "+str(tile.get("oreItem"))+" ore, not thorium; do not substitute a mechanical drill/titanium build."
   memory["blockedGoal"]={"status":"BLOCKED","goal":goal[:180],"reason":reason,"coordinate":{"x":x,"y":y},"liveTile":{"type":tile.get("type"),"oreItem":tile.get("oreItem"),"team":tile.get("team")},"at":int(time.time())}
   memory["lastReason"]=reason
   memory["nextStep"]="Scan valid map sectors for oreItem=thorium; keep the titanium footprint at ("+str(x)+","+str(y)+") untouched."
   log("GOAL_BLOCKED_WRONG_ORE "+reason)
   return True
  if existing.get("reason") and "outside world bounds" in str(existing.get("reason")):
   memory.pop("blockedGoal",None)
   log("GOAL_BOUNDS_BLOCK_CLEARED_LIVE_TILE_OK x="+str(x)+" y="+str(y)+" ore="+str(tile.get("oreItem")))
   return True
  return False
 error=row.get("error",{}) if isinstance(row,dict) and isinstance(row.get("error"),dict) else {}
 if error.get("code")!="WORLD_COORDINATE_OUT_OF_BOUNDS": return False
 details=error.get("details",{}) if isinstance(error.get("details"),dict) else {}
 if isinstance(details.get("worldWidth"),int) and isinstance(details.get("worldHeight"),int):
  WORLD_WIDTH=details["worldWidth"]; WORLD_HEIGHT=details["worldHeight"]
 goal=" ".join(str(memory.get(k,"")) for k in ("summary","nextStep","lastReason"))
 reason="Active plan coordinate ("+str(x)+","+str(y)+") was rejected by live world readback as out of bounds."
 memory["blockedGoal"]={"status":"BLOCKED","goal":goal[:180],"reason":reason,"coordinate":{"x":x,"y":y},"worldBounds":{"width":WORLD_WIDTH,"height":WORLD_HEIGHT},"at":int(time.time())}
 memory["lastReason"]=reason
 memory["nextStep"]="Rescan the current world and use only coordinates accepted by world.query.tile; never retry this coordinate."
 log("GOAL_BLOCKED_OUT_OF_BOUNDS "+reason)
 return True

def reject_out_of_bounds_actions(actions, label="single-agent"):
 if not isinstance(actions,list) or WORLD_WIDTH<=0 or WORLD_HEIGHT<=0: return actions
 kept=[]
 for action in actions:
  if not isinstance(action,dict):
   kept.append(action); continue
  op=action.get("op"); payload=action.get("payload",{}) if isinstance(action.get("payload"),dict) else {}
  invalid=[]
  if op in ("world.query.tile","world.query.blocksInRadius"):
   x,y=payload.get("x"),payload.get("y")
   if isinstance(x,int) and isinstance(y,int) and not (0<=x<WORLD_WIDTH and 0<=y<WORLD_HEIGHT): invalid=[{"x":x,"y":y}]
  elif op=="world.query.blocksInRect":
   start=payload.get("start",{}); end=payload.get("end",{})
   for point in (start,end):
    if isinstance(point,dict) and isinstance(point.get("x"),int) and isinstance(point.get("y"),int) and not (0<=point["x"]<WORLD_WIDTH and 0<=point["y"]<WORLD_HEIGHT): invalid.append({"x":point["x"],"y":point["y"]})
  elif op=="build.queue.add":
   plans=payload.get("plans",[]) if isinstance(payload.get("plans"),list) else []
   invalid=[{"x":plan.get("x"),"y":plan.get("y")} for plan in plans if isinstance(plan,dict) and isinstance(plan.get("x"),int) and isinstance(plan.get("y"),int) and not (0<=plan["x"]<WORLD_WIDTH and 0<=plan["y"]<WORLD_HEIGHT)]
  if not invalid:
   kept.append(action); continue
  reason="WORLD_COORDINATE_OUT_OF_BOUNDS: "+json.dumps({"invalid":invalid,"worldWidth":WORLD_WIDTH,"worldHeight":WORLD_HEIGHT},separators=(",",":"))
  remember_action_error(op,payload,{"error":{"code":"WORLD_COORDINATE_OUT_OF_BOUNDS","message":reason,"details":{"worldWidth":WORLD_WIDTH,"worldHeight":WORLD_HEIGHT},"retryable":False}},label,reason)
  metric_add("blocked")
  log("ACTION_BLOCKED_OUT_OF_BOUNDS op="+str(op)+" "+reason[:300])
 return kept

def main():
 global API_UNREACHABLE,API_RETRY_AT,snapshot_cursor,PLAYER_UNAVAILABLE_LOGGED,WORLD_WIDTH,WORLD_HEIGHT,WORLD_READY
 ROOT.mkdir(parents=True,exist_ok=True); STOP.unlink(missing_ok=True); PID.write_text(str(os.getpid())); WORLD_READY=False
 # Bounds are never restored from stale feedback: validate coordinates against the live world tile API.
 last_snapshot=0; last_state=0; last_metadata_state=0; last_server_check=0; last_build_readback=0; last_world_ready=False; last_state_payload={}; failures=0; server_payload={}; inference_executor=concurrent.futures.ThreadPoolExecutor(max_workers=1); inference_future=None; chat_inbox=[]; CHAT_SEEN.clear(); pending_context=None; force_main=False; initial_inference_pending=True; memory=load_json(MEMORY_FILE,{"summary":"Fresh start","openTasks":[],"nextStep":"Inspect game state","recentEvents":[],"pendingEvents":[],"turn":0}); recover_pending_chat(memory)
 if clear_recovered_bounds_block(memory,0,0): save_json(MEMORY_FILE,memory)
 last_restore=next((entry for entry in reversed(memory.get("lastActionResults",[])) if isinstance(entry,dict) and entry.get("op")=="plan.restore"),None) if isinstance(memory.get("lastActionResults",[]),list) else None
 if isinstance(last_restore,dict) and last_restore.get("verified") is not True:
  restore_response=last_restore.get("response",{})
  restore_name=(last_restore.get("readback",{}) or {}).get("name") if isinstance(last_restore.get("readback"),dict) else None
  if not restore_name and isinstance(last_restore.get("payload"),dict): restore_name=last_restore["payload"].get("name")
  if isinstance(restore_name,str) and restore_name:
   memory["blockedPlan"]={"status":"FAILED","name":restore_name,"reason":"PLAN_RESTORE_READBACK_MISMATCH: previous API success did not produce a matching queued or already-built tile; choose a different construction strategy and do not retry this plan.","at":int(time.time())}
   memory["nextStep"]="The selected saved plan failed live readback. Keep the construction goal active, choose a materially different feasible strategy, and perform a real build action. Do not search for or restore this same plan again."
   memory["lastReason"]=memory["blockedPlan"]["reason"]
   log("PLAN_RESTORE_FAILURE_MIGRATED name="+restore_name+" source=lastActionResults goal_preserved=true")
 legacy_block=memory.get("blockedGoal",{}) if isinstance(memory.get("blockedGoal"),dict) else {}
 legacy_reason=str(legacy_block.get("reason",""))
 if "WORKER_GOAL_MISMATCH" in legacy_reason or "strategy/type rejected until a different verified plan" in legacy_reason:
  memory["failedStrategy"]={**legacy_block,"status":"REJECTED"}
  memory.pop("blockedGoal",None)
  memory["nextStep"]="Choose a different verified build strategy; the goal remains active."
  log("LEGACY_STRATEGY_BLOCK_MIGRATED scope=failedStrategy goal_unblocked=true")
 elif "PLAN_RESTORE_READBACK_MISMATCH" in legacy_reason:
  failed_name=legacy_block.get("plan") or legacy_block.get("goal")
  if isinstance(failed_name,str) and failed_name:
   memory["blockedPlan"]={"status":"FAILED","name":failed_name,"reason":legacy_reason,"at":int(time.time())}
   memory.pop("blockedGoal",None)
   memory["nextStep"]="Delete the failed named plan with plan.delete, verify it is absent, then choose a different strategy; the goal remains active."
   log("LEGACY_PLAN_BLOCK_MIGRATED plan="+failed_name+" goal_unblocked=true")
 mark_out_of_bounds_goal(memory)
 memory["pendingEvents"]=[e for e in (memory.get("pendingEvents",[]) if isinstance(memory.get("pendingEvents"),list) else []) if isinstance(e,dict) and e.get("type")!="blockChanges"][-16:]
 if "scan budget exhausted" in str(memory.get("lastReason","")).casefold() or "scan budget exhausted" in str(memory.get("summary","")).casefold():
  memory["lastReason"]="Scan budget limits only scans; construction and named-plan operations remain available."
  memory["summary"]="Prioritize the active construction request and verified builder actions; do not repeat unit.list."
 feedback=load_json(FEEDBACK_FILE,{"actionErrors":[]})
 stale_errors=[e for e in feedback.get("actionErrors",[]) if isinstance(e,dict) and e.get("op")=="plan.restore" and (e.get("error") or {}).get("code")=="PLAN_RESTORE_READBACK_MISMATCH"]
 if stale_errors:
  feedback["actionErrors"]=[e for e in feedback.get("actionErrors",[]) if e not in stale_errors]; save_json(FEEDBACK_FILE,feedback)
  blocked=memory.get("blockedGoal",{}) if isinstance(memory.get("blockedGoal"),dict) else {}
  if blocked.get("goal")=="mlogly-thorium-reactor-source" or "PLAN_RESTORE_READBACK_MISMATCH" in str(blocked.get("reason","")): memory.pop("blockedGoal",None)
  blocked_plan=memory.get("blockedPlan",{}) if isinstance(memory.get("blockedPlan"),dict) else {}
  if blocked_plan.get("name")=="mlogly-thorium-reactor-source": memory.pop("blockedPlan",None)
  memory["summary"]="Resume mlogly-thorium-reactor-source; restore skips already-present blocks and verifies the live builder queue."
  memory["nextStep"]="Restore the missing thorium reactor at (379,472), then verify the live queue and tile."
  memory["lastReason"]="Stale restore failure cleared after filtered plan restore and queue readback were implemented."
  log("PLAN_RESTORE_FAILURES_CLEARED count="+str(len(stale_errors))+" reason=restore_implementation_updated")
 save_json(MEMORY_FILE,memory); snapshot_cursor=load_json(SNAPSHOT_FILE,{}).get("snapshotId")
 log("START model="+MODEL+" gpu_endpoint="+OLLAMA+" think=false inference_executor=1 chat=shared keep_alive=forever_while_controller_active")
 try:
  server_payload={}; last_server_check=0.0
  try:
   server_payload=server_state()
   last_server_check=time.monotonic()
   log("STARTUP_SERVER_CHECK target="+TARGET_SERVER_ID+" complete")
  except Exception as e:
   log_classified("STARTUP_SERVER_SWITCH_PENDING",type(e).__name__+": "+str(e)[:240],interval=30)
  threading.Thread(target=keepalive_background,name="mlogly-model-keepalive",daemon=True).start()
  log("MODEL_KEEPALIVE_BACKGROUND started; controller loop is not blocked; gameplay_inference_think=false; planner_disabled=true")
  try:
   snapshot_cursor=None; log("EVENT_FEED_MODE enabled; periodic snapshot polling disabled")
   log("SINGLE_INFERENCE_MODE think=false inference_executors=1 chat=shared planner=disabled")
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
     snapshot_cursor=None
     last_snapshot=time.monotonic(); last_state=0; last_metadata_state=0; last_server_check=0
     continue
    # World changes are collected by the mod event feed; no snapshot.create polling here.
    last_snapshot=time.monotonic()
    events=tty(['raw event.feed.poll {"limit":64,"waitMs":1000}'])
    event_payload=events[0].get("payload",{}) if events else {}
    raw_feed_events=event_payload.get("events",[]) if isinstance(event_payload,dict) else []
    feed_events,duplicate_feed_count=filter_new_feed_events(raw_feed_events)
    if duplicate_feed_count:
     log_classified("EVENT_FEED_DUPLICATES_SKIPPED","count="+str(duplicate_feed_count),interval=10)
    if feed_events:
     event_types=sorted({str(ev.get("type") or e.get("key") or "unknown") for e in feed_events if isinstance(e,dict) for ev in [e.get("event",e.get("data",e))] if isinstance(ev,dict)})
     log_classified("EVENT_FEED_RECEIVED","count="+str(len(feed_events))+" types="+",".join(event_types[:8]),interval=10)
    urgent=any(e.get("priority")=="high" for e in feed_events if isinstance(e,dict))
    feed_chat=[]; feed_game_events=[]
    for envelope in feed_events:
     if not isinstance(envelope,dict): continue
     event=envelope.get("event",envelope.get("data",envelope))
     if isinstance(event,dict) and event.get("type") in ("chatBatch","chat","chatMessage"):
      feed_chat.extend(normalize_chat_messages([event]))
     elif isinstance(event,dict):
      category="attention" if envelope.get("priority")=="high" else "blockChanges"
      feed_game_events.append({"type":category,"data":event})
    if feed_game_events:
     memory.setdefault("pendingEvents",[]).extend(feed_game_events)
     memory["pendingEvents"]=memory["pendingEvents"][-16:]
     memory.setdefault("recentEvents",[]).extend(feed_game_events)
     memory["recentEvents"]=memory["recentEvents"][-160:]
    new_feed_chat=append_chat_messages(memory,feed_chat)
    if new_feed_chat:
     fast_reply=fast_chat_reply(new_feed_chat)
     if fast_reply:
      fast_results=execute_actions([{"op":"chat.send","payload":{"message":fast_reply}}],"single-agent-chat-fast-reply",allow_chat=True)
      fast_verified=any(x.get("op")=="chat.send" and x.get("status")=="ok" for x in fast_results)
      log("CHAT_FAST_REPLY verified="+str(fast_verified))
      if not fast_verified: chat_inbox.extend(new_feed_chat); chat_inbox=chat_inbox[-8:]; force_main=True
     else:
      chat_inbox.extend(new_feed_chat); chat_inbox=chat_inbox[-8:]; force_main=True
      log("CHAT_RECEIVED source=event-feed count="+str(len(new_feed_chat))+" handoff=single-agent")
    # Incoming chat must preempt nonessential maintenance and reach Qwen from the cached context.
    if not new_feed_chat and time.monotonic()-last_build_readback>=2.0:
     verify_pending_builds()
     last_build_readback=time.monotonic()
    if not new_feed_chat and time.monotonic()-last_server_check>=SERVER_CHECK_SECONDS:
     server_payload=server_state(); last_server_check=time.monotonic()
    if inference_future is not None and inference_future.done():
     deleted_plan_unblocked=False
     schematic_followup=False; action_results=[]; plan_restore_failed=False
     try:
      answer=inference_future.result()
      context=pending_context
      if answer.get("memory"): memory["summary"]=str(answer["memory"])[:600]
      memory["lastReason"]=str(answer.get("reason",answer.get("memory","")))[:1000]
      memory["turn"]=int(memory.get("turn",0))+1
      actions=answer.get("actions",[])
      memory["lastModelActions"]=[{"op":x.get("op"),"payload":x.get("payload",{})} for x in actions[:1] if isinstance(x,dict)]
      actions=actions[:1] if isinstance(actions,list) else []
      if context.get("chat"):
       actions=reject_out_of_bounds_actions(actions,"single-agent-chat")
      else:
       if any(isinstance(x,dict) and x.get("op")=="chat.send" for x in actions): log("CHAT_SEND_SUPPRESSED_NO_INCOMING_CHAT")
       actions=[x for x in actions if not (isinstance(x,dict) and x.get("op")=="chat.send")]
       actions=prevent_readonly_loop(actions,context,memory)
       actions=reject_goal_misaligned_builds(actions,memory,"single-agent")
       actions=reject_goal_misaligned_actions(actions,memory,"single-agent")
       actions=reject_out_of_bounds_actions(actions,"single-agent")
       previous_search=memory.get("lastSchematicSearch",{}) if isinstance(memory.get("lastSchematicSearch",{}),dict) else {}
       if actions and actions[0].get("op")=="game.schematicSearch":
        query=str((actions[0].get("payload") or {}).get("query","")).strip().casefold()
        if query and query==str(previous_search.get("query","")).strip().casefold() and previous_search.get("empty") is True:
         log("SCHEMATIC_SEARCH_DUPLICATE_SUPPRESSED query="+query[:80]); actions=[]
       capability=context.get("buildCapability",{}) if isinstance(context.get("buildCapability",{}),dict) else {}
       if actions and actions[0].get("op") in BUILD_PLAN_OPERATIONS and capability and (not capability.get("available") or capability.get("error")):
        log("BUILD_ACTION_DEFERRED reason=builder_unavailable error="+str(capability.get("error",{}))[:220])
        actions=[]
       if not actions:
        fallback=choose_restore_plan_action(context,memory)
        if fallback:
         actions=[fallback]
         fallback_payload=fallback.get("payload",{}) if isinstance(fallback.get("payload"),dict) else {}
         if fallback.get("op")=="plan.restore": log("PLAN_RESTORE_FAST_FALLBACK name="+str(fallback_payload.get("name")))
         else: log("PLAN_RESTORE_FAST_FALLBACK op="+str(fallback.get("op"))+" plans="+str(len(fallback_payload.get("plans",[]))))
      agent_present=any(is_agent_player(p) for p in context["players"].get("players",[]))
      action_results=execute_actions(actions,"single-agent",allow_chat=bool(context.get("chat")),allow_build=agent_present,allow_player=agent_present,core_locations=context.get("coreLocations",[]))
      schematic_followup=False
      for result in action_results:
       if result.get("op")!="game.schematicSearch" or result.get("status")!="ok": continue
       response=result.get("response",{}) if isinstance(result.get("response",{}),dict) else {}
       query=str((result.get("payload") or {}).get("query","")).strip()
       matches=response.get("matches",[]); total=response.get("total",len(matches) if isinstance(matches,list) else 0)
       empty=(total==0 or matches==[])
       memory["lastSchematicSearch"]={"query":query,"empty":bool(empty),"at":int(time.time())}
       schematic_followup=not empty
      deleted_plan_unblocked=clear_deleted_plan_block(memory,action_results)
      plan_restore_failed=False
      for restore_result in action_results:
       if isinstance(restore_result,dict) and restore_result.get("op")=="plan.restore" and restore_result.get("verified") is not True:
        restore_name=(restore_result.get("payload") or {}).get("name") or (restore_result.get("readback") or {}).get("name")
        if isinstance(restore_name,str) and restore_name:
         memory["blockedPlan"]={"status":"FAILED","name":restore_name,"reason":"PLAN_RESTORE_READBACK_MISMATCH: API accepted restore but no matching queued or already-built tiles were confirmed; choose a different construction strategy and do not retry this plan.","at":int(time.time())}
         memory["lastReason"]=memory["blockedPlan"]["reason"]
         memory["nextStep"]="The selected saved plan failed live readback. Keep the construction goal active, choose a materially different feasible strategy, and perform a real build action. Do not search for or restore this same plan again."
         plan_restore_failed=True
         log("PLAN_RESTORE_BLOCKED name="+restore_name+" reason=live_readback_mismatch_goal_preserved")
      memory["lastActionResults"]=[{"op":x.get("op"),"status":x.get("status"),"verified":x.get("verified"),"response":compact_value(x.get("response",{}),500),"readback":compact_value(x.get("readback",{}),400)} for x in action_results[-2:] if isinstance(x,dict)]
      if any(x.get("op") in ("build.queue.add","game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicPlace","plan.restore") and x.get("verified") is True for x in action_results):
       memory["lastProgressFallbackAt"]=time.time()
       log("PROGRESS_COOLDOWN_STARTED reason=verified_world_build_readback seconds=30")
      worker_reports=0
      if context.get("chat"):
       # API acceptance is enough to suppress fallback; chat.send has no reliable world-style readback.
       sent=next((x for x in action_results if x.get("op")=="chat.send" and x.get("status")=="ok"),None)
       if not sent:
        fallback=fast_chat_reply(context.get("chat",[]))
        if fallback:
         retry=execute_actions([{"op":"chat.send","payload":{"message":fallback}}],"single-agent-chat-fast-reply",allow_chat=True)
         log("SINGLE_AGENT_CHAT_FAST_REPLY verified="+str(any(x.get("op")=="chat.send" and x.get("status")=="ok" and (x.get("readback") or {}).get("verified") for x in retry)))
        else:
         log("SINGLE_AGENT_CHAT_NO_REPLY model_produced_no_valid_chat_action")
      for processed_chat in context.get("chat",[]):
       try: chat_inbox.remove(processed_chat)
       except ValueError: pass
      event_count=int(context.get("_pendingEventCount",0))
      for processed_event in context.get("_pendingEventSnapshot",[]):
       try: memory["pendingEvents"].remove(processed_event)
       except ValueError: pass
      memory["lastActions"]=[{"op":x.get("op"),"payload":x.get("payload",{})} for x in actions[:1] if isinstance(x,dict)]
      worker_reports=0
      save_json(MEMORY_FILE,memory)
      idle=not context["events"] and not context["chat"] and not actions and not worker_reports
      log("SINGLE_AGENT_CYCLE_DONE turn="+str(memory["turn"])+" idle="+str(idle)+" events="+str(len(context["events"]))+" chat="+str(len(context["chat"]))+" players="+str(len(context["players"].get("players",[])))+" actions="+str(min(1,len(actions)))+" worker_reports="+str(worker_reports))
     except Exception as e:
      log("INFERENCE_ERROR "+type(e).__name__+": "+str(e)[:400])
     if schematic_followup: log("SCHEMATIC_SEARCH_FOLLOWUP_QUEUED")
     inference_future=None; pending_context=None; force_main=bool(deleted_plan_unblocked or plan_restore_failed or chat_inbox or schematic_followup)
    if inference_future is None and (force_main or time.monotonic()-last_state>=SUMMARY_SECONDS):
     # Chat is latency-sensitive: use the last valid world/resource snapshot instead of
     # blocking the handoff on several synchronous agent-tty calls.
     if not chat_inbox or not last_state_payload.get("player.list"):
      rows=tty(['raw resources.core {}','raw resources.all {}','raw player.list {}'])
      last_state_payload.update({str(x.get("op")):x.get("payload",{}) for x in rows if x.get("status")=="ok"})
     if (not chat_inbox or not last_state_payload.get("world.info")) and (last_metadata_state==0 or time.monotonic()-last_metadata_state>=60.0):
      metadata_rows=tty(['raw plan.list {}','raw world.info {}'])
      last_state_payload.update({str(x.get("op")):x.get("payload",{}) for x in metadata_rows if x.get("status")=="ok"})
      if any(x.get("op")=="world.info" and x.get("status")!="ok" for x in metadata_rows):
       last_state_payload.pop("world.info",None);WORLD_WIDTH=0;WORLD_HEIGHT=0;WORLD_READY=False
      last_metadata_state=time.monotonic()
     world_info=last_state_payload.get("world.info",{})
     if isinstance(world_info,dict) and isinstance(world_info.get("width"),int) and isinstance(world_info.get("height"),int):
      old_bounds=(WORLD_WIDTH,WORLD_HEIGHT); WORLD_WIDTH=world_info["width"]; WORLD_HEIGHT=world_info["height"]
      if WORLD_WIDTH>0 and WORLD_HEIGHT>0: save_json(FEEDBACK_FILE,{**load_json(FEEDBACK_FILE,{}),"worldWidth":WORLD_WIDTH,"worldHeight":WORLD_HEIGHT})
      else: WORLD_READY=False
      if old_bounds!=(WORLD_WIDTH,WORLD_HEIGHT):
       log("WORLD_DIMENSIONS_REFRESHED width="+str(WORLD_WIDTH)+" height="+str(WORLD_HEIGHT))
       if clear_recovered_bounds_block(memory,WORLD_WIDTH,WORLD_HEIGHT):
        save_json(MEMORY_FILE,memory)
     agent_present=any(is_agent_player(p) for p in last_state_payload.get("player.list",{}).get("players",[]))
     world_ready=agent_present and bool(last_state_payload.get("resources.all",{}).get("cores",[])) and WORLD_WIDTH>0 and WORLD_HEIGHT>0
     WORLD_READY=world_ready
     if world_ready and not last_world_ready:
      force_main=True; log("WORLD_READY_TRANSITION inference_requested=true")
     last_world_ready=world_ready
     if agent_present:
      PLAYER_UNAVAILABLE_LOGGED=False
      if time.monotonic()>=PLAYER_RETRY_AFTER:
       queue_rows=tty(['raw build.queue.status {}','raw build.queue.list {}'])
       if queue_rows:
        if queue_rows[0].get("status")=="ok":
         qpayload=queue_rows[0].get("payload",{}); last_state_payload["build.queue.status"]=qpayload
        else: last_state_payload["build.queue.status.error"]=queue_rows[0].get("error",{})
        if len(queue_rows)>1 and queue_rows[1].get("status")=="ok": last_state_payload["build.queue.list"]=queue_rows[1].get("payload",{})
     # Prefer the newest events; a FIFO backlog can otherwise keep replaying stale events forever.
     pending_for_context=[e for e in memory.get("pendingEvents",[]) if actionable_event(e)][-4:]
     context={
      "goal":"Use event-feed events and cached state. Choose one useful action per turn; prefer high-level macros. Preview writes, budget resources including queued reservations, and verify via queue plus batched world readback. Named-plan selection is not construction. No snapshots, raw scans, workers or worker.report. The controller approaches queued builds. Chat is an instruction, not an acknowledgement.",
      "events":[compact_event(x) for x in (pending_for_context+[e for e in feed_events[-1:] if isinstance(e,dict)])],
      "_pendingEventSnapshot":pending_for_context,
      "_immediate_followup":bool(force_main),
      "resources":compact_value(last_state_payload.get("resources.core",{}),350),
      "coreLocations":[{"x":c.get("x"),"y":c.get("y"),"teamId":c.get("teamId")} for c in last_state_payload.get("resources.all",{}).get("cores",[])[:8] if isinstance(c,dict) and c.get("teamId")==next((p.get("team") for p in last_state_payload.get("player.list",{}).get("players",[]) if is_agent_player(p)),None)],
      "players":{"players":[({k:p.get(k) for k in ("id","name","team","x","y","health","dead","unitId")} | ({"tileX":int(float(p["x"])//8),"tileY":int(float(p["y"])//8)} if isinstance(p.get("x"),(int,float)) and isinstance(p.get("y"),(int,float)) else {})) for p in last_state_payload.get("player.list",{}).get("players",[])[:2]]},
      "plans":compact_value(last_state_payload.get("plan.list",{}),300),
      "namedPlanState":{"selected":last_state_payload.get("plan.list",{}).get("active"),"selectionIsNotConstruction":True},
      "building":compact_value(last_state_payload.get("build.queue.status",{}),300),
      "buildQueue":compact_value(last_state_payload.get("build.queue.list",{}),350),
      "buildCapability":{"available":bool(last_state_payload.get("build.queue.status")) and not bool(last_state_payload.get("build.queue.status.error")),"buildingSpeed":(last_state_payload.get("build.queue.status",{}) or {}).get("buildingSpeed",0),"updateBuilding":(last_state_payload.get("build.queue.status",{}) or {}).get("updateBuilding",False),"error":last_state_payload.get("build.queue.status.error",{})},
      "actionErrors":[{"op":e.get("op"),"code":(e.get("error") or {}).get("code"),"message":str((e.get("error") or {}).get("message", ""))[:140],"localReason":str(e.get("localReason") or "")[:160],"payload":e.get("payload",{})} for e in load_json(FEEDBACK_FILE,{"actionErrors":[]}).get("actionErrors",[])[-2:] if isinstance(e,dict)],
      "recentScans":compact_value(load_json(FEEDBACK_FILE,{"recentScans":[]}).get("recentScans",[])[-3:],300),
      "chat":chat_inbox[-8:],
      "servers":compact_value(server_payload,150),
      "memory":{"summary":str(memory.get("summary",""))[:220],"openTasks":memory.get("openTasks",[])[:2],"nextStep":str(memory.get("nextStep",""))[:90],"lastReason":str(memory.get("lastReason",""))[:100],"blockedGoal":compact_value(memory.get("blockedGoal",{}),120),"blockedPlan":compact_value(memory.get("blockedPlan",{}),120),"failedStrategy":compact_value(memory.get("failedStrategy",{}),120),"lastActions":memory.get("lastActions",[])[:1],"lastActionResults":memory.get("lastActionResults",[])[-1:],"turn":memory.get("turn",0)}
     }
     chat_count=len(context["chat"])
     planner_cooldown=time.time()-float(memory.get("lastProgressFallbackAt",0) or 0)<30.0
     has_new_input=bool(context["events"]) or bool(force_main)
     last_fallback=float(memory.get("lastProgressFallbackAt",0) or 0)
     cooldown_remaining=max(0.0,30.0-(time.time()-last_fallback)) if last_fallback else 0.0
     should_infer=inference_due(initial_inference_pending,force_main,context["events"],[],cooldown_remaining)
     if inference_future is None and world_ready and should_infer:
      if cooldown_remaining>0 and not has_new_input:
       metric_add("blocked")
       log("INFERENCE_WAIT_COOLDOWN remaining_s="+str(round(cooldown_remaining,1))+" reason=no_new_events_or_chat")
      else:
       inference_future=inference_executor.submit(infer,context)
       pending_context=context; force_main=False; initial_inference_pending=False
       if chat_count:
        received=[float(m.get("_controllerReceivedMonotonic",time.monotonic())) for m in context["chat"] if isinstance(m,dict)]
        log("CHAT_HANDOFF_SUBMITTED count="+str(chat_count)+" receive_to_submit_ms="+str(round(max(0,time.monotonic()-min(received))*1000)) if received else "CHAT_HANDOFF_SUBMITTED count="+str(chat_count))
       log("SINGLE_AGENT_CYCLE_SUBMITTED events="+str(len(context["events"]))+" chat="+str(chat_count)+" players="+str(len(context["players"].get("players",[])))+" memory_turn="+str(memory.get("turn",0)))
       metric_log("inference_submitted")
     elif inference_future is None and not has_new_input and not initial_inference_pending:
      log_classified("INFERENCE_IDLE_WAIT","no actionable event/chat; event feed remains active",interval=60)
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
