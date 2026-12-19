# Headless provider launch (Mindustry 160.5)

## Required execution boundary

The JVM must run outside Local Commander's `lc-command-*.service` leaf cgroup (previously observed `pids.max=32`). Use a user systemd scope with at least 4096 tasks.

From a real interactive user session with a working systemd user bus:

```sh
cd "/home/mihail/Проекты/Mlogly"
systemd-run --user --scope --property=TasksMax=4096 --property=MemoryMax=infinity \
  env KEEP_HEADLESS_LOGS=1 \
  JAVA_TOOL_OPTIONS="-Xss256k -XX:ActiveProcessorCount=2 -XX:+UseSerialGC -XX:ParallelGCThreads=2 -XX:ConcGCThreads=1" \
  ./gradlew headlessSmoke
```

This invokes the repository's pinned headless smoke harness, which starts Mindustry's verified 160.5 server JAR, loads `build/libs/mlogly-agent-0.3.0.jar`, probes authenticated HTTP and WebSocket endpoints, and tears the test server down. `KEEP_HEADLESS_LOGS=1` retains logs on success and failure.

## JVM parameters

Observed successful headless smoke configuration from prior retained 160.5 logs:
- JDK 17
- `-Xss256k`
- `-XX:ActiveProcessorCount=2`
- `-XX:+UseSerialGC`
- `-XX:ParallelGCThreads=2`
- `-XX:ConcGCThreads=1`

The exact configuration above is also passed via `JAVA_TOOL_OPTIONS` in the launch command. These worker caps are intentional for constrained environments; they are not a global JVM default.

## Current host blocker (2026-12-19)

Attempted the command through Local Commander:

```sh
systemd-run --user --scope --property=TasksMax=4096 --property=MemoryMax=infinity \
  bash -lc 'cd "/home/mihail/Проекты/Mlogly" && KEEP_HEADLESS_LOGS=1 JAVA_TOOL_OPTIONS="-Xss256k -XX:ActiveProcessorCount=2 -XX:+UseSerialGC -XX:ParallelGCThreads=2 -XX:ConcGCThreads=1" ./gradlew headlessSmoke'
```

It exited 1 before creating a scope:

```text
Failed to connect to user scope bus via local transport: $DBUS_SESSION_BUS_ADDRESS and $XDG_RUNTIME_DIR not defined (consider using --machine=<user>@.host --user to connect to bus of other user)
```

Therefore `TasksMax=4096` was not applied and no provider-ready/HTTP/WS/restart result was produced in this attempt. Do not retry from the same command cgroup. Unblock by launching from the logged-in user's systemd session where `XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS` are set (or have the host owner repair the user manager/session integration), then verify the scope's effective `pids.max >= 4096`.

## Verification

A successful run must show all of:
1. `provider=... state=ready` in the retained server log.
2. HTTP health/capabilities and Agent API probes pass on `127.0.0.1`.
3. WebSocket handshake, authentication, subscription and event probes pass on loopback.
4. Stop/restart returns provider to `state=ready` and API probes pass again.

Command:
```sh
KEEP_HEADLESS_LOGS=1 ./gradlew headlessSmoke
```
Run it inside the user scope described above. The smoke harness currently owns startup/teardown; it is not a persistent service unit.
