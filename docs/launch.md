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


## Desktop client runtime (2026-12-20)

The installed Mlogly Agent mod is compiled for Java 26 (class-file version 70).
The Mindustry crash reports from 2026-12-20 show the client running Java 17
(class-file support up to version 61), which causes
`UnsupportedClassVersionError` while loading
`com.cogrift.mlogly.agent.AgentApiV1`.

Do not use the stock `/usr/bin/mindustry` launcher on this host: its JVM
selection loop stops at the first matching `java-*-openjdk` directory, so it
selects Java 17 even though Java 26 is installed. The verified runtime is
`/usr/lib/jvm/java-26-openjdk/bin/java` (OpenJDK 26.0.2.1).

The user's default launch paths are configured to use Java 26:

- CLI wrapper: `~/.local/bin/mindustry`
- User desktop entry: `~/.local/share/applications/mindustry.desktop`
- Repository restart helper defaults to `$HOME/.local/bin/mindustry`

The wrapper executes:

```sh
/usr/lib/jvm/java-26-openjdk/bin/java -jar /usr/share/java/mindustry/mindustry.jar "$@"
```

The system-owned `/usr/bin/mindustry` was not modified (it requires root
authorization). The user-local wrapper takes precedence in interactive shells
whose PATH includes `~/.local/bin`; the desktop entry calls it by absolute path.

Verification performed:
- `zsh -ic 'command -v mindustry'` resolves to `~/.local/bin/mindustry`.
- `bash -n ~/.local/bin/mindustry` passes.
- `/usr/lib/jvm/java-26-openjdk/bin/java -version` reports OpenJDK 26.0.2.1.
- The user desktop entry points directly to the wrapper.
- The restart helper's default executable is the same wrapper.

The CLI wrapper's JVM is pinned explicitly; the system launcher may still select
Java 17 for callers that bypass the user-local wrapper. A GUI launch was not
started during this configuration change.
