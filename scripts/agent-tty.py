#!/usr/bin/env python3
"""Compact standard-library TTY client for Mindustry Agent API."""
import argparse, hashlib, json, os, shlex, signal, sys, time, urllib.request, urllib.error, uuid
from pathlib import Path
URL=os.environ.get("AGENT_API_URL","http://127.0.0.1:8769/api/v1/agent")
TOKEN_FILE=Path.home()/".local/share/Mindustry/mods/mlogly-agent/agent.token"
SESSION_FILE=Path("/tmp/agent-api-session.json")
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
 raise ValueError("unknown command: "+n)
class Client:
 def __init__(self,timeout,args=None):
  self.timeout=timeout; self.url=URL; self.args=args
  token=(TOKEN_FILE.read_text().strip() if TOKEN_FILE.is_file() else "") or os.getenv("AGENT_TOKEN","").strip()
  if not token: raise RuntimeError(f"Agent API token missing: {TOKEN_FILE} or AGENT_TOKEN")
  self.token=token
 def _request(self,op,payload,meta=None):
  envelope={"apiVersion":"1.0","requestId":str(uuid.uuid4()),"op":op,"payload":payload}
  if meta: envelope["meta"]=meta
  body=json.dumps(envelope,separators=(",",":")).encode()
  req=urllib.request.Request(self.url,data=body,headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"},method="POST")
  try:
   with urllib.request.urlopen(req,timeout=self.timeout) as r: data=r.read()
  except urllib.error.HTTPError as e: data=e.read()
  except urllib.error.URLError as e:
   if isinstance(e.reason, (TimeoutError,)) or getattr(e.reason, "errno", None)==110: raise TimeoutError(str(e.reason))
   raise ConnectionError(str(e))
  except TimeoutError: raise
  except OSError as e: raise ConnectionError(str(e))
  return json.loads(data)
 def _session(self):
  try:
   data=json.loads(SESSION_FILE.read_text()) if SESSION_FILE.exists() else {}
   return data if isinstance(data,dict) else {}
  except (OSError,json.JSONDecodeError): return {}
 def _save_session(self,data):
  tmp=SESSION_FILE.with_suffix(".json.tmp")
  tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")))
  tmp.replace(SESSION_FILE)
 def call(self,op,payload,meta=None):
  meta=dict(meta or {})
  args=self.args
  if args and getattr(args,"since",None): meta["since"]=args.since
  elif args and not getattr(args,"no_auto_since",False) and op!="snapshot.create" and not meta.get("since"):
   sid=self._session().get("snapshotId")
   if sid: meta["since"]=sid
  payload=payload or {}
  if op=="snapshot.create" and not payload.get("includeFull") and not payload.get("since"):
   sid=(args.since if args and getattr(args,"since",None) else self._session().get("snapshotId"))
   if sid: payload["since"]=sid
  if op!="core.getCapabilities":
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
     data=self._session(); keys=data.setdefault("idempotency",{})
     digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()
     key=op+":"+digest
     value=args.idempotency_key if args and getattr(args,"idempotency_key",None) else keys.setdefault(key,str(uuid.uuid4()))
     meta["idempotencyKey"]=value; self._save_session(data)
  result=self._request(op,payload,meta)
  if (result or {}).get("status")=="ok":
   data=self._session(); sid=None
   result_meta=(result or {}).get("meta") or {}
   delta=result_meta.get("delta")
   if isinstance(delta,dict): sid=delta.get("snapshotId")
   if op=="snapshot.create": sid=((result or {}).get("payload") or {}).get("snapshotId") or sid
   if op=="snapshot.ack" and not sid: sid=payload.get("snapshotId")
   if sid: data["snapshotId"]=sid; self._save_session(data)
  return result
def out(v,pretty): print(json.dumps(v,ensure_ascii=False,indent=2 if pretty else None,separators=None if pretty else (",",":")),flush=True)
def run(c,line,a,batch=False):
 try:
  if line.strip().startswith("session "):
   parts=shlex.split(line); data=json.loads(SESSION_FILE.read_text()) if SESSION_FILE.exists() else {}
   if parts[1]=="init": data={"corePos":None,"playerPos":None,"processors":[],"snapshotId":None,"idempotency":{}}; c._save_session(data); out({"ok":True,"path":str(SESSION_FILE)},a.pretty); return 0
   if parts[1]=="get": out((data or {}).get(parts[2]),a.pretty); return 0
   if parts[1]=="set": data[parts[2]]=scalar(" ".join(parts[3:])); c._save_session(data); out({"ok":True},a.pretty); return 0
   raise ValueError("usage: session init|get <key>|set <key> <value>")
  op,p=parse(line)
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
 bootstrap=(response_meta.get("bootstrapRequired") is True or (ok and op!="snapshot.create" and delta is None))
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
  if line.strip()=="help": print("ping caps ver procs state topo vars pause resume restart stop setvar cmds validate readcell writecell readbank writebank obj trace build patch ast patchast raw chat send tag snap snapfull place queue"); continue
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
 ap.add_argument("--timeout",type=float,default=10,help="legacy one-shot HTTP timeout")
 ap.add_argument("--timeout-per-op",type=float,default=5,help="maximum HTTP time per batch operation (default: 5s)")
 ap.add_argument("--batch-timeout",type=float,default=60,help="maximum total batch duration (default: 60s)")
 ap.add_argument("--raw",action="store_true"); ap.add_argument("--full",action="store_true"); ap.add_argument("--delta",action="store_true"); ap.add_argument("--pretty",action="store_true"); ap.add_argument("--quiet",action="store_true")
 ap.add_argument("--no-auto-since",action="store_true"); ap.add_argument("--since"); ap.add_argument("--idempotency-key"); ap.add_argument("--auto-ack",action="store_true"); ap.add_argument("command",nargs=argparse.REMAINDER); a=ap.parse_args()
 if a.full and a.delta: ap.error("--full and --delta are mutually exclusive")
 try: c=Client(a.timeout,a)
 except RuntimeError as e: print(e,file=sys.stderr); return 2
 if a.repl: return repl(c,a)
 if a.batch or a.batch_file:
  failed=False; started=time.monotonic(); deadline=started+max(0.001,a.batch_timeout)
  try:
   source=open(a.batch_file,encoding="utf-8") if a.batch_file else sys.stdin
   try:
    for line in source:
     if not line.strip() or line.lstrip().startswith("#"): continue
     remaining=deadline-time.monotonic()
     if remaining<=0:
      if not a.quiet: out({"op":"?","status":"timeout","error":{"code":"BATCH_TIMEOUT","message":"batch deadline exceeded before operation started"}},a.pretty)
      failed=True; continue
     c.timeout=max(0.001,min(a.timeout_per_op,remaining))
     try:
      if hasattr(signal, "setitimer"):
       signal.signal(signal.SIGALRM, lambda _signum, _frame: (_ for _ in ()).throw(TimeoutError("hard per-operation deadline exceeded")))
       signal.setitimer(signal.ITIMER_REAL, c.timeout)
      failed |= run(c,line,a,True)!=0
     except KeyboardInterrupt:
      failed=True
      if not a.quiet: out({"op":"?","status":"error","error":{"code":"INTERRUPTED","message":"operation interrupted"}},a.pretty)
     finally:
      if hasattr(signal, "setitimer"): signal.setitimer(signal.ITIMER_REAL, 0)
   finally:
    if a.batch_file: source.close()
  except OSError as e:
   if not a.quiet: out({"op":"?","status":"error","error":{"code":"BATCH_INPUT","message":str(e)}},a.pretty)
   failed=True
  return int(failed)
 if not a.command: ap.print_help(); return 0
 return run(c," ".join(a.command),a)
if __name__=="__main__": sys.exit(main())
