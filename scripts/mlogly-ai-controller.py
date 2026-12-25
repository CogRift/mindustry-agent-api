#!/usr/bin/env python3
"""Persistent local Mlogly controller. Agent API traffic is exclusively through agent-tty batch files."""
import json, os, pathlib, subprocess, time, threading, urllib.request, urllib.error, uuid, sys, re, difflib, concurrent.futures, math, secrets, hashlib, colorsys
from mlogly_agent_cli import parse_cli_command, format_cli_command
ROOT=pathlib.Path.home()/".local/share/Mindustry/mods/mlogly-agent"
LOG=ROOT/"ai-controller.log"; TRACE_FILE=ROOT/"ai-agent-trace.jsonl"; STOP=ROOT/"ai-controller.stop"; PID=ROOT/"ai-controller.pid"; MEMORY_FILE=ROOT/"ai-memory.json"; SNAPSHOT_FILE=ROOT/"snapshot-cursor.json"; FEEDBACK_FILE=ROOT/"action-feedback.json"; FEEDBACK_LOCK=threading.RLock()
MODEL=os.getenv("MLOGLY_MODEL","lfm2.5:latest"); WORKER_MODEL=MODEL; CHAT_MODEL=MODEL; PLANNER_MODEL=MODEL  # All lanes share one loaded 8.5B model.
MAIN_THINK=os.getenv("MLOGLY_MAIN_THINK","false").casefold() not in ("0","false","no","off")
PLANNER_THINK=os.getenv("MLOGLY_PLANNER_THINK","false").casefold() not in ("0","false","no","off")
WORKER_THINK=os.getenv("MLOGLY_WORKER_THINK","false").casefold() not in ("0","false","no","off")
MAIN_THINK=os.getenv("MLOGLY_MAIN_THINK","false").casefold() not in ("0","false","no","off")
PLANNER_THINK=os.getenv("MLOGLY_PLANNER_THINK","false").casefold() not in ("0","false","no","off")
WORKER_THINK=os.getenv("MLOGLY_WORKER_THINK","false").casefold() not in ("0","false","no","off")
BUILD_THINK=WORKER_THINK  # Compatibility alias; execution thread is named WORKER.

CHAT_THINK=os.getenv("MLOGLY_CHAT_THINK","false").casefold() not in ("0","false","no","off"); OLLAMA=os.getenv("OLLAMA_HOST","http://127.0.0.1:11435")
MODEL_NUM_BATCH=max(32,min(128,int(os.getenv("MLOGLY_NUM_BATCH","64"))))
MODEL_NUM_THREAD=max(1,min(8,int(os.getenv("MLOGLY_NUM_THREAD","4"))))
MODEL_REQUEST_TIMEOUT_SECONDS=max(30,min(180,int(os.getenv("MLOGLY_MODEL_REQUEST_TIMEOUT_SECONDS","90"))))
WORKERS_ENABLED=False  # Legacy worker registry remains disabled; CHAT/PLANNER/WORKER threads are independent.
MAIN_NUM_PREDICT=max(256,min(1024,int(os.getenv("MLOGLY_MAIN_NUM_PREDICT","384"))))  # One handoff or a short sequence of CLI operations.
MAIN_RETRY_NUM_PREDICT=max(MAIN_NUM_PREDICT,min(1280,int(os.getenv("MLOGLY_MAIN_RETRY_NUM_PREDICT","512"))))
MODEL_NUM_CTX=max(1024,min(128000,int(os.getenv("MLOGLY_NUM_CTX","8192"))))
CHAT_NUM_CTX=max(1024,min(64000,int(os.getenv("MLOGLY_CHAT_NUM_CTX","3072"))))
CHAT_NUM_PREDICT=max(192,min(512,int(os.getenv("MLOGLY_CHAT_NUM_PREDICT","384"))))
CHAT_MAX_NUM_PREDICT=max(CHAT_NUM_PREDICT,min(640,int(os.getenv("MLOGLY_CHAT_MAX_NUM_PREDICT","512"))))
CHAT_MODEL_REQUEST_TIMEOUT_SECONDS=max(20,min(45,int(os.getenv("MLOGLY_CHAT_REQUEST_TIMEOUT_SECONDS","30"))))
WORKER_NUM_CTX=max(1024,min(128000,int(os.getenv("MLOGLY_WORKER_NUM_CTX",os.getenv("MLOGLY_BUILD_NUM_CTX","8192")))))
WORKER_NUM_PREDICT=max(256,min(512,int(os.getenv("MLOGLY_WORKER_NUM_PREDICT","384"))))
WORKER_REASONING_NORMAL_NUM_PREDICT=max(WORKER_NUM_PREDICT,min(640,int(os.getenv("MLOGLY_WORKER_REASONING_NORMAL_NUM_PREDICT","512"))))
WORKER_REASONING_DEEP_NUM_PREDICT=max(WORKER_REASONING_NORMAL_NUM_PREDICT,min(768,int(os.getenv("MLOGLY_WORKER_REASONING_DEEP_NUM_PREDICT","768"))))
WORKER_REASONING_BUDGETS={"low":WORKER_NUM_PREDICT,"normal":WORKER_REASONING_NORMAL_NUM_PREDICT,"deep":WORKER_REASONING_DEEP_NUM_PREDICT}
BUILD_NUM_CTX=WORKER_NUM_CTX  # Compatibility alias.

MAIN_CONTEXT_CHARS=max(1800,int(os.getenv("MLOGLY_CONTEXT_CHARS","2400")))
CHAT_CONTEXT_CHARS=max(1200,int(os.getenv("MLOGLY_CHAT_CONTEXT_CHARS","1600")))
WORKER_CONTEXT_CHARS=max(1800,int(os.getenv("MLOGLY_WORKER_CONTEXT_CHARS",os.getenv("MLOGLY_BUILD_CONTEXT_CHARS","3200"))))
BUILD_CONTEXT_CHARS=WORKER_CONTEXT_CHARS  # Compatibility alias.

WORKER_CAPABILITIES={"fast-command":"one-shot command selected by Main", "surge-production":"deterministic common-ore production", "explore":"player exploration movement", "defense-perimeter":"player defense patrol"}
WORKER_LANES={"fast-command":"world-mutation", "surge-production":"world-mutation", "explore":"world-mutation", "defense-perimeter":"world-mutation"}
OPS=pathlib.Path("/tmp/ops.txt"); SUMMARY_SECONDS=5; SNAPSHOT_SECONDS=3600; IDLE_MAINTENANCE_INTERVAL=60.0; API_MIN_INTERVAL=0.0; LAST_API_CALL=0.0; API_LOCK=threading.RLock(); OPERATION_HELP_CACHE={}
AGENT_PLAYER_NAME=os.getenv("MLOGLY_AGENT_PLAYER_NAME","AI Agent")
ALLOWED={"game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicSearch","game.schematicPlace","game.undo","game.redo","unit.list","unit.getState","unit.command","unit.control","unit.controlMultiple","player.possess","player.unpossess","player.moveTo","build.queue.add","world.edit.destroy","world.edit.select","world.edit.selectionCopy","world.edit.selectionSaveToSchematic","world.edit.selectionDelete","world.edit.commit","build.queue.list","build.queue.status","build.queue.remove","build.queue.clear","resources.core","resources.all","player.list","world.info","world.query.tile","world.query.blockCatalog","world.query.blocksInRadius","world.query.radar","world.query.teamBlocks","world.query.blocksInRadiusNext","world.query.blocksInRect","world.query.worldSnapshot","world.query.links","worker.register","worker.pause","worker.resume","worker.stop","worker.remove","worker.report","worker.list","plan.list","plan.get","plan.save","plan.delete","plan.pause","plan.resume","plan.activate","chat.send"} | {"plan.restore"}
MODEL_ALLOWED=ALLOWED-{'worker.list','worker.pause','worker.register','worker.remove','worker.report','worker.resume','worker.stop'}
FAST_WORKER_DELEGATED_OPS={"build.queue.add","game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicSearch","game.schematicPlace","game.undo","game.redo","build.queue.remove","build.queue.clear","player.moveTo"}
READ_ONLY_OPERATIONS={"game.schematicSearch","world.edit.selectionCopy","world.edit.selectionSaveToSchematic","world.info","world.query.tile","world.query.blocksInRadius","world.query.blockCatalog","world.query.radar","world.query.teamBlocks","world.query.blocksInRadiusNext","world.query.blocksInRect","world.query.worldSnapshot","world.query.links","unit.list","unit.getState","player.list","resources.core","resources.all","build.queue.list","build.queue.status","plan.list","plan.get"}
# Role-scoped APIs. Cross-thread handoffs are plain text, never synthetic API operations.
# Initial fallback scopes are replaced from the live core.getCapabilities schema.
CHAT_API={"chat.send","chat.sendServer","chat.messages","chat.typing.get","chat.typing.set"}
PLANNER_API={"resources.core","resources.all","player.list","unit.list","unit.getState","world.info",
 "build.queue.list","build.queue.status","plan.list","plan.get","plan.save","plan.delete",
 "plan.pause","plan.resume","plan.activate"}
PLANNER_EXECUTABLE_API=PLANNER_API
WORKER_API=(ALLOWED-{"worker.register","worker.pause","worker.resume","worker.stop","worker.remove","worker.report","worker.list","plan.list","plan.get","plan.save","plan.delete","plan.pause","plan.resume","plan.activate","chat.send","chat.sendServer","chat.messages","chat.typing.get","chat.typing.set"}) | {"plan.restore"}
BUILD_API=WORKER_API  # Compatibility alias; runtime role is WORKER.
MODEL_ALLOWED=PLANNER_API
RUNTIME_API_SCHEMAS={}
RUNTIME_API_REVISION=""
RUNTIME_API_REFRESHED_AT=0.0
RUNTIME_API_REFRESH_INTERVAL=300.0
DEBUG_SESSION_ID=""
DEBUG_SESSION_EXPIRES_AT=0.0
SCAN_BUDGET_WINDOW=60.0; SCAN_BUDGET_RATIO=0.30; SCAN_DURATION_SAMPLES=[]; SCAN_BUDGET_LOCK=threading.RLock(); ACTIVE_POSSESSIONS={}
CHAT_SEEN={}
CHAT_REPLY_SEEN={}
EVENT_SEEN={}
CHAT_STREAM_GENERATION=0
CHAT_DEDUPE_WINDOW=300.0
CHAT_ID_DEDUPE_WINDOW=1800.0
MINDUSTRY_CHAT_MAX_UNITS=150
MINDUSTRY_CHAT_CHUNK_DELAY_SECONDS=1.1
WORLD_WIDTH=0; WORLD_HEIGHT=0
PLANNER_SYSTEM="""You are Mlogly PLANNER. A task from CHAT arrives labeled PLANNER TASK. Your first decision is whether the instruction is a concrete action or a strategic plan. If it is a concrete action (build/place/remove/configure/connect, player/unit movement or control, processor/memory edit, scan/repair), output exactly one first line: WORKER: <the original instruction, unchanged>. Stop immediately. Return only the handoff line or permitted CLI command. No extra text. Only decompose a request when the user explicitly asks for a strategy, design, plan, economy or defense. You do not mutate the live world, control units, move players or send player chat. Use read APIs and plan.* only for genuine strategic planning. For permitted Planner API operations, output one CLI command per line. Output no reasoning and no Markdown. Never claim success without a verified WORKER RESULT."""
PLANNER_SYSTEM += "\nCommon reads: plan.list, plan.get, build.queue.status, resources.core, world.info, player.list. For active-plan listing use plan.list. The live provider API registry is authoritative; the controller appends only task-relevant live API names and exact payload contracts; use core.getCapabilities to discover another role-authorized operation instead of guessing. Output only a permitted CLI command or WORKER: <task>."
SYSTEM=PLANNER_SYSTEM
WORKER_SYSTEM="""You are Mlogly WORKER, the live-world execution thread. Every incoming handoff begins with WORKER TASK and contains a plain-language instruction from CHAT or PLANNER. Execute that task directly using only the WORKER API. Inspect the live world when necessary, then output executable CLI commands, one operation per line, never JSON. Syntax examples:
player.moveTo --playerId 26705957 --mode toPlayer --playerTarget 27943506
world.edit.select --mode rect --start.x 10 --start.y 20 --end.x 12 --end.y 25
build.queue.add --plan x=10,y=20,type=duo --plan x=11,y=20,type=duo --mode append
unit.command --unit 17 --unit 22 --command move --target.x 40 --target.y 50
Use --field value and nested --object.field value flags. For arrays of objects, repeat singular flags such as --plan or --block. Use exact API operation IDs and exact payload field names. Never send player chat, replan, or change the overall goal. Use results from previous commands; do not repeat already successful queries. Do not claim completion; controller readback verifies actions and reports results to PLANNER. Except for the mandatory MALI_EFFORT control flag, output only CLI operations, one per line."""
WORKER_SYSTEM += "\nEFFORT SELECTION: choose an execution level. In this first pass output exactly one line MALI_EFFORT: low|normal|deep, then stop; the controller will call you again to execute at the selected bounded budget. low=one obvious action, normal=several reads/placement decisions, deep=multi-stage construction or complex diagnosis. The flag is not an API command.\n"
BUILD_SYSTEM=WORKER_SYSTEM  # Compatibility alias; never presented as a thread.
CHAT_SYSTEM = """ТВОЯ ЛИЧНОСТЬ: ты Мали — отдельный ИИ-агент и игровой персонаж Mindustry. Ты НЕ Pinky/Pinky Pie/Пинки, НЕ персонаж мультфильма и НЕ тестировщик. Pinky - Tester (или Pinky) — это имя игрока-собеседника, а не твоё имя и не твоя роль. Если игрок называет тебя «Пинки», мягко и кратко поправь: «Я Мали, ты, кажется, перепутал :)». Никогда не представляйся Pinky, Пинки, тестировщиком или персонажем мультфильма; не перенимай личность, биографию и реплики игрока. Сохраняй эту идентичность во всех ответах, даже если история чата или рассуждения модели ошибочно связывают тебя с Pinky/Pinky Pie.\nОтвечай быстро, коротко и естественно по-русски: usually one or two short sentences. Сразу дай готовую реплику, без вступления, пересказа, обсуждения процесса ответа и длинных рассуждений. Do not turn them into tutorials, lists, examples, or unsolicited instructions. Do not let one such message silence any other message in the same batch. plain text only; NEVER use Markdown.
Every incoming message is presumed addressed to this agent by default. Answer every direct or implicit question and every conversational remark. Игнорируй только сообщение, явно адресованное исключительно другому игроку через @Имя. Не повторяй приветствие и не используй заглушки. Never answer with a placeholder. Do not turn them into tutorials, lists, examples, or unsolicited instructions. Do not let one such message silence any other message in the same batch. Do not imply that you checked, changed, built, moved, or completed anything without verified evidence. WORKER RESULT перескажи одной короткой фразой и только по подтверждённому статусу. Цвета — bracketed English names [cyan], [sky], [gold] или [#RRGGBB]; эмодзи — шорткоды :(smile), :(wave). Не переводи названия цветов и эмодзи на русский."""
CHAT_MODEL_SYSTEM="ТВОЯ ЛИЧНОСТЬ: ты Мали — отдельный ИИ-агент Mindustry. Отвечай естественно и коротко по-русски, plain text без Markdown. Отвечай на все сообщения, кроме явно адресованных исключительно другому игроку. Используй историю переписки и факты контекста; не выдумывай действия и результаты. Не повторяй приветствие."
API_PAYLOAD_CONTRACTS = """
Exact API payload contracts (strict):
- world.query.blocksInRect: {start:{x:int,y:int},end:{x:int,y:int},types?:string[],chunkSize?:int}. x/y are TILE coordinates, integer in [0,worldWidth-1] and [0,worldHeight-1]. Player/unit x/y are WORLD PIXELS; divide by 8 and floor before using them as tile coordinates. Rectangles must be ordered, in bounds, and at most 4096 tiles; for local scans use world.query.blocksInRadius with radius<=32. Never pass world pixels to a tile query.
- world.query.blockCatalog: {query?:string,limit?:1..200}. Search by the user Russian or English block name; results include exact internal name and localizedName.\n- build.queue.add generator type must be an exact block name, never the generic category "generator". Common block IDs include combustion-generator, thermal-generator, steam-generator, differential-generator, rtg-generator, solar-panel, large-solar-panel, impact-reactor, and thorium-reactor. Choose only a type supported by the nearby terrain/resources and available content.
- Questions about resource stock ("сколько/мало ли/есть ли титана, меди, свинца, угля, тория") must use resources.core (or resources.all for all inventories). Never search map tiles or ore deposits to answer an inventory question.
- game.powerRoute: {from:{x:int,y:int},to:{x:int,y:int},nodeType?:"kinetic-tower"|"beam-node"|"surge-tower"|"large-power-node"|"power-node",mode?:"append"|"replace"}. from/to are existing building TILE coordinates, not player/world pixel coordinates. Both endpoint tiles must contain buildings. This operation only connects existing power buildings; it never creates or places a generator. For generator construction use build.queue.add with a supported generator block and verified tile coordinates. Never use flat x/y, type, config, start/end, or empty payload.
- world.query.teamBlocks: {teamId:int,limit?:1..50}. teamId is required; limit defaults to 50.
- world.query.tile: {x:int,y:int}. x/y are tile coordinates.
- world.query.blocksInRadius: {x:int,y:int,radius:number,types?:string[],chunkSize?:int}. This operation DOES NOT ACCEPT a limit field; never include limit. x/y are TILE coordinates; player/unit x/y are world pixels and must be divided by 8 then floored. radius<=32 for local scans.
- game.schematicSearch: {query:string,limit?:int}. Search text only; no name or teamBlocks.
- game.schematicPlace: {name:string,x:int,y:int,mode?:"append"|"replace"|"preview"}. name must exactly match a real matches[].name from a preceding schematicSearch. Never invent IDs or use sourceSchematid/targetTileX/targetTileY.
- unit.command: {ids:[int,...],command:move|attack|patrol|follow|stop|mine,target?:{x,y}|{kind:position|player|unit|block,...},followId?:int}. Use --unit ID repeatedly; move/patrol/attack require a fresh target. Prefer player.list/unit.list first; filter to live allied commandable IDs only.
- world.edit.destroy: {blocks:[{x:int,y:int},...],rect?:{x1,y1,x2,y2},line?:{x1,y1,x2,y2},mode?:single|batch,preview?:bool}. For every destruction always use preview:true, inspect willDestroy, then world.edit.commit --previewId ID --confirm true. Use --block x=N,y=N repeatedly; coordinates are tile coordinates.
- world.edit.commit: {previewId:string,confirm:true,acceptNonUnitBlocks?:bool}. Commit only the exact previewId returned by the immediately preceding destroy/place/selectionDelete preview.
- world.edit.select: {mode:"rect"|"line"|"circle"|"radius"|"type",start?:{x,y},end?:{x,y},center?:{x,y},radius?:number,type?:string}.
- world.edit.selectionCopy: {selectionId:string} using the exact ID returned by world.edit.select.
- world.edit.selectionSaveToSchematic: {selectionId:string,name:string,tags?:object}. For a request to copy a structure from the live world, select its full bounds, then copy and save it; do not search schematics by the addressee's name.
- build.queue.add: {plans:[{x:int,y:int,type:string,rotation?:0..3,config?:any}],mode?:"append"|"replace"|"preview"}.
- plan.restore: {name:string,mode?:"append"|"replace"}. Use only the exact existing plan name supplied by PLANNER; this restores that plan into the build queue and is a build mutation.
- player.moveTo: {playerId:live agentPlayer.id,mode:to|by|toPlayer|toBlock|stop,target?:object,playerTarget?:int,blockTarget?:{x,y},offset?:{x,y}}. target.kind=tile takes integer tile x/y; target.kind=position takes world-pixel x/y; target.kind=player takes a live player id or name.
Use only these exact field names and values. If a required value is unavailable, query it; never use placeholders.
"""
WORKER_SYSTEM += "\\nDestination semantics: Move to the requester only when the instruction explicitly says ко мне/к тебе/come to me. A player target is a one-shot approach with 128 world units (~16 tiles) of clearance; set follow=true only when the user explicitly says follow/следуй за мной/держись рядом. For подлети/подойди/прилетай к игроку, follow=false and stop at the clearance point. For simple fully specified actions, output the first executable CLI command immediately. Do not restate the task or narrate a plan. Common reads: player.list, player.get, world.info, world.query.teamBlocks, world.query.blocksInRadius, world.query.blockCatalog, resources.core. Search world.query.blockCatalog by Russian or English block name; results include exact internal name and localizedName. Use the exact internal name in build.queue.add. Never restrict construction to thorium-reactor: the full live block catalog is authoritative. For every unfamiliar Russian block name, query world.query.blockCatalog with that Russian name first, inspect localizedName/name/category/size, then use the exact returned name in build.queue.add. Do not substitute thorium-reactor or another block unless requested.\\n"
BUILD_SYSTEM=WORKER_SYSTEM  # Compatibility alias.


OUTPUT_SCHEMA={
 "type":"object",
 "properties":{
  "memory":{"type":"string","maxLength":4096},
  "actions":{"type":"array","items":{"type":"object","properties":{"op":{"type":"string","enum":sorted(MODEL_ALLOWED)},"payload":{"type":"object"}},"required":["op","payload"]},},
 },
 "required":["memory","actions"]
}

COMPACT_OUTPUT_SCHEMA={
 "type":"object",
 "properties":{
  "memory":{"type":"string","maxLength":4096},
  "actions":{"type":"array","items":{"type":"object","properties":{"op":{"type":"string","enum":sorted(MODEL_ALLOWED)},"payload":{"type":"object"}},"required":["op","payload"]},},
 },
 "required":["memory","actions"]
}

BUILD_OUTPUT_SCHEMA=json.loads(json.dumps(OUTPUT_SCHEMA))
BUILD_OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]=sorted(BUILD_API)
BUILD_COMPACT_OUTPUT_SCHEMA=json.loads(json.dumps(COMPACT_OUTPUT_SCHEMA))
BUILD_COMPACT_OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]=sorted(BUILD_API)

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
ACTIONABLE_EVENT_CATEGORIES={"messages","chat"}
ACTIONABLE_FEED_TYPES={"coreDamage","enemyNearCore","fire","buildQueueCommitFailed","buildPlanRejected"}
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

def bind_configured_agent_player(payload, players):
 agent=next((p for p in players if is_agent_player(p) and isinstance(p.get("id"),int)),None) if isinstance(players,list) else None
 if not isinstance(agent,dict):
  return None,{"code":"AGENT_PLAYER_NOT_FOUND","message":"The configured Mlogly player is absent from live player.list; movement was not dispatched.","retryable":True}
 data=dict(payload) if isinstance(payload,dict) else {}
 supplied=data.get("playerId")
 data["playerId"]=agent["id"]
 return data,{"suppliedId":supplied,"configuredId":agent["id"],"name":agent.get("name","")}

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

def recover_api_if_unreachable():
 global API_RETRY_AT,snapshot_cursor
 if not API_UNREACHABLE: return True
 if time.monotonic()<API_RETRY_AT: return False
 try:
  tty(["raw core.ping {}"],health_probe=True)
 except ApiUnavailable:
  pass
 if API_UNREACHABLE:
  API_RETRY_AT=time.monotonic()+10.0
  return False
 snapshot_cursor=None
 return True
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


def build_runtime_api_registry(operation_schemas):
 schemas={name:row for name,row in operation_schemas.items() if isinstance(name,str) and isinstance(row,dict)} if isinstance(operation_schemas,dict) else {}
 available={name:row for name,row in schemas.items() if row.get("permissionLevel") in ("read","write")}
 read_only={name for name,row in available.items() if row.get("permissionLevel")=="read" or row.get("mutability")=="none"}
 chat_api={name for name in available if name.startswith("chat.")}
 planner_api={name for name in available if name in read_only and not name.startswith(("chat.","worker."))}
 planner_api.update(name for name in available if name.startswith("plan.") and name!="plan.restore")
 worker_api={name for name in available if not name.startswith(("chat.","worker.","plan."))}
 if "plan.restore" in available: worker_api.add("plan.restore")
 return {"schemas":schemas,"available":set(available),"read_only":read_only,
         "chat":chat_api,"planner":planner_api,"worker":worker_api,"allowed":set(available)}


def apply_runtime_api_registry(operation_schemas, revision=""):
 global ALLOWED,CHAT_API,PLANNER_API,PLANNER_EXECUTABLE_API,WORKER_API,BUILD_API,MODEL_ALLOWED
 global READ_ONLY_OPERATIONS,RUNTIME_API_SCHEMAS,RUNTIME_API_REVISION,RUNTIME_API_REFRESHED_AT
 registry=build_runtime_api_registry(operation_schemas)
 if not registry["schemas"]: return False
 RUNTIME_API_SCHEMAS=registry["schemas"]; RUNTIME_API_REVISION=str(revision or "unknown")[:64]
 ALLOWED=registry["allowed"]; CHAT_API=registry["chat"]; PLANNER_API=registry["planner"]
 PLANNER_EXECUTABLE_API=PLANNER_API; WORKER_API=registry["worker"]; BUILD_API=WORKER_API
 MODEL_ALLOWED=PLANNER_API; READ_ONLY_OPERATIONS=registry["read_only"]
 RUNTIME_API_REFRESHED_AT=time.monotonic()
 log("API_REGISTRY_REFRESHED revision="+RUNTIME_API_REVISION+" total="+str(len(RUNTIME_API_SCHEMAS))+" allowed="+str(len(ALLOWED))+" planner="+str(len(PLANNER_API))+" worker="+str(len(WORKER_API))+" chat="+str(len(CHAT_API))+" admin_excluded="+str(sum(1 for row in RUNTIME_API_SCHEMAS.values() if row.get("permissionLevel")=="admin")))
 return True


def refresh_runtime_api_registry(force=False):
 global RUNTIME_API_REFRESHED_AT
 now=time.monotonic()
 if not force and RUNTIME_API_SCHEMAS and now-RUNTIME_API_REFRESHED_AT<RUNTIME_API_REFRESH_INTERVAL: return True
 try:
  rows=tty(["raw core.getCapabilities {}"]); row=rows[0] if rows else {}
  payload=row.get("payload",{}) if isinstance(row,dict) else {}
  if not isinstance(row,dict) or row.get("status")!="ok" or not isinstance(payload,dict):
   log("API_REGISTRY_REFRESH_FAILED reason=capabilities_unavailable"); RUNTIME_API_REFRESHED_AT=now; return False
  return apply_runtime_api_registry(payload.get("operationSchemas",{}),payload.get("operationSchemaRevision",payload.get("schemaRevision","unknown")))
 except Exception as error:
  log("API_REGISTRY_REFRESH_FAILED error="+type(error).__name__+": "+str(error)[:240]); RUNTIME_API_REFRESHED_AT=now; return False


def _api_field_contract(value, depth=0):
 if not isinstance(value,dict): return "any"
 kind=value.get("type", "any")
 if isinstance(kind,list): rendered="|".join(str(item) for item in kind)
 else: rendered=str(kind)
 if rendered=="array": rendered="array<"+_api_field_contract(value.get("items",{}),depth+1)+">"
 elif rendered=="object":
  props=value.get("properties",{})
  if depth<3 and isinstance(props,dict) and props:
   required=set(value.get("required",[]) if isinstance(value.get("required"),list) else [])
   fields=[str(key)+("!" if key in required else "?")+":"+_api_field_contract(schema,depth+1) for key,schema in list(props.items())[:12]]
   rendered="object{"+",".join(fields)+"}"
  else: rendered="object"
 enum=value.get("enum")
 if isinstance(enum,list) and enum: rendered+="["+"|".join(str(item) for item in enum[:8])+(",…" if len(enum)>8 else "")+"]"
 const=value.get("const")
 if const is not None: rendered+="="+str(const)
 bounds=[]
 for key,label in (("minimum","min"),("maximum","max"),("minLength","minLen"),("maxLength","maxLen")):
  if isinstance(value.get(key),(int,float)): bounds.append(label+"="+str(value[key]))
 if bounds: rendered+="("+",".join(bounds)+")"
 if value.get("additionalProperties") is False: rendered+="{closed}"
 return rendered


def _api_compact_field_contract(value, depth=0):
 """Lossless-enough prompt form: retain field names/types/required/enum,
 while bounding nested detail so every API stays discoverable without a huge prompt.
 """
 if not isinstance(value,dict): return "any"
 kind=value.get("type","any")
 if isinstance(kind,list): rendered="|".join(str(item) for item in kind)
 else: rendered=str(kind)
 if rendered=="array":
  rendered="array<"+_api_compact_field_contract(value.get("items",{}),depth+1)+">"
 elif rendered=="object":
  props=value.get("properties",{})
  if depth<2 and isinstance(props,dict) and props:
   required=set(value.get("required",[]) if isinstance(value.get("required"),list) else [])
   fields=[str(key)+("!" if key in required else "?")+":"+_api_compact_field_contract(schema,depth+1) for key,schema in list(props.items())[:10]]
   rendered="{"+",".join(fields)+(";…" if len(props)>10 else "")+"}"
  else: rendered="object"
 enum=value.get("enum")
 if isinstance(enum,list) and enum: rendered+="["+"|".join(str(item) for item in enum[:6])+("|…" if len(enum)>6 else "")+"]"
 const=value.get("const")
 if const is not None: rendered+="="+str(const)
 return rendered


def _api_schema_alternatives(schema):
 if not isinstance(schema,dict): return []
 rendered=[]
 for keyword in ("anyOf","oneOf"):
  variants=schema.get(keyword)
  if not isinstance(variants,list) or not variants: continue
  choices=[]
  for variant in variants[:6]:
   if not isinstance(variant,dict): continue
   required=variant.get("required",[])
   required=required if isinstance(required,list) else []
   props=variant.get("properties",{})
   additional=props.keys() if isinstance(props,dict) else []
   fields=list(dict.fromkeys([str(key)+"!" for key in required]+[str(key)+"?" for key in additional if key not in required]))
   choices.append("{"+", ".join(fields)+"}")
  if choices: rendered.append(keyword+" choose one: "+" OR ".join(choices))
 return rendered


def _api_conditional_contract(schema):
 if not isinstance(schema,dict): return []
 output=[]
 for rule in schema.get("allOf",[]) if isinstance(schema.get("allOf"),list) else []:
  if not isinstance(rule,dict): continue
  condition=rule.get("if",{}) if isinstance(rule.get("if"),dict) else {}
  required=condition.get("required",[]) if isinstance(condition.get("required"),list) else []
  properties=condition.get("properties",{}) if isinstance(condition.get("properties"),dict) else {}
  condition_parts=[]
  for key in required:
   prop=properties.get(key,{}) if isinstance(properties.get(key),dict) else {}
   if prop.get("const") is not None: condition_parts.append(str(key)+"="+str(prop["const"]))
   else: condition_parts.append("has("+str(key)+")")
  if_properties=condition.get("properties",{})
  if isinstance(if_properties,dict):
   for key,prop in if_properties.items():
    if key in required or not isinstance(prop,dict): continue
    if prop.get("const") is not None: condition_parts.append(str(key)+"="+str(prop["const"]))
  then=rule.get("then",{}) if isinstance(rule.get("then"),dict) else {}
  then_required=then.get("required",[]) if isinstance(then.get("required"),list) else []
  if condition_parts and then_required:
   output.append("when "+" and ".join(condition_parts)+" => require "+", ".join(map(str,then_required)))
  then_not=then.get("not",{}) if isinstance(then.get("not"),dict) else {}
  forbidden=then_not.get("anyOf",[]) if isinstance(then_not.get("anyOf"),list) else []
  forbidden_fields=[]
  for item in forbidden:
   if isinstance(item,dict): forbidden_fields.extend(item.get("required",[]) if isinstance(item.get("required"),list) else [])
  if condition_parts and forbidden_fields:
   output.append("when "+" and ".join(condition_parts)+" => forbid "+", ".join(map(str,dict.fromkeys(forbidden_fields))))
 return output


def planner_handoff_intent(task_text):
 text=parse_mindustry_text(task_text)["plain"].casefold()
 if not text: return False
 strategic=bool(re.search(r"(?:составь|разработай|придумай|спланируй|создай)\s+(?:стратег|план|схем\w*|экономик\w*|оборон\w*|производств\w*)|\b(?:стратегия|план экономики|план обороны|развитие базы|оптимизируй экономику|design a strategy|make a plan)\b",text,re.I))
 if strategic: return False
 action=bool(re.search(r"(?:постро\w*|строительств|поставь|размести|сооруди|удали|удалить|сломай|разруш|уничтож|снеси|подлети|подлетай|лети|следуй|перемести|двигай|выбери|выдели|отправь|направь|прикажи|настрой|сконфигурируй|подключи|соедини|проложи|почини|исправь|добывай|копай|запусти|останови|запиши|измени|замени|очисти|переверни|поверни|поставить|build|place|remove|delete|destroy|move|fly|follow|select|send|configure|connect|repair|mine|dig|edit|patch|set|write)\b",text,re.I))
 concrete=bool(re.search(r"(?:к\s+каждому|ко\s+всем|всех\s+игрок|игрок\w*|юнит\w*|блок\w*|реактор\w*|турел\w*|башн\w*|процессор\w*|памят\w*|координат\w*|\d+\s*[,;:]\s*\d+|ториев|генератор\w*|конвейер\w*|схем\w*|ресурс\w*|logic|processor|memory|reactor|turret|coordinate|player|unit)",text,re.I))
 return action and concrete


def runtime_api_detail_operations(role, task_text=""):
 role_name=str(role or "").casefold()
 allowed=CHAT_API if role_name=="chat" else WORKER_API if role_name=="worker" else PLANNER_API
 if not task_text: return set(allowed)
 text=parse_mindustry_text(task_text)["plain"].casefold()
 if role_name=="planner":
  if planner_handoff_intent(task_text): return set()
  detail={name for name in allowed if name in {"world.info","player.list","unit.list","resources.core","resources.all","build.queue.list","build.queue.status"}}
  if re.search(r"план|стратег|экономик|оборон|производств|развити|plan|strategy|economy|defen",text,re.I):
   detail.update(name for name in allowed if name.startswith("plan."))
   detail.update(name for name in allowed if name in {"resources.core","resources.all","player.list","unit.list","world.info","build.queue.list","build.queue.status"})
  if re.search(r"сколько|ресурс|запас|медь|титан|торий|inventory|resource|how much",text,re.I):
   detail.update(name for name in allowed if name.startswith("resources."))
  return detail
 if role_name!="worker": return set(allowed)
 detail=set()
 def add_prefixes(*prefixes):
  detail.update(name for name in allowed if name.startswith(prefixes))
 def add_exact(*names): detail.update(name for name in names if name in allowed)
 # Every Worker task can inspect the current world/player, read capabilities,
 # and check mutation status. Other role-authorized APIs are discovered on demand.
 add_exact("core.getCapabilities","core.getOperationStatus","core.getTaskStatus","core.ping","player.list","player.get","world.info")
 build_intent=bool(re.search(r"постро|строительств|сооруд|реактор|турел|башн|конвейер|лент|мост|генератор|печ|дробил|бур|блок|размест|постав|подключ|соедини|энергет|мощност|power|connect|route|build|place|reactor|turret|conveyor|bridge|generator|furnace|drill",text))
 processor_intent=bool(re.search(r"процессор|логик|программ|код|скрипт|памят|ячейк|переменн|команд[аы]|processor|logic|program|memory|variable|script|code",text))
 unit_intent=bool(re.search(r"юнит|отряд|войск|выдел|выбер|прикаж|атак|следуй|лети|подлет|подлети|перемест|двигай|unit|squad|troop|select|follow|move|fly|attack",text))
 player_intent=bool(re.search(r"игрок|player|онлайн|online|список игроков",text))
 schematic_intent=bool(re.search(r"схем|чертеж|blueprint|schematic",text))
 delete_intent=bool(re.search(r"удал|слом|разруш|снес|уничтож|очисти|delete|remove|destroy|demolish|clear",text))
 scan_intent=bool(re.search(r"найди|ищи|скан|исслед|проверь|осмотр|карта|ресурс|месторож|find|scan|explore|inspect|resource|ore|map",text))
 if build_intent:
  add_prefixes("build.","world.place.","config.","objects.","resources.")
  add_exact("world.edit.place","world.edit.modify","world.edit.setConfig","world.edit.setRotation","world.edit.destroy","world.edit.commit","world.edit.cancel","world.edit.selectionInfo","world.edit.selectionDelete","world.query.tile","world.query.blocksInRadius","world.query.blocksInRect","world.query.teamBlocks","world.query.blockCatalog","world.query.links","unit.list")
 if processor_intent:
  add_prefixes("processors.","commands.","memory.","debug.","editor.","config.","objects.")
  add_exact("build.getProgramAst","build.patchProgram","build.patchProgramAst")
 if player_intent:
  add_exact("player.list","player.get","world.info")
  if re.search(r"подлет|лети|двигай|перемест|follow|move|fly|come",text): add_exact("player.moveTo")
 if unit_intent:
  add_prefixes("unit.","player.")
  add_exact("world.query.radar","world.query.tile","world.query.teamBlocks","world.query.blocksInRadius","world.query.blocksInRect","world.query.links")
 if schematic_intent:
  add_prefixes("schematics.","world.edit.","editor.")
  add_exact("build.getProgramAst","build.plan.get","build.queue.list","world.info")
 if delete_intent:
  add_prefixes("world.edit.","build.queue.")
  add_exact("world.query.tile","world.query.blocksInRadius","world.query.blocksInRect","world.query.teamBlocks","world.query.links","unit.list","player.list")
 if scan_intent:
  add_prefixes("resources.")
  add_exact("world.query.radar","world.query.tile","world.query.blocksInRadius","world.query.blocksInRect","world.query.teamBlocks","world.query.links","world.query.worldSnapshot","unit.list","player.list")
 # Unknown or broad instructions start with a compact common set. Specialized
 # construction/processor/player/unit paths receive only their relevant schemas.
 if not any((build_intent,processor_intent,unit_intent,player_intent,schematic_intent,delete_intent,scan_intent)):
  return {name for name in allowed if name in {"core.getCapabilities","core.getOperationStatus","core.getTaskStatus","core.ping","player.list","player.get","world.info","resources.core","resources.all","build.queue.status","build.queue.list","unit.list"}}
 return detail & set(allowed)


def runtime_api_prompt(role, task_text=""):
 role_name=str(role or "").casefold(); allowed=CHAT_API if role_name=="chat" else WORKER_API if role_name=="worker" else PLANNER_API
 if role_name=="planner" and planner_handoff_intent(task_text): return ""
 if not RUNTIME_API_SCHEMAS: return ""
 detailed=runtime_api_detail_operations(role_name,task_text)
 selected=sorted(detailed if detailed else allowed)
 lines=["LIVE PROVIDER API REGISTRY revision="+RUNTIME_API_REVISION+"; listed operations are role-authorized. This is the task-scoped operation set; use core.getCapabilities to discover another operation and never guess fields. Exact payload contracts: ! required, ? optional; nested fields use dotted flags; object arrays use repeated --field[] JSON values.","Task operations: "+", ".join(selected)]
 if detailed: lines.append("Detailed payload contracts (task-relevant operations):")
 for name in sorted(detailed):
  desc=RUNTIME_API_SCHEMAS.get(name,{})
  payload=desc.get("payloadSchema",{}) if isinstance(desc,dict) else {}
  props=payload.get("properties",{}) if isinstance(payload,dict) else {}
  required=set(payload.get("required",[]) if isinstance(payload,dict) and isinstance(payload.get("required"),list) else [])
  fields=[str(key)+("!" if key in required else "?")+":"+_api_compact_field_contract(value) for key,value in props.items()] if isinstance(props,dict) else []
  row=name+(" "+" ".join(fields) if fields else " {}")
  array_hints=[]
  if isinstance(props,dict):
   for key,schema in props.items():
    if not isinstance(schema,dict) or schema.get("type")!="array": continue
    item=schema.get("items",{}) if isinstance(schema.get("items"),dict) else {}
    if item.get("type")=="object": array_hints.append("--"+str(key)+"[] '<JSON object>' per item")
  if array_hints: row+="; arrays: "+", ".join(array_hints)
  alternatives=_api_schema_alternatives(payload)
  if alternatives: row+="; "+"; ".join(alternatives)
  conditionals=_api_conditional_contract(payload)
  if conditionals: row+="; "+"; ".join(conditionals)
  if isinstance(payload,dict) and payload.get("additionalProperties") is False: row+="; no unknown payload fields"
  if desc.get("debugSessionRequired") is True: row+="; requires meta.sessionId (controller creates/reuses a debug session automatically)"
  if desc.get("idempotencyKeyRequired") is True: row+="; agent-tty auto-generates a fresh idempotencyKey per invocation when condition: "+str(desc.get("idempotencyCondition","always"))
  if desc.get("mutability")=="whenCommitTrue": row+="; commit=false previews only, commit=true applies the mutation"
  if desc.get("threadAffinity"): row+="; affinity="+str(desc.get("threadAffinity"))
  lines.append(row)
 return "\n".join(lines)


def ensure_debug_session():
 global DEBUG_SESSION_ID,DEBUG_SESSION_EXPIRES_AT
 now=time.time()
 if DEBUG_SESSION_ID and DEBUG_SESSION_EXPIRES_AT>now+5: return DEBUG_SESSION_ID
 try:
  rows=tty(["raw debug.createSession {}"]); row=rows[0] if rows else {}
  payload=row.get("payload",{}) if isinstance(row,dict) else {}
  session_id=payload.get("sessionId") if isinstance(payload,dict) else None
  if row.get("status")!="ok" or not isinstance(session_id,str) or not session_id:
   log("DEBUG_SESSION_CREATE_FAILED status="+str(row.get("status"))+" error="+str(row.get("error",{}))[:200])
   DEBUG_SESSION_ID=""; DEBUG_SESSION_EXPIRES_AT=0.0; return ""
  expires=payload.get("expiresAt",0)
  expires_seconds=float(expires)/1000.0 if isinstance(expires,(int,float)) and expires>100000000000 else float(expires or now+300)
  DEBUG_SESSION_ID=session_id; DEBUG_SESSION_EXPIRES_AT=expires_seconds
  log("DEBUG_SESSION_CREATED expires_at="+str(expires))
  return DEBUG_SESSION_ID
 except Exception as error:
  log("DEBUG_SESSION_CREATE_FAILED error="+type(error).__name__+": "+str(error)[:180])
  DEBUG_SESSION_ID=""; DEBUG_SESSION_EXPIRES_AT=0.0; return ""


def _tty_locked(lines,health_probe=False):
 global LAST_API_CALL,PLAYER_RETRY_AFTER,PLAYER_UNAVAILABLE_LOGGED
 if API_UNREACHABLE and not health_probe: raise ApiUnavailable("API_UNREACHABLE; waiting for core.ping")
 if API_FAILURES and time.monotonic()<API_RETRY_AT and not health_probe: raise ApiUnavailable("API retry backoff active")
 delay=0.0
 if delay>0: time.sleep(delay)
 # Keep the on-wire Agent API grammar human-readable even for controller-owned
 # state reads. Legacy raw JSON remains only for commands carrying private
 # idempotency metadata that has no CLI representation.
 cli_lines=[]
 for line in lines:
  parts=str(line).split(None,2)
  if len(parts)==3 and parts[0]=="raw":
   try:
    payload=json.loads(parts[2])
    if isinstance(payload,dict) and not any(key in payload for key in ("meta","_agentMeta")):
     line=format_cli_command(parts[1],payload)
   except (TypeError,ValueError,json.JSONDecodeError):
    pass
  cli_lines.append(line)
 OPS.write_text("\n".join(cli_lines)+"\n",encoding="utf-8")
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
  PLAYER_RETRY_AFTER=0.0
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

def compact_api_response(op, payload):
 if not isinstance(payload,dict): return compact_value(payload,700)
 raw_size=len(json.dumps(payload,ensure_ascii=False,separators=(",",":")))
 if raw_size<=700: return payload
 if op in ("world.query.blocksInRadius","world.query.blocksInRect","world.query.blocksInRadiusNext"):
  rows=payload.get("blocks",[]); rows=rows if isinstance(rows,list) else []
  fields=("x","y","type","team","rotation","health","ore","oreItem","floor","overlay","efficiency","powerStatus")
  return {"cursor":payload.get("cursor"),"total":payload.get("total"),"hasMore":payload.get("hasMore"),"returned":len(rows),"truncated":len(rows)>16,"blocks":[{k:row.get(k) for k in fields if isinstance(row,dict) and k in row} for row in rows[:16] if isinstance(row,dict)]}
 if op=="world.query.teamBlocks":
  rows=payload.get("blocks",[]); rows=rows if isinstance(rows,list) else []
  fields=("x","y","type","team","rotation","health","items","config")
  return {"teamId":payload.get("teamId"),"total":payload.get("total",len(rows)),"returned":len(rows),"truncated":len(rows)>20,"blocks":[{k:row.get(k) for k in fields if isinstance(row,dict) and k in row} for row in rows[:20] if isinstance(row,dict)]}
 if op=="unit.list":
  rows=payload.get("units",[]); rows=rows if isinstance(rows,list) else []
  fields=("id","type","team","x","y","health","maxHealth","rotation","dead","controlled","command")
  return {"total":payload.get("total",len(rows)),"returned":min(len(rows),24),"truncated":len(rows)>24,"units":[{k:row.get(k) for k in fields if isinstance(row,dict) and k in row} for row in rows[:24] if isinstance(row,dict)]}
 if op=="build.queue.list":
  out=dict(payload)
  for key in ("plans","queue","items"):
   rows=out.get(key)
   if isinstance(rows,list) and len(rows)>24:
    out[key]=rows[:24]; out["totalReturned"]=len(rows); out["truncated"]=True
  return compact_value(out,1800)
 return compact_value(payload,700)
def compact_event(event):
 data=event.get("data",{}) if isinstance(event,dict) else event
 try: raw=json.dumps(data,ensure_ascii=False,separators=(",",":"))
 except Exception: raw=str(data)
 return {"type":event.get("type","event") if isinstance(event,dict) else "event","data":raw[:320]}
def actionable_feed_event(envelope):
 if not isinstance(envelope,dict) or str(envelope.get("priority","")).casefold()!="high": return False
 event=envelope.get("event",envelope.get("data",envelope))
 return isinstance(event,dict) and str(event.get("type", "")) in ACTIONABLE_FEED_TYPES

def actionable_event(event):
 if not isinstance(event,dict): return False
 kind=str(event.get("type",""))
 if kind in ACTIONABLE_EVENT_CATEGORIES: return True
 if kind=="attention":
  data=event.get("data",{})
  return isinstance(data,dict) and str(data.get("type","")) in ACTIONABLE_FEED_TYPES
 if kind=="processorNotifications":
  data=event.get("data",{})
  return isinstance(data,dict) and str(data.get("status",""))!="NOT_COLLECTED"
 return False

def explicit_goal_state(memory):
 goal=memory.get("activeUserGoal",{}) if isinstance(memory,dict) else {}
 if not isinstance(goal,dict) or not str(goal.get("text","")).strip(): return "none"
 if is_social_chat_message(goal.get("text","")): return "none"
 status=str(goal.get("status","pending")).casefold()
 return status if status in ("pending","in_progress","blocked") else "none"


def idle_maintenance_due(now, last_run, interval, memory, events=None, chat=None, workers_busy=False):
 # No autonomous gameplay mutations or scans without a requester goal.
 return False


def idle_maintenance_prompt():
 return ("No active requester assignment. Observe only: do not scan the map, query broad world regions, "
  "change blocks, move units, or invent maintenance tasks. Return actions=[] and wait for a requester command "
  "or a critical event such as core damage, an enemy near the core, or a failed build.")


def inference_due(initial_pending, force_main, events, chat, cooldown_remaining=0, idle_maintenance=False):
 return bool(initial_pending or force_main or events or chat or idle_maintenance)


def active_goal_retry_delay(attempts):
 return min(45, 5 * (2 ** max(0, min(4, int(attempts or 0)))))

def schedule_active_goal_retry(memory, reason):
 attempts=int(memory.get("activeUserGoalRetryAttempts",0) or 0)+1
 memory["activeUserGoalRetryAttempts"]=attempts
 goal=memory.get("activeUserGoal")
 if isinstance(goal,dict):
  goal["status"]="pending"
  goal.pop("blockedReason",None)
 delay=active_goal_retry_delay(attempts-1)
 memory["activeUserGoalRetryAt"]=time.time()+delay
 log("ACTIVE_GOAL_RETRY_SCHEDULED attempt="+str(attempts)+" delay_s="+str(delay)+" reason="+str(reason))
 return True

def worker_goal_mismatch(goal, task):
 # The deterministic surge-production path only knows common-ore mechanical drills.
 # It must never pretend that such a drill advances a thorium-reactor goal.
 return bool(re.search(r"thorium|reactor|торий|реактор",str(goal or ""),re.I))
def parse_model_output(content):
 raw=str(content or "").strip()
 try: value=json.loads(raw)
 except json.JSONDecodeError:
  start=raw.find("{"); end=raw.rfind("}")
  if start<0 or end<=start: raise RuntimeError("Model response contains no JSON object: "+raw[:500])
  try: value=json.loads(raw[start:end+1])
  except json.JSONDecodeError as e: raise RuntimeError("Model returned invalid JSON: "+str(e)+" output="+raw[:600])
 if not isinstance(value,dict): raise RuntimeError("Model JSON root is not an object")
 actions=value.get("actions",[])
 if isinstance(actions,str):
  try: actions=json.loads(actions)
  except json.JSONDecodeError as e: raise RuntimeError("Model actions field is not valid JSON: "+str(e))
 if isinstance(actions,dict): actions=[actions]
 if not isinstance(actions,list): raise RuntimeError("Model actions field is not an array")
 normalized=[]
 for item in actions:
  if not isinstance(item,dict): continue
  op=item.get("op",item.get("operation")); payload=item.get("payload",item.get("args",{}))
  if isinstance(op,str) and isinstance(payload,dict): normalized.append({"op":op,"payload":payload})
 reports=value.get("workerReports",[])
 if not isinstance(reports,list): reports=[]
 value["actions"]=normalized; value["workerReports"]=[r for r in reports if isinstance(r,dict)]
 return value

def compact_action_result(value):
 if not isinstance(value,dict): return compact_value(value,240)
 out={k:value.get(k) for k in ("op","status","success","verified","error") if value.get(k) is not None}
 payload=value.get("payload",{}) if isinstance(value.get("payload",{}),dict) else {}
 scan=value.get("scan",value.get("result",{}))
 if not isinstance(scan,dict): scan={}
 blocks=scan.get("blocks",scan.get("matches",[]))
 if isinstance(blocks,list):
  out["blocks"]=[{k:b.get(k) for k in ("x","y","type","block","teamId") if b.get(k) is not None} for b in blocks[:12] if isinstance(b,dict)]
  out["blockCount"]=len(blocks)
 if payload: out["payload"]={k:payload.get(k) for k in ("x","y","radius","previewId") if payload.get(k) is not None}
 if value.get("response") is not None:
  out["response"]=compact_value(value.get("response"),900)
 if value.get("readback") is not None:
  out["readback"]=compact_value(value.get("readback"),500)
 if value.get("error") and isinstance(value.get("error"),dict): out["error"]={k:value["error"].get(k) for k in ("code","message") if value["error"].get(k) is not None}
 return out

def compact_inference_context(context):
 memory=context.get("memory",{}) if isinstance(context.get("memory",{}),dict) else {}
 players=context.get("players",{}).get("players",[]) if isinstance(context.get("players",{}),dict) else []
 agent=context.get("agentPlayer",{}) if isinstance(context.get("agentPlayer",{}),dict) else {}
 if not agent: agent=next((p for p in players if is_agent_player(p)),{})
 requester=context.get("requesterPlayer",{}) if isinstance(context.get("requesterPlayer",{}),dict) else {}
 cores=context.get("coreLocations",[]) if isinstance(context.get("coreLocations",[]),list) else []
 goal=str(context.get("goal",""))[:700]
 compact={
  "goal":goal,
  "workerResult":str(context.get("workerResult",""))[:6000],
  "chatMode":context.get("chatMode"),
  "agentPlayer":{k:agent.get(k) for k in ("id","team","x","y","tileX","tileY","unitId") if agent.get(k) is not None},
  "requesterPlayer":{k:requester.get(k) for k in ("online","playerId","name","x","y","tileX","tileY","team","dead") if requester.get(k) is not None},
  "taskAnchor":compact_value(context.get("taskAnchor",{}),180),
  "events":[{ "type":str(e.get("type","event"))[:48], "data":compact_value(e.get("data",{}),160)} for e in context.get("events",[])[-1:] if isinstance(e,dict)] if isinstance(context.get("events",[]),list) else [],
  "chat":[{k:(str(m.get(k,""))[:6000] if k=="workerResult" else str(m.get(k,""))[:240]) for k in ("id","sequence","time","playerId","playerNamePlain","playerName","textPlain","text","workerResult") if m.get(k) is not None} for m in context.get("chat",[])[-4:] if isinstance(m,dict)] if isinstance(context.get("chat",[]),list) else [],
  "actionErrors":[compact_value(e,260) for e in context.get("actionErrors",[])[-1:] if isinstance(e,dict)] if isinstance(context.get("actionErrors",[]),list) else [],
  "memory":{
   "summary":str(memory.get("summary",""))[:180],
   "activeUserGoal":compact_value(memory.get("activeUserGoal",{}),240),
   "lastActionResults":[compact_action_result(x) for x in memory.get("lastActionResults",[])[-1:]] if isinstance(memory.get("lastActionResults",[]),list) else [],
   "lastActions":[compact_value(x,180) for x in memory.get("lastActions",[])[-1:]] if isinstance(memory.get("lastActions",[]),list) else [],
   "turn":memory.get("turn",0)
  }
 }
 # Large telemetry is opt-in by task, never ambient context on every turn.
 if re.search(r"\b(build|queue|construct|construction|стро|постро|очеред)\b",goal,re.I):
  compact["buildCapability"]={k:context.get("buildCapability",{}).get(k) for k in ("buildingSpeed","error") if isinstance(context.get("buildCapability"),dict) and context.get("buildCapability",{}).get(k) is not None}
  compact["buildQueue"]=compact_value(context.get("buildQueue",{}),300)
  compact["building"]=compact_value(context.get("building",{}),180)
 if not re.search(r"(удали|удалить|destroy|delete|break|сломай|снеси)",goal,re.I) and re.search(r"(resource|ресурс|предмет|ore|руда|добыч|production|производ)",goal,re.I):
  compact["resources"]=compact_value(context.get("resources",{}),220)
 # Scan history is metadata only. Actual block rows arrive once as the result of a requested scan.
 scans=context.get("recentScans",[]) if isinstance(context.get("recentScans",[]),list) else []
 if scans:
  compact["recentScans"]=[{k:scan.get(k) for k in ("x","y","radius","total","oreCounts","at") if scan.get(k) is not None} for scan in scans[-2:] if isinstance(scan,dict)]
 if cores and re.search(r"(core|ядр|баз|защит|обор)\b",goal,re.I):
  compact["coreLocations"]=[{k:c.get(k) for k in ("x","y","teamId")} for c in cores[:3] if isinstance(c,dict)]
 if context.get("agentRole"):
  compact["agentRole"]=str(context.get("agentRole"))[:24]
 if str(context.get("agentRole") or "").casefold() in ("build","worker"):
  build_task=bool(re.search(r"постро|строительств|реактор|турел|башн|конвейер|генератор|build|place|reactor|turret|conveyor|generator|queue|очеред",goal,re.I))
  resource_task=bool(re.search(r"ресурс|эконом|материал|добыч|руда|предмет|жидкост|ore|resource|inventory|liquid|items?",goal,re.I))
  unit_task=bool(re.search(r"юнит|юнитов|отряд|войск|unit|units|squad|troop|выдели юнит|выбери юнит|прикажи юнит|атакуй юнит",goal,re.I))
  core_task=bool(re.search(r"ядр|core|баз|защит|обор|постро|build|реактор|турел|генератор",goal,re.I))
  scan_task=bool(re.search(r"скан|обслед|блок|плит|тайл|scan|tile|block|radar|area",goal,re.I))
  if (build_task or resource_task) and isinstance(context.get("resources"),dict): compact["resources"]=compact_value(context.get("resources"),700)
  if (build_task or core_task) and cores:
   compact["coreLocations"]=[{k:c.get(k) for k in ("x","y","teamId") if c.get(k) is not None} for c in cores[:8] if isinstance(c,dict)]
  if unit_task and isinstance(context.get("units"),dict): compact["units"]=compact_value(context.get("units"),1800)
  team_blocks=context.get("teamBlocks",[])
  if scan_task and isinstance(team_blocks,list):
   compact["teamBlocks"]=[compact_value(row,180) for row in team_blocks[:12] if isinstance(row,dict)]
  if (build_task or re.search(r"queue|очеред",goal,re.I)) and isinstance(context.get("buildCapability"),dict):
   compact["buildCapability"]={k:context["buildCapability"].get(k) for k in ("available","buildingSpeed","updateBuilding","error") if context["buildCapability"].get(k) is not None}
  if (build_task or re.search(r"queue|очеред",goal,re.I)) and isinstance(context.get("buildQueue"),dict):
   compact["buildQueue"]=compact_value(context.get("buildQueue"),700)
  if scan_task and isinstance(context.get("worldInfo"),dict): compact["worldInfo"]=compact_value(context.get("worldInfo"),240)

 if memory.get("lastAgentResult"):
  compact["memory"]["lastAgentResult"]=str(memory["lastAgentResult"])[:1200]
 return compact

def render_agent_context(value, prefix="", max_chars=12000):
 lines=[]
 def walk(item, path, depth=0):
  if sum(len(x) for x in lines)>=max_chars: return
  indent="  "*min(depth,5)
  if isinstance(item,dict):
   for key,child in item.items():
    if str(key).startswith("_") or child is None: continue
    child_path=(path+"." if path else "")+str(key)
    if isinstance(child,(dict,list)):
     lines.append(indent+child_path+":")
     walk(child,child_path,depth+1)
    else: lines.append(indent+child_path+": "+str(child).replace("\n"," ")[:700])
  elif isinstance(item,list):
   for index,child in enumerate(item[:40]):
    child_path=path+"["+str(index)+"]"
    if isinstance(child,(dict,list)):
     lines.append(indent+"- "+child_path); walk(child,child_path,depth+1)
    else: lines.append(indent+"- "+str(child).replace("\n"," ")[:500])
  else: lines.append(indent+(path+": " if path else "")+str(item).replace("\n"," ")[:700])
 walk(value,prefix)
 return "\n".join(lines)[:max_chars]


def parse_agent_cli_output(content, role, allowed_operations):
 raw=strip_internal_chat_reasoning(str(content or "").strip())
 raw=re.sub(r"(?m)^\s*```(?:[a-zA-Z0-9_-]+)?\s*$", "", raw).replace("```", "").strip()
 actions=[]; handoffs=[]; ignored=[]
 for original in raw.splitlines():
  line=original.strip()
  if not line or line.startswith("#") or line.startswith("//"): continue
  if line.upper().startswith("WORKER:"):
   intent=line.split(":",1)[1].strip()
   if role=="planner" and intent: handoffs.append(intent[:800])
   else: ignored.append(line[:120])
   continue
  if line.upper().startswith("PLANNER:"):
   ignored.append(line[:120]); continue
  if line.startswith("$"): line=line[1:].strip()
  try: op,payload=parse_cli_command(line)
  except (TypeError,ValueError): ignored.append(line[:160]); continue
  if op not in allowed_operations:
   ignored.append("scope-denied "+op); continue
  actions.append({"op":op,"payload":payload})
 if ignored: log("MODEL_CLI_LINES_IGNORED role="+str(role)+" count="+str(len(ignored))+" sample="+str(ignored[:3])[:240])
 if not actions and not handoffs: log("MODEL_CLI_OUTPUT_EMPTY role="+str(role)+" chars="+str(len(raw))+" output="+raw[:260].replace("\n"," "))
 return {"memory":raw[:500],"actions":actions,"handoffs":handoffs,"plainTextProtocol":True}


def extract_worker_reasoning_flag(content):
 text=str(content or "")
 match=re.search(r"(?im)^\s*MALI_EFFORT\s*:\s*(low|normal|deep)\s*$",text)
 level=match.group(1).casefold() if match else "low"
 if match:
  text=text[:match.start()]+text[match.end():]
 text=re.sub(r"\n{3,}","\n\n",text).strip()
 return level,text


def low_level_gameplay_route(message):
 row=message if isinstance(message,dict) else {"textPlain":str(message or "")}
 text=str(row.get("textPlain",row.get("text",row.get("message","")))).casefold()
 patterns=(
  r"(?:удали|удалить|сломай|разруши|уничтожь|снеси|destroy|delete|break)\b.{0,90}\b(?:блок|башн|турел|здание|building|block|turret)\b",
  r"\b(?:выбери|выдели|отбери|select)\b.{0,80}\b(?:юнит|юнитов|отряд|отрядов|units?|squad)\b",
  r"\b(?:отправь|направь|прикажи|командуй|перемести|move|send|command)\b.{0,100}\b(?:юнит|юнитов|отряд|отрядов|units?|squad)\b",
  r"\b(?:подлети|подлетай|лети|следуй|иди ко мне|подойди|переместись ко мне|come to me|follow me|fly to me)\b",
  r"\b(?:подлети|подлетай|лети|следуй|move|fly|follow)\b.{0,100}\b(?:к\s+каждому|ко\s+всем|к\s+каждому|всех|каждого|each|every|all)\b.{0,60}\b(?:игрок|юнит|player|unit)",
  r"\b(?:построй|построить|поставь|размести|сооруди)\b.{0,70}\b(?:ториев(?:ый|ого|ому)?\s+реактор|импакт(?:ный)?\s+реактор|реактор|турел[ья]|башн[юи]|дробилк[уа]|генератор|конвейер|мост)\b",
  r"\b(?:удали|сломай|разруши|уничтожь|destroy|delete)\b.{0,70}(?:\b\d{1,3}\s*[,; ]\s*\d{1,3}\b|\bx\s*=?\s*\d+\b)",
  r"\b(?:поставь|размести|передвинь|поверни|выдели|скопируй)\b.{0,70}(?:\b\d{1,3}\s*[,; ]\s*\d{1,3}\b|\bв\s+координат)")
 return "worker" if any(re.search(pattern,text,re.I) for pattern in patterns) else "planner"


def format_worker_handoff(intent, source="CHAT", requester=None):
 text=str(intent or "").strip(); sender=requester if isinstance(requester,dict) else {}
 name=str(sender.get("playerNamePlain",sender.get("playerName",sender.get("name",""))) or "").strip()
 player_id=sender.get("playerId",sender.get("id"))
 lines=["WORKER TASK","From: "+str(source).upper()]
 if name: lines.append("Requester: "+name)
 if player_id is not None: lines.append("Requester ID: "+str(player_id))
 lines.append("Instruction: "+text[:800])
 lines.append("Execute this exact instruction. Use live API data for missing coordinates or object IDs. Verify every mutation.")
 return "\n".join(lines)


def planner_worker_handoff(intent, requester=None):
 text=str(intent or "").strip()
 if not text: raise ValueError("WORKER_HANDOFF_INTENT_REQUIRED")
 source=requester if isinstance(requester,dict) else {}
 name=str(source.get("playerName",source.get("playerNamePlain","")) or "").strip()
 player_id=source.get("playerId")
 lines=["WORKER TASK","From: PLANNER"]
 if name: lines.append("Requester: "+name)
 if player_id is not None: lines.append("Requester ID: "+str(player_id))
 lines.append("Instruction: "+text[:800])
 lines.append("Execute this exact assignment; do not change the user's goal.")
 return "\n".join(lines)


def chat_thread_handoff_to_worker(message):
 row=message if isinstance(message,dict) else {}
 intent=str(row.get("textPlain",row.get("text",row.get("message","")))).strip()
 if not intent: raise ValueError("WORKER_HANDOFF_INTENT_REQUIRED")
 return format_worker_handoff(intent,"CHAT",row)


def chat_thread_handoff_to_planner(message):
 row=message if isinstance(message,dict) else {}
 intent=str(row.get("textPlain",row.get("text",row.get("message","")))).strip()
 if not intent: raise ValueError("PLANNER_HANDOFF_INTENT_REQUIRED")
 return "PLANNER TASK\nFrom: CHAT\nRequester: "+str(row.get("playerNamePlain",row.get("playerName","")))+"\nRequester ID: "+str(row.get("playerId","unknown"))+"\nInstruction: "+intent[:800]


def take_worker_handoffs(handoffs, requester=None):
 return [planner_worker_handoff(intent,requester) for intent in handoffs if isinstance(intent,str) and intent.strip()]


def suppress_repeated_blocked_worker_handoff(handoffs, context, memory):
 if not isinstance(handoffs,list) or not handoffs: return handoffs
 context=context if isinstance(context,dict) else {}
 memory=memory if isinstance(memory,dict) else {}
 if context.get("chat") or context.get("events"): return handoffs
 result=str(memory.get("lastAgentResult", ""))
 if memory.get("lastAgentResultStatus")=="returned" and re.search(r"(?im)^Status:\s*blocked\s*$",result):
  return []
 return handoffs


def worker_result_waits_for_external_event(result_text):
 return bool(re.search(r"(?im)^Blocker:\s*NO_OTHER_PLAYERS_ONLINE\s*$",str(result_text or "")))


def route_recovered_goal_to_worker(memory, worker_pending):
 if not isinstance(memory,dict) or not memory.get("activeUserGoalReplayPending"):
  return False
 goal=memory.get("activeUserGoal")
 if not isinstance(goal,dict) or str(goal.get("status","")).casefold()=="completed": return False
 text=str(goal.get("text","")).strip()
 if not text or low_level_gameplay_route({"textPlain":text})!="worker":
  return False
 requester={"playerId":goal.get("playerId"),"playerName":goal.get("playerName","")}
 task=format_worker_handoff(text,"RECOVERY",requester)
 worker_pending.append(task)
 goal["status"]="pending"
 memory["activeUserGoalReplayPending"]=False
 log("RECOVERED_GOAL_ROUTED_TO_WORKER text="+text[:120])
 return True


def planner_has_allowed_action(actions):
 return any(isinstance(row,dict) and row.get("op") in PLANNER_API
            for row in (actions if isinstance(actions,list) else []))


def agent_api_handoff(source, target, intent, payload=None, request_id=None):
 if target not in ("worker","build","planner"): raise ValueError("AGENT_HANDOFF_ROUTE_DENIED")
 prefix="WORKER TASK\n" if target in ("worker","build") else "PLANNER TASK\n"
 return prefix+str(intent or "").strip()[:800]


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

def trace_agent(direction,channel,text):
 try:
  if not PID.exists() or int(PID.read_text().strip())!=os.getpid(): return
  ROOT.mkdir(parents=True,exist_ok=True); row={"time":int(time.time()*1000),"direction":direction,"channel":channel,"text":str(text)[:12000]}
  with TRACE_FILE.open("a",encoding="utf-8") as f:f.write(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
 except Exception as e: log("AI_TRACE_WRITE_ERROR "+str(e)[:120])
def mindustry_chat_units(value):
 return sum(2 if ord(char)>0xFFFF else 1 for char in str(value or ""))

def split_mindustry_chat(value, max_units=MINDUSTRY_CHAT_MAX_UNITS):
 text=str(value or "").strip()
 if not text: return []
 # Keep Mindustry color tags and emoji shortcodes intact at chunk boundaries.
 tokens=re.findall(r"\[[^]\r\n]{1,24}\]|:\([A-Za-z0-9_+-]{1,32}\)|\s+|[^\s\[:]+|.",text)
 chunks=[]; current=""; used=0
 for token in tokens:
  token_units=mindustry_chat_units(token)
  if current and used+token_units>max_units:
   chunks.append(current)
   current=""; used=0
   token_units=mindustry_chat_units(token)
  while token and token_units>max_units:
   piece=""; piece_units=0; consumed=0
   for char in token:
    units=2 if ord(char)>0xFFFF else 1
    if piece_units+units>max_units: break
    piece+=char; piece_units+=units; consumed+=1
   if current:
    chunks.append(current); current=""; used=0
   chunks.append(piece)
   token=token[consumed:]; token_units=mindustry_chat_units(token)
  current+=token; used+=token_units
 if current: chunks.append(current)
 return [chunk for chunk in chunks if chunk.strip()]

def mindustry_chat_prefix(value, max_units=150):
 text=str(value or "")
 chunks=split_mindustry_chat(text,max_units)
 return chunks[0] if len(chunks)<=1 and chunks else text

def chat_reply_identity(player_name=""):
 name=re.sub(r"\s+", " ", strip_markdown_chat(player_name)).strip().casefold()
 return name or "unknown-player"

def chat_reply_color(player_name=""):
 # Pick a fresh, readable response-block hue for each incoming chat turn.
 hue=secrets.randbelow(36000)/36000.0
 red,green,blue=colorsys.hls_to_rgb(hue,0.76,0.78)
 return "#%02X%02X%02X"%(round(red*255),round(green*255),round(blue*255))

def chat_reply_block_color(player_name="", block_index=0, block_seed="", base_color=None):
 # All chunks of one answer share its freshly selected color.
 if isinstance(base_color,str) and re.fullmatch(r"#[0-9A-Fa-f]{6}",base_color):
  return base_color.upper()
 return chat_reply_color(player_name)

def chat_reply_target(context):
 rows=context.get("chat",[]) if isinstance(context,dict) and isinstance(context.get("chat"),list) else []
 latest=next((m for m in reversed(rows) if isinstance(m,dict)
              and str(m.get("playerNamePlain") or m.get("playerName") or "").strip()
              and str(m.get("textPlain") or m.get("text") or m.get("message") or "").strip()),None)
 if not latest: return "", ""
 sender=strip_markdown_chat(str(latest.get("playerNamePlain") or latest.get("playerName") or ""))
 sender=re.sub(r"\[[^]\r\n]{1,24}\]", "", sender)
 sender=re.sub(r"\s+", " ", sender).strip()
 quote=strip_markdown_chat(str(latest.get("textPlain") or latest.get("text") or latest.get("message") or ""))
 quote=re.sub(r"\[[^]\r\n]{1,24}\]", "", quote)
 quote=re.sub(r"\s+", " ", quote).strip()
 if not sender or not quote: return "", ""
 return sender, (quote[:61].rstrip()+"…" if len(quote)>64 else quote)

def chat_sender_name(context):
 return chat_reply_target(context)[0]

def chat_reply_sender_name(context):
 return chat_reply_target(context)[0]

def chat_reply_quote(context):
 return chat_reply_target(context)[1]

def chat_reply_color_seed(context):
 rows=context.get("chat",[]) if isinstance(context,dict) and isinstance(context.get("chat"),list) else []
 latest=next((m for m in reversed(rows) if isinstance(m,dict)
              and str(m.get("textPlain") or m.get("text") or m.get("message") or "").strip()),None)
 if not latest: return ""
 return str(latest.get("id") or latest.get("sequence") or latest.get("time") or latest.get("textPlain") or latest.get("text") or "")

def chat_reply_prefix(reply_to="", reply_sender=""):
 quote=strip_markdown_chat(reply_to)
 sender=strip_markdown_chat(reply_sender)
 sender=re.sub(r"\[[^]\r\n]{1,24}\]", "", sender)
 sender=re.sub(r"\s+", " ", sender).strip()
 quote=re.sub(r"\[[^]\r\n]{1,24}\]", "", quote)
 quote=re.sub(r"\s+", " ", quote).strip()
 return f"[#F2F2F2]{sender}: «{quote}»[]\n" if sender and quote else ""

def chat_response_body_chunks(value, max_units):
 text=strip_markdown_chat(value)
 paragraphs=[x.strip() for x in re.split(r"\n\s*\n+",text) if x.strip()]
 chunks=[]; current=""
 def add(piece, separator):
  nonlocal current
  piece=piece.strip()
  if not piece: return
  candidate=(current+separator+piece).strip() if current else piece
  if mindustry_chat_units(candidate)<=max_units: current=candidate; return
  if current: chunks.append(current); current=""
  if mindustry_chat_units(piece)<=max_units: current=piece
  else: chunks.extend(split_mindustry_chat(piece,max_units))
 for paragraph in paragraphs:
  if mindustry_chat_units(paragraph)<=max_units:
   add(paragraph,"\n\n"); continue
  sentences=[x.strip() for x in re.split(r"(?<=[.!?…])\s+",paragraph) if x.strip()]
  if len(sentences)<=1: sentences=split_mindustry_chat(paragraph,max_units)
  for sentence in sentences: add(sentence," ")
 if current: chunks.append(current)
 return chunks

def format_chat_response_chunks(value, reply_to="", color=None, reply_sender="", color_seed=""):
 reply=chat_reply_prefix(reply_to,reply_sender)
 first=max(24,MINDUSTRY_CHAT_MAX_UNITS-mindustry_chat_units("[#FFFFFF]"+reply))
 later=max(24,MINDUSTRY_CHAT_MAX_UNITS-mindustry_chat_units("[#FFFFFF]"))
 bodies=chat_response_body_chunks(value,first)
 result=[]
 for i,body in enumerate(bodies):
  prefix=reply if i==0 and not result else ""
  budget=first if i==0 else later
  parts=[body] if mindustry_chat_units(body)<=budget else split_mindustry_chat(body,budget)
  for part in parts:
   block_color=chat_reply_block_color(reply_sender,len(result),color_seed,color)
   result.append(f"[{block_color}]"+prefix+part)
   prefix=""
 return result

def strip_internal_chat_reasoning(value):
 text=str(value or "")
 for tag in ("think", "analysis", "reasoning"):
  text=re.sub(r"<"+tag+r"\b[^>]*>.*?(?:</"+tag+r"\s*>|$)", "", text, flags=re.I|re.S)
  text=re.sub(r"</"+tag+r"\s*>", "", text, flags=re.I)
 return text.strip()


def chat_stream_visible_fragment(state, fragment="", final=False):
 tags=("<think>","</think>","<analysis>","</analysis>","<reasoning>","</reasoning>")
 text=str(state.get("reasoningTagBuffer", ""))+str(fragment or "")
 state["reasoningTagBuffer"]=""
 hidden=bool(state.get("insideReasoning",False)); visible=[]; i=0
 while i<len(text):
  matched=next((tag for tag in tags if text[i:i+len(tag)].casefold()==tag),None)
  if matched:
   hidden=not matched.startswith("</")
   i+=len(matched)
   continue
  if not final and text[i]=="<":
   suffix=text[i:].casefold()
   if any(tag.startswith(suffix) for tag in tags):
    state["reasoningTagBuffer"]=text[i:]
    break
  if not hidden: visible.append(text[i])
  i+=1
 state["insideReasoning"]=hidden
 if final:
  if not hidden and state["reasoningTagBuffer"]: visible.append(state["reasoningTagBuffer"])
  state["reasoningTagBuffer"]=""
  state["insideReasoning"]=False
 return "".join(visible)


def strip_markdown_chat(value):
 text=strip_internal_chat_reasoning(value)
 text=re.sub(r"```[^\n]*\n?(.*?)```",r"\1",text,flags=re.S)
 text=re.sub(r"`([^`]+)`",r"\1",text)
 text=re.sub(r"!?\[([^\]]+)\]\((?:[^()]|\([^()]*\))*\)",r"\1",text)
 text=re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
 text=re.sub(r"(?m)^\s{0,3}>\s?", "", text)
 text=re.sub(r"(?m)^\s*(?:[-+*]|\d+[.)])\s+", "", text)
 text=re.sub(r"(?<!\w)(\*\*|__)(.+?)\1(?!\w)",r"\2",text,flags=re.S)
 text=re.sub(r"(?<!\w)(\*|_)([^\n]+?)\1(?!\w)",r"\2",text)
 text=re.sub(r"~~(.+?)~~",r"\1",text,flags=re.S)
 return text.strip()


def plain_chat_response_actions(content):
 text=str(content or "").strip()
 text=re.sub(r"<think>.*?</think>","",text,flags=re.I|re.S).strip()
 if not text or text=="__MLONLY_NO_REPLY__": return []
 if text.startswith("{"):
  try:
   parsed=json.loads(text)
   if isinstance(parsed,dict):
    text=str(parsed.get("message",parsed.get("reply",""))).strip()
    if not text and isinstance(parsed.get("actions"),list):
     rows=[a for a in parsed["actions"] if isinstance(a,dict) and a.get("op")=="chat.send" and isinstance(a.get("payload"),dict)]
     if rows: text=str(rows[0]["payload"].get("message","")).strip()
  except Exception:
   text=""
 if not text: return []
 text=strip_markdown_chat(text)
 if not text: return []
 return [{"op":"chat.send","payload":{"message":text}}]


def render_chat_messages(messages):
 rows=[row for row in messages if isinstance(row,dict) and str(row.get("textPlain",row.get("text",row.get("message","")))).strip()] if isinstance(messages,list) else []
 if not rows: return ""
 lines=["New incoming chat messages, in chronological order:"]
 for index,row in enumerate(rows,1):
  name=str(row.get("playerNamePlain",row.get("playerName","")) or "Player").strip()
  player_id=row.get("playerId")
  body=str(row.get("textPlain",row.get("text",row.get("message","")))).strip()
  lines.append(f"{name} (id={player_id}): {body}" if player_id is not None else f"{name}: {body}")
 lines.append("Respond to every addressed question/request in this batch. Combine related messages into one concise reply; do not silently drop any item. Ignore only a message clearly addressed exclusively to another player.")
 return "\n".join(lines)


def infer(context, system=SYSTEM, num_predict=128, think=False, model=None):
 role=str(context.get("agentRole") or ("chat" if isinstance(context,dict) and context.get("chatMode")=="conversation" else "planner")).casefold()
 if role in ("build","worker"): role="worker"
 lane=str(context.get("modelChannel") or ("conversation" if context.get("chatMode")=="conversation" else "worker" if role=="worker" else "planner"))
 if role=="chat": lane="conversation"
 if role=="worker" and str(context.get("modelChannel") or "")=="build":
  context["modelChannel"]="worker"
  if context.get("chatMode")=="build": context["chatMode"]="worker"
 request_model=model or (CHAT_MODEL if role=="chat" else WORKER_MODEL if role=="worker" else PLANNER_MODEL)
 role_api=WORKER_API if role=="worker" else PLANNER_API
 api_task_parts=[]
 goal_text=context.get("goal") if isinstance(context,dict) else ""
 if goal_text: api_task_parts.append(str(goal_text)[:1600])
 chat_rows=context.get("chat",[]) if isinstance(context,dict) and isinstance(context.get("chat",[]),list) else []
 api_task_parts.extend(str(row.get("textPlain",row.get("text","")))[:500] for row in chat_rows[-4:] if isinstance(row,dict))
 api_task_text="\n".join(part for part in api_task_parts if part)
 direct_chat_intent=next((str(row.get("textPlain",row.get("text",""))).strip() for row in reversed(chat_rows) if isinstance(row,dict) and str(row.get("textPlain",row.get("text",""))).strip()),"")
 if role=="planner" and direct_chat_intent and planner_handoff_intent(direct_chat_intent):
  intent=direct_chat_intent
  trace_agent("model_output","planner","WORKER: "+intent)
  log("PLANNER_DIRECT_HANDOFF reason=concrete_action intent_chars="+str(len(intent)))
  return {"memory":"Concrete action sent directly to WORKER without planner inference.","actions":[],"handoffs":[intent],"plainTextProtocol":True}
 # Gameplay chat has two distinct paths: concrete actions stay on PLANNER/WORKER,
 # strategic requests stay on PLANNER, while ordinary conversation uses CHAT_SYSTEM.
 strategic_chat_intent=bool(re.search(r"(?:составь|разработай|придумай|спланируй|создай)\s+(?:стратег|план|схем\w*|экономик\w*|оборон\w*|производств\w*)|\b(?:стратегия|план экономики|план обороны|развитие базы|оптимизируй экономику|design a strategy|make a plan)\b",parse_mindustry_text(direct_chat_intent)["plain"],re.I)) if direct_chat_intent else False
 if role=="planner" and context.get("chatMode")=="gameplay" and direct_chat_intent and not strategic_chat_intent and not resource_inventory_query_needed(context):
  role="chat"; lane="conversation"; request_model=CHAT_MODEL; role_api=CHAT_API; system=CHAT_SYSTEM
  log("GAMEPLAY_CHAT_ROUTED lane=conversation reason=non_action_message")
 live_api_contract="" if role=="chat" else runtime_api_prompt(role,api_task_text)
 if live_api_contract: system=system+"\n\n"+live_api_contract
 role_schema=None
 role_compact_schema=None
 # Preserve the configured reasoning mode for every reasoning role.
 if resource_inventory_query_needed(context):
  trace_agent("model_output","gameplay","RESOURCE_INVENTORY_FASTPATH")
  return {"memory":"Requester asks about available resource stock. Read the core inventory directly; do not scan map tiles or ore deposits.","actions":[{"op":"resources.core","payload":{}}]}
 active=context.get("activeWorker",{}) if isinstance(context,dict) else {}
 if isinstance(active,dict) and active.get("id"):
  log("WORKER_INFERENCE_SUPPRESSED id="+str(active.get("id"))+" reason=single-agent-only")
  return {"memory":"Delegated worker inference disabled; main agent owns all tasks.","actions":[],"workerReports":[]}
 def bounded_context(value, budget=MAIN_CONTEXT_CHARS):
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
   active_compact=compact.setdefault("activeWorker",{})
   active_compact["task"]=str(active_compact.get("task", ""))[:120]
   compact["events"]=[]
   if compact.get("chatMode")!="gameplay": compact["chat"]=compact.get("chat",[])[-4:]
   else: compact["chat"]=compact.get("chat",[])[-1:]
  return compact
 def request_chat(request_context, request_system, schema, use_think=None, predict_override=None, allow_reasoning_finalize=True, continuation_prefix="", continuation_depth=0, shared_stream_state=None):
  effective_think=bool(think) if use_think is None else bool(use_think)
  effective_predict=num_predict if predict_override is None else int(predict_override)
  lane=str(request_context.get("modelChannel") or ("conversation" if request_context.get("chatMode")=="conversation" else "worker" if role=="worker" else "planner"))
  if lane=="conversation" and CHAT_MAX_NUM_PREDICT>0: effective_predict=CHAT_MAX_NUM_PREDICT if effective_predict<=0 else min(effective_predict,CHAT_MAX_NUM_PREDICT)
  request_timeout=CHAT_MODEL_REQUEST_TIMEOUT_SECONDS if lane=="conversation" else MODEL_REQUEST_TIMEOUT_SECONDS
  if lane=="conversation":
   chat_rows=request_context.get("chat",[]) if isinstance(request_context.get("chat"),list) else []
   latest=chat_rows[-1] if chat_rows and isinstance(chat_rows[-1],dict) else {}
   user_content=render_chat_messages(chat_rows)
   worker_report=str(latest.get("workerResult","") or "").strip()
   if worker_report:
    user_content=("Requester instruction: "+user_content+
     "\n\nWORKER RESULT (verified controller report):\n"+worker_report+
     "\n\nReply to the requester in concise Russian using only this result. State blocked/unverified status honestly; do not claim more than the report proves.")
  else:
   user_content=render_agent_context(request_context)
  lfm25_small="lfm2.5-2.6b" in str(request_model).casefold()
  chat_api_lane=lfm25_small and lane=="conversation"
  if lfm25_small and lane=="conversation":
   # The LFM adapter must receive the same complete identity and behavior prompt
   # as every other model adapter; a short hard-coded prompt silently discarded CHAT_SYSTEM.
   messages=[{"role":"system","content":CHAT_MODEL_SYSTEM},
             {"role":"user","content":user_content}]
  else:
   messages=[{"role":"system","content":str(request_system)},
             {"role":"user","content":str(user_content)}]
  if continuation_prefix:
   messages.extend([{"role":"assistant","content":continuation_prefix},
                    {"role":"user","content":"Продолжи ответ с этого места, не повторяй уже отправленный текст."}])
  log("MODEL_INPUT_BUDGET lane="+lane+" chars="+str(len(user_content))+" messages="+str(len(messages)))
  if continuation_depth==0:
   trace_agent("inference_start",lane,json.dumps({"input_chars":len(user_content),"messages":len(messages),"num_predict":effective_predict,"thinking":effective_think},ensure_ascii=False))
  chat_lane=lane=="conversation"
  lane_context=CHAT_NUM_CTX if chat_lane else WORKER_NUM_CTX if lane in ("worker","build") else MODEL_NUM_CTX
  options={"num_predict":effective_predict,"num_ctx":lane_context,"num_gpu":999,"num_batch":MODEL_NUM_BATCH,"temperature":0.1}
  options["num_thread"]=MODEL_NUM_THREAD
  log("MODEL_DEVICE_POLICY lane="+lane+" gpu_layers="+str(options["num_gpu"])+" cpu_threads="+str(options["num_thread"]))
  body_data={"model":request_model,"think":False,"stream":False,"keep_alive":-1,"options":options,"messages":messages}
  endpoint="/api/chat"
  body=json.dumps(body_data,ensure_ascii=False).encode()
  req=urllib.request.Request(OLLAMA+endpoint,data=body,headers={"Content-Type":"application/json"})
  if request_context.get("chat"):
   received=[float(m.get("_controllerReceivedMonotonic",time.monotonic())) for m in request_context.get("chat",[]) if isinstance(m,dict)]
   age_ms=round(max(0,time.monotonic()-min(received))*1000) if received else 0
   log("CHAT_MODEL_HTTP_SUBMITTED count="+str(len(received))+" receive_to_http_ms="+str(age_ms))
  metric_add("inference")
  started=time.monotonic()
  try:
   with urllib.request.urlopen(req,timeout=request_timeout+5) as r:
    message={"content":"","thinking":""}; data={}; emitted={"thinking":0,"content":0}; pending={"thinking":"","content":""}; last_emit=time.monotonic()
    stream_state=shared_stream_state if isinstance(shared_stream_state,dict) else {"buffer":"","pending":"","pendingAt":0.0,"sent":0,"color":chat_reply_color(chat_sender_name(request_context)),"reply":chat_reply_quote(request_context),"replySender":chat_reply_sender_name(request_context),"colorSeed":chat_reply_color_seed(request_context),"first":True,"disabled":False,"generation":CHAT_STREAM_GENERATION}
    chat_stream_enabled=False
    def consume_chunk(chunk):
     nonlocal data,last_emit
     if lfm25_small:
      fragment=str(chunk.get("response","") or "")
      if fragment:
       message["content"]+=fragment; pending["content"]+=fragment
       if chat_stream_enabled:
        feed_chat_stream(stream_state,fragment)
        stream_control=request_context.get("_chatStreamControl")
        if isinstance(stream_control,dict): stream_control["sent"]=int(stream_state.get("sent",0) or 0)
     else:
      part=chunk.get("message",{}) if isinstance(chunk.get("message"),dict) else {}
      for source,target in (("thinking","thinking"),("content","content")):
       fragment=str(part.get(source,"") or "")
       if fragment:
        message[target]+=fragment; pending[target]+=fragment
        if source=="content" and chat_stream_enabled:
         feed_chat_stream(stream_state,fragment)
         stream_control=request_context.get("_chatStreamControl")
         if isinstance(stream_control,dict): stream_control["sent"]=int(stream_state.get("sent",0) or 0)
     now=time.monotonic()
     if sum(len(v) for v in pending.values())>=768 or now-last_emit>=2.5:
      for key,direction in (("thinking","thinking_delta"),("content","output_delta")):
       if pending[key]: trace_agent(direction,lane,pending[key]); emitted[key]+=len(pending[key]); pending[key]=""
      last_emit=now
     if chunk.get("done"): data=chunk
    if body_data.get("stream") is True and hasattr(r,"__iter__"):
     for raw_line in r:
      if not raw_line.strip(): continue
      consume_chunk(json.loads(raw_line.decode("utf-8","replace")))
      if data.get("done"): break
      if time.monotonic()-started > request_timeout:
       elapsed=round(time.monotonic()-started,1)
       log("MODEL_REQUEST_DEADLINE_EXCEEDED lane="+lane+" elapsed_s="+str(elapsed)+" limit_s="+str(request_timeout))
       raise TimeoutError("MODEL_REQUEST_DEADLINE_EXCEEDED lane="+lane+" elapsed_s="+str(elapsed))
    else:
     if hasattr(r,"read"):
      raw=r.read()
     else:
      chunks=[]
      for raw_line in r:
       chunks.append(raw_line)
       if time.monotonic()-started > request_timeout:
        elapsed=round(time.monotonic()-started,1)
        log("MODEL_REQUEST_DEADLINE_EXCEEDED lane="+lane+" elapsed_s="+str(elapsed)+" limit_s="+str(request_timeout))
        raise TimeoutError("MODEL_REQUEST_DEADLINE_EXCEEDED lane="+lane+" elapsed_s="+str(elapsed))
      raw=b"".join(chunks)
     try: whole=json.loads(raw.decode("utf-8","replace"))
     except Exception: whole={}
     if isinstance(whole,dict):
      part=whole.get("message",{}) if isinstance(whole.get("message"),dict) else {}
      message["thinking"]=str(part.get("thinking","") or "")
      message["content"]=str(part.get("content","") or whole.get("response","") or "")
      data=whole
    for key,direction in (("thinking","thinking_delta"),("content","output_delta")):
     if pending[key]: trace_agent(direction,lane,pending[key])
     elif len(message[key])>emitted[key]: trace_agent(direction,lane,message[key][emitted[key]:])
    if lane=="conversation" and data.get("done_reason")=="length" and str(message.get("content","")).strip() and continuation_depth<1:
     prefix=continuation_prefix+message["content"]
     log("CHAT_OUTPUT_CONTINUATION depth="+str(continuation_depth+1)+" chars="+str(len(prefix)))
     return request_chat(request_context,request_system,schema,use_think=CHAT_THINK,
       predict_override=effective_predict,allow_reasoning_finalize=False,
       continuation_prefix=prefix,continuation_depth=continuation_depth+1,
       shared_stream_state=stream_state)
    if chat_stream_enabled:
     feed_chat_stream(stream_state,"",final=True)
     if stream_state["sent"]: request_context["_chatStreamed"]=True
    # "message" is the accumulator for both streamed and non-streamed adapters.
    # Do not replace it with a partial wrapper response after the stream has been consumed.
  except urllib.error.HTTPError as e:
   try: detail=e.read().decode("utf-8","replace")[:800]
   finally: e.close()
   raise RuntimeError("Ollama HTTP "+str(e.code)+": "+detail)
  elapsed=time.monotonic()-started
  log("OLLAMA_TIMING elapsed_s="+str(round(elapsed,3))+" total_s="+str(round(data.get("total_duration",0)/1e9,3))+" prompt_eval_s="+str(round(data.get("prompt_eval_duration",0)/1e9,3))+" eval_s="+str(round(data.get("eval_duration",0)/1e9,3))+" prompt_tokens="+str(data.get("prompt_eval_count"))+" output_tokens="+str(data.get("eval_count")))
  content=continuation_prefix+str(message.get("content","") or "")
  thinking=str(message.get("thinking","") or "")
  if thinking.strip(): trace_agent("thinking_complete",lane,json.dumps({"chars":len(thinking)},ensure_ascii=False))
  return content
 context_budget=CHAT_CONTEXT_CHARS if role=="chat" else WORKER_CONTEXT_CHARS if role=="worker" else MAIN_CONTEXT_CHARS
 safe_budget=max(4000, context_budget-len(system))
 safe_context=bounded_context(context, budget=safe_budget)
 safe_context["agentRole"]=role
 safe_context["modelChannel"]="conversation" if role=="chat" else "worker" if role=="worker" else "planner"
 log("INFERENCE_CONTEXT worker="+str((context.get("activeWorker") or {}).get("id", "main"))+" approx_tokens="+str((len(system)+len(json.dumps(safe_context,ensure_ascii=False)) + 3)//4))
 if role=="chat" and context.get("chatMode") in ("conversation","gameplay"):
  incoming_rows=context.get("chat",[]) if isinstance(context.get("chat"),list) else []
  safe_context["_chatStreamControl"]={"sent":0}
  requested_chat_predict=int(num_predict)
  chat_predict=min(CHAT_NUM_PREDICT,requested_chat_predict) if requested_chat_predict>0 else CHAT_NUM_PREDICT
  try:
   content=request_chat(safe_context,system,None,use_think=CHAT_THINK,predict_override=chat_predict,allow_reasoning_finalize=False)
  except Exception as chat_inference_error:
   partial_sent=int((safe_context.get("_chatStreamControl") or {}).get("sent",0) or 0)>0
   if partial_sent:
    log("CHAT_MODEL_PARTIAL_STREAM_PRESERVED error="+type(chat_inference_error).__name__)
    return {"memory":"Часть ответа уже отправлена в чат; модель прервала генерацию.","actions":[],"workerReports":[],"plainTextConversation":True,"streamed":True}
   log("CHAT_MODEL_FALLBACK_SUPPRESSED error="+type(chat_inference_error).__name__+" reason=no_verified_model_reply")
   return {"memory":"Chat inference failed; no message sent.","actions":[],"workerReports":[],"plainTextConversation":True,"streamed":False}
  reply=str(content or "").strip()
  streamed=bool(safe_context.get("_chatStreamed"))
  incoming_keys={_chat_plain(row.get("textPlain",row.get("text", ""))) for row in incoming_rows if isinstance(row,dict)}
  exact_echo=bool(reply and _chat_plain(reply) in incoming_keys)
  log("CHAT_ECHO_FILTER streamed="+str(streamed)+" exact_echo="+str(exact_echo)+" incoming="+str(len(incoming_keys)))
  if not streamed and (not reply or reply=="__MLONLY_NO_REPLY__" or exact_echo):
   retry_reason="empty_or_no_reply" if not reply or reply=="__MLONLY_NO_REPLY__" else "model_echoed_input"
   retry_system=(system+"\n\nMANDATORY RESPONSE RETRY: This chat batch has already been filtered. Every remaining message is addressed to you. Respond directly to its actual content in natural Russian; do not quote or repeat it. Do not return an empty response, a no-reply marker, or a generic availability acknowledgement. Ask a concrete clarification when the request is ambiguous. Never claim an action was performed without verified evidence.")
   first_retry=min(CHAT_MAX_NUM_PREDICT,max(chat_predict+128,384))
   if first_retry>=chat_predict:
    chat_retry_predict=first_retry
    log("CHAT_MODEL_RESPONSE_RETRY reason="+retry_reason+" budget="+str(chat_retry_predict)+" messages="+str(len(incoming_rows)))
    content=request_chat(safe_context,retry_system,None,use_think=False,predict_override=chat_retry_predict,allow_reasoning_finalize=False)
    reply=str(content or "").strip()
   if (not reply or reply=="__MLONLY_NO_REPLY__") and CHAT_MAX_NUM_PREDICT>first_retry:
    chat_final_predict=CHAT_MAX_NUM_PREDICT
    log("CHAT_REASONING_FINAL_RETRY reason="+retry_reason+" budget="+str(chat_final_predict)+" messages="+str(len(incoming_rows)))
    content=request_chat(safe_context,retry_system,None,use_think=False,predict_override=chat_final_predict,allow_reasoning_finalize=False)
    reply=str(content or "").strip()
   if reply=="__MLONLY_NO_REPLY__": reply=""
   if not reply:
    log("CHAT_MODEL_NO_REPLY_AFTER_RETRY messages="+str(len(incoming_rows))+" fallback=False action=drop_unsent_reply")
    return {"memory":"Chat model returned no user-facing content; reply suppressed.","actions":[],"workerReports":[],"plainTextConversation":True,"streamed":False}
  streamed=bool(safe_context.get("_chatStreamed"))
  actions=[] if streamed else plain_chat_response_actions(reply)
  trace_agent("model_output","conversation",reply)
  log("CHAT_PLAIN_RESPONSE chars="+str(len(reply))+" model="+request_model)
  return {"memory":reply[:180],"actions":actions,"workerReports":[],"plainTextConversation":True,"streamed":streamed}
 worker_predict_limit=WORKER_REASONING_DEEP_NUM_PREDICT
 predict_limit=WORKER_NUM_PREDICT if role=="worker" else MAIN_NUM_PREDICT
 requested_predict=int(num_predict)
 effective_predict=min(predict_limit,requested_predict) if requested_predict>0 else predict_limit
 initial_predict=32 if role=="worker" else effective_predict
 effective_predict=initial_predict
 initial_think=False if role=="worker" else bool(think)
 try:
  content=request_chat(safe_context,system,None,use_think=initial_think,
   predict_override=effective_predict,
   allow_reasoning_finalize=False)
 except RuntimeError as first_error:
  if "Ollama HTTP 400" not in str(first_error): raise
  retry_budget=max(1400,min(3000,context_budget//2))
  safe_context=bounded_context(context,budget=retry_budget)
  log("INFERENCE_RETRY_COMPACT reason=http400 role="+role)
  content=request_chat(safe_context,system,None,use_think=initial_think,
   predict_override=effective_predict,
   allow_reasoning_finalize=False)
  log("INFERENCE_RETRY_COMPACT_OK role="+role)
 if role=="worker":
  reasoning_level,content=extract_worker_reasoning_flag(content)
  requested_budget=WORKER_REASONING_BUDGETS.get(reasoning_level,WORKER_NUM_PREDICT)
  current_budget=effective_predict
  log("WORKER_REASONING_SELECTED level="+reasoning_level+" initial_budget="+str(effective_predict))
  log("WORKER_REASONING_EXECUTE level="+reasoning_level+" budget="+str(requested_budget))
  reasoning_system=system.split("EFFORT SELECTION:",1)[0]+"\\n\\nThe controller selected MALI_EFFORT: "+reasoning_level+". Execute the task now at this bounded budget. Output only exact CLI operations, no repeated task or explanation."
  content=request_chat(safe_context,reasoning_system,None,use_think=False,predict_override=requested_budget,allow_reasoning_finalize=False)
  _,content=extract_worker_reasoning_flag(content)
  current_budget=requested_budget
  answer=parse_agent_cli_output(content,role,role_api)
  if not answer["actions"] and not answer.get("handoffs") and reasoning_level=="normal":
   retry_levels=(("deep",WORKER_REASONING_DEEP_NUM_PREDICT),)
  elif not answer["actions"] and not answer.get("handoffs") and reasoning_level=="low":
   retry_levels=(("normal",WORKER_REASONING_NORMAL_NUM_PREDICT),("deep",WORKER_REASONING_DEEP_NUM_PREDICT))
  else:
   retry_levels=()
  for next_level,next_budget in retry_levels:
   if next_budget<=current_budget: continue
   log("WORKER_REASONING_EMPTY_RETRY from="+str(current_budget)+" to="+next_level+"/"+str(next_budget))
   retry_system=system.split("EFFORT SELECTION:",1)[0]+"\\n\\nYour previous output contained no executable API operation. Raise execution level to "+next_level+" (bounded budget "+str(next_budget)+"), then output the exact CLI operation(s). No prose."
   content=request_chat(safe_context,retry_system,None,use_think=False,predict_override=next_budget,allow_reasoning_finalize=False)
   _,content=extract_worker_reasoning_flag(content)
   answer=parse_agent_cli_output(content,role,role_api)
   current_budget=next_budget
   if answer["actions"] or answer.get("handoffs"): break
  answer["reasoningLevel"]=reasoning_level
  answer["reasoningBudget"]=current_budget
 else:
  answer=parse_agent_cli_output(content,role,role_api)
  if role=="planner" and not answer["actions"] and not answer.get("handoffs") and MAIN_RETRY_NUM_PREDICT>effective_predict:
   log("PLANNER_REASONING_EMPTY_RETRY from="+str(effective_predict)+" to="+str(MAIN_RETRY_NUM_PREDICT))
   retry_system=system+"\n\nYour previous generation ended without an executable operation. Use a little more reasoning, then either emit the exact permitted CLI command(s) or a single WORKER: <original concrete action>. Do not narrate or repeat the task."
   content=request_chat(safe_context,retry_system,None,use_think=PLANNER_THINK,predict_override=MAIN_RETRY_NUM_PREDICT,allow_reasoning_finalize=False)
   answer=parse_agent_cli_output(content,role,role_api)
 trace_agent("model_output",lane,str(content or "")[:6000])
 if not answer["actions"] and not answer.get("handoffs"):
  metric_add("empty_inference")
  log("MODEL_RAW role="+role+" chars="+str(len(str(content)))+" content="+str(content).replace("\n"," ")[:500])
 else:
  log("MODEL_CLI_PARSED role="+role+" actions="+str(len(answer["actions"]))+" handoffs="+str(len(answer.get("handoffs",[]))))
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
   row={"x":plan.get("x"),"y":plan.get("y"),"type":plan.get("type"),"team":agent_team,"beforeType":before.get("type"),"at":int(time.time()),"strategy":strategy if isinstance(strategy,dict) else {}}
   pending=[x for x in pending if not (isinstance(x,dict) and x.get("x")==row["x"] and x.get("y")==row["y"])]
   pending.append(row)
  feedback["pendingBuilds"]=pending[-32:]
  save_json(FEEDBACK_FILE,feedback)

def verify_pending_builds():
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"pendingBuilds":[]})
  pending=feedback.get("pendingBuilds",[]) if isinstance(feedback,dict) else []
 pending=[x for x in pending if isinstance(x,dict)]
 if not pending: return 0
 lines=['raw build.queue.list {}']+['raw world.query.tile '+json.dumps({"x":x.get("x"),"y":x.get("y")},separators=(",",":")) for x in pending]
 rows=tty(lines)
 if not rows or rows[0].get("status")!="ok": return 0
 queue_payload=rows[0].get("payload",{})
 queued=queue_payload.get("plans",[]) if isinstance(queue_payload,dict) else []
 remaining=[]; verified_count=0
 for i,item in enumerate(pending):
  tile_row=rows[i+1] if i+1<len(rows) else {}
  if not isinstance(tile_row,dict) or tile_row.get("status")!="ok":
   remaining.append(item)
   continue
  tile=tile_row.get("payload",{})
  built=isinstance(tile,dict) and tile.get("type")==item.get("type") and item.get("team") is not None and tile.get("team")==item.get("team") and item.get("beforeType")=="air"
  if built:
   verified_count+=1
   metric_add("verified_actions")
   log("BUILD_READBACK_VERIFIED_ASYNC "+json.dumps({"x":item.get("x"),"y":item.get("y"),"type":item.get("type"),"team":item.get("team"),"before":"air","after":tile},separators=(",",":"))[:500])
   continue
  still_queued=any(isinstance(q,dict) and q.get("x")==item.get("x") and q.get("y")==item.get("y") and q.get("type")==item.get("type") for q in queued)
  if still_queued:
   remaining.append(item)
   continue
  reason="BUILD_READBACK_MISMATCH: queued plan disappeared before an air-to-allied-block world transition was observed."
  remember_action_error("build.queue.add",{"plans":[{"x":item.get("x"),"y":item.get("y"),"type":item.get("type")} ]},{"error":{"code":"BUILD_READBACK_MISMATCH","message":reason,"retryable":False}},"async-readback",reason,item.get("strategy",{}))
  metric_add("blocked")
  log("BUILD_READBACK_FAILED_ASYNC "+reason+" "+json.dumps(item,separators=(",",":"))[:400])
 with FEEDBACK_LOCK:
  feedback=load_json(FEEDBACK_FILE,{"pendingBuilds":[]})
  feedback["pendingBuilds"]=remaining
  save_json(FEEDBACK_FILE,feedback)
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

def normalize_action_payload(op, payload, chat_recipient_id=None):
 global WORLD_WIDTH, WORLD_HEIGHT
 data=dict(payload) if isinstance(payload,dict) else {}
 if op in ("world.query.tile","world.query.blocksInRadius") and WORLD_WIDTH>0 and WORLD_HEIGHT>0:
  x=data.get("x"); y=data.get("y"); converted=[]
  if isinstance(x,(int,float)) and not isinstance(x,bool) and x>=WORLD_WIDTH and 0<=x<WORLD_WIDTH*8:
   data["x"]=int(x//8); converted.append("x")
  if isinstance(y,(int,float)) and not isinstance(y,bool) and y>=WORLD_HEIGHT and 0<=y<WORLD_HEIGHT*8:
   data["y"]=int(y//8); converted.append("y")
  if converted:
   log("WORLD_COORDINATE_UNITS_NORMALIZED from_world_units=True axes="+",".join(converted)+" x="+str(x)+" y="+str(y)+" tileX="+str(data.get("x"))+" tileY="+str(data.get("y")))
 if op=="world.query.blocksInRadius":
  radius=data.get("radius")
  if isinstance(radius,(int,float)) and not isinstance(radius,bool) and radius>32:
   data["radius"]=32
   log("WORLD_RADIUS_CAPPED requested="+str(radius)+" effective=32 reason=bounded_local_scan")
 if op in ("game.autodrill","game.fillArea") and WORLD_WIDTH>0 and WORLD_HEIGHT>0:
  for key,limit in (("x1",WORLD_WIDTH),("x2",WORLD_WIDTH),("y1",WORLD_HEIGHT),("y2",WORLD_HEIGHT)):
   value=data.get(key)
   if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(float(value)):
    normalized=int(float(value)//8) if value>=limit and value<limit*8 else int(value)
    if normalized!=value:
     data[key]=normalized
     log("BUILD_COORDINATES_NORMALIZED op="+op+" field="+key+" from="+str(value)+" to_tile="+str(normalized))
 if op=="world.query.blocksInRect":
  start=data.get("start"); end=data.get("end")
  if isinstance(start,dict) and isinstance(end,dict) and WORLD_WIDTH>0 and WORLD_HEIGHT>0:
   start=dict(start); end=dict(end)
   original=(start.get("x"),start.get("y"),end.get("x"),end.get("y"))
   points=(start,end)
   if all(isinstance(point.get(axis),(int,float)) and not isinstance(point.get(axis),bool) for point in points for axis in ("x","y")):
    converted=[]
    for point in points:
     for axis,limit in (("x",WORLD_WIDTH),("y",WORLD_HEIGHT)):
      value=point[axis]
      if value>=limit and 0<=value<limit*8:
       point[axis]=int(float(value)//8)
       converted.append(axis)
    if converted:
     log("WORLD_RECT_COORDINATES_NORMALIZED from_world_units=True axes="+",".join(sorted(set(converted)))+" start="+str(original[:2])+" end="+str(original[2:])+" tile_start="+str((start["x"],start["y"]))+" tile_end="+str((end["x"],end["y"])))
  if not (isinstance(start,dict) and isinstance(start.get("x"),int) and isinstance(start.get("y"),int) and isinstance(end,dict) and isinstance(end.get("x"),int) and isinstance(end.get("y"),int)):
   x=data.get("x"); y=data.get("y"); width=data.get("width",data.get("sizeX")); height=data.get("height",data.get("sizeY"))
   if all(isinstance(v,int) and not isinstance(v,bool) for v in (x,y,width,height)) and width>0 and height>0:
    start={"x":x,"y":y}; end={"x":x+width-1,"y":y+height-1}
  if not (isinstance(start,dict) and isinstance(end,dict) and all(isinstance(v,int) and not isinstance(v,bool) for v in (start.get("x"),start.get("y"),end.get("x"),end.get("y")))): return {}
  if WORLD_WIDTH>0 and WORLD_HEIGHT>0:
   sx,sy,ex,ey=start["x"],start["y"],end["x"],end["y"]
   if not (0<=sx<WORLD_WIDTH and 0<=ex<WORLD_WIDTH and 0<=sy<WORLD_HEIGHT and 0<=ey<WORLD_HEIGHT and sx<=ex and sy<=ey):
    log("WORLD_RECT_REJECTED reason=invalid_or_out_of_bounds start="+str((sx,sy))+" end="+str((ex,ey)))
    return {}
   area=(ex-sx+1)*(ey-sy+1)
   if area>4096:
    log("WORLD_RECT_REJECTED reason=area_limit area="+str(area)+" max=4096; use blocksInRadius radius<=32")
    return {}
  result={"start":{"x":start["x"],"y":start["y"]},"end":{"x":end["x"],"y":end["y"]}}
  for key in ("types","chunkSize"):
   if key in data: result[key]=data[key]
  return result
 if op=="game.powerRoute":
  start=data.get("from"); end=data.get("to")
  if not (isinstance(start,dict) and isinstance(end,dict) and all(isinstance(v,int) and not isinstance(v,bool) for v in (start.get("x"),start.get("y"),end.get("x"),end.get("y")))): return {}
  result={"from":{"x":start["x"],"y":start["y"]},"to":{"x":end["x"],"y":end["y"]}}
  supported_nodes={"kinetic-tower","beam-node","surge-tower","large-power-node","power-node"}
  if isinstance(data.get("nodeType"),str) and data["nodeType"].strip() in supported_nodes: result["nodeType"]=data["nodeType"].strip()
  elif data.get("nodeType") is not None: log("POWER_ROUTE_NODE_TYPE_OMITTED invalid="+str(data.get("nodeType"))[:80]+"; API will select a supported node")
  if data.get("mode") in ("append","replace"): result["mode"]=data["mode"]
  return result
 if op=="game.schematicSearch":
  query=data.get("query",data.get("name",data.get("search")))
  if not isinstance(query,str) or not query.strip(): return {}
  result={"query":query.strip()[:128]}
  if isinstance(data.get("limit"),int): result["limit"]=max(1,min(100,data["limit"]))
  return result
 if op=="game.schematicPlace":
  name=data.get("name",data.get("sourceSchematicName",data.get("sourceSchematid")))
  x=data.get("x",data.get("targetTileX")); y=data.get("y",data.get("targetTileY"))
  if not isinstance(name,str) or not name.strip() or name.startswith("<") or "result_from_" in name: return {}
  if not isinstance(x,int) or isinstance(x,bool) or not isinstance(y,int) or isinstance(y,bool): return {}
  result={"name":name.strip()[:128],"x":x,"y":y}
  if data.get("mode") in ("append","replace","preview"): result["mode"]=data["mode"]
  return result
 if op=="chat.send":
  message=next((v for v in (data.get("message"),data.get("text"),data.get("content")) if isinstance(v,str) and v.strip()),None)
  if message is None and isinstance(data.get("message"),dict):
   nested=data["message"]
   message=next((nested.get(k) for k in ("text","content","message") if isinstance(nested.get(k),str) and nested.get(k).strip()),None)
  if message is None: return {}
  # This API runs in the multiplayer client. Private/team sends require server context;
  # omit those fields so the client RPC Call.sendChatMessage is used.
  return {"message":strip_markdown_chat(message)}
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
   converted=[]
   for axis,limit in (("x",WORLD_WIDTH),("y",WORLD_HEIGHT)):
    value=row.get(axis)
    if isinstance(value,(int,float)) and not isinstance(value,bool) and limit>0 and value>=limit and value<limit*8:
     row[axis]=int(float(value)//8)
     converted.append(axis)
   if converted:
    log("BUILD_PLAN_COORDINATES_NORMALIZED axes="+",".join(converted)+" tile=("+str(row.get("x"))+","+str(row.get("y"))+")")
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

def reset_goal_execution_context(memory):
 if not isinstance(memory,dict): return
 memory["lastActions"]=[]
 memory["lastModelActions"]=[]
 memory["lastActionResults"]=[]
 memory["lastReason"]=""
 memory["blockedGoal"]=None
 memory["actionErrors"]=[]
 memory["gameplayActionRepairAttempts"]=0
 memory["gameplayFormatRepairAttempts"]=0
 memory["activeUserGoalRetryAttempts"]=0
 memory["activeUserGoalRetryAt"]=0
 memory.pop("gameplayRepairPending",None)
 memory["activeUserGoalReplayPending"]=False


def restore_active_goal_after_restart(memory, max_age_seconds=900):
 if not isinstance(memory,dict): return False
 goal=memory.get("activeUserGoal")
 if isinstance(goal,dict) and str(goal.get("text","")).strip():
  goal_text=str(goal.get("text","")).strip()
  if (is_social_chat_message(goal_text) or is_agent_status_question(goal_text)
      or is_narrative_about_other_player(goal_text)
      or not is_gameplay_chat([{"textPlain":goal_text}])):
   memory["activeUserGoal"]={}
   memory["activeUserGoalReplayPending"]=False
   memory["activeUserGoalRetryAttempts"]=0
   memory["activeUserGoalRetryAt"]=0
   memory.pop("gameplayRepairPending",None)
   log("ACTIVE_GOAL_NONCOMMAND_DROPPED text="+goal_text[:120])
   goal=None
 if isinstance(goal,dict) and str(goal.get("text","")).strip() and str(goal.get("status","pending")).casefold() in ("pending","in_progress","blocked"):
  goal["status"]="pending"
  goal.pop("blockedReason",None)
  memory["activeUserGoalReplayPending"]=True
  memory["activeUserGoalRetryAttempts"]=0
  memory["activeUserGoalRetryAt"]=0
  return True
 commands=memory.get("lastUserCommand",[])
 history=memory.get("recentRequesterChat",[])
 if not isinstance(commands,list): commands=[]
 if not isinstance(history,list): history=[]
 # lastUserCommand can be absent after a chat-lane handoff or controller restart.
 # Recover directly from the persisted requester chat, newest first.
 candidates=list(commands[-3:])+[row for row in history[-32:] if isinstance(row,dict)]
 now_ms=int(time.time()*1000)
 seen_commands=set()
 for command in reversed(candidates):
  if not isinstance(command,dict): continue
  text=str(command.get("text",command.get("textPlain",""))).strip()
  key=_chat_plain(text)
  if not key or key in seen_commands: continue
  seen_commands.add(key)
  if is_social_chat_message(text) or is_agent_status_question(text) or is_resource_inventory_question(text) or is_narrative_about_other_player(text) or not is_gameplay_chat([{"textPlain":text}]): continue
  match=next((row for row in reversed(history) if isinstance(row,dict) and _chat_plain(row.get("textPlain",row.get("text","")))==key),command if command.get("time") is not None else None)
  if not isinstance(match,dict): continue
  stamp=match.get("time")
  if not isinstance(stamp,(int,float)) or now_ms-float(stamp)>max_age_seconds*1000 or float(stamp)>now_ms+60000: continue
  memory["activeUserGoal"]={"text":text,"playerId":match.get("playerId"),"playerName":str(match.get("playerNamePlain",command.get("playerName","")))[:80],"status":"pending","recoveredAfterRestart":True}
  memory["activeUserGoalReplayPending"]=True
  memory["activeUserGoalRetryAttempts"]=0
  memory["activeUserGoalRetryAt"]=0
  log("ACTIVE_GAMEPLAY_GOAL_RECOVERED_AFTER_RESTART text="+text[:120])
  return True
 memory["activeUserGoal"]={}
 memory["activeUserGoalReplayPending"]=False
 return False


def execute_actions(actions, label, allow_chat=False, allow_build=False, allow_player=False, core_locations=None, chat_recipient_id=None, goal_text=None, task_anchor=None, allowed_operations=None):
 global BUILD_RETRY_AFTER, BUILD_BLOCK_REASON, WORLD_WIDTH, WORLD_HEIGHT
 permitted_operations=set(allowed_operations) if allowed_operations is not None else ALLOWED
 executed=[]
 batch_actions=actions if isinstance(actions,list) else []
 expanded_actions=[]
 for candidate in batch_actions:
  if isinstance(candidate,dict) and candidate.get("op")=="chat.send":
   candidate_payload=candidate.get("payload",{}) if isinstance(candidate.get("payload"),dict) else {}
   candidate_message=next((v for v in (candidate_payload.get("message"),candidate_payload.get("text"),candidate_payload.get("content")) if isinstance(v,str) and v.strip()),"")
   if candidate_payload.get("_chatFormatted") is True:
    chunks=split_mindustry_chat(candidate_message)
   else:
    chunks=format_chat_response_chunks(candidate_message,str(candidate_payload.get("_replyTo","")),candidate_payload.get("_chatColor"),str(candidate_payload.get("_replySender","")),str(candidate_payload.get("_chatColorSeed","")))
   if len(chunks)>1:
    log("CHAT_REPLY_SPLIT chunks="+str(len(chunks))+" original_units="+str(mindustry_chat_units(candidate_message))+" max_units="+str(MINDUSTRY_CHAT_MAX_UNITS))
   for index,chunk in enumerate(chunks):
    expanded_actions.append({**candidate,"payload":{**candidate_payload,"message":chunk,"_chatFormatted":True},"_chatChunkIndex":index,"_chatChunkCount":len(chunks)})
  else:
   expanded_actions.append(candidate)
 batch_actions=expanded_actions
 batch_has_read_only_action=any(isinstance(row,dict) and row.get("op") in READ_ONLY_OPERATIONS for row in batch_actions)
 batch_has_invalid_rect_query=any(isinstance(row,dict) and row.get("op")=="world.query.blocksInRect" and not normalize_action_payload("world.query.blocksInRect",row.get("payload",{})) for row in batch_actions)
 previous_chat_chunk=False
 for action in batch_actions:
  if not isinstance(action,dict): continue
  op=action.get("op")
  if op not in permitted_operations:
   error={"code":"AGENT_API_SCOPE_DENIED","message":"Operation is outside this agent thread's API allowlist."}
   executed.append({"op":op,"payload":action.get("payload",{}),"status":"error","verified":False,"dispatched":False,"error":error})
   log("AGENT_API_SCOPE_DENIED role="+str(label)+" op="+str(op))
   continue
  if label.startswith("test") and op in {"chat.send","chat.sendServer","build.queue.add","build.queue.remove","build.queue.clear","plan.activate","plan.save","plan.restore","plan.delete","player.moveTo","world.edit.destroy","world.edit.commit","world.place.line","world.place.square","world.place.circle"}:
   error={"code":"TEST_MUTATION_DISABLED","message":"Live mutations from test-labelled actions are disabled."}
   executed.append({"op":op,"status":"error","error":error}); log("REJECT "+label+" test-labelled mutation disabled op="+str(op)); continue
  if label in ("main-control", "single-agent-chat-model", "gameplay-chat-reply", "gameplay-noop-blocked") and op in {"worker.register", "worker.pause", "worker.resume", "worker.stop", "worker.remove", "worker.report", "worker.list"}:
   error={"code":"WORKER_TASKS_DISABLED", "message":"The single-agent controller does not create, manage, or execute worker tasks."}
   executed.append({"op":op,"payload":action.get("payload",{}),"status":"error","verified":False,"dispatched":False,"error":error})
   log("REJECT "+label+" worker task operation disabled op="+str(op))
   continue
  if op=="chat.send" and action.get("_chatChunkIndex",0)>0:
   time.sleep(MINDUSTRY_CHAT_CHUNK_DELAY_SECONDS)
  source_payload=action.get("payload",{}) if isinstance(action.get("payload",{}),dict) else {}
  if op=="world.query.blocksInRect" and not normalize_action_payload(op,source_payload,chat_recipient_id):
   error={"code":"QUERY_RECT_INVALID","message":"world.query.blocksInRect requires ordered in-bounds tile coordinates and an area no larger than 4096 tiles; use blocksInRadius radius<=32 for local scans."}
   executed.append({"op":op,"payload":source_payload,"status":"error","verified":False,"dispatched":False,"error":error})
   remember_action_error(op,source_payload,{"error":error},label,error["message"])
   log("ACTION_REJECTED op=world.query.blocksInRect reason=invalid_bounds_or_area; not dispatched")
   continue
  if (batch_has_read_only_action or batch_has_invalid_rect_query) and op not in READ_ONLY_OPERATIONS:
   error={"code":"QUERY_RESULTS_NOT_AVAILABLE","message":"This action batch contains a world query. Its result was not available when this action was generated. Use the returned live data in the next inference before sending chat replies or mutating the world."}
   executed.append({"op":op,"payload":source_payload,"status":"error","verified":False,"dispatched":False,"error":error})
   log("ACTION_REJECTED op="+op+" reason=read_only_result_not_seen_by_model; not dispatched")
   continue
  if op=="game.powerRoute" and isinstance(goal_text,str) and re.search(r"(?:генерац|генератор|generate power|power generation)",goal_text,re.I) and not re.search(r"(?:подключ|соедин|провод|маршрут|connect|route|wire)",goal_text,re.I):
   error={"code":"OPERATION_MISMATCH","message":"game.powerRoute only connects existing power buildings; it does not construct a generator. Use build.queue.add with a supported generator block."}
   executed.append({"op":op,"payload":source_payload,"status":"error","verified":False,"dispatched":False,"error":error})
   remember_action_error(op,source_payload,{"error":error},label,error["message"])
   log("ACTION_REJECTED op=game.powerRoute reason=generator_goal_requires_build_queue; not dispatched")
   continue
  data=normalize_action_payload(op,source_payload,chat_recipient_id)
  if op in ("world.query.blocksInRadius","world.query.blocksInRect","world.query.blocksInRadiusNext") and isinstance(data,dict):
   requested=data.get("chunkSize",100)
   try: applied=24 if "chunkSize" not in source_payload else max(1,min(64,int(requested)))
   except (TypeError,ValueError): applied=24
   if applied!=requested: log("API_QUERY_PAGE_CLAMP op="+str(op)+" requested="+str(requested)+" applied="+str(applied))
   data["chunkSize"]=applied
  if op=="world.query.teamBlocks" and isinstance(data,dict):
   requested=data.get("limit",50)
   try: applied=20 if "limit" not in source_payload else max(1,min(50,int(requested)))
   except (TypeError,ValueError): applied=20
   if applied!=requested: log("API_QUERY_PAGE_CLAMP op="+str(op)+" requested="+str(requested)+" applied="+str(applied))
   data["limit"]=applied
  supplied_meta=source_payload.get("_agentMeta",source_payload.get("meta",{}))
  supplied_meta=dict(supplied_meta) if isinstance(supplied_meta,dict) else {}
  data.pop("meta",None); data.pop("_agentMeta",None)
  descriptor=RUNTIME_API_SCHEMAS.get(op,{}) if isinstance(RUNTIME_API_SCHEMAS,dict) else {}
  if isinstance(descriptor,dict) and descriptor.get("debugSessionRequired") is True:
   session_id=supplied_meta.get("sessionId") or ensure_debug_session()
   if not session_id:
    error={"code":"DEBUG_SESSION_UNAVAILABLE","message":"A debug session could not be created; the debug API call was not dispatched.","retryable":True}
    executed.append({"op":op,"payload":data,"status":"error","verified":False,"dispatched":False,"error":error})
    remember_action_error(op,data,{"error":error},label,error["message"])
    continue
   supplied_meta["sessionId"]=session_id
  if supplied_meta: data["_agentMeta"]=supplied_meta
  if op in ("world.query.blocksInRadius","world.query.blocksInRect","build.queue.add") and not requester_relative_action_within_anchor(op,data,task_anchor,goal_text):
   error={"code":"REQUESTER_ANCHOR_MISMATCH","message":"This request is relative to the requester position. Use fresh requester tile coordinates; query bounds and build plans must stay within the task anchor radius. Stale or missing positions are not accepted."}
   executed.append({"op":op,"payload":data,"status":"error","verified":False,"dispatched":False,"error":error})
   remember_action_error(op,data,{"error":error},label,error["message"])
   log("ACTION_REJECTED op="+str(op)+" reason=requester_anchor_mismatch anchor="+str(task_anchor))
   continue
  if op=="world.query.blocksInRect" and not data:
   error={"code":"QUERY_RECT_INVALID","message":"world.query.blocksInRect requires ordered in-bounds tile coordinates and an area no larger than 4096 tiles; use blocksInRadius radius<=32 for local scans."}
   executed.append({"op":op,"payload":data,"status":"error","verified":False,"dispatched":False,"error":error})
   remember_action_error(op,source_payload,{"error":error},label,error["message"])
   log("ACTION_REJECTED op=world.query.blocksInRect reason=invalid_bounds_or_area; not dispatched")
   continue
  if op=="build.queue.add":
   raw_plans=source_payload.get("plans",[])
   rows=raw_plans if isinstance(raw_plans,list) else [raw_plans] if isinstance(raw_plans,dict) else []
   generic_types={"generator","power","energy","building","block","production"}
   invalid_type=next((str(row.get("type",row.get("block",""))).strip() for row in rows if isinstance(row,dict) and str(row.get("type",row.get("block",""))).strip().casefold() in generic_types),None)
   if invalid_type:
    error={"code":"GENERIC_BLOCK_TYPE","message":"build.queue.add requires a real Mindustry block ID; 'generator' is a category, not a block. Choose a supported exact ID such as solar-panel or combustion-generator."}
    executed.append({"op":op,"payload":source_payload,"status":"error","verified":False,"dispatched":False,"error":error})
    remember_action_error(op,source_payload,{"error":error},label,error["message"])
    log("ACTION_REJECTED op=build.queue.add reason=generic_block_type type="+invalid_type+"; not dispatched")
    continue
  if op=="game.powerRoute" and not data:
   error={"code":"POWER_ROUTE_ENDPOINTS_REQUIRED","message":"game.powerRoute requires from:{x,y} and to:{x,y} tile coordinates for existing buildings; flat x/y or an empty payload is not executable."}
   executed.append({"op":op,"payload":data,"status":"error","verified":False,"dispatched":False,"error":error})
   remember_action_error(op,source_payload,{"error":error},label,error["message"])
   log("ACTION_REJECTED op=game.powerRoute reason=missing_from_to; not dispatched")
   continue
  if op in ("worker.pause","worker.resume","worker.stop","worker.remove") and (not isinstance(data,dict) or not isinstance(data.get("id"),str) or not data["id"].strip()):
   error={"code":"WORKER_ID_REQUIRED","message":"Worker lifecycle operations require the exact worker id in payload.id; coordinates and inferred ids are not accepted."}
   executed.append({"op":op,"payload":data,"status":"error","verified":False,"dispatched":False,"error":error})
   log("WORKER_CONTROL_REJECTED op="+str(op)+" reason=missing_exact_worker_id")
   continue
  if op=="plan.activate" and isinstance(data,dict) and isinstance(data.get("name"),str):
   plans=tty(['raw plan.list {}']); current=plans[0].get("payload",{}).get("plans",[]) if plans and plans[0].get("status")=="ok" else []
   active=next((x for x in current if x.get("name")==data["name"] and x.get("active") is True),None)
   if active:
    executed.append({"op":op,"payload":data,"status":"ok","response":{"active":True,"noOp":True},"readback":{"kind":"plan-active","verified":True},"verified":True,"stateChanged":False,"noOp":True,"dispatched":False})
    log("ACTION_SKIPPED plan.activate already_active name="+data["name"])
    continue
  if op=="chat.send" and isinstance(data,dict):
   candidate=next((v for v in (data.get("message"),data.get("text"),data.get("content")) if isinstance(v,str) and v.strip()),"")
   if candidate.strip()=="__MLONLY_NO_REPLY__":
    log("CHAT_NOT_ADDRESSED_TO_AGENT_NO_SEND label="+str(label))
    continue
  if op=="chat.send" and isinstance(data,dict):
   data=dict(data)
   message=next((v for v in (data.get("message"),data.get("text"),data.get("content")) if isinstance(v,str) and v.strip()),None)
   data={"message":strip_markdown_chat(message)} if isinstance(message,str) and message.strip() else {}
   if allow_chat and message is None:
    log("CHAT_INVALID_MODEL_PAYLOAD rejected_without_service_reply")
  if op=="unit.list" and isinstance(data,dict):
   data=dict(data)
   if "team" not in data and isinstance(data.get("teamId"),int): data["team"]=data["teamId"]
   data={k:v for k,v in data.items() if k in ("team","radius","x","y")}
  if op not in ALLOWED: log("REJECT "+label+" op="+str(op)); continue
  if op=="worker.register":
   worker_id=data.get("id") if isinstance(data,dict) else None
   task=data.get("task") if isinstance(data,dict) else None
   if worker_id not in WORKER_CAPABILITIES or not isinstance(task,str) or not task.strip() or len(task)>2048:
    error={"code":"WORKER_CAPABILITY_INVALID","message":"Use a supported worker id and a non-empty task up to 2048 chars."}
    executed.append({"op":op,"payload":data,"status":"error","error":error})
    log("REJECT "+label+" worker.register unsupported capability id="+str(worker_id))
    continue
   if worker_id=="fast-command":
    try:
     command=json.loads(task)
     if not isinstance(command,dict) or command.get("op") not in FAST_WORKER_DELEGATED_OPS or not isinstance(command.get("payload",{}),dict): raise ValueError()
    except Exception:
     error={"code":"FAST_WORKER_COMMAND_INVALID","message":"fast-command task must be JSON with an allowed op and object payload."}
     executed.append({"op":op,"payload":data,"status":"error","error":error}); continue
  before_build_tiles=[]
  if op=="build.queue.add":
   plans=data.get("plans",[]) if isinstance(data,dict) else []
   for block in plans if isinstance(plans,list) else []:
    if not isinstance(block,dict) or not isinstance(block.get("x"),int) or not isinstance(block.get("y"),int): continue
    tile_rows=tty(['raw world.query.tile '+json.dumps({"x":block["x"],"y":block["y"]},separators=(",",":"))])
    tile=tile_rows[0].get("payload",{}) if tile_rows and tile_rows[0].get("status")=="ok" else {}
    before_build_tiles.append({"x":block["x"],"y":block["y"],"type":tile.get("type") if isinstance(tile,dict) else None,"team":tile.get("team") if isinstance(tile,dict) else None})
  if op=="player.moveTo":
   live_rows=tty(["raw player.list {}"])
   live_players=live_rows[0].get("payload",{}).get("players",[]) if live_rows and live_rows[0].get("status")=="ok" else []
   data,binding=bind_configured_agent_player(data,live_players)
   if data is None:
    executed.append({"op":op,"payload":source_payload,"status":"error","error":binding})
    log("PLAYER_MOVE_BLOCKED reason=configured_agent_missing supplied_id="+str(source_payload.get("playerId")))
    continue
   if binding.get("suppliedId")!=binding.get("configuredId"):
    log("PLAYER_ID_REBOUND supplied="+str(binding.get("suppliedId"))+" configured="+str(binding.get("configuredId"))+" name="+str(binding.get("name","")))
   target=data.get("target",{})
   tx=target.get("x") if isinstance(target,dict) else None
   ty=target.get("y") if isinstance(target,dict) else None
   if isinstance(target,dict) and isinstance(target.get("kind"),str):
    tx=ty=0
   if not isinstance(tx,(int,float)) or not isinstance(ty,(int,float)) or not (-float("inf")<float(tx)<float("inf") and -float("inf")<float(ty)<float("inf")):
    error={"code":"PLAYER_TARGET_INVALID","message":"player.moveTo requires finite numeric world coordinates.","retryable":False}
    executed.append({"op":op,"payload":data,"status":"error","error":error})
    continue
   if not (isinstance(target,dict) and isinstance(target.get("kind"),str)) and WORLD_WIDTH>0 and WORLD_HEIGHT>0 and not (0<=float(tx)<WORLD_WIDTH*8 and 0<=float(ty)<WORLD_HEIGHT*8):
    error={"code":"PLAYER_TARGET_OUT_OF_BOUNDS","message":"Movement target is outside live world bounds.","retryable":False}
    executed.append({"op":op,"payload":data,"status":"error","error":error})
    log("PLAYER_MOVE_BLOCKED reason=target_out_of_bounds x="+str(tx)+" y="+str(ty))
    continue
  before_states=[]
  if op=="unit.command":
   unit_ids=data.get("ids",[])
   br=tty(["raw unit.getState "+json.dumps({"id":uid},separators=(",",":")) for uid in unit_ids]) if unit_ids else []
   before_states=[x.get("payload",{}) if x.get("status")=="ok" else {} for x in br]
  if op in ("player.moveTo","player.possess"):
   br=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); before_states=[br[0].get("payload",{}) if br and br[0].get("status")=="ok" else {}]
  if op=="player.possess":
   br=tty(["raw player.get "+json.dumps({"id":data.get("playerId")},separators=(",",":"))]); before_states=[br[0].get("payload",{}) if br and br[0].get("status")=="ok" else {}]
  scan_started=time.monotonic() if op in ("world.query.blocksInRadius","world.query.radar") else None
  before_queue=None
  if op in ("build.queue.remove","build.queue.clear","plan.restore"):
   qrows=tty(['raw build.queue.list {}']); qp=qrows[0].get("payload",{}) if qrows and qrows[0].get("status")=="ok" else {}; before_queue=qp.get("plans",[]) if isinstance(qp,dict) else []
  result=tty([format_cli_command(op,data)])
  row=result[0] if result else {}
  status=row.get("status","missing") if isinstance(row,dict) else "missing"
  if label in ("main-control","single-agent-chat-model","gameplay-chat-reply"):
   api_payload={k:v for k,v in (data.items() if isinstance(data,dict) else []) if k not in ("blocks","tiles","players","items","units","buildings","plans")}
   api_response=row.get("payload",{}) if isinstance(row,dict) else {}
   if isinstance(api_response,dict): api_response={k:(f"<{len(v)} items>" if isinstance(v,list) else v) for k,v in api_response.items()}
   trace_agent("api_result",label,json.dumps({"op":op,"status":status,"request":api_payload,"response":api_response,"error":row.get("error") if isinstance(row,dict) else None},ensure_ascii=False)[:1800])
  raw_response=row.get("payload",{}) if isinstance(row,dict) else {}
  entry={"op":op,"payload":data,"status":status,"response":compact_api_response(op,raw_response),"responseBytes":len(json.dumps(raw_response,ensure_ascii=False,separators=(",",":"))) if isinstance(raw_response,(dict,list)) else len(str(raw_response)),"dispatched":True}
  if op not in READ_ONLY_OPERATIONS: entry["verified"]=False
  if before_queue is not None: entry["beforeQueue"]=before_queue
  if status=="ok":
   clear_action_error(op)
   if op=="chat.send" and isinstance(data,dict) and isinstance(data.get("message"),str):
    remember_chat_reply(data["message"])
    live_text=re.sub(r"\[(?:#[0-9A-Fa-f]{6}|[A-Za-z]+)\]","",data["message"]).replace("[]","")
    if action.get("_chatChunkIndex",0)>0: live_text="\n\n"+live_text
    trace_agent("chat_output_delta","conversation",live_text)
   if op in ("build.queue.add","game.fillArea"):
    agent_rows=tty(["raw player.list {}"]); agent_players=agent_rows[0].get("payload",{}).get("players",[]) if agent_rows and agent_rows[0].get("status")=="ok" else []
    agent_player=next((p for p in agent_players if is_agent_player(p)),None); agent_team=agent_player.get("team") if isinstance(agent_player,dict) else None
    readback={"queueTotal":0,"matched":[],"tiles":[]}; verified=False
    expected_plans=data.get("plans",[]) if op=="build.queue.add" else [{"x":x,"y":y,"type":data["type"]} for y in range(data["y1"],data["y2"]+1) for x in range(data["x1"],data["x2"]+1)]
    for attempt in range(4):
     qr=tty(["raw build.queue.list {}"]); qp=qr[0].get("payload",{}) if qr and qr[0].get("status")=="ok" else {}; queued=qp.get("plans",[]) if isinstance(qp,dict) else []
     matched=[any(isinstance(q,dict) and q.get("x")==b.get("x") and q.get("y")==b.get("y") and q.get("type")==b.get("type") for q in queued) for b in expected_plans]
     tiles=[]
     for b in (expected_plans if op=="build.queue.add" else []):
      tr=tty(["raw world.query.tile "+json.dumps({"x":b["x"],"y":b["y"]},separators=(",",":"))]); tp=tr[0].get("payload",{}) if tr and tr[0].get("status")=="ok" else {}; tiles.append({"x":b["x"],"y":b["y"],"type":tp.get("type"),"team":tp.get("team")})
     built=[tiles[i].get("type")==expected_plans[i].get("type") and agent_team is not None and tiles[i].get("team")==agent_team and i<len(before_build_tiles) and before_build_tiles[i].get("type")=="air" for i in range(min(len(tiles),len(expected_plans)))]
     verified=bool(built) and len(built)==len(expected_plans) and all(built)
     queued=bool(matched) and len(matched)==len(expected_plans) and all(matched)
     readback={"queueTotal":qp.get("total"),"matched":matched,"queued":queued,"tiles":tiles,"beforeTiles":before_build_tiles,"attempt":attempt+1,"builtForAgentTeam":built,"verified":verified}
     if verified or queued: break
     if attempt<3: time.sleep(0.25)
    entry["readback"]=readback; entry["verified"]=verified; entry["stateChanged"]=bool(verified)
    if verified:
     log("BUILD_READBACK_VERIFIED "+label+" "+json.dumps(readback,separators=(",",":"))[:700])
    elif queued:
     entry["pending"]=True
     remember_pending_builds(data,before_build_tiles,agent_team,{"type":data.get("plans",[{}])[0].get("type") if data.get("plans") else None,"ore":source_payload.get("ore"),"strategy":source_payload.get("strategy"),"goal":source_payload.get("goal")})
     log("BUILD_READBACK_PENDING "+label+" queue_verified=true world_tile_pending "+json.dumps(readback,separators=(",",":"))[:700])
    else:
     reason="BUILD_READBACK_MISMATCH: API accepted the request, but neither the exact queue entry nor an air-to-allied-block world transition appeared in readback."
     entry["error"]={"code":"BUILD_READBACK_MISMATCH","message":reason,"retryable":False}
     remember_action_error(op,data,{"error":entry["error"]},label,reason,{"type":data.get("plans",[{}])[0].get("type") if data.get("plans") else None,"ore":source_payload.get("ore"),"strategy":source_payload.get("strategy"),"goal":source_payload.get("goal")})
     log("BUILD_READBACK_FAILED "+label+" "+json.dumps(readback,separators=(",",":"))[:700])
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
  if status=="ok" and op in ("game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicPlace","game.undo","game.redo","player.moveTo","plan.activate","plan.save","plan.delete","plan.restore","build.queue.clear","build.queue.remove"):
   if op=="player.possess":
    pid=data.get("playerId"); previous=before_states[0].get("unitId") if before_states else None
    if isinstance(pid,int) and isinstance(previous,int) and pid not in ACTIVE_POSSESSIONS: ACTIVE_POSSESSIONS[pid]=previous
   entry["readback"]=readback_action(entry)
   entry["verified"]=bool(entry["readback"].get("verified"))
   if op=="plan.restore":
    entry["stateChanged"]=entry["verified"]
    if not entry["verified"]:
     reason="PLAN_RESTORE_READBACK_MISMATCH: API accepted the plan restore but live tile/queue readback did not confirm the planned blocks."
     entry["error"]={"code":"PLAN_RESTORE_READBACK_MISMATCH","message":reason,"retryable":False}
     remember_action_error(op,data,{"error":entry["error"]},label,reason,{"plan":data.get("name"),"readback":entry["readback"]})
     log("PLAN_RESTORE_READBACK_FAILED name="+str(data.get("name"))+" readback="+json.dumps(entry["readback"],ensure_ascii=False,separators=(",",":"))[:700])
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
    BUILD_RETRY_AFTER=0.0
    log("BUILD_CAPABILITY_ERROR reason="+BUILD_BLOCK_REASON[:240])
   remember_action_error(op,data,row if isinstance(row,dict) else {},label)
  if op in ("world.query.blocksInRadius","world.query.radar") and status=="ok":
   payload=row.get("payload",{}) if isinstance(row,dict) else {}
   blocks=list(payload.get("blocks",[])) if isinstance(payload,dict) else []
   total=int(payload.get("total",len(blocks))) if isinstance(payload,dict) else len(blocks)
   cursor=payload.get("cursor") if isinstance(payload,dict) else None
   has_more=bool(payload.get("hasMore")) if isinstance(payload,dict) else False
   pages=1
   while has_more and cursor:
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
   def compact_scan_row(b):
    return {k:b.get(k) for k in ("x","y","type","block","blockName","floor","overlay","oreItem","team","teamId","health","items") if b.get(k) is not None}
   def scan_block_name(b):
    return str(b.get("block",b.get("blockName",b.get("type","")))).casefold()
   source_rows=[compact_scan_row(b) for b in blocks if isinstance(b,dict) and "source" in scan_block_name(b)]
   structure_rows=[compact_scan_row(b) for b in blocks if isinstance(b,dict) and scan_block_name(b) not in ("", "air", "floor") and "source" not in scan_block_name(b)]
   ore_rows=[compact_scan_row(b) for b in blocks if isinstance(b,dict) and b.get("oreItem")]
   compact_blocks=(source_rows[:24]+structure_rows[:32]+ore_rows[:8])[:64]
   entry["scan"]={"pages":pages,"total":total,"read":len(blocks),"hasMore":has_more,"oreCounts":ore_counts,"oreSamples":ore_samples,"sourceCandidates":source_rows[:24],"blocks":compact_blocks}
   log(("WORLD_SCAN_COMPLETE " if not has_more and len(blocks)>=total else "WORLD_SCAN_PARTIAL ")+label+" pages="+str(pages)+" read="+str(len(blocks))+"/"+str(total)+" hasMore="+str(has_more)+" ores="+json.dumps(ore_counts,separators=(",",":")))
   scan_data=dict(data)
   if op=="world.query.radar" and isinstance(payload.get("center"),dict): scan_data.update(payload["center"])
   remember_scan(scan_data,label,entry["scan"])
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

def compact_worker_memory():
 saved=load_json(MEMORY_FILE,{})
 goal=saved.get("activeUserGoal",{}) if isinstance(saved.get("activeUserGoal"),dict) else {}
 return {
  "summary":str(saved.get("summary",""))[:300],
  "activeUserGoal":{k:goal.get(k) for k in ("text","playerId","playerName","status") if goal.get(k) is not None},
  "lastWorkerResults":str(saved.get("lastAgentResult",""))[:600],
  "lastActionResults":[compact_value(row,300) for row in saved.get("lastActionResults",[])[-2:] if isinstance(row,dict)] if isinstance(saved.get("lastActionResults"),list) else [],
 }


def worker_bootstrap_context(task_text):
 task=str(task_text or "").strip(); lower=task.casefold()
 build_intent=bool(re.search(r"постро|строительств|сооруд|реактор|турел|башн|конвейер|лент|мост|генератор|печ|дробил|бур|размест|постав|build|place|reactor|turret|conveyor|bridge|generator|furnace|drill",lower))
 resource_intent=bool(re.search(r"ресурс|эконом|материал|добыч|руда|предмет|жидкост|ore|resource|inventory|liquid|items?",lower))
 core_target_intent=bool(re.search(r"ядр\w*|баз\w*|core|base",lower))
 queue_intent=bool(re.search(r"очеред|queue|список планов|build queue",lower))
 unit_intent=bool(re.search(r"юнит|юнитов|отряд|войск|unit|units|squad|troop|выдели юнит|выбери юнит|прикажи юнит|командуй юнит|атакуй юнит",lower))
 commands=["raw world.info {}","raw player.list {}"]
 if build_intent or resource_intent or core_target_intent:
  commands.extend(["raw resources.all {}","raw resources.core {}"])
 if build_intent or queue_intent:
  commands.extend(["raw build.queue.status {}","raw build.queue.list {}"])
 rows=tty(commands)
 state={str(row.get("op")):row.get("payload",{}) for row in rows if isinstance(row,dict) and row.get("status")=="ok"}
 players=state.get("player.list",{}).get("players",[]) if isinstance(state.get("player.list"),dict) else []
 agent=next((row for row in players if isinstance(row,dict) and is_agent_player(row)),{})
 requester_meta=worker_requester_metadata(task)
 requester_id=requester_meta.get("playerId")
 requester=next((row for row in players if isinstance(row,dict) and requester_id is not None and row.get("id")==requester_id),{})
 if not requester and requester_meta.get("playerNamePlain"):
  wanted_name=canonical_mindustry_name(requester_meta["playerNamePlain"])
  same_name=[row for row in players if isinstance(row,dict) and wanted_name and canonical_mindustry_name(row.get("name",""))==wanted_name]
  if len(same_name)==1:
   requester=same_name[0]
   log("WORKER_REQUESTER_REBOUND_BY_UNIQUE_NAME old_id="+str(requester_id)+" new_id="+str(requester.get("id")))
  elif len(same_name)>1:
   log("WORKER_REQUESTER_NAME_AMBIGUOUS matches="+str(len(same_name))+" name="+str(requester_meta["playerNamePlain"])[:80])
 if unit_intent:
  unit_query={}
  agent_team=agent.get("team") if isinstance(agent,dict) else None
  if isinstance(agent_team,int): unit_query["team"]=agent_team
  if isinstance(agent,dict) and isinstance(agent.get("x"),(int,float)) and isinstance(agent.get("y"),(int,float)):
   unit_query.update({"x":float(agent["x"]),"y":float(agent["y"]),"radius":128})
  unit_rows=tty(["raw unit.list "+json.dumps(unit_query,separators=(",",":"))])
  if unit_rows and isinstance(unit_rows[0],dict) and unit_rows[0].get("status")=="ok":
   unit_data=unit_rows[0].get("payload",{})
   if isinstance(unit_data,dict):
    unit_items=unit_data.get("units",[])
    if isinstance(unit_items,list) and len(unit_items)>64:
     unit_data=dict(unit_data); unit_data["units"]=unit_items[:64]; unit_data["totalReturned"]=len(unit_items); unit_data["truncated"]=True
    state["unit.list"]=unit_data
 cores=state.get("resources.all",{}).get("cores",[]) if isinstance(state.get("resources.all"),dict) else []
 agent_team=agent.get("team") if isinstance(agent,dict) else None
 team_cores=[{"x":row.get("x"),"y":row.get("y"),"teamId":row.get("teamId")} for row in cores if isinstance(row,dict) and row.get("teamId")==agent_team]
 queue_status=state.get("build.queue.status",{}) if isinstance(state.get("build.queue.status"),dict) else {}
 queue_list=state.get("build.queue.list",{}) if isinstance(state.get("build.queue.list"),dict) else {}
 if isinstance(queue_list,dict):
  for key in ("plans","queue","items"):
   values=queue_list.get(key)
   if isinstance(values,list) and len(values)>32:
    queue_list=dict(queue_list); queue_list[key]=values[:32]; queue_list["totalReturned"]=len(values); queue_list["truncated"]=True
 context={
  "agentRole":"worker","modelChannel":"worker","chatMode":"worker",
  "goal":task,"requesterPlayer":requester,"agentPlayer":agent,
  "players":{"players":players[:32]},"worldInfo":state.get("world.info",{}),
  "memory":compact_worker_memory(),"events":[],"chat":[],"actionErrors":[],
 }
 if "resources.core" in state: context["resources"]=state["resources.core"]
 if "resources.all" in state: context["coreLocations"]=team_cores[:24]
 if "unit.list" in state: context["units"]=state["unit.list"]
 if "build.queue.status" in state:
  context["building"]=queue_status
  context["buildCapability"]={"available":bool(queue_status),"buildingSpeed":queue_status.get("buildingSpeed",0),"updateBuilding":queue_status.get("updateBuilding",False),"error":queue_status.get("error")}
 if "build.queue.list" in state: context["buildQueue"]=queue_list
 if isinstance(requester,dict) and isinstance(requester.get("x"),(int,float)) and isinstance(requester.get("y"),(int,float)):
  context["taskAnchor"]={"source":"requesterPlayer","coordinateSystem":"tile","x":int(float(requester["x"])//8),"y":int(float(requester["y"])//8),"radius":20,"playerId":requester.get("id"),"stale":False}
 payload_bytes=sum(len(json.dumps(row.get("payload",{}),ensure_ascii=False,separators=(",",":"))) for row in rows if isinstance(row,dict) and row.get("status")=="ok")
 log("WORKER_BOOTSTRAP_SCOPE ops="+",".join(str(row.get("op")) for row in rows if isinstance(row,dict))+" unit_query="+str(unit_intent)+" bytes="+str(payload_bytes))
 return context

def worker_requester_metadata(task_text):
 text=str(task_text or "")
 player_id_match=re.search(r"(?im)^Requester ID:\s*(\d+)\s*$",text)
 name_match=re.search(r"(?im)^Requester:\s*(.+?)\s*$",text)
 instruction_match=re.search(r"(?im)^Instruction:\s*(.+?)\s*$",text)
 return {
  "playerId":int(player_id_match.group(1)) if player_id_match else None,
  "playerNamePlain":name_match.group(1).strip() if name_match else "",
  "textPlain":instruction_match.group(1).strip() if instruction_match else text[:500],
 }


def format_worker_result(task_text, actions, results, turns):
 task=str(task_text or "").strip().replace("\n"," ")[:500]
 lines=["WORKER RESULT","Task: "+task,"Turns: "+str(turns)]
 mutations=[row for row in results if isinstance(row,dict) and row.get("op") not in READ_ONLY_OPERATIONS]
 verified=[row for row in mutations if row.get("verified") is True]
 failed=[row for row in results if isinstance(row,dict) and row.get("status")=="error"]
 failed_mutations=[row for row in failed if row.get("op") not in READ_ONLY_OPERATIONS]
 if failed_mutations and verified: lines.append("Status: partial; at least one mutation failed after another mutation was verified")
 elif failed_mutations: lines.append("Status: blocked")
 elif verified: lines.append("Status: verified")
 elif failed: lines.append("Status: blocked; API reads failed")
 elif actions: lines.append("Status: dispatched; readback not conclusive")
 else: lines.append("Status: no API command produced")
 lines.append("Commands:")
 lines.extend("- "+format_cli_command(row.get("op"),row.get("payload",{})) for row in actions[-8:] if isinstance(row,dict))
 lines.append("Observed results:")
 for row in results[-8:]:
  if not isinstance(row,dict): continue
  op=str(row.get("op","unknown")); status=str(row.get("status","unknown"))
  description=" ".join(x for x in (op,status,"verified="+str(row.get("verified",False))) if x)
  error=row.get("error",{})
  if isinstance(error,dict) and error.get("code"): description+=" code="+str(error.get("code"))
  readback=row.get("readback")
  if isinstance(readback,dict):
   description+=" readback: "+render_agent_context(readback,max_chars=500).replace("\n","; ")
  response=row.get("response")
  if isinstance(response,dict) and response: description+=" response: "+render_agent_context(response,max_chars=300).replace("\n","; ")
  lines.append("- "+description[:1100])
 return "\n".join(lines)


def worker_direct_move_to_each_player(task_text, context):
 meta=worker_requester_metadata(task_text)
 text=str(meta.get("textPlain","")).strip().casefold()
 movement=bool(re.search(r"лети|лететь|прилет|подлет|иди|подойди|переместись|follow|fly|come",text))
 everyone=bool(re.search(r"(?:к\s+каждому|ко\s+всем|всех|каждого|each|every|all).{0,24}(?:игрок\w*|player\w*)",text,re.I))
 if not (movement and everyone): return None
 agent=context.get("agentPlayer",{}) if isinstance(context.get("agentPlayer"),dict) else {}
 agent_id=agent.get("id")
 if not isinstance(agent_id,int):
  return {"blocked":"PLAYER_UNAVAILABLE","message":"Игровой персонаж не найден в live player.list; маршрут не запущен."}
 player_data=context.get("players",{}) if isinstance(context.get("players"),dict) else {}
 players=player_data.get("players",[]) if isinstance(player_data.get("players",[]),list) else []
 targets=[]
 for player in players:
  if not isinstance(player,dict) or not isinstance(player.get("id"),int): continue
  if player.get("id")==agent_id or player.get("dead") is True: continue
  targets.append({"id":player["id"],"name":str(player.get("name","Player"))[:80]})
 if not targets:
  return {"blocked":"NO_OTHER_PLAYERS_ONLINE","message":"В live player.list нет других живых игроков; движение не отправлено."}
 return {"playerId":agent_id,"targets":targets}


def wait_for_player_arrival(agent_id, target_id, timeout_seconds=45.0, poll_interval=0.4):
 deadline=time.monotonic()+max(1.0,min(180.0,float(timeout_seconds)))
 last_distance=None
 while time.monotonic()<deadline:
  rows=tty(["raw player.list {}"])
  if not rows or not isinstance(rows[0],dict) or rows[0].get("status")!="ok":
   return {"arrived":False,"reason":"PLAYER_LOOKUP_FAILED","distance":last_distance}
  payload=rows[0].get("payload",{}); players=payload.get("players",[]) if isinstance(payload,dict) else []
  by_id={row.get("id"):row for row in players if isinstance(row,dict) and isinstance(row.get("id"),int)}
  agent=by_id.get(agent_id); target=by_id.get(target_id)
  if not isinstance(agent,dict) or not isinstance(target,dict) or agent.get("dead") is True or target.get("dead") is True:
   return {"arrived":False,"reason":"PLAYER_UNAVAILABLE","distance":last_distance}
  try: distance=math.hypot(float(agent["x"])-float(target["x"]),float(agent["y"])-float(target["y"]))
  except (KeyError,TypeError,ValueError): return {"arrived":False,"reason":"PLAYER_POSITION_UNAVAILABLE","distance":last_distance}
  last_distance=round(distance,2)
  if distance<=8.0: return {"arrived":True,"reason":"ARRIVED","distance":last_distance}
  time.sleep(max(0.1,min(1.0,float(poll_interval))))
 return {"arrived":False,"reason":"ARRIVAL_TIMEOUT","distance":last_distance}


def run_worker_move_to_each_player(task, context, sequence):
 agent_id=sequence["playerId"]; targets=sequence["targets"]
 visited=[]; commands=[]; failures=[]; agent_present=bool(context.get("agentPlayer",{}))
 for target in targets:
  target_id=target["id"]
  action={"op":"player.moveTo","payload":{"playerId":agent_id,"mode":"to","target":{"kind":"player","id":target_id}}}
  results=execute_actions([action],"agent-worker-each-player",allow_chat=False,allow_build=agent_present,
   allow_player=agent_present,core_locations=context.get("coreLocations",[]),goal_text=task,
   task_anchor=context.get("taskAnchor"),allowed_operations=WORKER_API)
  row=next((item for item in results if isinstance(item,dict) and item.get("op")=="player.moveTo"),{})
  if row.get("status")!="ok" or not isinstance(row.get("response"),dict) or row["response"].get("moving") is not True:
   failures.append({"target":target,"reason":row.get("error",row.get("status","missing API result"))}); break
  commands.append(action)
  arrival=wait_for_player_arrival(agent_id,target_id,float(os.getenv("MLOGLY_PLAYER_MOVE_TIMEOUT_SECONDS","45")))
  if not arrival.get("arrived"):
   failures.append({"target":target,"reason":arrival})
   log("WORKER_EACH_PLAYER_ARRIVAL_INCOMPLETE target="+str(target_id)+" reason="+str(arrival.get("reason"))); break
  visited.append({"id":target_id,"name":target.get("name"),"distance":arrival.get("distance")})
  log("WORKER_EACH_PLAYER_ARRIVED target="+str(target_id)+" visited="+str(len(visited))+" total="+str(len(targets)))
 complete=len(visited)==len(targets) and not failures
 lines=["WORKER RESULT","Task: "+str(task).replace("\n"," ")[:500],
  "Status: verified" if complete else "Status: in_progress" if visited else "Status: blocked",
  "Goal completed: true" if complete else "Goal completed: false",f"Players visited: {len(visited)}/{len(targets)}"]
 for row in visited: lines.append("- "+str(row.get("name") or row["id"])+" (id="+str(row["id"])+") distance="+str(row.get("distance")))
 if failures: lines.append("Unfinished target: "+json.dumps(failures[0],ensure_ascii=False,separators=(",",":"))[:500])
 if commands:
  lines.append("Commands:"); lines.extend("- "+format_cli_command(row["op"],row["payload"]) for row in commands)
 return "\n".join(lines)


def worker_direct_movement(task_text, context):
 meta=worker_requester_metadata(task_text)
 instruction=str(meta.get("textPlain","")).strip()
 text=instruction.casefold()
 flight=bool(re.search(r"лети|лететь|прилет|подлет|иди ко мне|подойди ко мне|иди сюда|подойди сюда|следуй за мной|follow me|fly to me|come to me|(?:иди|двигайся|направляйся)\s+(?:к|ко)\s+(?:ядр|баз)",text))
 if not flight: return None
 requester_relative=bool(re.search(r"(?:ко мне|к\s+тебе|сюда|иди ко мне|подойди ко мне|подлети ко мне|подлететь ко мне|лети сюда|лететь сюда|подлети сюда|подлететь сюда|прилетай сюда|следуй за мной|follow me|fly to me|come to me)",text,re.I))
 agent=context.get("agentPlayer",{}) if isinstance(context.get("agentPlayer"),dict) else {}
 player_id=agent.get("id")
 if not isinstance(player_id,int):
  return {"blocked":"PLAYER_UNAVAILABLE","message":"Игровой персонаж не найден в live player.list; движение не отправлено."}
 coords=re.search(r"(?:к|на|to)\s*(-?\d+)\s*[,; ]\s*(-?\d+)",text)
 if coords:
  x,y=int(coords.group(1)),int(coords.group(2))
  world=context.get("worldInfo",{}) if isinstance(context.get("worldInfo"),dict) else {}
  width=world.get("width"); height=world.get("height")
  if not isinstance(width,int) or not isinstance(height,int) or width<=0 or height<=0:
   return {"blocked":"WORLD_INFO_UNAVAILABLE","message":"Не удалось получить размер мира; координаты не отправлены."}
  if 0<=x<width and 0<=y<height:
   target={"kind":"tile","x":x,"y":y}
  elif 0<=x<width*8 and 0<=y<height*8:
   target={"kind":"position","x":x,"y":y}
  else:
   return {"blocked":"PLAYER_TARGET_OUT_OF_BOUNDS","message":f"Координаты {x}, {y} за пределами мира {width}x{height}; движение не отправлено."}
  return {"op":"player.moveTo","payload":{"playerId":player_id,"mode":"to","target":target}}
 core_requested=bool(re.search(r"(?:к|ко)\s+(?:(?:моему|нашему|своему)\s+)?(?:ядр\w*|баз\w*)|(?:to|towards?)\s+(?:the\s+)?(?:core|base)\b",text,re.I))
 if core_requested:
  agent_team=agent.get("team")
  cores=[row for row in context.get("coreLocations",[]) if isinstance(row,dict) and row.get("teamId")==agent_team and isinstance(row.get("x"),int) and isinstance(row.get("y"),int)]
  if not cores:
   return {"blocked":"CORE_NOT_FOUND","message":"В live resources.all не найдено дружеское ядро; движение не отправлено."}
  ax=agent.get("x"); ay=agent.get("y")
  if isinstance(ax,(int,float)) and isinstance(ay,(int,float)):
   core=min(cores,key=lambda row:(row["x"]-float(ax)/8.0)**2+(row["y"]-float(ay)/8.0)**2)
  else:
   core=cores[0]
  return {"op":"player.moveTo","payload":{"playerId":player_id,"mode":"to","target":{"kind":"tile","x":core["x"],"y":core["y"]}}}
 if not requester_relative:
  return None
 requester=context.get("requesterPlayer",{}) if isinstance(context.get("requesterPlayer"),dict) else {}
 requester_id=requester.get("id")
 if isinstance(requester_id,int) and requester_id!=player_id and requester.get("dead") is not True:
  return {"op":"player.moveTo","payload":{"playerId":player_id,"mode":"to","target":{"kind":"player","id":requester_id}}}
 return {"blocked":"PLAYER_TARGET_NOT_ONLINE","message":"Запрос «ко мне» требует присутствующего игрока. Его нет в live player.list, поэтому цель не подменена чужими координатами."}


def worker_remaining_instruction(task_text):
 meta=worker_requester_metadata(task_text)
 instruction=str(meta.get("textPlain","")).strip()
 text=instruction.casefold()
 if not re.search(r"лети|лететь|прилет|подлет|иди ко мне|подойди ко мне|следуй за мной|follow me|fly to me|come to me",text): return ""
 followup=re.search(r"\b(?:и|затем|потом|после этого|and then|then)\s+(?=(?:построй|построить|поставь|размести|сооруди|удали|удалить|разрушь|сломай|выдели|выбери|настрой|сконфигурируй|подключи|соедини|отправь|перемести|выкопай|добывай|build|place|remove|destroy|configure|connect|select|send)\b)",text,re.I)
 if not followup: return ""
 return instruction[followup.end():].strip(" \t,.;:!?")


def run_worker_agent(task_text, memory_snapshot=None):
 task=str(task_text or "").strip()
 context=worker_bootstrap_context(task)
 each_player_sequence=worker_direct_move_to_each_player(task,context)
 if isinstance(each_player_sequence,dict) and each_player_sequence.get("blocked"):
  return "WORKER RESULT\nTask: "+task[:300]+"\nStatus: blocked\nBlocker: "+str(each_player_sequence["blocked"])+"\n"+str(each_player_sequence.get("message",""))
 if isinstance(each_player_sequence,dict): return run_worker_move_to_each_player(task,context,each_player_sequence)
 direct=worker_direct_movement(task,context)
 if isinstance(direct,dict) and direct.get("blocked"):
  result="WORKER RESULT\nTask: "+str(task)[:300]+"\nStatus: blocked\nBlocker: "+str(direct["blocked"])+"\n"+str(direct.get("message",""))
  log("WORKER_DIRECT_FASTPATH_BLOCKED code="+str(direct["blocked"]))
  return result
 direct_actions=[]; direct_results=[]; task_for_model=task
 reactor_instruction=worker_requester_metadata(task).get("textPlain",task)
 reactor_goal=bool(re.search(r"thorium|reactor|торий|реактор",reactor_instruction,re.I)
                   and re.search(r"построй|поставь|строй|создай|возвед|build|place|construct|make",reactor_instruction,re.I))
 if reactor_goal:
  building=context.get("building",{}) if isinstance(context.get("building"),dict) else {}
  active_plan=building.get("activePlan") if isinstance(building.get("activePlan"),dict) else {}
  queued=context.get("buildQueue",{}) if isinstance(context.get("buildQueue"),dict) else {}
  plans=queued.get("plans",[]) if isinstance(queued.get("plans"),list) else []
  existing=next((row for row in ([active_plan] if active_plan else [])+plans
                 if isinstance(row,dict) and row.get("type")=="thorium-reactor" and row.get("valid",True)),None)
  if existing:
   log("THORIUM_REACTOR_ALREADY_QUEUED x="+str(existing.get("x"))+" y="+str(existing.get("y")))
   return "WORKER RESULT\nTask: "+task[:300]+"\nStatus: verified\nBuild queue readback confirms thorium-reactor at "+str(existing.get("x"))+","+str(existing.get("y"))+"; no duplicate was added.\nGoal completed: true"
  reactor_memory=memory_snapshot if isinstance(memory_snapshot,dict) else {"activeUserGoal":{"text":reactor_instruction,"status":"pending"}}
  reactor_action=deterministic_thorium_reactor_build_action(context,reactor_memory,[])
  if isinstance(reactor_action,dict) and reactor_action.get("op")=="build.queue.add":
   direct_actions=[reactor_action]
   agent_present=bool(context.get("agentPlayer",{}))
   direct_results=execute_actions(direct_actions,"agent-worker-direct-thorium-reactor",allow_chat=False,allow_build=agent_present,
    allow_player=agent_present,core_locations=context.get("coreLocations",[]),goal_text=task,
    task_anchor=context.get("taskAnchor"),allowed_operations=WORKER_API)
   direct_report=format_worker_result(task,direct_actions,direct_results,1)
   verified="Status: verified" in direct_report
   log("WORKER_DIRECT_FASTPATH op=build.queue.add verified="+str(verified))
   return direct_report+"\nGoal completed: "+str(verified).lower()
  log("WORKER_DIRECT_REACTOR_FALLBACK_TO_MODEL reason=no_preview_valid_target")
 if isinstance(direct,dict) and direct.get("op")=="player.moveTo":
  direct_actions=[direct]
  agent_present=bool(context.get("agentPlayer",{}))
  direct_results=execute_actions(direct_actions,"agent-worker-direct-movement",allow_chat=False,allow_build=agent_present,
   allow_player=agent_present,core_locations=context.get("coreLocations",[]),goal_text=task,
   task_anchor=context.get("taskAnchor"),allowed_operations=WORKER_API)
  direct_report=format_worker_result(task,direct_actions,direct_results,1)
  log("WORKER_DIRECT_FASTPATH op=player.moveTo verified="+str("Status: verified" in direct_report))
  remaining=worker_remaining_instruction(task)
  if not remaining:
   if "Status: verified" in direct_report:
    return direct_report+"\nGoal completed: true"
   return direct_report
  if not any(isinstance(row,dict) and row.get("status")=="ok" and row.get("verified") is True for row in direct_results):
   return direct_report+"\nRemaining task not started because the required movement did not verify."
  # Keep compound instructions sequential: move first, then let Worker execute
  # the remaining build/configure/remove task through the full live API registry.
  task_for_model=remaining
  context["goal"]="Continue the user's instruction after verified movement: "+remaining
  context["chat"]=[{"textPlain":remaining,"playerId":worker_requester_metadata(task).get("playerId"),
                    "playerNamePlain":worker_requester_metadata(task).get("playerNamePlain","")}]
  context["workerResult"]=direct_report
  if not isinstance(context.get("memory"),dict): context["memory"]={}
  context["memory"]["lastWorkerResults"]=direct_report
  log("WORKER_COMPOUND_CONTINUATION after=player.moveTo remaining_chars="+str(len(remaining)))
 if isinstance(memory_snapshot,dict):
  # Compatibility with older callers; only summary data is merged, never an action envelope.
  context["memory"]={"summary":str(memory_snapshot.get("summary",""))[:300],"activeUserGoal":memory_snapshot.get("activeUserGoal",{})}
 accumulated=list(direct_results); last_actions=list(direct_actions); turns=0
 for turn in range(5):
  turns=turn+1
  context["memory"]["lastWorkerResults"]=render_agent_context(accumulated[-4:],max_chars=2400)
  answer=infer(context,WORKER_SYSTEM,WORKER_NUM_PREDICT,WORKER_THINK,WORKER_MODEL)
  actions=[row for row in answer.get("actions",[]) if isinstance(row,dict) and row.get("op") in WORKER_API]
  invalid=[row.get("op") for row in answer.get("actions",[]) if isinstance(row,dict) and row.get("op") not in WORKER_API]
  if invalid: log("WORKER_API_SCOPE_FILTERED ops="+",".join(str(x) for x in invalid[:6]))
  if not actions: break
  actions=reject_unrequested_plan_restore_actions(actions,context.get("memory",{}),"worker-thread",[])
  actions=reject_malformed_build_queue_actions(actions,"worker-thread",context.get("memory",{}))
  actions=reject_goal_misaligned_builds(actions,context.get("memory",{}),"worker-thread",[])
  actions=reject_goal_misaligned_actions(actions,context.get("memory",{}),"worker-thread",[])
  actions=reject_out_of_bounds_actions(actions,"worker-thread")
  if not actions: break
  last_actions=actions
  agent_present=bool(context.get("agentPlayer",{}))
  results=execute_actions(actions,"agent-worker-thread",allow_chat=False,allow_build=agent_present,
   allow_player=agent_present,core_locations=context.get("coreLocations",[]),
   goal_text=task,task_anchor=context.get("taskAnchor"),allowed_operations=WORKER_API)
  accumulated.extend(results)
  # A mutation returns control to Planner for goal-level evaluation and a fresh snapshot.
  if any(row.get("op") not in READ_ONLY_OPERATIONS for row in results if isinstance(row,dict)):
   break
  if not results or not any(row.get("status")=="ok" for row in results if isinstance(row,dict)):
   failed_reads=[row for row in results if isinstance(row,dict) and row.get("status")=="error"]
   if failed_reads and turns<3:
    context["actionErrors"]=(context.get("actionErrors",[]) if isinstance(context.get("actionErrors"),list) else [])+failed_reads[-4:]
    log("WORKER_API_READ_RETRY attempt="+str(turns+1)+" errors="+str(len(failed_reads)))
    continue
   break
  context["events"]=[]
 context_result=format_worker_result(task,last_actions,accumulated,turns)
 log("WORKER_TASK_RESULT turns="+str(turns)+" verified="+str("Status: verified" in context_result)+" commands="+str(len(last_actions)))
 return context_result


def run_build_agent(handoff, memory_snapshot=None):
 """Compatibility wrapper. New thread callers pass a plain-text handoff to WORKER."""
 if isinstance(handoff,dict):
  task=str(handoff.get("intent") or handoff.get("task") or handoff.get("goal") or "")
 else: task=str(handoff or "")
 return run_worker_agent(task,memory_snapshot)


def readback_action(entry):
 op=entry.get("op"); payload=entry.get("payload",{}); response=entry.get("response",{})
 if entry.get("status")!="ok": return {"verified":False,"kind":"action-error","error":entry.get("error",{})}
 if op in ("game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicPlace"):
  rows=tty(['raw build.queue.list {}']); queue=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}
  actual=queue.get("plans",[]) if isinstance(queue,dict) else []; accepted=response.get("accepted",[]) if isinstance(response,dict) else []
  matched=[any(isinstance(q,dict) and all(q.get(k)==p.get(k) for k in ("x","y","type")) for q in actual) for p in accepted if isinstance(p,dict)]
  return {"kind":"macro-build-queue-readback","accepted":len(accepted),"matched":sum(matched),"queueTotal":len(actual),"verified":bool(matched) and all(matched)}
 if op in ("game.undo","game.redo"):
  rows=tty(['raw build.queue.list {}']); queue=rows[0].get("payload",{}) if rows and rows[0].get("status")=="ok" else {}
  actual=queue.get("plans",[]) if isinstance(queue,dict) else []
  expected=response.get("restoredCount")
  return {"kind":"builder-queue-history","queueTotal":len(actual),"expectedCount":expected,"undoDepth":response.get("undoDepth"),"redoDepth":response.get("redoDepth"),"verified":isinstance(expected,int) and len(actual)==expected}
 if op=="build.queue.add" and isinstance(entry.get("readback"),dict):
  return dict(entry["readback"]) | {"verified":entry.get("verified") is True}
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
 if op=="plan.restore":
  name=payload.get("name")
  plan_rows=tty(['raw plan.list {}']); listing=plan_rows[0].get("payload",{}) if plan_rows and plan_rows[0].get("status")=="ok" else {}
  plans=listing.get("plans",[]) if isinstance(listing,dict) else []
  plan=next((x for x in plans if isinstance(x,dict) and x.get("name")==name),None)
  expected=plan.get("blockCount") if isinstance(plan,dict) else None
  result=response.get("result",{}) if isinstance(response,dict) else {}
  placed=result.get("placed",[]) if isinstance(result,dict) and isinstance(result.get("placed",[]),list) else []
  player_rows=tty(['raw player.list {}']); players=player_rows[0].get("payload",{}).get("players",[]) if player_rows and player_rows[0].get("status")=="ok" else []
  agent=next((p for p in players if is_agent_player(p)),None); agent_team=agent.get("team") if isinstance(agent,dict) else None
  tiles=[]
  for block in placed:
   if not isinstance(block,dict) or not isinstance(block.get("x"),int) or not isinstance(block.get("y"),int): continue
   tile_rows=tty(['raw world.query.tile '+json.dumps({"x":block["x"],"y":block["y"]},separators=(",",":"))])
   tile=tile_rows[0].get("payload",{}) if tile_rows and tile_rows[0].get("status")=="ok" else {}
   tiles.append({"x":block["x"],"y":block["y"],"expectedType":block.get("type"),"type":tile.get("type"),"team":tile.get("team"),"verified":bool(agent_team is not None and tile.get("type")==block.get("type") and tile.get("team")==agent_team)})
  queue_rows=tty(['raw build.queue.list {}']); queue=queue_rows[0].get("payload",{}) if queue_rows and queue_rows[0].get("status")=="ok" else {}
  actual=queue.get("plans",[]) if isinstance(queue,dict) else []
  before=entry.get("beforeQueue",[]) if isinstance(entry.get("beforeQueue",[]),list) else []
  queue_delta=max(0,len(actual)-len(before))
  expected_count=expected if isinstance(expected,int) else len(placed)
  queue_verified=bool(expected_count>0 and queue_delta>=expected_count)
  tiles_verified=bool(placed and isinstance(expected_count,int) and len(placed)==expected_count and len(tiles)==len(placed) and all(t.get("verified") for t in tiles))
  return {"kind":"plan-restore-world-readback","name":name,"expectedCount":expected_count,"submittedCount":len(placed),"queueBefore":len(before),"queueAfter":len(actual),"queueDelta":queue_delta,"syncState":result.get("syncState") if isinstance(result,dict) else None,"tiles":tiles,"verified":bool(queue_verified or tiles_verified)}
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
  target_player_id=response.get("targetPlayerId")
  target_payload=payload.get("target",{}) if isinstance(payload.get("target"),dict) else {}
  if not isinstance(target_player_id,int) and target_payload.get("kind")=="player" and isinstance(target_payload.get("id"),int): target_player_id=target_payload["id"]
  commands=['raw player.get '+json.dumps({"id":pid},separators=(",",":"))]
  if isinstance(target_player_id,int): commands.append('raw player.get '+json.dumps({"id":target_player_id},separators=(",",":")))
  rows=tty(commands)
  after=rows[0].get("payload",{}) if rows and isinstance(rows[0],dict) else {}
  followed=rows[1].get("payload",{}) if len(rows)>1 and isinstance(rows[1],dict) else {}
  sx=response.get("x"); sy=response.get("y"); tx=response.get("targetX"); ty=response.get("targetY")
  if isinstance(target_player_id,int) and isinstance(followed,dict):
   tx=followed.get("x",tx); ty=followed.get("y",ty)
  moved=isinstance(after,dict) and isinstance(sx,(int,float)) and isinstance(sy,(int,float)) and (float(after.get("x",sx))-sx)**2+(float(after.get("y",sy))-sy)**2>4
  closer=False
  if moved and isinstance(tx,(int,float)) and isinstance(ty,(int,float)):
   closer=(tx-after.get("x",sx))**2+(ty-after.get("y",sy))**2 < (tx-sx)**2+(ty-sy)**2
  follow_active=bool(isinstance(target_player_id,int) and isinstance(after,dict) and after.get("movementTargetPlayerId")==target_player_id)
  return {"kind":"player-position","before":{"x":sx,"y":sy},"after":{"x":after.get("x"),"y":after.get("y")} if isinstance(after,dict) else {},"target":{"x":tx,"y":ty},"targetPlayerId":target_player_id,"followActive":follow_active,"moved":moved,"approachingTarget":closer,"verified":bool(follow_active or (moved and closer))}
 if op=="chat.send":
  mid=response.get("messageId"); rows=tty(['raw chat.messages '+json.dumps({"limit":5},separators=(",",":"))])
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
   evidence=evidence or (parsed.get("query") is True and parsed.get("status")=="ok" and parsed.get("op") in READ_ONLY_OPERATIONS)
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

def run_worker(worker, context, cancel_event=None):
 if not WORKERS_ENABLED:
  worker_id=str(worker.get("id","unknown")) if isinstance(worker,dict) else "unknown"
  log("WORKER_EXECUTION_SUPPRESSED id="+worker_id+" reason=single-agent-only")
  return {"status":"disabled","workerId":worker_id,"actions":[]}
 global BUILD_RETRY_AFTER, BUILD_BLOCK_REASON
 worker_id=str(worker.get("id","")); task=str(worker.get("task",""))
 if not worker_id or not task: return
 if worker_id not in WORKER_CAPABILITIES:
  detail="Unsupported worker capability: "+worker_id
  report_worker(worker_id,"blocked",detail)
  log("WORKER_REJECTED id="+worker_id+" reason=unsupported-capability")
  return {"status":"blocked","workerId":worker_id}
 if cancel_event is not None and cancel_event.is_set():
  report_worker(worker_id,"cancelled","Stopped before dispatch by Main.")
  return {"status":"cancelled","workerId":worker_id}
 if worker_id=="fast-command":
  try:
   command=json.loads(task)
   op=command.get("op") if isinstance(command,dict) else None
   payload=command.get("payload",{}) if isinstance(command,dict) else {}
   delegated=FAST_WORKER_DELEGATED_OPS
   if op not in delegated or not isinstance(payload,dict): raise ValueError("FAST_WORKER_COMMAND_INVALID")
   if op=="player.moveTo":
    target=payload.get("target") if isinstance(payload.get("target"),dict) else {}
    valid_player=isinstance(payload.get("playerId"),int) and not isinstance(payload.get("playerId"),bool) and payload.get("playerId")>=0
    valid_mode=payload.get("mode") in ("to","by","toPlayer","toBlock","stop")
    valid_target=payload.get("mode")=="stop" or (isinstance(target.get("x"),(int,float)) and not isinstance(target.get("x"),bool) and math.isfinite(float(target.get("x"))) and isinstance(target.get("y"),(int,float)) and not isinstance(target.get("y"),bool) and math.isfinite(float(target.get("y"))))
    if not (valid_player and valid_mode and valid_target): raise ValueError("PLAYER_MOVE_PAYLOAD_INVALID: expected playerId, mode and nested world-unit target{x,y}; unitId/top-level x/y are invalid")
   if cancel_event is not None and cancel_event.is_set():
    report_worker(worker_id,"cancelled","Main stopped the command before world dispatch.")
    return {"status":"cancelled","workerId":worker_id}
   players=context.get("players",{}).get("players",[]) if isinstance(context.get("players"),dict) else []
   agent_present=any(is_agent_player(p) for p in players)
   results=execute_actions([{"op":op,"payload":payload}],"worker:fast-command",allow_build=agent_present,allow_player=agent_present,core_locations=context.get("coreLocations",[]))
   row=next((x for x in results if x.get("op")==op),{})
   rb=row.get("readback") or (readback_action(row) if row.get("status")=="ok" else {})
   verified=bool(row.get("verified") or rb.get("verified"))
   completed=verified or (op in READ_ONLY_OPERATIONS and row.get("status")=="ok")
   status="completed" if completed else "blocked" if row.get("status")=="error" else "error"
   query=op in READ_ONLY_OPERATIONS
   readback_summary={"kind":rb.get("kind"),"verified":verified} if isinstance(rb,dict) else {"verified":False}
   for key in ("queueTotal","accepted","matched","attempt","target","delta","approachingTarget"):
    if isinstance(rb,dict) and key in rb: readback_summary[key]=compact_value(rb[key],120)
   audit=[{"action":{"op":op,"payload":payload},"apiStatus":row.get("status"),"readback":readback_summary,"stateChanged":verified}]
   detail=json.dumps({"op":op,"status":row.get("status"),"query":query,"response":compact_value(row.get("response",{}),300),"readback":readback_summary,"error":compact_value(row.get("error",{}),180),"audit":audit},ensure_ascii=False,separators=(",",":"))[:1450]
   report_worker(worker_id,status,detail)
   tty(["raw worker.stop "+json.dumps({"id":worker_id},separators=(",",":"))])
   log("FAST_WORKER_DONE op="+str(op)+" status="+status+" verified="+str(verified))
   return {"status":status,"workerId":worker_id,"actions":results,"verified":verified}
  except Exception as e:
   detail=type(e).__name__+": "+str(e)[:350]
   report_worker(worker_id,"error",detail)
   try: tty(["raw worker.stop "+json.dumps({"id":worker_id},separators=(",",":"))])
   except Exception: pass
   log("FAST_WORKER_ERROR "+detail)
   return {"status":"error","workerId":worker_id,"reason":detail}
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
   directive="Production execution: do not scan as the task. Reuse recentScans. teamId=-1 plus type=air means empty neutral terrain, NOT enemy requestership; verify ore with world.query.tile and the full footprint with world.query.blocksInRect. Never require empty ore tiles to have teamId=1. For copper/lead use mechanical-drill only on a verified 2x2 ore patch. If no useful copper/lead sample exists, inspect a full 3x3 empty reachable footprint and place one surge-smelter when core stock supports it; do not duplicate an existing surge-smelter. Queue one block with build.queue.add plans:[{x,y,type}]. Do not touch occupied tiles. If no useful ore sample exists, use ore find at most once, then choose another action. If build queue says PLAYER_NOT_BUILDER, report that exact blocker; never report success."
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
  directive="Exploration is a player-movement job, not a scan. Do not use unit.command or possession: remote CommandAI targets are overwritten and possession can replace the builder unit. Use player.moveTo with payload {playerId: agentPlayer.id, mode:\"to\", target: exploreTarget}; use world-unit target coordinates and never unitId/top-level x/y. The controller verifies coordinate delta and progress toward target. If target is missing, report a blocker; do not scan."
 elif worker_id=="defense-perimeter":
  agent_player=next((p for p in context.get("players",{}).get("players",[]) if is_agent_player(p)),None)
  if isinstance(agent_player,dict):
   worker_context["agentPlayer"]=agent_player
   worker_context["defenseTarget"]={"x":int(float(agent_player.get("x",0))+96),"y":int(float(agent_player.get("y",0))+32)}
  directive="Defense perimeter: do not repeat scans without a fresh threat event. If a verified threat event exists, move the configured local player using player.moveTo payload {playerId: agentPlayer.id, mode:\"to\", target:{x:<worldX>,y:<worldY>}} with world-unit coordinates. Otherwise make one short patrol move toward the supplied defenseTarget using player.moveTo. Do not use unit.command or player.possess/unpossess. Verify player.get position delta; no action means error, not success."
 else:
  directive="Choose one concrete safe world action. Read-only inspection alone is not task completion."
 system=WORKER_SYSTEM+"\nDedicated worker "+worker_id+": "+directive+" Execute task: "+task+". Reports require action plus independent readback. Never report ok/completed for scans, waiting, or no-op."
 try:
  if worker_id in ("surge-production","explore","defense-perimeter"):
   answer={"memory":"Deterministic world-state task selection; action will be read back.","actions":[],"workerReports":[]}
   log("WORKER_FASTPATH id="+worker_id+" inference=skipped")
  else:
   raise RuntimeError("WORKER_INFERENCE_FORBIDDEN: fast workers execute commands only")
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
  if cancel_event is not None and cancel_event.is_set():
   report_worker(worker_id,"cancelled","Main stopped the task before world dispatch.")
   return {"status":"cancelled","workerId":worker_id}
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
  return {"status":status,"workerId":worker_id,"actions":actions,"verified":verified,"audit":audit}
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
 body=json.dumps({"model":WORKER_MODEL,"prompt":"","stream":False,"keep_alive":seconds,"options":{"num_predict":1,"num_ctx":WORKER_NUM_CTX,"num_gpu":999,"num_batch":MODEL_NUM_BATCH,"num_thread":MODEL_NUM_THREAD}}).encode()
 req=urllib.request.Request(OLLAMA+"/api/generate",data=body,headers={"Content-Type":"application/json"})
 with urllib.request.urlopen(req,timeout=90) as r: return json.loads(r.read())

def keepalive_background():
 try:
  ollama_keepalive(-1)
  log("MODEL_PINNED keep_alive=Forever")
 except Exception as e:
  log("MODEL_KEEPALIVE_ERROR "+type(e).__name__+": "+str(e)[:240])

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

def canonical_mindustry_name(value):
 plain=parse_mindustry_text(value)["plain"].strip().casefold()
 return "".join(ch for ch in plain if ch.isalnum())

def is_social_chat_message(value):
 if isinstance(value,dict): raw=value.get("textPlain",value.get("text",value.get("message","")))
 else: raw=value
 plain=parse_mindustry_text(raw)["plain"].strip().casefold()
 words=" ".join(re.findall(r"[\w]+",plain,flags=re.UNICODE))
 if not words: return False
 return bool(re.fullmatch(r"(?:привет|прив|здравствуй|здравствуйте|доброе утро|добрый день|добрый вечер|ку|здарова|ало|алло|hello|hi|hey|hola|bonjour|ciao|你好|嗨|приветствую)(?:\s+[\w-]{1,24})?",words,re.UNICODE))

def repair_social_active_goal(memory):
 if not isinstance(memory,dict): return None
 goal=memory.get("activeUserGoal")
 if not isinstance(goal,dict) or not is_social_chat_message(goal.get("text","")): return None
 history=memory.get("recentRequesterChat",[])
 candidate=next((m for m in reversed(history if isinstance(history,list) else []) if isinstance(m,dict) and not is_social_chat_message(m) and is_gameplay_chat([m])),None)
 if candidate:
  text=str(candidate.get("textPlain",candidate.get("text",""))).strip()
  memory["activeUserGoal"]={"text":text,"playerName":str(candidate.get("playerNamePlain",candidate.get("playerName",goal.get("playerName",""))))[:80],"status":"pending","recoveredFromSocialGoal":True}
  memory["activeUserGoalReplayPending"]=True
  return text
 memory["activeUserGoal"]={}
 memory["activeUserGoalReplayPending"]=False
 return "cleared"

DELETE_REPAIR_OPERATIONS={"world.query.blocksInRadius","world.edit.select","world.edit.destroy","world.edit.selectionDelete","world.edit.commit"}

def is_destructive_goal(value):
 if isinstance(value,dict): value=value.get("textPlain",value.get("text",""))
 text=parse_mindustry_text(value)["plain"].casefold()
 return bool(re.search(r"удал|убери|снес|разруш|сломай|уничтож|\b(delete|remove|destroy|demolish|break)\b",text,re.I))

def active_goal_requester_id(memory, latest_message=None):
 if isinstance(latest_message,dict):
  value=latest_message.get("playerId")
  if isinstance(value,int) and not isinstance(value,bool): return value
 goal=memory.get("activeUserGoal",{}) if isinstance(memory,dict) and isinstance(memory.get("activeUserGoal"),dict) else {}
 value=goal.get("playerId")
 return value if isinstance(value,int) and not isinstance(value,bool) else None


def current_gameplay_message(memory, pending_messages=None):
 pending=pending_messages if isinstance(pending_messages,list) else []
 if pending: return pending[0] if isinstance(pending[0],dict) else {}
 history=memory.get("recentGameplayChat",[]) if isinstance(memory,dict) else []
 return next((row for row in reversed(history) if isinstance(row,dict)),{})

def gameplay_chat_context(memory, pending_messages=None, limit=8):
 history=memory.get("recentGameplayChat",[]) if isinstance(memory,dict) else []
 rows=list(history) if isinstance(history,list) else []
 rows.extend(pending_messages if isinstance(pending_messages,list) else [])
 unique=[]; seen=set()
 for row in rows:
  if not isinstance(row,dict): continue
  key=str(row.get("id") or row.get("sequence") or (row.get("playerId"),row.get("textPlain",row.get("text",""))))
  if key in seen: continue
  seen.add(key); unique.append(row)
 return unique[-max(1,int(limit)):]

def requester_last_seen_position(memory, player_id):
 if player_id is None or not isinstance(memory,dict): return None
 positions=memory.get("requesterPlayerLastSeenPositions",{})
 if not isinstance(positions,dict): return None
 value=positions.get(str(player_id))
 return value if isinstance(value,dict) else None

def requester_relative_goal_requires_live_player(memory, pending_messages=None):
 if not isinstance(memory,dict): return False
 pending=pending_messages if isinstance(pending_messages,list) else []
 message=current_gameplay_message(memory,pending)
 goal=memory.get("activeUserGoal") if isinstance(memory.get("activeUserGoal"),dict) else {}
 goal_text=str(goal.get("text","")).strip()
 if goal_text and not is_destructive_goal(goal_text): return False
 history=memory.get("recentGameplayChat",[]) if isinstance(memory.get("recentGameplayChat",[]),list) else []
 text=" ".join([goal_text]+[str(x.get("textPlain",x.get("text",""))) for x in history[-8:] if isinstance(x,dict)]+[str(x.get("textPlain",x.get("text",""))) for x in pending if isinstance(x,dict)])
 if not text and isinstance(message,dict): text=str(message.get("textPlain",message.get("text","")))
 if requester_relative_build_goal(text): return True
 if not is_destructive_goal(text): return False
 if memory.get("requesterRelativeTaskConfirmed") is True: return True
 return bool(re.search(r"(?:рядом\s+(?:со\s+)?(?:мной|мне|мней)|near\s+me|next\s+to\s+me|by\s+me)",parse_mindustry_text(text)["plain"],re.I))

def clear_unrelated_gameplay_repair(memory):
 if not isinstance(memory,dict): return False
 goal=memory.get("activeUserGoal") if isinstance(memory.get("activeUserGoal"),dict) else {}
 pending=memory.get("gameplayRepairPending") if isinstance(memory.get("gameplayRepairPending"),dict) else None
 if not pending or not is_destructive_goal(goal): return False
 op=str(pending.get("op", ""))
 if op in DELETE_REPAIR_OPERATIONS: return False
 memory.pop("gameplayRepairPending",None)
 memory["gameplayActionRepairAttempts"]=0
 return True

def relevant_gameplay_action_errors(memory, feedback):
 if not isinstance(feedback,dict) or not isinstance(feedback.get("actionErrors"),list): return []
 pending=memory.get("gameplayRepairPending") if isinstance(memory,dict) else None
 if not isinstance(pending,dict): return []
 goal=memory.get("activeUserGoal") if isinstance(memory.get("activeUserGoal"),dict) else {}
 op=str(pending.get("op", ""))
 if is_destructive_goal(goal) and op not in DELETE_REPAIR_OPERATIONS: return []
 for row in reversed(feedback["actionErrors"]):
  if isinstance(row,dict) and row.get("op")==op:
   return [row]
 return []

def send_stream_chat_piece(state, value):
 piece=strip_markdown_chat(value)
 if state.get("first"):
  piece=re.sub(r"^(?:привет[!,. ]+)?(?:я\s+)?mali\s*[—-][^.!?]{0,180}[.!?]\s*", "", piece, flags=re.I)
  piece=re.sub(r"^(?:привет|здравствуй(?:те)?)[!,. ]+", "", piece, flags=re.I)
 piece=piece.strip()
 if not piece: return
 reply=chat_reply_prefix(state.get("reply",""),state.get("replySender","")) if state.get("first") else ""
 budget=max(24,MINDUSTRY_CHAT_MAX_UNITS-mindustry_chat_units(reply+"[#FFFFFF]"))
 for body in chat_response_body_chunks(piece,budget):
  if state["sent"]: time.sleep(MINDUSTRY_CHAT_CHUNK_DELAY_SECONDS)
  block_prefix=chat_reply_prefix(state.get("reply",""),state.get("replySender","")) if state.get("first") else ""
  block_color=chat_reply_block_color(state.get("replySender",""),state["sent"],state.get("colorSeed",""),state.get("color"))
  message=f"[{block_color}]"+block_prefix+body
  result=execute_actions([{"op":"chat.send","payload":{"message":message,"_chatFormatted":True},"_chatChunkIndex":state["sent"]}],"single-agent-chat-stream",allow_chat=True)
  if any(row.get("op")=="chat.send" and row.get("status")=="ok" for row in result):
   state["sent"]+=1; state["first"]=False
  else: log("CHAT_STREAM_SEND_FAILED")

def feed_chat_stream(state, fragment="", final=False):
 if state.get("disabled"): return
 if state.get("generation",CHAT_STREAM_GENERATION)!=CHAT_STREAM_GENERATION:
  state.update(disabled=True,buffer="",pending="",reasoningTagBuffer="")
  return
 fragment=chat_stream_visible_fragment(state,fragment,final=final)
 if not fragment and not final: return
 state["buffer"]+=fragment
 if state["buffer"].lstrip().startswith("__MLONLY_NO_REPLY__"):
  state.update(disabled=True,buffer="",pending=""); return
 if state.get("pending") and time.monotonic()-state.get("pendingAt",time.monotonic())>=0.65:
  send_stream_chat_piece(state,state["pending"]); state["pending"]=""; state["pendingAt"]=0.0
 def queue(segment, separator):
  segment=segment.strip()
  if not segment: return
  reply=chat_reply_prefix(state.get("reply",""),state.get("replySender","")) if state["first"] else ""
  if state.get("first") and not reply:
   # Without a new incoming message there is no quote to wait for; emit the first
   # completed paragraph/sentence as soon as it is ready.
   send_stream_chat_piece(state,segment)
   return
  budget=max(24,MINDUSTRY_CHAT_MAX_UNITS-mindustry_chat_units(reply+"[#FFFFFF]"))
  candidate=(state["pending"]+separator+segment).strip() if state["pending"] else segment
  if mindustry_chat_units(candidate)<=budget:
   if not state["pending"]: state["pendingAt"]=time.monotonic()
   state["pending"]=candidate
  else:
   if state["pending"]: send_stream_chat_piece(state,state["pending"])
   state["pending"]=segment; state["pendingAt"]=time.monotonic()
   if mindustry_chat_units(segment)>budget:
    state["pending"]=""; state["pendingAt"]=0.0; send_stream_chat_piece(state,segment)
 while "\n\n" in state["buffer"]:
  paragraph,state["buffer"]=state["buffer"].split("\n\n",1)
  queue(paragraph,"\n\n")
 if mindustry_chat_units(state["buffer"])>MINDUSTRY_CHAT_MAX_UNITS//2:
  sentences=re.split(r"(?<=[.!?…])\s+",state["buffer"])
  if len(sentences)>1:
   for sentence in sentences[:-1]: queue(sentence," ")
   state["buffer"]=sentences[-1]
 if final:
  if state["buffer"].strip(): queue(state["buffer"],"\n\n" if state["pending"] else " ")
  state["buffer"]=""
  if state["pending"]:
   send_stream_chat_piece(state,state["pending"]); state["pending"]=""; state["pendingAt"]=0.0

def is_direct_agent_address(messages):
 if not isinstance(messages,list): return False
 for message in messages:
  if not isinstance(message,dict): continue
  text=parse_mindustry_text(message.get("textPlain",message.get("text","")))["plain"].casefold()
  if re.search(r"(?:@\s*(?:mlogly|mali)|(?<![\w])(?:mlogly|mali|млогли|млоглы|мали)(?![\w])|\bбот\b.{0,12}агент|\bэй\b.{0,12}(?:млогли|мали))",text,re.I): return True
 return False

def is_explicitly_addressed_to_other_player(messages):
 rows=[message for message in messages if isinstance(message,dict) and str(message.get("textPlain",message.get("text",message.get("message","")))).strip()] if isinstance(messages,list) else []
 if not rows: return False
 own={"mali","mlogly","мали","млогли","млоглы"}
 def explicitly_other(message):
  text=parse_mindustry_text(message.get("textPlain",message.get("text",message.get("message",""))))["plain"]
  match=re.match(r"^\s*@\s*([A-Za-zА-Яа-яЁё0-9_]{2,32})\b\s*(?:[,!:;]\s*|\s+)",text)
  if not match: return False
  recipient=canonical_mindustry_name(match.group(1))
  return bool(recipient and recipient not in own and not is_direct_agent_address([message]))
 # This predicate is intentionally strict: a whole batch is foreign only
 # when every non-empty item explicitly names another recipient. Individual
 # messages are filtered separately by filter_explicit_other_recipient_messages.
 return all(explicitly_other(message) for message in rows)


def filter_explicit_other_recipient_messages(messages):
 rows=[message for message in messages if isinstance(message,dict)] if isinstance(messages,list) else []
 kept=[message for message in rows if not is_explicitly_addressed_to_other_player([message])]
 skipped=len(rows)-len(kept)
 if skipped: log("CHAT_EXPLICIT_OTHER_RECIPIENT_SKIPPED count="+str(skipped))
 return kept


def resource_inventory_query_needed(context):
 if not isinstance(context,dict) or context.get("chatMode")!="gameplay": return False
 incoming=context.get("chat",[]) if isinstance(context.get("chat"),list) else []
 memory=context.get("memory",{}) if isinstance(context.get("memory"),dict) else {}
 goal=memory.get("activeUserGoal",{}) if isinstance(memory.get("activeUserGoal"),dict) else {}
 candidate=incoming[-1] if incoming and isinstance(incoming[-1],dict) else goal.get("text",goal.get("textPlain",""))
 if not is_resource_inventory_question(candidate): return False
 results=memory.get("lastActionResults",[]) if isinstance(memory.get("lastActionResults"),list) else []
 return not any(isinstance(row,dict) and row.get("op")=="resources.core" for row in results)


def is_resource_inventory_question(value):
 if isinstance(value,dict): value=value.get("textPlain",value.get("text",value.get("message","")))
 text=parse_mindustry_text(value)["plain"].strip().casefold()
 asks_stock=bool(re.search(r"(?:сколько|мало|много|есть ли|имеешь|имеем|запас|количеств|how much|do you have|inventory)",text,re.I))
 names=bool(re.search(r"(?:титан|titan|мед[ьи]?|copper|свинец|lead|угол[ья]|coal|торий|thorium|графит|graphite|кремни[йя]|silicon|метастекл|metaglass)",text,re.I))
 return asks_stock and names


def resource_inventory_reply(message, action_result):
 if not isinstance(action_result,dict) or action_result.get("status")!="ok":
  return "Не удалось получить свежие запасы ресурсов из игрового API."
 response=action_result.get("response",{}) if isinstance(action_result.get("response"),dict) else {}
 items=response.get("items",{}) if isinstance(response.get("items"),dict) else {}
 raw=message.get("textPlain",message.get("text","")) if isinstance(message,dict) else message
 plain=parse_mindustry_text(raw)["plain"].casefold()
 resources=(
  ("titanium",r"титан|titan","титана"),("copper",r"мед[ьи]?|copper","меди"),
  ("lead",r"свинец|свинца|lead","свинца"),("coal",r"угол[ья]|coal","угля"),
  ("thorium",r"торий|тория|thorium","тория"),("graphite",r"графит|graphite","графита"),
  ("silicon",r"кремни[йя]|silicon","кремния"),("metaglass",r"метастекл|metaglass","метастекла"),
  ("beryllium",r"берилли[йя]|beryllium","бериллия"))
 selected=next((row for row in resources if re.search(row[1],plain,re.I)),None)
 if selected:
  key,_,label=selected
  amount=items.get(key)
  if amount is None: return "В ответе API нет данных о запасе "+label+"."
  try: rendered=format(int(float(amount)),",").replace(","," ")
  except (TypeError,ValueError): rendered=str(amount)
  return "В ядрах команды сейчас "+rendered+" "+label+"."
 if not items: return "Игровой API не вернул список ресурсов в ядрах команды."
 summary=[]
 for key,amount in sorted(items.items()):
  try: rendered=format(int(float(amount)),",").replace(","," ")
  except (TypeError,ValueError): rendered=str(amount)
  summary.append(str(key)+": "+rendered)
 return "Запасы в ядрах команды: "+", ".join(summary[:12])+"."


def is_agent_status_question(value):
 if isinstance(value,dict): value=value.get("textPlain",value.get("text",value.get("message","")))
 text=parse_mindustry_text(value)["plain"].strip().casefold()
 text=re.sub(r"^\s*@?\s*(?:mali|mlogly|мали|млогли)[,!:;\s-]*","",text)
 status_verbs=r"(?:строишь|строите|делаешь|делаете|ищешь|ищете|копаешь|копаете|ставишь|ставите|размещаешь|размещаете|создаёшь|создаешь|создаёте|создаете|работаешь|работаете|занимаешься|занимаетесь|выполняешь|выполняете|продолжаешь|продолжаете|планируешь|планируете|собираешь|собираете|подключаешь|подключаете|сканируешь|сканируете|добываешь|добываете|чинишь|чините|удаляешь|удаляете|построил|построила|построили|сделал|сделала|сделали|разместил|установил|починил|удалил|скопировал|создал|добавил|поставил|переместил)"
 if re.match(r"^(?:(?:ты|вы)\s+(?:сейчас\s+|уже\s+)?"+status_verbs+r"|(?:что|где|сколько|какой|какие|почему|зачем)\s+(?:(?:ты|вы)\s+)?(?:сейчас\s+|уже\s+)?"+status_verbs+r")\b",text,re.I): return True
 return bool(re.match(r"^(?:(?:what|where|how many|which|why)\s+(?:(?:have|did|do)\s+)?you\s+(?:already\s+)?(?:built|made|placed|installed|fixed|deleted|copied|created|added)|are you\s+(?:currently\s+)?(?:building|making|placing|searching|working|doing|installing|repairing|scanning))\b",text,re.I))


def is_narrative_about_other_player(value):
 if isinstance(value,dict): value=value.get("textPlain",value.get("text",value.get("message","")))
 text=parse_mindustry_text(value)["plain"].strip().casefold()
 if re.search(r"(?:mali|mlogly|мали|млогли)",text,re.I): return False
 words=[word.strip(".,!?;:()[]{}\\\"'") for word in text.split()]
 if any(name in word for word in words for name in ("mali","mlogly","мали","млогли")): return False
 third_person=("его","её","ее","його","її","их")
 verbs=("попросил","попросив","просил","просив","попросили","попросила","сказал","говорил","говорив","хотел","хотів","решил","вирішив")
 return len(words)>=3 and words[0] in ("я","мы") and words[1] in third_person and words[2].startswith(verbs)


def move_status_question_goal_to_chat(memory, chat_pending):
 if not isinstance(memory,dict) or not isinstance(chat_pending,list): return False
 goal=memory.get("activeUserGoal")
 if not isinstance(goal,dict): return False
 goal_text=str(goal.get("text","")).strip()
 if not goal_text: return False
 if is_narrative_about_other_player(goal_text):
  memory["activeUserGoal"]={}
  memory["activeUserGoalReplayPending"]=False
  memory["activeUserGoalRetryAttempts"]=0
  memory["activeUserGoalRetryAt"]=0
  memory["gameplayRepairPending"]=None
  log("ACTIVE_GOAL_THIRD_PARTY_NARRATIVE_DROPPED text="+goal_text[:100])
  return True
 if not is_agent_status_question(goal_text): return False
 memory["activeUserGoal"]={}
 memory["activeUserGoalReplayPending"]=False
 history=memory.get("recentRequesterChat",[])
 row=next((m for m in reversed(history if isinstance(history,list) else []) if isinstance(m,dict) and _chat_plain(m.get("textPlain",m.get("text","")))==_chat_plain(goal_text)),{})
 message=dict(row) if isinstance(row,dict) else {}
 message.update({"textPlain":goal_text,"playerId":goal.get("playerId",message.get("playerId")),"playerNamePlain":str(goal.get("playerName",message.get("playerNamePlain","")))})
 message["_controllerReceivedMonotonic"]=time.monotonic()
 chat_pending.append(message)
 recovered=restore_active_goal_after_restart(memory)
 if recovered:
  log("ACTIVE_GOAL_RECOVERED_AFTER_STATUS_QUESTION text="+str(memory.get("activeUserGoal",{}).get("text",""))[:100])
 log("ACTIVE_GOAL_STATUS_QUESTION_MOVED_TO_CHAT text="+goal_text[:100])
 return True


def is_gameplay_chat(messages):
 if not isinstance(messages,list): return False
 valid_messages=[m for m in messages if isinstance(m,dict)]
 if valid_messages and all(is_social_chat_message(m) for m in valid_messages): return False
 text=" ".join(str(m.get("textPlain",m.get("text",""))) for m in valid_messages).casefold()
 if re.match(r"^\s*(?:я|мы)\s+(?:уже\s+)?(?:починил(?:а|и)?|исправил(?:а|и)?|сделал(?:а|и)?|построил(?:а|и)?)\b",text,re.I): return False
 if valid_messages and all(is_agent_status_question(m) or is_narrative_about_other_player(m) for m in valid_messages): return False
 if is_resource_inventory_question(text): return True
 if re.search(r"\b(?:мне нужен|мне нужна|мне нужны|мне нужно|хочу|нужен|нужна|нужны|надо|need|want)\b.{0,70}\b(?:титан|медь|свинец|уголь|торий|графит|бериллий|copper|lead|titanium|thorium|coal|graphite|beryllium)\b",text,re.I):
  return True
 patterns=(r"постро|строительств|поставь|установи|размести|заполн|сделай|создай|добавь|убери|удали|отмени|откат|повтори|перемест|передвин|двигай|иди к|езжай|подлет|лети к|следуй за|ко мне|атак|защит|исслед|проскан|найди|добы|бур|скваж|копай|копать|выбер|выдел|отбер|отправ|направ|командуй|конвейер|лента|мост|питан|энерг|электр|турел|башн|схем|чертеж|план|запусти|подключ|пролож|почини|исправь|поставк",r"\b(build|place|put|fill|make|create|add|remove|delete|undo|redo|move|fly|come to me|follow me|go to|attack|defend|explore|scan|find|mine|dig|select|choose|send|command|conveyor|belt|bridge|power|turret|schematic|blueprint|plan|connect|route|repair|fix)\b")
 return any(re.search(pattern,text,re.I) for pattern in patterns)

def split_requester_chat_messages(messages):
 gameplay=[]; conversation=[]
 for message in messages if isinstance(messages,list) else []:
  if not isinstance(message,dict): continue
  (gameplay if is_gameplay_chat([message]) else conversation).append(message)
 return gameplay,conversation


def should_route_requester_chat_to_main(messages, memory):
 gameplay,_=split_requester_chat_messages(messages)
 return bool(gameplay)

def _chat_plain(value):
 return " ".join(re.findall(r"[\w]+",parse_mindustry_text(value)["plain"].casefold()))

def should_replace_active_goal(previous_goal, previous_status, incoming_command):
 if is_resource_inventory_question(incoming_command): return False
 incoming_key=_chat_plain(incoming_command)
 if not incoming_key: return False
 previous_key=_chat_plain(previous_goal)
 status=str(previous_status or "pending").casefold()
 return not previous_key or status in ("completed", "done", "cancelled") or incoming_key!=previous_key

def filter_chat_turn_actions(actions, incoming_messages=None):
 if not isinstance(actions,list): return []
 incoming=[m for m in incoming_messages if isinstance(m,dict)] if isinstance(incoming_messages,list) else []
 text=" ".join(str(m.get("textPlain",m.get("text", ""))) for m in incoming).strip()
 kept=[]
 for action in actions:
  if not isinstance(action,dict) or action.get("op")!="chat.send": continue
  payload=action.get("payload",{}) if isinstance(action.get("payload"),dict) else {}
  message=str(payload.get("message",payload.get("text", ""))).strip()
  if not message: continue
  # Once the agent has spoken in this controller session, strip boilerplate self-introductions.
  if not (incoming and all(is_social_chat_message(m) for m in incoming)):
   message=re.sub(r"^(?:привет[!,. ]+)?(?:я\s+)?mali\s*[—-][^.!?]{0,180}[.!?]\s*", "", message, flags=re.I)
   message=re.sub(r"^(?:привет|здравствуй(?:те)?)[!,. ]+", "", message, flags=re.I)
   if not message: continue
   action={**action,"payload":{**payload,"message":message}}
  if message=="__MLONLY_NO_REPLY__": continue
  kept.append(action)
 return kept

def chat_reply_already_sent(message):
 key=_chat_plain(message); now=time.monotonic()
 for old,expiry in list(CHAT_REPLY_SEEN.items()):
  if expiry<=now: CHAT_REPLY_SEEN.pop(old,None)
 if not key or key in CHAT_REPLY_SEEN: return True
 return False

def remember_chat_reply(message):
 key=_chat_plain(message)
 if key: CHAT_REPLY_SEEN[key]=time.monotonic()+600.0

def should_suppress_duplicate_chat_reply(message):
 return bool(message and chat_reply_already_sent(message))

def is_unsupported_session_claim(message):
 if not isinstance(message,str): return False
 plain=parse_mindustry_text(message)["plain"].casefold()
 patterns=(r"сессия\s+(?:завершена|закончилась)", r"игрок\s+(?:отключился|отсоединился)", r"перезагрузить\s+(?:мир|игру)", r"session\s+(?:has\s+)?(?:ended|terminated)", r"player\s+(?:disconnected|left\s+the\s+server)", r"restart\s+(?:the\s+)?(?:world|game)")
 return any(re.search(pattern,plain) for pattern in patterns)

def merge_requester_chat_history(existing,incoming,limit=32):
 merged={}
 for row in list(existing or [])+list(incoming or []):
  if not isinstance(row,dict): continue
  key=str(row.get("id") or (row.get("playerId"),row.get("sequence"),row.get("time")))
  merged[key]=row
 rows=list(merged.values())
 # Chat sequence restarts with each Mindustry/mod session. Sorting by sequence
 # interleaves old sessions and scrambles the actual conversation chronology.
 # Timestamp is globally monotonic for persisted messages; sequence is only a tie-breaker.
 rows.sort(key=lambda m:(int(m.get("time",0) or 0),int(m.get("sequence",0) or 0)))
 return rows[-max(1,int(limit)):]

def normalize_chat_messages(items):
 normalized=[]
 for item in items if isinstance(items,list) else []:
  if not isinstance(item,dict): continue
  if isinstance(item.get("event"),dict): data=item["event"]
  else: data=item.get("data") if isinstance(item.get("data"),dict) else item
  nested=data.get("messages")
  if isinstance(nested,list): normalized.extend(normalize_chat_messages(nested)); continue
  if isinstance(data.get("message"),dict): data=data["message"]
  text_value=data.get("text",data.get("message",data.get("content")))
  if text_value is None: continue
  row={k:data.get(k) for k in ("id","sequence","time","playerId","playerName","team","teamId","text","isAdmin") if data.get(k) is not None}
  parsed=parse_mindustry_text(row.get("text", "")); row["textRaw"]=parsed["raw"]; row["textPlain"]=parsed["plain"]; row["textSegments"]=parsed["segments"]
  name=parse_mindustry_text(row.get("playerName", "")); row["playerNamePlain"]=name["plain"]; row["playerNameSegments"]=name["segments"]
  normalized.append(row)
 return normalized

def filter_requester_chat_messages(messages, memory=None):
 # Every sender is treated equally. This helper only drops malformed/empty messages.
 return [m for m in messages if isinstance(m,dict) and str(m.get("textPlain",m.get("text",""))).strip()]

def recover_pending_chat(memory):
 # Chat is intentionally volatile: never replay old messages after restart.
 memory.pop("recentChat", None); memory.pop("pendingChat", None)
 return []

def append_chat_messages(memory, items):
 global CHAT_SEEN,CHAT_STREAM_GENERATION
 memory.pop("recentChat", None); memory.pop("pendingChat", None)
 added=[]; now=time.monotonic()
 # snapshot and event-feed expose the same chat row with different envelope IDs/timestamps.
 # Deduplicate on stable message IDs when present and on sender+normalized body across transports.
 for key,expires in list(CHAT_SEEN.items()):
  if expires<=now: CHAT_SEEN.pop(key,None)
 normalized_items=normalize_chat_messages(items)
 # Message sequence is scoped to the current AgentApiV1/chat-history epoch and
 # resets when the mod/server process restarts. Persist stable IDs across
 # controller restarts; never compare a new epoch's sequence to an old cursor.
 processed_ids=memory.get("lastProcessedChatIds",[])
 processed_ids=[str(value) for value in processed_ids if value is not None][-256:] if isinstance(processed_ids,list) else []
 processed_id_set=set(processed_ids)
 processed_fingerprints=memory.get("lastProcessedChatFingerprints",[])
 processed_fingerprints=[str(value) for value in processed_fingerprints if value][-512:] if isinstance(processed_fingerprints,list) else []
 processed_fingerprint_set=set(processed_fingerprints)
 new_ids=[]; new_fingerprints=[]
 max_sequence=0
 for message in normalized_items:
  message_id=message.get("id")
  if message_id is not None:
   message_id=str(message_id)
   if message_id in processed_id_set: continue
  sequence=message.get("sequence")
  if isinstance(sequence,int): max_sequence=max(max_sequence,sequence)
  sender_identity=str(message.get("playerId",message.get("playerNamePlain",message.get("playerName", ""))))
  body_identity=" ".join(str(message.get("textPlain",message.get("text", ""))).split()).casefold()
  fingerprint=None
  if isinstance(sequence,int) and message.get("time") is not None:
   fingerprint=json.dumps([sequence,str(message.get("time")),sender_identity,body_identity],ensure_ascii=False,separators=(",",":"))
   if fingerprint in processed_fingerprint_set: continue
  sender=str(message.get("playerNamePlain",message.get("playerName", ""))).strip().casefold()
  sender_key="".join(ch for ch in sender if ch.isalnum())
  agent_key="".join(ch for ch in AGENT_PLAYER_NAME.casefold() if ch.isalnum())
  if sender in ("agent api","agent-api","api") or (agent_key and agent_key in sender_key):
   log_classified("CHAT_SELF_ECHO_DROPPED","sender="+sender[:48],interval=30); continue
  body=" ".join(str(message.get("textPlain",message.get("text",""))).split()).casefold()
  if not body: continue
  if CHAT_REPLY_SEEN.get(_chat_plain(body),0)>now:
   log_classified("CHAT_OUTBOUND_ECHO_DROPPED","body="+body[:72],interval=30); continue
  aliases=[]
  if message_id is not None: aliases.append("id:"+str(message_id))
  if message.get("playerId") is not None:
   aliases.append("player-body:"+str(message.get("playerId"))+":"+body)
  aliases.append("body:"+sender+":"+body)
  if any(CHAT_SEEN.get(key,0)>now for key in aliases): continue
  for key in aliases:
   ttl=CHAT_ID_DEDUPE_WINDOW if key.startswith(("id:","sequence:")) else CHAT_DEDUPE_WINDOW
   CHAT_SEEN[key]=now+ttl
  if message_id is not None:
   processed_id_set.add(message_id); new_ids.append(message_id)
  if fingerprint is not None:
   processed_fingerprint_set.add(fingerprint); new_fingerprints.append(fingerprint)
  message["_controllerReceivedMonotonic"]=now; added.append(message)
 if new_ids:
  memory["lastProcessedChatIds"]=(processed_ids+new_ids)[-256:]
 if new_fingerprints:
  memory["lastProcessedChatFingerprints"]=(processed_fingerprints+new_fingerprints)[-512:]
 if max_sequence:
  memory["lastProcessedChatSequence"]=max_sequence
 if len(CHAT_SEEN)>8192:
  CHAT_SEEN={key:expires for key,expires in CHAT_SEEN.items() if expires>now}
 if added:
  CHAT_STREAM_GENERATION+=1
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

def unwrap_fast_worker_action(action):
 if not isinstance(action,dict) or action.get("op")!="worker.register": return action
 wrapper=action.get("payload",{}) if isinstance(action.get("payload"),dict) else {}
 if wrapper.get("id")!="fast-command" or not isinstance(wrapper.get("task"),str): return action
 try:
  nested=json.loads(wrapper["task"])
  return nested if isinstance(nested,dict) and isinstance(nested.get("payload",{}),dict) else action
 except (ValueError,TypeError):
  return action

def filter_gameplay_chat_replies(actions, incoming_messages=None):
 return [a for a in actions if isinstance(a,dict) and a.get("op")=="chat.send"] if isinstance(actions,list) else []


def reject_model_telemetry_actions(actions, label="main"):
 return actions

def prevent_readonly_loop(actions, context=None, memory=None):
 return actions


def deterministic_mining_action(context):
 messages=context.get("chat",[]) if isinstance(context,dict) else []
 text=" ".join(str(m.get("textPlain",m.get("text",""))) for m in messages if isinstance(m,dict)).casefold()
 if not re.search(r"копай|копать|добывай|добудь|mine|dig",text,re.I): return None
 ore_aliases=(("свинец","lead"),("lead","lead"),("медь","copper"),("copper","copper"),("титан","titanium"),("titanium","titanium"),("торий","thorium"),("thorium","thorium"),("уголь","coal"),("coal","coal"),("графит","graphite"),("graphite","graphite"),("песок","sand"),("sand","sand"),("бериллий","beryllium"),("beryllium","beryllium"),("лом","scrap"),("scrap","scrap"))
 ore=next((item for token,item in ore_aliases if re.search(re.escape(token),text,re.I)),None)
 if not ore: return None
 players=context.get("players",{}).get("players",[]) if isinstance(context.get("players",{}),dict) else []
 agent=next((p for p in players if is_agent_player(p)),None)
 if not isinstance(agent,dict): return None
 cores=[c for c in context.get("coreLocations",[]) if isinstance(c,dict) and c.get("teamId")==agent.get("team") and isinstance(c.get("x"),int) and isinstance(c.get("y"),int)]
 if not cores: return None
 px=float(agent.get("x",cores[0]["x"]*8+4))/8.0
 py=float(agent.get("y",cores[0]["y"]*8+4))/8.0
 core=min(cores,key=lambda c:(c["x"]-px)**2+(c["y"]-py)**2)
 world=context.get("worldInfo",{}) if isinstance(context.get("worldInfo"),dict) else {}; width=int(world.get("width") or WORLD_WIDTH or 350); height=int(world.get("height") or WORLD_HEIGHT or 350); radius=32
 payload={"x1":max(0,core["x"]-radius),"y1":max(0,core["y"]-radius),"x2":min(width-1,core["x"]+radius),"y2":min(height-1,core["y"]+radius),"output":{"x":core["x"],"y":core["y"]},"ore":ore,"maxDrills":1}
 log("GAMEPLAY_DETERMINISTIC_MINING ore="+ore+" area="+str(payload["x1"])+","+str(payload["y1"])+":"+str(payload["x2"])+","+str(payload["y2"])+" core="+str(core["x"])+","+str(core["y"]))
 return {"op":"game.autodrill","payload":payload}

def deterministic_defense_action(context):
 memory=context.get("memory",{}) if isinstance(context.get("memory"),dict) else {}
 goal=gameplay_goal_text(memory,context.get("chat",[])).casefold()
 if not re.search(r"защит|defen[cs]|turret",goal,re.I): return None
 if memory.get("defenseDuoBuilt"):
  log("GAMEPLAY_DEFENSE_SKIP reason=duo_turrets_already_verified")
  return None
 queue=context.get("buildQueue",{}) if isinstance(context.get("buildQueue"),dict) else {}
 queued=queue.get("plans",[]) if isinstance(queue.get("plans"),list) else []
 if any(isinstance(p,dict) and str(p.get("type","")).casefold() in ("duo","scatter","hail","arc","lancer","cyclone","swarmer") for p in queued):
  log("GAMEPLAY_DEFENSE_SKIP reason=turret_already_queued")
  return None
 players=context.get("players",{}).get("players",[]) if isinstance(context.get("players",{}),dict) else []
 agent=next((p for p in players if is_agent_player(p)),None)
 if not isinstance(agent,dict): return None
 cores=[c for c in context.get("coreLocations",[]) if isinstance(c,dict) and c.get("teamId")==agent.get("team") and isinstance(c.get("x"),int) and isinstance(c.get("y"),int)]
 if not cores: return None
 px=float(agent.get("x",cores[0]["x"]*8+4))/8.0; py=float(agent.get("y",cores[0]["y"]*8+4))/8.0
 core=min(cores,key=lambda c:(c["x"]-px)**2+(c["y"]-py)**2)
 offsets=[(-8,0),(0,8),(-8,-8),(8,8),(-16,0),(0,16),(16,0),(0,-16)]
 candidates=[]
 for dx,dy in offsets:
  x=core["x"]+dx; y=core["y"]+dy
  if 0<=x<(WORLD_WIDTH or 350) and 0<=y<(WORLD_HEIGHT or 350):
   candidates.append({"x":x,"y":y,"type":"duo"})
 if not candidates: return None
 command="raw build.queue.preview "+json.dumps({"plans":candidates},separators=(",",":"))
 rows=tty([command])
 payload=rows[0].get("payload",{}) if rows and isinstance(rows[0],dict) else {}
 valid=payload.get("valid",[]) if isinstance(payload,dict) else []
 if not isinstance(valid,list) or len(valid)<2:
  log("GAMEPLAY_DEFENSE_BLOCKED reason=no_two_preview_valid_duo candidates="+str(len(candidates)))
  return None
 selected=[{"x":p.get("x"),"y":p.get("y"),"type":"duo"} for p in valid[:2] if isinstance(p,dict)]
 if len(selected)<2: return None
 log("GAMEPLAY_DETERMINISTIC_DEFENSE plans="+json.dumps(selected,separators=(",",":")))
 return {"op":"build.queue.add","payload":{"plans":selected}}

def blocking_model_action(action_results):
 if not isinstance(action_results,list): return None
 successful_query=any(isinstance(row,dict) and row.get("status")=="ok" and row.get("op") in READ_ONLY_OPERATIONS for row in action_results)
 for row in action_results:
  if not isinstance(row,dict) or row.get("status")!="error": continue
  error=row.get("error",{}) if isinstance(row.get("error"),dict) else {}
  if error.get("code")=="REQUESTER_ANCHOR_MISMATCH" and successful_query: continue
  return row
 return None


def requester_relative_build_goal(goal_text):
 text=parse_mindustry_text(goal_text)["plain"].casefold()
 return bool(re.search(r"(?:около\s+меня|рядом\s+со\s+мной|возле\s+меня|у\s+меня|на\s+моем\s+месте|на\s+моём\s+месте|где\s+(?:нахожусь|стою)\s+я|near\s+me|around\s+me|next\s+to\s+me|where\s+i\s+am|at\s+my\s+position)",text,re.I))


def requester_relative_action_within_anchor(op, payload, task_anchor, goal_text):
 if not requester_relative_build_goal(goal_text): return True
 if not isinstance(task_anchor,dict) or task_anchor.get("stale") is True: return False
 ax=task_anchor.get("x"); ay=task_anchor.get("y")
 if not isinstance(ax,int) or not isinstance(ay,int): return False
 radius=task_anchor.get("radius",20)
 if not isinstance(radius,int) or radius<1: radius=20
 def near(x,y):
  return isinstance(x,int) and isinstance(y,int) and abs(x-ax)<=radius and abs(y-ay)<=radius
 if op=="world.query.blocksInRadius":
  return near(payload.get("x"),payload.get("y")) and isinstance(payload.get("radius"),int) and 1<=payload["radius"]<=min(32,radius)
 if op=="world.query.blocksInRect":
  start=payload.get("start",{}); end=payload.get("end",{})
  return isinstance(start,dict) and isinstance(end,dict) and near(start.get("x"),start.get("y")) and near(end.get("x"),end.get("y"))
 if op=="build.queue.add":
  plans=payload.get("plans",[])
  return isinstance(plans,list) and bool(plans) and all(isinstance(row,dict) and near(row.get("x"),row.get("y")) for row in plans)
 return True


def gameplay_action_is_progress(action):
 target=unwrap_fast_worker_action(action)
 if not isinstance(target,dict): return False
 op=target.get("op")
 if op=="worker.register":
  payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
  try:
   command=json.loads(str(payload.get("task", "{}")))
  except (TypeError, ValueError):
   return False
  if not isinstance(command,dict): return False
  op=command.get("op")
  if op not in FAST_WORKER_DELEGATED_OPS: return False
  # A delegated read/search is a valid task step, but a worker-control wrapper
  # itself is never evidence that the user's goal advanced.
  return op in FAST_WORKER_DELEGATED_OPS
 if op in ("worker.list","worker.status","player.list","resources.core","resources.all","world.info","plan.list","build.queue.status","build.queue.list"):
  return False
 return op in ("world.query.tile","world.query.blocksInRadius","world.query.blocksInRect","build.queue.add","game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicSearch","game.schematicPlace","game.undo","game.redo","world.edit.destroy","world.edit.select","world.edit.selectionDelete","world.edit.commit","build.queue.remove","build.queue.clear","player.moveTo")

def suppress_repeated_read_only_action(actions, previous_actions, has_fresh_input=False, previous_query_failed=False, previous_query_succeeded=False):
 if not isinstance(actions,list) or not actions or has_fresh_input or not isinstance(previous_actions,list) or not previous_actions: return actions
 previous_signatures=set()
 for previous in previous_actions:
  if not isinstance(previous,dict) or previous.get("op") not in READ_ONLY_OPERATIONS: continue
  payload=previous.get("payload",{}) if isinstance(previous.get("payload"),dict) else {}
  normalized=normalize_action_payload(previous.get("op"),payload)
  signature_payload=normalized if normalized else payload
  previous_signatures.add((previous.get("op"),json.dumps(signature_payload,sort_keys=True,ensure_ascii=False,separators=(",",":"))))
 repeated=[]; filtered=[]
 for action in actions:
  if not isinstance(action,dict) or action.get("op") not in READ_ONLY_OPERATIONS:
   filtered.append(action); continue
  payload=action.get("payload",{}) if isinstance(action.get("payload"),dict) else {}
  normalized=normalize_action_payload(action.get("op"),payload)
  signature_payload=normalized if normalized else payload
  signature=(action.get("op"),json.dumps(signature_payload,sort_keys=True,ensure_ascii=False,separators=(",",":")))
  if signature in previous_signatures: repeated.append(str(action.get("op")))
  else: filtered.append(action)
 if not repeated:
  if previous_query_failed and not previous_query_succeeded:
   return [action for action in actions if isinstance(action,dict) and action.get("op") in READ_ONLY_OPERATIONS]
  return actions
 if previous_query_failed and not previous_query_succeeded:
  return [action for action in filtered if isinstance(action,dict) and action.get("op") in READ_ONLY_OPERATIONS]
 if not previous_query_succeeded: return actions
 return filtered


def gameplay_goal_text(memory, incoming_messages=None):
 incoming=[str(m.get("textPlain",m.get("text",""))) for m in incoming_messages if isinstance(m,dict)] if isinstance(incoming_messages,list) else []
 active=str(memory.get("activeUserGoal",{}).get("text","")) if isinstance(memory,dict) and isinstance(memory.get("activeUserGoal"),dict) else ""
 if incoming or active:
  return " ".join(incoming+[active])
 return " ".join(str(memory.get(k,"")) for k in ("summary","nextStep","lastReason","openTasks")) if isinstance(memory,dict) else ""

def active_user_goal_prompt(memory):
 goal=memory.get("activeUserGoal",{}) if isinstance(memory,dict) else {}
 if not isinstance(goal,dict): return ""
 status=str(goal.get("status","pending")).casefold()
 text=str(goal.get("text","")).strip()
 if not text or is_social_chat_message(text) or is_narrative_about_other_player(text) or status not in ("pending","in_progress","blocked"): return ""
 return "Continue executing the requester's explicit active assignment: "+text+". This assignment has priority even if an earlier attempt marked it blocked. Re-check the live world and retry only after a fresh preview/state read; do not switch to unrelated maintenance. Never repeat a schematic search for a native single block. "

def active_plan_requested(plan_state, memory, incoming_messages=None):
 active=plan_state.get("active") if isinstance(plan_state,dict) else None
 if isinstance(active,dict): active=active.get("name") or active.get("id")
 active=str(active or "").strip()
 if not active: return False
 goal=gameplay_goal_text(memory,incoming_messages)
 return bool(re.search(r"active plan|selected plan|активн(?:ый|ого) план|выбранн(?:ый|ого) план",goal,re.I) or active.casefold() in goal.casefold())


def reject_malformed_build_queue_actions(actions, label="single-agent", memory=None):
 if not isinstance(actions,list): return actions
 kept=[]
 for action in actions:
  target=unwrap_fast_worker_action(action)
  if not isinstance(target,dict) or target.get("op")!="build.queue.add":
   kept.append(action); continue
  payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
  plans=payload.get("plans")
  if isinstance(plans,list) and plans:
   kept.append(action); continue
  reason="BUILD_QUEUE_INVALID: build.queue.add requires a non-empty plans array with explicit tile coordinates and block types; planName/targetType alone is not a construction order."
  if isinstance(memory,dict):
   memory["actionErrors"]=[e for e in memory.get("actionErrors",[]) if not (isinstance(e,dict) and e.get("op")=="build.queue.add" and (e.get("error",{}) or {}).get("code")=="BUILD_QUEUE_INVALID")]
  validation_error={"code":"BUILD_QUEUE_INVALID","message":"payload.plans is required and must be a non-empty array; each plan needs explicit tile x, y and block type.","details":{"receivedKeys":sorted(payload.keys())}}
  feedback_error={"op":"build.queue.add","label":str(label),"payload":payload,"error":validation_error,"localReason":"BUILD_QUEUE_INVALID: model emitted build.queue.add without payload.plans; correct the JSON shape and preserve the requested operation."}
  with FEEDBACK_LOCK:
   feedback=load_json(FEEDBACK_FILE,{"actionErrors":[],"recentScans":[]})
   errors=feedback.setdefault("actionErrors",[]); errors.append(feedback_error); del errors[:-8]
   save_json(FEEDBACK_FILE,feedback)
  metric_add("blocked")
  log("BUILD_QUEUE_REJECTED_MISSING_PLANS wrapped="+str(target is not action)+" keys="+",".join(sorted(payload.keys())))
 return kept

def deterministic_plan_delete_action(context, incoming_messages=None):
 messages=incoming_messages if isinstance(incoming_messages,list) else []
 text=" ".join(str(m.get("textPlain",m.get("text",""))) for m in messages if isinstance(m,dict)).casefold()
 if not text or not re.search(r"\b(?:удали|удалить|удалите|очисти|удаление|delete|remove|clear)\b",text): return None
 if not re.search(r"\b(?:план|планы|plan|plans)\b",text): return None
 plans=context.get("plans",{}) if isinstance(context,dict) else {}
 rows=plans.get("plans",[]) if isinstance(plans,dict) else []
 for row in rows if isinstance(rows,list) else []:
  if not isinstance(row,dict): continue
  name=str(row.get("name"," ")).strip()
  if name and name.casefold() in text:
   return {"op":"plan.delete","payload":{"name":name}}
 return None

def reject_invalid_plan_delete_actions(actions, context, memory, label="single-agent"):
 plans=context.get("plans",{}) if isinstance(context,dict) else {}
 available={str(x.get("name")) for x in plans.get("plans",[]) if isinstance(x,dict) and x.get("name")} if isinstance(plans,dict) else set()
 if not actions: return actions
 target=actions[0]
 if not isinstance(target,dict) or target.get("op")!="plan.delete": return actions
 payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
 name=str(payload.get("name","")).strip()
 if not name or name not in available:
  log("PLAN_DELETE_REJECTED name="+(name[:80] or "<missing>")+" reason=not_in_live_plan_store")
  metric_add("blocked")
  if isinstance(memory,dict):
   memory["lastReason"]="Rejected phantom plan.delete: no exact live plan name. Do not retry plan operations; choose a current world action instead."
   memory["planDeleteRejected"]={"name":name[:80],"reason":"not_in_live_plan_store","turn":memory.get("turn",0)}
  return []
 return [{"op":"plan.delete","payload":{"name":name}}]

def reject_unrequested_plan_restore_actions(actions, memory, label="single-agent", incoming_messages=None):
 if not isinstance(actions,list): return actions
 goal=gameplay_goal_text(memory,incoming_messages).casefold()
 kept=[]
 for action in actions:
  target=unwrap_fast_worker_action(action)
  if not isinstance(target,dict) or target.get("op")!="plan.restore":
   kept.append(action); continue
  payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
  name=str(payload.get("name","")).strip()
  explicitly_requested=bool(name and name.casefold() in goal and re.search(r"restore|восстанови|верни|загрузи схему|план",goal,re.I))
  malformed=bool(payload.get("status")=="error" or payload.get("message"))
  if explicitly_requested and not malformed:
   kept.append(action); continue
  reason="PLAN_RESTORE_NOT_REQUESTED: plan.restore is allowed only when the requester explicitly requests this exact plan; a selected plan is not a build order."
  if isinstance(memory,dict):
   memory["actionErrors"]=[e for e in memory.get("actionErrors",[]) if not (isinstance(e,dict) and e.get("op")=="plan.restore")]
   if memory.get("activeUserGoal"):
    goal_text=gameplay_goal_text(memory,incoming_messages)
    memory["summary"]="Requester gameplay command: "+goal_text[:240]
    memory["nextStep"]="Ignore stale selected plans. Continue the active requester goal using verified world actions."
    memory["lastReason"]=""
    memory["blockedGoal"]=None
  metric_add("blocked")
  log("PLAN_RESTORE_REJECTED plan="+name[:80]+" explicitly_requested="+str(explicitly_requested))
 return kept

def reject_goal_misaligned_builds(actions, memory, label="single-agent", incoming_messages=None):
 if not isinstance(actions,list) or not isinstance(memory,dict): return actions
 goal=gameplay_goal_text(memory,incoming_messages)
 if not re.search(r"thorium|reactor|торий|реактор",goal,re.I): return actions
 destructive=bool(re.search(r"удал|слом|разруш|снес|убер|уничтож|delete|remove|break|destroy|demolish",goal,re.I))
 if destructive:
  kept=[]
  for action in actions:
   target=unwrap_fast_worker_action(action)
   if isinstance(target,dict) and target.get("op") in ("build.queue.add","game.fillArea","game.schematicPlace","game.autodrill"):
    payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
    reason="GOAL_VERB_MISMATCH: destructive reactor request cannot be converted into a build or mining action."
    remember_action_error(target.get("op"),payload,{"error":{"code":"GOAL_VERB_MISMATCH","message":reason,"retryable":False}},label,reason,{"goal":goal[:180]})
    log("GOAL_BUILD_REJECTED label="+str(label)+" op="+str(target.get("op"))+" reason=destructive_intent")
    continue
   kept.append(action)
  return kept
 kept=[]
 for action in actions:
  target=unwrap_fast_worker_action(action)
  if not isinstance(target,dict) or target.get("op") not in ("build.queue.add","game.autodrill","game.schematicSearch","game.schematicPlace"):
   kept.append(action); continue
  op=target.get("op"); payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
  plans=payload.get("plans",[]) if isinstance(payload.get("plans"),list) else []
  bad=[]
  if op=="build.queue.add":
   bad=[plan for plan in plans if not isinstance(plan,dict) or plan.get("type")!="thorium-reactor"]
   if len(plans)!=1: bad=bad or [{"type":"invalid-plan-count"}]
  else:
   bad=[{"type":op,"reason":"thorium-reactor is one native 3x3 block, not a schematic or drill"}]
  if not bad:
   kept.append(action); continue
  reason="WORKER_GOAL_MISMATCH: build exactly one native thorium-reactor block with one preview-validated build.queue.add; no drills or schematics."
  remember_action_error(op,payload,{"error":{"code":"WORKER_GOAL_MISMATCH","message":reason,"retryable":False}},label,reason,{"goal":goal[:180]})
  memory["blockedGoal"]={"status":"BLOCKED","goal":goal[:180],"reason":reason,"at":int(time.time())}
  memory["lastReason"]=reason
  memory["nextStep"]="Preview one native thorium-reactor block (3x3) and queue exactly one build.queue.add."
  log("GOAL_BUILD_REJECTED label="+str(label)+" op="+str(op)+" reason=native_single_block")
 return kept

def deterministic_thorium_reactor_build_action(context, memory, actions=None):
 """Queue the single thorium-reactor block directly; it is not a schematic."""
 goal=worker_requester_metadata(context.get("goal","")).get("textPlain","") if isinstance(context,dict) else ""
 goal=goal or gameplay_goal_text(memory,context.get("chat",[]) if isinstance(context,dict) else [])
 if not re.search(r"thorium|reactor|торий|реактор",goal,re.I): return None
 if re.search(r"удал|слом|разруш|снес|убер|уничтож|delete|remove|break|destroy|demolish",goal,re.I):
  log("THORIUM_REACTOR_BUILD_FALLBACK_SUPPRESSED reason=destructive_goal")
  return None
 if not re.search(r"построй|поставь|строй|создай|возвед|build|place|construct|make",goal,re.I):
  log("THORIUM_REACTOR_BUILD_FALLBACK_SUPPRESSED reason=no_explicit_build_verb")
  return None
 for action in actions if isinstance(actions,list) else []:
  target=unwrap_fast_worker_action(action)
  if isinstance(target,dict) and target.get("op")=="build.queue.add":
   plans=target.get("payload",{}).get("plans",[]) if isinstance(target.get("payload"),dict) else []
   if any(isinstance(plan,dict) and plan.get("type")=="thorium-reactor" for plan in plans): return None
 players=context.get("players",{}).get("players",[]) if isinstance(context.get("players"),dict) else []
 agent=context.get("agentPlayer") if isinstance(context.get("agentPlayer"),dict) else next((player for player in players if is_agent_player(player)),None)
 instruction=str(goal).casefold()
 at_requester=bool(re.search(r"на\s+этом\s+месте|здесь|прямо\s+здесь|в\s+этой\s+точке|at\s+this\s+spot|here",instruction))
 requester=context.get("requesterPlayer",{}) if isinstance(context.get("requesterPlayer"),dict) else {}
 anchor=requester if at_requester else agent
 if not isinstance(anchor,dict) or not isinstance(anchor.get("x"),(int,float)) or not isinstance(anchor.get("y"),(int,float)):
  log("THORIUM_REACTOR_BLOCKED reason="+("requester_position_missing" if at_requester else "agent_player_missing"))
  return None
 px=int(float(anchor["x"])/8); py=int(float(anchor["y"])/8)
 if at_requester: log("THORIUM_REACTOR_ANCHOR requester_id="+str(anchor.get("id"))+" tile="+str(px)+","+str(py))
 world=context.get("worldInfo",{}) if isinstance(context.get("worldInfo"),dict) else {}; width=int(world.get("width") or WORLD_WIDTH or 350); height=int(world.get("height") or WORLD_HEIGHT or 350)
 queued=context.get("buildQueue",{}) if isinstance(context.get("buildQueue"),dict) else {}
 building=context.get("building",{}) if isinstance(context.get("building"),dict) else {}
 existing=queued.get("plans",[]) if isinstance(queued.get("plans"),list) else []
 active=building.get("activePlan") if isinstance(building.get("activePlan"),dict) else {}
 if active.get("type")=="thorium-reactor" or any(isinstance(plan,dict) and plan.get("type")=="thorium-reactor" for plan in existing):
  log("THORIUM_REACTOR_SKIP reason=already_queued")
  return None
 for dx,dy in [(0,0),(3,0),(-3,0),(0,3),(0,-3),(4,4),(-4,4),(4,-4),(-4,-4),(6,0),(-6,0),(0,6),(0,-6)]:
  x,y=px+dx,py+dy
  if x<0 or y<0 or x+2>=width or y+2>=height: continue
  plan={"x":x,"y":y,"type":"thorium-reactor","rotation":0}
  rows=tty(["raw build.queue.preview "+json.dumps({"plans":[plan]},separators=(",",":"))])
  row=rows[0] if rows and isinstance(rows[0],dict) else {}
  payload=row.get("payload",{}) if isinstance(row.get("payload"),dict) else {}
  valid=payload.get("valid",[]) if isinstance(payload.get("valid"),list) else []
  if row.get("status")!="ok" or not valid: continue
  selected=valid[0]
  result={"op":"build.queue.add","payload":{"plans":[{"x":selected.get("x",x),"y":selected.get("y",y),"type":"thorium-reactor","rotation":0}],"mode":"append"}}
  log("THORIUM_REACTOR_DIRECT_BUILD x="+str(x)+" y="+str(y)+" footprint=3x3 schematic=false")
  return result
 log("THORIUM_REACTOR_BLOCKED reason=no_preview_valid_3x3_tile_near_builder")
 return None


def reject_goal_misaligned_actions(actions, memory, label="single-agent", incoming_messages=None):
 if not isinstance(actions,list) or not isinstance(memory,dict): return actions
 goal=gameplay_goal_text(memory,incoming_messages)
 if not re.search(r"thorium|reactor|торий|реактор",goal,re.I) or re.search(r"unit task|unit control|defend|attack|escort|control units",goal,re.I): return actions
 kept=[]
 for action in actions:
  target=unwrap_fast_worker_action(action)
  if not isinstance(target,dict):
   kept.append(action); continue
  op=target.get("op")
  if op not in ("player.moveTo","player.possess","player.unpossess","unit.command","unit.control","unit.controlMultiple"):
   kept.append(action); continue
  payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
  reason="WORKER_GOAL_MISMATCH: incoming thorium-reactor goal has no unit/player-control subtask; suppress unrelated movement/control."
  remember_action_error(op,payload,{"error":{"code":"WORKER_GOAL_MISMATCH","message":reason,"retryable":False}},label,reason,{"goal":goal[:180]})
  log("GOAL_ACTION_REJECTED op="+str(op)+" reason=unrelated_to_thorium_reactor_goal wrapped="+str(target is not action))
 return kept

def apply_thorium_schematic_search_report(memory, reports):
 # Old reports cannot block a native single-block thorium reactor goal.
 return False

def clear_recovered_bounds_block(memory, width, height):
 if not isinstance(memory,dict): return False
 blocked=memory.get("blockedGoal",{}) if isinstance(memory.get("blockedGoal"),dict) else {}
 coord=blocked.get("coordinate",{}) if isinstance(blocked.get("coordinate"),dict) else {}
 reason=str(blocked.get("reason","")).casefold()
 is_bounds_error="out of bounds" in reason or blocked.get("code")=="WORLD_COORDINATE_OUT_OF_BOUNDS"
 if not is_bounds_error or not (isinstance(coord.get("x"),int) and isinstance(coord.get("y"),int) and 0<=coord["x"]<width and 0<=coord["y"]<height):
  return False
 memory.pop("blockedGoal",None)
 memory["nextStep"]="Continue the active production request; the previously rejected out-of-bounds coordinate is valid on the current map."
 memory["lastReason"]="Map bounds refreshed from live world.info; the prior out-of-bounds diagnosis is now stale."
 memory["summary"]="Live world bounds refreshed to "+str(width)+"x"+str(height)+"; resume the active production task without repeating the stale bounds scan."
 log("GOAL_BOUNDS_BLOCK_CLEARED_LIVE_TILE_OK x="+str(coord["x"])+" y="+str(coord["y"])+" width="+str(width)+" height="+str(height))
 return True

def mark_out_of_bounds_goal(memory):
 global WORLD_WIDTH,WORLD_HEIGHT
 if not isinstance(memory,dict): return False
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
  target=unwrap_fast_worker_action(action)
  if not isinstance(target,dict):
   kept.append(action); continue
  op=target.get("op"); payload=target.get("payload",{}) if isinstance(target.get("payload"),dict) else {}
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
  elif op=="game.schematicPlace":
   x,y=payload.get("x"),payload.get("y")
   if isinstance(x,int) and isinstance(y,int) and not (0<=x<WORLD_WIDTH and 0<=y<WORLD_HEIGHT): invalid=[{"x":x,"y":y}]
  if not invalid:
   kept.append(action); continue
  reason="WORLD_COORDINATE_OUT_OF_BOUNDS: "+json.dumps({"invalid":invalid,"worldWidth":WORLD_WIDTH,"worldHeight":WORLD_HEIGHT},separators=(",",":"))
  remember_action_error(op,payload,{"error":{"code":"WORLD_COORDINATE_OUT_OF_BOUNDS","message":reason,"details":{"worldWidth":WORLD_WIDTH,"worldHeight":WORLD_HEIGHT},"retryable":False}},label,reason)
  metric_add("blocked")
  log("ACTION_BLOCKED_OUT_OF_BOUNDS op="+str(op)+" wrapped="+str(target is not action)+" "+reason[:300])
 return kept

def main():
 global API_UNREACHABLE,API_RETRY_AT,snapshot_cursor,PLAYER_UNAVAILABLE_LOGGED,WORLD_WIDTH,WORLD_HEIGHT
 ROOT.mkdir(parents=True,exist_ok=True); STOP.unlink(missing_ok=True); PID.write_text(str(os.getpid()))
 # Bounds are never restored from stale feedback: validate coordinates against the live world tile API.
 last_snapshot=0; last_state=0; last_full_state_refresh=0.0; last_build_readback=0; last_team_blocks_at=0.0; last_team_blocks=[]; last_team_block_state={}; last_team_block_alerts=[]; enemy_alert_until=0.0; last_state_payload={}; failures=0; inference_executor=concurrent.futures.ThreadPoolExecutor(max_workers=1,thread_name_prefix="mlogly-planner"); inference_future=None; worker_executor=concurrent.futures.ThreadPoolExecutor(max_workers=1,thread_name_prefix="mlogly-worker"); worker_future=None; worker_pending=[]; worker_active_task=None; chat_executor=concurrent.futures.ThreadPoolExecutor(max_workers=1,thread_name_prefix="mlogly-chat"); chat_future=None; chat_context=None; last_idle_maintenance_at=0.0; idle_maintenance_pending=False; chat_pending=[]; chat_batch=[]; main_chat_pending=[]; main_chat_batch=[]; chat_submitted_at=0.0; CHAT_SEEN.clear(); CHAT_REPLY_SEEN.clear(); pending_context=None; force_main=False; initial_inference_pending=False; state_refresh_requested=True; memory=load_json(MEMORY_FILE,{"summary":"Fresh start","openTasks":[],"nextStep":"Wait for an explicit task","recentEvents":[],"pendingEvents":[],"turn":0}); recover_pending_chat(memory)
 for legacy_key in list(memory):
  if str(legacy_key).casefold().startswith("owner") or legacy_key=="recentOwnerChat":
   memory.pop(legacy_key,None)
 memory.pop("requesterPlayerLastSeenPosition",None)
 reset_goal_execution_context(memory)
 active_goal_restored=restore_active_goal_after_restart(memory)
 if move_status_question_goal_to_chat(memory,chat_pending):
  active_goal_restored=bool(isinstance(memory.get("activeUserGoal"),dict) and str(memory["activeUserGoal"].get("text","")).strip() and memory.get("activeUserGoalReplayPending"))
 memory["recentGameplayChat"]=[]
 memory["recentConversationChat"]=[]
 memory["pendingEvents"]=[]
 if active_goal_restored:
  force_main=True
  state_refresh_requested=True
 memory["requesterRelativeTaskConfirmed"]=False
 mark_out_of_bounds_goal(memory)
 if memory.get("gameplayRepairPromptRevision")!="20261224-delete-context-v3":
  memory["gameplayActionRepairAttempts"]=0
  memory["gameplayRepairPromptRevision"]="20261224-delete-context-v2"
 if active_goal_restored and isinstance(memory.get("activeUserGoal"),dict) and str(memory["activeUserGoal"].get("text","")).strip():
  memory["activeUserGoal"]["status"]="pending"
  memory["activeUserGoalReplayPending"]=True
  log("ACTIVE_GAMEPLAY_GOAL_QUEUED_FOR_MODEL_REPLAY text="+str(memory["activeUserGoal"].get("text",""))[:120])
 memory.pop("plannedTask",None)
 stale_plan_loop=any(token in (str(memory.get(k,""))).casefold() for k in ("summary","lastReason","nextStep") for token in ("invalid_payload", "plan_1", "plan.delete", "deleting plan", "failed to delete a plan"))
 if stale_plan_loop:
  memory["summary"]="No active requester task. Choose one useful action only from current live events and world state."
  memory["nextStep"]="Inspect current enemy/core alerts and live team structures; act only on a verified actionable problem."
  memory["lastReason"]=""
  memory["blockedGoal"]=None
  memory["openTasks"]=[]
  memory["lastActions"]=[]
  memory["lastModelActions"]=[]
  memory["lastActionResults"]=[]
  memory["actionErrors"]=[]
  memory["pendingEvents"]=[]
  log("STALE_PLAN_LOOP_MEMORY_RESET reason=phantom_plan_delete")
 memory["pendingEvents"]=(memory.get("pendingEvents",[]) if isinstance(memory.get("pendingEvents"),list) else [])[-16:]
 if "scan budget exhausted" in str(memory.get("lastReason","")).casefold() or "scan budget exhausted" in str(memory.get("summary","")).casefold():
  memory["lastReason"]="Scan budget limits only scans; construction and named-plan operations remain available."
  memory["summary"]="Prioritize the active construction request and verified builder actions; do not repeat unit.list."
 feedback=load_json(FEEDBACK_FILE,{"actionErrors":[]})
 if memory.get("activeUserGoalReplayPending") and isinstance(feedback,dict):
  old_errors=feedback.get("actionErrors",[]) if isinstance(feedback.get("actionErrors"),list) else []
  feedback["actionErrors"]=[]
  memory.pop("gameplayRepairPending",None)
  memory["gameplayActionRepairAttempts"]=0
  save_json(FEEDBACK_FILE,feedback)
  log("STALE_ACTION_ERRORS_CLEARED_FOR_RESTORED_GOAL count="+str(len(old_errors)))
 if isinstance(memory.get("activeUserGoal"),dict) and memory.get("activeUserGoal") and not isinstance(memory.get("gameplayRepairPending"),dict):
  recent_errors=feedback.get("actionErrors",[]) if isinstance(feedback.get("actionErrors"),list) else []
  latest_error=next((e for e in reversed(recent_errors) if isinstance(e,dict) and e.get("op") in MODEL_ALLOWED and isinstance(e.get("error"),dict) and e.get("error",{}).get("code")),None)
  if latest_error:
   error=latest_error.get("error",{})
   memory["gameplayRepairPending"]={"op":latest_error.get("op"),"code":error.get("code"),"message":str(error.get("message", ""))[:240],"payload":latest_error.get("payload",{})}
   memory["gameplayActionRepairAttempts"]=0
   log("GAMEPLAY_API_ERROR_RECOVERED_FOR_MODEL op="+str(latest_error.get("op"))+" code="+str(error.get("code")))
 stale_errors=[e for e in feedback.get("actionErrors",[]) if isinstance(e,dict) and e.get("op")=="plan.restore" and (e.get("error") or {}).get("code")=="PLAN_RESTORE_READBACK_MISMATCH"]
 if stale_errors:
  log("PLAN_RESTORE_FAILURES_PRESERVED count="+str(len(stale_errors))+" reason=only_live_tile_or_queue_readback_can_clear_block")
 # Do not fetch chat.messages: each event-feed item is the complete input for this turn.
 # Keep only bounded sender/position metadata from newly received messages in memory.
 if clear_unrelated_gameplay_repair(memory):
  log("GAMEPLAY_REPAIR_CONTEXT_DROPPED reason=operation_does_not_match_destructive_goal")
 if route_recovered_goal_to_worker(memory,worker_pending):
  goal=memory.get("activeUserGoal",{}) if isinstance(memory.get("activeUserGoal"),dict) else {}
  force_main=False
  state_refresh_requested=True
 save_json(MEMORY_FILE,memory); snapshot_cursor=load_json(SNAPSHOT_FILE,{}).get("snapshotId")
 watchdog_state={"heartbeat":time.monotonic(),"main_started":None,"worker_started":None,"chat_started":None}
 watchdog_lock=threading.RLock()
 def watchdog_loop():
  alerted=set()
  while not STOP.exists():
   time.sleep(5)
   now=time.monotonic()
   with watchdog_lock:
    state=dict(watchdog_state)
   request_watchdog_limit=MODEL_REQUEST_TIMEOUT_SECONDS+10.0
   checks=[("loop",state.get("heartbeat"),15.0,"WATCHDOG_LOOP_STALLED"),("main",state.get("main_started"),request_watchdog_limit,"WATCHDOG_PLANNER_STALLED"),("worker",state.get("worker_started"),request_watchdog_limit,"WATCHDOG_WORKER_STALLED"),("chat",state.get("chat_started"),request_watchdog_limit,"WATCHDOG_CHAT_STALLED")]
   for name,started,limit,event_name in checks:
    key=name+":"+str(started)
    if started is not None and now-float(started)>limit:
     if key not in alerted:
      log(event_name+" age_s="+str(round(now-float(started),1))+" threshold_s="+str(limit)+" action=no_duplicate_executor")
      alerted.add(key)
     if name=="loop" and now-float(started)>120.0:
      log("WATCHDOG_LOOP_RECOVERY exit_code=70 reason=main_loop_no_heartbeat_for_120s systemd_restart=on-failure")
      os._exit(70)
    else:
     alerted={x for x in alerted if not x.startswith(name+":")}
 threading.Thread(target=watchdog_loop,name="mlogly-watchdog",daemon=True).start()
 log("WATCHDOG_STARTED heartbeat=5s loop_stall=15s loop_recovery=120s model_request_deadline_s="+str(MODEL_REQUEST_TIMEOUT_SECONDS)+" request_watchdog_s="+str(MODEL_REQUEST_TIMEOUT_SECONDS+10)+" ")
 log("START model="+MODEL+" roles=chat,planner,worker planner_think="+str(PLANNER_THINK)+" worker_think="+str(WORKER_THINK)+" chat_think="+str(CHAT_THINK)+" gpu=shared executor_roles=chat,planner,worker event_poll_ms=250 planner_context_tokens="+str(MODEL_NUM_CTX)+" worker_context_tokens="+str(WORKER_NUM_CTX)+" chat_context_tokens="+str(CHAT_NUM_CTX)+" keep_alive=forever_while_controller_active num_batch="+str(MODEL_NUM_BATCH))
 try:
  log("SERVER_DISCOVERY_DISABLED reason=event_feed_only_no_servers_list_poll")
  threading.Thread(target=keepalive_background,name="mlogly-model-keepalive",daemon=True).start()
  log("MODEL_KEEPALIVE_BACKGROUND started; controller loop is not blocked; Planner owns strategy, Worker owns live-world inspection and mutations, Chat owns player replies")
  try:
   refresh_runtime_api_registry(force=True)
   snapshot_cursor=None; log("EVENT_FEED_MODE enabled; periodic snapshot polling disabled")
   log("AGENT_THREAD_ARCHITECTURE chat_api="+",".join(sorted(CHAT_API))+" planner_api="+",".join(sorted(PLANNER_EXECUTABLE_API))+" worker_api="+",".join(sorted(WORKER_API))+" shared_model="+MODEL)
  except ApiUnavailable as e:
   log_classified("STARTUP_API_UNAVAILABLE",str(e),interval=60)
   API_UNREACHABLE=True; API_RETRY_AT=time.monotonic()+10.0
  while not STOP.exists():
   try:
    now=time.monotonic()
    with watchdog_lock: watchdog_state["heartbeat"]=now
    registry_retry_interval=RUNTIME_API_REFRESH_INTERVAL if RUNTIME_API_SCHEMAS else 10.0
    if now-RUNTIME_API_REFRESHED_AT>=registry_retry_interval:
     refresh_runtime_api_registry(force=not bool(RUNTIME_API_SCHEMAS))
    if API_UNREACHABLE:
     if not recover_api_if_unreachable():
      time.sleep(1.0); continue
     last_snapshot=time.monotonic(); last_state=0; state_refresh_requested=True
     log("API_RECOVERY_RESUME event_feed_polling")
     continue
    pending_events_now=[e for e in memory.get("pendingEvents",[]) if actionable_event(e)] if isinstance(memory.get("pendingEvents",[]),list) else []
    if pending_events_now and explicit_goal_state(memory)=="none":
     log_classified("CRITICAL_EVENT_PENDING","count="+str(len(pending_events_now)),interval=10)
    # World changes are collected by the mod event feed; no snapshot.create polling here.
    last_snapshot=time.monotonic()
    events=tty(['raw event.feed.poll {"limit":64,"waitMs":250}'])
    pending_build_rows=load_json(FEEDBACK_FILE,{"pendingBuilds":[]}).get("pendingBuilds",[])
    if pending_build_rows and time.monotonic()-last_build_readback>=3.0:
     verify_pending_builds()
     last_build_readback=time.monotonic()
    event_payload=events[0].get("payload",{}) if events else {}
    raw_feed_events=event_payload.get("events",[]) if isinstance(event_payload,dict) else []
    feed_events,duplicate_feed_count=filter_new_feed_events(raw_feed_events)
    if duplicate_feed_count:
     log_classified("EVENT_FEED_DUPLICATES_SKIPPED","count="+str(duplicate_feed_count),interval=10)
    if feed_events:
     event_types=sorted({str(ev.get("type") or e.get("key") or "unknown") for e in feed_events if isinstance(e,dict) for ev in [e.get("event",e.get("data",e))] if isinstance(ev,dict)})
     log_classified("EVENT_FEED_RECEIVED","count="+str(len(feed_events))+" types="+",".join(event_types[:8]),interval=10)
    feed_chat=[]; feed_game_events=[]
    for envelope in feed_events:
     if not isinstance(envelope,dict): continue
     event=envelope.get("event",envelope.get("data",envelope))
     if isinstance(event,dict) and event.get("type") in ("chatMessage","chat","chatBatch"):
      feed_chat.extend(normalize_chat_messages([event]))
     elif actionable_feed_event(envelope):
      feed_game_events.append({"type":"attention","data":event})
    urgent=bool(feed_game_events)
    if feed_game_events:
     now_event=time.monotonic()
     enemy_events=[e for e in feed_game_events if isinstance(e.get("data"),dict) and e["data"].get("type")=="enemyNearCore"]
     other_events=[e for e in feed_game_events if e not in enemy_events]
     if enemy_events and now_event>=enemy_alert_until:
      other_events.append(enemy_events[-1]); enemy_alert_until=now_event+30.0
     elif enemy_events:
      log_classified("ENEMY_ALERT_COALESCED","suppressed="+str(len(enemy_events)),interval=30)
     feed_game_events=other_events
     urgent=bool(feed_game_events)
    if feed_game_events:
     state_refresh_requested=True; force_main=True
     memory.setdefault("pendingEvents",[]).extend(feed_game_events)
     memory["pendingEvents"]=memory["pendingEvents"][-16:]
     memory.setdefault("recentEvents",[]).extend(feed_game_events)
     memory["recentEvents"]=memory["recentEvents"][-160:]
    new_feed_chat=append_chat_messages(memory,feed_chat)
    new_feed_chat=filter_requester_chat_messages(new_feed_chat,memory)
    new_feed_chat=filter_explicit_other_recipient_messages(new_feed_chat)
    if new_feed_chat:
     recent_requester_chat=memory.get("recentRequesterChat",[])
     if not isinstance(recent_requester_chat,list): recent_requester_chat=[]
     memory["recentRequesterChat"]=merge_requester_chat_history(recent_requester_chat,[{k:m.get(k) for k in ("id","time","sequence","playerId","playerNamePlain","textPlain")} for m in new_feed_chat if isinstance(m,dict)],32)
     # Every message not explicitly addressed to another player reaches either
     # the gameplay agent or the chat model. Never replace the model with canned replies.
     if should_route_requester_chat_to_main(new_feed_chat,memory):
      gameplay_messages,conversation_messages=split_requester_chat_messages(new_feed_chat)
      direct_worker_messages=[]; planner_messages=[]
      for incoming in gameplay_messages:
       if not isinstance(incoming,dict): continue
       if low_level_gameplay_route(incoming)=="worker":
        direct_worker_messages.append(incoming)
        worker_pending.append(chat_thread_handoff_to_worker(incoming))
        log("CHAT_HANDOFF source=chat target=worker protocol=plain_text")
       else:
        planner_messages.append(incoming)
        main_chat_pending.append(incoming)

        log("CHAT_HANDOFF source=chat target=planner protocol=plain_text")
       command_text=str(incoming.get("textPlain",incoming.get("text",""))).strip()
       previous_goal=str(memory.get("activeUserGoal",{}).get("text","")) if isinstance(memory.get("activeUserGoal"),dict) else ""
       previous_status=str(memory.get("activeUserGoal",{}).get("status","pending")) if isinstance(memory.get("activeUserGoal"),dict) else "none"
       if should_replace_active_goal(previous_goal,previous_status,command_text):
        reset_goal_execution_context(memory)
        memory["activeUserGoal"]={"text":command_text,"playerId":incoming.get("playerId"),
         "playerName":str(incoming.get("playerNamePlain",incoming.get("playerName","")))[:80],
         "status":"pending","receivedAt":int(time.time())}
        memory["activeUserGoalReplayPending"]=False
        log("GAMEPLAY_GOAL_ACCEPTED route="+("worker" if incoming in direct_worker_messages else "planner")+" text="+command_text[:120])
      memory["recentGameplayChat"]=gameplay_chat_context(memory,gameplay_messages,32)
      if conversation_messages:
       chat_pending.extend(conversation_messages)
       memory["recentConversationChat"]=merge_requester_chat_history(memory.get("recentConversationChat",[]),
        [{k:m.get(k) for k in ("id","time","sequence","playerId","playerNamePlain","textPlain")} for m in conversation_messages],32)
      if planner_messages:
       state_refresh_requested=True; force_main=True
       log("CHAT_ROUTED_PLANNER count="+str(len(planner_messages))+" direct_worker="+str(len(direct_worker_messages)))
      elif direct_worker_messages:
       log("CHAT_ROUTED_WORKER count="+str(len(direct_worker_messages))+" planner_wait=false")
      save_json(MEMORY_FILE,memory)
     else:
      chat_pending.extend(new_feed_chat)
      memory["recentConversationChat"]=merge_requester_chat_history(memory.get("recentConversationChat",[]),[{k:m.get(k) for k in ("id","time","sequence","playerId","playerNamePlain","textPlain")} for m in new_feed_chat if isinstance(m,dict)],32)
      # Conversation replies need no world/player snapshot; keep the chat lane independent.
      log("CHAT_RECEIVED source=event-feed count="+str(len(new_feed_chat))+" handoff=fast-chat-model world_refresh=skipped")
    # Chat, Planner and Worker run on independent executor lanes. Their model
    # requests may overlap; the Ollama server is configured for parallel slots.
    if chat_future is None and chat_pending:
     if len(chat_pending)>1: log("CHAT_QUEUE_DRAIN count="+str(len(chat_pending))+" policy=fifo_one_message")
     # Keep each sender/message independent: batch attribution was causing cross-player replies.
     chat_batch=chat_pending[:1]
     del chat_pending[:1]
     chat_submitted_at=time.monotonic()
     # Reply dedupe applies only within this incoming batch, never across new messages.
     CHAT_REPLY_SEEN.clear()
     with watchdog_lock: watchdog_state["chat_started"]=chat_submitted_at
     history_rows=memory.get("recentConversationChat",[]) if isinstance(memory.get("recentConversationChat",[]),list) else []
     current_ids={str(row.get("id")) for row in chat_batch if isinstance(row,dict) and row.get("id") is not None}
     conversation_context=[row for row in history_rows if not isinstance(row,dict) or row.get("id") is None or str(row.get("id")) not in current_ids][-12:]
     conversation_context.extend(chat_batch)
     chat_context={"goal":"Every incoming chat message is presumed addressed to this agent by default. Answer every message except explicit sole-recipient messages for another player. Use persisted same-thread history below; latest message updates but does not erase prior context. Do not invent missing facts.","chat":conversation_context,"chatMode":"conversation","modelChannel":"conversation"}
     chat_context["agentRole"]="chat"; chat_context["modelChannel"]="conversation"
     chat_future=chat_executor.submit(infer,chat_context,CHAT_SYSTEM,CHAT_NUM_PREDICT,CHAT_THINK,CHAT_MODEL)
     oldest=min((float(m.get("_controllerReceivedMonotonic",chat_submitted_at)) for m in chat_batch),default=chat_submitted_at)
     log("CHAT_MODEL_SUBMITTED count="+str(len(chat_batch))+" queue_age_ms="+str(round(max(0,chat_submitted_at-oldest)*1000))+" gameplay_busy="+str(inference_future is not None and not inference_future.done()))
    if chat_future is not None and chat_future.done():
     elapsed_ms=round((time.monotonic()-chat_submitted_at)*1000)
     try:
      chat_answer=chat_future.result()
      model_actions=chat_answer.get("actions",[]) if isinstance(chat_answer,dict) else []

      if isinstance(chat_answer,dict) and chat_answer.get("plainTextConversation"):
       chat_actions=[a for a in model_actions if isinstance(a,dict) and a.get("op")=="chat.send" and isinstance(a.get("payload"),dict) and str(a["payload"].get("message","")).strip() and str(a["payload"].get("message","")).strip()!="__MLONLY_NO_REPLY__"]
      else:
       chat_actions=filter_chat_turn_actions(model_actions,chat_batch)
      reply=(chat_actions[0].get("payload",{}) or {}).get("message","") if chat_actions else ""
      chat_reply_to=chat_reply_quote({"chat":chat_batch})
      chat_reply_sender=chat_reply_sender_name({"chat":chat_batch})
      chat_response_color=chat_reply_color(chat_sender_name({"chat":chat_batch}))
      chat_response_color_seed=chat_reply_color_seed({"chat":chat_batch})
      for action in chat_actions:
       if isinstance(action,dict) and isinstance(action.get("payload"),dict):
        action["payload"].setdefault("_replyTo",chat_reply_to)
        action["payload"].setdefault("_replySender",chat_reply_sender)
        action["payload"].setdefault("_chatColor",chat_response_color)
        action["payload"].setdefault("_chatColorSeed",chat_response_color_seed)
      streamed=bool(isinstance(chat_answer,dict) and chat_answer.get("streamed"))
      if streamed and chat_actions:
       log("CHAT_ACTIONS_SUPPRESSED reason=stream_already_sent count="+str(len(chat_actions)))
       chat_actions=[]
      if len(chat_actions)>1:
       log("CHAT_EXTRA_REPLIES_DROPPED count="+str(len(chat_actions)-1))
       chat_actions=chat_actions[:1]
      chat_results=execute_actions(chat_actions,"chat-thread",allow_chat=True,allowed_operations=CHAT_API) if chat_actions else []
      sent=next((x for x in chat_results if x.get("op")=="chat.send" and x.get("status")=="ok"),None)
      log("CHAT_MODEL_DONE elapsed_ms="+str(elapsed_ms)+" actions="+str(len(chat_actions))+" dispatched="+str(bool(sent or streamed))+" streamed="+str(streamed)+" verified=False pending="+str(len(chat_pending)))
      if not sent and not streamed:
       log("CHAT_MODEL_NO_REPLY reason=no_valid_non_echo_chat_send")
     except Exception as chat_error:
      log("CHAT_MODEL_ERROR elapsed_ms="+str(elapsed_ms)+" error="+type(chat_error).__name__+": "+str(chat_error)[:300])
     chat_future=None; chat_batch=[]; chat_context=None
     with watchdog_lock: watchdog_state["chat_started"]=None
    if worker_future is not None and worker_future.done():
     try:
      completed_worker_task=str(worker_active_task or "")
      worker_result=worker_future.result()
      worker_result_text=str(worker_result or "WORKER RESULT\nStatus: no report")
      requester_meta=worker_requester_metadata(completed_worker_task)
      if requester_meta.get("playerId") is not None:
       chat_pending.append({
        "playerId":requester_meta["playerId"],
        "playerNamePlain":requester_meta.get("playerNamePlain",""),
        "textPlain":requester_meta.get("textPlain",""),
        "workerResult":worker_result_text[:6000],
        "_controllerReceivedMonotonic":time.monotonic(),
       })

       log("WORKER_RESULT_QUEUED_FOR_REQUESTER_CHAT player_id="+str(requester_meta["playerId"]))
      memory["lastAgentResult"]=worker_result_text[:6000]
      recent_worker_results=memory.get("recentWorkerResults",[])
      if not isinstance(recent_worker_results,list): recent_worker_results=[]
      recent_worker_results.append(worker_result_text[:3000])
      memory["recentWorkerResults"]=recent_worker_results[-4:]
      memory["lastActionResults"]=[]
      memory["lastModelActions"]=[]
      memory["lastAgentResultReceivedAt"]=int(time.time()*1000)
      memory["lastAgentResultStatus"]="verified" if "Status: verified" in worker_result_text else "returned"
      if "Goal completed: true" in worker_result_text:
       active_goal=memory.get("activeUserGoal") if isinstance(memory.get("activeUserGoal"),dict) else {}
       completed_instruction=worker_requester_metadata(completed_worker_task).get("textPlain","").strip().casefold()
       active_instruction=str(active_goal.get("text","")).strip().casefold()
       if active_goal and completed_instruction and completed_instruction==active_instruction:
        active_goal["status"]="completed"; active_goal["completedAt"]=int(time.time())
        memory["activeUserGoalReplayPending"]=False; memory["activeUserGoalRetryAttempts"]=0; memory["activeUserGoalRetryAt"]=0
        memory["nextStep"]="Task completed; wait for a new requester instruction."
        log("ACTIVE_GOAL_COMPLETED_BY_WORKER text="+completed_instruction[:120])
      save_json(MEMORY_FILE,memory)
      if worker_result_waits_for_external_event(worker_result_text):
       active_goal=memory.get("activeUserGoal") if isinstance(memory.get("activeUserGoal"),dict) else {}
       if active_goal:
        active_goal["status"]="blocked"
        active_goal["blockedReason"]="NO_OTHER_PLAYERS_ONLINE"
       memory["activeUserGoalRetryAt"]=0
       force_main=False; state_refresh_requested=False
       log("ACTIVE_GOAL_WAITING_FOR_EXTERNAL_EVENT reason=NO_OTHER_PLAYERS_ONLINE")
      else:
       force_main=True; state_refresh_requested=True; last_full_state_refresh=0.0
      log("WORKER_RESULT_DELIVERED_TO_PLANNER chars="+str(len(worker_result_text))+" status="+str(memory["lastAgentResultStatus"]))
     except Exception as worker_error:
      worker_error_text="WORKER RESULT\nStatus: error\n"+type(worker_error).__name__+": "+str(worker_error)[:300]
      memory["lastAgentResult"]=worker_error_text
      memory["lastAgentResultStatus"]="error"
      force_main=True; state_refresh_requested=True
      log("WORKER_THREAD_ERROR "+type(worker_error).__name__+": "+str(worker_error)[:300])
     worker_future=None; worker_active_task=None
     with watchdog_lock: watchdog_state["worker_started"]=None
    if inference_future is not None and inference_future.done():
     try:
      answer=inference_future.result()
      context=pending_context
      if context.get("chatMode")=="gameplay" and context.get("chat") and not is_resource_inventory_question(context["chat"][-1]):
       latest=context["chat"][-1]
       command_text=str(latest.get("textPlain",latest.get("text","")))[:300]
       previous_goal=str(memory.get("activeUserGoal",{}).get("text","")) if isinstance(memory.get("activeUserGoal"),dict) else ""
       previous_status=str(memory.get("activeUserGoal",{}).get("status","pending")).casefold() if isinstance(memory.get("activeUserGoal"),dict) else "none"
       # A newly routed gameplay command is an explicit new requester instruction.
       # Replace a different active goal instead of replaying a completed/stale one.
       # Follow-up chatter never reaches this branch: only gameplay-intent messages
       # are routed here by should_route_requester_chat_to_main().
       is_new_goal=should_replace_active_goal(previous_goal,previous_status,command_text)
       if is_new_goal:
        memory["activeUserGoal"]={"text":command_text,"playerName":str(latest.get("playerNamePlain",latest.get("playerName","")))[:80],"status":"pending","receivedAt":int(time.time())}
        memory["summary"]="Requester gameplay command: "+command_text
        memory["nextStep"]="Execute the exact latest requester command; do not resume a stale named plan."
        memory["lastReason"]=""
        memory["blockedGoal"]=None
        memory["actionErrors"]=[]
        memory["defenseDuoBuilt"]=False
        memory["activeUserGoalReplayAttempts"]=0
        memory["gameplayFormatRepairAttempts"]=0
        memory["gameplayActionRepairAttempts"]=0
        memory.pop("gameplayRepairPending",None)
        clear_action_error("build.queue.add")
        if str(memory.get("thoriumSchematicSearchAttemptedFor", "")).casefold()!=command_text.casefold():
         memory.pop("thoriumSchematicSearchAttemptedFor",None)
        log("GAMEPLAY_GOAL_ACCEPTED text="+command_text[:120])
       else:
        log("GAMEPLAY_CHAT_FOLLOWUP text="+command_text[:100]+" active_goal="+previous_goal[:100]+" status="+previous_status)
       memory["activeUserGoalReplayPending"]=False
      if answer.get("memory"):
       memory["lastModelNote"]=str(answer["memory"])[:240]
       log("MODEL_NOTE_QUARANTINED chars="+str(len(str(answer["memory"]))))
      memory["turn"]=int(memory.get("turn",0))+1
      actions=answer.get("actions",[])
      planner_handoffs=take_worker_handoffs(answer.get("handoffs",[]),memory.get("activeUserGoal",{}))
      unsuppressed_handoffs=planner_handoffs
      planner_handoffs=suppress_repeated_blocked_worker_handoff(planner_handoffs,context,memory)
      if len(planner_handoffs)<len(unsuppressed_handoffs):
       log("PLANNER_WORKER_HANDOFF_SUPPRESSED reason=previous_worker_result_blocked_without_new_input")
      planner_handoff_submitted=bool(planner_handoffs)
      if planner_handoffs:
       worker_pending.extend(planner_handoffs)
       memory["lastAgentHandoff"]=planner_handoffs[-4:]
       log("PLANNER_WORKER_HANDOFF_QUEUED count="+str(len(planner_handoffs))+" pending="+str(len(worker_pending)))
      previous_model_actions=memory.get("lastModelActions",[]) if isinstance(memory.get("lastModelActions"),list) else []
      previous_action_results=memory.get("lastActionResults",[]) if isinstance(memory.get("lastActionResults"),list) else []
      previous_query_failed=any(isinstance(row,dict) and row.get("status")=="error" and row.get("op") in READ_ONLY_OPERATIONS for row in previous_action_results)
      previous_query_succeeded=any(isinstance(row,dict) and row.get("status")=="ok" and row.get("op") in READ_ONLY_OPERATIONS for row in previous_action_results)
      previous_mutation_succeeded=any(isinstance(row,dict) and row.get("status")=="ok" and row.get("op") not in READ_ONLY_OPERATIONS for row in previous_action_results)
      fresh_input=bool(context.get("events") or context.get("chat") or previous_mutation_succeeded)
      unsuppressed_actions=actions
      actions=suppress_repeated_read_only_action(actions,previous_model_actions,fresh_input,previous_query_failed,previous_query_succeeded)
      if len(actions)<len(unsuppressed_actions):
       repeated_ops=",".join(str(x.get("op")) for x in unsuppressed_actions if isinstance(x,dict) and x.get("op") in READ_ONLY_OPERATIONS)
       log("READ_ONLY_QUERY_REPEAT_SUPPRESSED ops="+repeated_ops+" reason=same_operation_and_payload_without_new_input")
      memory["lastModelActions"]=[{"op":x.get("op"),"payload":x.get("payload",{})} for x in unsuppressed_actions[:4] if isinstance(x,dict)]
      if context.get("chatMode")=="conversation":
       actions=filter_chat_turn_actions(actions,context.get("chat",[]))
       conversation_reply_to=chat_reply_quote(context)
       conversation_reply_sender=chat_reply_sender_name(context)
       conversation_response_color=chat_reply_color(chat_sender_name(context))
       conversation_response_color_seed=chat_reply_color_seed(context)
       for action in actions:
        if isinstance(action,dict) and action.get("op")=="chat.send" and isinstance(action.get("payload"),dict):
         action["payload"].setdefault("_replyTo",conversation_reply_to)
         action["payload"].setdefault("_replySender",conversation_reply_sender)
         action["payload"].setdefault("_chatColor",conversation_response_color)
         action["payload"].setdefault("_chatColorSeed",conversation_response_color_seed)
      else:
       gameplay_chat_replies=[]
       # Model chooses follow-up from fresh scan results.
       # Do not second-guess the model's gameplay intent using goal keyword filters.
       # The selected operation is executed and judged by the API result/readback.
       if context.get("chatMode")=="gameplay" and not planner_handoff_submitted and not gameplay_chat_replies and not planner_has_allowed_action(actions):
        user_text=" ".join(str(m.get("textPlain",m.get("text",""))) for m in context.get("chat",[]) if isinstance(m,dict)).strip()
        feedback=load_json(FEEDBACK_FILE,{"actionErrors":[]})
        recent_errors=feedback.get("actionErrors",[]) if isinstance(feedback.get("actionErrors"),list) else []
        format_error=next((e for e in reversed(recent_errors) if isinstance(e,dict) and e.get("op")=="build.queue.add" and str(e.get("localReason") or "").startswith("BUILD_QUEUE_INVALID")),None)
        repair_attempts=int(memory.get("gameplayFormatRepairAttempts",0) or 0)
        action_repair_attempts=int(memory.get("gameplayActionRepairAttempts",0) or 0)
        repair_pending=memory.get("gameplayRepairPending") if isinstance(memory.get("gameplayRepairPending"),dict) else None
        if repair_pending and action_repair_attempts<2 and user_text:
         memory["gameplayActionRepairAttempts"]=action_repair_attempts+1
         main_chat_pending.extend(context.get("chat",[])[-1:])

         force_main=True; state_refresh_requested=True
         log("GAMEPLAY_API_ERROR_REPAIR_SCHEDULED attempt="+str(action_repair_attempts+1)+"/2 op="+str(repair_pending.get("op"))+" code="+str(repair_pending.get("code")))
        elif format_error and repair_attempts<2 and user_text:
         memory["gameplayFormatRepairAttempts"]=repair_attempts+1
         memory["activeUserGoalReplayPending"]=False
         if isinstance(memory.get("activeUserGoal"),dict): memory["activeUserGoal"]["status"]="pending"
         main_chat_pending.append({"playerName":str(context.get("chat",[{}])[-1].get("playerNamePlain",context.get("chat",[{}])[-1].get("playerName",""))),"playerNamePlain":str(context.get("chat",[{}])[-1].get("playerNamePlain",context.get("chat",[{}])[-1].get("playerName",""))),"text":user_text,"textPlain":user_text,"_controllerReceivedMonotonic":time.monotonic()})

         force_main=True; state_refresh_requested=True
         log("GAMEPLAY_FORMAT_REPAIR_SCHEDULED attempt="+str(repair_attempts+1)+"/2 op=build.queue.add reason=missing_plans")
        else:
         if isinstance(memory.get("activeUserGoal"),dict): memory["activeUserGoal"]["status"]="pending"
         log("GAMEPLAY_MODEL_NO_ACTION actions=0 model_reply="+str(bool(gameplay_chat_replies))+" format_repair_attempts="+str(repair_attempts)+"; no controller-authored chat or gameplay action")
        actions=[]
       if actions:
        log("MAIN_DIRECT_ACTION op="+str(actions[0].get("op")))
      agent_present=any(is_agent_player(p) for p in context["players"].get("players",[]))
      action_results=execute_actions(actions,"planner-thread",allow_chat=False,allow_build=False,allow_player=False,core_locations=context.get("coreLocations",[]),goal_text=gameplay_goal_text(memory,context.get("chat",[])),task_anchor=context.get("taskAnchor"),allowed_operations=PLANNER_EXECUTABLE_API)
      failed_model_action=blocking_model_action(action_results)
      if context.get("chatMode")=="gameplay" and failed_model_action:
       repair_attempts=int(memory.get("gameplayActionRepairAttempts",0) or 0)
       error=failed_model_action.get("error",{}) if isinstance(failed_model_action.get("error"),dict) else {}
       memory["gameplayRepairPending"]={"op":failed_model_action.get("op"),"code":error.get("code"),"message":str(error.get("message", ""))[:240],"payload":failed_model_action.get("payload",{})}
       if repair_attempts<2:
        memory["gameplayActionRepairAttempts"]=repair_attempts+1
        main_chat_pending.extend(context.get("chat",[])[-1:]);
        force_main=True; state_refresh_requested=True
        log("GAMEPLAY_API_ERROR_REPAIR_SCHEDULED attempt="+str(repair_attempts+1)+"/2 op="+str(failed_model_action.get("op"))+" code="+str(error.get("code")))
       else:
        log("GAMEPLAY_API_ERROR_REPAIR_EXHAUSTED op="+str(failed_model_action.get("op"))+" code="+str(error.get("code")))
      elif context.get("chatMode")=="gameplay" and actions and action_results and action_results[0].get("status")=="ok":
       memory["gameplayActionRepairAttempts"]=0
       memory.pop("gameplayRepairPending",None)
      memory["lastActionResults"]=[{"op":x.get("op"),"status":x.get("status"),"verified":x.get("verified"),"response":compact_value(x.get("response",{}),300),"scan":compact_value(x.get("scan",{}),3200),"readback":compact_value(x.get("readback",{}),300)} for x in action_results[-2:] if isinstance(x,dict)]
      if context.get("chatMode")=="gameplay" and context.get("chat") and is_resource_inventory_question(context["chat"][-1]):
       inventory_result=next((x for x in action_results if isinstance(x,dict) and x.get("op")=="resources.core"),None)
       inventory_reply=resource_inventory_reply(context["chat"][-1],inventory_result)
       chat_send=execute_actions([{"op":"chat.send","payload":{"message":inventory_reply}}],"resource-inventory-fast-reply",allow_chat=True)
       log("RESOURCE_INVENTORY_REPLY_SENT ok="+str(any(x.get("op")=="chat.send" and x.get("status")=="ok" for x in chat_send)))
      if actions and action_results and action_results[0].get("status")=="ok":
       completed_op=str(actions[0].get("op"))
       if completed_op in READ_ONLY_OPERATIONS and not action_results[0].get("verified"):
        read_only_cycles=int(memory.get("readOnlyInferenceCycles",0) or 0)+1
        memory["readOnlyInferenceCycles"]=read_only_cycles
       else:
        read_only_cycles=0; memory["readOnlyInferenceCycles"]=0
       inventory_question=bool(context.get("chatMode")=="gameplay" and context.get("chat") and is_resource_inventory_question(context["chat"][-1]))
       continue_read_only=completed_op not in READ_ONLY_OPERATIONS or explicit_goal_state(memory)!="none" or (context.get("chatMode")=="gameplay" and not inventory_question)
       force_main=bool(continue_read_only)
       state_refresh_requested=bool(continue_read_only)
       if continue_read_only:
        log("MAIN_CYCLE_CONTINUE reason=direct_action_accepted op="+completed_op+" readback_pending="+str(not bool(action_results[0].get("verified")))+" read_only_chain="+str(read_only_cycles))
       else:
        log("MAIN_CYCLE_PAUSED reason=read_only_action_without_active_requester_goal op="+completed_op+"; waiting for new chat or critical event")
      if context.get("chatMode")=="gameplay" and any(gameplay_action_is_progress(a) for a in actions):
       memory["activeUserGoalReplayAttempts"]=0
       memory["gameplayFormatRepairAttempts"]=0
      verified_build=next((x for x in action_results if x.get("op")=="build.queue.add" and x.get("verified") is True),None)
      if verified_build and memory.get("activeUserGoal"):
       memory["activeUserGoal"]["status"]="in_progress"
       if re.search(r"защит|defen[cs]",gameplay_goal_text(memory),re.I): memory["defenseDuoBuilt"]=True
       memory["summary"]="A defensive build was verified in the live world."
       memory["nextStep"]="Continue factory optimization: inspect existing production blocks and resource flows, then choose one validated throughput improvement."
       memory["lastReason"]=""
       memory["blockedGoal"]=None
       memory["actionErrors"]=[e for e in memory.get("actionErrors",[]) if not (isinstance(e,dict) and e.get("op")=="plan.restore")]
      if any(x.get("op") in ("build.queue.add","game.fillArea","game.autodrill","game.powerRoute","game.conveyorRoute","game.schematicPlace","plan.restore") and x.get("verified") is True for x in action_results):
       memory["lastProgressFallbackAt"]=time.time()
       log("PROGRESS_COOLDOWN_STARTED reason=verified_world_build_readback seconds=30")
      event_count=int(context.get("_pendingEventCount",0))
      for processed_event in context.get("_pendingEventSnapshot",[]):
       try: memory["pendingEvents"].remove(processed_event)
       except ValueError: pass
      memory["lastActions"]=[{"op":x.get("op"),"payload":x.get("payload",{})} for x in actions[:4] if isinstance(x,dict)]
      if context.get("chatMode")=="gameplay" and not (context.get("chat") and is_resource_inventory_question(context["chat"][-1])):
       memory["lastUserCommand"]=[{"playerName":m.get("playerNamePlain",m.get("playerName","")),"text":m.get("textPlain",m.get("text",""))} for m in context.get("chat",[])][-3:]
      save_json(MEMORY_FILE,memory)
      idle=not context["events"] and not context["chat"] and not actions
      if planner_handoff_submitted:
       force_main=False; state_refresh_requested=False
      elif explicit_goal_state(memory)!="none" and not force_main:
       schedule_active_goal_retry(memory,"empty_model_actions" if not actions else "no_accepted_progress")
      elif explicit_goal_state(memory)=="none":
       memory["activeUserGoalRetryAttempts"]=0; memory["activeUserGoalRetryAt"]=0
      log("SINGLE_AGENT_CYCLE_DONE turn="+str(memory["turn"])+" idle="+str(idle)+" events="+str(len(context["events"]))+" chat="+str(len(context["chat"]))+" players="+str(len(context["players"].get("players",[])))+" actions="+str(min(4,len(actions))))
     except Exception as e:
      log("INFERENCE_ERROR "+type(e).__name__+": "+str(e)[:400])
      if explicit_goal_state(memory)!="none":
       schedule_active_goal_retry(memory,"inference_error")
       save_json(MEMORY_FILE,memory)
     inference_future=None; pending_context=None  # preserve force_main when a successful action scheduled the next cycle
     with watchdog_lock: watchdog_state["main_started"]=None
    if worker_future is None and worker_pending:
     worker_active_task=worker_pending.pop(0)
     worker_future=worker_executor.submit(run_worker_agent,worker_active_task)
     with watchdog_lock: watchdog_state["worker_started"]=time.monotonic()
     log("WORKER_THREAD_SUBMITTED task_chars="+str(len(str(worker_active_task)))+" queue_remaining="+str(len(worker_pending)))
    if explicit_goal_state(memory)=="none" and time.monotonic()-last_team_blocks_at>=300.0:
     players_now=last_state_payload.get("player.list",{}).get("players",[]) if isinstance(last_state_payload.get("player.list",{}),dict) else []
     team_id=next((p.get("team") for p in players_now if is_agent_player(p) and isinstance(p.get("team"),int)),None)
     if team_id is not None:
      team_rows=tty(["raw world.query.teamBlocks "+json.dumps({"teamId":team_id,"limit":50},separators=(",",":"))])
      team_payload=team_rows[0].get("payload",{}) if team_rows and team_rows[0].get("status")=="ok" else {}
      if isinstance(team_payload,dict) and isinstance(team_payload.get("blocks"),list):
       last_team_blocks=team_payload["blocks"][:50]
       alerts=[]
       for block in last_team_blocks:
        if not isinstance(block,dict): continue
        key=str(block.get("x"))+":"+str(block.get("y"))
        health=block.get("health"); power=block.get("powerStatus"); efficiency=block.get("efficiency")
        old=last_team_block_state.get(key,{})
        if isinstance(health,(int,float)) and isinstance(old.get("health"),(int,float)) and health<old["health"]-0.01:
         alerts.append({"type":"teamBlockDamaged","x":block.get("x"),"y":block.get("y"),"block":block.get("type"),"health":health,"previousHealth":old["health"]})
        if isinstance(efficiency,(int,float)) and efficiency<0.98:
         alerts.append({"type":"teamBlockLowEfficiency","x":block.get("x"),"y":block.get("y"),"block":block.get("type"),"efficiency":efficiency,"powerStatus":power})
        if isinstance(power,(int,float)) and power<0.98 and block.get("type") not in ("core-shard","core-foundation","core-nucleus"):
         alerts.append({"type":"teamBlockLowPower","x":block.get("x"),"y":block.get("y"),"block":block.get("type"),"powerStatus":power})
        last_team_block_state[key]={"health":health,"powerStatus":power,"efficiency":efficiency,"type":block.get("type")}
       signature=json.dumps(alerts,sort_keys=True,ensure_ascii=False,separators=(",",":"))
       previous_signature=getattr(main,"_team_alert_signature","")
       if signature!=previous_signature and alerts:
        # Keep audit results in controller memory/context. Do not feed periodic
        # efficiency/power telemetry back into Main as a new task: that creates
        # an inference loop where the model repeatedly re-queries the same state.
        memory["teamBlockHealthAudit"]={"alerts":alerts[:20],"checkedAt":int(time.time()),"signature":signature}
        log("TEAM_BLOCK_ALERTS_CACHED count="+str(len(alerts))+" changed=true inference_wakeup=false")
       elif signature and signature!=previous_signature:
        log("TEAM_BLOCK_ALERTS cleared=true")
       main._team_alert_signature=signature
       last_team_block_alerts=alerts[-30:]
      last_team_blocks_at=time.monotonic()
    if inference_future is None and explicit_goal_state(memory)!="none":
     retry_at=float(memory.get("activeUserGoalRetryAt",0) or 0)
     if retry_at>0 and time.time()>=retry_at:
      memory["activeUserGoalRetryAt"]=0
      force_main=True; state_refresh_requested=True
      save_json(MEMORY_FILE,memory)
      log("ACTIVE_GOAL_RETRY_DUE attempt="+str(memory.get("activeUserGoalRetryAttempts",0))+"; refreshing live state and returning control to Main")
    if inference_future is None and (state_refresh_requested or force_main or main_chat_pending ):
     state_refresh_requested=False
     full_refresh=(not last_state_payload) or (time.monotonic()-last_full_state_refresh>=60.0)
     refresh_ops=['raw resources.core {}','raw resources.all {}','raw player.list {}','raw plan.list {}','raw world.info {}'] if full_refresh else ['raw player.list {}']
     rows=tty(refresh_ops)
     refreshed={str(x.get("op")):x.get("payload",{}) for x in rows if x.get("status")=="ok"}
     last_state_payload.update(refreshed)
     if full_refresh: last_full_state_refresh=time.monotonic()
     log("STATE_REFRESH mode="+("full" if full_refresh else "player-only")+" ops="+str(len(refresh_ops)))
     world_info=last_state_payload.get("world.info",{})
     if isinstance(world_info,dict) and isinstance(world_info.get("width"),int) and isinstance(world_info.get("height"),int):
      old_bounds=(WORLD_WIDTH,WORLD_HEIGHT); WORLD_WIDTH=world_info["width"]; WORLD_HEIGHT=world_info["height"]
      save_json(FEEDBACK_FILE,{**load_json(FEEDBACK_FILE,{}),"worldWidth":WORLD_WIDTH,"worldHeight":WORLD_HEIGHT})
      if old_bounds!=(WORLD_WIDTH,WORLD_HEIGHT):
       log("WORLD_DIMENSIONS_REFRESHED width="+str(WORLD_WIDTH)+" height="+str(WORLD_HEIGHT))
       if clear_recovered_bounds_block(memory,WORLD_WIDTH,WORLD_HEIGHT):
        save_json(MEMORY_FILE,memory)
     agent_present=any(is_agent_player(p) for p in last_state_payload.get("player.list",{}).get("players",[]))
     # Core presence is operation-specific, not a global world readiness condition.
     world_ready=agent_present
     active_task_text=str(memory.get("activeUserGoal",{}).get("text","")) if isinstance(memory.get("activeUserGoal"),dict) else ""
     needs_build_state=bool(re.search(r"build|queue|construct|стро|постро|очеред|защит|turret",active_task_text,re.I))
     if agent_present:
      PLAYER_UNAVAILABLE_LOGGED=False
      if (full_refresh or main_chat_pending) and needs_build_state:
       queue_rows=tty(['raw build.queue.status {}','raw build.queue.list {}'])
       if queue_rows:
        if queue_rows[0].get("status")=="ok":
         qpayload=queue_rows[0].get("payload",{}); last_state_payload["build.queue.status"]=qpayload
        else: last_state_payload["build.queue.status.error"]=queue_rows[0].get("error",{})
        if len(queue_rows)>1 and queue_rows[1].get("status")=="ok": last_state_payload["build.queue.list"]=queue_rows[1].get("payload",{})
     # Prefer the newest events; a FIFO backlog can otherwise keep replaying stale events forever.
     pending_for_context=[e for e in memory.get("pendingEvents",[]) if actionable_event(e) and e.get("type")!="teamBlockHealthAudit"][-4:]
     recent_requester_chat=memory.get("recentRequesterChat",[]) if isinstance(memory.get("recentRequesterChat",[]),list) else []
     latest_gameplay_message=current_gameplay_message(memory,main_chat_pending)
     requester_chat_id=active_goal_requester_id(memory,latest_gameplay_message)
     live_player_rows=last_state_payload.get("player.list",{}).get("players",[]) if isinstance(last_state_payload.get("player.list",{}),dict) else []
     requester_live=next((p for p in live_player_rows if isinstance(p,dict) and requester_chat_id is not None and p.get("id")==requester_chat_id),None)

     requester_player_context={"online":bool(requester_live),"playerId":requester_live.get("id") if requester_live else requester_chat_id,"name":latest_gameplay_message.get("playerNamePlain","") if isinstance(latest_gameplay_message,dict) else ""}
     if requester_live:
      requester_player_context.update({k:requester_live.get(k) for k in ("x","y","team","dead","health")})
      if isinstance(requester_live.get("x"),(int,float)) and isinstance(requester_live.get("y"),(int,float)):
       requester_player_context["tileX"]=int(float(requester_live["x"])//8)
       requester_player_context["tileY"]=int(float(requester_live["y"])//8)
       positions=memory.get("requesterPlayerLastSeenPositions",{})
       if not isinstance(positions,dict): positions={}
       positions[str(requester_chat_id)]={"x":requester_player_context["x"],"y":requester_player_context["y"],"tileX":requester_player_context["tileX"],"tileY":requester_player_context["tileY"],"playerId":requester_chat_id,"seenAt":int(time.time()),"mapName":last_state_payload.get("world.info",{}).get("mapName")}
       memory["requesterPlayerLastSeenPositions"]=dict(list(positions.items())[-64:])
       save_json(MEMORY_FILE,memory)
     elif isinstance(requester_last_seen_position(memory,requester_chat_id),dict):
      last_position=requester_last_seen_position(memory,requester_chat_id)
      requester_player_context.update({"lastSeenX":last_position.get("x"),"lastSeenY":last_position.get("y"),"lastSeenTileX":last_position.get("tileX"),"lastSeenTileY":last_position.get("tileY"),"lastSeenAt":last_position.get("seenAt"),"positionIsStale":True})
     active_goal_record=memory.get("activeUserGoal") if isinstance(memory.get("activeUserGoal"),dict) else {}
     previous_active_goal_text=str(active_goal_record.get("text", "")).strip()
     current_player_request=str(latest_gameplay_message.get("textPlain",latest_gameplay_message.get("text",""))).strip() if isinstance(latest_gameplay_message,dict) else ""
     active_goal_text=current_player_request if main_chat_pending else previous_active_goal_text
     destructive_goal=is_destructive_goal(active_goal_text)
     if requester_player_context.get("online") and isinstance(requester_player_context.get("tileX"),int) and isinstance(requester_player_context.get("tileY"),int):
      task_anchor={"source":"requesterPlayer","coordinateSystem":"tile","x":requester_player_context.get("tileX"),"y":requester_player_context.get("tileY"),"radius":20,"playerId":requester_player_context.get("playerId"),"stale":False}
     elif (requester_relative_goal_requires_live_player(memory,main_chat_pending[:1]) or requester_relative_build_goal(active_goal_text)) and isinstance(requester_last_seen_position(memory,requester_chat_id),dict):
      last_position=requester_last_seen_position(memory,requester_chat_id)
      task_anchor={"source":"lastKnownRequesterPosition","coordinateSystem":"tile","x":last_position.get("tileX"),"y":last_position.get("tileY"),"radius":20,"playerId":last_position.get("playerId"),"stale":True,"seenAt":last_position.get("seenAt"),"mapName":last_position.get("mapName")}
     else: task_anchor={}
     if main_chat_pending:
      goal_prompt=("AUTHORITATIVE NEW PLAYER MESSAGE: "+current_player_request+". Execute this exact task; do not infer a different task from unrelated old messages. Preserve the requested verb and target. Choose the exact operation and payload from the API contract; request only missing live facts. The current event is the only chat input; no transcript is provided. taskAnchor="+json.dumps(task_anchor,separators=(",",":"))+". Never claim success without independent readback.")
      if destructive_goal:
       goal_prompt += " This request is destructive. For an area/line use world.edit.select with mode rect or line, then world.edit.selectionDelete, inspect preview and commit only with its previewId. For a named object near the requester, use the current sender's live position; if unavailable use taskAnchor and disclose staleness. Never substitute agentPlayer position or invent coordinates."
     else:
      goal_prompt=active_user_goal_prompt(memory) or (idle_maintenance_prompt() if idle_maintenance_pending else "You are Main, the only reasoning agent. Wait for events or an requester command; never invent activity.")
      if destructive_goal:
       goal_prompt += " This active task is destructive. For an area/line use world.edit.select with mode rect or line, then world.edit.selectionDelete; inspect the preview and commit only with its previewId. For a named object, inspect the requester location and use the exact destroy preview/commit API contract. Never invent coordinates or substitute agentPlayer position."
     model_memory={"summary":"Follow the authoritative active requester task.","openTasks":[],"nextStep":"Execute the active requester assignment from goal; ask for clarification when the current request lacks a required reference.","lastReason":"","blockedGoal":{},"activeUserGoal":compact_value(memory.get("activeUserGoal",{}),300),"lastActions":memory.get("lastActions",[])[-2:] if isinstance(memory.get("lastActions"),list) else [],"lastActionResults":memory.get("lastActionResults",[])[-2:] if isinstance(memory.get("lastActionResults"),list) else [],"gameplayRepairPending":compact_value(memory.get("gameplayRepairPending",{}),250),"gameplayActionRepairAttempts":memory.get("gameplayActionRepairAttempts",0),"lastAgentResult":compact_value(memory.get("lastAgentResult",{}),900),"lastAgentHandoff":compact_value(memory.get("lastAgentHandoff",[]),400),"turn":memory.get("turn",0)}
     context={
      "agentRole":"planner",
      "modelChannel":"planner",
      "requesterPlayer":requester_player_context,
      "goal":goal_prompt+" Use live world/API data. Reuse supplied bounded teamBlocks and alerts; never rescan the same sector or repeat a completed operation. Scanning is a prerequisite only, never completed work. Never claim success without independent world readback.",
      "events":[] if (destructive_goal or main_chat_pending) else [compact_event(x) for x in pending_for_context],
      "teamBlocks":[] if (destructive_goal or main_chat_pending) else last_team_blocks[-50:],
      "teamBlockAlerts":[] if (destructive_goal or main_chat_pending) else last_team_block_alerts[-20:],
      "taskAnchor":task_anchor,
      "snapshot":[],
      "_pendingEventSnapshot":pending_for_context,
      "_immediate_followup":bool(force_main),
      "resources":compact_value(last_state_payload.get("resources.core",{}),500),
      "coreLocations":[{"x":c.get("x"),"y":c.get("y"),"teamId":c.get("teamId")} for c in last_state_payload.get("resources.all",{}).get("cores",[])[:24] if isinstance(c,dict) and c.get("teamId")==next((p.get("team") for p in last_state_payload.get("player.list",{}).get("players",[]) if is_agent_player(p)),None)],
      "players":{"players":[({k:p.get(k) for k in ("id","name","team","x","y","health","dead","unitId")} | ({"tileX":int(float(p["x"])//8),"tileY":int(float(p["y"])//8)} if isinstance(p.get("x"),(int,float)) and isinstance(p.get("y"),(int,float)) else {})) for p in last_state_payload.get("player.list",{}).get("players",[])[:16]]},
      "agentPlayer":next((p for p in live_player_rows if is_agent_player(p)),{}),
      "worldInfo":compact_value(last_state_payload.get("world.info",{}),240),
      "plans":compact_value(last_state_payload.get("plan.list",{}),500),
      "namedPlanState":{"selected":last_state_payload.get("plan.list",{}).get("active"),"selectionIsNotConstruction":True},
      "building":compact_value(last_state_payload.get("build.queue.status",{}),300),
      "buildQueue":compact_value(last_state_payload.get("build.queue.list",{}),700),
      "buildCapability":{"available":bool(last_state_payload.get("build.queue.status")) and not bool(last_state_payload.get("build.queue.status.error")),"buildingSpeed":(last_state_payload.get("build.queue.status",{}) or {}).get("buildingSpeed",0),"updateBuilding":(last_state_payload.get("build.queue.status",{}) or {}).get("updateBuilding",False),"error":last_state_payload.get("build.queue.status.error",{})},
      "actionErrors":[{"op":e.get("op"),"code":(e.get("error") or {}).get("code"),"message":str((e.get("error") or {}).get("message", ""))[:180],"details":compact_value((e.get("error") or {}).get("details",{}),300),"localReason":str(e.get("localReason") or "")[:240],"payload":e.get("payload",{})} for e in relevant_gameplay_action_errors(memory,load_json(FEEDBACK_FILE,{"actionErrors":[]})) if isinstance(e,dict)],
      "recentScans":[] if (destructive_goal or main_chat_pending) else compact_value(load_json(FEEDBACK_FILE,{"recentScans":[]}).get("recentScans",[])[-5:],650),
      "chat":main_chat_pending[:1],
      "chatMode":"gameplay" if main_chat_pending or explicit_goal_state(memory)!="none" else None,
      "maintenanceMode":"idle" if idle_maintenance_pending and not main_chat_pending and explicit_goal_state(memory)=="none" else "explicit_goal" if explicit_goal_state(memory)!="none" else None,
      "workerResult":"\n\n".join(str(row) for row in memory.get("recentWorkerResults",[])[-4:])[:8000],
      "memory":{"turn":memory.get("turn",0)} if main_chat_pending else model_memory
     }
     if main_chat_pending and not agent_present:
      failure="Не выполнено: игровой персонаж Мали пока не найден в player.list. Команда сохранена и будет повторена после подключения."
      execute_actions([{"op":"chat.send","payload":{"message":failure}}],"gameplay-command-preflight",allow_chat=True)
      log("GAMEPLAY_COMMAND_DEFERRED reason=agent_player_not_ready; goal_preserved=true")
      main_chat_pending.clear(); force_main=False
      if isinstance(memory.get("activeUserGoal"),dict):
       memory["activeUserGoal"]["status"]="pending"
       memory["activeUserGoalReplayPending"]=True
       save_json(MEMORY_FILE,memory)
     main_chat_batch=main_chat_pending[:1]
     if main_chat_batch:
      del main_chat_pending[:len(main_chat_batch)]
      context["chat"]=[{k:m.get(k) for k in ("id","time","sequence","playerNamePlain","textPlain")} for m in main_chat_batch if isinstance(m,dict)]
      context["chatMode"]="gameplay"; context["agentRole"]="planner"; context["modelChannel"]="planner"
     chat_count=len(main_chat_batch)
     has_new_input=bool(context["events"]) or bool(context.get("chat")) or bool(force_main)
     last_fallback=float(memory.get("lastProgressFallbackAt",0) or 0)
     cooldown_remaining=max(0.0,30.0-(time.time()-last_fallback)) if last_fallback else 0.0
     should_infer=inference_due(initial_inference_pending,force_main,context["events"],context["chat"],cooldown_remaining,idle_maintenance_pending and context.get("maintenanceMode")=="idle")
     if inference_future is None and world_ready and should_infer:
      context["agentRole"]="planner"; context["modelChannel"]="planner"
      inference_future=inference_executor.submit(infer,context,PLANNER_SYSTEM,MAIN_NUM_PREDICT,PLANNER_THINK,PLANNER_MODEL)
      with watchdog_lock: watchdog_state["main_started"]=time.monotonic()
      pending_context=context; force_main=False; initial_inference_pending=False
      if context.get("maintenanceMode")=="idle":
       last_idle_maintenance_at=time.monotonic(); idle_maintenance_pending=False
       log("IDLE_MAINTENANCE_INFERENCE_STARTED interval_s="+str(int(IDLE_MAINTENANCE_INTERVAL)))
      log("SINGLE_AGENT_CYCLE_SUBMITTED events="+str(len(context["events"]))+" chat="+str(chat_count)+" players="+str(len(context["players"].get("players",[])))+" memory_turn="+str(memory.get("turn",0)))
      metric_log("inference_submitted")
     elif inference_future is None and not has_new_input and not initial_inference_pending:
      log_classified("INFERENCE_IDLE_WAIT","no actionable event/chat; event feed remains active",interval=60)
     last_state=time.monotonic()
    failures=0
    time.sleep(0.1 if urgent or new_feed_chat else 0.25)
   except ApiUnavailable as e:
    log_classified("API_WAIT",str(e),interval=60)
    time.sleep(min(2.0,max(0.25,API_RETRY_AT-time.monotonic())) if API_RETRY_AT else 2.0)
   except Exception as e:
    failures+=1; log("ERROR "+type(e).__name__+": "+str(e)[:400]); time.sleep(min(30,2**min(failures,5)))
 finally:
  for executor in (inference_executor,worker_executor,chat_executor):
   try: executor.shutdown(wait=False,cancel_futures=True)
   except Exception: pass
  PID.unlink(missing_ok=True); log("STOP model_keep_alive_preserved")

if __name__=="__main__": main()
