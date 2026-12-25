#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MINDUSTRY_BIN="${MINDUSTRY_BIN:-$HOME/.local/bin/mindustry}"
DATA_HOME="${MINDUSTRY_DATA_HOME:-$HOME/.local/share}"
SERVER="${1:-${MLOGLY_SERVER:-}}"
UNIT="mlogly-mindustry"
API="http://127.0.0.1:8769"
TOKEN_FILE="$DATA_HOME/Mindustry/mods/mlogly-agent/agent.token"

if [[ ! -x "$MINDUSTRY_BIN" ]]; then
    echo "Mindustry executable not found: $MINDUSTRY_BIN" >&2
    exit 2
fi

export HOME
export XDG_DATA_HOME="$DATA_HOME"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

# Build/install in the user service cgroup; avoids Local Commander/terminal task limits.
systemd-run --user --wait --pipe --collect --unit=mlogly-gradle-restart \
    --working-directory="$ROOT" \
    --setenv=HOME="$HOME" \
    --setenv=XDG_DATA_HOME="$XDG_DATA_HOME" \
    --setenv=JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:--XX:ActiveProcessorCount=4 -XX:+UseG1GC -Xss512k}" \
    "$ROOT/gradlew" --no-daemon --max-workers=2 jar

# Stop only the Mindustry desktop client; do not touch dedicated server processes.
systemctl --user stop "$UNIT.service" 2>/dev/null || true
mapfile -t old_pids < <(pgrep -f '/usr/share/java/mindustry/mindustry.jar' || true)
if (("${#old_pids[@]}" > 0)); then
    kill -TERM "${old_pids[@]}" 2>/dev/null || true
    for _ in {1..10}; do
        pgrep -f '/usr/share/java/mindustry/mindustry.jar' >/dev/null || break
        sleep 1
    done
    if pgrep -f '/usr/share/java/mindustry/mindustry.jar' >/dev/null; then
        echo "Mindustry did not stop cleanly; refusing to force-kill it." >&2
        exit 1
    fi
fi

systemd-run --user --unit="$UNIT" --collect --no-block --property=Restart=no \
    --setenv=HOME="$HOME" \
    --setenv=XDG_DATA_HOME="$XDG_DATA_HOME" \
    --setenv=DISPLAY="${DISPLAY:-:1}" \
    --setenv=WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-1}" \
    --setenv=XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
    --setenv=DBUS_SESSION_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS" \
    --setenv=SDL_VIDEODRIVER=x11 \
    --setenv=JAVA_TOOL_OPTIONS="${MINDUSTRY_JAVA_TOOL_OPTIONS:--XX:ActiveProcessorCount=4 -XX:+UseG1GC}" \
    "$MINDUSTRY_BIN"

for _ in {1..60}; do
    if [[ -s "$TOKEN_FILE" ]] && curl --silent --fail --max-time 1 \
        -H "Authorization: Bearer $(<"$TOKEN_FILE")" "$API/api/bootstrap/v0.1/health" >/dev/null; then
        break
    fi
    sleep 0.5
done

if [[ ! -s "$TOKEN_FILE" ]] || ! curl --silent --fail --max-time 2 \
    -H "Authorization: Bearer $(<"$TOKEN_FILE")" "$API/api/bootstrap/v0.1/health" >/dev/null; then
    echo "Mindustry started, but Mlogly Agent API did not become healthy." >&2
    exit 1
fi

TOKEN="$(<"$TOKEN_FILE")"
# The mod may have already reconnected to its persisted target during startup.
# Prefer that target; do not override it with an unrelated hard-coded default.
RECONNECT_STATUS="$(agent-tty --no-auto-since servers.reconnectStatus 2>/dev/null || true)"
SAVED_TARGET="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("target") or "")' <<<"$RECONNECT_STATUS" 2>/dev/null || true)"
CONNECTED="$(python3 -c 'import json,sys; print("true" if json.load(sys.stdin).get("connected") else "false")' <<<"$RECONNECT_STATUS" 2>/dev/null || echo false)"
if [[ -z "$SERVER" ]]; then SERVER="$SAVED_TARGET"; fi
if [[ -z "$SERVER" ]]; then
    echo "Mindustry started and Agent API is healthy, but no saved server target exists. Set one with /mlogly-server host[:port]." >&2
    exit 1
fi
if [[ ! "$SERVER" =~ ^[A-Za-z0-9._:-]+$ ]]; then
    echo "Invalid server address: $SERVER" >&2
    exit 2
fi
if [[ "$CONNECTED" == "true" && "$SERVER" == "$SAVED_TARGET" ]]; then
    echo "Mindustry started; Agent API healthy; already connected to saved target: $SERVER"
    exit 0
fi
REQUEST_ID="restart-$(date +%s)-$$"
BODY="$(printf '{"apiVersion":"1.0","requestId":"%s","op":"servers.join","payload":{"id":"%s"},"meta":{"idempotencyKey":"%s"}}' "$REQUEST_ID" "$SERVER" "$REQUEST_ID")"
RESPONSE="$(curl --silent --show-error --fail --max-time 10 \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    --data "$BODY" "$API/api/v1/agent")"

if ! grep -q '"status":"ok"' <<<"$RESPONSE"; then
    echo "Mindustry is running, but server join failed: $RESPONSE" >&2
    exit 1
fi

echo "Mindustry started; Agent API healthy; join request accepted: $SERVER"
