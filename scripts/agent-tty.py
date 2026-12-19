#!/usr/bin/env python3
"""Compact standard-library TTY client for Mindustry Agent API."""
import argparse, json, os, shlex, sys, urllib.request, urllib.error, uuid
from pathlib import Path
URL=os.environ.get("AGENT_API_URL","http://127.0.0.1:8769/api/v1/agent")
TOKEN_FILE=Path.home()/".local/share/Mindustry/mods/mlogly-agent/agent.token"
def scalar(s):
 try: return json.loads(s)
 except json.JSONDecodeError: return s
def code(s): return Path(s[1:]).expanduser().read_text() if s.startswith("@") else s
def parse(line):
 line=line.strip()
 if line.startswith("{"):
  q=json.loads(line); p=q.get("payload",{}); p["_agentMeta"]=q.get("meta",{}); return q["op"],p
 if line.split(None,1)[0].lower()=="raw":
  parts=line.split(None,2)
  if len(parts)!=3: raise ValueError("usage: raw <op> <payload-json>")
  p=json.loads(parts[2]); p["_agentMeta"]=p.pop("meta",{}); return parts[1],p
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
 def __init__(self,timeout):
  self.timeout=timeout; self.url=URL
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
  except (urllib.error.URLError,TimeoutError,OSError) as e: raise ConnectionError(str(e))
  return json.loads(data)
 def call(self,op,payload,meta=None):
  meta=dict(meta or {})
  if op!="core.getCapabilities":
   if not hasattr(self,"operation_schemas"):
    try:
     caps=self._request("core.getCapabilities",{})
     self.operation_schemas=caps.get("payload",{}).get("operationSchemas",{})
    except (ConnectionError,json.JSONDecodeError):
     self.operation_schemas={}
   schema=self.operation_schemas.get(op,{})
   condition=schema.get("idempotencyCondition")
   required=schema.get("idempotencyKeyRequired",False)
   if required and (condition=="always" or (condition=="payload.commit == true" and payload.get("commit") is True)):
    meta.setdefault("idempotencyKey",str(uuid.uuid4()))
  return self._request(op,payload,meta)
def out(v,pretty): print(json.dumps(v,ensure_ascii=False,indent=2 if pretty else None,separators=None if pretty else (",",":")))
def run(c,line,a,batch=False):
 try:
  op,p=parse(line)
  meta=p.pop("_agentMeta",{})
  if op=="__patch":
   ast=c.call("build.getProgramAst",{"processorId":p["processorId"]}); p2={"processorId":p["processorId"],"expectedProgramRevision":ast["payload"]["programRevision"],"edits":[{"startLine":0,"deleteLineCount":0,"insertText":p["source"]}],"commit":False}; op="build.patchProgram"; r=c.call(op,p2,meta)
  elif op=="__patchast":
   ast=c.call("build.getProgramAst",{"processorId":p["processorId"]}); p.setdefault("expectedProgramRevision",ast["payload"]["programRevision"]); p["commit"]=False; op="build.patchProgramAst"; r=c.call(op,p,meta)
  else: r=c.call(op,p,meta)
 except ValueError as e:
  if not a.quiet: out({"op":"?","status":"error","error":{"code":"INVALID_COMMAND","message":str(e)}} if batch else {"code":"INVALID_COMMAND","message":str(e)},a.pretty)
  return 1
 except (ConnectionError,json.JSONDecodeError) as e:
  if not a.quiet: out({"op":locals().get("op","?"),"status":"error","error":{"code":"NETWORK_ERROR","message":str(e)}} if batch else {"code":"NETWORK_ERROR","message":str(e)},a.pretty)
  return 2
 ok=r.get("status")=="ok"
 if not a.quiet:
  if a.raw: v=r
  elif ok: v={"op":op,"status":"ok","payload":r.get("payload",{})} if batch else r.get("payload",{})
  else: v={"op":op,"status":"error","error":r.get("error",r)} if batch else r.get("error",r)
  out(v,a.pretty)
 return 0 if ok else 1
def repl(c,a):
 try: import readline
 except ImportError: pass
 while True:
  try: line=input("agent> ")
  except EOFError: print(); return 0
  except KeyboardInterrupt: print(); continue
  if line.strip() in ("exit","quit"): return 0
  if line.strip()=="help": print("ping caps ver procs state topo vars pause resume restart stop setvar cmds validate readcell writecell readbank writebank obj trace build patch ast patchast raw"); continue
  if line.strip()=="reconnect":
   try: c=Client(a.timeout); print("connected")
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
 m=ap.add_mutually_exclusive_group(); m.add_argument("--batch",action="store_true"); m.add_argument("--repl",action="store_true")
 ap.add_argument("--timeout",type=float,default=10); ap.add_argument("--raw",action="store_true"); ap.add_argument("--pretty",action="store_true"); ap.add_argument("--quiet",action="store_true"); ap.add_argument("command",nargs=argparse.REMAINDER); a=ap.parse_args()
 try: c=Client(a.timeout)
 except RuntimeError as e: print(e,file=sys.stderr); return 2
 if a.repl: return repl(c,a)
 if a.batch:
  failed=False
  for line in sys.stdin:
   if not line.strip() or line.lstrip().startswith("#"): continue
   try: failed |= run(c,line,a,True)!=0
   except KeyboardInterrupt: failed=True
  return int(failed)
 if not a.command: ap.print_help(); return 0
 return run(c," ".join(a.command),a)
if __name__=="__main__": sys.exit(main())
