#!/usr/bin/env python3
"""Compact standard-library TTY client for Mindustry Agent API."""
import argparse, concurrent.futures, difflib, hashlib, json, os, shlex, signal, sys, threading, time, urllib.request, urllib.error, uuid
import re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mlogly_agent_cli import parse_cli_command
URL=os.environ.get("AGENT_API_URL","http://127.0.0.1:8769/api/v1/agent")
TOKEN_FILE=Path.home()/".local/share/Mindustry/mods/mlogly-agent/agent.token"
SESSION_FILE=Path(os.environ.get("AGENT_API_SESSION_FILE", "/tmp/agent-api-session.json"))
SESSION_LOCK=threading.RLock()
OUTPUT_LOCK=threading.Lock()
def scalar(s):
 try: return json.loads(s)
 except json.JSONDecodeError: return s
def code(s): return Path(s[1:]).expanduser().read_text() if s.startswith("@") else s
def parse(line):
 line=line.strip()
 if line.startswith("{"):
  q=json.loads(line) or {}; p=q.get("payload") or {}; p["_agentMeta"]=q.get("meta") or {}; return q["op"],p
 if line.split(None,1)[0].lower()=="raw":
  parts=line.split(None,2)
  if len(parts)!=3: raise ValueError("usage: raw <op> <payload-json>")
  p=json.loads(parts[2]) or {}; p["_agentMeta"]=p.pop("meta",{}) or {}; return parts[1],p
 a=shlex.split(line)
 if not a: raise ValueError("empty command")
 n,x=a[0].lower(),a[1:]
 if n=="raw": return x[0],json.loads(" ".join(x[1:]))
 if n=="help": return "__help",{"query":x}
 if n=="task": return "core.getTaskStatus",{"taskId":x[0]}
 if n=="operation": return "core.getOperationStatus",{"operationId":x[0]}
 if n=="cancel": return "core.cancelTask",{"taskId":x[0]}
 if n=="cancel": return "core.cancelTask",{"taskId":x[0]}
 if n=="validate":
  text=line[len(a[0]):].strip()
  if len(x)==1: text=x[0]
  return "commands.validateCommand",{"code":text}
 if n=="setvar": return "processors.setVar",{"processorId":int(x[0]),"name":x[1],"value":scalar(x[2])}
 if n in ("build","patch","patchast"):
  pid=int(x[0]); src=code(x[1])
  if n=="build": return "build.buildBlock",{"processorId":pid,"code":src,"commit":False}
  if n=="patch": return "__patch",{"processorId":pid,"source":src}
  ast=json.loads(src); return "__patchast",{"processorId":pid,**ast}
 aliases={"ping":("core.ping",{}),"caps":("core.getCapabilities",{}),"ver":("core.getVersion",{}),"procs":("processors.list",{}),"cmds":("commands.listCommands",{})}
 if n=="scan": return "abstract.scanRegion",{"rect":{"x1":int(x[0]),"y1":int(x[1]),"x2":int(x[2]),"y2":int(x[3])}}
 if n=="desc": return "abstract.describeRegion",{"x":int(x[0]),"y":int(x[1]),"radius":int(x[2])}
 if n=="descb": return "abstract.describeBlock",{"x":int(x[0]),"y":int(x[1])}
 if n=="power": return "abstract.estimatePower",{"rect":{"x1":int(x[0]),"y1":int(x[1]),"x2":int(x[2]),"y2":int(x[3])}}
 if n=="tile": return "world.query.tile",{"x":int(x[0]),"y":int(x[1])}
 if n=="place": return "world.edit.place",{"blocks":[{"x":int(x[0]),"y":int(x[1]),"type":x[2],**({"rotation":int(x[3])} if len(x)>3 else {})}],"mode":"single"}
 if n=="queue":
  if x[0].startswith("@"): raw=Path(x[0][1:]).expanduser().read_text()
  elif x[0].lstrip().startswith("{"): raw=x[0]
  else:
   candidate=Path(x[0]).expanduser()
   raw=candidate.read_text() if candidate.is_file() else x[0]
  q=json.loads(raw); return "build.queue.add",q
 if n in ("qlist","qstatus","qclear","qpause","qresume"):
  return {"qlist":"build.queue.list","qstatus":"build.queue.status","qclear":"build.queue.clear","qpause":"build.queue.pause","qresume":"build.queue.resume"}[n],{}
 if n=="snap": return "snapshot.create",{**({"since":x[0]} if x and x[0] else {}),"categories":x[1].split(",") if len(x)>1 else ["messages","blockChanges","chat"]}
 if n=="snapfull": return "snapshot.create",{"includeFull":True,"categories":["messages","blockChanges","attention","playerChanges","chat","resources","displays"]}
 if n=="ack": return "snapshot.ack",{"snapshotId":x[0]}
 if n=="tag":
  parts=line.split(None,2)
  raw_events=parts[2] if len(parts)>2 else ""
  events=json.loads(raw_events) if raw_events.lstrip().startswith("[") else (raw_events.split(",") if raw_events else [])
  return "tags.register",{"tag":x[0],"events":events}
 if n=="ore": return "abstract.findOre",{"ore":x[0],"radius":int(x[1])}
 if n=="find": return "abstract.findFreeArea",{"size":{"w":int(x[0]),"h":int(x[1])}}
 if n=="res": return "resources.core",{}
 if n=="players": return "player.list",{}
 if n=="chat":
  if x and x[0]=="send": return "chat.send",{"message":" ".join(x[1:])}
  return "chat.messages",{}
 if n=="state" or n=="vars": return ("processors.getState" if n=="state" else "processors.getVars"),{"processorId":int(x[0])}
 if n=="caps" and x: return "processors.getCapabilities",{"processorId":int(x[0])}
 if n in aliases: return aliases[n]
 ids={"state":"processors.getState","topo":"processors.getTopology","vars":"processors.getVars","pause":"processors.pause","resume":"processors.resume","restart":"processors.restart","stop":"processors.stop","ast":"build.getProgramAst"}
 if n in ids: return ids[n],{"processorId":int(x[0])}
 if n in ("readcell","readbank","writecell","writebank"):
  op="memory."+{"readcell":"readCell","readbank":"readBank","writecell":"writeCell","writebank":"writeBank"}[n]
  p={"processorId":int(x[0]),"address":int(x[2])}
  if x[1].isdigit(): p["memoryId"]=int(x[1])
  else: p["linkName"]=x[1]
  if n.startswith("write"): p["value"]=scalar(x[3])
  return op,p
 if n=="obj": return "objects.getState",{"objectId":f"building:{int(x[0])}"}
 if n=="trace": return "debug.getTrace",{"sessionId":x[0],**({"limit":int(x[1])} if len(x)>1 else {})}
 # Model-generated operations use command syntax, not JSON payload objects.
 if "." in n and re.fullmatch(r"[a-z][a-z0-9_.-]*", n):
  op,payload=parse_cli_command(line)
  if isinstance(payload.get("meta"),dict): payload["_agentMeta"]=payload.pop("meta")
  return op,payload
 raise ValueError("unknown command: "+n)
class Client:
 def __init__(self,timeout,args=None):
  self.timeout=timeout; self.url=URL; self.args=args
  token=os.getenv("AGENT_TOKEN","").strip() or (TOKEN_FILE.read_text().strip() if TOKEN_FILE.is_file() else "")
  if not token: raise RuntimeError(f"Agent API token missing: {TOKEN_FILE} or AGENT_TOKEN")
  self.token=token
  self.schema_lock=threading.Lock()
 def _request(self,op,payload,meta=None):
  envelope={"apiVersion":"1.0","requestId":str(uuid.uuid4()),"op":op,"payload":payload}
  if meta: envelope["meta"]=meta
  body=json.dumps(envelope,separators=(",",":")).encode()
  req=urllib.request.Request(self.url,data=body,headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"},method="POST")
  for attempt in range(6):
   try:
    with urllib.request.urlopen(req,timeout=self.timeout) as r: data=r.read()
   except urllib.error.HTTPError as e: data=e.read()
   except urllib.error.URLError as e:
    if isinstance(e.reason, (TimeoutError,)) or getattr(e.reason, "errno", None)==110: raise TimeoutError(str(e.reason))
    raise ConnectionError(str(e))
   except TimeoutError: raise
   except OSError as e: raise ConnectionError(str(e))
   result=json.loads(data)
   error=result.get("error") or {}
   details=error.get("details") or {}
   if error.get("code")!="RATE_LIMITED" or attempt==5: return result
   retry_ms=details.get("retryAfterMs",100)
   time.sleep(max(0.05,min(2.0,float(retry_ms)/1000.0+0.05)))
  return result
 def _session(self):
  with SESSION_LOCK:
   try:
    data=json.loads(SESSION_FILE.read_text()) if SESSION_FILE.exists() else {}
    return data if isinstance(data,dict) else {}
   except (OSError,json.JSONDecodeError): return {}
 def _save_session(self,data):
  with SESSION_LOCK:
   tmp=SESSION_FILE.with_suffix(".json.tmp")
   tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")))
   tmp.replace(SESSION_FILE)
 def call(self,op,payload,meta=None):
  meta=dict(meta or {})
  args=self.args
  if args and getattr(args,"since",None): meta["since"]=args.since
  elif args and not getattr(args,"no_auto_since",False) and op not in ("snapshot.create", "core.getTaskStatus", "core.getOperationStatus", "core.cancelTask") and not meta.get("since"):
   sid=self._session().get("snapshotId")
   if sid: meta["since"]=sid
  payload=payload or {}
  if op=="snapshot.create" and not payload.get("includeFull") and not payload.get("since"):
   sid=(args.since if args and getattr(args,"since",None) else self._session().get("snapshotId"))
   if sid: payload["since"]=sid
  if op not in ("core.getCapabilities", "core.getTaskStatus", "core.getOperationStatus", "core.cancelTask"):
   if not hasattr(self,"operation_schemas"):
    with self.schema_lock:
     if not hasattr(self,"operation_schemas"):
      try:
       cap_meta={"since":meta["since"]} if meta.get("since") else {}
       caps=self._request("core.getCapabilities",{},cap_meta) or {}
       self.operation_schemas=((caps.get("payload") or {}).get("operationSchemas") or {})
       if caps.get("status")=="ok":
        cap_meta=caps.get("meta") or {}; cap_delta=cap_meta.get("delta")
        if isinstance(cap_delta,dict) and cap_delta.get("snapshotId"):
         data=self._session(); data["snapshotId"]=cap_delta["snapshotId"]; self._save_session(data)
      except (ConnectionError,json.JSONDecodeError):
       self.operation_schemas={}
   schema=(self.operation_schemas or {}).get(op,{}) or {}
   condition=schema.get("idempotencyCondition")
   required=schema.get("idempotencyKeyRequired",False)
   if required and (condition=="always" or (condition=="payload.commit == true" and payload.get("commit") is True)):
    if not meta.get("idempotencyKey"):
     # A payload hash is not an idempotency identity: it made every future
     # identical build/move/config action replay the first response forever.
     # Generate one key per invocation; _request keeps that key across its
     # internal HTTP retries, so transport retries remain idempotent.
     value=args.idempotency_key if args and getattr(args,"idempotency_key",None) else str(uuid.uuid4())
     meta["idempotencyKey"]=value
  if op not in ("core.getCapabilities", "core.getTaskStatus", "core.getOperationStatus", "core.cancelTask"):
   meta["async"] = True
   meta.setdefault("asyncThresholdMs", int(getattr(args,"running_after",1.0)*1000) if args else 1000)
   meta.setdefault("timeoutMs", int(getattr(args,"task_timeout",5.0)*1000) if args else 5000)
  result=self._request(op,payload,meta)
  if (result or {}).get("status")=="partial" and ((result.get("payload") or {}).get("taskId")):
   task_id=result["payload"]["taskId"]
   initial_task=result["payload"]
   if not (args and getattr(args,"quiet",False)):
    out({"op":op,"status":"RUNNING","payload":initial_task},bool(args and getattr(args,"pretty",False)))
   deadline=time.monotonic()+(getattr(args,"task_timeout",5.0) if args else 5.0)
   while time.monotonic()<deadline:
    time.sleep(0.2)
    status=self._request("core.getTaskStatus",{"taskId":task_id})
    task=((status.get("payload") or {}).get("task") or {})
    if task.get("state")=="SUCCEEDED":
     result={"status":"ok","payload":task.get("result") or {},"meta":status.get("meta") or result.get("meta") or {}}
     break
    if task.get("state")=="FAILED":
     result={"status":"error","error":task.get("error") or {"code":"TASK_FAILED"},"meta":result.get("meta") or {}}
     break
    if task.get("state")=="CANCELLED":
     result={"status":"error","error":{"code":"CANCELLED","message":"Task was cancelled before execution"},"meta":result.get("meta") or {}}
     break
    if status.get("status")!="ok":
     result={"status":"error","error":status.get("error") or {"code":"TASK_STATUS_FAILED"}}
     break
    if task.get("state")=="TIMEOUT":
     result={"status":"timeout","payload":task,"error":{"code":"TIMEOUT","message":"Task exceeded its time limit; it is still running"}}
     break
  elif (result or {}).get("status")=="partial" and ((result.get("payload") or {}).get("operationId")):
   operation_id=result["payload"]["operationId"]
   initial_operation=result["payload"]
   if not (args and getattr(args,"quiet",False)):
    out({"op":op,"status":"RUNNING","payload":initial_operation},bool(args and getattr(args,"pretty",False)))
   deadline=time.monotonic()+(getattr(args,"task_timeout",5.0) if args else 5.0)
   while time.monotonic()<deadline:
    time.sleep(0.2)
    status=self._request("core.getOperationStatus",{"operationId":operation_id})
    operation=((status.get("payload") or {}).get("operation") or {})
    state=operation.get("state")
    if state=="COMPLETED":
     result={"status":"ok","payload":operation.get("payload") or {},"meta":status.get("meta") or result.get("meta") or {}}
     break
    if state=="FAILED":
     result={"status":"error","error":operation.get("error") or {"code":"OPERATION_FAILED"},"meta":status.get("meta") or {}}
     break
    if state not in ("RUNNING", "COMPLETED", "FAILED") and status.get("status")=="ok":
     result={"status":"error","error":{"code":"OPERATION_STATE_UNKNOWN","state":state}}
     break
    if status.get("status")!="ok":
     result={"status":"error","error":status.get("error") or {"code":"OPERATION_STATUS_FAILED"}}
     break
   else:
    result={"status":"timeout","payload":{"operationId":operation_id,"state":"TIMEOUT","stillRunning":True,"call":{"op":op,"payloadPreview":json.dumps(payload,ensure_ascii=False)[:512]}},"error":{"code":"TIMEOUT","message":"Mutation is still running; query operation <operationId> before retrying"}}
  if (result or {}).get("status")=="ok":
   data=self._session(); sid=None
   result_meta=(result or {}).get("meta") or {}
   delta=result_meta.get("delta")
   if isinstance(delta,dict): sid=delta.get("snapshotId")
   if op=="snapshot.create": sid=((result or {}).get("payload") or {}).get("snapshotId") or sid
   if op=="snapshot.ack" and not sid: sid=payload.get("snapshotId")
   if sid: data["snapshotId"]=sid; self._save_session(data)
  return result
def help_result(c,query):
 caps=c.call("core.getCapabilities",{}) or {}
 if caps.get("status")!="ok": return {"error":"HELP_UNAVAILABLE","cause":caps.get("error") or {"message":"capabilities request failed"}}
 schemas=((caps.get("payload") or {}).get("operationSchemas") or {})
 if query and query[0].lower()=="command": query=query[1:]; is_command=True
 else: is_command=False
 if not query:
  commands=c.call("commands.listCommands",{}) or {}
  if commands.get("status")!="ok": return {"error":"HELP_UNAVAILABLE","cause":commands.get("error") or {"message":"command registry request failed"}}
  rows=((commands.get("payload") or {}).get("commands") or [])
  return {"usage":"help [operation] [payload.field[.nested]] | help command [commandId] [argument] | task <taskId> | operation <operationId> | cancel <taskId>","operations":sorted(schemas),"commands":[{"commandId":x.get("commandId"),"displayName":x.get("displayName"),"category":x.get("category"),"syntax":x.get("syntax"),"schemaComplete":x.get("schemaComplete")} for x in rows]}
 target=query[0]; tail=query[1:]
 operation_name=next((name for name in schemas if name.lower()==target.lower()),None)
 if operation_name:
  schema=schemas[operation_name]
  for part in tail:
   parts=[value for value in part.replace("payload.","").split(".") if value and value not in ("payload","request")]
   for field in parts:
    node=schema.get("payloadSchema") or schema
    schema=node.get("items") if field=="items" else (node.get("properties") or {}).get(field)
    if not isinstance(schema,dict): return {"error":"SCHEMA_PATH_NOT_FOUND","operation":target,"requested":part}
  return {"operation":operation_name,"schema":schema}
 target=target.lower()
 commands=c.call("commands.listCommands",{}) or {}; rows=((commands.get("payload") or {}).get("commands") or [])
 by_id={str(x.get("commandId","")):x for x in rows}
 if target in by_id:
  detail=c.call("commands.getCommandArgs",{"commandId":target}) or {}; desc=((detail.get("payload") or {}).get("command") or by_id[target])
  if tail:
   name=tail[0]; arg=next((x for x in desc.get("arguments",[]) if x.get("name")==name),None)
   return {"commandId":target,"argument":arg} if arg else {"error":"ARGUMENT_NOT_FOUND","commandId":target,"argument":name,"available":[x.get("name") for x in desc.get("arguments",[])]}
  return {"command":desc}
 choices=list(schemas)+list(by_id); return {"error":"HELP_TARGET_NOT_FOUND","target":target,"suggestions":difflib.get_close_matches(target,choices,n=5,cutoff=.35)}
def out(v,pretty):
 with OUTPUT_LOCK: print(json.dumps(v,ensure_ascii=False,indent=2 if pretty else None,separators=None if pretty else (",",":")),flush=True)
def render_cli_argv(arguments):
 return shlex.join([str(value) for value in arguments])


def run(c,line,a,batch=False):
 try:
  if line.strip().startswith("session "):
   parts=shlex.split(line); data=json.loads(SESSION_FILE.read_text()) if SESSION_FILE.exists() else {}
   if parts[1]=="init": data={"corePos":None,"playerPos":None,"processors":[],"snapshotId":None,"idempotency":{}}; c._save_session(data); out({"ok":True,"path":str(SESSION_FILE)},a.pretty); return 0
   if parts[1]=="get": out((data or {}).get(parts[2]),a.pretty); return 0
   if parts[1]=="set": data[parts[2]]=scalar(" ".join(parts[3:])); c._save_session(data); out({"ok":True},a.pretty); return 0
   raise ValueError("usage: session init|get <key>|set <key> <value>")
  op,p=parse(line)
  if op=="__help":
   if not a.quiet: out(help_result(c,p.get("query") or []),a.pretty)
   return 0
  meta=p.pop("_agentMeta",{}) or {}
  if a.idempotency_key: meta["idempotencyKey"]=a.idempotency_key
  if op=="__patch":
   ast=c.call("build.getProgramAst",{"processorId":p["processorId"]}); p2={"processorId":p["processorId"],"expectedProgramRevision":ast["payload"]["programRevision"],"edits":[{"startLine":0,"deleteLineCount":0,"insertText":p["source"]}],"commit":False}; op="build.patchProgram"; r=c.call(op,p2,meta)
  elif op=="__patchast":
   ast=c.call("build.getProgramAst",{"processorId":p["processorId"]}); p.setdefault("expectedProgramRevision",ast["payload"]["programRevision"]); p["commit"]=False; op="build.patchProgramAst"; r=c.call(op,p,meta)
  else: r=c.call(op,p,meta)
  if op=="snapshot.create" and a.auto_ack and (r or {}).get("status")=="ok":
   sid=((r or {}).get("payload") or {}).get("snapshotId")
   if sid:
    ack=c.call("snapshot.ack",{"snapshotId":sid})
    if (ack or {}).get("status")=="ok":
     data=(json.loads(SESSION_FILE.read_text()) if SESSION_FILE.exists() else {}) or {}; data["snapshotId"]=sid; SESSION_FILE.write_text(json.dumps(data))
 except ValueError as e:
  if not a.quiet: out({"op":"?","status":"error","error":{"code":"INVALID_COMMAND","message":str(e)}} if batch else {"code":"INVALID_COMMAND","message":str(e)},a.pretty)
  return 1
 except TimeoutError as e:
  if not a.quiet: out({"op":locals().get("op","?"),"status":"timeout","error":{"code":"TIMEOUT","message":str(e)}} if batch else {"code":"TIMEOUT","message":str(e)},a.pretty)
  return 2
 except (ConnectionError,json.JSONDecodeError) as e:
  if not a.quiet: out({"op":locals().get("op","?"),"status":"error","error":{"code":"NETWORK_ERROR","message":str(e)}} if batch else {"code":"NETWORK_ERROR","message":str(e)},a.pretty)
  return 2
 except Exception as e:
  if not a.quiet: out({"op":locals().get("op","?"),"status":"error","error":{"code":"INTERNAL_ERROR","message":str(e)}} if batch else {"code":"INTERNAL_ERROR","message":str(e)},a.pretty)
  return 2
 r=r or {}; response_meta=r.get("meta") or {}; response_payload=r.get("payload") or {}
 ok=r.get("status")=="ok"
 delta=response_meta.get("delta")
 bootstrap=response_meta.get("bootstrapRequired") is True
 if bootstrap:
  hint=response_meta.get("bootstrapHint") or "bootstrap required: run `agent-tty snapfull` once"
  print(str(hint),file=sys.stderr)
 if not ok and not bootstrap:
  err=r.get("error") or {}; code=err.get("code")
  hints={"SURVIVAL_USE_QUEUE":"use: agent-tty queue <json>","BOOTSTRAP_REQUIRED":"use: agent-tty snapfull","MISSING_SINCE":"use --since <id> or run snapfull once"}
  if code in hints: print("hint: "+hints[code],file=sys.stderr)
 if not a.quiet:
  if a.full or a.raw: v=r
  elif a.delta: v=delta
  elif ok: v={"op":op,"status":"ok","payload":response_payload} if batch else response_payload
  elif r.get("status")=="timeout": v={"op":op,"status":"TIMEOUT","payload":r.get("payload") or {},"error":r.get("error") or {"code":"TIMEOUT"}}
  else: v={"op":op,"status":"error","error":r.get("error") or r} if batch else (r.get("error") or r)
  out(v,a.pretty)
 return 0 if (ok or bootstrap) else 1
def repl(c,a):
 try: import readline
 except ImportError: pass
 while True:
  try: line=input("agent> ")
  except EOFError: print(); return 0
  except KeyboardInterrupt: print(); continue
  if line.strip() in ("exit","quit"): return 0
  if line.strip().lower().startswith("help"): run(c,line,a); continue
  if line.strip()=="reconnect":
   try: c=Client(a.timeout,a); print("connected")
   except RuntimeError as e: print(e,file=sys.stderr)
   continue
  if line.strip():
   try: run(c,line,a)
   except KeyboardInterrupt: print("\ninterrupted")
def main():
 ap=argparse.ArgumentParser(description="Compact Agent API TTY client",formatter_class=argparse.RawDescriptionHelpFormatter,epilog="""Memory aliases (IDs, not tile coordinates):
  readcell <processorId> <memoryId|linkName> <addr>
  writecell <processorId> <memoryId|linkName> <addr> <value>
  readbank <processorId> <memoryId|linkName> <addr>
  writebank <processorId> <memoryId|linkName> <addr> <value>

The first argument is processorId; the second is memoryId or linkName.
world.* operations use world tile coordinates (x, y), a separate space.""")
 m=ap.add_mutually_exclusive_group(); m.add_argument("--batch",action="store_true"); m.add_argument("--batch-file",metavar="PATH"); m.add_argument("--repl",action="store_true")
 ap.add_argument("--timeout",type=float,default=30,help="HTTP connection timeout")
 ap.add_argument("--running-after",type=float,default=1.0,help="emit RUNNING after this many seconds (default: 1)")
 ap.add_argument("--task-timeout",type=float,default=5.0,help="task time limit in seconds (default: 5)")
 ap.add_argument("--parallel",action="store_true",help="run batch input concurrently")
 ap.add_argument("--jobs",type=int,default=10,help="parallel batch workers, 1-10 (default: 10)")
 ap.add_argument("--timeout-per-op",type=float,default=5,help="maximum HTTP time per batch operation (default: 5s)")
 ap.add_argument("--batch-timeout",type=float,default=60,help="maximum total batch duration (default: 60s)")
 ap.add_argument("--raw",action="store_true"); ap.add_argument("--full",action="store_true"); ap.add_argument("--delta",action="store_true"); ap.add_argument("--pretty",action="store_true"); ap.add_argument("--quiet",action="store_true")
 ap.add_argument("--no-auto-since",action="store_true"); ap.add_argument("--since"); ap.add_argument("--idempotency-key"); ap.add_argument("--auto-ack",action="store_true"); ap.add_argument("command",nargs=argparse.REMAINDER); a=ap.parse_args()
 if a.full and a.delta: ap.error("--full and --delta are mutually exclusive")
 if not 1 <= a.jobs <= 10: ap.error("--jobs must be between 1 and 10")
 if not 0.05 <= a.running_after <= 10 or not 0.1 <= a.task_timeout <= 30 or a.running_after >= a.task_timeout: ap.error("--running-after must be 0.05-10s, --task-timeout 0.1-30s, and running-after must be lower")
 if a.parallel and not (a.batch or a.batch_file): ap.error("--parallel requires --batch or --batch-file")
 try: c=Client(a.timeout,a)
 except RuntimeError as e: print(e,file=sys.stderr); return 2
 if a.repl: return repl(c,a)
 if a.batch or a.batch_file:
  failed=False; started=time.monotonic(); deadline=started+max(0.001,a.batch_timeout)
  try:
   source=open(a.batch_file,encoding="utf-8") if a.batch_file else sys.stdin
   try:
    lines=[line for line in source if line.strip() and not line.lstrip().startswith("#")]
    if a.parallel:
     with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs,thread_name_prefix="agent-tty") as pool:
      futures=[pool.submit(run,c,line,a,True) for line in lines]
      for future in concurrent.futures.as_completed(futures):
       try: failed |= future.result()!=0
       except Exception: failed=True
    else:
     for line in lines:
      remaining=deadline-time.monotonic()
      if remaining<=0:
       if not a.quiet: out({"op":"?","status":"timeout","error":{"code":"BATCH_TIMEOUT","message":"batch deadline exceeded before operation started"}},a.pretty)
       failed=True; continue
      c.timeout=max(0.001,min(a.timeout_per_op,remaining))
      try:
       failed |= run(c,line,a,True)!=0
      except KeyboardInterrupt:
       failed=True
       if not a.quiet: out({"op":"?","status":"error","error":{"code":"INTERRUPTED","message":"operation interrupted"}},a.pretty)
   finally:
    if a.batch_file: source.close()
  except OSError as e:
   if not a.quiet: out({"op":"?","status":"error","error":{"code":"BATCH_INPUT","message":str(e)}},a.pretty)
   failed=True
  return int(failed)
 if not a.command: ap.print_help(); return 0
 return run(c,render_cli_argv(a.command),a)
if __name__=="__main__": sys.exit(main())
