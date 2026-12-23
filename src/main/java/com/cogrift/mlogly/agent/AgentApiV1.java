package com.cogrift.mlogly.agent;

import arc.Core;
import arc.math.geom.Vec2;
import arc.Events;
import arc.files.Fi;
import mindustry.Vars;
import mindustry.ai.UnitCommand;
import mindustry.ai.types.CommandAI;
import mindustry.ctype.Content;
import mindustry.ctype.ContentType;
import mindustry.game.Team;
import mindustry.game.EventType.PlayerChatEvent;
import mindustry.game.EventType.BlockBuildBeginEvent;
import mindustry.game.EventType.BlockBuildEndEvent;
import mindustry.game.EventType.BlockDestroyEvent;
import mindustry.game.EventType.Trigger;
import mindustry.gen.Call;
import mindustry.gen.Player;
import mindustry.type.Item;
import mindustry.type.Liquid;
import mindustry.gen.Building;
import mindustry.gen.Groups;
import mindustry.gen.Unit;
import mindustry.net.ServerGroup;
import mindustry.ui.dialogs.JoinDialog;
import mindustry.entities.units.BuildPlan;
import mindustry.logic.LAssembler;
import mindustry.logic.LCategory;
import mindustry.logic.LExecutor;
import mindustry.logic.LStatement;
import mindustry.logic.LStatements;
import mindustry.logic.LVar;
import mindustry.game.Schematic;
import mindustry.game.Schematics;
import mindustry.world.blocks.logic.LogicBlock;
import mindustry.world.blocks.logic.MemoryBlock;
import mindustry.world.blocks.power.PowerNode;
import mindustry.world.blocks.distribution.ItemBridge;

import com.cogrift.mlogly.GameIdentity;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * Provisional Agent API v1 candidate for the pinned Mindustry target.
 * World access is always marshalled onto the Mindustry application thread.
 */
public final class AgentApiV1 {
    public static final String API_VERSION = "1.0";
    public static final String API_PATH = "/api/v1/agent";
    private static final int MAX_CODE_CHARS = 100_000;
    private static final int MAX_PAGE_SIZE = 200;
    private static final int MAX_TRACE_PAGE_SIZE = 1000;
    private static final int MAX_TIMEOUT_MS = 30_000;
    private static final int MAX_SCHEMATIC_EXPORT_DIMENSION = Vars.maxSchematicSize;
    private Schematics schematicCodec;

    private final GameIdentity game;
    private final AgentTraceBuffer trace;
    private final AgentOperationStore operations;
    private final AgentTaskStore tasks = new AgentTaskStore(256, 10 * 60 * 1000L);
    private final AgentSessionStore sessions;
    private final String webSocketUrl;
    private volatile String activeServerSessionId;
    // All reads/writes happen on the Mindustry application thread.
    private final Set<Integer> stoppedProcessors = new HashSet<>();
    private final Map<String, QueryCursor> worldQueryCursors = new HashMap<>();
    private final Map<String, EditPreview> editPreviews = new HashMap<>();
    private final Map<Integer, Vec2> playerMoveTargets = new HashMap<>();
    private boolean autoBuildApproachActive;
    private final Map<String, SelectionState> worldSelections = new HashMap<>();
    private final List<Map<String,Object>> chatHistory = new ArrayList<>();
    private long chatSequence;
    private final Map<String,Map<String,Object>> serverPingResults = new ConcurrentHashMap<>();
    private final Set<String> serverPingsInFlight = ConcurrentHashMap.newKeySet();
    private final List<PendingChatEcho> pendingChatEchoes = new ArrayList<>();
    private volatile boolean chatTyping;
    private volatile long chatTypingUntil;
    private final List<Map<String,Object>> blockChangeHistory = new ArrayList<>();
    private final Map<Integer,PendingBlockChange> pendingBlockDestructions = new HashMap<>();
    private final LinkedHashMap<String,Map<String,Object>> recentBlockOwners = new LinkedHashMap<>();
    private final List<Map<String,Object>> pendingChatFeed = new ArrayList<>();
    private long chatFeedWindowStarted;
    private final AgentEventFeed eventFeed = new AgentEventFeed(512);
    private final List<Map<String,Object>> attentionHistory = new ArrayList<>();
    private final NamedPlanStore namedPlans;
    private final AgentWorkerDispatcher workers;
    private double lastThreatScanTick;
    private final Map<Integer,Float> coreHealth = new HashMap<>();
    private final Set<String> activeThreatKeys = new HashSet<>();
    private long blockChangeSequence;
    private final Map<String,SnapshotState> snapshots = new ConcurrentHashMap<>();
    private String lastAcknowledgedSnapshot;
    private volatile String latestAutomaticSnapshotId;
    private volatile Map<String,Object> latestAutomaticSnapshot = Map.of();
    private final ThreadLocal<RequestContext> responseContext = new ThreadLocal<>();
    private static final Set<String> TAG_EVENT_TYPES = Set.of("blockChanges", "chat", "messages");
    private final Map<String,TagRegistration> snapshotTags = new LinkedHashMap<>();
    private final List<Map<String,Object>> activityEntries = new ArrayList<>();
    private boolean activityPanelEnabled;
    private long lastActivityEntryTime;
    private volatile String commandSchemaHash = "unavailable";

    public AgentApiV1(GameIdentity game, AgentTraceBuffer trace) {
        this(game, trace, new AgentSessionStore(), null, null);
    }

    public AgentApiV1(GameIdentity game, AgentTraceBuffer trace, AgentSessionStore sessions, String webSocketUrl) {
        this(game, trace, sessions, webSocketUrl, null);
    }

    public AgentApiV1(GameIdentity game, AgentTraceBuffer trace, AgentSessionStore sessions,
                      String webSocketUrl, Path operationJournalFile) {
        this.game = game;
        this.trace = trace;
        this.sessions = sessions;
        this.webSocketUrl = webSocketUrl;
        this.operations = new AgentOperationStore(operationJournalFile);
        Path planFile = operationJournalFile == null ? Path.of(System.getProperty("user.home"), ".local/share/Mindustry/mods/mlogly-agent/plans.json") : operationJournalFile.resolveSibling("named-plans.json");
        this.namedPlans = new NamedPlanStore(planFile);
        Path workerFile = operationJournalFile == null ? Path.of(System.getProperty("user.home"), ".local/share/Mindustry/mods/mlogly-agent/workers.json") : operationJournalFile.resolveSibling("workers.json");
        this.workers = new AgentWorkerDispatcher(8, 3, workerFile);
        Events.on(PlayerChatEvent.class, event -> recordIncomingChatMessage(event.player, event.message));
        Events.on(BlockBuildBeginEvent.class, event -> {
            if (event.breaking && event.tile != null) {
                String oldType = event.tile.build instanceof mindustry.world.blocks.ConstructBlock.ConstructBuild construct
                    && construct.current != null ? construct.current.name : event.tile.block().name;
                pendingBlockDestructions.put(event.tile.pos(), new PendingBlockChange(oldType, event.unit, event.team));
            }
        });
        Events.on(BlockBuildEndEvent.class, event -> {
            if (event.tile == null) return;
            if (event.breaking) {
                PendingBlockChange origin = pendingBlockDestructions.remove(event.tile.pos());
                recordBlockChange(event.tile.x, event.tile.y, "destroyed", origin == null ? null : origin.oldType, null, origin == null ? null : origin.unit, origin == null ? event.team : origin.team);
            } else {
                recordBlockChange(event.tile.x, event.tile.y, "placed", null, event.tile.block().name, event.unit, event.team);
            }
        });
        Events.on(BlockDestroyEvent.class, event -> {
            if (event.tile != null)
                recordBlockChange(event.tile.x, event.tile.y, "destroyed", event.tile.block().name, null, null, event.tile.build == null ? null : event.tile.build.team);
        });
        Events.run(Trigger.update, this::updatePlayerMovement);
        Events.run(Trigger.update, this::scanCriticalThreats);
        Events.run(Trigger.update, this::flushChatFeed);
    }

    public List<Map<String, Object>> commandDescriptors() {
        List<Map<String, Object>> snapshot = new ArrayList<>();
        for (Map<String, Object> descriptor : discoverCommands()) {
            snapshot.add(new LinkedHashMap<>(descriptor));
        }
        return List.copyOf(snapshot);
    }

    public Response handle(String body) {
        String requestId = "";
        String activityOperation = "";
        Map<String,Object> activityPayload = Map.of();
        long activityStarted = System.nanoTime();
        Map<String, Object> meta = Map.of();
        try {
            Map<String, Object> request = AgentJson.parseObject(body);
            requestId = text(request.get("requestId"), "requestId");
            if (requestId.length() > 128) throw new ApiException("INVALID_REQUEST", "requestId is too long", 400, false);

            String apiVersion = text(request.get("apiVersion"), "apiVersion");
            if (!apiVersion.equals(API_VERSION)) {
                throw new ApiException("UNSUPPORTED_API_VERSION", "Supported API version is 1.0", 426, false);
            }

            String operation = text(request.get("op"), "op");
            activityOperation = operation;
            if (!operation.matches("[a-z][A-Za-z0-9]*(\\.[a-zA-Z][A-Za-z0-9]*)+")) {
                throw new ApiException("INVALID_OPERATION", "Operation must be namespace-qualified", 400, false);
            }

            Map<String, Object> payload = mapOrEmpty(request.get("payload"));
            activityPayload = payload;
            if ((operation.equals("chat.send") || operation.equals("chat.sendServer"))
                && payload.get("message") instanceof String message
                && message.length() > AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH) {
                throw new ApiException("CHAT_MESSAGE_TOO_LONG",
                    "Chat message exceeds the maximum allowed length of " + AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH + " characters",
                    400, false, AgentJson.object("field", "message",
                        "maxLength", AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH,
                        "actualLength", message.length()));
            }
            meta = mapOrEmpty(request.get("meta"));
            responseContext.set(new RequestContext(operation, meta));
            int timeoutMs = boundedInt(meta.get("timeoutMs"), 5000, 100, MAX_TIMEOUT_MS, "meta.timeoutMs");

            if (!AgentOperationSchemaCatalog.isHttpOperation(operation)) {
                throw new ApiException("UNSUPPORTED_OP", "Unknown HTTP operation: " + operation, 404, false);
            }
            if (operation.equals("schematics.inspectBase64") || operation.equals("schematics.importBase64")) {
                validateSchematicBase64(payload);
            }
            AgentOperationSchemaCatalog.Validation payloadValidation =
                AgentOperationSchemaCatalog.validatePayload(operation, payload);
            if (!payloadValidation.valid()) {
                throw new ApiException("INVALID_PAYLOAD",
                    "Request payload does not conform to the operation schema", 400, false,
                    AgentJson.object("operation", operation, "schemaVersion", AgentOperationSchemaCatalog.VERSION,
                        "schemaRevision", AgentOperationSchemaCatalog.revision(),
                        "diagnostics", payloadValidation.diagnostics()));
            }

            if (!"snapshot.create".equals(operation)) {
                String cursor = optionalText(meta.get("since"));
                if (!cursor.isBlank() && !snapshots.containsKey(cursor))
                    throw new ApiException("SNAPSHOT_NOT_FOUND", "meta.since is unknown or expired", 404, false);
            }

            if (operation.equals("core.ping")) {
                Map<String,Object> result=AgentJson.object("alive",true,"providerId",AgentHttpServer.PROVIDER_ID,"gameVersion",game.displayVersion());
                recordActivity(operation,requestId,"ok",payload,result,(System.nanoTime()-activityStarted)/1_000_000L);return okOperation(requestId,operation,result);
            }
            if (operation.equals("core.getCapabilities")) {Map<String,Object> result=capabilities();recordActivity(operation,requestId,"ok",payload,result,(System.nanoTime()-activityStarted)/1_000_000L);return okOperation(requestId,operation,result);}
            if (operation.equals("core.getVersion")) {Map<String,Object> result=version();recordActivity(operation,requestId,"ok",payload,result,(System.nanoTime()-activityStarted)/1_000_000L);return okOperation(requestId,operation,result);}
            if (operation.equals("core.getOperationStatus")) {Response result=operationStatus(requestId,payload);recordActivity(operation,requestId,"ok",payload,result.body(),(System.nanoTime()-activityStarted)/1_000_000L);return result;}
            if (operation.equals("core.getTaskStatus")) {Response result=taskStatus(requestId,payload);recordActivity(operation,requestId,"ok",payload,result.body(),(System.nanoTime()-activityStarted)/1_000_000L);return result;}
            if (operation.equals("core.cancelTask")) {Response result=cancelTask(requestId,payload);recordActivity(operation,requestId,"ok",payload,result.body(),(System.nanoTime()-activityStarted)/1_000_000L);return result;}

            if (!supportedOperation(operation)) {
                throw new ApiException("UNSUPPORTED_OP", "Unknown operation: " + operation, 404, false);
            }

            validateSession(operation, meta);

            boolean mutation = isMutation(operation, payload);
            AgentOperationStore.Operation operationRecord = null;
            if (mutation) {
                String idempotencyKey = optionalText(meta.get("idempotencyKey"));
                if (idempotencyKey.isBlank() || idempotencyKey.length() > 128) {
                    throw new ApiException("MISSING_IDEMPOTENCY_KEY",
                        "meta.idempotencyKey is mandatory for every mutation", 400, false);
                }

                String fingerprint = sha256(operation + "\n" + AgentJson.stringify(payload));
                AgentOperationStore.Begin begin;
                try {
                    begin = operations.begin(idempotencyKey, requestId, operation, fingerprint);
                } catch (IllegalStateException unavailable) {
                    throw new ApiException("IDEMPOTENCY_JOURNAL_UNAVAILABLE",
                        "The mutation was not dispatched because its idempotency reservation could not be persisted",
                        503, true, AgentJson.object("reason", safeMessage(unavailable)));
                }
                if (begin.conflict()) {
                    throw new ApiException("IDEMPOTENCY_CONFLICT",
                        "The idempotency key is already associated with a different operation or payload", 409, false);
                }
                operationRecord = begin.operation();
                if (!begin.created()) {
                    Response replayed=replay(requestId,operationRecord);recordActivity(operation,requestId,"replayed",payload,replayed.body(),(System.nanoTime()-activityStarted)/1_000_000L);return replayed;
                }
            }

            boolean asyncRequested = Boolean.TRUE.equals(meta.get("async"));
            int waitMs = asyncRequested
                ? boundedInt(meta.get("asyncThresholdMs"), 1000, 50, 10000, "meta.asyncThresholdMs")
                : timeoutMs;
            if (asyncRequested && waitMs >= timeoutMs) {
                throw new ApiException("INVALID_ARGUMENT", "meta.asyncThresholdMs must be lower than meta.timeoutMs", 400, false);
            }
            AgentTaskStore.Task task = null;
            if (asyncRequested) {
                try { task = tasks.create(operation, payload, timeoutMs); }
                catch (IllegalStateException saturated) {
                    ApiException rejected = new ApiException("TASK_CAPACITY_REACHED", saturated.getMessage(), 429, true);
                    completeFailure(operationRecord, rejected);
                    throw rejected;
                }
            }
            CompletableFuture<Object> future = dispatchOnGameThread(operation, payload, timeoutMs, operationRecord, task);
            if (task != null) tasks.attach(task, future);
            try {
                Object result = future.get(waitMs, TimeUnit.MILLISECONDS);
                recordActivity(operation,requestId,"ok",payload,result,(System.nanoTime()-activityStarted)/1_000_000L);
                return ok(requestId, mapOrEmpty(result));
            } catch (TimeoutException timeout) {
                if (task != null) return partial(requestId, task.status(), errorValue("RUNNING",
                    "The operation is still running; query core.getTaskStatus with taskId before retrying",
                    true, AgentJson.object("taskId", task.id(), "operation", operation)));
                if (operationRecord != null) return partial(requestId, AgentJson.object(
                    "operationId", operationRecord.operationId(),
                    "idempotencyKey", operationRecord.idempotencyKey(),
                    "state", operationRecord.state()), errorValue("TIMEOUT",
                    "The mutation is still running; query core.getOperationStatus before retrying",
                    true, AgentJson.object("operationId", operationRecord.operationId())));
                throw new ApiException("TIMEOUT", "The game-thread operation exceeded timeoutMs", 408, true);
            } catch (ExecutionException failed) {
                Throwable cause = failed.getCause();
                if (cause instanceof ApiException api) throw api;
                throw new ApiException("INTERNAL_ERROR", safeMessage(cause), 500, false);
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw new ApiException("INTERRUPTED", "The request thread was interrupted", 503, true);
            }
        } catch (ApiException failure) {
            if(!activityOperation.isBlank())recordActivity(activityOperation,requestId,"error",activityPayload,AgentJson.object("code",failure.code,"message",failure.getMessage()),(System.nanoTime()-activityStarted)/1_000_000L);
            return error(requestId, failure);
        } catch (IllegalArgumentException malformed) {
            if(!activityOperation.isBlank())recordActivity(activityOperation,requestId,"error",activityPayload,AgentJson.object("message",malformed.getMessage()),(System.nanoTime()-activityStarted)/1_000_000L);
            return error(requestId, new ApiException("INVALID_REQUEST", malformed.getMessage(), 400, false));
        } catch (Throwable failure) {
            if(!activityOperation.isBlank())recordActivity(activityOperation,requestId,"error",activityPayload,AgentJson.object("message",safeMessage(failure)),(System.nanoTime()-activityStarted)/1_000_000L);
            return error(requestId, new ApiException("INTERNAL_ERROR", safeMessage(failure), 500, false));
        }
    }

    private void validateSession(String operation, Map<String, Object> meta) {
        String sessionId = optionalText(meta.get("sessionId"));
        boolean sessionRequired = operation.startsWith("debug.") && !operation.equals("debug.createSession");
        if (sessionId.isBlank()) {
            if (sessionRequired) {
                throw new ApiException("SESSION_REQUIRED", "meta.sessionId is required for debug operations", 400, false);
            }
            return;
        }

        try {
            sessions.require(sessionId);
        } catch (IllegalArgumentException invalid) {
            throw new ApiException("SESSION_NOT_FOUND", "The debug session is unknown or expired", 404, false);
        }
    }

    private CompletableFuture<Object> dispatchOnGameThread(String operation, Map<String, Object> payload,
                                                            int timeoutMs,
                                                            AgentOperationStore.Operation operationRecord,
                                                            AgentTaskStore.Task task) {
        CompletableFuture<Object> future = new CompletableFuture<>();
        if (Core.app == null) {
            ApiException unavailable = new ApiException("GAME_THREAD_UNAVAILABLE",
                "Mindustry application thread is not available", 503, true);
            completeFailure(operationRecord, unavailable);
            future.completeExceptionally(unavailable);
            return future;
        }

        try {
            Core.app.post(() -> {
                if (task != null && !task.markStarted()) { future.cancel(false); return; }
                try {
                    Map<String, Object> result = dispatchGameOperation(operation, payload);
                    AgentOperationSchemaCatalog.Validation responseValidation =
                        AgentOperationSchemaCatalog.validateResponse(operation, result);
                    if (!responseValidation.valid()) {
                        throw new ApiException("INTERNAL_RESPONSE_SCHEMA_VIOLATION",
                            "The provider produced a response outside its published operation schema", 500, false,
                            AgentJson.object("operation", operation,
                                "schemaVersion", AgentOperationSchemaCatalog.VERSION,
                                "schemaRevision", AgentOperationSchemaCatalog.revision(),
                                "diagnostics", responseValidation.diagnostics()));
                    }
                    if (operationRecord != null) operationRecord.complete(result);
                    future.complete(result);
                } catch (Throwable failure) {
                    ApiException api = failure instanceof ApiException known
                        ? known : new ApiException("INTERNAL_ERROR", safeMessage(failure), 500, false);
                    completeFailure(operationRecord, api);
                    future.completeExceptionally(api);
                }
            });
        } catch (Throwable failure) {
            ApiException unavailable = new ApiException("GAME_THREAD_UNAVAILABLE", safeMessage(failure), 503, true);
            completeFailure(operationRecord, unavailable);
            future.completeExceptionally(unavailable);
        }
        return future;
    }

    private static void completeFailure(AgentOperationStore.Operation operation, ApiException failure) {
        if (operation == null) return;
        operation.fail(errorValue(failure.code, failure.getMessage(), failure.retryable, failure.details));
    }

    private Map<String, Object> dispatchGameOperation(String operation, Map<String, Object> payload) {
        return switch (operation) {
            case "ui.activityPanel.enable" -> setActivityPanel(true);
            case "ui.activityPanel.disable" -> setActivityPanel(false);
            case "ui.activityPanel.toggle" -> setActivityPanel(!activityPanelEnabled);
            case "ui.activityPanel.status" -> activityPanelStatus();
            case "ui.activityPanel.getLog" -> activityPanelLog(payload);
            case "ui.activityPanel.clear" -> clearActivityPanelLog();
            case "editor.query.entities" -> editorQueryEntities(payload);
            case "editor.map.load", "editor.map.save", "editor.map.new", "editor.tool.brush", "editor.tool.symmetry", "editor.history.undo", "editor.history.redo" -> editorMutationUnavailable();
            case "servers.list" -> listServers();
            case "servers.join" -> joinServer(payload);
            case "servers.leave" -> leaveServer(payload);
            case "servers.launch", "servers.stop", "servers.settings" -> throw new ApiException("SERVER_LIFECYCLE_UNAVAILABLE","This provider cannot safely launch, stop, or reconfigure server processes",501,false);
            case "admin.kick" -> adminKick(payload);
            case "admin.ban" -> adminBan(payload);
            case "admin.runCommand" -> adminRunCommand(payload);
            case "admin.save" -> adminSave();
            case "admin.config" -> throw new ApiException("ADMIN_CONFIG_UNAVAILABLE","Runtime server configuration mutation is not exposed by this provider",501,false);
            case "build.queue.add" -> buildQueueAdd(payload);
            case "build.queue.list" -> buildQueueList(payload);
            case "build.queue.remove" -> buildQueueRemove(payload);
            case "build.queue.clear" -> buildQueueClear();
            case "build.queue.pause" -> setBuildPlanPaused(true);
            case "build.queue.resume" -> setBuildPlanPaused(false);
            case "build.queue.status" -> buildQueueStatus();
            case "event.feed.poll" -> eventFeedPoll(payload);
            case "event.feed.summary" -> AgentJson.object("summary", eventFeed.summary(System.currentTimeMillis(), boundedInt(payload.get("intervalMs"), 10000, 1000, 300000, "intervalMs")));
            case "plan.save" -> namedPlans.save(requiredText(payload.get("name"), "name"), mapList(payload.get("blocks")), stringList(payload.get("tags")));
            case "plan.list" -> AgentJson.object("plans", namedPlans.list(), "active", namedPlans.active());
            case "plan.get" -> namedPlans.get(requiredText(payload.get("name"), "name"));
            case "plan.delete" -> AgentJson.object("deleted", namedPlans.delete(requiredText(payload.get("name"), "name")));
            case "plan.pause" -> namedPlans.pause(requiredText(payload.get("name"), "name"), true);
            case "plan.resume" -> namedPlans.pause(requiredText(payload.get("name"), "name"), false);
            case "plan.activate" -> namedPlans.activate(requiredText(payload.get("name"), "name"));
            case "plan.restore" -> restoreNamedPlan(payload);
            case "worker.register" -> workers.register(requiredText(payload.get("id"), "id"), requiredText(payload.get("task"), "task"), boundedInt(payload.get("priority"), 50, 0, 100, "priority"), Boolean.TRUE.equals(payload.get("persistent")));
            case "worker.list" -> AgentJson.object("workers", workers.list(), "runnable", workers.runnable(3), "reports", workers.reports(50));
            case "worker.pause" -> workers.pause(requiredText(payload.get("id"), "id"));
            case "worker.resume" -> workers.resume(requiredText(payload.get("id"), "id"));
            case "worker.stop" -> workers.stop(requiredText(payload.get("id"), "id"));
            case "worker.remove" -> AgentJson.object("removed", workers.remove(requiredText(payload.get("id"), "id")));
            case "worker.report" -> workers.report(requiredText(payload.get("id"), "id"), requiredText(payload.get("status"), "status"), optionalText(payload.get("detail")));
            case "build.queue.preview" -> buildQueuePreview(payload);
            case "snapshot.create" -> createSnapshot(payload);
            case "tags.register" -> registerSnapshotTag(payload);
            case "tags.list" -> listSnapshotTags();
            case "tags.remove" -> removeSnapshotTag(payload);
            case "snapshot.playerChanges" -> snapshotPlayerChanges(payload);
            case "snapshot.ack" -> acknowledgeSnapshot(payload);
            case "snapshot.listCategories" -> snapshotCategories();
            case "snapshot.attentionDetail" -> snapshotAttentionDetail(payload);
            case "player.possess" -> possessPlayer(payload);
            case "player.unpossess" -> unpossessPlayer(payload);
            case "unit.list" -> listUnits(payload);
            case "unit.getState" -> getUnitState(payload);
            case "unit.command" -> commandUnits(payload);
            case "unit.control" -> controlUnit(payload);
            case "unit.enemyCommands" -> enemyUnitCommands(payload);
            case "unit.controlMultiple" -> controlMultipleUnits(payload);
            case "player.list" -> listPlayers(payload);
            case "player.get" -> getPlayer(payload);
            case "player.moveTo" -> movePlayer(payload);
            case "player.respawn" -> respawnPlayer(payload);
            case "player.damage" -> playerDamage(payload);
            case "resources.block" -> blockResources(payload);
            case "resources.core" -> coreResources(payload);
            case "resources.all" -> allResources(payload);
            case "chat.send" -> sendChat(payload, false);
            case "chat.messages" -> chatMessages(payload);
            case "chat.sendServer" -> sendChat(payload, true);
            case "chat.typing.set" -> setChatTyping(payload);
            case "chat.typing.get" -> getChatTyping();
            case "world.place.line" -> placeLine(payload);
            case "world.place.square" -> placeSquare(payload);
            case "world.place.circle" -> placeCircle(payload);
            case "world.place.conveyorAuto" -> placeConveyorAuto(payload);
            case "world.place.conveyorAuto.commit" -> commitEdit(payload);
            case "world.place.confirm" -> commitEdit(payload);
            case "world.place.cancel" -> cancelEdit(payload);
            case "world.place.setDirection" -> placeSetDirection(payload);
            case "world.place.bridge" -> placeBridge(payload);
            case "world.place.powerConnect" -> placePowerConnect(payload);
            case "world.place.connect" -> placeConnect(payload);
            case "world.edit.select" -> selectWorldBlocks(payload);
            case "world.edit.selectionInfo" -> selectionInfo(payload);
            case "world.edit.selectionCopy" -> selectionCopy(payload);
            case "world.edit.selectionMirror" -> selectionTransform(payload, false);
            case "world.edit.selectionRotate" -> selectionTransform(payload, true);
            case "world.edit.selectionSaveToSchematic" -> selectionSaveToSchematic(payload);
            case "world.edit.selectionClear" -> selectionClear(payload);
            case "world.edit.selectionDelete" -> selectionDelete(payload);
            case "world.edit.place" -> {
                if (survivalMode()) throw new ApiException("SURVIVAL_USE_QUEUE", "Direct world placement is disabled in survival; use build.queue.add", 409, false, AgentJson.object("hint", "use build.queue.add"));
                yield editBlocks("place", payload);
            }
            case "world.edit.destroy" -> editBlocks("destroy", payload);
            case "world.edit.modify" -> editBlocks("modify", payload);
            case "world.edit.setRotation" -> editRotation(payload);
            case "world.edit.setConfig" -> setConfig(payload);
            case "config.set" -> setConfig(payload);
            case "config.setBatch" -> editBlocks("config", payload);
            case "world.edit.commit" -> commitEdit(payload);
            case "world.edit.cancel" -> cancelEdit(payload);
            case "world.query.tile" -> queryTile(payload);
            case "world.query.blocksInRadius" -> queryBlocksInRadius(payload);
            case "world.query.blocksInRadiusNext" -> queryBlocksNext(payload);
            case "world.query.blocksInRect" -> queryBlocksInRect(payload, false);
            case "world.query.worldSnapshot" -> queryBlocksInRect(payload, true);
            case "world.query.links" -> queryLinks(payload);
            case "config.get" -> getBuildingConfig(payload);
            case "config.listPossible" -> listPossibleConfig(payload);
            case "display.getContent" -> getDisplayContent(payload);
            case "display.getPixels" -> getDisplayPixels(payload);
            case "processors.list" -> listProcessors(payload);
            case "processors.getState" -> processorState(requireProcessor(payload));
            case "processors.getCapabilities" -> processorCapabilities(requireProcessor(payload));
            case "processors.getTopology" -> processorTopology(requireProcessor(payload));
            case "processors.getVars" -> processorVariables(requireProcessor(payload));
            case "processors.setVar" -> setProcessorVariable(payload);
            case "processors.pause" -> controlProcessor(payload, "pause");
            case "processors.resume" -> controlProcessor(payload, "resume");
            case "processors.stop" -> controlProcessor(payload, "stop");
            case "processors.restart" -> controlProcessor(payload, "restart");
            case "commands.listCommands" -> listCommands();
            case "commands.getCommandArgs" -> commandArguments(payload);
            case "commands.validateCommand" -> validateCommand(payload);
            case "memory.readCell" -> readMemory(payload, 64);
            case "memory.writeCell" -> writeMemory(payload, 64);
            case "memory.readBank" -> readMemory(payload, 512);
            case "memory.writeBank" -> writeMemory(payload, 512);
            case "objects.getState" -> objectState(payload);
            case "objects.getSchema" -> objectSchema(payload);
            case "objects.setState" -> setObjectState(payload);
            case "debug.createSession" -> createDebugSession();
            case "debug.getState" -> debugState(payload);
            case "debug.getTrace" -> getTrace(payload);
            case "build.buildBlock" -> buildBlock(payload);
            case "build.plan.get" -> getBuildPlan();
            case "build.plan.pause" -> setBuildPlanPaused(true);
            case "build.plan.resume" -> setBuildPlanPaused(false);
            case "build.plan.edit" -> editBuildPlan(payload);
            case "build.plan.clear" -> clearBuildPlan();
            case "build.patchProgram" -> patchProgram(payload);
            case "build.getProgramAst" -> getProgramAst(payload);
            case "build.patchProgramAst" -> patchProgramAst(payload);
            case "schematics.inspectBase64" -> inspectSchematicBase64(payload);
            case "schematics.importBase64" -> importSchematicBase64(payload);
            case "schematics.exportBase64" -> exportSchematicBase64(payload);
            default -> throw new ApiException("UNSUPPORTED_OP", "Unknown operation: " + operation, 404, false);
        };
    }

    private void requireEditor(){if(Vars.state==null||Vars.state.rules==null||!Vars.state.rules.editor)throw new ApiException("EDITOR_REQUIRED","This operation is available only in singleplayer/editor mode",409,false);}
    private Map<String,Object> editorMutationUnavailable(){requireEditor();throw new ApiException("EDITOR_OPERATION_UNAVAILABLE","Editor mutation adapter is not implemented for this Mindustry build",501,false);}
    private Map<String,Object> setActivityPanel(boolean enabled){activityPanelEnabled=enabled;return AgentJson.object("ok",true,"enabled",enabled);}
    private Map<String,Object> activityPanelStatus(){return AgentJson.object("enabled",activityPanelEnabled,"visible",activityPanelEnabled,"entriesCount",activityEntries.size(),"lastEntryTime",lastActivityEntryTime==0?null:lastActivityEntryTime);}
    private Map<String,Object> activityPanelLog(Map<String,Object>payload){int limit=boundedInt(payload.get("limit"),50,1,100,"limit");long since=payload.get("since") instanceof Number n?n.longValue():0;List<Map<String,Object>>entries=new ArrayList<>();synchronized(activityEntries){for(Map<String,Object>entry:activityEntries)if(((Number)entry.get("time")).longValue()>=since)entries.add(entry);}int start=Math.max(0,entries.size()-limit);return AgentJson.object("entries",List.copyOf(entries.subList(start,entries.size())));}
    private Map<String,Object> clearActivityPanelLog(){synchronized(activityEntries){activityEntries.clear();}lastActivityEntryTime=0;return AgentJson.object("ok",true);}
    private void recordActivity(String op,String requestId,String status,Object payload,Object response,long durationMs){long now=System.currentTimeMillis();String payloadSummary=activitySummary(payload),responseSummary=activitySummary(response);Map<String,Object>entry=AgentJson.object("op",op,"requestId",requestId,"time",now,"status",status,"durationMs",durationMs,"payloadSummary",payloadSummary,"responseSummary",responseSummary);synchronized(activityEntries){activityEntries.add(entry);while(activityEntries.size()>100)activityEntries.remove(0);}lastActivityEntryTime=now;}
    private static String activitySummary(Object value){String text=AgentJson.stringify(redactActivity(value));return text.length()>512?text.substring(0,509)+"...":text;}
    private static Object redactActivity(Object value){if(value instanceof Map<?,?>map){Map<String,Object>safe=new LinkedHashMap<>();for(Map.Entry<?,?>entry:map.entrySet()){String key=String.valueOf(entry.getKey());String lower=key.toLowerCase(Locale.ROOT);safe.put(key,lower.contains("password")||lower.contains("token")||lower.contains("secret")||lower.contains("apikey")?"[redacted]":redactActivity(entry.getValue()));}return safe;}if(value instanceof List<?>list){List<Object>safe=new ArrayList<>();for(Object item:list)safe.add(redactActivity(item));return safe;}return value;}
    public boolean activityPanelVisible(){return activityPanelEnabled;}
    public List<Map<String,Object>> activityLog(){synchronized(activityEntries){return List.copyOf(activityEntries);}}
    public void clearActivityLog(){clearActivityPanelLog();}

    private Map<String,Object> editorQueryEntities(Map<String,Object>payload){requireEditor();Map<String,Object>a=mapOrEmpty(payload.get("start")),b=mapOrEmpty(payload.get("end"));int x1=requiredInt(a.get("x"),"start.x"),y1=requiredInt(a.get("y"),"start.y"),x2=requiredInt(b.get("x"),"end.x"),y2=requiredInt(b.get("y"),"end.y");requireTile(x1,y1);requireTile(x2,y2);if(x2<x1||y2<y1||(long)(x2-x1+1)*(y2-y1+1)>100000)throw new ApiException("INVALID_ARGUMENT","Invalid or oversized editor query bounds",400,false);List<Map<String,Object>>spawns=new ArrayList<>(),buildings=new ArrayList<>(),units=new ArrayList<>();for(int y=y1;y<=y2;y++)for(int x=x1;x<=x2;x++){mindustry.world.Tile tile=Vars.world.tile(x,y);if(tile.build!=null){Map<String,Object>entry=tileDescriptor(tile,x,y);buildings.add(entry);if(tile.block().name.toLowerCase(Locale.ROOT).contains("spawn"))spawns.add(entry);}}Groups.unit.each(unit->{int x=(int)(unit.x/Vars.tilesize),y=(int)(unit.y/Vars.tilesize);if(x>=x1&&x<=x2&&y>=y1&&y<=y2)units.add(unitDescriptor(unit));});return AgentJson.object("spawns",spawns,"units",units,"buildings",buildings);}

    private Map<String,Object> listServers(){
        loadSavedServerCache();
        if(!Vars.fetchedServers){try{JoinDialog.fetchServers();}catch(Throwable ignored){}}
        Map<String,Map<String,Object>> discovered=new LinkedHashMap<>();
        addServerGroups(discovered,Vars.cachedServers,"saved");
        addServerGroups(discovered,Vars.defaultServers,"community");
        refreshSavedServerStatuses(discovered);
        if(Vars.net!=null&&Vars.net.active()){
            String state=Vars.net.server()?"hosting":"connected";
            discovered.putIfAbsent("current",AgentJson.object("id","current","name",Vars.state!=null&&Vars.state.map!=null?Vars.state.map.name():"Current session","type","current","state",state,"port",Vars.port,"players",Groups.player.size()));
        }
        return AgentJson.object("servers",List.copyOf(discovered.values()),"catalogReady",Vars.fetchedServers);
    }
    private static void loadSavedServerCache(){
        if(Vars.loadedServerCache)return;
        Vars.loadedServerCache=true;
        try{
            Fi cache=Vars.serverCacheFile;
            if(cache==null||!cache.exists())return;
            Method parser=JoinDialog.class.getDeclaredMethod("parseServerString",String.class);
            parser.setAccessible(true);
            @SuppressWarnings("unchecked")
            arc.struct.Seq<ServerGroup> parsed=(arc.struct.Seq<ServerGroup>)parser.invoke(null,cache.readString());
            if(parsed!=null)Vars.cachedServers.addAll(parsed);
        }catch(Throwable failure){
            Vars.loadedServerCache=false;
            arc.util.Log.err("Failed to load saved server cache for Agent API",failure);
        }
    }
    private static void addServerGroups(Map<String,Map<String,Object>> target,arc.struct.Seq<ServerGroup> groups,String type){
        if(groups==null||target.size()>=255)return;
        for(ServerGroup group:groups){
            if(target.size()>=255)return;
            if(group==null||group.addresses==null)continue;
            for(String raw:group.addresses){
                if(target.size()>=255)return;
                if(raw==null||raw.isBlank())continue;
                String address=serverAddress(raw);int port=serverPort(raw);
                target.putIfAbsent(raw,AgentJson.object("id",raw,"name",group.name==null?address:group.name,
                    "groupName",group.name==null?address:group.name,"type",type,"state","unknown","address",address,"port",port));
            }
        }
    }
    private void refreshSavedServerStatuses(Map<String,Map<String,Object>> servers){
        if(Vars.net==null)return;
        int scheduled=0;
        for(Map<String,Object> server:servers.values()){
            if(!"saved".equals(server.get("type")))continue;
            String id=String.valueOf(server.get("id"));
            Map<String,Object> cached=serverPingResults.get(id);
            if(cached!=null){server.putAll(cached);continue;}
            if(scheduled>=64){server.put("state","queued");continue;}
            if(!serverPingsInFlight.add(id)){server.put("state","checking");continue;}
            scheduled++;
            server.put("state","checking");
            String address=String.valueOf(server.get("address"));
            int port=((Number)server.get("port")).intValue();
            Vars.net.pingHost(address,port,host->{
                Map<String,Object> status=AgentJson.object(
                    "state","online","name",host.name,"serverName",host.name,"address",host.address,"port",host.port,
                    "map",host.mapname,"players",host.players,"wave",host.wave,"version",host.version,
                    "versionType",host.versionType,"mode",String.valueOf(host.mode),"modeName",host.modeName,
                    "playerLimit",host.playerLimit,"description",host.description,"pingMs",host.ping
                );
                serverPingResults.put(id,status);
                serverPingsInFlight.remove(id);
            },error->{
                serverPingResults.put(id,AgentJson.object("state","offline","error",safeMessage(error)));
                serverPingsInFlight.remove(id);
            });
        }
    }
    private static String serverAddress(String value){
        String raw=value.trim();
        if(raw.startsWith("[")){int end=raw.indexOf(']');if(end>0)return raw.substring(1,end);}
        int colon=raw.lastIndexOf(':');
        if(colon>0&&raw.indexOf(':')==colon){try{Integer.parseInt(raw.substring(colon+1));return raw.substring(0,colon);}catch(NumberFormatException ignored){}}
        return raw;
    }
    private static int serverPort(String value){
        String raw=value.trim();int colon=raw.lastIndexOf(':');
        if(colon>0){try{return boundedInt(Integer.parseInt(raw.substring(colon+1)),Vars.port,1,65535,"port");}catch(NumberFormatException ignored){}}
        return Vars.port;
    }
    private Map<String,Object> joinServer(Map<String,Object> payload){
        if(Vars.net==null||Vars.netClient==null||Vars.net.server())throw new ApiException("CLIENT_NETWORK_UNAVAILABLE","Joining an external server requires a Mindustry client instance",503,false);
        if(activeServerSessionId!=null||Vars.net.active())throw new ApiException("ALREADY_CONNECTED","Mindustry networking is already active or connecting",409,false);
        String id=requiredText(payload.get("id"),"id");
        if("current".equals(id))throw new ApiException("INVALID_SERVER_ID","The current session is not a remote server",400,false);
        String address=serverAddress(id);int port=serverPort(id);
        String password=optionalText(payload.get("password"));
        if(!password.isBlank())throw new ApiException("SERVER_PASSWORD_UNSUPPORTED","Password-based server joins are not exposed by this Mindustry API",501,false);
        String playerName=optionalText(payload.get("asPlayerName"));
        if(!playerName.isBlank()){if(Vars.player==null)throw new ApiException("PLAYER_UNAVAILABLE","The local player is not initialized",503,false);Vars.player.name=playerName;}
        if(Vars.player==null||Vars.player.name==null||Vars.player.name.trim().isEmpty())throw new ApiException("PLAYER_NAME_REQUIRED","Set a player name before joining a server",409,false);
        if(Vars.logic!=null)Vars.logic.reset();
        Vars.net.reset();
        Vars.netClient.beginConnecting();
        String sessionId=UUID.randomUUID().toString();
        activeServerSessionId=sessionId;

        // ArcNet's connect call waits for registration; keep the Mindustry update loop free
        // so Client.update() can process the TCP/UDP handshake while this thread waits.
        Thread connectThread=new Thread(()->{
            if(!sessionId.equals(activeServerSessionId))return;
            try{
                Vars.net.connect(address,port,()->{});
            }catch(Throwable failure){
                arc.util.Log.err("Agent API server connection failed",failure);
                try{
                    Core.app.post(()->{
                        if(!sessionId.equals(activeServerSessionId))return;
                        activeServerSessionId=null;
                        if(Vars.net!=null)Vars.net.disconnect();
                        if(Vars.netClient!=null)Vars.netClient.disconnectQuietly();
                    });
                }catch(Throwable schedulingFailure){
                    arc.util.Log.err("Unable to schedule cleanup after Agent API server connection failure",schedulingFailure);
                }
            }
        },"AgentApiServerConnect");
        connectThread.setDaemon(true);
        connectThread.start();
        return AgentJson.object("ok",true,"sessionId",sessionId,"state","connecting");
    }
    private Map<String,Object> leaveServer(Map<String,Object> payload){
        String sessionId=requiredText(payload.get("sessionId"),"sessionId");
        if(activeServerSessionId==null||!activeServerSessionId.equals(sessionId))throw new ApiException("SERVER_SESSION_NOT_FOUND","The requested server session is not active",404,false);
        if(Vars.net!=null)Vars.net.disconnect();
        if(Vars.netClient!=null)Vars.netClient.disconnectQuietly();
        activeServerSessionId=null;
        return AgentJson.object("ok",true);
    }
    private void requireAdminServer(){if(Vars.netServer==null||Vars.netServer.admins==null)throw new ApiException("SERVER_ADMIN_UNAVAILABLE","Server administration is available only on a hosted server",503,false);}
    private Map<String,Object> adminKick(Map<String,Object>payload){requireAdminServer();Player player=Groups.player.getByID(requiredInt(payload.get("playerId"),"playerId"));if(player==null||player.con==null)throw new ApiException("PLAYER_NOT_FOUND","Target player is not connected",404,false);String reason=payload.get("reason") instanceof String value?value:"Kicked by Agent API";player.con.kick(reason);return AgentJson.object("ok",true);}
    private Map<String,Object> adminBan(Map<String,Object>payload){requireAdminServer();boolean banned;if(payload.get("playerId") instanceof Number n){Player player=Groups.player.getByID(n.intValue());if(player==null||player.con==null)throw new ApiException("PLAYER_NOT_FOUND","Target player is not connected",404,false);banned=Vars.netServer.admins.banPlayerID(player.con.uuid);}else banned=Vars.netServer.admins.banPlayerIP(requiredText(payload.get("ip"),"ip"));if(!banned)throw new ApiException("BAN_REJECTED","Administration rejected the ban request",409,false);return AgentJson.object("ok",true);}
    private Map<String,Object> adminRunCommand(Map<String,Object>payload){requireAdminServer();String command=requiredText(payload.get("command"),"command");arc.util.CommandHandler.CommandResponse response=Vars.netServer.clientCommands.handleMessage(command);return AgentJson.object("output",String.valueOf(response));}
    private Map<String,Object> adminSave(){if(Vars.control==null||Vars.control.saves==null||Vars.control.saves.getCurrent()==null)throw new ApiException("SAVE_UNAVAILABLE","There is no active save slot",409,false);mindustry.game.Saves.SaveSlot slot=Vars.control.saves.getCurrent();slot.save();return AgentJson.object("ok",true,"saveName",slot.file.name());}

    private Map<String,Object> createSnapshot(Map<String,Object> payload){
        return createSnapshot(payload, true);
    }

    Map<String,Object> createSnapshot(Map<String,Object> payload, boolean captureWorldState){
        boolean includeFull = Boolean.TRUE.equals(payload.get("includeFull"));
        String sinceId=includeFull?null:(payload.get("since") instanceof String value?value:null);
        if (!includeFull && (sinceId == null || sinceId.isBlank()))
            throw new ApiException("BOOTSTRAP_REQUIRED", "A full snapshot is required before requesting deltas", 409, false,
                AgentJson.object("hint", "call snapshot.create with includeFull:true or pass since"));
        List<String> categories=stringList(payload.get("categories"));
        if (categories.isEmpty()) categories=List.of("messages","processorNotifications","blockChanges","attention","playerChanges","chat","resources","displays");
        SnapshotState previous=sinceId==null?null:snapshots.get(sinceId);
        if(sinceId!=null&&previous==null)throw new ApiException("SNAPSHOT_NOT_FOUND","since snapshot is unknown or expired",404,false);
        long sinceTime=previous==null?0:previous.createdAt;
        long throughChatSequence=currentChatSequence();
        long sinceChatSequence=previous==null?0:previous.chatSequence;
        long throughBlockSequence=currentBlockSequence();
        long sinceBlockSequence=previous==null?0:previous.blockSequence;
        Map<String,Object> deltas=new LinkedHashMap<>();
        Map<Integer,Map<String,Object>> players=captureWorldState?currentPlayerStates():Map.of();
        // Full-map display discovery is expensive; only do it when explicitly requested.
        List<Map<String,Object>> displayState=captureWorldState && categories.contains("displays")
            ? snapshotDisplays() : List.of();
        for(String category:categories){ switch(category){
            case "messages", "chat" -> {List<Map<String,Object>> values; synchronized(chatHistory){values=chatHistory.stream().filter(e->((Number)e.get("sequence")).longValue()>sinceChatSequence&&((Number)e.get("sequence")).longValue()<=throughChatSequence).toList();} deltas.put(category,values);}
            case "blockChanges" -> {List<Map<String,Object>> values; synchronized(blockChangeHistory){values=blockChangeHistory.stream().filter(e->((Number)e.get("sequence")).longValue()>sinceBlockSequence&&((Number)e.get("sequence")).longValue()<=throughBlockSequence).toList();} deltas.put(category,values);}
            case "playerChanges" -> deltas.put(category,computePlayerChanges(previous,players));
            case "resources" -> deltas.put(category,allResources(Map.of()).get("cores"));
            case "displays" -> deltas.put(category,changedDisplayMetadata(previous==null?null:previous.deltas.get("displays"),displayState));
            case "attention" -> { synchronized(attentionHistory){ deltas.put(category, attentionHistory.stream().filter(e -> ((Number)e.get("time")).longValue() > sinceTime).toList()); } }
            case "processorNotifications" -> deltas.put(category, AgentJson.object("status", "NOT_COLLECTED", "reason", "Mindustry v160.5 exposes no stable public hook for LogicDisplay/MessageBlock processor print output; native LExecutor internals are not instrumented."));
            default -> throw new ApiException("INVALID_CATEGORY","Unsupported snapshot category: "+category,400,false);
        }}
        Map<String,Object> storedState=new LinkedHashMap<>(deltas); storedState.put("displays",displayState);
        String id=UUID.randomUUID().toString(); snapshots.put(id,new SnapshotState(System.currentTimeMillis(),throughChatSequence,throughBlockSequence,storedState,players));
        while(snapshots.size()>100)snapshots.remove(snapshots.keySet().iterator().next());
        return AgentJson.object("snapshotId",id,"since",sinceId,"deltas",deltas,"summaryOnly",false,"includeFull",includeFull);
    }
    private Map<String,Object> buildResponseDelta(Map<String,Object> requestMeta) {
        String sinceId=optionalText(requestMeta.get("since"));
        if(sinceId.isBlank()) return null;
        CompletableFuture<Map<String,Object>> future=new CompletableFuture<>();
        Runnable task=()->buildResponseDeltaTask(future,sinceId,requestMeta,true);
        if(Core.app==null || Vars.world==null || Vars.world.width()<=0 || Vars.world.height()<=0)
            buildResponseDeltaTask(future,sinceId,requestMeta,false);
        else try{Core.app.post(task);}
        catch(Throwable failure){buildResponseDeltaTask(future,sinceId,requestMeta,false);}
        try{return future.get(5000,TimeUnit.MILLISECONDS);}
        catch(TimeoutException failure){throw new ApiException("TIMEOUT","Delta snapshot capture exceeded 5000ms",408,true);}
        catch(InterruptedException failure){Thread.currentThread().interrupt();throw new ApiException("INTERRUPTED","Delta snapshot capture was interrupted",503,true);}
        catch(ExecutionException failure){Throwable cause=failure.getCause();if(cause instanceof ApiException api)throw api;throw new ApiException("INTERNAL_ERROR",safeMessage(cause),500,false);}
    }

    private void buildResponseDeltaTask(CompletableFuture<Map<String,Object>> future,String sinceId,
                                        Map<String,Object> requestMeta,boolean captureWorldState) {
        try {
            SnapshotState previous=snapshots.get(sinceId);
            if(previous==null) throw new ApiException("SNAPSHOT_NOT_FOUND","meta.since is unknown or expired",404,false);
            long sinceTime=previous.createdAt;
            long sinceChatSequence=previous.chatSequence;
            long throughChatSequence=currentChatSequence();
            long sinceBlockSequence=previous.blockSequence;
            long throughBlockSequence=currentBlockSequence();
            List<String> requestedEvents=stringList(requestMeta.get("events"));
            List<Map<String,Object>> events=collectSnapshotEvents(requestedEvents,sinceBlockSequence,throughBlockSequence,sinceChatSequence,throughChatSequence);
            Map<String,Object> tags=new LinkedHashMap<>(); List<String> warnings=new ArrayList<>();
            for(String tag:stringList(requestMeta.get("tags"))) {
                TagRegistration registration=snapshotTags.get(tag);
                if(registration==null){warnings.add("Unregistered tag ignored: "+tag);continue;}
                tags.put(tag,collectSnapshotEvents(registration.events(),sinceBlockSequence,throughBlockSequence,sinceChatSequence,throughChatSequence));
            }
            List<Map<String,Object>> chat;
            synchronized(chatHistory){chat=chatHistory.stream().filter(e->((Number)e.get("sequence")).longValue()>sinceChatSequence&&((Number)e.get("sequence")).longValue()<=throughChatSequence).toList();}
            // Reuse cached display metadata for event deltas; never rescan the entire map here.
            List<Map<String,Object>> displayState=castMapList(previous.deltas.get("displays"));
            List<Map<String,Object>> displayChanges=List.of();
            Map<Integer,Map<String,Object>> players=captureWorldState?currentPlayerStates():previous.playerStates;
            Map<String,Object> storedState=AgentJson.object("displays",displayState,"playerChanges",computePlayerChanges(previous,players));
            String id=UUID.randomUUID().toString();
            snapshots.put(id,new SnapshotState(System.currentTimeMillis(),throughChatSequence,throughBlockSequence,storedState,players));
            while(snapshots.size()>100)snapshots.remove(snapshots.keySet().iterator().next());
            List<Map<String,Object>> blockChanges=events.stream()
                .filter(event->"blockChanges".equals(event.get("type")))
                .map(event->mapOrEmpty(event.get("event"))).toList();
            Map<String,Object> delta=AgentJson.object("snapshotId",id,"since",sinceId,"events",events,"blockChanges",blockChanges,
                "tags",tags,"chat",chat,"displays",displayChanges,"hasMore",false,"bootstrapRequired",false);
            Map<String,Object> result=AgentJson.object("delta",delta);
            if(!warnings.isEmpty())result.put("warnings",warnings);
            future.complete(result);
        } catch(Throwable failure) { future.completeExceptionally(failure); }
    }

    @SuppressWarnings("unchecked")
    private List<Map<String,Object>> castMapList(Object value) {
        if(!(value instanceof List<?> list)) return List.of();
        List<Map<String,Object>> result=new ArrayList<>();
        for(Object item:list) if(item instanceof Map<?,?> map) result.add(stringMap(map));
        return List.copyOf(result);
    }

    private long currentChatSequence(){synchronized(chatHistory){return chatSequence;}}

    private long currentBlockSequence(){synchronized(blockChangeHistory){return blockChangeSequence;}}

    private List<Map<String,Object>> collectSnapshotEvents(List<String> requested,long sinceBlockSequence,long throughBlockSequence,long sinceChatSequence,long throughChatSequence){
        if(requested.isEmpty())return List.of(); List<Map<String,Object>> result=new ArrayList<>();
        for(String type:requested){
            if(type.equals("blockChanges")){synchronized(blockChangeHistory){for(Map<String,Object> e:blockChangeHistory){long sequence=((Number)e.get("sequence")).longValue();if(sequence>sinceBlockSequence&&sequence<=throughBlockSequence)result.add(AgentJson.object("type",type,"event",e));}}}
            else if(type.equals("chat")||type.equals("messages")){synchronized(chatHistory){for(Map<String,Object> e:chatHistory){long sequence=((Number)e.get("sequence")).longValue();if(sequence>sinceChatSequence&&sequence<=throughChatSequence)result.add(AgentJson.object("type",type,"event",e));}}}
        } return List.copyOf(result);
    }

    private List<Map<String,Object>> changedDisplayMetadata(Object previousRaw,List<Map<String,Object>> current) {
        Map<String,Map<String,Object>> previous=new LinkedHashMap<>();
        if(previousRaw instanceof List<?> values) for(Object value:values) {
            if(value instanceof Map<?,?> map) {
                Map<String,Object> item=stringMap(map);
                previous.put(item.get("x")+":"+item.get("y"),item);
            }
        }
        List<Map<String,Object>> changed=new ArrayList<>();
        Set<String> seen=new HashSet<>();
        for(Map<String,Object> item:current) {
            String key=item.get("x")+":"+item.get("y"); seen.add(key);
            if(!java.util.Objects.equals(previous.get(key),item)) {
                Map<String,Object> entry=new LinkedHashMap<>(item); entry.put("changed",true); changed.add(entry);
            }
        }
        for(Map.Entry<String,Map<String,Object>> entry:previous.entrySet()) if(!seen.contains(entry.getKey()))
            changed.add(AgentJson.object("x",entry.getValue().get("x"),"y",entry.getValue().get("y"),"removed",true));
        return List.copyOf(changed);
    }

    Map<String,Object> registerSnapshotTag(Map<String,Object> payload){
        String tag=requiredText(payload.get("tag"),"tag"); if(tag.length()>64)throw new ApiException("INVALID_ARGUMENT","tag must be at most 64 characters",400,false);
        List<String> events=stringList(payload.get("events")); if(events.isEmpty())throw new ApiException("INVALID_ARGUMENT","events must contain at least one event type",400,false);
        if(events.stream().anyMatch(e->!TAG_EVENT_TYPES.contains(e)))throw new ApiException("INVALID_ARGUMENT","Unsupported tag event type",400,false);
        TagRegistration existing=snapshotTags.get(tag); if(existing!=null&&!existing.events().equals(events))throw new ApiException("TAG_CONFLICT","Tag is already registered with different events",409,false);
        if(existing==null)snapshotTags.put(tag,new TagRegistration(UUID.randomUUID().toString(),List.copyOf(events)));
        TagRegistration value=snapshotTags.get(tag); return AgentJson.object("ok",true,"tag",tag,"tagId",value.id(),"events",value.events());
    }
    private Map<String,Object> listSnapshotTags(){Map<String,Object> result=new LinkedHashMap<>();snapshotTags.forEach((tag,value)->result.put(tag,AgentJson.object("tagId",value.id(),"events",value.events())));return AgentJson.object("tags",result);}
    private Map<String,Object> removeSnapshotTag(Map<String,Object> payload){return AgentJson.object("ok",snapshotTags.remove(requiredText(payload.get("tag"),"tag"))!=null);}
    public Map<String,Object> deltaMetaForResponse(Map<String,Object> requestMeta){
        Map<String,Object> result=AgentJson.object("delta",null,"bootstrapRequired",true,"bootstrapHint","call snapshot.create with includeFull:true to initialize cursor");
        Map<String,Object> built=buildResponseDelta(requestMeta); if(built!=null){result.clear();result.putAll(built);result.put("bootstrapRequired",false);} return result;
    }

    private void captureAutomaticSnapshot(){
        List<String> categories=List.of("messages","processorNotifications","blockChanges","attention","playerChanges","chat","resources","displays");
        Map<String,Object> payload=AgentJson.object("categories",categories);
        if(latestAutomaticSnapshotId!=null)payload.put("since",latestAutomaticSnapshotId);
        Map<String,Object> snapshot=createSnapshot(payload);
        latestAutomaticSnapshotId=String.valueOf(snapshot.get("snapshotId"));
        latestAutomaticSnapshot=java.util.Collections.unmodifiableMap(new LinkedHashMap<>(snapshot));
    }
    public Map<String,Object> snapshotForResponse(){ refreshAutomaticSnapshot(5000); return latestAutomaticSnapshot; }
    private void refreshAutomaticSnapshot(int timeoutMs){
        if(Core.app==null)return;
        CompletableFuture<Void> future=new CompletableFuture<>();
        try{Core.app.post(()->{try{captureAutomaticSnapshot();future.complete(null);}catch(Throwable failure){future.completeExceptionally(failure);}});}
        catch(Throwable failure){arc.util.Log.err("Unable to schedule automatic snapshot capture",failure);return;}
        try{future.get(timeoutMs,TimeUnit.MILLISECONDS);}
        catch(TimeoutException failure){arc.util.Log.err("Automatic snapshot capture timed out",failure);}
        catch(InterruptedException failure){Thread.currentThread().interrupt();arc.util.Log.err("Automatic snapshot capture interrupted",failure);}
        catch(ExecutionException failure){arc.util.Log.err("Automatic snapshot capture failed",failure.getCause());}
    }
    private Map<Integer,Map<String,Object>> currentPlayerStates(){Map<Integer,Map<String,Object>>states=new LinkedHashMap<>();Groups.player.each(player->states.put(player.id(),playerDescriptor(player)));return states;}
    private List<Map<String,Object>> computePlayerChanges(SnapshotState previous,Map<Integer,Map<String,Object>>current){List<Map<String,Object>>changes=new ArrayList<>();for(Map.Entry<Integer,Map<String,Object>>entry:current.entrySet()){Map<String,Object>old=previous==null?null:previous.playerStates.get(entry.getKey());Map<String,Object>now=entry.getValue();Map<String,Object>delta=new LinkedHashMap<>();if(old==null)delta.put("joined",true);else for(String key:List.of("team","x","y","health","dead"))if(!java.util.Objects.equals(old.get(key),now.get(key)))delta.put(key,AgentJson.object("from",old.get(key),"to",now.get(key)));if(!delta.isEmpty())changes.add(AgentJson.object("playerId",entry.getKey(),"changes",delta));}return changes;}
    private List<Map<String,Object>> snapshotDisplays(){List<Map<String,Object>>result=new ArrayList<>();if(Vars.world==null)return result;for(int y=0;y<Vars.world.height();y++)for(int x=0;x<Vars.world.width();x++){mindustry.world.Tile tile=Vars.world.tile(x,y);if(tile==null||!(tile.build instanceof mindustry.world.blocks.logic.LogicDisplay.LogicDisplayBuild display))continue;int width=display.buffer==null?0:display.buffer.getWidth(),height=display.buffer==null?0:display.buffer.getHeight();result.add(AgentJson.object("x",x,"y",y,"type",tile.block().name,"width",width,"height",height,"changed",false,"lastFlushTick",null,"coordinateSystem","bottom-left-origin, y-up"));}return result;}
    private Map<String,Object> snapshotPlayerChanges(Map<String,Object>payload){SnapshotState state=requireSnapshot(payload);int playerId=requiredInt(payload.get("playerId"),"playerId");Map<String,Object>changes=new LinkedHashMap<>();Object raw=state.deltas.get("playerChanges");if(raw instanceof List<?> list)for(Object value:list){Map<String,Object>entry=mapOrEmpty(value);if(entry.get("playerId") instanceof Number n&&n.intValue()==playerId)changes.putAll(mapOrEmpty(entry.get("changes")));}return AgentJson.object("playerId",playerId,"changes",changes);}
    private Map<String,Object> acknowledgeSnapshot(Map<String,Object>payload){String id=requiredText(payload.get("snapshotId"),"snapshotId");if(!snapshots.containsKey(id))throw new ApiException("SNAPSHOT_NOT_FOUND","Snapshot id is unknown",404,false);lastAcknowledgedSnapshot=id;return AgentJson.object("ok",true);}
    private Map<String,Object> snapshotCategories(){return AgentJson.object("categories",List.of(AgentJson.object("name","messages","description","Chat and system messages","supportsDetailPerPlayer",false),AgentJson.object("name","processorNotifications","description","NOT_COLLECTED: no stable public processor output hook in Mindustry v160.5","supportsDetailPerPlayer",false),AgentJson.object("name","blockChanges","description","Completed block placement and destruction events","supportsDetailPerPlayer",true),AgentJson.object("name","attention","description","Collected: coreDamage, enemyNearCore, fire and critical blockDestroyed; other attention types are NOT_COLLECTED","supportsDetailPerPlayer",false),AgentJson.object("name","playerChanges","description","Player state deltas","supportsDetailPerPlayer",true),AgentJson.object("name","chat","description","Chat event history","supportsDetailPerPlayer",false),AgentJson.object("name","resources","description","Per-core resource snapshot","supportsDetailPerPlayer",false),AgentJson.object("name","displays","description","Display metadata with Mindustry coordinate system","supportsDetailPerPlayer",false)));}
    private Map<String,Object> snapshotAttentionDetail(Map<String,Object>payload){SnapshotState state=requireSnapshot(payload);String category=requiredText(payload.get("category"),"category");Object details=state.deltas.get(category);if(details==null)throw new ApiException("CATEGORY_NOT_IN_SNAPSHOT","Category was not requested in this snapshot",404,false);return AgentJson.object("details",details);}
    private SnapshotState requireSnapshot(Map<String,Object>payload){String id=requiredText(payload.get("snapshotId"),"snapshotId");SnapshotState state=snapshots.get(id);if(state==null)throw new ApiException("SNAPSHOT_NOT_FOUND","Snapshot id is unknown or expired",404,false);return state;}
    private static final class SnapshotState{final long createdAt;final long chatSequence;final long blockSequence;final Map<String,Object>deltas;final Map<Integer,Map<String,Object>>playerStates;SnapshotState(long createdAt,long chatSequence,long blockSequence,Map<String,Object>deltas,Map<Integer,Map<String,Object>>playerStates){this.createdAt=createdAt;this.chatSequence=chatSequence;this.blockSequence=blockSequence;this.deltas=deltas;this.playerStates=playerStates;}}
    private record RequestContext(String operation,Map<String,Object> meta) {}
    private record TagRegistration(String id,List<String> events) {}

    private Map<String,Object> possessPlayer(Map<String,Object>payload){
        Player player=Groups.player.getByID(requiredInt(payload.get("playerId"),"playerId"));
        if(player==null)throw new ApiException("PLAYER_NOT_FOUND","Unknown player id",404,false);
        String target=requiredText(payload.get("target"),"target");
        if("unit".equals(target)){
            Unit unit=Groups.unit.getByID(requiredInt(payload.get("targetId"),"targetId"));
            if(unit==null)throw new ApiException("UNIT_NOT_FOUND","Target unit not found",404,false);
            if(unit.team.id!=player.team().id)throw new ApiException("TEAM_MISMATCH","A player may only possess a same-team unit",403,false);
            if(unit.controller()==null)throw new ApiException("UNIT_NOT_CONTROLLABLE","Unit type does not support player control",409,false);
            Call.unitControl(player,unit);
            return AgentJson.object("ok",true,"possessedType","unit","possessedId",unit.id);
        }
        if("turret".equals(target)||"block".equals(target)){
            Map<String,Object>pos=mapOrEmpty(payload.get("targetPos"));
            int x=requiredInt(pos.get("x"),"targetPos.x"),y=requiredInt(pos.get("y"),"targetPos.y");
            mindustry.world.Tile tile=requireTile(x,y);
            Building building=tile.build;
            if(building==null)throw new ApiException("BUILDING_NOT_FOUND","No building at requested tile",404,false);
            if(building.team!=player.team())throw new ApiException("TEAM_MISMATCH","A player may only control a same-team building",403,false);
            if("turret".equals(target)&&!(building instanceof mindustry.world.blocks.defense.turrets.Turret.TurretBuild))
                throw new ApiException("NOT_A_TURRET","Target building is not a turret",400,false);
            Unit current=player.unit();
            if(current==null||current.dead)throw new ApiException("PLAYER_UNIT_UNAVAILABLE","Player has no live unit to transfer into block control",409,false);
            if(building instanceof mindustry.world.blocks.defense.turrets.Turret.TurretBuild turret){
                if(!turret.canControl())throw new ApiException("BLOCK_NOT_CONTROLLABLE","Turret does not allow player control",409,false);
                Unit turretUnit=turret.unit();
                if(turretUnit==null)throw new ApiException("BLOCK_UNIT_UNAVAILABLE","Turret has no control unit",409,false);
                Call.unitControl(player,turretUnit);
                if(player.unit()!=turretUnit)throw new ApiException("CONTROL_REJECTED","Mindustry did not transfer player control to the turret",409,false);
            }else{
                if(!building.canControlSelect(current))throw new ApiException("BLOCK_NOT_CONTROLLABLE","Building rejects player control selection",409,false);
                Call.buildingControlSelect(player,building);
                if(player.unit()==current)throw new ApiException("CONTROL_REJECTED","Mindustry did not transfer player control to the building",409,false);
            }
            return AgentJson.object("ok",true,"possessedType",target,"possessedId",building.id);
        }
        throw new ApiException("INVALID_ARGUMENT","target must be unit, turret or block",400,false);
    }
    private Map<String,Object> unpossessPlayer(Map<String,Object>payload){Player player=Groups.player.getByID(requiredInt(payload.get("playerId"),"playerId"));if(player==null)throw new ApiException("PLAYER_NOT_FOUND","Unknown player id",404,false);Call.unitClear(player);return AgentJson.object("ok",true);}

    private Map<String,Object> listUnits(Map<String,Object>payload){Integer team=payload.get("team") instanceof Number n?n.intValue():null;boolean radiusFilter=payload.get("radius") instanceof Number;double radius=radiusFilter?requiredFiniteNumber(payload.get("radius"),"radius"):Double.POSITIVE_INFINITY;double cx=payload.get("x") instanceof Number n?n.doubleValue():(Vars.player==null?0:Vars.player.x),cy=payload.get("y") instanceof Number n?n.doubleValue():(Vars.player==null?0:Vars.player.y);List<Map<String,Object>>units=new ArrayList<>();Groups.unit.each(unit->{if(team!=null&&unit.team.id!=team)return;if(radiusFilter){double dx=unit.x-cx,dy=unit.y-cy;if(dx*dx+dy*dy>radius*radius)return;}units.add(unitDescriptor(unit));});return AgentJson.object("units",units);}
    private Map<String,Object> getUnitState(Map<String,Object>payload){Unit unit=Groups.unit.getByID(requiredInt(payload.get("id"),"id"));if(unit==null)throw new ApiException("UNIT_NOT_FOUND","Unknown unit id",404,false);return unitDescriptor(unit);}
    private Map<String,Object> unitDescriptor(Unit unit){String command=null;Map<String,Object>target=null;if(unit.controller() instanceof CommandAI ai){if(ai!=null){UnitCommand current=ai.currentCommand();command=current==null?null:current.name;if(ai.targetPos!=null)target=AgentJson.object("x",ai.targetPos.x,"y",ai.targetPos.y);}}String controller=unit.controller()==null?null:unit.controller().getClass().getSimpleName();return AgentJson.object("id",unit.id,"type",unit.type==null?"unknown":unit.type.name,"team",unit.team.id,"x",unit.x,"y",unit.y,"health",unit.health,"controller",controller,"command",command,"target",target,"flags",List.of(unit.dead?"dead":"alive",unit.isShooting()?"shooting":"not-shooting",unit.controller()!=null?"controllable":"no-controller"));}

    private Map<String,Object> commandUnits(Map<String,Object>payload){List<?>ids=(List<?>)payload.get("ids");String command=requiredText(payload.get("command"),"command");Map<String,Object>target=mapOrEmpty(payload.get("target"));List<Map<String,Object>>applied=new ArrayList<>();for(Object value:ids){int id=((Number)value).intValue();Unit unit=Groups.unit.getByID(id);if(unit==null)continue;if(Vars.player!=null&&unit.team.id!=Vars.player.team().id)continue;if(!(unit.controller() instanceof CommandAI ai))continue;
            if("stop".equals(command)){ai.clearCommands();unit.vel.setZero();}
            else if("follow".equals(command)){Unit follow=Groups.unit.getByID(requiredInt(payload.get("followId"),"followId"));if(follow==null)continue;ai.command(UnitCommand.assistCommand);ai.commandTarget(follow);}
            else if("mine".equals(command)){ai.command(UnitCommand.mineCommand);}
            else{ai.command(UnitCommand.moveCommand);if(target.get("x") instanceof Number&&target.get("y") instanceof Number){Vec2 pos=new Vec2(((Number)target.get("x")).floatValue(),((Number)target.get("y")).floatValue());if("patrol".equals(command))ai.commandQueue(pos);else ai.commandPosition(pos);}}
            applied.add(AgentJson.object("id",id,"command",command,"ok",true));}
        return AgentJson.object("ok",true,"applied",applied);}

    private Map<String,Object> controlUnit(Map<String,Object>payload){Unit unit=Groups.unit.getByID(requiredInt(payload.get("id"),"id"));if(unit==null)throw new ApiException("UNIT_NOT_FOUND","Unknown unit id",404,false);Player controller=Groups.player.find(player->player.unit()==unit);if(controller==null)throw new ApiException("NOT_IN_CONTROL","Unit is not possessed by a player",403,false);String action=requiredText(payload.get("action"),"action");
        switch(action){case "shoot" -> controller.shooting(true);case "stop" -> {controller.shooting(false);unit.vel.setZero();}case "move" -> {float x=(float)requiredFiniteNumber(payload.get("x"),"x"),y=(float)requiredFiniteNumber(payload.get("y"),"y");unit.moveAt(new Vec2(x-unit.x,y-unit.y).nor());}case "aim" -> unit.aimLook((float)requiredFiniteNumber(payload.get("aimX"),"aimX"),(float)requiredFiniteNumber(payload.get("aimY"),"aimY"));case "drill" -> {mindustry.world.Tile tile=requireTile(requiredInt(payload.get("drillX"),"drillX"),requiredInt(payload.get("drillY"),"drillY"));unit.mineTile(tile);}case "launch" -> throw new ApiException("LAUNCH_UNSUPPORTED","Payload launch control is not supported for this unit controller",501,false);default -> throw new ApiException("INVALID_ARGUMENT","Unknown unit control action",400,false);}
        return AgentJson.object("ok",true,"state",unitDescriptor(unit));}

    private Map<String,Object> controlMultipleUnits(Map<String,Object>payload){List<?>ids=(List<?>)payload.get("ids");String action=requiredText(payload.get("action"),"action");Map<String,Object>params=mapOrEmpty(payload.get("params"));List<Map<String,Object>>applied=new ArrayList<>(),failed=new ArrayList<>();for(Object value:ids){int id=((Number)value).intValue();Map<String,Object>request=new LinkedHashMap<>(params);request.put("id",id);request.put("action",action);try{controlUnit(request);applied.add(AgentJson.object("id",id,"ok",true));}catch(ApiException e){failed.add(AgentJson.object("id",id,"reason",e.code));}}return AgentJson.object("applied",applied,"failed",failed);}

    private Map<String,Object> enemyUnitCommands(Map<String,Object>payload){int team=payload.get("team") instanceof Number n?n.intValue():(Vars.player==null?1:Vars.player.team().id);List<Map<String,Object>>units=new ArrayList<>();Groups.unit.each(unit->{if(unit.team.id==team)return;String command=null;Map<String,Object>target=null;if(unit.controller() instanceof CommandAI ai){if(ai!=null){UnitCommand current=ai.currentCommand();command=current==null?null:current.name;if(ai.targetPos!=null)target=AgentJson.object("x",ai.targetPos.x,"y",ai.targetPos.y);}}units.add(AgentJson.object("id",unit.id,"command",command,"target",target));});return AgentJson.object("units",units);}

    private Map<String,Object> listPlayers(Map<String,Object>payload){List<Map<String,Object>>players=new ArrayList<>();Integer team=payload.get("team") instanceof Number n?n.intValue():null;Groups.player.each(player->{if(team==null||player.team().id==team)players.add(playerDescriptor(player));});return AgentJson.object("players",players);}
    private Map<String,Object> getPlayer(Map<String,Object>payload){int id=requiredInt(payload.get("id"),"id");Player player=Groups.player.getByID(id);if(player==null)throw new ApiException("PLAYER_NOT_FOUND","Unknown player id",404,false);return playerDescriptor(player);}
    private Map<String,Object> playerDescriptor(Player player){Unit unit=player.unit();Object controller=null,controlledBlock=null;if(unit!=null)try{Object c=unit.getClass().getMethod("controller").invoke(unit);controller=c==null?null:c.getClass().getSimpleName();}catch(ReflectiveOperationException ignored){}if(unit instanceof mindustry.gen.BlockUnitc blockUnit){Building building=blockUnit.tile();if(building!=null)controlledBlock=AgentJson.object("x",building.tileX(),"y",building.tileY(),"type",building.block.name,"id",building.id);}return AgentJson.object("id",player.id(),"name",player.name(),"team",player.team().id,"x",player.x,"y",player.y,"health",unit==null?null:unit.health,"maxHealth",unit==null?null:unit.maxHealth,"dead",player.dead(),"unitId",unit==null?null:unit.id,"controllerType",controller,"controlledBlock",controlledBlock);}

    private Map<String,Object> movePlayer(Map<String,Object> payload) {
        Player player = Groups.player.getByID(requiredInt(payload.get("playerId"), "playerId"));
        if (player == null) throw new ApiException("PLAYER_NOT_FOUND", "Unknown player id", 404, false);
        if (player != Vars.player) throw new ApiException("LOCAL_PLAYER_ONLY", "Physical movement can only control the local player's unit", 403, false);
        if (player.unit() == null || player.dead()) throw new ApiException("PLAYER_UNIT_UNAVAILABLE", "Player has no live unit to move", 409, false);
        String mode = requiredText(payload.get("mode"), "mode");
        if ("stop".equals(mode)) {
            playerMoveTargets.remove(player.id());
            player.unit().vel.setZero();
            return AgentJson.object("ok", true, "moving", false, "x", player.x, "y", player.y);
        }
        float x = player.x, y = player.y;
        Map<String,Object> target = mapOrEmpty(payload.get("target")), offset = mapOrEmpty(payload.get("offset"));
        if ("to".equals(mode)) {
            x = (float)requiredFiniteNumber(target.get("x"), "target.x");
            y = (float)requiredFiniteNumber(target.get("y"), "target.y");
        } else if ("by".equals(mode)) {
            x += (float)requiredFiniteNumber(target.get("x"), "target.x");
            y += (float)requiredFiniteNumber(target.get("y"), "target.y");
        } else if ("toPlayer".equals(mode)) {
            Player other = Groups.player.getByID(requiredInt(payload.get("playerTarget"), "playerTarget"));
            if (other == null) throw new ApiException("PLAYER_NOT_FOUND", "Target player not found", 404, false);
            x = other.x; y = other.y;
        } else if ("toBlock".equals(mode)) {
            Map<String,Object> b = mapOrEmpty(payload.get("blockTarget"));
            mindustry.world.Tile tile = requireTile(requiredInt(b.get("x"), "blockTarget.x"), requiredInt(b.get("y"), "blockTarget.y"));
            x = tile.worldx(); y = tile.worldy();
        } else {
            throw new ApiException("INVALID_ARGUMENT", "mode must be to, by, toPlayer, toBlock or stop", 400, false);
        }
        x += (float)numberOrZero(offset.get("x")); y += (float)numberOrZero(offset.get("y"));
        playerMoveTargets.put(player.id(), new Vec2(x, y));
        return AgentJson.object("ok", true, "moving", true, "x", player.x, "y", player.y,
            "targetX", x, "targetY", y, "movement", "continuous-unit-control");
    }

    private void updatePlayerMovement() {
        Player player = Vars.player;
        if (player == null || player.dead() || player.unit() == null) {
            playerMoveTargets.clear();
            autoBuildApproachActive = false;
            return;
        }
        Unit unit = player.unit();
        Vec2 destination = playerMoveTargets.get(player.id());
        float stopDistance = 5f;
        if (destination == null && !Vars.state.rules.infiniteResources && player.isBuilder()
            && unit.updateBuilding() && unit.plans() != null && unit.plans().size > 0) {
            BuildPlan plan = unit.plans().first();
            if (plan != null) {
                destination = new Vec2(plan.x * Vars.tilesize + Vars.tilesize / 2f,
                    plan.y * Vars.tilesize + Vars.tilesize / 2f);
                stopDistance = Math.max(0f, unit.type.buildRange - 2f);
                autoBuildApproachActive = true;
            }
        }
        if (destination == null) {
            if (autoBuildApproachActive) {
                unit.vel.setZero();
                autoBuildApproachActive = false;
            }
            return;
        }
        float dx = destination.x - unit.x, dy = destination.y - unit.y;
        float distance = (float)Math.sqrt(dx * dx + dy * dy);
        if (distance <= stopDistance) {
            if (playerMoveTargets.remove(player.id()) != null || autoBuildApproachActive) unit.vel.setZero();
            autoBuildApproachActive = false;
            return;
        }
        // Follow the target at the unit's native top speed instead of accelerating from rest every tick.
        float movementSpeed = unit.speed() * 1.10f;
        unit.vel.set(dx / distance * movementSpeed, dy / distance * movementSpeed);
    }

    private Map<String,Object> respawnPlayer(Map<String,Object>payload){Player player=Groups.player.getByID(requiredInt(payload.get("playerId"),"playerId"));if(player==null)throw new ApiException("PLAYER_NOT_FOUND","Unknown player id",404,false);if(!player.dead())throw new ApiException("PLAYER_NOT_DEAD","Player is not dead",409,false);mindustry.world.blocks.storage.CoreBlock.CoreBuild core=null;if(payload.get("coreBlock") instanceof Map<?,?> raw){Map<String,Object>b=mapOrEmpty(raw);mindustry.world.Tile tile=requireTile(requiredInt(b.get("x"),"coreBlock.x"),requiredInt(b.get("y"),"coreBlock.y"));if(tile.build instanceof mindustry.world.blocks.storage.CoreBlock.CoreBuild c)core=c;else throw new ApiException("CORE_NOT_FOUND","Specified tile is not a core",400,false);}else core=player.bestCore();if(core==null)throw new ApiException("CORE_NOT_FOUND","No core available for respawn",409,false);Call.playerSpawn(core.tile,player);return AgentJson.object("ok",true,"pos",AgentJson.object("x",core.tileX(),"y",core.tileY()));}

    private Map<String,Object> playerDamage(Map<String,Object>payload){Player player=Groups.player.getByID(requiredInt(payload.get("playerId"),"playerId"));if(player==null)throw new ApiException("PLAYER_NOT_FOUND","Unknown player id",404,false);Unit unit=player.unit();return AgentJson.object("hp",unit==null?0:unit.health,"maxHp",unit==null?0:unit.maxHealth,"lastDamage",null,"sourceType",null);}

    private Map<String,Object> blockResources(Map<String,Object>payload){mindustry.world.Tile tile=requireTile(requiredInt(payload.get("x"),"x"),requiredInt(payload.get("y"),"y"));Building b=tile.build;if(b==null)throw new ApiException("BUILDING_NOT_FOUND","No building at requested tile",404,false);String mode=String.valueOf(payload.getOrDefault("mode","both"));Map<String,Object>items=new LinkedHashMap<>(),liquids=new LinkedHashMap<>();if(!"liquids".equals(mode)&&b.items!=null)for(Item item:Vars.content.items()){int count=b.items.get(item);if(count>0)items.put(item.name,count);}if(!"items".equals(mode)&&b.liquids!=null)for(Liquid liquid:Vars.content.liquids()){float amount=b.liquids.get(liquid);if(amount>0)liquids.put(liquid.name,amount);}return AgentJson.object("items",items,"liquids",liquids,"capacity",AgentJson.object("items",b.block.itemCapacity,"liquids",b.block.liquidCapacity));}

    private Map<String,Object> coreResources(Map<String,Object>payload){int teamId=payload.get("teamId") instanceof Number n?n.intValue():(Vars.player==null?1:Vars.player.team().id);Team team=Team.get(teamId);if(team==null)throw new ApiException("TEAM_NOT_FOUND","Unknown team id",404,false);mindustry.game.Teams.TeamData data=Vars.state.teams.get(team);Map<String,Object>totals=sumCoreResources(data.cores);return AgentJson.object("teamId",teamId,"items",totals.get("items"),"liquids",totals.get("liquids"));}

    private Map<String,Object> allResources(Map<String,Object>payload){List<Map<String,Object>>cores=new ArrayList<>();for(int id=0;id<256;id++){Team team=Team.get(id);if(team==null)continue;mindustry.game.Teams.TeamData data=Vars.state.teams.get(team);if(data==null||!data.active())continue;for(mindustry.world.blocks.storage.CoreBlock.CoreBuild core:data.cores){Map<String,Object>totals=sumCoreResources(arc.struct.Seq.with(core));cores.add(AgentJson.object("teamId",id,"x",core.tileX(),"y",core.tileY(),"items",totals.get("items"),"liquids",totals.get("liquids")));}}return AgentJson.object("cores",cores);}

    private Map<String,Object> sumCoreResources(Iterable<mindustry.world.blocks.storage.CoreBlock.CoreBuild>cores){Map<String,Object>items=new LinkedHashMap<>(),liquids=new LinkedHashMap<>();for(var core:cores){if(core.items!=null)for(Item item:Vars.content.items()){int count=core.items.get(item);if(count>0)items.put(item.name,((Number)items.getOrDefault(item.name,0)).intValue()+count);}if(core.liquids!=null)for(Liquid liquid:Vars.content.liquids()){float amount=core.liquids.get(liquid);if(amount>0)liquids.put(liquid.name,((Number)liquids.getOrDefault(liquid.name,0f)).floatValue()+amount);}}return AgentJson.object("items",items,"liquids",liquids);}
    private static double numberOrZero(Object value){return value instanceof Number n?n.doubleValue():0d;}

    private Map<String,Object> sendChat(Map<String,Object> payload, boolean server) {
        String message = requiredText(payload.get("message"), "message");
        boolean serverContext = Vars.net != null && Vars.net.server();
        if (server) {
            if (!serverContext) throw new ApiException("SERVER_CONTEXT_REQUIRED", "chat.sendServer is only available inside a Mindustry server process", 409, false);
            Call.sendMessage(message);
            String id = recordChatMessage(null, message, false, true);
            return AgentJson.object("ok", true, "messageId", id);
        }

        boolean asAdmin = Boolean.TRUE.equals(payload.get("asAdmin"));
        if (asAdmin && (Vars.player == null || !Vars.player.admin())) {
            throw new ApiException("ADMIN_REQUIRED", "asAdmin requires an active admin player", 403, false);
        }
        if (payload.get("playerId") instanceof Number n) {
            if (!serverContext) throw new ApiException("SERVER_CONTEXT_REQUIRED", "Private player messages require server-side player access", 409, false);
            Player target = Groups.player.getByID(n.intValue());
            if (target == null) throw new ApiException("PLAYER_NOT_FOUND", "Target player not found", 404, false);
            target.sendMessage(message);
            String id = recordChatMessage(Vars.player, message, false, asAdmin);
            return AgentJson.object("ok", true, "messageId", id);
        }
        if (Boolean.TRUE.equals(payload.get("team"))) {
            if (!serverContext) throw new ApiException("SERVER_CONTEXT_REQUIRED", "Team messages require server-side player access", 409, false);
            if (Vars.player == null) throw new ApiException("PLAYER_CONTEXT_REQUIRED", "Team chat requires an active player", 409, false);
            int team = Vars.player.team().id;
            Groups.player.each(player -> { if (player.team().id == team) player.sendMessage(message); });
            String id = recordChatMessage(Vars.player, message, true, asAdmin);
            return AgentJson.object("ok", true, "messageId", id);
        }

        if (serverContext) {
            Call.sendMessage(message, "[accent]Agent API", null);
        } else if (Vars.net != null && Vars.net.client() && Vars.net.active() && Vars.player != null) {
            // Record before dispatch: the server echo is asynchronous and an immediate
            // snapshot after chat.send must already include this message.
            String id = recordOutgoingChatMessage(Vars.player, message);
            Call.sendChatMessage(message);
            return AgentJson.object("ok", true, "messageId", id);
        } else {
            throw new ApiException("CHAT_CONNECTION_REQUIRED", "Join a server before sending chat from the client", 409, false);
        }
        String id = recordChatMessage(Vars.player, message, false, asAdmin);
        return AgentJson.object("ok", true, "messageId", id);
    }

    // Mindustry has no vanilla typing-status RPC; this state is scoped to this local Agent API instance.
    private Map<String,Object> setChatTyping(Map<String,Object> payload) {
        boolean typing = Boolean.TRUE.equals(payload.get("typing"));
        long now = System.currentTimeMillis();
        if (typing) {
            int durationMs = boundedInt(payload.get("durationMs"), 5000, 250, 60000, "durationMs");
            chatTyping = true;
            chatTypingUntil = now + durationMs;
        } else {
            chatTyping = false;
            chatTypingUntil = 0L;
        }
        return chatTypingState(now);
    }

    private Map<String,Object> getChatTyping() {
        return chatTypingState(System.currentTimeMillis());
    }

    private Map<String,Object> chatTypingState(long now) {
        if (chatTyping && now >= chatTypingUntil) {
            chatTyping = false;
            chatTypingUntil = 0L;
        }
        long remaining = chatTyping ? Math.max(0L, chatTypingUntil - now) : 0L;
        return AgentJson.object("typing", chatTyping, "expiresAt", chatTyping ? chatTypingUntil : null, "remainingMs", remaining, "scope", "local");
    }

    private record PendingChatEcho(String id, int playerId, String message, long expiresAt) {}

    String recordOutgoingChatMessage(Player player, String message) {
        String id = UUID.randomUUID().toString();
        if (player != null) {
            long now = System.currentTimeMillis();
            synchronized (pendingChatEchoes) {
                pendingChatEchoes.removeIf(pending -> pending.expiresAt() <= now);
                pendingChatEchoes.add(new PendingChatEcho(id, player.id(), message, now + 10000L));
            }
        }
        recordChatMessage(id, player, message, false, player != null && player.admin());
        return id;
    }

    private void recordIncomingChatMessage(Player player, String message) {
        long now = System.currentTimeMillis();
        if (player != null) {
            synchronized (pendingChatEchoes) {
                pendingChatEchoes.removeIf(pending -> pending.expiresAt() <= now);
                for (int i = 0; i < pendingChatEchoes.size(); i++) {
                    PendingChatEcho pending = pendingChatEchoes.get(i);
                    if (pending.playerId() == player.id() && pending.message().equals(message)) {
                        pendingChatEchoes.remove(i);
                        return;
                    }
                }
            }
        }
        recordChatMessage(player, message, false);
    }

    private String recordChatMessage(Player player, String message, boolean team) {
        return recordChatMessage(UUID.randomUUID().toString(), player, message, team, player != null && player.admin());
    }

    private String recordChatMessage(Player player, String message, boolean team, boolean admin) {
        return recordChatMessage(UUID.randomUUID().toString(), player, message, team, admin);
    }

    private String recordChatMessage(String id, Player player, String message, boolean team, boolean admin) {
        synchronized (chatHistory) {
            long sequence = ++chatSequence;
            Map<String,Object> entry = AgentJson.object("id", id, "time", System.currentTimeMillis(), "sequence", sequence,
                "playerId", player == null ? null : player.id(),
                "playerName", player == null ? "Agent API" : player.name(),
                "team", team, "teamId", player == null ? null : player.team().id,
                "text", message, "isAdmin", admin);
            chatHistory.add(entry);
            synchronized(pendingChatFeed){ if(pendingChatFeed.isEmpty())chatFeedWindowStarted=System.currentTimeMillis(); pendingChatFeed.add(new LinkedHashMap<>(entry)); }
        }
        return id;
    }

    private Map<String,Object> chatMessages(Map<String,Object>payload){long since=payload.get("since") instanceof Number n?n.longValue():0L;int limit=boundedInt(payload.get("limit"),100,1,500,"limit");boolean teamOnly=Boolean.TRUE.equals(payload.get("team"));int team=Vars.player==null?-1:Vars.player.team().id;List<Map<String,Object>>result=new ArrayList<>();synchronized(chatHistory){for(Map<String,Object>entry:chatHistory){long time=((Number)entry.get("time")).longValue();if(time<since)continue;if(teamOnly&&(!Boolean.TRUE.equals(entry.get("team"))||!Integer.valueOf(team).equals(entry.get("teamId"))))continue;result.add(entry);}}if(result.size()>limit)return AgentJson.object("messages",List.copyOf(result.subList(result.size()-limit,result.size())));return AgentJson.object("messages",result);}

    private void flushChatFeed(){long now=System.currentTimeMillis();List<Map<String,Object>> batch; synchronized(pendingChatFeed){if(pendingChatFeed.isEmpty()||now-chatFeedWindowStarted<10000)return;batch=List.copyOf(pendingChatFeed);pendingChatFeed.clear();chatFeedWindowStarted=0;}Map<String,Object> event=AgentJson.object("type","chatBatch","count",batch.size(),"messages",batch,"time",now);eventFeed.publish("chat-window:"+(now/10000),AgentEventFeed.Priority.NORMAL,event,now);}
    private Map<String,Object> placeLine(Map<String,Object> payload){
        Map<String,Object>a=mapOrEmpty(payload.get("start")),b=mapOrEmpty(payload.get("end"));
        int x1=requiredInt(a.get("x"),"start.x"),y1=requiredInt(a.get("y"),"start.y"),x2=requiredInt(b.get("x"),"end.x"),y2=requiredInt(b.get("y"),"end.y");
        String type=requiredText(payload.get("type"),"type");List<int[]>points=linePoints(x1,y1,x2,y2);List<Map<String,Object>>blocks=new ArrayList<>();
        int fallback=boundedInt(payload.get("direction"),boundedInt(payload.get("rotation"),0,0,3,"rotation"),0,3,"direction");
        for(int i=0;i<points.size();i++){int[]v=points.get(i);int dir=i+1<points.size()?directionBetween(v,points.get(i+1)):i>0?directionBetween(points.get(i-1),v):fallback;blocks.add(AgentJson.object("x",v[0],"y",v[1],"type",type,"rotation",dir));}
        return placementPreviewOrApply(blocks,Boolean.TRUE.equals(payload.get("preview")),false);
    }

    private Map<String,Object> placeSquare(Map<String,Object> payload){
        Map<String,Object>a=mapOrEmpty(payload.get("start")),b=mapOrEmpty(payload.get("end"));int x1=requiredInt(a.get("x"),"start.x"),y1=requiredInt(a.get("y"),"start.y"),x2=requiredInt(b.get("x"),"end.x"),y2=requiredInt(b.get("y"),"end.y");
        requireTile(x1,y1);requireTile(x2,y2);if(x2<x1||y2<y1||(long)(x2-x1+1)*(y2-y1+1)>100000)throw new ApiException("INVALID_ARGUMENT","Invalid or oversized square bounds",400,false);
        boolean fill=Boolean.TRUE.equals(payload.get("fill")),border=!Boolean.FALSE.equals(payload.get("border"));if(!fill&&!border)throw new ApiException("INVALID_ARGUMENT","At least fill or border must be true",400,false);
        String type=requiredText(payload.get("type"),"type");int rotation=boundedInt(payload.get("rotation"),0,0,3,"rotation");List<Map<String,Object>>blocks=new ArrayList<>();
        for(int y=y1;y<=y2;y++)for(int x=x1;x<=x2;x++)if(fill||(x==x1||x==x2||y==y1||y==y2))blocks.add(AgentJson.object("x",x,"y",y,"type",type,"rotation",rotation));
        return placementPreviewOrApply(blocks,Boolean.TRUE.equals(payload.get("preview")),false);
    }

    private Map<String,Object> placeCircle(Map<String,Object> payload){
        Map<String,Object>c=mapOrEmpty(payload.get("center"));int cx=requiredInt(c.get("x"),"center.x"),cy=requiredInt(c.get("y"),"center.y");double radius=requiredFiniteNumber(payload.get("radius"),"radius");
        if(radius<0||radius>128)throw new ApiException("INVALID_ARGUMENT","radius must be between 0 and 128",400,false);requireTile(cx,cy);boolean fill=Boolean.TRUE.equals(payload.get("fill"));String type=requiredText(payload.get("type"),"type");List<Map<String,Object>>blocks=new ArrayList<>();double r2=radius*radius;
        for(int y=Math.max(0,(int)Math.floor(cy-radius));y<=Math.min(Vars.world.height()-1,(int)Math.ceil(cy+radius));y++)for(int x=Math.max(0,(int)Math.floor(cx-radius));x<=Math.min(Vars.world.width()-1,(int)Math.ceil(cx+radius));x++){double dx=x-cx,dy=y-cy,d=dx*dx+dy*dy;if(d<=r2&&(fill||radius<=0.5||d>Math.max(0,radius-1)*(Math.max(0,radius-1))))blocks.add(AgentJson.object("x",x,"y",y,"type",type,"rotation",0));}
        return placementPreviewOrApply(blocks,Boolean.TRUE.equals(payload.get("preview")),false);
    }

    private Map<String,Object> placementPreviewOrApply(List<Map<String,Object>>blocks,boolean preview,boolean previewAlwaysRequired){
        if(blocks.isEmpty())throw new ApiException("EMPTY_PLACEMENT","Placement path contains no tiles",400,false);
        boolean hasNonUnit=false;
        for(Map<String,Object>item:blocks){mindustry.world.Block block=resolveBlock(requiredText(item.get("type"),"type"));if(block.size>1)hasNonUnit=true;}
        if(!preview&&survivalMode())return buildQueueAdd(AgentJson.object("plans",blocks,"mode","append"));
        if(!preview&&(previewAlwaysRequired||hasNonUnit))throw new ApiException("PREVIEW_REQUIRED","Non-unit and automatic placement require preview:true before commit",409,false);
        if(preview)return createEditPreview("place",blocks);
        return applyEdit("place",blocks,false);
    }

    private Map<String,Object> placePowerConnect(Map<String,Object> payload){
        if(!Boolean.TRUE.equals(payload.get("preview")))throw new ApiException("PREVIEW_REQUIRED","Power links require preview:true before commit",409,false);
        Map<String,Object> point=mapOrEmpty(payload.get("nodeBlock"));int x=requiredInt(point.get("x"),"nodeBlock.x"),y=requiredInt(point.get("y"),"nodeBlock.y");
        mindustry.world.Tile nodeTile=requireTile(x,y);Building node=nodeTile.build;
        if(node==null||!(node.block instanceof PowerNode powerNode)||!(node instanceof PowerNode.PowerNodeBuild))throw new ApiException("POWER_NODE_REQUIRED","nodeBlock must be a placed power node",409,false);
        int actorTeam=Vars.player==null?1:Vars.player.team().id;if(node.team.id!=actorTeam)throw new ApiException("PRIVILEGED_PERMISSION_REQUIRED","Power links may only be changed on the active player's team",403,false);
        Object raw=payload.get("targets");if(!(raw instanceof List<?> targets)||targets.isEmpty())throw new ApiException("INVALID_ARGUMENT","targets must be a non-empty array",400,false);
        List<Map<String,Object>> planned=new ArrayList<>(),links=new ArrayList<>();Set<Integer> seen=new HashSet<>();int linkCount=node.power.links.size;
        for(Object value:targets){Map<String,Object> targetPoint=mapOrEmpty(value);int tx=requiredInt(targetPoint.get("x"),"targets.x"),ty=requiredInt(targetPoint.get("y"),"targets.y");mindustry.world.Tile targetTile=requireTile(tx,ty);Building target=targetTile.build;
            if(target==null)throw new ApiException("POWER_TARGET_REQUIRED","Every power target must contain a building",409,false);
            if(!seen.add(target.pos())||node.power.links.contains(target.pos()))continue;
            if(linkCount>=powerNode.maxNodes)throw new ApiException("POWER_NODE_LIMIT","Power node has no remaining link capacity",409,false);
            if(!powerNode.linkValid(node,target))throw new ApiException("POWER_LINK_INVALID","Target is outside link range or is not power-connectable on the same team",409,false);
            linkCount++;Map<String,Object> link=AgentJson.object("x",x,"y",y,"targetX",tx,"targetY",ty,"targetType",target.block.name);links.add(link);planned.add(AgentJson.object("x",x,"y",y,"type",node.block.name,"targetX",tx,"targetY",ty));
        }
        if(planned.isEmpty())throw new ApiException("NO_NEW_POWER_LINKS","All requested power links already exist",409,false);
        Map<String,Object> preview=createEditPreview("powerConnect",planned);
        return AgentJson.object("previewId",preview.get("previewId"),"placed",List.of(),"failed",List.of(),"links",links,"rangeChecks",links,"overlaps",preview.get("overlaps"),"warnings",preview.get("warnings"),"nonUnitBlocks",preview.get("nonUnitBlocks"));
    }

    private Map<String,Object> placeBridge(Map<String,Object> payload){
        if(!Boolean.TRUE.equals(payload.get("preview")))throw new ApiException("PREVIEW_REQUIRED","Bridge placement requires preview:true before commit",409,false);
        Map<String,Object> a=mapOrEmpty(payload.get("start")),b=mapOrEmpty(payload.get("end"));int x1=requiredInt(a.get("x"),"start.x"),y1=requiredInt(a.get("y"),"start.y"),x2=requiredInt(b.get("x"),"end.x"),y2=requiredInt(b.get("y"),"end.y");
        mindustry.world.Block rawBlock=resolveBlock(requiredText(payload.get("type"),"type"));if(!(rawBlock instanceof ItemBridge bridge))throw new ApiException("BRIDGE_TYPE_REQUIRED","type must be an ItemBridge or LiquidBridge block",400,false);
        int maxSpan=boundedInt(payload.get("maxSpan"),bridge.range,1,64,"maxSpan");if(maxSpan>bridge.range||!bridge.positionsValid(x1,y1,x2,y2,maxSpan))throw new ApiException("BRIDGE_SPAN_INVALID","Bridge endpoints must be aligned and within maxSpan and native range",409,false);
        mindustry.world.Tile first=requireTile(x1,y1),second=requireTile(x2,y2);if(first.build!=null||second.build!=null)throw new ApiException("TILE_OCCUPIED","Both bridge endpoints must be empty",409,false);
        List<Map<String,Object>> blocks=List.of(AgentJson.object("x",x1,"y",y1,"type",bridge.name,"rotation",0),AgentJson.object("x",x2,"y",y2,"type",bridge.name,"rotation",0));Map<String,Object> preview=createEditPreview("bridge",blocks);
        return AgentJson.object("previewId",preview.get("previewId"),"placed",List.of(),"failed",List.of(),"path",List.of(AgentJson.object("x",x1,"y",y1),AgentJson.object("x",x2,"y",y2)),"bridges",blocks,"links",List.of(AgentJson.object("from",AgentJson.object("x",x1,"y",y1),"to",AgentJson.object("x",x2,"y",y2))),"overlaps",preview.get("overlaps"),"nonUnitBlocks",preview.get("nonUnitBlocks"),"warnings",preview.get("warnings"));
    }

    private Map<String,Object> placeConnect(Map<String,Object> payload){
        String mode=requiredText(payload.get("mode"),"mode");Map<String,Object> a=mapOrEmpty(payload.get("a")),b=mapOrEmpty(payload.get("b"));
        if("power".equals(mode))return placePowerConnect(AgentJson.object("nodeBlock",a,"targets",List.of(b),"preview",payload.get("preview")));
        if("conveyor".equals(mode)||"liquid".equals(mode))return placeConveyorAuto(AgentJson.object("start",a,"end",b,"type","conveyor".equals(mode)?"conveyor":"conduit","allowIntersections",true,"preview",payload.get("preview")));
        throw new ApiException("OPERATION_NOT_IMPLEMENTED","Logic-network connect planning is not implemented",501,false);
    }

    private Map<String,Object> placeSetDirection(Map<String,Object>payload){
        if(!Boolean.TRUE.equals(payload.get("preview")))throw new ApiException("PREVIEW_REQUIRED","Direction changes require preview:true before commit",409,false);
        int direction=requiredInt(payload.get("direction"),"direction");List<?>raw=(List<?>)payload.get("blocks");List<Map<String,Object>>blocks=new ArrayList<>();for(Object value:raw){Map<String,Object>item=new LinkedHashMap<>(mapOrEmpty(value));item.put("rotation",direction);blocks.add(item);}return editRotation(AgentJson.object("blocks",blocks,"rotation",direction,"preview",true));}

    private static List<int[]>linePoints(int x1,int y1,int x2,int y2){List<int[]>points=new ArrayList<>();int dx=Math.abs(x2-x1),sx=x1<x2?1:-1,dy=-Math.abs(y2-y1),sy=y1<y2?1:-1,err=dx+dy,x=x1,y=y1;for(int i=0;i<100000;i++){points.add(new int[]{x,y});if(x==x2&&y==y2)break;int e2=2*err;if(e2>=dy){err+=dy;x+=sx;}if(e2<=dx){err+=dx;y+=sy;}}return points;}
    private static int directionBetween(int[]a,int[]b){int dx=b[0]-a[0],dy=b[1]-a[1];if(dx>0)return 0;if(dy>0)return 1;if(dx<0)return 2;return 3;}

    private Map<String,Object> placeConveyorAuto(Map<String,Object>payload){
        Map<String,Object>a=mapOrEmpty(payload.get("start")),b=mapOrEmpty(payload.get("end"));int sx=requiredInt(a.get("x"),"start.x"),sy=requiredInt(a.get("y"),"start.y"),tx=requiredInt(b.get("x"),"end.x"),ty=requiredInt(b.get("y"),"end.y");requireTile(sx,sy);requireTile(tx,ty);
        String type=requiredText(payload.get("type"),"type");resolveBlock(type);boolean allowIntersections=Boolean.TRUE.equals(payload.get("allowIntersections"));
        if(Boolean.TRUE.equals(payload.get("allowBridges")))throw new ApiException("BRIDGE_ROUTING_UNAVAILABLE","Automatic bridge routing is not implemented; set allowBridges:false",501,false);
        java.util.ArrayDeque<int[]>queue=new java.util.ArrayDeque<>();Map<String,String>parent=new HashMap<>();Set<String>seen=new HashSet<>();String startKey=sx+","+sy,endKey=tx+","+ty;queue.add(new int[]{sx,sy});seen.add(startKey);parent.put(startKey,null);int[][]dirs={{1,0},{0,1},{-1,0},{0,-1}};int visited=0;
        while(!queue.isEmpty()&&!seen.contains(endKey)&&visited++<100000){int[]cur=queue.removeFirst();for(int[]d:dirs){int nx=cur[0]+d[0],ny=cur[1]+d[1];if(nx<0||ny<0||nx>=Vars.world.width()||ny>=Vars.world.height())continue;String key=nx+","+ny;if(seen.contains(key))continue;mindustry.world.Tile tile=Vars.world.tile(nx,ny);if(tile.build!=null&&!(allowIntersections&&tile.block().name.equals(type)))continue;seen.add(key);parent.put(key,cur[0]+","+cur[1]);queue.addLast(new int[]{nx,ny});}}
        if(!seen.contains(endKey))throw new ApiException("PATH_NOT_FOUND","No clear conveyor route exists",409,false);
        List<int[]>path=new ArrayList<>();for(String key=endKey;key!=null;key=parent.get(key)){String[]parts=key.split(",");path.add(new int[]{Integer.parseInt(parts[0]),Integer.parseInt(parts[1])});}java.util.Collections.reverse(path);
        List<Map<String,Object>>blocks=new ArrayList<>(),pathInfo=new ArrayList<>(),intersections=new ArrayList<>();
        for(int i=0;i<path.size();i++){int[]v=path.get(i);int rotation=i+1<path.size()?directionBetween(v,path.get(i+1)):i>0?directionBetween(path.get(i-1),v):0;pathInfo.add(AgentJson.object("x",v[0],"y",v[1],"rotation",rotation,"type",type));mindustry.world.Tile tile=Vars.world.tile(v[0],v[1]);if(tile.build==null)blocks.add(AgentJson.object("x",v[0],"y",v[1],"type",type,"rotation",rotation));else intersections.add(AgentJson.object("x",v[0],"y",v[1],"type",tile.block().name));}
        if(blocks.isEmpty())throw new ApiException("EMPTY_PLACEMENT","Route contains no new conveyor tiles",409,false);
        Map<String,Object>preview=createEditPreview("place",blocks);List<String>warnings=allowIntersections?List.of("Existing conveyor intersections are reused; no bridge blocks were planned."):List.of();
        return AgentJson.object("previewId",preview.get("previewId"),"placed",List.of(),"failed",List.of(),"path",pathInfo,"bridges",List.of(),"intersections",intersections,"overlaps",preview.get("overlaps"),"nonUnitBlocks",preview.get("nonUnitBlocks"),"warnings",warnings);
    }

    private Map<String,Object> selectWorldBlocks(Map<String,Object> payload) {
        requireWorld();String mode=requiredText(payload.get("mode"),"mode");List<Map<String,Object>> selected=new ArrayList<>();
        if("type".equals(mode)){
            String type=requiredText(payload.get("type"),"type");for(int y=0;y<Vars.world.height();y++)for(int x=0;x<Vars.world.width();x++){mindustry.world.Tile tile=Vars.world.tile(x,y);if(tile!=null&&tile.build!=null&&tile.block().name.equals(type))selected.add(tileDescriptor(tile,x,y));}
        }else if("rect".equals(mode)||"line".equals(mode)){
            Map<String,Object> start=mapOrEmpty(payload.get("start")),end=mapOrEmpty(payload.get("end"));int x1=requiredInt(start.get("x"),"start.x"),y1=requiredInt(start.get("y"),"start.y"),x2=requiredInt(end.get("x"),"end.x"),y2=requiredInt(end.get("y"),"end.y");requireTile(x1,y1);requireTile(x2,y2);
            if("rect".equals(mode)){if(x2<x1||y2<y1||(long)(x2-x1+1)*(y2-y1+1)>100000)throw new ApiException("INVALID_SELECTION","Rectangle bounds are invalid or too large",400,false);for(int y=y1;y<=y2;y++)for(int x=x1;x<=x2;x++){mindustry.world.Tile tile=Vars.world.tile(x,y);if(tile.build!=null)selected.add(tileDescriptor(tile,x,y));}}
            else{int dx=Math.abs(x2-x1),sx=x1<x2?1:-1,dy=-Math.abs(y2-y1),sy=y1<y2?1:-1,err=dx+dy,x=x1,y=y1;for(int n=0;n<100000;n++){mindustry.world.Tile tile=Vars.world.tile(x,y);if(tile!=null&&tile.build!=null)selected.add(tileDescriptor(tile,x,y));if(x==x2&&y==y2)break;int e2=2*err;if(e2>=dy){err+=dy;x+=sx;}if(e2<=dx){err+=dx;y+=sy;}}}
        }else if("circle".equals(mode)||"radius".equals(mode)){
            Map<String,Object> center=mapOrEmpty(payload.get("center"));int cx=requiredInt(center.get("x"),"center.x"),cy=requiredInt(center.get("y"),"center.y");double radius=requiredFiniteNumber(payload.get("radius"),"radius");if(radius<0||radius>128)throw new ApiException("INVALID_ARGUMENT","radius must be between 0 and 128",400,false);requireTile(cx,cy);double r2=radius*radius;for(int y=Math.max(0,(int)(cy-radius));y<=Math.min(Vars.world.height()-1,(int)Math.ceil(cy+radius));y++)for(int x=Math.max(0,(int)(cx-radius));x<=Math.min(Vars.world.width()-1,(int)Math.ceil(cx+radius));x++){double dx=x-cx,dy=y-cy;mindustry.world.Tile tile=Vars.world.tile(x,y);if(dx*dx+dy*dy<=r2&&tile.build!=null)selected.add(tileDescriptor(tile,x,y));}
        }else throw new ApiException("INVALID_ARGUMENT","Unsupported selection mode",400,false);
        if(selected.size()>100000)throw new ApiException("SELECTION_TOO_LARGE","Selection exceeds 100000 blocks",413,false);
        String id=UUID.randomUUID().toString();SelectionState state=new SelectionState(selected);worldSelections.put(id,state);
        return AgentJson.object("selectionId",id,"count",selected.size(),"bounds",AgentJson.object("x1",state.minX,"y1",state.minY,"x2",state.maxX,"y2",state.maxY));
    }

    private Map<String,Object> selectionInfo(Map<String,Object> payload){SelectionState state=requireSelection(payload);int offset=boundedInt(payload.get("offset"),0,0,state.blocks.size(),"offset"),limit=boundedInt(payload.get("limit"),100,1,200,"limit");int end=Math.min(state.blocks.size(),offset+limit);return AgentJson.object("blocks",List.copyOf(state.blocks.subList(offset,end)),"total",state.blocks.size());}
    private Map<String,Object> selectionCopy(Map<String,Object> payload){SelectionState state=requireSelection(payload);return AgentJson.object("blocks",state.blocks,"origin",AgentJson.object("x",state.minX,"y",state.minY),"bounds",AgentJson.object("x1",state.minX,"y1",state.minY,"x2",state.maxX,"y2",state.maxY));}

    private Map<String,Object> selectionTransform(Map<String,Object> payload,boolean rotate){SelectionState state=requireSelection(payload);List<Map<String,Object>> result=new ArrayList<>();int turns=rotate?requiredInt(payload.get("quarterTurns"),"quarterTurns"):0;String axis=rotate?"":requiredText(payload.get("axis"),"axis");if(rotate&&(turns<1||turns>3))throw new ApiException("INVALID_ARGUMENT","quarterTurns must be 1..3",400,false);if(!rotate&&!Set.of("x","y").contains(axis))throw new ApiException("INVALID_ARGUMENT","axis must be x or y",400,false);
        for(Map<String,Object> source:state.blocks){Map<String,Object> item=new LinkedHashMap<>(source);int x=requiredInt(source.get("x"),"x"),y=requiredInt(source.get("y"),"y"),nx=x,ny=y;
            if(!rotate){if("x".equals(axis))nx=state.minX+state.maxX-x;else ny=state.minY+state.maxY-y;}
            else if(turns==1){nx=state.minX+(y-state.minY);ny=state.minY+(state.maxX-x);}else if(turns==2){nx=state.minX+state.maxX-x;ny=state.minY+state.maxY-y;}else{nx=state.minX+(state.maxY-y);ny=state.minY+(x-state.minX);}
            item.put("x",nx);item.put("y",ny);if(rotate)item.put("rotation",(requiredInt(source.get("rotation"),"rotation")+turns)%4);result.add(item);
        }return AgentJson.object("blocks",result);
    }

    private Map<String,Object> selectionSaveToSchematic(Map<String,Object> payload){SelectionState state=requireSelection(payload);if(state.blocks.isEmpty())throw new ApiException("EMPTY_SELECTION","Cannot export an empty selection",400,false);mindustry.game.Schematic schematic=schematicCodec().create(state.minX,state.minY,state.maxX,state.maxY);schematic.tags.put("name",requiredText(payload.get("name"),"name"));Map<String,Object> tags=mapOrEmpty(payload.get("tags"));for(Map.Entry<String,Object> entry:tags.entrySet())if(entry.getValue() instanceof String value)schematic.tags.put(entry.getKey(),value);String base64=schematicCodec().writeBase64(schematic);return AgentJson.object("schematicId",SchematicBase64Support.sha256(base64).substring(0,16),"base64",base64);}

    private Map<String,Object> selectionClear(Map<String,Object> payload){String id=requiredText(payload.get("selectionId"),"selectionId");return AgentJson.object("ok",worldSelections.remove(id)!=null);}
    private Map<String,Object> selectionDelete(Map<String,Object> payload){SelectionState state=requireSelection(payload);List<Map<String,Object>> blocks=new ArrayList<>();for(Map<String,Object> item:state.blocks)blocks.add(AgentJson.object("x",item.get("x"),"y",item.get("y")));return createEditPreview("destroy",blocks);}
    private SelectionState requireSelection(Map<String,Object> payload){String id=requiredText(payload.get("selectionId"),"selectionId");SelectionState state=worldSelections.get(id);if(state==null)throw new ApiException("SELECTION_NOT_FOUND","Selection id is unknown",404,false);return state;}
    private static final class SelectionState{final List<Map<String,Object>> blocks;final int minX,minY,maxX,maxY;SelectionState(List<Map<String,Object>> blocks){this.blocks=List.copyOf(blocks);int x1=Integer.MAX_VALUE,y1=Integer.MAX_VALUE,x2=Integer.MIN_VALUE,y2=Integer.MIN_VALUE;for(Map<String,Object>b:blocks){int x=((Number)b.get("x")).intValue(),y=((Number)b.get("y")).intValue();x1=Math.min(x1,x);y1=Math.min(y1,y);x2=Math.max(x2,x);y2=Math.max(y2,y);}minX=blocks.isEmpty()?0:x1;minY=blocks.isEmpty()?0:y1;maxX=blocks.isEmpty()?0:x2;maxY=blocks.isEmpty()?0:y2;}}

    private Map<String,Object> editBlocks(String action,Map<String,Object> payload) {
        Object raw=payload.get("blocks"); if(!(raw instanceof List<?> list) || list.isEmpty())throw new ApiException("INVALID_ARGUMENT","blocks must be a non-empty array",400,false);
        List<Map<String,Object>> blocks=new ArrayList<>(); for(Object item:list){if(!(item instanceof Map<?,?>))throw new ApiException("INVALID_ARGUMENT","each block entry must be an object",400,false);blocks.add(mapOrEmpty(item));}
        boolean preview=Boolean.TRUE.equals(payload.get("preview")); boolean needsPreview=blocks.size()>1 || "batch".equals(payload.get("mode"));
        for(Map<String,Object> item:blocks){int x=requiredInt(item.get("x"),"blocks.x"),y=requiredInt(item.get("y"),"blocks.y");mindustry.world.Tile tile=requireTile(x,y);
            if("place".equals(action)){mindustry.world.Block block=resolveBlock(requiredText(item.get("type"),"blocks.type"));if(block.size>1)needsPreview=true;}
            if(("destroy".equals(action)||"modify".equals(action)) && tile.build!=null && tile.build.block.size>1)needsPreview=true;
        }
        if(needsPreview && !preview)throw new ApiException("PREVIEW_REQUIRED","Multi-block and non-unit edits require preview:true before commit",409,false);
        if(preview)return createEditPreview(action,blocks);
        return applyEdit(action,blocks,false);
    }

    private Map<String,Object> createEditPreview(String action,List<Map<String,Object>> blocks) {
        purgeEditPreviews();String id=UUID.randomUUID().toString();List<Map<String,Object>> willPlace=new ArrayList<>(),willDestroy=new ArrayList<>(),willModify=new ArrayList<>(),overlaps=new ArrayList<>(),nonUnit=new ArrayList<>();List<String>warnings=new ArrayList<>();
        for(Map<String,Object> item:blocks){int x=requiredInt(item.get("x"),"x"),y=requiredInt(item.get("y"),"y");mindustry.world.Tile tile=requireTile(x,y);Map<String,Object> info=AgentJson.object("x",x,"y",y,"type",tile.block().name);
            if("place".equals(action)||"bridge".equals(action)){mindustry.world.Block block=resolveBlock(requiredText(item.get("type"),"type"));Map<String,Object> planned=AgentJson.object("x",x,"y",y,"type",block.name,"rotation",item.getOrDefault("rotation",0));willPlace.add(planned);if(tile.build!=null)overlaps.add(AgentJson.object("x",x,"y",y,"conflictWith",tile.build.block.name));if(block.size>1)nonUnit.add(AgentJson.object("x",x,"y",y,"type",block.name,"size",block.size));}
            else if("destroy".equals(action)){willDestroy.add(info);if(tile.build!=null&&tile.build.block.size>1)nonUnit.add(AgentJson.object("x",x,"y",y,"type",tile.build.block.name,"size",tile.build.block.size));}
            else {willModify.add(info);if(tile.build!=null&&tile.build.block.size>1)nonUnit.add(AgentJson.object("x",x,"y",y,"type",tile.build.block.name,"size",tile.build.block.size));if(item.get("type") instanceof String targetName){mindustry.world.Block target=resolveBlock(targetName);if(target.size>1)nonUnit.add(AgentJson.object("x",x,"y",y,"type",target.name,"size",target.size));}}
        }
        if(!nonUnit.isEmpty())warnings.add("Non-unit blocks are excluded unless acceptNonUnitBlocks:true is supplied at commit.");
        editPreviews.put(id,new EditPreview(action,List.copyOf(blocks),System.currentTimeMillis()+60_000L));
        return AgentJson.object("previewId",id,"willPlace",willPlace,"willDestroy",willDestroy,"willModify",willModify,"overlaps",overlaps,"warnings",warnings,"nonUnitBlocks",nonUnit,"placed",List.of(),"failed",List.of());
    }

    private Map<String,Object> commitEdit(Map<String,Object> payload) {
        if(!Boolean.TRUE.equals(payload.get("confirm")))throw new ApiException("CONFIRMATION_REQUIRED","confirm:true is required",400,false);
        String id=requiredText(payload.get("previewId"),"previewId");EditPreview preview=editPreviews.remove(id);
        if(preview==null||preview.expiresAt<System.currentTimeMillis())throw new ApiException("PREVIEW_EXPIRED","Preview is unknown or expired",410,false);
        if("powerConnect".equals(preview.action))return applyPowerConnect(preview.blocks);
        if("bridge".equals(preview.action))return applyBridge(preview.blocks,Boolean.TRUE.equals(payload.get("acceptNonUnitBlocks")));
        return applyEdit(preview.action,preview.blocks,Boolean.TRUE.equals(payload.get("acceptNonUnitBlocks")));
    }

    private Map<String,Object> applyBridge(List<Map<String,Object>> blocks,boolean acceptNonUnitBlocks){
        if(blocks.size()!=2)throw new ApiException("BRIDGE_PLAN_INVALID","Bridge plan must contain exactly two endpoints",409,false);
        Map<String,Object> a=blocks.get(0),b=blocks.get(1);int x1=((Number)a.get("x")).intValue(),y1=((Number)a.get("y")).intValue(),x2=((Number)b.get("x")).intValue(),y2=((Number)b.get("y")).intValue();
        mindustry.world.Block raw=resolveBlock(requiredText(a.get("type"),"type"));if(!(raw instanceof ItemBridge bridge)||!bridge.positionsValid(x1,y1,x2,y2))throw new ApiException("BRIDGE_SPAN_INVALID","Bridge endpoints are no longer valid",409,false);
        mindustry.world.Tile first=requireTile(x1,y1),second=requireTile(x2,y2);if(first.build!=null||second.build!=null)throw new ApiException("TILE_OCCUPIED","Bridge endpoint became occupied; no blocks were placed",409,false);
        Map<String,Object> firstPlan=new LinkedHashMap<>(a),secondPlan=new LinkedHashMap<>(b);firstPlan.put("config",Integer.valueOf(second.pos()));secondPlan.put("config",Integer.valueOf(first.pos()));
        Map<String,Object> result=applyEdit("place",List.of(firstPlan,secondPlan),acceptNonUnitBlocks);
        return AgentJson.object("previewId",null,"placed",result.get("placed"),"failed",result.get("failed"),"bridges",blocks,"links",List.of(AgentJson.object("from",AgentJson.object("x",x1,"y",y1),"to",AgentJson.object("x",x2,"y",y2))));
    }

    private Map<String,Object> applyPowerConnect(List<Map<String,Object>> blocks){
        List<Map<String,Object>> links=new ArrayList<>();List<Map<String,Object>> failed=new ArrayList<>();Map<Integer,Integer> pendingLinks=new HashMap<>();
        for(Map<String,Object> item:blocks){int x=requiredInt(item.get("x"),"x"),y=requiredInt(item.get("y"),"y"),tx=requiredInt(item.get("targetX"),"targetX"),ty=requiredInt(item.get("targetY"),"targetY");
            mindustry.world.Tile nodeTile=requireTile(x,y),targetTile=requireTile(tx,ty);Building node=nodeTile.build,target=targetTile.build;
            if(node==null||!(node.block instanceof PowerNode powerNode)||!(node instanceof PowerNode.PowerNodeBuild)||target==null||!powerNode.linkValid(node,target)||node.team.id!=(Vars.player==null?1:Vars.player.team().id))throw new ApiException("POWER_LINK_INVALID","Power link is no longer valid; no links were applied",409,false);
            if(!node.power.links.contains(target.pos())){int pending=pendingLinks.getOrDefault(node.pos(),0);if(node.power.links.size+pending>=powerNode.maxNodes)throw new ApiException("POWER_NODE_LIMIT","Power node has no remaining link capacity; no links were applied",409,false);pendingLinks.put(node.pos(),pending+1);}
        }
        for(Map<String,Object> item:blocks){int x=((Number)item.get("x")).intValue(),y=((Number)item.get("y")).intValue(),tx=((Number)item.get("targetX")).intValue(),ty=((Number)item.get("targetY")).intValue();Building node=Vars.world.tile(x,y).build,target=Vars.world.tile(tx,ty).build;
            if(!node.power.links.contains(target.pos()))Call.tileConfig(requireLocalPlayer(),node,Integer.valueOf(target.pos()));links.add(AgentJson.object("x",x,"y",y,"targetX",tx,"targetY",ty,"linked",true));
        }
        return AgentJson.object("previewId",null,"placed",List.of(),"failed",failed,"links",links,"rangeChecks",links);
    }

    private Map<String,Object> cancelEdit(Map<String,Object> payload) {
        String id=requiredText(payload.get("previewId"),"previewId");boolean removed=editPreviews.remove(id)!=null;return AgentJson.object("ok",removed);
    }

    private Map<String,Object> editRotation(Map<String,Object> payload) {
        int rotation=requiredInt(payload.get("rotation"),"rotation");if(rotation<0||rotation>3)throw new ApiException("INVALID_ARGUMENT","rotation must be 0..3",400,false);
        Object raw=payload.get("blocks");if(!(raw instanceof List<?> list)||list.isEmpty())throw new ApiException("INVALID_ARGUMENT","blocks must be a non-empty array",400,false);
        List<Map<String,Object>> blocks=new ArrayList<>();for(Object value:list){Map<String,Object> item=new LinkedHashMap<>(mapOrEmpty(value));item.put("rotation",rotation);blocks.add(item);}
        boolean preview=Boolean.TRUE.equals(payload.get("preview"));if(blocks.size()>1&&!preview)throw new ApiException("PREVIEW_REQUIRED","Multi-block rotation requires preview:true",409,false);
        if(preview)return createEditPreview("modify",blocks);return applyEdit("modify",blocks,false);
    }

    private Map<String,Object> setConfig(Map<String,Object> payload) {
        mindustry.world.Tile tile=requireTile(requiredInt(payload.get("x"),"x"),requiredInt(payload.get("y"),"y"));Building building=tile.build;
        if(building==null)throw new ApiException("BUILDING_NOT_FOUND","No configurable building at the requested tile",404,false);
        Object value=resolveConfig(building.block,payload.get("config"));Object previous=objectDescriptor(building.config());
        requireLocalPlayer();Call.tileConfig(Vars.player,building,value);
        return AgentJson.object("ok",true,"previous",previous,"previousConfig",previous,"possibleValues",List.of(),"syncState","pending");
    }

    private Player requireLocalPlayer(){
        Player player=Vars.player;
        if(player==null||player.dead()||player.unit()==null)throw new ApiException("PLAYER_UNAVAILABLE","A live local player unit is required for server-authoritative build requests",409,false);
        return player;
    }

    private boolean survivalMode(){return Vars.state!=null&&Vars.state.rules!=null&&!Vars.state.rules.infiniteResources;}

    private void submitBuildPlan(BuildPlan plan){
        Player player=requireLocalPlayer();
        if(!player.isBuilder()||player.unit()==null)throw new ApiException("PLAYER_NOT_BUILDER","The local player must control a builder unit to submit world build plans",403,false);
        player.unit().plans().add(plan);
    }

    private Map<String,Object> buildQueueAdd(Map<String,Object> payload){
        Player player=requireLocalPlayer();if(!player.isBuilder())throw new ApiException("PLAYER_NOT_BUILDER","A builder unit is required",403,false);
        Object raw=payload.get("plans");if(!(raw instanceof List<?> list)||list.isEmpty())throw new ApiException("INVALID_ARGUMENT","plans must be a non-empty array",400,false);
        String mode=optionalText(payload.get("mode"));if(mode.isBlank())mode="append";if(!Set.of("append","replace","preview").contains(mode))throw new ApiException("INVALID_ARGUMENT","mode must be append, replace or preview",400,false);
        List<Map<String,Object>> accepted=new ArrayList<>(),rejected=new ArrayList<>();List<BuildPlan> parsed=new ArrayList<>();
        for(Object value:list){Map<String,Object> item=mapOrEmpty(value);int x=requiredInt(item.get("x"),"plans.x"),y=requiredInt(item.get("y"),"plans.y");try{requireTile(x,y);mindustry.world.Block block=resolveBlock(requiredText(item.get("type"),"plans.type"));Object config=item.containsKey("config")?resolveConfig(block,item.get("config")):null;parsed.add(new BuildPlan(x,y,boundedInt(item.get("rotation"),0,0,3,"rotation"),block,config));accepted.add(AgentJson.object("x",x,"y",y,"type",block.name));}catch(ApiException failure){rejected.add(AgentJson.object("x",x,"y",y,"reason",failure.code));}}
        if("preview".equals(mode))return AgentJson.object("accepted",List.of(),"rejected",rejected,"preview",accepted);
        if(!rejected.isEmpty()&&parsed.isEmpty())return AgentJson.object("accepted",List.of(),"rejected",rejected);
        if("replace".equals(mode))player.unit().plans().clear();for(BuildPlan plan:parsed)player.unit().plans().add(plan);
        return AgentJson.object("accepted",accepted,"rejected",rejected,"total",player.unit().plans().size,"syncState","clientSnapshot");
    }
    private Map<String,Object> buildQueueList(Map<String,Object> payload){Unit unit=requireLocalBuilderUnit();List<Map<String,Object>> plans=new ArrayList<>();for(int i=0;i<unit.plans().size;i++){BuildPlan p=unit.plans().get(i);if(p!=null){Map<String,Object>d=buildPlanDescriptor(p,i);d.put("valid",p.breaking||p.block!=null);plans.add(d);}}return AgentJson.object("plans",plans,"total",plans.size());}
    private Map<String,Object> buildQueueRemove(Map<String,Object> payload){Unit unit=requireLocalBuilderUnit();Object raw=payload.get("indices");if(!(raw instanceof List<?> list))throw new ApiException("INVALID_ARGUMENT","indices must be an array",400,false);Set<Integer> remove=new HashSet<>();for(Object v:list){if(!(v instanceof Number n))throw new ApiException("INVALID_ARGUMENT","indices must contain integers",400,false);int i=n.intValue();if(i<0||i>=unit.plans().size)throw new ApiException("BUILD_PLAN_INDEX_NOT_FOUND","Build plan index is out of range",404,false);remove.add(i);}List<BuildPlan> kept=new ArrayList<>();List<Integer> removed=new ArrayList<>();for(int i=0;i<unit.plans().size;i++){if(remove.contains(i))removed.add(i);else kept.add(unit.plans().get(i));}unit.plans().clear();for(BuildPlan p:kept)unit.plans().addLast(p);return AgentJson.object("removed",removed,"total",kept.size());}
    private Map<String,Object> buildQueueClear(){Map<String,Object> r=clearBuildPlan();return AgentJson.object("ok",true,"removedCount",r.get("cleared"));}
    private Map<String,Object> buildQueueStatus(){Unit u=requireLocalBuilderUnit();BuildPlan p=u.plans().isEmpty()?null:u.plans().first();return AgentJson.object("activePlan",p==null?null:buildPlanDescriptor(p,0),"progress",null,"updateBuilding",u.updateBuilding(),"buildingSpeed",null);}
    private Map<String,Object> buildQueuePreview(Map<String,Object> payload){Map<String,Object> result=buildQueueAdd(AgentJson.object("plans",payload.get("plans"),"mode","preview"));return AgentJson.object("valid",result.get("preview"),"invalid",result.get("rejected"),"conflicts",List.of(),"nonUnitBlocks",List.of());}

    private void purgeEditPreviews(){long now=System.currentTimeMillis();editPreviews.entrySet().removeIf(e->e.getValue().expiresAt<now);}
    private static final class EditPreview{final String action;final List<Map<String,Object>> blocks;final long expiresAt;EditPreview(String action,List<Map<String,Object>> blocks,long expiresAt){this.action=action;this.blocks=blocks;this.expiresAt=expiresAt;}}

    private Map<String,Object> applyEdit(String action,List<Map<String,Object>> blocks,boolean acceptNonUnit) {
        List<Map<String,Object>> placed=new ArrayList<>(),destroyed=new ArrayList<>(),modified=new ArrayList<>(),failed=new ArrayList<>();
        Player player=requireLocalPlayer();
        for(Map<String,Object> item:blocks){int x=requiredInt(item.get("x"),"x"),y=requiredInt(item.get("y"),"y");mindustry.world.Tile tile=requireTile(x,y);
            if(isNonUnit(action,item,tile)&&!acceptNonUnit){failed.add(AgentJson.object("x",x,"y",y,"reason","NON_UNIT_BLOCK_CONFIRMATION_REQUIRED"));continue;}
            try{
                if("place".equals(action)){
                    mindustry.world.Block block=resolveBlock(requiredText(item.get("type"),"type"));if(tile.build!=null)throw new ApiException("TILE_OCCUPIED","A building already occupies this tile",409,false);
                    int teamId=item.get("team") instanceof Number n?n.intValue():player.team().id;if(teamId!=player.team().id)throw new ApiException("PRIVILEGED_PERMISSION_REQUIRED","Team override requires privileged permission",403,false);
                    Object config=item.containsKey("config")?resolveConfig(block,item.get("config")):null;
                    BuildPlan plan=new BuildPlan(x,y,boundedInt(item.get("rotation"),0,0,3,"rotation"),block,config);submitBuildPlan(plan);
                    placed.add(AgentJson.object("x",x,"y",y,"type",block.name,"rotation",plan.rotation,"submitted",true));
                }else if("destroy".equals(action)){
                    if(tile.build==null)throw new ApiException("BUILDING_NOT_FOUND","No building at requested tile",404,false);
                    BuildPlan plan=new BuildPlan(x,y);plan.breaking=true;submitBuildPlan(plan);
                    destroyed.add(AgentJson.object("x",x,"y",y,"destroyed",true,"submitted",true));
                }else if("config".equals(action)){
                    if(tile.build==null)throw new ApiException("BUILDING_NOT_FOUND","No building at requested tile",404,false);
                    Object config=resolveConfig(tile.build.block,item.get("config"));Call.tileConfig(player,tile.build,config);
                    modified.add(AgentJson.object("x",x,"y",y,"configured",true,"submitted",true));
                }else{
                    if(tile.build==null)throw new ApiException("BUILDING_NOT_FOUND","No building at requested tile",404,false);
                    if(item.containsKey("team")&&requiredInt(item.get("team"),"team")!=tile.build.team.id)throw new ApiException("PRIVILEGED_PERMISSION_REQUIRED","Team override requires privileged permission",403,false);
                    if(item.containsKey("type")){
                        mindustry.world.Block block=resolveBlock(requiredText(item.get("type"),"type"));
                        Object config=item.containsKey("config")?resolveConfig(block,item.get("config")):null;
                        int rotation=boundedInt(item.get("rotation"),tile.build.rotation,0,3,"rotation");
                        submitBuildPlan(new BuildPlan(x,y,rotation,block,config));
                    }else{
                        if(item.containsKey("rotation")){
                            int target=boundedInt(item.get("rotation"),tile.build.rotation,0,3,"rotation");
                            int clockwise=Math.floorMod(target-tile.build.rotation,4);
                            int counterClockwise=Math.floorMod(tile.build.rotation-target,4);
                            boolean direction=clockwise<=counterClockwise;
                            int turns=Math.min(clockwise,counterClockwise);
                            for(int turn=0;turn<turns;turn++)Call.rotateBlock(player,tile.build,direction);
                        }
                        if(item.containsKey("config"))Call.tileConfig(player,tile.build,resolveConfig(tile.build.block,item.get("config")));
                    }
                    modified.add(AgentJson.object("x",x,"y",y,"submitted",true));
                }
            }catch(ApiException failure){failed.add(AgentJson.object("x",x,"y",y,"reason",failure.code));}
        }
        return AgentJson.object("previewId",null,"placed",placed,"destroyed",destroyed,"modified",modified,"failed",failed,"syncState","pending");
    }

    void recordBlockChange(int x,int y,String change,String oldType,String newType){ recordBlockChange(x,y,change,oldType,newType,null,null); }
    void recordBlockChange(int x,int y,String change,String oldType,String newType,Unit unit,Team team){
        Player[] actorMatch = new Player[1];
        if(unit != null) Groups.player.each(player -> { if(player.unit() == unit) actorMatch[0] = player; });
        Player actor = actorMatch[0];
        String byType = actor != null ? "player" : unit != null ? "unit" : "unknown";
        Integer byPlayerId = actor == null ? null : actor.id();
        boolean local = actor != null && Vars.player != null && actor.id() == Vars.player.id();
        int teamId = team == null ? -1 : team.id;
        Map<String,Object> entry=AgentJson.object("time",System.currentTimeMillis(),"sequence",0,"x",x,"y",y,"change",change,"type",oldType,"newType",newType,"byPlayerId",byPlayerId,"byType",byType,"isLocalPlayer",local,"teamId",teamId);
        String position=x+":"+y; Map<String,Object> priorOwner;
        synchronized(recentBlockOwners){priorOwner=recentBlockOwners.get(position);if("placed".equals(change)){recentBlockOwners.put(position,AgentJson.object("teamId",teamId,"byPlayerId",byPlayerId,"byType",byType));while(recentBlockOwners.size()>50)recentBlockOwners.remove(recentBlockOwners.keySet().iterator().next());}else if("destroyed".equals(change))recentBlockOwners.remove(position);}
        boolean ourBlock=priorOwner!=null&&Vars.player!=null&&Integer.valueOf(Vars.player.team().id).equals(priorOwner.get("teamId"));
        entry.put("isOurBlock",ourBlock);
        synchronized(blockChangeHistory){long sequence=++blockChangeSequence;entry.put("sequence",sequence);blockChangeHistory.add(entry);if(blockChangeHistory.size()>500)blockChangeHistory.remove(0);}
        if("destroyed".equals(change)&&ourBlock){Map<String,Object> e=AgentJson.object("type","ourBlockDestroyed","reason",criticalReason(byType,teamId),"x",x,"y",y,"block",oldType,"ownerTeamId",priorOwner.get("teamId"),"byPlayerId",byPlayerId,"byType",byType,"teamId",teamId,"time",System.currentTimeMillis());publishAttention("our-block:"+position,e);}
        String key="block:"+x+":"+y+":"+change;
        eventFeed.publish(key, "destroyed".equals(change) ? AgentEventFeed.Priority.HIGH : AgentEventFeed.Priority.NORMAL, entry, System.currentTimeMillis());
        if("destroyed".equals(change) && isCriticalBlock(oldType)){Map<String,Object> attention=AgentJson.object("type","blockDestroyed","reason",criticalReason(byType,teamId),"x",x,"y",y,"block",oldType,"byPlayerId",byPlayerId,"byType",byType,"isLocalPlayer",local,"teamId",teamId,"time",System.currentTimeMillis());synchronized(attentionHistory){attentionHistory.add(attention);if(attentionHistory.size()>256)attentionHistory.remove(0);}eventFeed.publish("critical:"+x+":"+y,AgentEventFeed.Priority.HIGH,attention,System.currentTimeMillis());}
    }
    private boolean isCriticalBlock(String type){return type!=null&&(type.contains("core")||type.contains("reactor")||type.contains("turret")||type.contains("foreshadow")||type.contains("spectre"));}
    private String criticalReason(String byType,int teamId){return  ("unit".equals(byType)||"player".equals(byType))&&Vars.player!=null&&teamId>=0&&teamId!=Vars.player.team().id?"enemyHit":"unknown";}
    private List<Map<String,Object>> mapList(Object value){if(!(value instanceof List<?> list))throw new IllegalArgumentException("Expected array");List<Map<String,Object>> out=new ArrayList<>();for(Object item:list)out.add(mapOrEmpty(item));return out;}
    private void scanCriticalThreats(){
        if(Vars.world==null||Vars.state==null||Vars.state.rules==null||Vars.player==null)return;
        double tick=Vars.state.tick; if(tick-lastThreatScanTick<30)return;lastThreatScanTick=tick;
        Set<String> observed=new HashSet<>();
        for(Building core:Groups.build){if(core==null||!core.block.name.contains("core")||core.team!=Vars.player.team())continue;
            Float old=coreHealth.put(core.id,core.health);if(old!=null&&core.health<old){String key="coreDamage:"+core.id;Map<String,Object> e=AgentJson.object("type","coreDamage","block",core.block.name,"x",core.tileX(),"y",core.tileY(),"health",core.health,"previousHealth",old,"time",System.currentTimeMillis());publishAttention(key,e);observed.add(key);}
            float radius=30f*Vars.tilesize;for(Unit enemy:Groups.unit){if(enemy.team==core.team||enemy.dead()||enemy.dst2(core)>radius*radius)continue;String key="enemyNearCore:"+core.id+":"+enemy.id;Map<String,Object> e=AgentJson.object("type","enemyNearCore","unitType",enemy.type==null?"unknown":enemy.type.name,"teamId",enemy.team.id,"x",enemy.tileX(),"y",enemy.tileY(),"time",System.currentTimeMillis());publishAttention(key,e);observed.add(key);}
            int minX=Math.max(0,core.tileX()-30),maxX=Math.min(Vars.world.width()-1,core.tileX()+30),minY=Math.max(0,core.tileY()-30),maxY=Math.min(Vars.world.height()-1,core.tileY()+30);
            for(int y=minY;y<=maxY;y++)for(int x=minX;x<=maxX;x++){mindustry.world.Tile tile=Vars.world.tile(x,y);if(tile!=null&&tile.overlay()!=null&&tile.overlay().name.equals("fire")){String key="fire:"+x+":"+y;Map<String,Object> e=AgentJson.object("type","fire","x",x,"y",y,"time",System.currentTimeMillis());publishAttention(key,e);observed.add(key);}}
        }
        for(String previous:activeThreatKeys)if(!observed.contains(previous))eventFeed.clear(previous);
        activeThreatKeys.clear();activeThreatKeys.addAll(observed);
    }
    private void publishAttention(String key,Map<String,Object> event){synchronized(attentionHistory){attentionHistory.add(event);if(attentionHistory.size()>256)attentionHistory.remove(0);}eventFeed.publish(key,AgentEventFeed.Priority.HIGH,event,System.currentTimeMillis());}
    private Map<String,Object> eventFeedPoll(Map<String,Object> payload){int max=boundedInt(payload.get("limit"),64,1,256,"limit");List<Map<String,Object>> out=new ArrayList<>();for(AgentEventFeed.Entry e:eventFeed.drain(max))out.add(AgentJson.object("priority",e.priority().name().toLowerCase(Locale.ROOT),"sequence",e.sequence(),"time",e.time(),"key",e.key(),"event",e.payload()));return AgentJson.object("events",out,"remaining",eventFeed.size());}
    private Map<String,Object> restoreNamedPlan(Map<String,Object> payload){Map<String,Object> plan=namedPlans.get(requiredText(payload.get("name"),"name"));if(Boolean.TRUE.equals(plan.get("paused")))throw new ApiException("PLAN_PAUSED","Resume the named plan before restore",409,false);List<Map<String,Object>> blocks=castMapList(plan.get("blocks"));Map<String,Object> result=survivalMode()?buildQueueAdd(AgentJson.object("plans",blocks,"mode",optionalText(payload.get("mode")).isBlank()?"append":payload.get("mode"))):applyEdit("place",blocks,true);return AgentJson.object("name",plan.get("name"),"restoredVia",survivalMode()?"build.queue.add":"world.edit.place","result",result);}
    private record PendingBlockChange(String oldType,Unit unit,Team team) {}

    private boolean isNonUnit(String action,Map<String,Object> item,mindustry.world.Tile tile){
        if("place".equals(action))return resolveBlock(requiredText(item.get("type"),"type")).size>1;
        if("modify".equals(action)&&item.get("type") instanceof String name&&resolveBlock(name).size>1)return true;
        return tile.build!=null&&tile.build.block.size>1;
    }

    private mindustry.world.Block resolveBlock(String name){
        mindustry.world.Block block=Vars.content.getByName(mindustry.ctype.ContentType.block,name);
        if(block==null)throw new ApiException("BLOCK_TYPE_NOT_FOUND","Unknown block content: "+name,404,false);return block;
    }

    private Object resolveConfig(mindustry.world.Block block,Object raw){
        String name=raw instanceof String text?text:null;Map<String,Object> descriptor=raw instanceof Map<?,?>?mapOrEmpty(raw):Map.of();
        if(name==null&&descriptor.get("name") instanceof String text)name=text;
        if(name==null&&descriptor.get("value") instanceof String text)name=text;
        if(block instanceof mindustry.world.blocks.units.UnitFactory factory && name!=null){
            for(mindustry.world.blocks.units.UnitFactory.UnitPlan plan:factory.plans){
                if(plan.unit!=null&&plan.unit.name.equals(name))return plan.unit;
            }
        }
        if(block.configurations!=null)for(Object key:block.configurations.keys())if(key instanceof Class<?> type){
            if(type==String.class&&raw instanceof String)return raw;
            if(type.getName().equals("mindustry.type.Item")&&name!=null){Object item=Vars.content.getByName(mindustry.ctype.ContentType.item,name);if(item!=null)return item;}
            if(type.isEnum()&&name!=null)try{@SuppressWarnings({"rawtypes","unchecked"}) Object value=Enum.valueOf((Class)type,name);return value;}catch(IllegalArgumentException ignored){}
            if(type==Integer.class&&raw instanceof Number n)return n.intValue();
            if(type==Float.class&&raw instanceof Number n)return n.floatValue();
            if(type==Boolean.class&&raw instanceof Boolean)return raw;
        }
        throw new ApiException("INVALID_CONFIG","Configuration value is not accepted by block "+block.name,400,false);
    }

    private Map<String, Object> queryTile(Map<String, Object> payload) {
        int x = requiredInt(payload.get("x"), "x"), y = requiredInt(payload.get("y"), "y");
        return tileDescriptor(requireTile(x, y), x, y);
    }

    private Map<String, Object> queryBlocksInRadius(Map<String, Object> payload) {
        int x = requiredInt(payload.get("x"), "x"), y = requiredInt(payload.get("y"), "y");
        double radius = requiredFiniteNumber(payload.get("radius"), "radius");
        if (radius < 0 || radius > 128) throw new ApiException("INVALID_ARGUMENT", "radius must be between 0 and 128", 400, false);
        requireTile(x, y);
        int minX=Math.max(0,(int)Math.floor(x-radius)), maxX=Math.min(Vars.world.width()-1,(int)Math.ceil(x+radius));
        int minY=Math.max(0,(int)Math.floor(y-radius)), maxY=Math.min(Vars.world.height()-1,(int)Math.ceil(y+radius));
        Set<String> types=new HashSet<>(stringList(payload.get("types"))); List<Map<String,Object>> blocks=new ArrayList<>();
        double radius2=radius*radius;
        for(int ty=minY;ty<=maxY;ty++) for(int tx=minX;tx<=maxX;tx++) {
            double dx=tx-x,dy=ty-y; if(dx*dx+dy*dy>radius2) continue;
            mindustry.world.Tile tile=Vars.world.tile(tx,ty); if(tile==null) continue;
            Map<String,Object> value=tileDescriptor(tile,tx,ty);
            if(types.isEmpty() || types.contains(String.valueOf(value.get("type")))) blocks.add(value);
        }
        return firstQueryPage(blocks,boundedInt(payload.get("chunkSize"),100,1,200,"chunkSize"),"blocks");
    }

    private Map<String, Object> queryBlocksInRect(Map<String,Object> payload, boolean snapshot) {
        Map<String,Object> start=mapOrEmpty(payload.get("start")), end=mapOrEmpty(payload.get("end"));
        int x1=requiredInt(start.get("x"),"start.x"),y1=requiredInt(start.get("y"),"start.y");
        int x2=requiredInt(end.get("x"),"end.x"),y2=requiredInt(end.get("y"),"end.y");
        if(x2<x1 || y2<y1) throw new ApiException("INVALID_ARGUMENT","end must not precede start",400,false);
        requireTile(x1,y1); requireTile(x2,y2);
        long area=(long)(x2-x1+1)*(y2-y1+1); if(area>100000) throw new ApiException("QUERY_TOO_LARGE","Rectangle exceeds 100000 tiles",413,false);
        Set<String> types=new HashSet<>(stringList(payload.get("types"))); List<Map<String,Object>> values=new ArrayList<>();
        for(int ty=y1;ty<=y2;ty++) for(int tx=x1;tx<=x2;tx++) {
            mindustry.world.Tile tile=Vars.world.tile(tx,ty); if(tile==null) continue;
            Map<String,Object> value=tileDescriptor(tile,tx,ty);
            if(snapshot || types.isEmpty() || types.contains(String.valueOf(value.get("type")))) values.add(value);
        }
        return firstQueryPage(values,boundedInt(payload.get("chunkSize"),100,1,200,"chunkSize"),snapshot?"tiles":"blocks");
    }

    private Map<String,Object> firstQueryPage(List<Map<String,Object>> values,int chunk,String field) {
        purgeQueryCursors(); int end=Math.min(values.size(),chunk); boolean more=end<values.size(); String cursor=null;
        if(more){cursor=UUID.randomUUID().toString();worldQueryCursors.put(cursor,new QueryCursor(values,end,field,System.currentTimeMillis()+60000L));}
        return AgentJson.object("cursor",cursor,field,List.copyOf(values.subList(0,end)),"total",values.size(),"hasMore",more);
    }

    private Map<String,Object> queryBlocksNext(Map<String,Object> payload) {
        String cursor=requiredText(payload.get("cursor"),"cursor"); QueryCursor state=worldQueryCursors.get(cursor);
        if(state==null || state.expiresAt<System.currentTimeMillis()){worldQueryCursors.remove(cursor);throw new ApiException("CURSOR_EXPIRED","World query cursor is unknown or expired",410,false);}
        int end=Math.min(state.values.size(),state.offset+100); List<Map<String,Object>> page=List.copyOf(state.values.subList(state.offset,end)); state.offset=end;
        boolean more=end<state.values.size(); if(!more)worldQueryCursors.remove(cursor);else state.expiresAt=System.currentTimeMillis()+60000L;
        return AgentJson.object("cursor",more?cursor:null,state.field,page,"total",state.values.size(),"hasMore",more);
    }

    private Map<String,Object> queryLinks(Map<String,Object> payload) {
        mindustry.world.Tile tile=requireTile(requiredInt(payload.get("x"),"x"),requiredInt(payload.get("y"),"y"));
        Building building=tile.build;
        List<Map<String,Object>> links=new ArrayList<>();
        if(building==null)return AgentJson.object("links",links);

        // Physical adjacency is exposed by Building.proximity. This includes item
        // transport neighbors (e.g. conveyors); liquid-capable neighbors are
        // labeled separately so callers can distinguish liquid adjacency.
        if(building.proximity!=null) for(Building target:building.proximity){
            if(target==null)continue;
            String linkType=building.block.hasLiquids && target.block.hasLiquids?"liquid":"adjacent";
            links.add(queryLink(target,linkType,null,true));
        }

        // Power links are explicit packed tile positions, not proximity entries.
        if(building.power!=null && building.power.links!=null) for(int i=0;i<building.power.links.size;i++){
            int position=building.power.links.get(i);
            Building target=mindustry.Vars.world.build(position);
            if(target!=null)links.add(queryLink(target,"power",null,true));
        }

        if(building instanceof LogicBlock.LogicBuild processor) for(LogicBlock.LogicLink link:processor.links){
            Building target=link.lastBuild;
            Map<String,Object> entry=AgentJson.object("x",link.x,"y",link.y,
                "type",target==null?"unknown":target.block.name,"linkType","logic",
                "linkedTo",target==null?List.of():List.of(AgentJson.object("x",target.tileX(),"y",target.tileY(),"type",target.block.name)),
                "name",link.name,"valid",link.valid && target!=null && processor.validLink(target));
            links.add(entry);
        }
        return AgentJson.object("links",links);
    }

    private Map<String,Object> queryLink(Building target,String linkType,String name,boolean valid) {
        return queryLinkDescriptor(target.tileX(),target.tileY(),target.block.name,linkType,name,valid);
    }

    static Map<String,Object> queryLinkDescriptor(int x,int y,String targetType,String linkType,String name,boolean valid) {
        return AgentJson.object("x",x,"y",y,"type",targetType,"linkType",linkType,
            "linkedTo",List.of(AgentJson.object("x",x,"y",y,"type",targetType)),
            "name",name,"valid",valid);
    }

    private Map<String,Object> getBuildingConfig(Map<String,Object> payload) {
        mindustry.world.Tile tile=requireTile(requiredInt(payload.get("x"),"x"),requiredInt(payload.get("y"),"y"));
        Building building=tile.build; return AgentJson.object("current",building==null?null:objectDescriptor(building.config()),"type",tile.block().name);
    }

    private mindustry.world.blocks.logic.LogicDisplay.LogicDisplayBuild requireDisplay(Map<String,Object> payload) {
        mindustry.world.Tile tile=requireTile(requiredInt(payload.get("x"),"x"),requiredInt(payload.get("y"),"y"));
        if(!(tile.build instanceof mindustry.world.blocks.logic.LogicDisplay.LogicDisplayBuild display))throw new ApiException("DISPLAY_NOT_FOUND","No logic display is built at the requested tile",404,false);
        if(mindustry.Vars.headless)throw new ApiException("DISPLAY_CAPTURE_UNAVAILABLE","Pixel capture requires the graphical Mindustry renderer",503,false);
        if(display.rootDisplay!=null)display=display.rootDisplay;
        if(display.buffer==null)display.ensureBuffer();
        if(display.buffer==null)throw new ApiException("DISPLAY_BUFFER_UNAVAILABLE","The display framebuffer has not been initialized",503,true);
        return display;
    }

    private arc.graphics.Pixmap captureDisplayPixmap(mindustry.world.blocks.logic.LogicDisplay.LogicDisplayBuild display) {
        int width=display.buffer.getWidth(), height=display.buffer.getHeight();
        arc.graphics.Pixmap pixmap=new arc.graphics.Pixmap(width,height);
        boolean framebufferBound=false;
        try{
            display.buffer.begin(); framebufferBound=true;
            java.nio.ByteBuffer pixels=pixmap.getPixels();
            pixels.position(0); pixels.limit(width*height*4);
            Core.gl.glReadPixels(0,0,width,height,arc.graphics.GL20.GL_RGBA,arc.graphics.GL20.GL_UNSIGNED_BYTE,pixels);
            pixels.position(0);
            framebufferBound=false; display.buffer.end();
            return pixmap;
        }catch(RuntimeException | Error failure){
            pixmap.dispose();
            throw failure;
        }finally{
            if(framebufferBound) display.buffer.end();
        }
    }

    private Map<String,Object> getDisplayContent(Map<String,Object> payload) {
        var display=requireDisplay(payload); arc.graphics.Pixmap pixmap=null;
        try{
            pixmap=captureDisplayPixmap(display);
            byte[] png=arc.graphics.PixmapIO.writePngBytes(pixmap);
            return AgentJson.object("type",display.block.name,"width",pixmap.width,"height",pixmap.height,
                "pixelsBase64",java.util.Base64.getEncoder().encodeToString(png),"texts",List.of(),
                "drawOpsCount",display.operations,"lastFlushTick",null,"textCaptureComplete",false,
                "coordinateSystem","bottom-left-origin, y-up");
        }catch(Exception failure){throw new ApiException("DISPLAY_CAPTURE_FAILED","Could not read the display framebuffer: "+safeMessage(failure),503,true);}
        finally{if(pixmap!=null)pixmap.dispose();}
    }

    private Map<String,Object> getDisplayPixels(Map<String,Object> payload) {
        var display=requireDisplay(payload); String format=requiredText(payload.get("format"),"format"); arc.graphics.Pixmap pixmap=null;
        try{
            pixmap=captureDisplayPixmap(display); byte[] bytes;
            if("rgba".equals(format)){java.nio.ByteBuffer pixels=pixmap.getPixels().duplicate();bytes=new byte[pixels.remaining()];pixels.get(bytes);}
            else{bytes=arc.graphics.PixmapIO.writePngBytes(pixmap);}
            return AgentJson.object("width",pixmap.width,"height",pixmap.height,"data",java.util.Base64.getEncoder().encodeToString(bytes),
                "format",format,"coordinateSystem","bottom-left-origin, y-up");
        }catch(Exception failure){throw new ApiException("DISPLAY_CAPTURE_FAILED","Could not read the display framebuffer: "+safeMessage(failure),503,true);}
        finally{if(pixmap!=null)pixmap.dispose();}
    }

    private Map<String,Object> listPossibleConfig(Map<String,Object> payload) {
        mindustry.world.Block block=null; Building building=null;
        if(payload.get("x")!=null && payload.get("y")!=null){mindustry.world.Tile tile=requireTile(requiredInt(payload.get("x"),"x"),requiredInt(payload.get("y"),"y"));block=tile.block();building=tile.build;}
        else{String name=requiredText(payload.get("type"),"type");try{Object blocks=Vars.content.getClass().getMethod("blocks").invoke(Vars.content);if(blocks instanceof Iterable<?> list)for(Object value:list)if(value instanceof mindustry.world.Block candidate && candidate.name.equals(name)){block=candidate;break;}}catch(ReflectiveOperationException ignored){}if(block==null)throw new ApiException("BLOCK_TYPE_NOT_FOUND","Unknown block content type",404,false);}
        List<Map<String,Object>> values=new ArrayList<>();boolean supportsSetVar=false;
        if(block instanceof mindustry.world.blocks.units.UnitFactory factory){
            for(mindustry.world.blocks.units.UnitFactory.UnitPlan plan:factory.plans){
                if(plan.unit!=null)values.add(AgentJson.object("value",plan.unit.name,"label",plan.unit.localizedName,
                    "unitType",plan.unit.name,"time",plan.time));
            }
        }
        if(block.configurations!=null)for(Object key:block.configurations.keys())if(key instanceof Class<?> type){
            if(type==String.class)supportsSetVar=true;
            if(type.isEnum())for(Object value:type.getEnumConstants())values.add(AgentJson.object("value",value.toString(),"label",((Enum<?>)value).name()));
            if(type.getName().equals("mindustry.type.Item"))try{Object items=Vars.content.getClass().getMethod("items").invoke(Vars.content);if(items instanceof Iterable<?> list)for(Object item:list){String itemName=String.valueOf(item.getClass().getField("name").get(item));String label=itemName;try{label=String.valueOf(item.getClass().getField("localizedName").get(item));}catch(ReflectiveOperationException ignored){}values.add(AgentJson.object("value",objectDescriptor(item),"label",label));}}catch(ReflectiveOperationException ignored){}
        }
        if(building!=null && building.config()!=null)values.add(AgentJson.object("value",objectDescriptor(building.config()),"label","Current configuration"));
        return AgentJson.object("values",values,"multi",false,"supportsSetVar",supportsSetVar,"type",block.name);
    }

    private Map<String,Object> tileDescriptor(mindustry.world.Tile tile,int x,int y) {
        Building building=tile.build;
        mindustry.world.blocks.environment.Floor floor=tile.floor(),overlay=tile.overlay();
        mindustry.type.Item oreItem=overlay!=null&&overlay.itemDrop!=null?overlay.itemDrop:
            floor!=null?floor.itemDrop:null;
        return AgentJson.object("x",x,"y",y,"type",tile.block().name,
            "floor",floor==null?null:floor.name,"overlay",overlay==null?null:overlay.name,
            "ore",oreItem!=null,"oreItem",oreItem==null?null:oreItem.name,
            "rotation",building==null?0:building.rotation,"team",building==null?-1:building.team.id,
            "health",building==null?null:building.health,"config",building==null?null:objectDescriptor(building.config()));
    }

    private static void requireWorld(){if(Vars.world==null||Vars.world.tiles==null)throw new ApiException("WORLD_UNAVAILABLE","Mindustry world is not initialized",503,true);}

    private static mindustry.world.Tile requireTile(int x,int y) {
        if(Vars.world==null || Vars.world.tiles==null) throw new ApiException("WORLD_UNAVAILABLE","Mindustry world is not initialized",503,true);
        if(x<0 || y<0 || x>=Vars.world.width() || y>=Vars.world.height()) throw new ApiException("WORLD_COORDINATE_OUT_OF_BOUNDS","Coordinates outside active world",400,false,
            AgentJson.object("x",x,"y",y,"worldWidth",Vars.world.width(),"worldHeight",Vars.world.height()));
        mindustry.world.Tile tile=Vars.world.tile(x,y); if(tile==null)throw new ApiException("TILE_NOT_FOUND","Tile does not exist",404,false); return tile;
    }

    private void purgeQueryCursors(){long now=System.currentTimeMillis();worldQueryCursors.entrySet().removeIf(e->e.getValue().expiresAt<now);}
    private static double requiredFiniteNumber(Object value,String field){if(!(value instanceof Number n)||!Double.isFinite(n.doubleValue()))throw new IllegalArgumentException(field+" must be finite number");return ((Number)value).doubleValue();}
    private static final class QueryCursor {
        final List<Map<String,Object>> values; final String field; int offset; long expiresAt;
        QueryCursor(List<Map<String,Object>> values,int offset,String field,long expiresAt){this.values=values;this.offset=offset;this.field=field;this.expiresAt=expiresAt;}
    }

    private Map<String, Object> capabilities() {
        Map<String, List<String>> namespaces = AgentOperationSchemaCatalog.namespaces();

        refreshCommandSchemaHash();
        return AgentJson.object(
            "supportedVersions", List.of(API_VERSION),
            "operationSchemaVersion", AgentOperationSchemaCatalog.VERSION,
            "operationSchemaRevision", AgentOperationSchemaCatalog.revision(),
            "operationSchemas", AgentOperationSchemaCatalog.describeAll(),
            "namespaces", namespaces,
            "objectSchemaRevisions", ObjectPropertyCatalog.revisions(),
            "modCommandSchemaApiVersion", CommandSchemaRegistry.API_VERSION,
            "effectSchemaVersion", CommandSchemaRegistry.EFFECT_SCHEMA_VERSION,
            "nativeCommandManifestVersion", NativeCommandManifest.VERSION,
            "nativeCommandManifestRevision", NativeCommandManifest.revision(),
            "nativeCommandManifestEntries", NativeCommandManifest.commandIds().size(),
            "nativeCommandManifestCoverage", nativeManifestCoverage(),
            "transports", webSocketUrl == null ? List.of("http-json") : List.of("http-json", "websocket"),
            "limits", AgentJson.object(
                "maxRequestBytes", 1_048_576,
                "maxCodeChars", MAX_CODE_CHARS,
                "maxProgramPatchEdits", ProgramPatchEngine.MAX_EDITS,
                "maxProgramLines", ProgramPatchEngine.MAX_LINES,
                "maxSchematicBase64Chars", SchematicBase64Support.MAX_BASE64_CHARS,
                "maxSchematicDecompressedBytes", SchematicBase64Support.MAX_DECOMPRESSED_BYTES,
                "maxSchematicTiles", SchematicBase64Support.MAX_TILES,
                "maxSchematicImportDimension", SchematicBase64Support.MAX_DIMENSION,
                "maxSchematicExportDimension", MAX_SCHEMATIC_EXPORT_DIMENSION,
                "maxProcessorPageSize", MAX_PAGE_SIZE,
                "maxTraceEvents", MAX_TRACE_PAGE_SIZE,
                "maxWebSocketConnections", 16,
                "maxSubscriptionsPerConnection", 16,
                "maxTimeoutMs", MAX_TIMEOUT_MS,
                "idempotencyTtlMs", 300_000
            ),
            "processorKinds", List.of("micro-processor", "logic-processor", "hyper-processor", "world-processor"),
            "memoryCapacities", AgentJson.object("cell", 64, "bank", 512),
            "debugSessions", sessions.status(),
            "operationJournal", operations.status(),
            "traceHistory", trace.status(),
            "runtimeClock", AgentJson.object(
                "symbol", "@second",
                "kind", "simulation",
                "granularity", "game-tick",
                "pausesWithSimulation", true
            ),
            "gameVersion", game.displayVersion(),
            "modVersion", AgentHttpServer.PROVIDER_VERSION,
            "providerId", AgentHttpServer.PROVIDER_ID,
            "schemaRevision", commandSchemaRevision(),
            "events", AgentJson.object(
                "supported", webSocketUrl != null,
                "transport", webSocketUrl == null ? "http-polling" : "websocket",
                "websocketEndpoint", webSocketUrl,
                "eventTypes", List.of("debug.trace", "debug.state", "debug.trace.gap", "debug.sessionExpired"),
                "webSocketOperations", List.of("debug.subscribeTrace", "debug.subscribeState",
                    "debug.unsubscribeTrace", "debug.unsubscribeState"),
                "traceMode", "sampled-application-update",
                "detail", "Mindustry v160.5 does not expose a per-instruction observer through the public processor API"
            )
        );
    }

    private Map<String, Object> nativeManifestCoverage() {
        Set<String> discovered = new java.util.TreeSet<>();
        for (Map<String, Object> descriptor : discoverCommands()) {
            if ("mindustry-v160.5".equals(descriptor.get("source"))) {
                discovered.add(String.valueOf(descriptor.get("commandId")));
            }
        }
        Set<String> missing = new java.util.TreeSet<>(NativeCommandManifest.commandIds());
        missing.removeAll(discovered);
        Set<String> unexpected = new java.util.TreeSet<>(discovered);
        unexpected.removeAll(NativeCommandManifest.commandIds());
        long incomplete = discoverCommands().stream()
            .filter(value -> "mindustry-v160.5".equals(value.get("source")))
            .filter(value -> !Boolean.TRUE.equals(value.get("schemaComplete")))
            .count();
        return AgentJson.object(
            "complete", missing.isEmpty() && unexpected.isEmpty() && incomplete == 0,
            "manifestEntries", NativeCommandManifest.commandIds().size(),
            "discoveredNativeCommands", discovered.size(),
            "missingCommands", List.copyOf(missing),
            "unexpectedCommands", List.copyOf(unexpected),
            "incompleteDescriptors", incomplete
        );
    }

    private Map<String, Object> version() {
        return AgentJson.object(
            "providerId", AgentHttpServer.PROVIDER_ID,
            "providerVersion", AgentHttpServer.PROVIDER_VERSION,
            "apiVersion", API_VERSION,
            "game", AgentJson.object(
                "name", "Mindustry",
                "version", game.displayVersion(),
                "versionNumber", game.versionNumber(),
                "build", game.build(),
                "revision", game.revision(),
                "buildType", game.buildType(),
                "buildModifier", game.buildModifier(),
                "commitHash", game.commitHash()
            ),
            "schemaRevision", commandSchemaRevision(),
            "operationSchemaVersion", AgentOperationSchemaCatalog.VERSION,
            "operationSchemaRevision", AgentOperationSchemaCatalog.revision(),
            "objectSchemaRevisions", ObjectPropertyCatalog.revisions(),
            "nativeCommandManifestRevision", NativeCommandManifest.revision(),
            "operationJournal", operations.status(),
            "traceHistory", trace.status()
        );
    }

    private Response okOperation(String requestId, String operation, Map<String, Object> payload) {
        AgentOperationSchemaCatalog.Validation validation =
            AgentOperationSchemaCatalog.validateResponse(operation, payload);
        if (!validation.valid()) {
            throw new ApiException("INTERNAL_RESPONSE_SCHEMA_VIOLATION",
                "The provider produced a response outside its published operation schema", 500, false,
                AgentJson.object("operation", operation,
                    "schemaVersion", AgentOperationSchemaCatalog.VERSION,
                    "schemaRevision", AgentOperationSchemaCatalog.revision(),
                    "diagnostics", validation.diagnostics()));
        }
        return ok(requestId, payload);
    }

    private Response cancelTask(String requestId, Map<String, Object> payload) {
        String id = optionalText(payload.get("taskId"));
        if (id.isBlank()) throw new ApiException("INVALID_ARGUMENT", "taskId is required", 400, false);
        AgentTaskStore.Task task = tasks.find(id);
        if (task == null) throw new ApiException("TASK_NOT_FOUND", "No retained task matches that taskId", 404, false);
        boolean cancelled = task.cancel();
        return okOperation(requestId, "core.cancelTask", AgentJson.object(
            "taskId", id, "cancelled", cancelled, "state", task.status().get("state"),
            "reason", cancelled ? null : "Task has already started or finished; it cannot be cancelled safely"));
    }

    private Response taskStatus(String requestId, Map<String, Object> payload) {
        String id = optionalText(payload.get("taskId"));
        if (id.isBlank()) throw new ApiException("INVALID_ARGUMENT", "taskId is required", 400, false);
        AgentTaskStore.Task task = tasks.find(id);
        if (task == null) throw new ApiException("TASK_NOT_FOUND", "No retained task matches that taskId", 404, false);
        return okOperation(requestId, "core.getTaskStatus", AgentJson.object("task", task.status()));
    }

    private Response operationStatus(String requestId, Map<String, Object> payload) {
        String id = optionalText(payload.get("operationId"));
        if (id.isBlank()) id = optionalText(payload.get("idempotencyKey"));
        if (id.isBlank()) throw new ApiException("INVALID_ARGUMENT", "operationId or idempotencyKey is required", 400, false);
        AgentOperationStore.Operation operation = operations.find(id);
        if (operation == null) throw new ApiException("OPERATION_NOT_FOUND", "No retained operation matches that identity", 404, false);
        return okOperation(requestId, "core.getOperationStatus",
            AgentJson.object("operation", operation.status()));
    }

    private Response replay(String requestId, AgentOperationStore.Operation operation) {
        String state = operation.state();
        if ("RUNNING".equals(state)) {
            return partial(requestId, AgentJson.object(
                "operationId", operation.operationId(),
                "idempotencyKey", operation.idempotencyKey(),
                "state", state
            ), errorValue("OPERATION_IN_PROGRESS", "The original mutation is still running", true,
                AgentJson.object("operationId", operation.operationId())));
        }
        if ("FAILED".equals(state) || "ABORTED".equals(state)) {
            Map<String, Object> previousError = operation.error();
            if ("ABORTED".equals(state)) {
                previousError = previousError == null ? AgentJson.object(
                    "code", "PROVIDER_RESTARTED",
                    "message", "The operation outcome is unknown after provider restart; it will not be re-executed.",
                    "retryable", false) : previousError;
            }
            return new Response(409, envelope(requestId, "error", null, previousError,
                AgentJson.object("idempotencyReplay", true)));
        }
        return new Response(200, envelope(requestId, "ok", AgentJson.object(
            "operationId", operation.operationId(), "idempotencyKey", operation.idempotencyKey(),
            "state", "COMPLETED", "responseHash", operation.responseHash()), null,
            AgentJson.object("idempotencyReplay", true, "responseBodyRetained", false)));
    }

    private Map<String, Object> listProcessors(Map<String, Object> payload) {
        int offset = boundedInt(payload.get("offset"), 0, 0, 1_000_000, "offset");
        int limit = boundedInt(payload.get("limit"), 100, 1, MAX_PAGE_SIZE, "limit");
        List<LogicBlock.LogicBuild> all = processors();
        List<Map<String, Object>> selected = new ArrayList<>();
        for (int i = offset; i < Math.min(all.size(), offset + limit); i++) {
            selected.add(processorSummary(all.get(i)));
        }
        return AgentJson.object(
            "processors", selected,
            "total", all.size(),
            "offset", offset,
            "limit", limit,
            "hasMore", offset + selected.size() < all.size()
        );
    }

    private List<LogicBlock.LogicBuild> processors() {
        List<LogicBlock.LogicBuild> result = new ArrayList<>();
        if (Groups.build != null) {
            Groups.build.each(building -> {
                if (building instanceof LogicBlock.LogicBuild processor && processor.isValid()) {
                    result.add(processor);
                }
            });
        }
        result.sort(Comparator.comparingInt(processor -> processor.id));
        Set<Integer> activeIds = new HashSet<>();
        for (LogicBlock.LogicBuild processor : result) activeIds.add(processor.id);
        stoppedProcessors.retainAll(activeIds);
        return result;
    }

    private LogicBlock.LogicBuild requireProcessor(Map<String, Object> payload) {
        int id = requiredInt(payload.get("processorId"), "processorId");
        for (LogicBlock.LogicBuild processor : processors()) {
            if (processor.id == id) return processor;
        }
        throw new ApiException("PROCESSOR_NOT_FOUND", "No valid logic processor has that ID", 404, false);
    }

    private Map<String, Object> processorSummary(LogicBlock.LogicBuild processor) {
        return AgentJson.object(
            "processorId", processor.id,
            "blockName", processor.block.name,
            "x", processor.tileX(),
            "y", processor.tileY(),
            "teamId", processor.team.id,
            "privileged", processor.block.privileged,
            "enabled", processor.enabled,
            "instructionsPerTick", processor.ipt,
            "instructionCount", instructionCount(processor),
            "programRevision", sha256(processor.code),
            "linkCount", processor.links.size
        );
    }

    private Map<String, Object> processorState(LogicBlock.LogicBuild processor) {
        int programCounter = processor.executor == null || processor.executor.counter == null
            ? -1 : (int) Math.floor(processor.executor.counter.numval);
        return AgentJson.object(
            "processorId", processor.id,
            "blockName", processor.block.name,
            "x", processor.tileX(),
            "y", processor.tileY(),
            "teamId", processor.team.id,
            "privileged", processor.block.privileged,
            "enabled", processor.enabled,
            "status", stoppedProcessors.contains(processor.id) ? "stopped" :
                !processor.enabled ? "paused" : processor.executor.initialized() ? "running" : "empty",
            "programCounter", programCounter,
            "instructionCount", instructionCount(processor),
            "instructionsPerTick", processor.ipt,
            "maxInstructions", LExecutor.maxInstructions,
            "accumulator", processor.accumulator,
            "initialized", processor.executor.initialized(),
            "variableCount", processor.executor.vars.length,
            "linkCount", processor.links.size,
            "programRevision", sha256(processor.code)
        );
    }

    private Map<String, Object> processorCapabilities(LogicBlock.LogicBuild processor) {
        LogicBlock logicBlock = (LogicBlock) processor.block;
        return AgentJson.object(
            "processorId", processor.id,
            "blockName", logicBlock.name,
            "processorKind", processorKind(logicBlock),
            "privileged", logicBlock.privileged,
            "accessible", logicBlock.accessible(),
            "instructionsPerTick", processor.ipt,
            "maxInstructionsPerTick", logicBlock.maxInstructionsPerTick,
            "maxInstructionScale", logicBlock.maxInstructionScale,
            "maxInstructions", LExecutor.maxInstructions,
            "linkRange", logicBlock.range,
            "supportsMemoryCell", true,
            "supportsMemoryBank", true,
            "supportsProgramUpload", true,
            "programRevision", sha256(processor.code)
        );
    }

    private Map<String, Object> processorTopology(LogicBlock.LogicBuild processor) {
        List<Map<String, Object>> links = new ArrayList<>();
        for (LogicBlock.LogicLink link : processor.links) {
            Building target = link.lastBuild;
            boolean valid = link.valid && target != null && processor.validLink(target);
            Map<String, Object> descriptor = AgentJson.object(
                "name", link.name,
                "valid", valid,
                "tileX", link.x,
                "tileY", link.y
            );
            if (valid) {
                descriptor.put("buildingId", target.id);
                descriptor.put("blockName", target.block.name);
                descriptor.put("teamId", target.team.id);
            }
            links.add(descriptor);
        }
        return AgentJson.object(
            "processorId", processor.id,
            "links", links,
            "linkCount", links.size(),
            "programRevision", sha256(processor.code)
        );
    }

    private static String processorKind(LogicBlock block) {
        String name = block.name == null ? "" : block.name;
        if (name.contains("micro")) return "micro-processor";
        if (name.contains("hyper")) return "hyper-processor";
        if (name.contains("world")) return "world-processor";
        return "logic-processor";
    }

    private static int instructionCount(LogicBlock.LogicBuild processor) {
        return processor.executor == null || processor.executor.instructions == null
            ? 0 : processor.executor.instructions.length;
    }

    private Map<String, Object> processorVariables(LogicBlock.LogicBuild processor) {
        List<Map<String, Object>> variables = new ArrayList<>();
        for (LVar variable : processor.executor.vars) {
            if (variable == null) continue;
            variables.add(AgentJson.object(
                "name", variable.name,
                "constant", variable.constant,
                "writable", !variable.constant && !variable.name.startsWith("@"),
                "type", variable.isobj ? "object" : "number",
                "value", variable.isobj ? objectDescriptor(variable.objval) : variable.numval
            ));
        }
        return AgentJson.object("processorId", processor.id, "variables", variables);
    }

    private Map<String, Object> setProcessorVariable(Map<String, Object> payload) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        String name = requiredText(payload.get("name"), "name");
        if (name.startsWith("@")) throw new ApiException("READ_ONLY_SYMBOL", "Built-in processor symbols are read-only through setVar", 403, false);
        LVar variable = processor.executor.optionalVar(name);
        if (variable == null) throw new ApiException("VARIABLE_NOT_FOUND", "The processor has no variable with that name", 404, false);
        if (variable.constant) throw new ApiException("READ_ONLY_SYMBOL", "The selected variable is constant", 403, false);

        Object oldValue = variable.isobj ? objectDescriptor(variable.objval) : variable.numval;
        Object newValue = payload.get("value");
        if (newValue instanceof Number number) {
            if (!Double.isFinite(number.doubleValue())) throw new ApiException("INVALID_ARGUMENT", "value must be finite", 400, false);
            variable.setnum(number.doubleValue());
        } else if (newValue instanceof Boolean bool) {
            variable.setbool(bool);
        } else if (newValue instanceof String || newValue == null) {
            variable.setobj(newValue);
        } else {
            throw new ApiException("UNSUPPORTED_VALUE_TYPE", "setVar accepts only number, string, boolean or null", 400, false);
        }
        return AgentJson.object(
            "processorId", processor.id,
            "name", name,
            "oldValue", oldValue,
            "newValue", variable.isobj ? objectDescriptor(variable.objval) : variable.numval,
            "programRevision", sha256(processor.code)
        );
    }

    private Map<String, Object> controlProcessor(Map<String, Object> payload, String action) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        boolean previous = processor.enabled;
        switch (action) {
            case "pause" -> {
                stoppedProcessors.remove(processor.id);
                processor.enabled = false;
            }
            case "stop" -> {
                stoppedProcessors.add(processor.id);
                processor.enabled = false;
                if (processor.executor.counter != null) processor.executor.counter.setnum(0);
            }
            case "resume" -> {
                stoppedProcessors.remove(processor.id);
                processor.enabled = true;
            }
            case "restart" -> {
                stoppedProcessors.remove(processor.id);
                if (processor.executor.counter != null) processor.executor.counter.setnum(0);
                processor.executor.stop = false;
                processor.enabled = true;
            }
            default -> throw new IllegalStateException("Unknown processor action " + action);
        }
        return AgentJson.object(
            "processorId", processor.id,
            "action", action,
            "previousEnabled", previous,
            "enabled", processor.enabled,
            "programCounter", processor.executor.counter == null ? -1 : (int) Math.floor(processor.executor.counter.numval)
        );
    }

    private Map<String, Object> listCommands() {
        List<Map<String, Object>> commands = discoverCommands();
        commandSchemaHash = sha256(AgentJson.stringify(commands));
        return AgentJson.object("commands", commands, "total", commands.size(), "schemaHash", commandSchemaHash,
            "schemaRevision", commandSchemaRevision());
    }

    private Map<String, Object> commandArguments(Map<String, Object> payload) {
        String commandId = requiredText(payload.get("commandId"), "commandId").toLowerCase(Locale.ROOT);
        for (Map<String, Object> descriptor : discoverCommands()) {
            if (commandId.equals(descriptor.get("commandId"))) {
                return AgentJson.object("command", descriptor);
            }
        }
        throw new ApiException("COMMAND_NOT_FOUND", "The active game/mod command registry has no such command", 404, false);
    }

    private List<Map<String, Object>> discoverCommands() {
        Map<String, Map<String, Object>> discovered = new LinkedHashMap<>();
        for (Class<?> type : LStatements.class.getDeclaredClasses()) {
            if (!LStatement.class.isAssignableFrom(type) || Modifier.isAbstract(type.getModifiers())) continue;
            if (type == LStatements.CommentStatement.class || type == LStatements.InvalidStatement.class) continue;
            try {
                Constructor<?> constructor = type.getDeclaredConstructor();
                constructor.setAccessible(true);
                LStatement statement = (LStatement) constructor.newInstance();
                StringBuilder serialized = new StringBuilder();
                statement.write(serialized);
                String syntax = serialized.toString().trim();
                String commandId = firstToken(syntax).toLowerCase(Locale.ROOT);
                if (commandId.isBlank()) commandId = statement.statementKey().toLowerCase(Locale.ROOT);
                discovered.putIfAbsent(commandId, statementDescriptor(commandId, type, statement, syntax));
            } catch (ReflectiveOperationException | RuntimeException ignored) {
                // A UI-only statement may not have a serializable default state.
            }
        }

        for (String commandId : LAssembler.customParsers.keys()) {
            Map<String, Object> registeredSchema = CommandSchemaRegistry.describe(commandId);
            if (registeredSchema != null) {
                discovered.putIfAbsent(commandId, registeredSchema);
            } else {
                discovered.putIfAbsent(commandId, AgentJson.object(
                    "commandId", commandId,
                    "source", "active-mod-parser",
                    "schemaAvailable", false,
                    "schemaComplete", false,
                    "arguments", List.of(),
                    "schemaNote", "The parser owner has not registered a typed schema with CommandSchemaRegistry"
                ));
            }
        }

        List<Map<String, Object>> result = new ArrayList<>(discovered.values());
        result.sort(Comparator.comparing(value -> String.valueOf(value.get("commandId"))));
        return result;
    }

    private Map<String, Object> statementDescriptor(String commandId, Class<?> type, LStatement statement, String syntax) {
        Map<String, Object> descriptor = NativeCommandManifest.describe(commandId, type, statement, syntax);
        if (descriptor != null) return descriptor;

        LCategory category = statement.category();
        return AgentJson.object(
            "commandId", commandId,
            "source", "mindustry-v160.5",
            "sourceClass", type.getName(),
            "displayName", statement.name(),
            "syntax", syntax,
            "category", category == null ? "unknown" : category.name,
            "privileged", statement.privileged(),
            "nonPrivileged", statement.nonPrivileged(),
            "schemaAvailable", true,
            "schemaComplete", false,
            "nativeManifestAvailable", false,
            "schemaNote", "This native statement is not covered by the pinned v160.5 command manifest; it cannot be certified for compiler use.",
            "arguments", List.of(),
            "effectMetadataAvailable", false,
            "effectClasses", List.of(),
            "effectClass", "unclassified",
            "safePointAfter", "unknown",
            "replayPolicy", "unknown",
            "costModel", AgentJson.object("available", false, "scope", "native-statement")
        );
    }

    private Map<String, Object> argumentDescriptor(Field field, Object defaultValue) {
        Class<?> type = field.getType();
        if (type.isEnum()) {
            List<String> values = new ArrayList<>();
            for (Object value : type.getEnumConstants()) values.add(((Enum<?>) value).name());
            return AgentJson.object(
                "name", field.getName(),
                "type", "enum",
                "enumValues", values,
                "defaultValue", defaultValue == null ? null : ((Enum<?>) defaultValue).name()
            );
        }
        String argumentType = type == String.class ? "expression-or-symbol" :
            type == boolean.class || type == Boolean.class ? "boolean" :
            type == int.class || type == Integer.class ? "integer" :
            type == float.class || type == Float.class || type == double.class || type == Double.class ? "number" :
            "native";
        Object jsonDefault = defaultValue == null || defaultValue instanceof String
            || defaultValue instanceof Number || defaultValue instanceof Boolean
            ? defaultValue : String.valueOf(defaultValue);
        return AgentJson.object(
            "name", field.getName(),
            "type", argumentType,
            "defaultValue", jsonDefault
        );
    }

    private Map<String, Object> validateCommand(Map<String, Object> payload) {
        String code = optionalText(payload.get("code"));
        if (code.isBlank()) code = requiredText(payload.get("command"), "command");
        if (code.length() > MAX_CODE_CHARS) {
            throw new ApiException("CODE_TOO_LARGE", "MLOG source exceeds maxCodeChars", 413, false);
        }

        boolean privileged = false;
        LogicBlock.LogicBuild processorContext = null;
        if (payload.get("processorId") != null) {
            processorContext = requireProcessor(payload);
            privileged = processorContext.block.privileged;
        }

        Map<String, Object> parser = validateCode(code, privileged);
        arc.struct.Seq<LStatement> parsed = LAssembler.read(code, privileged);
        Map<String, Map<String, Object>> descriptors = new HashMap<>();
        for (Map<String, Object> descriptor : discoverCommands()) {
            descriptors.put(String.valueOf(descriptor.get("commandId")), descriptor);
        }

        List<Map<String, Object>> statementResults = new ArrayList<>();
        List<Map<String, Object>> argumentDiagnostics = new ArrayList<>();
        List<Map<String, Object>> semanticDiagnostics = new ArrayList<>();
        List<String> aggregateEffects = List.of();
        Set<String> aggregateCapabilities = new java.util.TreeSet<>();
        List<Integer> perStatementCosts = new ArrayList<>();

        boolean schemaComplete = true;
        boolean argumentsComplete = true;
        boolean semanticComplete = true;
        boolean effectsComplete = true;
        boolean capabilitiesKnown = true;
        boolean costComplete = true;
        boolean valid = Boolean.TRUE.equals(parser.get("valid"));
        int executableStatements = 0;
        int estimatedCost = 0;
        boolean allCostsExact = true;

        CommandSchemaRegistry.ValidationContext semanticContext = processorContext == null ? null
            : new CommandSchemaRegistry.ValidationContext(
                processorContext.id, processorKind((LogicBlock) processorContext.block),
                processorContext.block.privileged);

        for (int statementIndex = 0; statementIndex < parsed.size; statementIndex++) {
            LStatement statement = parsed.get(statementIndex);
            if (statement instanceof LStatements.CommentStatement) continue;
            if (statement instanceof LStatements.InvalidStatement) continue;

            StringBuilder serialized = new StringBuilder();
            statement.write(serialized);
            String statementSource = serialized.toString().trim();
            String commandId = firstToken(statementSource).toLowerCase(Locale.ROOT);
            if (commandId.isBlank()) commandId = statement.statementKey().toLowerCase(Locale.ROOT);
            executableStatements++;

            Map<String, Object> descriptor = descriptors.get(commandId);
            List<Map<String, Object>> statementArgumentDiagnostics = new ArrayList<>();
            List<Map<String, Object>> statementSemanticDiagnostics = new ArrayList<>();
            boolean statementSchemaAvailable = descriptor != null
                && Boolean.TRUE.equals(descriptor.get("schemaAvailable"));
            boolean statementSchemaComplete = statementSchemaAvailable
                && Boolean.TRUE.equals(descriptor.get("schemaComplete"));
            boolean statementArgumentsComplete = false;
            boolean statementSemanticAvailable = false;
            boolean statementSemanticComplete = false;
            boolean statementEffectsAvailable = false;
            boolean statementValid = true;
            String outputType = "unknown";
            List<String> statementEffects = List.of();
            List<String> statementCapabilities = List.of();
            Map<String, Object> costModel = AgentJson.object(
                "available", false, "scope", "statement", "modelRevision", null,
                "instructionEstimate", null, "estimateKind", "unknown");

            if (NativeCommandManifest.contains(commandId)) {
                NativeCommandManifest.Validation typed = NativeCommandManifest.validateStatement(commandId, statement);
                statementArgumentDiagnostics.addAll(typed.diagnostics());
                statementArgumentsComplete = typed.complete();
                statementSemanticAvailable = true;
                statementSemanticComplete = typed.complete() && typed.valid();
                statementValid = typed.valid();
                statementEffectsAvailable = descriptor != null
                    && Boolean.TRUE.equals(descriptor.get("effectMetadataAvailable"));
                statementEffects = stringList(descriptor == null ? null : descriptor.get("effectClasses"));
                statementCapabilities = stringList(descriptor == null ? null : descriptor.get("requiredCapabilities"));
                outputType = descriptor == null ? "unknown" : String.valueOf(descriptor.getOrDefault("outputType", "unknown"));
                if (descriptor != null && descriptor.get("costModel") instanceof Map<?, ?> nativeCost) {
                    costModel = stringMap(nativeCost);
                }
            } else if (descriptor != null && "active-mod-parser".equals(descriptor.get("source"))
                && statementSchemaAvailable) {
                CommandSchemaRegistry.ArgumentValidation typed =
                    CommandSchemaRegistry.validateArguments(commandId, statement);
                statementArgumentDiagnostics.addAll(typed.diagnostics());
                statementArgumentsComplete = typed.complete();

                CommandSchemaRegistry.Validation semantic = CommandSchemaRegistry.validate(
                    commandId, statementSource, semanticContext);
                statementSemanticAvailable = semantic.validatorAvailable();
                statementSemanticComplete = semantic.validatorAvailable() && semantic.diagnostics().isEmpty();
                statementSemanticDiagnostics.addAll(semantic.diagnostics());
                statementValid = typed.diagnostics().isEmpty() && semantic.diagnostics().isEmpty();
                statementEffectsAvailable = Boolean.TRUE.equals(descriptor.get("effectMetadataAvailable"));
                statementEffects = stringList(descriptor.get("effectClasses"));
                statementCapabilities = stringList(descriptor.get("requiredCapabilities"));
                outputType = String.valueOf(descriptor.getOrDefault("outputType", "unknown"));
                if (descriptor.get("costModel") instanceof Map<?, ?> modCost) {
                    costModel = stringMap(modCost);
                }
            } else {
                statementSchemaAvailable = false;
                statementSchemaComplete = false;
                statementArgumentDiagnostics.add(AgentJson.object(
                    "code", "COMMAND_SCHEMA_UNAVAILABLE",
                    "commandId", commandId,
                    "message", "The active parser has no complete typed descriptor; compiler validation cannot certify this statement."));
                capabilitiesKnown = false;
            }

            schemaComplete &= statementSchemaComplete;
            argumentsComplete &= statementArgumentsComplete && statementArgumentDiagnostics.isEmpty();
            semanticComplete &= statementSemanticAvailable && statementSemanticComplete;
            effectsComplete &= statementEffectsAvailable;
            valid &= statementValid;

            if (statementEffectsAvailable && !statementEffects.isEmpty()) {
                aggregateEffects = CommandSchemaRegistry.joinEffectClasses(aggregateEffects, statementEffects);
            } else {
                effectsComplete = false;
            }

            for (String capability : statementCapabilities) aggregateCapabilities.add(capability);

            Integer statementCost = integerOrNull(costModel.get("instructionEstimate"));
            boolean statementCostAvailable = Boolean.TRUE.equals(costModel.get("available"))
                && statementCost != null && statementCost >= 0;
            if (statementCostAvailable) {
                estimatedCost += statementCost;
                perStatementCosts.add(statementCost);
                allCostsExact &= "exact".equals(costModel.get("estimateKind"));
            } else {
                costComplete = false;
                perStatementCosts.add(null);
            }

            for (Map<String, Object> diagnostic : statementArgumentDiagnostics) {
                Map<String, Object> indexed = new LinkedHashMap<>(diagnostic);
                indexed.put("statementIndex", statementIndex);
                indexed.put("commandId", commandId);
                argumentDiagnostics.add(indexed);
            }
            for (Map<String, Object> diagnostic : statementSemanticDiagnostics) {
                Map<String, Object> indexed = new LinkedHashMap<>(diagnostic);
                indexed.put("statementIndex", statementIndex);
                indexed.put("commandId", commandId);
                semanticDiagnostics.add(indexed);
            }

            List<Map<String, Object>> combinedDiagnostics = new ArrayList<>(
                statementArgumentDiagnostics.size() + statementSemanticDiagnostics.size());
            combinedDiagnostics.addAll(statementArgumentDiagnostics);
            combinedDiagnostics.addAll(statementSemanticDiagnostics);

            statementResults.add(AgentJson.object(
                "statementIndex", statementIndex,
                "commandId", commandId,
                "source", statementSource,
                "sourceClass", statement.getClass().getName(),
                "schemaAvailable", statementSchemaAvailable,
                "schemaComplete", statementSchemaComplete,
                "argumentValidationComplete", statementArgumentsComplete && statementArgumentDiagnostics.isEmpty(),
                "semanticValidatorAvailable", statementSemanticAvailable,
                "semanticValidationComplete", statementSemanticComplete,
                "effectMetadataAvailable", statementEffectsAvailable,
                "effectClasses", statementEffects,
                "safePointAfter", descriptor == null ? "unknown" : descriptor.get("safePointAfter"),
                "replayPolicy", descriptor == null ? "unknown" : descriptor.get("replayPolicy"),
                "outputType", outputType,
                "requiredCapabilitiesKnown", statementSchemaAvailable,
                "requiredCapabilities", statementCapabilities,
                "costModel", costModel,
                "valid", statementValid,
                "diagnostics", combinedDiagnostics
            ));
        }

        if (executableStatements == 0) {
            valid = false;
            schemaComplete = false;
            argumentsComplete = false;
            semanticComplete = false;
            effectsComplete = false;
            capabilitiesKnown = false;
            argumentDiagnostics.add(AgentJson.object(
                "code", "NO_EXECUTABLE_STATEMENTS",
                "message", "The supplied source contains no executable MLOG statements."));
        }

        Map<String, Object> single = statementResults.size() == 1 ? statementResults.get(0) : null;
        Object programCost = AgentJson.object(
            "available", costComplete && perStatementCosts.size() == executableStatements,
            "scope", "program-native-statements",
            "modelRevision", costComplete ? "native-and-mod-command-cost-models" : null,
            "instructionEstimate", costComplete ? estimatedCost : null,
            "estimateKind", !costComplete ? "unknown" : allCostsExact ? "exact" : "estimated",
            "statementCosts", perStatementCosts
        );

        List<Map<String, Object>> parserDiagnostics = (List<Map<String, Object>>) parser.getOrDefault("diagnostics", List.of());
        return AgentJson.object(
            "valid", valid,
            "validationComplete", valid && schemaComplete && argumentsComplete && semanticComplete
                && effectsComplete && capabilitiesKnown && costComplete,
            "statementCount", parser.get("statementCount"),
            "executableStatementCount", executableStatements,
            "instructionCount", parser.get("instructionCount"),
            "invalidStatementCount", parser.get("invalidStatementCount"),
            "diagnostics", parserDiagnostics,
            "commandId", single == null ? null : single.get("commandId"),
            "command", single == null ? null : descriptors.get(String.valueOf(single.get("commandId"))),
            "statements", statementResults,
            "schemaAvailable", statementResults.stream().allMatch(row -> Boolean.TRUE.equals(row.get("schemaAvailable"))),
            "schemaComplete", schemaComplete,
            "typedArgumentValidationComplete", argumentsComplete,
            "argumentValidationComplete", argumentsComplete,
            "argumentDiagnostics", argumentDiagnostics,
            "semanticValidatorAvailable", statementResults.stream()
                .allMatch(row -> Boolean.TRUE.equals(row.get("semanticValidatorAvailable"))),
            "semanticValidationComplete", semanticComplete,
            "semanticDiagnostics", semanticDiagnostics,
            "effectMetadataAvailable", effectsComplete,
            "effectSchemaVersion", CommandSchemaRegistry.EFFECT_SCHEMA_VERSION,
            "nativeCommandManifestRevision", NativeCommandManifest.revision(),
            "effectClass", aggregateEffects.isEmpty() ? "unclassified"
                : aggregateEffects.size() == 1 ? aggregateEffects.get(0) : "composite",
            "effectClasses", effectsComplete ? aggregateEffects : List.of(),
            "safePointAfter", single == null ? null : single.get("safePointAfter"),
            "replayPolicy", single == null ? null : single.get("replayPolicy"),
            "safePointAnalysis", single == null ? "requires-compiler-cfg-analysis" : "statement-local",
            "outputType", single == null ? "multiple" : single.get("outputType"),
            "requiredCapabilitiesKnown", capabilitiesKnown,
            "requiredCapabilities", List.copyOf(aggregateCapabilities),
            "costModel", programCost,
            "estimatedCost", costComplete ? estimatedCost : null,
            "estimatedCostScope", "program-native-statements",
            "schemaRevision", commandSchemaRevision()
        );
    }

    private Map<String, Object> validateCode(String code, boolean privileged) {
        List<Map<String, Object>> diagnostics = new ArrayList<>();
        try {
            arc.struct.Seq<LStatement> statements = LAssembler.read(code, privileged);
            int invalid = 0;
            for (int i = 0; i < statements.size; i++) {
                LStatement statement = statements.get(i);
                if (statement instanceof LStatements.InvalidStatement) {
                    invalid++;
                    diagnostics.add(AgentJson.object(
                        "code", "INVALID_STATEMENT",
                        "statementIndex", i,
                        "message", "Mindustry parser rejected this statement or its privilege level"
                    ));
                }
            }

            LAssembler assembler = LAssembler.assemble(code, privileged);
            int sourceLines = code.isEmpty() ? 0 : code.split("\\r\\n|\\r|\\n", -1).length;
            if (sourceLines > LExecutor.maxInstructions + 1) {
                diagnostics.add(AgentJson.object(
                    "code", "SOURCE_LIMIT_EXCEEDED",
                    "message", "Source contains more lines than the Mindustry parser instruction limit",
                    "limit", LExecutor.maxInstructions
                ));
            }
            return AgentJson.object(
                "valid", diagnostics.isEmpty(),
                "statementCount", statements.size,
                "instructionCount", assembler.instructions == null ? 0 : assembler.instructions.length,
                "invalidStatementCount", invalid,
                "diagnostics", diagnostics
            );
        } catch (Throwable failure) {
            diagnostics.add(AgentJson.object(
                "code", "ASSEMBLY_FAILED",
                "message", safeMessage(failure)
            ));
            return AgentJson.object("valid", false, "statementCount", 0, "instructionCount", 0, "diagnostics", diagnostics);
        }
    }

    private Map<String, Object> readMemory(Map<String, Object> payload, int expectedCapacity) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        MemoryBlock.MemoryBuild memory = requireLinkedMemory(processor, payload, expectedCapacity, false);
        int address = requiredInt(payload.get("address"), "address");
        int capacity = ((MemoryBlock) memory.block).memoryCapacity;
        if (address < 0 || address >= capacity) throw new ApiException("OUT_OF_BOUNDS", "Memory address is outside the block capacity", 400, false,
            AgentJson.object("address", address, "capacity", capacity));

        LVar position = new LVar("mlogly-address");
        position.setnum(address);
        LVar output = new LVar("mlogly-output");
        memory.read(position, output);
        return AgentJson.object(
            "processorId", processor.id,
            "memoryId", memory.id,
            "address", address,
            "capacity", capacity,
            "value", output.isobj ? objectDescriptor(output.objval) : output.numval,
            "valueType", output.isobj ? "object" : "number"
        );
    }

    private Map<String, Object> writeMemory(Map<String, Object> payload, int expectedCapacity) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        MemoryBlock.MemoryBuild memory = requireLinkedMemory(processor, payload, expectedCapacity, true);
        int address = requiredInt(payload.get("address"), "address");
        int capacity = ((MemoryBlock) memory.block).memoryCapacity;
        if (address < 0 || address >= capacity) throw new ApiException("OUT_OF_BOUNDS", "Memory address is outside the block capacity", 400, false,
            AgentJson.object("address", address, "capacity", capacity));

        LVar position = new LVar("mlogly-address");
        position.setnum(address);
        LVar previous = new LVar("mlogly-previous");
        memory.read(position, previous);
        Object oldValue = previous.isobj ? objectDescriptor(previous.objval) : previous.numval;

        LVar value = new LVar("mlogly-value");
        Object newValue = payload.get("value");
        if (newValue instanceof Number number) {
            if (!Double.isFinite(number.doubleValue())) throw new ApiException("INVALID_ARGUMENT", "value must be finite", 400, false);
            value.setnum(number.doubleValue());
        } else if (newValue instanceof Boolean bool) {
            value.setbool(bool);
        } else if (newValue instanceof String || newValue == null) {
            value.setobj(newValue);
        } else {
            throw new ApiException("UNSUPPORTED_VALUE_TYPE", "Memory writes accept only number, string, boolean or null", 400, false);
        }

        memory.write(position, value);
        return AgentJson.object(
            "processorId", processor.id,
            "memoryId", memory.id,
            "address", address,
            "capacity", capacity,
            "written", true,
            "oldValue", oldValue,
            "newValue", value.isobj ? objectDescriptor(value.objval) : value.numval,
            "valueType", value.isobj ? "object" : "number"
        );
    }

    private MemoryBlock.MemoryBuild requireLinkedMemory(LogicBlock.LogicBuild processor, Map<String, Object> payload,
                                                        int expectedCapacity, boolean write) {
        Building target;
        if (payload.get("memoryId") != null) {
            int id = requiredInt(payload.get("memoryId"), "memoryId");
            target = findBuilding(id);
        } else {
            String linkName = requiredText(payload.get("linkName"), "linkName");
            target = processor.optionalLink(linkName);
        }
        if (!(target instanceof MemoryBlock.MemoryBuild memory)) {
            throw new ApiException("MEMORY_NOT_FOUND", "The selected link/ID is not a valid memory block", 404, false);
        }
        if (!processor.validLink(memory) || !hasConfiguredMemoryLink(processor, memory)) {
            throw new ApiException("LINK_NOT_AVAILABLE",
                "The memory block is not linked to this processor", 403, false);
        }

        int capacity = ((MemoryBlock) memory.block).memoryCapacity;
        if (capacity != expectedCapacity) {
            throw new ApiException("MEMORY_KIND_MISMATCH", "The memory block capacity does not match the requested operation",
                400, false, AgentJson.object("expectedCapacity", expectedCapacity, "actualCapacity", capacity));
        }
        if (write ? !memory.writable(processor.executor) : !memory.readable(processor.executor)) {
            throw new ApiException("PERMISSION_DENIED", "The processor cannot access this memory block", 403, false);
        }
        return memory;
    }

    private static boolean hasConfiguredMemoryLink(LogicBlock.LogicBuild processor, MemoryBlock.MemoryBuild memory) {
        for (LogicBlock.LogicLink link : processor.links) {
            if (!link.valid || link.x != memory.tileX() || link.y != memory.tileY()) continue;
            if (link.lastBuild == null || link.lastBuild == memory) return true;
        }
        return false;
    }

    private Map<String, Object> objectState(Map<String, Object> payload) {
        Object object = findObject(requiredText(payload.get("objectId"), "objectId"));
        if (object instanceof Building building) return buildingState(building);
        if (object instanceof Unit unit) return unitState(unit);
        if (object instanceof Team team) return teamState(team);
        if (object instanceof Content content) return contentState(content);
        throw new ApiException("OBJECT_NOT_FOUND", "The requested exposed object is not available", 404, false);
    }

    private Map<String, Object> objectSchema(Map<String, Object> payload) {
        String objectType = optionalText(payload.get("objectType")).strip().toLowerCase(Locale.ROOT);
        if (objectType.isEmpty() && payload.get("objectId") != null) {
            Object object = findObject(requiredText(payload.get("objectId"), "objectId"));
            if (object instanceof Building) objectType = "building";
            else if (object instanceof Unit) objectType = "unit";
            else if (object instanceof Team) objectType = "team";
            else if (object instanceof Content) objectType = "content";
            else throw new ApiException("OBJECT_NOT_FOUND",
                "A live supported objectId or objectType is required", 404, false);
        }
        if (!Set.of("building", "unit", "team", "content").contains(objectType)) {
            throw new ApiException("INVALID_OBJECT_TYPE",
                "objectType must be building, unit, team or content", 400, false);
        }
        return new LinkedHashMap<>(ObjectPropertyCatalog.schema(objectType));
    }

    private Map<String, Object> setObjectState(Map<String, Object> payload) {
        Object object = findObject(requiredText(payload.get("objectId"), "objectId"));
        if (!(object instanceof Building building) || !building.isValid()) {
            throw new ApiException("OBJECT_NOT_FOUND", "Only a live Building object can be changed", 404, false);
        }
        String property = requiredText(payload.get("property"), "property");
        if (!ObjectPropertyCatalog.isWritable("building", property)) {
            throw new ApiException("READ_ONLY_FIELD", "The selected property is not writable in the active object schema", 403, false);
        }
        String expectedRevision = requiredText(payload.get("expectedRevision"), "expectedRevision");
        String actualRevision = String.valueOf(buildingState(building).get("revision"));
        if (!expectedRevision.equals(actualRevision)) {
            throw new ApiException("STALE_OBJECT_REVISION", "The object changed since it was read", 409, false,
                AgentJson.object("expectedRevision", expectedRevision, "actualRevision", actualRevision));
        }
        Object value = payload.get("value");
        if (!(value instanceof Boolean enabled)) throw new ApiException("INVALID_ARGUMENT", "value must be boolean", 400, false);
        boolean previous = building.enabled;
        building.enabled = enabled;
        Map<String, Object> state = buildingState(building);
        return AgentJson.object(
            "objectId", "building:" + building.id,
            "property", property,
            "previousValue", previous,
            "value", building.enabled,
            "revision", state.get("revision")
        );
    }

    private Map<String, Object> buildingState(Building building) {
        Map<String, Object> base = AgentJson.object(
            "objectId", "building:" + building.id,
            "objectType", "building",
            "blockName", building.block.name,
            "x", building.tileX(),
            "y", building.tileY(),
            "teamId", building.team.id,
            "health", building.health,
            "maxHealth", building.maxHealth,
            "enabled", building.enabled
        );
        base.put("properties", ObjectPropertyCatalog.values(building));
        base.put("schemaRevision", ObjectPropertyCatalog.schemaRevision("building"));
        base.put("revision", sha256(AgentJson.stringify(base)).substring(0, 16));
        return base;
    }

    private Map<String, Object> unitState(Unit unit) {
        Map<String, Object> base = AgentJson.object(
            "objectId", "unit:" + unit.id,
            "objectType", "unit",
            "unitType", unit.type == null ? "unknown" : unit.type.name,
            "x", unit.x,
            "y", unit.y,
            "teamId", unit.team.id,
            "health", unit.health,
            "rotation", unit.rotation
        );
        base.put("properties", ObjectPropertyCatalog.values(unit));
        base.put("schemaRevision", ObjectPropertyCatalog.schemaRevision("unit"));
        base.put("revision", sha256(AgentJson.stringify(base)).substring(0, 16));
        return base;
    }

    private Map<String, Object> teamState(Team team) {
        Map<String, Object> base = AgentJson.object(
            "objectId", "team:" + team.id,
            "objectType", "team",
            "id", team.id,
            "name", team.name,
            "localizedName", team.localized(),
            "color", team.color.toString(),
            "active", team.active(),
            "alive", team.isAlive(),
            "ai", team.isAI()
        );
        base.put("properties", ObjectPropertyCatalog.values(team));
        base.put("schemaRevision", ObjectPropertyCatalog.schemaRevision("team"));
        base.put("revision", sha256(AgentJson.stringify(base)).substring(0, 16));
        return base;
    }

    private Map<String, Object> contentState(Content content) {
        Map<String, Object> base = AgentJson.object(
            "objectId", "content:" + content.getContentType().name() + ":" + content.id,
            "objectType", "content"
        );
        for (Map<String, Object> property : ObjectPropertyCatalog.values(content)) {
            base.put(String.valueOf(property.get("name")), property.get("value"));
        }
        base.put("properties", ObjectPropertyCatalog.values(content));
        base.put("schemaRevision", ObjectPropertyCatalog.schemaRevision("content"));
        base.put("revision", sha256(AgentJson.stringify(base)).substring(0, 16));
        return base;
    }

    private Object findObject(String objectId) {
        if (objectId.startsWith("building:")) {
            int id = parseId(objectId.substring("building:".length()), "objectId");
            Building building = findBuilding(id);
            if (building != null && building.isValid()) return building;
        } else if (objectId.startsWith("unit:")) {
            int id = parseId(objectId.substring("unit:".length()), "objectId");
            Unit[] result = {null};
            if (Groups.unit != null) {
                Groups.unit.each(unit -> {
                    if (unit.id == id && unit.isValid()) result[0] = unit;
                });
            }
            return result[0];
        } else if (objectId.startsWith("team:")) {
            int id = parseId(objectId.substring("team:".length()), "objectId");
            if (id < 0 || id >= Team.all.length) return null;
            return Team.get(id);
        } else if (objectId.startsWith("content:")) {
            String identity = objectId.substring("content:".length());
            int separator = identity.indexOf(':');
            if (separator <= 0 || separator == identity.length() - 1) {
                throw new ApiException("INVALID_OBJECT_ID", "Content objectId must be content:<type>:<id>", 400, false);
            }
            String typeName = identity.substring(0, separator).toLowerCase(Locale.ROOT);
            final ContentType contentType;
            try {
                contentType = ContentType.valueOf(typeName);
            } catch (IllegalArgumentException invalidType) {
                throw new ApiException("INVALID_OBJECT_ID", "Unknown native content type: " + typeName, 400, false);
            }
            int id = parseId(identity.substring(separator + 1), "objectId");
            Content content = Vars.content == null ? null : Vars.content.getByID(contentType, id);
            return content == null || content.removed ? null : content;
        }
        return null;
    }

    private Object objectDescriptor(Object value) {
        if (value == null) return null;
        if (value instanceof String text) return AgentJson.object("kind", "string", "value", text);
        if (value instanceof Building building && building.isValid()) {
            return AgentJson.object(
                "kind", "building",
                "objectId", "building:" + building.id,
                "blockName", building.block.name,
                "x", building.tileX(),
                "y", building.tileY(),
                "teamId", building.team.id
            );
        }
        if (value instanceof Unit unit && unit.isValid()) {
            return AgentJson.object(
                "kind", "unit",
                "objectId", "unit:" + unit.id,
                "unitType", unit.type == null ? "unknown" : unit.type.name,
                "x", unit.x,
                "y", unit.y,
                "teamId", unit.team.id
            );
        }
        if (value instanceof Team team) {
            return AgentJson.object("kind", "team", "objectId", "team:" + team.id,
                "teamId", team.id, "name", team.name, "color", team.color.toString());
        }
        if (value instanceof Content content) {
            String name = content instanceof mindustry.ctype.MappableContent mapped ? mapped.name : content.toString();
            return AgentJson.object("kind", "content",
                "objectId", "content:" + content.getContentType().name() + ":" + content.id,
                "contentType", content.getContentType().name(), "contentId", (int) content.id, "name", name);
        }
        if (value instanceof Enum<?> enumValue) {
            return AgentJson.object("kind", "enum", "enumType", value.getClass().getName(),
                "value", enumValue.name());
        }
        return AgentJson.object("kind", "unsupported-object", "className", value.getClass().getName());
    }

    private Building findBuilding(int id) {
        Building[] result = {null};
        if (Groups.build != null) {
            Groups.build.each(building -> {
                if (building.id == id && building.isValid()) result[0] = building;
            });
        }
        if (result[0] != null) return result[0];

        // Non-updating blocks (notably memory cells/banks) may not be members of Groups.build.
        // Resolve them from the authoritative tile grid instead of treating them as absent.
        if (Vars.world != null && Vars.world.tiles != null) {
            for (mindustry.world.Tile tile : Vars.world.tiles) {
                Building building = tile == null ? null : tile.build;
                if (building != null && building.id == id && building.isValid()) return building;
            }
        }
        return null;
    }

    private Map<String, Object> createDebugSession() {
        return sessions.create(game.displayVersion(), AgentHttpServer.PROVIDER_VERSION).toJson();
    }

    private Map<String, Object> debugState(Map<String, Object> payload) {
        if (payload.get("processorId") == null) {
            return AgentJson.object("processors", listProcessors(AgentJson.object("limit", MAX_PAGE_SIZE, "offset", 0)).get("processors"));
        }
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        return processorState(processor);
    }

    private Map<String, Object> getTrace(Map<String, Object> payload) {
        long after = payload.get("afterSequence") == null ? 0L : requiredLong(payload.get("afterSequence"), "afterSequence");
        int limit = boundedInt(payload.get("limit"), 200, 1, MAX_TRACE_PAGE_SIZE, "limit");
        return trace.after(after, limit);
    }

    private Map<String, Object> buildBlock(Map<String, Object> payload) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        String code = requiredText(payload.get("code"), "code");
        if (code.length() > MAX_CODE_CHARS) throw new ApiException("CODE_TOO_LARGE", "MLOG source exceeds maxCodeChars", 413, false);

        boolean commit = payload.get("commit") instanceof Boolean enabled && enabled;
        Map<String, Object> validation = validateCode(code, processor.block.privileged);
        if (!Boolean.TRUE.equals(validation.get("valid"))) {
            return AgentJson.object(
                "accepted", false,
                "committed", false,
                "processorId", processor.id,
                "diagnostics", validation.get("diagnostics"),
                "instructionCount", validation.get("instructionCount")
            );
        }

        String currentRevision = sha256(processor.code);
        if (commit) {
            String expectedRevision = requiredText(payload.get("expectedProgramRevision"), "expectedProgramRevision");
            if (!currentRevision.equals(expectedRevision)) {
                throw new ApiException("STALE_PROGRAM_REVISION", "Processor program changed since it was read", 409, false,
                    AgentJson.object("expectedProgramRevision", expectedRevision, "actualProgramRevision", currentRevision));
            }
            // Logic processors accept compressed source through the native tile-config request.
            Call.tileConfig(requireLocalPlayer(),processor,LogicBlock.compress(code,processor.relativeConnections()));
        }

        return AgentJson.object(
            "accepted", true,
            "committed", commit,
            "processorId", processor.id,
            "instructionCount", validation.get("instructionCount"),
            "programRevision", sha256(commit ? processor.code : code),
            "previousProgramRevision", currentRevision,
            "diagnostics", validation.get("diagnostics")
        );
    }

    private Unit requireLocalBuilderUnit() {
        Player player=requireLocalPlayer();
        if(!player.isBuilder()||player.unit()==null)
            throw new ApiException("PLAYER_NOT_BUILDER","The local player must control a builder unit to manage its construction plan",409,false);
        return player.unit();
    }

    private Map<String,Object> buildPlanDescriptor(BuildPlan plan,int index) {
        return AgentJson.object("index",index,"x",plan.x,"y",plan.y,"mode",plan.breaking?"break":"place",
            "type",plan.block==null?null:plan.block.name,"rotation",plan.rotation,
            "config",plan.config==null?null:objectDescriptor(plan.config),"progress",plan.progress,
            "stuck",plan.stuck,"initialized",plan.initialized);
    }

    private Map<String,Object> getBuildPlan() {
        Unit unit=requireLocalBuilderUnit();
        List<Map<String,Object>> plans=new ArrayList<>();
        for(int i=0;i<unit.plans().size;i++){BuildPlan plan=unit.plans().get(i);if(plan!=null)plans.add(buildPlanDescriptor(plan,i));}
        return AgentJson.object("unitId",unit.id,"paused",!unit.updateBuilding(),"updateBuilding",unit.updateBuilding(),
            "count",plans.size(),"plans",plans,"syncState","clientSnapshot");
    }

    private Map<String,Object> setBuildPlanPaused(boolean paused) {
        Unit unit=requireLocalBuilderUnit();
        boolean previous=!unit.updateBuilding();
        unit.updateBuilding(!paused);
        return AgentJson.object("ok",true,"paused",paused,"previousPaused",previous,
            "unitId",unit.id,"planCount",unit.plans().size,"syncState","clientSnapshot");
    }

    private Map<String,Object> editBuildPlan(Map<String,Object> payload) {
        Unit unit=requireLocalBuilderUnit();
        int index=requiredInt(payload.get("index"),"index");
        if(index<0||index>=unit.plans().size)
            throw new ApiException("BUILD_PLAN_INDEX_NOT_FOUND","No build plan exists at the requested index",404,false);
        BuildPlan previous=unit.plans().get(index);
        String mode=requiredText(payload.get("mode"),"mode");
        int x=payload.containsKey("x")?requiredInt(payload.get("x"),"x"):previous.x;
        int y=payload.containsKey("y")?requiredInt(payload.get("y"),"y"):previous.y;
        mindustry.world.Tile tile=requireTile(x,y);
        BuildPlan replacement;
        if("break".equals(mode)){
            replacement=new BuildPlan(x,y);
        }else if("place".equals(mode)){
            mindustry.world.Block block=payload.containsKey("type")
                ?resolveBlock(requiredText(payload.get("type"),"type")):previous.block;
            if(block==null)throw new ApiException("BUILD_PLAN_TYPE_REQUIRED","A block type is required when changing a break plan to placement",400,false);
            int rotation=boundedInt(payload.get("rotation"),previous.rotation<0?0:previous.rotation,0,3,"rotation");
            Object config=payload.containsKey("config")?resolveConfig(block,payload.get("config")):previous.config;
            replacement=new BuildPlan(x,y,rotation,block,config);
        }else{
            throw new ApiException("INVALID_BUILD_PLAN_MODE","mode must be place or break",400,false);
        }
        List<BuildPlan> updated=new ArrayList<>(unit.plans().size);
        for(int i=0;i<unit.plans().size;i++)updated.add(i==index?replacement:unit.plans().get(i));
        unit.plans().clear();
        for(BuildPlan plan:updated)unit.plans().addLast(plan);
        return AgentJson.object("ok",true,"previous",buildPlanDescriptor(previous,index),
            "plan",buildPlanDescriptor(replacement,index),"count",unit.plans().size,"syncState","clientSnapshot");
    }

    private Map<String,Object> clearBuildPlan() {
        Unit unit=requireLocalBuilderUnit();
        int removed=unit.plans().size;
        unit.plans().clear();
        unit.clearBuilding();
        return AgentJson.object("ok",true,"cleared",removed,"count",0,"unitId",unit.id,"syncState","clientSnapshot");
    }

    private Map<String, Object> patchProgram(Map<String, Object> payload) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        String currentCode = processor.code == null ? "" : processor.code;
        String currentRevision = sha256(currentCode);
        String expectedRevision = requiredText(payload.get("expectedProgramRevision"), "expectedProgramRevision");
        if (!currentRevision.equals(expectedRevision)) {
            throw new ApiException("STALE_PROGRAM_REVISION",
                "Processor program changed since it was read", 409, false,
                AgentJson.object("expectedProgramRevision", expectedRevision,
                    "actualProgramRevision", currentRevision));
        }
        if (payload.containsKey("commit") && !(payload.get("commit") instanceof Boolean)) {
            throw new ApiException("INVALID_REQUEST", "commit must be a boolean", 400, false);
        }
        boolean commit = payload.get("commit") instanceof Boolean enabled && enabled;
        Object editsValue = payload.get("edits");
        if (!(editsValue instanceof List<?> rawEdits)) {
            throw new ApiException("INVALID_PATCH", "edits must be an array", 400, false);
        }

        List<ProgramPatchEngine.Edit> edits = new ArrayList<>(rawEdits.size());
        try {
            for (int i = 0; i < rawEdits.size(); i++) {
                Object raw = rawEdits.get(i);
                if (!(raw instanceof Map<?, ?> edit)) {
                    throw new IllegalArgumentException("edits[" + i + "] must be an object");
                }
                Object insert = edit.get("insertText");
                if (!(insert instanceof String insertText)) {
                    throw new IllegalArgumentException("edits[" + i + "].insertText must be a string");
                }
                int startLine = requiredInt(edit.get("startLine"), "edits[" + i + "].startLine");
                int deleteLineCount = requiredInt(edit.get("deleteLineCount"), "edits[" + i + "].deleteLineCount");
                edits.add(new ProgramPatchEngine.Edit(startLine, deleteLineCount, insertText));
            }
        } catch (IllegalArgumentException invalid) {
            throw new ApiException("INVALID_PATCH", invalid.getMessage(), 400, false);
        }

        ProgramPatchEngine.Result patch;
        try {
            patch = ProgramPatchEngine.apply(currentCode, edits);
        } catch (IllegalArgumentException invalid) {
            throw new ApiException("INVALID_PATCH", invalid.getMessage(), 400, false);
        }
        if (patch.source().length() > MAX_CODE_CHARS) {
            throw new ApiException("CODE_TOO_LARGE", "Patched MLOG source exceeds maxCodeChars", 413, false);
        }

        Map<String, Object> validation = validateCode(patch.source(), processor.block.privileged);
        if (!Boolean.TRUE.equals(validation.get("valid"))) {
            return AgentJson.object(
                "accepted", false,
                "committed", false,
                "processorId", processor.id,
                "previousProgramRevision", currentRevision,
                "programRevision", sha256(patch.source()),
                "previewSource", commit ? null : patch.source(),
                "originalLineCount", patch.originalLineCount(),
                "resultingLineCount", patch.resultingLineCount(),
                "insertedLineCount", patch.insertedLineCount(),
                "deletedLineCount", patch.deletedLineCount(),
                "instructionCount", validation.get("instructionCount"),
                "diagnostics", validation.get("diagnostics")
            );
        }

        if (commit && patch.changed()) {
            Call.tileConfig(requireLocalPlayer(),processor,LogicBlock.compress(patch.source(),processor.relativeConnections()));
        }
        String finalCode = commit ? processor.code : patch.source();
        return AgentJson.object(
            "accepted", true,
            "committed", commit && patch.changed(),
            "changed", patch.changed(),
            "processorId", processor.id,
            "previousProgramRevision", currentRevision,
            "programRevision", sha256(finalCode),
            "previewSource", commit ? null : patch.source(),
            "originalLineCount", patch.originalLineCount(),
            "resultingLineCount", patch.resultingLineCount(),
            "insertedLineCount", patch.insertedLineCount(),
            "deletedLineCount", patch.deletedLineCount(),
            "instructionCount", validation.get("instructionCount"),
            "diagnostics", validation.get("diagnostics")
        );
    }

    private Map<String, Object> getProgramAst(Map<String, Object> payload) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        String currentCode = processor.code == null ? "" : processor.code;
        if (currentCode.length() > MAX_CODE_CHARS) {
            throw new ApiException("CODE_TOO_LARGE", "Processor program exceeds maxCodeChars", 413, false);
        }
        ProgramAstSupport.Program program = ProgramAstSupport.parse(currentCode, processor.block.privileged);
        Map<String, Object> result = new LinkedHashMap<>(program.toMap());
        result.put("processorId", processor.id);
        return result;
    }

    private Map<String, Object> patchProgramAst(Map<String, Object> payload) {
        LogicBlock.LogicBuild processor = requireProcessor(payload);
        String currentCode = processor.code == null ? "" : processor.code;
        String currentRevision = sha256(currentCode);
        String expectedRevision = requiredText(payload.get("expectedProgramRevision"), "expectedProgramRevision");
        if (!currentRevision.equals(expectedRevision)) {
            throw new ApiException("STALE_PROGRAM_REVISION",
                "Processor program changed since it was read", 409, false,
                AgentJson.object("expectedProgramRevision", expectedRevision,
                    "actualProgramRevision", currentRevision));
        }
        if (payload.containsKey("commit") && !(payload.get("commit") instanceof Boolean)) {
            throw new ApiException("INVALID_REQUEST", "commit must be a boolean", 400, false);
        }
        boolean commit = payload.get("commit") instanceof Boolean enabled && enabled;
        Object operationsValue = payload.get("astOperations");
        if (!(operationsValue instanceof List<?> rawOperations)) {
            throw new ApiException("INVALID_AST_PATCH", "astOperations must be an array", 400, false);
        }

        List<Map<String, Object>> astOperations = new ArrayList<>(rawOperations.size());
        for (int i = 0; i < rawOperations.size(); i++) {
            Object raw = rawOperations.get(i);
            if (!(raw instanceof Map<?, ?> values)) {
                throw new ApiException("INVALID_AST_PATCH", "astOperations[" + i + "] must be an object", 400, false);
            }
            Map<String, Object> operation = new LinkedHashMap<>();
            for (Map.Entry<?, ?> entry : values.entrySet()) {
                if (!(entry.getKey() instanceof String key)) {
                    throw new ApiException("INVALID_AST_PATCH", "AST operation keys must be strings", 400, false);
                }
                operation.put(key, entry.getValue());
            }
            astOperations.add(operation);
        }

        ProgramAstSupport.PatchResult patch;
        try {
            patch = ProgramAstSupport.apply(currentCode, astOperations, processor.block.privileged);
        } catch (IllegalArgumentException invalid) {
            throw new ApiException("INVALID_AST_PATCH", invalid.getMessage(), 400, false);
        }
        if (patch.source().length() > MAX_CODE_CHARS) {
            throw new ApiException("CODE_TOO_LARGE", "AST-patched MLOG source exceeds maxCodeChars", 413, false);
        }

        Map<String, Object> validation = validateCode(patch.source(), processor.block.privileged);
        boolean valid = Boolean.TRUE.equals(validation.get("valid"));
        if (valid && commit && patch.changed()) {
            Call.tileConfig(requireLocalPlayer(),processor,LogicBlock.compress(patch.source(),processor.relativeConnections()));
        }

        String finalCode = commit && valid ? processor.code : patch.source();
        return AgentJson.object(
            "accepted", valid,
            "committed", valid && commit && patch.changed(),
            "changed", patch.changed(),
            "processorId", processor.id,
            "astApiVersion", ProgramAstSupport.API_VERSION,
            "astOperationCount", patch.operationCount(),
            "previousProgramRevision", currentRevision,
            "programRevision", sha256(finalCode),
            "previewSource", commit ? null : patch.source(),
            "lineCount", patch.lineCount(),
            "statementCount", patch.statementCount(),
            "astDiagnostics", patch.diagnostics(),
            "instructionCount", validation.get("instructionCount"),
            "diagnostics", validation.get("diagnostics")
        );
    }

    private Map<String, Object> inspectSchematicBase64(Map<String, Object> payload) {
        Schematic schematic = decodeSchematic(payload);
        Map<String, Object> result = new LinkedHashMap<>(SchematicBase64Support.metadata(schematic));
        result.put("valid", true);
        result.put("committed", false);
        result.put("base64Sha256", SchematicBase64Support.sha256(
            SchematicBase64Support.validateEncoded(requiredText(payload.get("base64"), "base64"))));
        return result;
    }

    private Map<String, Object> importSchematicBase64(Map<String, Object> payload) {
        Schematic schematic = decodeSchematic(payload);
        if (payload.containsKey("name") && !(payload.get("name") instanceof String)) {
            throw new ApiException("INVALID_SCHEMATIC_NAME", "name must be a string", 400, false);
        }
        if (payload.containsKey("commit") && !(payload.get("commit") instanceof Boolean)) {
            throw new ApiException("INVALID_REQUEST", "commit must be a boolean", 400, false);
        }
        String requestedName = optionalText(payload.get("name")).strip();
        if (!requestedName.isEmpty()) {
            if (requestedName.length() > 100 || requestedName.chars().anyMatch(Character::isISOControl)) {
                throw new ApiException("INVALID_SCHEMATIC_NAME",
                    "Schematic name must be at most 100 characters and contain no control characters", 400, false);
            }
            schematic.tags.put("name", requestedName);
        }

        boolean commit = payload.get("commit") instanceof Boolean enabled && enabled;
        Map<String, Object> result = new LinkedHashMap<>(SchematicBase64Support.metadata(schematic));
        result.put("accepted", true);
        result.put("committed", false);
        result.put("base64Sha256", SchematicBase64Support.sha256(
            SchematicBase64Support.validateEncoded(requiredText(payload.get("base64"), "base64"))));

        if (commit) {
            String libraryFile;
            if (!Vars.headless && Vars.schematics != null) {
                Vars.schematics.add(schematic);
                if (schematic.file == null || !schematic.file.exists()) {
                    throw new ApiException("SCHEMATIC_IMPORT_FAILED",
                        "Mindustry did not persist the imported schematic to its library", 500, true);
                }
                libraryFile = schematic.file.name();
            } else {
                libraryFile = persistHeadlessSchematic(
                    SchematicBase64Support.validateEncoded(requiredText(payload.get("base64"), "base64")),
                    schematic.name());
            }
            result.put("committed", true);
            result.put("libraryFile", libraryFile);
            result.put("storage", "mindustry-schematic-directory");
        }
        return result;
    }

    private Map<String, Object> exportSchematicBase64(Map<String, Object> payload) {
        if (payload.containsKey("libraryFile") && !(payload.get("libraryFile") instanceof String)) {
            throw new ApiException("INVALID_SCHEMATIC_LIBRARY_FILE", "libraryFile must be a string", 400, false);
        }
        String libraryFile = optionalText(payload.get("libraryFile")).strip();
        if (!libraryFile.isEmpty() && (payload.containsKey("x") || payload.containsKey("y")
            || payload.containsKey("x2") || payload.containsKey("y2"))) {
            throw new ApiException("INVALID_SCHEMATIC_SELECTION",
                "Use either libraryFile or world-selection coordinates, not both", 400, false);
        }
        Schematic schematic;
        String source;
        if (!libraryFile.isEmpty()) {
            schematic = readSchematicFromLibrary(libraryFile);
            source = "library";
        } else {
            schematic = createSchematicFromWorldSelection(payload);
            source = "world-selection";
        }

        Schematics codec = schematicCodec();
        String base64 = codec.writeBase64(schematic);
        Map<String, Object> result = new LinkedHashMap<>(SchematicBase64Support.metadata(schematic));
        result.put("base64", base64);
        result.put("base64Length", base64.length());
        result.put("base64Sha256", SchematicBase64Support.sha256(base64));
        result.put("format", "mindustry-msch-base64");
        result.put("source", source);
        if (!libraryFile.isEmpty()) result.put("libraryFile", libraryFile);
        return result;
    }

    private Schematic createSchematicFromWorldSelection(Map<String, Object> payload) {
        if (Vars.world == null) {
            throw new ApiException("WORLD_UNAVAILABLE", "Mindustry world is not initialized", 503, true);
        }
        if (!Vars.headless && Vars.player == null) {
            throw new ApiException("WORLD_NOT_READY", "A playable world is required for schematic export", 409, false);
        }

        int x = requiredInt(payload.get("x"), "x");
        int y = requiredInt(payload.get("y"), "y");
        int x2 = requiredInt(payload.get("x2"), "x2");
        int y2 = requiredInt(payload.get("y2"), "y2");
        if (x < 0 || y < 0 || x2 < x || y2 < y || x2 > Short.MAX_VALUE || y2 > Short.MAX_VALUE) {
            throw new ApiException("INVALID_SCHEMATIC_SELECTION",
                "Selection coordinates must be non-negative, ordered and fit Mindustry's signed 16-bit coordinate space", 400, false);
        }
        long width = (long) x2 - x + 1L;
        long height = (long) y2 - y + 1L;
        if (width > MAX_SCHEMATIC_EXPORT_DIMENSION || height > MAX_SCHEMATIC_EXPORT_DIMENSION) {
            throw new ApiException("SCHEMATIC_SELECTION_TOO_LARGE",
                "Selection exceeds Mindustry's current maxSchematicSize", 413, false,
                AgentJson.object("maxDimension", MAX_SCHEMATIC_EXPORT_DIMENSION,
                    "requestedWidth", width, "requestedHeight", height));
        }
        if (Vars.world.width() > 0 && Vars.world.height() > 0
            && (x2 >= Vars.world.width() || y2 >= Vars.world.height())) {
            throw new ApiException("SCHEMATIC_SELECTION_OUT_OF_BOUNDS",
                "Selection extends beyond the active world", 400, false,
                AgentJson.object("worldWidth", Vars.world.width(), "worldHeight", Vars.world.height()));
        }
        return schematicCodec().create(x, y, x2, y2);
    }

    private Schematic readSchematicFromLibrary(String fileName) {
        if (Vars.schematicDirectory == null) {
            throw new ApiException("SCHEMATIC_LIBRARY_UNAVAILABLE",
                "Mindustry schematic directory is not initialized", 503, false);
        }
        if (fileName.length() > 180 || fileName.indexOf('/') >= 0 || fileName.indexOf('\\') >= 0
            || !fileName.endsWith(".msch") || fileName.chars().anyMatch(Character::isISOControl)) {
            throw new ApiException("INVALID_SCHEMATIC_LIBRARY_FILE",
                "libraryFile must be a plain .msch filename, not a path", 400, false);
        }
        try {
            Path directory = Path.of(Vars.schematicDirectory.absolutePath()).toAbsolutePath().normalize();
            Path candidate = directory.resolve(fileName).normalize();
            if (!directory.equals(candidate.getParent()) || Files.isSymbolicLink(candidate)
                || !Files.isRegularFile(candidate)) {
                throw new ApiException("SCHEMATIC_NOT_FOUND",
                    "The requested schematic file does not exist in Mindustry's schematic directory", 404, false);
            }
            return Schematics.read(new Fi(candidate.toFile()));
        } catch (ApiException known) {
            throw known;
        } catch (Exception failure) {
            throw new ApiException("SCHEMATIC_READ_FAILED",
                "Mindustry could not read the requested .msch file: " + safeMessage(failure), 400, false);
        }
    }

    private String persistHeadlessSchematic(String encoded, String schematicName) {
        if (Vars.schematicDirectory == null) {
            throw new ApiException("SCHEMATIC_LIBRARY_UNAVAILABLE",
                "Mindustry schematic directory is not initialized", 503, false);
        }
        try {
            Path directory = Path.of(Vars.schematicDirectory.absolutePath());
            Files.createDirectories(directory);
            String slug = schematicName == null ? "" : schematicName.toLowerCase(Locale.ROOT)
                .replaceAll("[^a-z0-9_-]+", "-").replaceAll("^-+|-+$", "");
            if (slug.isBlank()) slug = "schematic";
            if (slug.length() > 48) slug = slug.substring(0, 48);
            String digest = SchematicBase64Support.sha256(encoded);
            String fileName = "mlogly-" + slug + "-" + digest + ".msch";
            Path destination = directory.resolve(fileName);
            byte[] bytes = java.util.Base64.getDecoder().decode(encoded);

            if (Files.exists(destination)) {
                if (!Arrays.equals(Files.readAllBytes(destination), bytes)) {
                    throw new ApiException("SCHEMATIC_IMPORT_CONFLICT",
                        "A different schematic already uses the generated library filename", 409, false);
                }
                return fileName;
            }

            Path temporary = Files.createTempFile(directory, ".mlogly-schematic-", ".tmp");
            try {
                Files.write(temporary, bytes);
                try {
                    Files.move(temporary, destination, StandardCopyOption.ATOMIC_MOVE);
                } catch (AtomicMoveNotSupportedException unsupported) {
                    Files.move(temporary, destination);
                } catch (java.nio.file.FileAlreadyExistsException raced) {
                    if (!Arrays.equals(Files.readAllBytes(destination), bytes)) throw raced;
                }
            } finally {
                Files.deleteIfExists(temporary);
            }
            if (!Files.isRegularFile(destination) || Files.size(destination) != bytes.length) {
                throw new IOException("Atomic schematic save did not produce the expected file");
            }
            return fileName;
        } catch (ApiException known) {
            throw known;
        } catch (Exception failure) {
            throw new ApiException("SCHEMATIC_IMPORT_FAILED",
                "Could not atomically save schematic to the Mindustry library: " + safeMessage(failure), 500, true);
        }
    }

    private Schematic decodeSchematic(Map<String, Object> payload) {
        String encoded = SchematicBase64Support.validateEncoded(
            requiredText(payload.get("base64"), "base64"));
        try {
            Schematic schematic = Schematics.readBase64(encoded);
            SchematicBase64Support.metadata(schematic);
            return schematic;
        } catch (Exception invalid) {
            throw new ApiException("INVALID_SCHEMATIC_BASE64",
                "Mindustry rejected the schematic payload: " + safeMessage(invalid), 400, false);
        }
    }

    private Schematics schematicCodec() {
        if (Vars.schematics != null) return Vars.schematics;
        if (schematicCodec == null) schematicCodec = new Schematics();
        return schematicCodec;
    }

    private static void validateSchematicBase64(Map<String, Object> payload) {
        try {
            SchematicBase64Support.validateEncoded(requiredText(payload.get("base64"), "base64"));
        } catch (IllegalArgumentException invalid) {
            throw new ApiException("INVALID_SCHEMATIC_BASE64", invalid.getMessage(), 400, false);
        }
    }

    private static boolean supportedOperation(String operation) {
        return AgentOperationSchemaCatalog.isHttpOperation(operation);
    }

    private static boolean isMutation(String operation, Map<String, Object> payload) {
        return AgentOperationSchemaCatalog.isMutation(operation, payload);
    }

    private void refreshCommandSchemaHash() {
        commandSchemaHash = sha256(AgentJson.stringify(discoverCommands()));
    }

    private String commandSchemaRevision() {
        return commandSchemaHash.equals("unavailable") ? commandSchemaHash : commandSchemaHash.substring(0, 16);
    }

    private static String firstToken(String code) {
        if (code == null) return "";
        String trimmed = code.stripLeading();
        if (trimmed.isEmpty()) return "";
        int end = 0;
        while (end < trimmed.length() && !Character.isWhitespace(trimmed.charAt(end))) end++;
        return trimmed.substring(0, end).toLowerCase(Locale.ROOT);
    }

    private Response ok(String requestId, Map<String, Object> payload) {
        return new Response(200, envelope(requestId, "ok", payload, null, AgentJson.object()));
    }

    private Response partial(String requestId, Map<String, Object> payload, Map<String, Object> error) {
        return new Response(200, envelope(requestId, "partial", payload, error, AgentJson.object()));
    }

    private static Integer integerOrNull(Object value) {
        if (!(value instanceof Number number)) return null;
        double parsed = number.doubleValue();
        if (!Double.isFinite(parsed) || parsed != Math.rint(parsed)
            || parsed < Integer.MIN_VALUE || parsed > Integer.MAX_VALUE) return null;
        return (int) parsed;
    }

    private static List<String> stringList(Object value) {
        if (!(value instanceof List<?> source)) return List.of();
        List<String> result = new ArrayList<>(source.size());
        for (Object item : source) {
            if (!(item instanceof String text)) return List.of();
            result.add(text);
        }
        return List.copyOf(result);
    }

    private static Map<String, Object> stringMap(Map<?, ?> source) {
        Map<String, Object> result = new LinkedHashMap<>();
        for (Map.Entry<?, ?> entry : source.entrySet()) {
            if (entry.getKey() instanceof String key) result.put(key, entry.getValue());
        }
        return result;
    }

    private Response error(String requestId, ApiException exception) {
        return new Response(exception.httpStatus, envelope(requestId, "error", null,
            errorValue(exception.code, exception.getMessage(), exception.retryable, exception.details), AgentJson.object()));
    }

    private Map<String, Object> envelope(String requestId, String status, Map<String, Object> payload,
                                         Map<String, Object> error, Map<String, Object> extraMeta) {
        Map<String, Object> responseMeta = AgentJson.object(
            "providerId", AgentHttpServer.PROVIDER_ID,
            "gameVersion", game.displayVersion(),
            "modVersion", AgentHttpServer.PROVIDER_VERSION,
            "schemaRevision", commandSchemaRevision()
        );
        responseMeta.putAll(extraMeta);
        responseContext.remove();
        return AgentJson.object(
            "apiVersion", API_VERSION,
            "requestId", requestId,
            "status", status,
            "payload", payload,
            "error", error,
            "meta", responseMeta
        );
    }

    private static Map<String, Object> errorValue(String code, String message, boolean retryable, Map<String, Object> details) {
        Map<String, Object> value = AgentJson.object("code", code, "message", message, "retryable", retryable);
        if (details != null && !details.isEmpty()) value.put("details", details);
        return value;
    }

    private static Map<String, Object> mapOrEmpty(Object value) {
        if (value == null) return new LinkedHashMap<>();
        if (!(value instanceof Map<?, ?> source)) throw new IllegalArgumentException("Expected a JSON object");
        Map<String, Object> result = new LinkedHashMap<>();
        for (Map.Entry<?, ?> entry : source.entrySet()) {
            if (!(entry.getKey() instanceof String key)) throw new IllegalArgumentException("Object key must be a string");
            result.put(key, entry.getValue());
        }
        return result;
    }

    private static String text(Object value, String field) {
        if (!(value instanceof String string)) throw new IllegalArgumentException(field + " must be a string");
        if (string.isBlank()) throw new IllegalArgumentException(field + " must not be blank");
        return string;
    }

    private static String requiredText(Object value, String field) {
        return text(value, field);
    }

    private static String optionalText(Object value) {
        return value instanceof String string ? string : "";
    }

    private static int requiredInt(Object value, String field) {
        if (!(value instanceof Number number)) throw new IllegalArgumentException(field + " must be an integer");
        double asDouble = number.doubleValue();
        if (!Double.isFinite(asDouble) || asDouble != Math.rint(asDouble) ||
            asDouble < Integer.MIN_VALUE || asDouble > Integer.MAX_VALUE) {
            throw new IllegalArgumentException(field + " must be a 32-bit integer");
        }
        return (int) asDouble;
    }

    private static int parseId(String text, String field) {
        try {
            return Integer.parseInt(text);
        } catch (NumberFormatException invalid) {
            throw new IllegalArgumentException(field + " must contain a numeric object ID");
        }
    }

    private static long requiredLong(Object value, String field) {
        if (!(value instanceof Number number)) throw new IllegalArgumentException(field + " must be an integer");
        double asDouble = number.doubleValue();
        if (!Double.isFinite(asDouble) || asDouble != Math.rint(asDouble) ||
            asDouble < Long.MIN_VALUE || asDouble > Long.MAX_VALUE) {
            throw new IllegalArgumentException(field + " must be a 64-bit integer");
        }
        return number.longValue();
    }

    private static int boundedInt(Object value, int fallback, int minimum, int maximum, String field) {
        if (value == null) return fallback;
        int parsed = requiredInt(value, field);
        if (parsed < minimum || parsed > maximum) {
            throw new IllegalArgumentException(field + " must be between " + minimum + " and " + maximum);
        }
        return parsed;
    }

    private static String sha256(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder result = new StringBuilder(digest.length * 2);
            for (byte item : digest) result.append(String.format("%02x", item));
            return result.toString();
        } catch (Exception impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    private static String safeMessage(Throwable failure) {
        if (failure == null || failure.getMessage() == null || failure.getMessage().isBlank()) {
            return failure == null ? "Unknown failure" : failure.getClass().getSimpleName();
        }
        String message = failure.getMessage();
        return message.length() > 300 ? message.substring(0, 300) : message;
    }

    public record Response(int httpStatus, Map<String, Object> body) {
        public String json() {
            return AgentJson.stringify(body);
        }
    }

    private static final class ApiException extends RuntimeException {
        private final String code;
        private final int httpStatus;
        private final boolean retryable;
        private final Map<String, Object> details;

        private ApiException(String code, String message, int httpStatus, boolean retryable) {
            this(code, message, httpStatus, retryable, null);
        }

        private ApiException(String code, String message, int httpStatus, boolean retryable, Map<String, Object> details) {
            super(message == null || message.isBlank() ? code : message);
            this.code = code;
            this.httpStatus = httpStatus;
            this.retryable = retryable;
            this.details = details;
        }
    }
}
