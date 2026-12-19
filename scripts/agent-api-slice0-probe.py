#!/usr/bin/env python3
"""Focused Agent API probes for the Mlogly/Mindustry 160.5 vertical slice 0."""
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

URL = os.environ["MLOGLY_AGENT_URL"]
TOKEN = os.environ["MLOGLY_TOKEN"]
micro_id, cell_id, logic_id, bank_id, peer_logic_id = map(int, sys.argv[1:6])


def request(op, payload=None, key=None):
    meta = {"timeoutMs": 10000}
    if key:
        meta["idempotencyKey"] = key
    for attempt in range(6):
        body = {
            "apiVersion": "1.0",
            "requestId": str(uuid.uuid4()),
            "op": op,
            "payload": payload or {},
            "meta": meta,
        }
        req = urllib.request.Request(
            URL,
            data=json.dumps(body, separators=(",", ":")).encode(),
            headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                envelope = json.loads(response.read())
        except urllib.error.HTTPError as error:
            envelope = json.loads(error.read())
        if (envelope.get("error") or {}).get("code") == "RATE_LIMITED" and attempt < 5:
            delay = envelope.get("error", {}).get("details", {}).get("retryAfterMs", 150)
            time.sleep(max(delay, 150) / 1000 + 0.03)
            continue
        return envelope
    raise RuntimeError("Agent API rate limit retries exhausted")


def payload(envelope):
    if envelope.get("status") != "ok":
        raise AssertionError(f"Agent API {envelope.get('error')}")
    return envelope["payload"]


def variables(processor_id):
    return {v["name"]: v for v in payload(request(
        "processors.getVars", {"processorId": processor_id}
    ))["variables"]}


def var_value(rows, name):
    return rows.get(name, {}).get("value")


results = {}

# Pause a leftover probe loop if this script is being retried.
request("processors.pause", {"processorId": peer_logic_id}, "slice0-peer-reader-pause-v4")

# Agent API has getVars (collection), not a singular getVar operation.
micro_vars = variables(micro_id)
results["getVars"] = {
    "count": len(micro_vars),
    "counter": micro_vars.get("@counter"),
    "sample_names": list(micro_vars)[:12],
}

# Probe native MLOG identifiers, independently of the Agent API setVar schema.
for length in (100, 500, 1000):
    name = "v" + ("x" * (length - 1))
    code = f"set {name} 1"
    validated = payload(request("commands.validateCommand", {
        "processorId": micro_id, "code": code
    }))
    built = payload(request("build.buildBlock", {
        "processorId": micro_id, "code": code, "commit": False
    }))
    results[f"name_{length}"] = {
        "valid": validated.get("valid"),
        "validation_instruction_count": validated.get("instructionCount"),
        "accepted": built.get("accepted"),
        "instruction_count": built.get("instructionCount"),
        "diagnostics": built.get("diagnostics"),
    }

# Verify object-valued LogicValue string round-trip in a native Memory Cell.
payload(request(
    "memory.writeCell",
    {"processorId": micro_id, "memoryId": cell_id, "address": 10,
     "value": "mlogly-string-probe"},
    "slice0-string-cell-write-v2",
))
string_read = payload(request(
    "memory.readCell",
    {"processorId": micro_id, "memoryId": cell_id, "address": 10},
))
results["string_cell"] = {
    "read": string_read,
    "round_trip_equal": (
        string_read.get("value", {}).get("kind") == "string"
        and string_read.get("value", {}).get("value") == "mlogly-string-probe"
    ),
}

# Test the clock symbols and a live MLOG read from a Bank linked to two processors.
topology = payload(request("processors.getTopology", {"processorId": peer_logic_id}))
bank_links = [link for link in topology["links"] if link.get("valid")]
if len(bank_links) != 1:
    raise AssertionError(f"Expected one valid bank link on peer, got {bank_links}")
bank_link = bank_links[0]["name"]

clock_code = (
    "set mlogly_tick_probe @tick\n"
    "set mlogly_second_probe @second\n"

)
clock_validation = payload(request("commands.validateCommand", {
    "processorId": peer_logic_id, "code": clock_code
}))
results["clock_validation"] = {
    "valid": clock_validation.get("valid"),
    "validation_complete": clock_validation.get("validationComplete"),
    "diagnostics": clock_validation.get("diagnostics"),
    "argument_diagnostics": clock_validation.get("argumentDiagnostics"),
}

# Keep memory visibility test independent of @tick support; include clocks only when accepted.
reader_code = f"read mlogly_shared_seen {bank_link} 20\n"
if clock_validation.get("valid") and clock_validation.get("validationComplete"):
    reader_code += (
        "set mlogly_tick_seen @tick\n"
        "set mlogly_second_seen @second\n"
    )
reader_code += "jump 0 always"

# Start from a known old value, commit the reader loop and then write from the other processor.
payload(request("memory.writeBank", {
    "processorId": logic_id, "memoryId": bank_id, "address": 20, "value": -1
}, "slice0-shared-bank-reset-v4"))
peer_state = payload(request("processors.getState", {"processorId": peer_logic_id}))
build = payload(request("build.buildBlock", {
    "processorId": peer_logic_id,
    "code": reader_code,
    "commit": True,
    "expectedProgramRevision": peer_state["programRevision"],
}, "slice0-peer-reader-build-v4"))
if not build.get("committed"):
    raise AssertionError(f"Reader program did not commit: {build}")
resume_result = payload(request("processors.resume", {"processorId": peer_logic_id}, "slice0-peer-reader-resume-v4"))
time.sleep(0.25)
before_rows = variables(peer_logic_id)
tick_before = var_value(before_rows, "@tick")
counter_before = var_value(before_rows, "@counter")
second_before = var_value(before_rows, "mlogly_second_seen")
write_time = time.monotonic()
bank_write = payload(request("memory.writeBank", {
    "processorId": logic_id, "memoryId": bank_id, "address": 20, "value": 987.25
}, "slice0-shared-bank-write-v4"))
seen = None
after_rows = before_rows
for _ in range(12):
    time.sleep(0.15)
    after_rows = variables(peer_logic_id)
    if var_value(after_rows, "mlogly_shared_seen") == 987.25:
        seen = after_rows
        break
elapsed_ms = (time.monotonic() - write_time) * 1000
tick_after = var_value(after_rows, "@tick")
counter_after = var_value(after_rows, "@counter")
second_after = var_value(after_rows, "mlogly_second_seen")
peer_state_after = payload(request("processors.getState", {"processorId": peer_logic_id}))
execution_progress = (
    counter_before != counter_after or tick_before != tick_after or second_before != second_after
)
results["shared_memory"] = {
    "writer_processor": logic_id,
    "reader_processor": peer_logic_id,
    "bank_id": bank_id,
    "bank_link": bank_link,
    "reader_build": build,
    "reader_resume": resume_result,
    "reader_state_after": peer_state_after,
    "write": bank_write,
    "observed_value": var_value(after_rows, "mlogly_shared_seen"),
    "visible": seen is not None,
    "visibility_status": (
        "observed" if seen is not None
        else "not_observed_while_executing" if execution_progress
        else "inconclusive_no_execution_progress"
    ),
    "elapsed_ms_upper_bound": round(elapsed_ms, 2),
    "reader_tick_before": tick_before,
    "reader_tick_after": tick_after,
    "reader_tick_delta": (
        tick_after - tick_before
        if isinstance(tick_before, (int, float)) and isinstance(tick_after, (int, float))
        else None
    ),
    "reader_counter_before": counter_before,
    "reader_counter_after": counter_after,
    "sampled_clock_values": {
        "tick": var_value(after_rows, "mlogly_tick_seen"),
        "second": var_value(after_rows, "mlogly_second_seen"),
    },
    "reader_variable_names": list(after_rows),
}
payload(request("processors.pause", {"processorId": peer_logic_id}, "slice0-peer-reader-pause-v4"))
print(json.dumps(results, ensure_ascii=False, separators=(",", ":")))
