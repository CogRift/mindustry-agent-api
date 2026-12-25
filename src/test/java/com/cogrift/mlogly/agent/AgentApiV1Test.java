package com.cogrift.mlogly.agent;

import com.cogrift.mlogly.GameIdentity;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.*;

class AgentApiV1Test {
    private AgentApiV1 api;

    @BeforeEach
    void setUp() {
        api = new AgentApiV1(
            new GameIdentity(8, 160, 5, "official", "release", "test-commit"),
            new AgentTraceBuffer()
        );
    }

    @Test
    void eventFeedPollRunsWithoutTheMindustryGameThread() {
        long started = System.nanoTime();
        AgentApiV1.Response response = call("event.feed.poll", Map.of("limit", 8, "waitMs", 0), Map.of());
        long elapsedMs = (System.nanoTime() - started) / 1_000_000L;
        assertEquals(200, response.httpStatus());
        assertEquals("ok", response.body().get("status"));
        Map<?, ?> payload = (Map<?, ?>) response.body().get("payload");
        assertEquals(0, ((java.util.List<?>) payload.get("events")).size());
        assertTrue(elapsedMs < 250, "non-blocking event poll must not wait for or require the game thread");
    }

    @Test
    void pingAndCapabilitiesUseVersionedEnvelope() {
        AgentApiV1.Response ping = call("core.ping", Map.of(), Map.of());
        assertEquals(200, ping.httpStatus());
        assertEquals("ok", ping.body().get("status"));
        Map<?, ?> pingMeta = (Map<?, ?>) ping.body().get("meta");
        assertFalse(pingMeta.containsKey("delta"));
        assertFalse(pingMeta.containsKey("bootstrapRequired"));
        Map<?, ?> pingPayload = (Map<?, ?>) ping.body().get("payload");
        assertEquals(Boolean.TRUE, pingPayload.get("alive"));

        AgentApiV1.Response capabilities = call("core.getCapabilities", Map.of(), Map.of());
        assertEquals(200, capabilities.httpStatus());
        Map<?, ?> payload = (Map<?, ?>) capabilities.body().get("payload");
        Map<?, ?> namespaces = (Map<?, ?>) payload.get("namespaces");
        assertTrue(((java.util.List<?>) namespaces.get("processors")).contains("processors.list"));
        assertTrue(((java.util.List<?>) namespaces.get("memory")).contains("memory.writeBank"));
        assertTrue(((java.util.List<?>) namespaces.get("schematics")).contains("schematics.inspectBase64"));
        assertTrue(((java.util.List<?>) namespaces.get("schematics")).contains("schematics.importBase64"));
        assertTrue(((java.util.List<?>) namespaces.get("schematics")).contains("schematics.exportBase64"));
        assertTrue(((java.util.List<?>) namespaces.get("build")).contains("build.patchProgram"));
        assertTrue(((java.util.List<?>) namespaces.get("build")).contains("build.getProgramAst"));
        assertTrue(((java.util.List<?>) namespaces.get("build")).contains("build.patchProgramAst"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.fillArea"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.undo"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.redo"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.autodrill"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.powerRoute"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.conveyorRoute"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.schematicSearch"));
        assertTrue(((java.util.List<?>) namespaces.get("game")).contains("game.schematicPlace"));
        assertTrue(((java.util.List<?>) namespaces.get("objects")).contains("objects.getSchema"));
        Map<?, ?> patchLimits = (Map<?, ?>) payload.get("limits");
        assertEquals(256, patchLimits.get("maxProgramPatchEdits"));
        assertEquals(SchematicBase64Support.MAX_DECOMPRESSED_BYTES,
            patchLimits.get("maxSchematicDecompressedBytes"));
        Map<?, ?> objectSchemas = (Map<?, ?>) payload.get("objectSchemaRevisions");
        assertTrue(String.valueOf(objectSchemas.get("building")).startsWith("mindustry-160.5"));
        assertTrue(String.valueOf(objectSchemas.get("unit")).startsWith("mindustry-160.5"));
        assertTrue(String.valueOf(objectSchemas.get("team")).startsWith("mindustry-160.5"));
        assertTrue(String.valueOf(objectSchemas.get("content")).startsWith("mindustry-160.5"));
        assertEquals(2, payload.get("modCommandSchemaApiVersion"));
        assertEquals(1, payload.get("effectSchemaVersion"));
        Map<?, ?> limits = (Map<?, ?>) payload.get("limits");
        assertEquals(128 * 128, limits.get("maxSchematicTiles"));
        assertEquals(64, limits.get("maxSchematicExportDimension"));
        assertEquals("Mindustry v8 build 160.5", payload.get("gameVersion"));
    }

    @Test
    void capabilitiesExposeTheExecutableOperationContractCatalog() {
        AgentApiV1.Response response = call("core.getCapabilities", Map.of(), Map.of());
        assertEquals(200, response.httpStatus());
        Map<?, ?> payload = (Map<?, ?>) response.body().get("payload");
        assertEquals(AgentOperationSchemaCatalog.VERSION, payload.get("operationSchemaVersion"));
        assertEquals(AgentOperationSchemaCatalog.revision(), payload.get("operationSchemaRevision"));
        Map<?, ?> schemas = (Map<?, ?>) payload.get("operationSchemas");
        assertEquals(176, schemas.size());
        assertTrue(schemas.containsKey("core.cancelTask"));
        assertTrue(schemas.containsKey("core.getTaskStatus"));
        assertTrue(schemas.containsKey("ui.activityPanel.enable"));
        assertTrue(schemas.containsKey("ui.activityPanel.getLog"));
        assertTrue(schemas.containsKey("editor.map.new"));
        assertTrue(schemas.containsKey("editor.query.entities"));
        assertTrue(schemas.containsKey("servers.list"));
        assertTrue(schemas.containsKey("servers.setReconnectTarget"));
        assertTrue(schemas.containsKey("servers.reconnectStatus"));
        assertTrue(schemas.containsKey("admin.runCommand"));
        assertTrue(schemas.containsKey("snapshot.create"));
        assertTrue(schemas.containsKey("snapshot.ack"));
        assertTrue(schemas.containsKey("player.possess"));
        Map<?, ?> unpossessSchema = (Map<?, ?>) schemas.get("player.unpossess");
        Map<?, ?> unpossessPayload = (Map<?, ?>) unpossessSchema.get("payloadSchema");
        Map<?, ?> unpossessProperties = (Map<?, ?>) unpossessPayload.get("properties");
        assertTrue(unpossessProperties.containsKey("restoreUnitId"));
        assertEquals(java.util.List.of("playerId"), unpossessPayload.get("required"));
        assertTrue(schemas.containsKey("unit.controlMultiple"));
        assertTrue(schemas.containsKey("player.list"));
        assertTrue(schemas.containsKey("resources.core"));
        assertTrue(schemas.containsKey("chat.sendServer"));
        assertTrue(schemas.containsKey("chat.typing.set"));
        assertTrue(schemas.containsKey("chat.typing.get"));
        assertTrue(schemas.containsKey("world.place.conveyorAuto"));
        assertTrue(schemas.containsKey("world.place.confirm"));
        assertTrue(schemas.containsKey("world.edit.place"));
        assertTrue(schemas.containsKey("world.edit.selectionSaveToSchematic"));
        assertTrue(schemas.containsKey("world.query.tile"));
        assertTrue(schemas.containsKey("world.query.radar"));
        assertTrue(schemas.containsKey("display.getPixels"));
        assertTrue(schemas.containsKey("commands.validateCommand"));
        assertTrue(schemas.containsKey("build.patchProgramAst"));
        assertTrue(schemas.containsKey("debug.subscribeTrace"));
        Map<?, ?> validateSchema = (Map<?, ?>) schemas.get("commands.validateCommand");
        assertEquals("http-json", validateSchema.get("transport"));
        assertTrue(validateSchema.get("payloadSchema") instanceof Map<?, ?>);
        assertTrue(validateSchema.get("responseSchema") instanceof Map<?, ?>);
    }

    @Test
    void queryLinkDescriptorsExposePhysicalPowerAndLiquidLinkTypes() {
        for (String type : java.util.List.of("adjacent", "power", "logic", "liquid")) {
            Map<String,Object> link = AgentApiV1.queryLinkDescriptor(12, 34, "conveyor", type, null, true);
            assertEquals(12, link.get("x"));
            assertEquals(34, link.get("y"));
            assertEquals("conveyor", link.get("type"));
            assertEquals(type, link.get("linkType"));
            assertEquals(Boolean.TRUE, link.get("valid"));
            assertEquals(java.util.List.of(Map.of("x", 12, "y", 34, "type", "conveyor")), link.get("linkedTo"));
        }
    }

    @Test
    void tileQueryResponseAllowsNullHealthAndConfigForEmptyTiles() {
        AgentOperationSchemaCatalog.Validation validation = AgentOperationSchemaCatalog.validateResponse(
            "world.query.tile", AgentJson.object(
                "x", 0, "y", 0, "type", "air", "floor", "stone", "overlay", "air",
                "ore", false, "oreItem", null, "rotation", 0, "team", -1,
                "health", null, "config", null));
        assertTrue(validation.valid(), validation.diagnostics().toString());
    }

    @Test
    void validatesRequestPayloadBeforeMutationReservationOrGameThreadDispatch() {
        AgentApiV1.Response unknownCoreField = call("core.ping", AgentJson.object("typo", true), Map.of());
        assertEquals(400, unknownCoreField.httpStatus());
        assertEquals("INVALID_PAYLOAD", ((Map<?, ?>) unknownCoreField.body().get("error")).get("code"));

        AgentApiV1.Response missingMemoryTarget = call("memory.readCell",
            AgentJson.object("processorId", 42, "address", 0), Map.of());
        assertEquals(400, missingMemoryTarget.httpStatus());
        assertEquals("INVALID_PAYLOAD", ((Map<?, ?>) missingMemoryTarget.body().get("error")).get("code"));

        AgentApiV1.Response commitWithoutRevision = call("build.buildBlock",
            AgentJson.object("processorId", 42, "code", "set x 1", "commit", true), Map.of());
        assertEquals(400, commitWithoutRevision.httpStatus());
        assertEquals("INVALID_PAYLOAD", ((Map<?, ?>) commitWithoutRevision.body().get("error")).get("code"));

        AgentApiV1.Response schemaValidButGameUnavailable = call("processors.list",
            AgentJson.object("offset", 0, "limit", 1), Map.of());
        assertEquals(503, schemaValidButGameUnavailable.httpStatus());
        assertEquals("GAME_THREAD_UNAVAILABLE",
            ((Map<?, ?>) schemaValidButGameUnavailable.body().get("error")).get("code"));
    }

    @Test
    void rejectsOverlongChatMessagesWithSpecificApiErrorBeforeDispatch() {
        String tooLong = "x".repeat(AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH + 1);
        for (String operation : java.util.List.of("chat.send", "chat.sendServer")) {
            AgentApiV1.Response response = call(operation, AgentJson.object("message", tooLong), Map.of());
            assertEquals(400, response.httpStatus(), operation);
            assertEquals("error", response.body().get("status"), operation);
            Map<?, ?> error = (Map<?, ?>) response.body().get("error");
            assertEquals("CHAT_MESSAGE_TOO_LONG", error.get("code"), operation);
            assertEquals(Boolean.FALSE, error.get("retryable"), operation);
            Map<?, ?> details = (Map<?, ?>) error.get("details");
            assertEquals("message", details.get("field"), operation);
            assertEquals(AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH, details.get("maxLength"), operation);
            assertEquals(AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH + 1, details.get("actualLength"), operation);
        }
    }

    @Test
    void exposesLiveCommandDescriptorsToTheEmbeddedEditor() {
        var commands = api.commandDescriptors();

        assertFalse(commands.isEmpty());
        Map<?, ?> set = commands.stream()
            .filter(command -> "set".equals(command.get("commandId")))
            .findFirst().orElseThrow();
        assertTrue(String.valueOf(set.get("displayName")).length() > 0);
        assertTrue(String.valueOf(set.get("syntax")).startsWith("set "));
        assertTrue(set.get("arguments") instanceof java.util.List<?>);
    }

    @Test
    void rejectsUnsupportedApiVersionBeforeDispatch() {
        Map<String, Object> request = request("core.ping", Map.of(), Map.of());
        request.put("apiVersion", "2.0");
        AgentApiV1.Response response = api.handle(AgentJson.stringify(request));

        assertEquals(426, response.httpStatus());
        assertEquals("error", response.body().get("status"));
        assertEquals("UNSUPPORTED_API_VERSION", ((Map<?, ?>) response.body().get("error")).get("code"));
    }

    @Test
    void rejectsMutationsWithoutIdempotencyKey() {
        AgentApiV1.Response response = call("processors.pause",
            AgentJson.object("processorId", 42), Map.of());

        assertEquals(400, response.httpStatus());
        assertEquals("MISSING_IDEMPOTENCY_KEY", ((Map<?, ?>) response.body().get("error")).get("code"));
    }

    @Test
    void astCommitIsClassifiedAsMutationBeforeDispatch() {
        AgentApiV1.Response response = call("build.patchProgramAst",
            AgentJson.object("processorId", 42, "expectedProgramRevision", "revision",
                "astOperations", java.util.List.of(), "commit", true), Map.of());

        assertEquals(400, response.httpStatus());
        assertEquals("MISSING_IDEMPOTENCY_KEY",
            ((Map<?, ?>) response.body().get("error")).get("code"));
    }

    @Test
    void requiresLiveSessionForDebugOperations() {
        AgentApiV1.Response missing = call("debug.getTrace", Map.of(), Map.of());
        assertEquals(400, missing.httpStatus());
        assertEquals("SESSION_REQUIRED", ((Map<?, ?>) missing.body().get("error")).get("code"));

        AgentApiV1.Response unknown = call("debug.getTrace", Map.of(),
            AgentJson.object("sessionId", "not-a-session"));
        assertEquals(404, unknown.httpStatus());
        assertEquals("SESSION_NOT_FOUND", ((Map<?, ?>) unknown.body().get("error")).get("code"));
    }

    @Test
    void rejectsMalformedSchematicBase64BeforeGameThreadDispatch() {
        AgentApiV1.Response response = call("schematics.inspectBase64",
            AgentJson.object("base64", "not-a-mindustry-schematic"), Map.of());

        assertEquals(400, response.httpStatus());
        assertEquals("INVALID_SCHEMATIC_BASE64",
            ((Map<?, ?>) response.body().get("error")).get("code"));
    }

    @Test
    void requiresBase64PayloadForSchematicImport() {
        AgentApiV1.Response response = call("schematics.importBase64", Map.of(), Map.of());

        assertEquals(400, response.httpStatus());
        assertEquals("INVALID_SCHEMATIC_BASE64",
            ((Map<?, ?>) response.body().get("error")).get("code"));
    }

    @Test
    void ordinaryResponsesDoNotCarryAutomaticDeltaSnapshots() {
        AgentApiV1.Response response = call("core.ping", Map.of(), Map.of());
        Map<?, ?> meta = (Map<?, ?>) response.body().get("meta");
        assertFalse(meta.containsKey("delta"));
        assertFalse(meta.containsKey("bootstrapRequired"));
        AgentApiV1.Response error = call("core.unknown", Map.of(), Map.of());
        Map<?, ?> errorMeta = (Map<?, ?>) error.body().get("meta");
        assertFalse(errorMeta.containsKey("delta"));
        assertFalse(errorMeta.containsKey("bootstrapRequired"));
    }

    @Test
    void fullSnapshotIsExplicitAndOrdinaryResponsesDoNotAdvanceIt() {
        Map<String,Object> fullPayload = api.createSnapshot(
            Map.of("includeFull", true, "categories", java.util.List.of("messages", "blockChanges", "chat")), false);
        assertEquals(Boolean.TRUE, fullPayload.get("includeFull"));
        assertFalse(String.valueOf(fullPayload.get("snapshotId")).isBlank());
        AgentApiV1.Response next = call("core.ping", Map.of(), Map.of());
        assertEquals(200, next.httpStatus());
        Map<?, ?> meta = (Map<?, ?>) next.body().get("meta");
        assertFalse(meta.containsKey("delta"));
    }

    @Test
    void snapshotRetentionAlwaysPreservesTheNewestCursorWhenCapacityIsExceeded() {
        Map<String,Object> full = api.createSnapshot(
            Map.of("includeFull", true, "categories", java.util.List.of("messages")), false);
        String cursor = String.valueOf(full.get("snapshotId"));
        for (int i = 0; i < 250; i++) {
            Map<String,Object> next = api.createSnapshot(
                Map.of("since", cursor, "categories", java.util.List.of("messages")), false);
            cursor = String.valueOf(next.get("snapshotId"));
        }
        assertFalse(cursor.isBlank());
        String latestCursor = cursor;
        Map<String,Object> finalDelta = assertDoesNotThrow(() -> api.createSnapshot(
            Map.of("since", latestCursor, "categories", java.util.List.of("messages")), false));
        assertFalse(String.valueOf(finalDelta.get("snapshotId")).isBlank());
        assertEquals(latestCursor, finalDelta.get("since"));
    }

    @Test
    void outgoingChatIsImmediatelyAvailableInTheNextSnapshotDeltaAndTag() {
        Map<String,Object> registered = api.registerSnapshotTag(
            AgentJson.object("tag", "chat-test", "events", java.util.List.of("chat")));
        assertEquals(Boolean.TRUE, registered.get("ok"));

        Map<String,Object> full = api.createSnapshot(
            Map.of("includeFull", true, "categories", java.util.List.of("chat", "messages")), false);
        String since = String.valueOf(full.get("snapshotId"));
        String message = "immediate-chat-delta-test";
        String messageId = api.recordOutgoingChatMessage(null, message);
        assertFalse(messageId.isBlank());

        Map<String,Object> next = api.deltaMetaForResponse(
            Map.of("since", since, "tags", java.util.List.of("chat-test")));
        Map<?,?> delta = (Map<?,?>) next.get("delta");
        java.util.List<?> chat = (java.util.List<?>) delta.get("chat");
        assertEquals(1, chat.size());
        assertEquals(message, ((Map<?,?>) chat.get(0)).get("text"));
        Map<?,?> tags = (Map<?,?>) delta.get("tags");
        java.util.List<?> tagged = (java.util.List<?>) tags.get("chat-test");
        assertEquals(1, tagged.size());
        assertEquals("chat", ((Map<?,?>) tagged.get(0)).get("type"));
        assertEquals(message, ((Map<?,?>) ((Map<?,?>) tagged.get(0)).get("event")).get("text"));
    }

    @Test
    void observedBlockChangesFlowIntoSnapshotEventsAndTags() {
        api.registerSnapshotTag(AgentJson.object("tag", "blocks-test", "events", java.util.List.of("blockChanges")));
        Map<String,Object> full = api.createSnapshot(
            Map.of("includeFull", true, "categories", java.util.List.of("blockChanges")), false);
        String since = String.valueOf(full.get("snapshotId"));
        api.recordBlockChange(12, 34, "placed", null, "conveyor");

        Map<String,Object> next = api.deltaMetaForResponse(
            Map.of("since", since, "events", java.util.List.of("blockChanges"), "tags", java.util.List.of("blocks-test")));
        Map<?,?> delta = (Map<?,?>) next.get("delta");
        java.util.List<?> events = (java.util.List<?>) delta.get("events");
        java.util.List<?> blockChanges = (java.util.List<?>) delta.get("blockChanges");
        assertEquals(1, blockChanges.size());
        assertEquals("placed", ((Map<?,?>) blockChanges.get(0)).get("change"));
        assertEquals(1, events.size());
        assertEquals("blockChanges", ((Map<?,?>) events.get(0)).get("type"));
        Map<?,?> event = (Map<?,?>) ((Map<?,?>) events.get(0)).get("event");
        assertEquals("placed", event.get("change"));
        assertEquals("conveyor", event.get("newType"));
        Map<?,?> tags = (Map<?,?>) delta.get("tags");
        assertEquals(1, ((java.util.List<?>) tags.get("blocks-test")).size());
    }

    @Test
    void blockEventsNeverInventLocalActorAndCriticalBlocksReachAttentionFeed() {
        api.recordBlockChange(12, 34, "placed", null, "core-shard");
        Map<String,Object> full = api.createSnapshot(Map.of("includeFull", true,
            "categories", java.util.List.of("blockChanges", "attention", "processorNotifications")), false);
        Map<?,?> deltas = (Map<?,?>) full.get("deltas");
        java.util.List<?> blocks = (java.util.List<?>) deltas.get("blockChanges");
        Map<?,?> placed = (Map<?,?>) blocks.get(0);
        assertNull(placed.get("byPlayerId"));
        assertEquals("unknown", placed.get("byType"));
        assertEquals(Boolean.FALSE, placed.get("isLocalPlayer"));
        assertEquals(Boolean.FALSE, placed.get("isOurBlock"));
        assertEquals(-1, placed.get("teamId"));
        Map<?,?> processor = (Map<?,?>) deltas.get("processorNotifications");
        assertEquals("NOT_COLLECTED", processor.get("status"));
    }

    @Test
    void tagRegistrationUsesOnlyCanonicalSnapshotEventNames() {
        Map<String,Object> canonical = api.registerSnapshotTag(
            AgentJson.object("tag", "canonical", "events", java.util.List.of("blockChanges", "chat", "messages")));
        assertEquals(Boolean.TRUE, canonical.get("ok"));

        RuntimeException legacy = assertThrows(RuntimeException.class, () -> api.registerSnapshotTag(
            AgentJson.object("tag", "legacy", "events", java.util.List.of("chatMessage", "blockDestroyed"))));
        assertTrue(legacy.getMessage().contains("Unsupported tag event type"));
    }

    @Test
    void taskStatusAndCancellationRejectUnknownTaskIds() {
        AgentApiV1.Response status = call("core.getTaskStatus", Map.of("taskId", "missing-task"), Map.of());
        assertEquals(404, status.httpStatus());
        assertEquals("TASK_NOT_FOUND", ((Map<?, ?>) status.body().get("error")).get("code"));

        AgentApiV1.Response cancel = call("core.cancelTask", Map.of("taskId", "missing-task"), Map.of());
        assertEquals(404, cancel.httpStatus());
        assertEquals("TASK_NOT_FOUND", ((Map<?, ?>) cancel.body().get("error")).get("code"));
    }

    @Test
    void rejectsMalformedEnvelopeAndUnknownCoreOperation() {
        assertEquals(400, api.handle("{").httpStatus());
        AgentApiV1.Response response = call("core.unknown", Map.of(), Map.of());
        assertEquals(404, response.httpStatus());
        assertEquals("UNSUPPORTED_OP", ((Map<?, ?>) response.body().get("error")).get("code"));
        AgentApiV1.Response nested = call("world.query.unknown", Map.of(), Map.of());
        assertEquals(404, nested.httpStatus());
        assertEquals("UNSUPPORTED_OP", ((Map<?, ?>) nested.body().get("error")).get("code"));
    }

    private AgentApiV1.Response call(String operation, Map<String, Object> payload, Map<String, Object> meta) {
        return api.handle(AgentJson.stringify(request(operation, payload, meta)));
    }

    private Map<String, Object> request(String operation, Map<String, Object> payload, Map<String, Object> meta) {
        return AgentJson.object(
            "apiVersion", "1.0",
            "requestId", UUID.randomUUID().toString(),
            "op", operation,
            "payload", payload,
            "meta", meta
        );
    }
    @Test
    void worldInfoResponseIdentifiesSandboxAndAttackModes() {
        Map<String,Object> sandbox = AgentJson.object(
            "width",506,"height",706,"tileSize",8,"mapName","DDNS Sandbox 2.1.8",
            "mode","sandbox","modeName","Sandbox","sandbox",true,"attackMode",false,
            "pvp",false,"infiniteResources",true,"editor",false);
        AgentOperationSchemaCatalog.Validation sandboxValidation = AgentOperationSchemaCatalog.validateResponse("world.info",sandbox);
        assertTrue(sandboxValidation.valid(),sandboxValidation.diagnostics().toString());
        assertEquals("sandbox",sandbox.get("mode"));
        assertEquals(Boolean.TRUE,sandbox.get("sandbox"));
        assertEquals(Boolean.FALSE,sandbox.get("attackMode"));

        Map<String,Object> attack = AgentJson.object(
            "width",506,"height",706,"tileSize",8,"mapName","Standart ATK",
            "mode","attack","modeName","Attack","sandbox",false,"attackMode",true,
            "pvp",false,"infiniteResources",false,"editor",false);
        AgentOperationSchemaCatalog.Validation attackValidation = AgentOperationSchemaCatalog.validateResponse("world.info",attack);
        assertTrue(attackValidation.valid(),attackValidation.diagnostics().toString());
        assertEquals("attack",attack.get("mode"));
        assertEquals(Boolean.TRUE,attack.get("attackMode"));

        Map<String,Object> withoutCustomModeName = AgentJson.object(
            "width",506,"height",706,"tileSize",8,"mapName",null,
            "mode","sandbox","modeName",null,"sandbox",true,"attackMode",false,
            "pvp",false,"infiniteResources",true,"editor",false);
        AgentOperationSchemaCatalog.Validation nullableMetadataValidation =
            AgentOperationSchemaCatalog.validateResponse("world.info",withoutCustomModeName);
        assertTrue(nullableMetadataValidation.valid(),nullableMetadataValidation.diagnostics().toString());
    }

    @Test
    void selectionAndDestroyContractsDoNotImposeTileCountCaps() {
        Map<String,Object> select=(Map<String,Object>)AgentOperationSchemaCatalog.describe("world.edit.select");
        Map<?,?> selectResponse=(Map<?,?>)select.get("responseSchema");
        Map<?,?> selectProperties=(Map<?,?>)selectResponse.get("properties");
        Map<?,?> count=(Map<?,?>)selectProperties.get("count");
        assertNull(count.get("maximum"));

        Map<String,Object> destroy=(Map<String,Object>)AgentOperationSchemaCatalog.describe("world.edit.destroy");
        Map<?,?> destroyPayload=(Map<?,?>)destroy.get("payloadSchema");
        Map<?,?> destroyProperties=(Map<?,?>)destroyPayload.get("properties");
        Map<?,?> blocks=(Map<?,?>)destroyProperties.get("blocks");
        assertNull(blocks.get("maxItems"));
    }

    @Test
    void compactGameOperationsExposeStrictSchemas() {
        Map<String,Object> fill=(Map<String,Object>)AgentOperationSchemaCatalog.describe("game.fillArea");
        assertNotNull(fill);
        assertEquals("game.fillArea",fill.get("operation"));
        assertNotNull(AgentOperationSchemaCatalog.describe("game.undo"));
        assertNotNull(AgentOperationSchemaCatalog.describe("game.redo"));
        assertNotNull(AgentOperationSchemaCatalog.describe("game.autodrill"));
        assertNotNull(AgentOperationSchemaCatalog.describe("game.powerRoute"));
        assertNotNull(AgentOperationSchemaCatalog.describe("game.conveyorRoute"));
        assertNotNull(AgentOperationSchemaCatalog.describe("game.schematicSearch"));
        assertNotNull(AgentOperationSchemaCatalog.describe("game.schematicPlace"));
        assertNotNull(AgentOperationSchemaCatalog.describe("world.info"));
    }

}
