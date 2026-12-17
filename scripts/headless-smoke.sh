#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SERVER_JAR="$ROOT/build/target/server-release.jar"
MOD_JAR="$ROOT/build/libs/mlogly-agent-0.1.0.jar"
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
capabilities="$(curl --silent --show-error --fail --max-time 3 "$BASE_URL/capabilities" -H "Authorization: Bearer $TOKEN")"

python3 - "$health" "$capabilities" <<'PY'
import json
import sys

health = json.loads(sys.argv[1])
caps = json.loads(sys.argv[2])
assert health["status"] == "ok", health
assert health["providerId"] == "com.cogrift.mlogly.agent", health
assert health["gameVersion"] == "Mindustry v8 build 160.5", health
assert caps["apiVersion"] == "bootstrap/0.1", caps
assert caps["game"]["build"] == 160, caps
assert caps["game"]["revision"] == 5, caps
assert set(caps["capabilities"]) == {"core.ping", "core.getCapabilities"}, caps
assert caps["security"]["bindAddress"] == "127.0.0.1", caps
assert caps["security"]["externalBinding"] is False, caps
print("Authenticated bootstrap health/capabilities: OK")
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
    "provider startup": "Agent bootstrap ready:",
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
echo "Mindustry v8 build 160.5 loaded mlogly-agent and passed the headless bootstrap smoke test."
