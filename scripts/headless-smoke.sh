#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER_JAR="$ROOT/build/target/server-release.jar"
MOD_JAR="$ROOT/build/libs/mlogly-agent-0.2.0.jar"
EXPECTED_SERVER_SHA256="0bd327c6c3d551e7e8fdab7b695517f809baacca3b1f5cb1c1a8dd74836620e0"

[[ -s "$SERVER_JAR" ]] || { echo "Missing verified Mindustry server JAR; run ./gradlew downloadMindustryServer" >&2; exit 1; }
[[ -s "$MOD_JAR" ]] || { echo "Missing Mlogly mod JAR; run ./gradlew jar" >&2; exit 1; }

actual="$(sha256sum "$SERVER_JAR" | awk '{print $1}')"
[[ "$actual" == "$EXPECTED_SERVER_SHA256" ]] || { echo "Headless server JAR checksum mismatch" >&2; exit 1; }

mkdir -p "$ROOT/build"
WORK="$(mktemp -d "$ROOT/build/headless-smoke-XXXXXX")"
PORT="$(python3 - <<'PY'
import socket
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    print(sock.getsockname()[1])
PY
)"
BASE_URL="http://127.0.0.1:$PORT/api/bootstrap/v0.1"
AGENT_URL="http://127.0.0.1:$PORT/api/v1/agent"
SERVER_PID=""
CONSOLE_FD_OPEN=0

cleanup() {
  local exit_code=$?
  trap - EXIT
  if [[ "$CONSOLE_FD_OPEN" == "1" ]]; then
    exec 3>&-
  fi
  if [[ -n "$SERVER_PID" ]] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  if [[ "${KEEP_HEADLESS_LOGS:-0}" == "1" || "$exit_code" -ne 0 ]]; then
    echo "Headless test files retained at $WORK"
    if [[ -s "$WORK/server.log" ]]; then
      cat "$WORK/server.log"
    fi
  else
    rm -rf "$WORK"
  fi
}
trap cleanup EXIT

mkdir -p "$WORK/config/mods"
cp "$MOD_JAR" "$WORK/config/mods/mlogly-agent.jar"
mkfifo "$WORK/server.stdin"

(
  cd "$WORK"
  export TERM=dumb
  export MLOGLY_AGENT_PORT="$PORT"
  exec java -jar "$SERVER_JAR"
) <"$WORK/server.stdin" >"$WORK/server.log" 2>&1 &
SERVER_PID=$!

exec 3>"$WORK/server.stdin"
CONSOLE_FD_OPEN=1

TOKEN_FILE=""
for _ in $(seq 1 120); do
  TOKEN_FILE="$(find "$WORK/config/mods" -name agent.token -type f -print -quit 2>/dev/null || true)"
  if [[ -n "$TOKEN_FILE" ]] && curl --silent --fail --max-time 1 "$BASE_URL/health" -H "Authorization: Bearer $(cat "$TOKEN_FILE")" >/dev/null; then
    break
  fi
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    cat "$WORK/server.log" >&2
    echo "Mindustry headless process exited before provider startup" >&2
    exit 1
  fi
  sleep 0.5
done

[[ -n "$TOKEN_FILE" ]] || { cat "$WORK/server.log" >&2; echo "Agent token was not created" >&2; exit 1; }
TOKEN="$(tr -d '\r\n' < "$TOKEN_FILE")"

unauthorized="$(curl --silent --output /dev/null --write-out '%{http_code}' --max-time 3 "$BASE_URL/health")"
[[ "$unauthorized" == "401" ]] || { echo "Unauthenticated health probe returned HTTP $unauthorized, expected 401" >&2; exit 1; }

health="$(curl --silent --show-error --fail --max-time 3 "$BASE_URL/health" -H "Authorization: Bearer $TOKEN")"
bootstrap_caps="$(curl --silent --show-error --fail --max-time 3 "$BASE_URL/capabilities" -H "Authorization: Bearer $TOKEN")"

agent_post() {
  local request="$1"
  curl --silent --show-error --fail --max-time 15 \
    -X POST "$AGENT_URL" \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    --data-binary "$request"
}

ping="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000001","op":"core.ping","payload":{},"meta":{}}')"
capabilities="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000002","op":"core.getCapabilities","payload":{},"meta":{}}')"
version="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000003","op":"core.getVersion","payload":{},"meta":{}}')"
commands="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000004","op":"commands.listCommands","payload":{},"meta":{"timeoutMs":10000}}')"
command_args="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000005","op":"commands.getCommandArgs","payload":{"commandId":"set"},"meta":{"timeoutMs":10000}}')"
validation="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000006","op":"commands.validateCommand","payload":{"code":"set mlogly_smoke 1"},"meta":{"timeoutMs":10000}}')"
invalid_validation="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000007","op":"commands.validateCommand","payload":{"code":"not-a-real-mlog-command x"},"meta":{"timeoutMs":10000}}')"
processors="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000008","op":"processors.list","payload":{"offset":0,"limit":100},"meta":{"timeoutMs":10000}}')"
debug_session="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000009","op":"debug.createSession","payload":{},"meta":{"timeoutMs":10000}}')"
SESSION_ID="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["payload"]["sessionId"])' "$debug_session")"
trace="$(agent_post "{\"apiVersion\":\"1.0\",\"requestId\":\"00000000-0000-4000-8000-000000000010\",\"op\":\"debug.getTrace\",\"payload\":{\"afterSequence\":0,\"limit\":100},\"meta\":{\"timeoutMs\":10000,\"sessionId\":\"$SESSION_ID\"}}")"
missing_session="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000011","op":"debug.getTrace","payload":{"afterSequence":0,"limit":100},"meta":{"timeoutMs":10000,"sessionId":"missing"}}')"
missing_idempotency="$(agent_post '{"apiVersion":"1.0","requestId":"00000000-0000-4000-8000-000000000012","op":"processors.pause","payload":{"processorId":999999},"meta":{}}')"

python3 - "$health" "$bootstrap_caps" "$ping" "$capabilities" "$version" "$commands" "$command_args" "$validation" "$invalid_validation" "$processors" "$debug_session" "$trace" "$missing_session" "$missing_idempotency" <<'PY'
import json
import sys

(
    health, bootstrap, ping, caps, version, commands, command_args,
    validation, invalid_validation, processors, debug_session, trace,
    missing_session, missing_idempotency
) = map(json.loads, sys.argv[1:])

assert health["status"] == "ok", health
assert health["providerId"] == "com.cogrift.mlogly.agent", health
assert health["gameVersion"] == "Mindustry v8 build 160.5", health
assert bootstrap["apiVersion"] == "bootstrap/0.1", bootstrap
assert bootstrap["game"]["build"] == 160, bootstrap
assert bootstrap["game"]["revision"] == 5, bootstrap
assert set(bootstrap["capabilities"]) == {"core.ping", "core.getCapabilities"}, bootstrap
assert bootstrap["security"]["bindAddress"] == "127.0.0.1", bootstrap
assert bootstrap["security"]["externalBinding"] is False, bootstrap

assert ping["apiVersion"] == "1.0" and ping["status"] == "ok", ping
assert ping["payload"]["alive"] is True, ping
assert ping["payload"]["gameVersion"] == "Mindustry v8 build 160.5", ping
assert caps["status"] == "ok" and "processors" in caps["payload"]["namespaces"], caps
assert "commands.listCommands" in caps["payload"]["namespaces"]["commands"], caps
assert "processors.getTopology" in caps["payload"]["namespaces"]["processors"], caps
assert version["payload"]["apiVersion"] == "1.0", version
assert version["payload"]["game"]["revision"] == 5, version

command_list = commands["payload"]["commands"]
ids = {item["commandId"] for item in command_list}
assert len(command_list) >= 10, commands
assert {"set", "op", "read", "write"}.issubset(ids), sorted(ids)
assert command_args["payload"]["command"]["commandId"] == "set", command_args
assert debug_session["payload"]["sessionId"], debug_session
assert debug_session["payload"]["expiresAt"] > debug_session["payload"]["createdAt"], debug_session
assert missing_session["error"]["code"] == "SESSION_NOT_FOUND", missing_session
assert validation["payload"]["valid"] is True, validation
assert validation["payload"]["instructionCount"] == 1, validation
assert invalid_validation["payload"]["valid"] is False, invalid_validation
assert isinstance(processors["payload"]["processors"], list), processors
assert processors["payload"]["total"] >= 0, processors
assert trace["payload"]["coverage"] == "sampled", trace
assert trace["payload"]["samplingMode"] == "application-update", trace
assert missing_idempotency["error"]["code"] == "MISSING_IDEMPOTENCY_KEY", missing_idempotency

print("Mindustry Agent API v1: ping/capabilities/version/commands/validation/processors/session/trace OK")
print(f"Discovered {len(command_list)} live LML commands; processors in headless world: {processors['payload']['total']}")
PY

printf 'mlogly-agent-status\nexit\n' >&3
exec 3>&-
CONSOLE_FD_OPEN=0

for _ in $(seq 1 50); do
  process_state="$(ps -o stat= -p "$SERVER_PID" 2>/dev/null | tr -d '[:space:]' || true)"
  if [[ -z "$process_state" || "$process_state" == Z* ]]; then
    break
  fi
  sleep 0.2
done

process_state="$(ps -o stat= -p "$SERVER_PID" 2>/dev/null | tr -d '[:space:]' || true)"
if [[ -n "$process_state" && "$process_state" != Z* ]]; then
  echo "Mindustry server did not stop after the exit command (process state: $process_state)" >&2
  kill "$SERVER_PID" 2>/dev/null || true
  wait "$SERVER_PID" 2>/dev/null || true
  SERVER_PID=""
  exit 1
fi

server_status=0
wait "$SERVER_PID" || server_status=$?
SERVER_PID=""
if [[ "$server_status" -ne 0 ]]; then
  echo "Mindustry server exited with status $server_status" >&2
  exit "$server_status"
fi

python3 - "$WORK/server.log" <<'PY'
from pathlib import Path
import sys

log_path = Path(sys.argv[1])
raw = log_path.read_text(errors="replace")

# Remove ANSI CSI control sequences without relying on regex escape parsing.
clean_chars = []
index = 0
while index < len(raw):
    if ord(raw[index]) == 27:
        index += 1
        if index < len(raw) and raw[index] == "[":
            index += 1
            while index < len(raw) and not ("@" <= raw[index] <= "~"):
                index += 1
            if index < len(raw):
                index += 1
        elif index < len(raw):
            index += 1
        continue
    clean_chars.append(raw[index])
    index += 1

clean = "".join(clean_chars)
log_path.with_suffix(".clean.log").write_text(clean)

required = {
    "provider startup": "Agent API ready:",
    "status command identity": "provider=com.cogrift.mlogly.agent",
    "status command state": "state=ready",
}
missing = [label for label, fragment in required.items() if fragment not in clean]
if missing:
    print("Headless server log is missing expected records: " + ", ".join(missing), file=sys.stderr)
    print(clean, file=sys.stderr)
    raise SystemExit(1)

print(clean)
PY
echo "Mindustry v8 build 160.5 loaded mlogly-agent and passed the Agent API v1 integration smoke test."
