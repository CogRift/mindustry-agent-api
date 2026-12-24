#!/usr/bin/env python3
"""Exercise the Agent API against real Mindustry processors and memory blocks."""
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

URL = os.environ["MLOGLY_AGENT_URL"]
TOKEN = os.environ["MLOGLY_TOKEN"]
micro_id, cell_id, logic_id, bank_id = map(int, sys.argv[1:5])
peer_logic_id = int(sys.argv[5]) if len(sys.argv) > 5 else None


def post(op, payload, meta):
    for attempt in range(6):
        body = {"apiVersion": "1.0", "requestId": str(uuid.uuid4()),
                "op": op, "payload": payload, "meta": meta}
        req = urllib.request.Request(
            URL, data=json.dumps(body, separators=(",", ":")).encode(),
            headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                envelope = json.loads(response.read())
        except urllib.error.HTTPError as error:
            envelope = json.loads(error.read())
        error = envelope.get("error") or {}
        if error.get("code") == "RATE_LIMITED" and attempt < 5:
            delay = error.get("details", {}).get("retryAfterMs", 250)
            time.sleep(max(0.05, delay / 1000.0 + 0.05))
            continue
        return envelope
    raise AssertionError(f"{op}: rate limit retry budget exhausted")


def request(op, payload=None, key=None, session=None):
    meta = {"timeoutMs": 10000}
    if key:
        meta["idempotencyKey"] = key
    if session:
        meta["sessionId"] = session
    envelope = post(op, payload or {}, meta)
    if envelope.get("status") != "ok":
        raise AssertionError(f"{op}: {envelope}")
    return envelope["payload"]


def rejects(op, payload, code, key=None):
    meta = {"timeoutMs": 10000}
    if key:
        meta["idempotencyKey"] = key
    envelope = post(op, payload, meta)
    assert envelope.get("status") == "error", envelope
    assert envelope.get("error", {}).get("code") == code, envelope


# Live discovery, processor state, topology and variables.
listed = request("processors.list", {"offset": 0, "limit": 100})
expected_processor_count = 3 if peer_logic_id is not None else 2
assert listed["total"] == expected_processor_count, listed
ids = {item["processorId"] for item in listed["processors"]}
expected_ids = {micro_id, logic_id} | ({peer_logic_id} if peer_logic_id is not None else set())
assert expected_ids.issubset(ids), listed
micro = request("processors.getState", {"processorId": micro_id})
logic = request("processors.getState", {"processorId": logic_id})
assert micro["blockName"] == "micro-processor" and logic["blockName"] == "logic-processor", (micro, logic)
assert not micro["enabled"] and not logic["enabled"], (micro, logic)
assert micro["instructionCount"] >= 1 and logic["instructionCount"] >= 1, (micro, logic)
topology = request("processors.getTopology", {"processorId": micro_id})
assert topology["linkCount"] == 1 and topology["links"][0]["valid"], topology
cell_link_name = topology["links"][0]["name"]
variables = request("processors.getVars", {"processorId": micro_id})
assert any(item["name"] == "mlogly_probe" for item in variables["variables"]), variables

# The compiler-facing runtime command catalog must be complete and versioned.
command_catalog = request("commands.listCommands")
assert command_catalog["total"] >= 45, command_catalog
native_commands = [
    command for command in command_catalog["commands"]
    if command.get("source") == "mindustry-v160.5"
]
assert native_commands and all(command.get("schemaComplete") for command in native_commands), native_commands
assert all(command.get("effectMetadataAvailable") for command in native_commands), native_commands
assert all(command.get("costModel", {}).get("available") for command in native_commands), native_commands
native_ids = {command["commandId"] for command in native_commands}
assert "noop" not in native_ids and "#" not in native_ids, native_ids

# Full-program validation: every native statement receives typed, effect and cost contracts.
multi_program = "\n".join([
    "set mlogly_api_result 14",
    "op add mlogly_api_sum 2 3",
    'print "compiler-api-ok"',
])
multi_validation = request("commands.validateCommand", {
    "processorId": micro_id,
    "code": multi_program,
})
assert multi_validation["valid"], multi_validation
assert multi_validation["validationComplete"], multi_validation
assert multi_validation["executableStatementCount"] == 3, multi_validation
assert len(multi_validation["statements"]) == 3, multi_validation
assert [row["commandId"] for row in multi_validation["statements"]] == ["set", "op", "print"], multi_validation
assert multi_validation["effectMetadataAvailable"], multi_validation
assert multi_validation["effectClasses"] == ["nonIdempotentWrite"], multi_validation
assert multi_validation["costModel"]["available"], multi_validation
assert multi_validation["estimatedCost"] == 3, multi_validation
assert multi_validation["estimatedCostScope"] == "program-native-statements", multi_validation

# Dynamic symbols are not rejected syntactically, but they prevent a false complete type claim.
dynamic_validation = request("commands.validateCommand", {
    "processorId": micro_id,
    "code": "wait mlogly_runtime_delay",
})
assert dynamic_validation["valid"], dynamic_validation
assert not dynamic_validation["validationComplete"], dynamic_validation
assert any(
    diagnostic["code"] == "NATIVE_ARGUMENT_NUMERIC_EXPRESSION_UNRESOLVED"
    for diagnostic in dynamic_validation["argumentDiagnostics"]
), dynamic_validation

# Statically known invalid literals are rejected, with statement/argument provenance.
invalid_validation = request("commands.validateCommand", {
    "processorId": micro_id,
    "code": 'wait "not-a-number"',
})
assert not invalid_validation["valid"], invalid_validation
assert any(
    diagnostic["code"] == "NATIVE_ARGUMENT_TYPE_MISMATCH"
    for diagnostic in invalid_validation["argumentDiagnostics"]
), invalid_validation

print("Native command API: complete pinned registry, three-statement validation, effect join and unresolved-runtime handling OK")

# Processor variable mutation and idempotent replay.
var_payload = {"processorId": micro_id, "name": "mlogly_probe", "value": 99}
var_result = request("processors.setVar", var_payload, "world-smoke-set-var-1")
assert var_result["newValue"] == 99, var_result
operation_before_replay = request("core.getOperationStatus", {"idempotencyKey": "world-smoke-set-var-1"})["operation"]
assert operation_before_replay["state"] == "COMPLETED", operation_before_replay
replay_envelope = post("processors.setVar", var_payload, {"timeoutMs": 10000,
    "idempotencyKey": "world-smoke-set-var-1"})
assert replay_envelope.get("status") == "ok", replay_envelope
replay = replay_envelope["payload"]
assert replay["operationId"] == operation_before_replay["operationId"], replay
assert replay["state"] == "COMPLETED", replay
assert replay_envelope.get("meta", {}).get("idempotencyReplay") is True, replay_envelope
assert replay_envelope.get("meta", {}).get("responseBodyRetained") is False, replay_envelope
rejects("processors.setVar", {"processorId": micro_id, "name": "@counter", "value": 0},
        "READ_ONLY_SYMBOL", "world-smoke-readonly-symbol-1")

# Native MemoryBuild reads/writes through both memory block capacities.
cell_payload = {"processorId": micro_id, "memoryId": cell_id, "address": 7, "value": 42.5}
cell_write = request("memory.writeCell", cell_payload, "world-smoke-cell-write-1")
assert cell_write["written"] and cell_write["newValue"] == 42.5, cell_write
cell_operation = request("core.getOperationStatus", {"idempotencyKey": "world-smoke-cell-write-1"})["operation"]
cell_replay = post("memory.writeCell", cell_payload, {"timeoutMs": 10000,
    "idempotencyKey": "world-smoke-cell-write-1"})
assert cell_replay.get("status") == "ok", cell_replay
assert cell_replay["payload"]["operationId"] == cell_operation["operationId"], cell_replay
assert cell_replay.get("meta", {}).get("idempotencyReplay") is True, cell_replay
cell_read = request("memory.readCell", {
    "processorId": micro_id, "linkName": cell_link_name, "address": 7
})
assert cell_read["value"] == 42.5 and cell_read["capacity"] == 64, cell_read

bank_payload = {"processorId": logic_id, "memoryId": bank_id, "address": 17, "value": 512.25}
bank_write = request("memory.writeBank", bank_payload, "world-smoke-bank-write-1")
assert bank_write["written"] and bank_write["newValue"] == 512.25, bank_write
bank_read = request("memory.readBank", {k: v for k, v in bank_payload.items() if k != "value"})
assert bank_read["value"] == 512.25 and bank_read["capacity"] == 512, bank_read
if peer_logic_id is not None:
    peer_bank_read = request("memory.readBank", {
        "processorId": peer_logic_id, "memoryId": bank_id, "address": 17
    })
    assert peer_bank_read["value"] == 512.25 and peer_bank_read["capacity"] == 512, peer_bank_read

rejects("memory.readCell", {"processorId": micro_id, "memoryId": cell_id, "address": 64}, "INVALID_PAYLOAD")
rejects("memory.readCell", {"processorId": logic_id, "memoryId": bank_id, "address": 0}, "MEMORY_KIND_MISMATCH")
rejects("memory.readCell", {"processorId": micro_id, "memoryId": bank_id, "address": 0}, "LINK_NOT_AVAILABLE")

# Building schema and optimistic revision-checked mutation.
object_id = f"building:{micro_id}"
schema = request("objects.getSchema", {"objectType": "building"})
assert any(p["name"] == "enabled" and p["writable"] for p in schema["properties"]), schema
state = request("objects.getState", {"objectId": object_id})
updated = request("objects.setState", {
    "objectId": object_id, "property": "enabled", "value": True,
    "expectedRevision": state["revision"],
}, "world-smoke-object-enabled-1")
assert updated["value"] is True, updated
rejects("objects.setState", {
    "objectId": object_id, "property": "enabled", "value": False,
    "expectedRevision": state["revision"],
}, "STALE_OBJECT_REVISION", "world-smoke-stale-object-1")

# Logic object values include teams and content, not only buildings and units.
team_state = request("objects.getState", {"objectId": "team:1"})
assert team_state["objectType"] == "team" and team_state["id"] == 1, team_state
assert team_state["name"] == "sharded" and team_state["properties"], team_state
assert all(not prop["writable"] for prop in team_state["properties"]), team_state

copper_state = request("objects.getState", {"objectId": "content:item:0"})
assert copper_state["objectType"] == "content", copper_state
assert copper_state["contentType"] == "item" and copper_state["name"] == "copper", copper_state
assert all(not prop["writable"] for prop in copper_state["properties"]), copper_state
team_schema = request("objects.getSchema", {"objectType": "team"})
content_schema = request("objects.getSchema", {"objectType": "content"})
assert team_schema["schemaRevision"] == team_state["schemaRevision"], (team_schema, team_state)
assert content_schema["schemaRevision"] == copper_state["schemaRevision"], (content_schema, copper_state)

# Pause/resume/stop/restart exercise native processor lifecycle.
assert request("processors.pause", {"processorId": logic_id}, "world-smoke-pause-1")["enabled"] is False
assert request("processors.resume", {"processorId": logic_id}, "world-smoke-resume-1")["enabled"] is True
assert request("processors.stop", {"processorId": logic_id}, "world-smoke-stop-1")["enabled"] is False
assert request("processors.restart", {"processorId": logic_id}, "world-smoke-restart-1")["enabled"] is True

# Native assembler preview and revision-checked source patch.
# A headless server has no local player for tileConfig commits.
micro = request("processors.getState", {"processorId": micro_id})
preview = request("build.buildBlock", {
    "processorId": micro_id, "code": "set mlogly_probe 13", "commit": False})
assert preview["accepted"] and not preview["committed"], preview
rejects("build.buildBlock", {
    "processorId": micro_id, "code": "set mlogly_probe 13", "commit": True,
    "expectedProgramRevision": micro["programRevision"],
}, "PLAYER_UNAVAILABLE", "world-smoke-build-headless-1")
rejects("build.buildBlock", {
    "processorId": micro_id, "code": "set mlogly_probe 12", "commit": True,
    "expectedProgramRevision": "stale-program-revision",
}, "STALE_PROGRAM_REVISION", "world-smoke-stale-build-1")

patch = {"processorId": micro_id, "expectedProgramRevision": micro["programRevision"],
         "edits": [{"startLine": 0, "deleteLineCount": 1, "insertText": "set mlogly_probe 14"}]}
patch_preview = request("build.patchProgram", {**patch, "commit": False})
assert patch_preview["accepted"] and not patch_preview["committed"]
assert "set mlogly_probe 14" in patch_preview["previewSource"], patch_preview
rejects("build.patchProgram", {**patch, "commit": True},
        "PLAYER_UNAVAILABLE", "world-smoke-patch-headless-1")
rejects("build.patchProgram", {**patch, "expectedProgramRevision": "stale-program-revision",
                               "commit": True},
        "STALE_PROGRAM_REVISION", "world-smoke-stale-patch-1")

# Native AST snapshot and preview-first typed node edit.
ast = request("build.getProgramAst", {"processorId": micro_id})
assert ast["astApiVersion"] == 1 and ast["statementCount"] == 1, ast
statement_nodes = [node for node in ast["nodes"] if node["kind"] == "statement"]
assert len(statement_nodes) == 1 and statement_nodes[0]["arguments"]["to"] == "mlogly_probe", ast
ast_edit = {
    "processorId": micro_id,
    "expectedProgramRevision": ast["programRevision"],
    "astOperations": [{
        "type": "setArgument",
        "nodeId": statement_nodes[0]["nodeId"],
        "argument": "to",
        "value": "mlogly_ast_probe",
    }],
}
ast_preview = request("build.patchProgramAst", {**ast_edit, "commit": False})
assert ast_preview["accepted"] and not ast_preview["committed"], ast_preview
assert "set mlogly_ast_probe 7" in ast_preview["previewSource"], ast_preview
rejects("build.patchProgramAst", {**ast_edit, "commit": True},
        "PLAYER_UNAVAILABLE", "world-smoke-ast-patch-headless-1")
assert request("processors.getState", {"processorId": micro_id})["programRevision"] == ast["programRevision"]
ast_after = request("build.getProgramAst", {"processorId": micro_id})
assert ast_after["programRevision"] == ast["programRevision"], ast_after
assert ast_after["nodes"][0]["arguments"]["to"] == "mlogly_probe", ast_after
rejects("build.patchProgramAst", {
    "processorId": micro_id,
    "expectedProgramRevision": ast["programRevision"],
    "astOperations": [{
        "type": "delete",
        "nodeId": statement_nodes[0]["nodeId"] + "-stale",
    }],
}, "INVALID_AST_PATCH", "world-smoke-invalid-ast-node-1")
rejects("build.patchProgramAst", {
    "processorId": micro_id,
    "expectedProgramRevision": "stale-program-revision",
    "astOperations": [{
        "type": "delete",
        "nodeId": statement_nodes[0]["nodeId"],
    }],
}, "STALE_PROGRAM_REVISION", "world-smoke-stale-ast-node-1")

# Stage 1 world/config/display HTTP operations. Use a known live processor tile so
# every operation exercises routing and the real game-thread implementation.
point = {"x": micro["x"], "y": micro["y"]}
tile = request("world.query.tile", point)
assert tile["x"] == point["x"] and tile["y"] == point["y"], tile
radius_page = request("world.query.blocksInRadius", {**point, "radius": 0, "chunkSize": 10})
assert radius_page["total"] == 1 and len(radius_page["blocks"]) == 1, radius_page
rect = {"start": point, "end": point, "chunkSize": 10}
rect_page = request("world.query.blocksInRect", rect)
assert rect_page["total"] == 1 and len(rect_page["blocks"]) == 1, rect_page
snapshot = request("world.query.worldSnapshot", rect)
assert snapshot["total"] == 1 and len(snapshot["tiles"]) == 1, snapshot
links = request("world.query.links", point)
assert isinstance(links["links"], list), links
config = request("config.get", point)
assert config["type"] == tile["type"], (config, tile)
possible = request("config.listPossible", point)
assert possible["type"] == tile["type"] and isinstance(possible["values"], list), possible
rejects("display.getContent", point, "DISPLAY_NOT_FOUND")
rejects("display.getPixels", {**point, "format": "rgba"}, "DISPLAY_NOT_FOUND")
print("Stage 1 HTTP operations: world.query.*, config.*, display.* routing and live dispatch OK")

# Live debug session and sampled trace.
session = request("debug.createSession")
session_id = session["sessionId"]
debug_state = request("debug.getState", {"processorId": micro_id}, session=session_id)
assert debug_state["processorId"] == micro_id, debug_state
time.sleep(0.5)
trace = request("debug.getTrace", {"afterSequence": 0, "limit": 100}, session=session_id)
assert trace["coverage"] == "sampled" and trace["samplingMode"] == "application-update", trace

print("Mindustry live-world conformance: processors, linked cell/bank memory, variables, lifecycle, object schema, native build/patch previews, headless commit guards and debug trace OK")
print("Durable mutation keys: world-smoke-set-var-1, world-smoke-cell-write-1, world-smoke-bank-write-1")
