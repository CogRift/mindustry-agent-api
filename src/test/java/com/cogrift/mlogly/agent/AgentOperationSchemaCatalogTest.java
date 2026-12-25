package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.*;

class AgentOperationSchemaCatalogTest {

    @Test
    void publishesOneVersionedContractForEveryHttpAndWebSocketOperation() {
        Map<String, Object> all = AgentOperationSchemaCatalog.describeAll();
        assertEquals(176, all.size());
        assertTrue(all.containsKey("core.cancelTask"));
        assertTrue(all.containsKey("core.getTaskStatus"));
        assertTrue(all.containsKey("world.query.teamBlocks"));
        assertTrue(all.containsKey("world.query.blockCatalog"));
        assertEquals(172, AgentOperationSchemaCatalog.httpOperations().size());
        assertTrue(all.keySet().containsAll(AgentOperationSchemaCatalog.httpOperations()));
        assertEquals(1, AgentOperationSchemaCatalog.VERSION);
        assertEquals(7, AgentOperationSchemaCatalog.namespaces().get("debug").size());
        assertEquals(36, AgentOperationSchemaCatalog.namespaces().get("world").size());
        assertEquals(4, AgentOperationSchemaCatalog.namespaces().get("config").size());
        assertEquals(2, AgentOperationSchemaCatalog.namespaces().get("display").size());
        assertNotNull(AgentOperationSchemaCatalog.revision());
        assertEquals(16, AgentOperationSchemaCatalog.revision().length());

        for (Map.Entry<String, Object> entry : all.entrySet()) {
            assertTrue(entry.getValue() instanceof Map<?, ?>, entry.getKey());
            Map<?, ?> descriptor = (Map<?, ?>) entry.getValue();
            assertEquals(entry.getKey(), descriptor.get("operation"));
            assertTrue(Set.of("http-json", "websocket").contains(descriptor.get("transport").toString()));
            assertTrue(descriptor.get("payloadSchema") instanceof Map<?, ?>, entry.getKey());
            assertTrue(descriptor.get("responseSchema") instanceof Map<?, ?>, entry.getKey());
            assertTrue(descriptor.get("mutability") instanceof String, entry.getKey());
            assertTrue(Set.of("read", "write", "privileged", "admin").contains(descriptor.get("permissionLevel")), entry.getKey());
            assertTrue(descriptor.get("idempotencyKeyRequired") instanceof Boolean, entry.getKey());
            assertTrue(descriptor.get("threadAffinity") instanceof String, entry.getKey());
            assertTrue(descriptor.get("debugSessionRequired") instanceof Boolean, entry.getKey());
        }
    }

    @Test
    void validatesWorldEditPreviewAndCommitContracts() {
        Map<String,Object> place = Map.of("blocks", List.of(Map.of("x", 1, "y", 2, "type", "conveyor")), "preview", true);
        assertTrue(valid("world.edit.place", place));
        assertFalse(valid("world.edit.place", Map.of()));
        assertTrue(valid("world.edit.commit", Map.of("previewId", "preview-1", "confirm", true)));
        assertFalse(valid("world.edit.commit", Map.of("previewId", "preview-1", "confirm", false)));
        assertTrue(valid("world.edit.destroy", Map.of("blocks", List.of(Map.of("x", 1, "y", 2)), "mode", "batch", "preview", true)));
        assertTrue(valid("world.edit.destroy", Map.of("rect", Map.of("x1", 1, "y1", 2, "x2", 12, "y2", 8), "preview", true)));
        assertTrue(valid("world.edit.destroy", Map.of("line", Map.of("x1", 1, "y1", 2, "x2", 12, "y2", 8), "preview", true)));
        assertTrue(valid("world.edit.destroy", Map.of("blocks", List.of(Map.of("x", 1, "y", 2)), "preview", true)));
        assertTrue(valid("world.edit.modify", Map.of("blocks", List.of(Map.of("x", 1, "y", 2, "rotation", 1)), "preview", true)));
        assertTrue(valid("world.edit.selectionInfo", Map.of("selectionId", "selection-1", "limit", 50)));
        assertTrue(valid("config.set", Map.of("x", 1, "y", 2, "config", "copper")));
        assertTrue(valid("config.setBatch", Map.of("blocks", List.of(Map.of("x", 1, "y", 2, "config", "copper")), "preview", true)));
    }

    @Test
    void validatesHighLevelPlacementPreviewContracts() {
        assertTrue(valid("world.place.line", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 5, "y", 1), "type", "conveyor")));
        assertTrue(valid("world.place.conveyorAuto", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 5, "y", 1), "type", "conveyor", "preview", true)));
        assertFalse(valid("world.place.conveyorAuto", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 5, "y", 1), "type", "conveyor")));
        assertTrue(valid("world.place.line", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 1, "y", 1), "type", "conveyor")));
        assertTrue(valid("world.place.line", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 1, "y", 1), "type", "conveyor", "preview", false)));
        assertTrue(valid("world.place.square", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 2, "y", 2), "type", "conveyor", "preview", true)));
        assertTrue(valid("world.place.square", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 2, "y", 2), "type", "conveyor")));
        assertTrue(valid("world.place.circle", Map.of("center", Map.of("x", 1, "y", 1), "radius", 2, "type", "conveyor", "preview", true)));
        assertTrue(valid("world.place.circle", Map.of("center", Map.of("x", 1, "y", 1), "radius", 2, "type", "conveyor")));
        assertFalse(valid("world.place.powerConnect", Map.of("nodeBlock", Map.of("x", 1, "y", 1), "targets", List.of(Map.of("x", 2, "y", 2)))));
        assertTrue(valid("world.place.powerConnect", Map.of("nodeBlock", Map.of("x", 1, "y", 1), "targets", List.of(Map.of("x", 2, "y", 2)), "preview", true)));
        assertFalse(valid("world.place.connect", Map.of("a", Map.of("x", 1, "y", 1), "b", Map.of("x", 2, "y", 2), "mode", "power")));
        assertTrue(valid("world.place.connect", Map.of("a", Map.of("x", 1, "y", 1), "b", Map.of("x", 2, "y", 2), "mode", "power", "preview", true)));
        assertTrue(valid("world.place.connect", Map.of("a", Map.of("x", 1, "y", 1), "b", Map.of("x", 2, "y", 2), "mode", "conveyor", "preview", true)));
        assertFalse(valid("world.place.bridge", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 3, "y", 1), "type", "bridge-conveyor")));
        assertTrue(valid("world.place.bridge", Map.of("start", Map.of("x", 1, "y", 1), "end", Map.of("x", 3, "y", 1), "type", "bridge-conveyor", "preview", true)));
        assertFalse(valid("world.place.setDirection", Map.of("blocks", List.of(Map.of("x", 1, "y", 1)), "direction", 1)));
        assertTrue(valid("world.place.confirm", Map.of("previewId", "preview-1", "confirm", true)));
        assertFalse(valid("world.place.confirm", Map.of("previewId", "preview-1", "confirm", false)));
    }

    @Test
    void validatesPlayerResourceAndChatContracts() {
        assertTrue(valid("player.list", Map.of()));
        assertTrue(valid("player.list", Map.of("team", 1)));
        assertTrue(valid("player.get", Map.of("id", 0)));
        assertFalse(valid("player.get", Map.of()));
        Map<?, ?> playerGet = (Map<?, ?>) AgentOperationSchemaCatalog.describe("player.get");
        Map<?, ?> playerGetResponse = (Map<?, ?>) playerGet.get("responseSchema");
        assertTrue(((Map<?, ?>) playerGetResponse.get("properties")).containsKey("movementTargetPlayerId"));
        assertTrue(valid("player.moveTo", Map.of("playerId", 1, "mode", "to", "target", Map.of("x", 10, "y", 20))));
        assertTrue(valid("player.moveTo", Map.of("playerId", 1, "mode", "to", "target", Map.of("kind", "tile", "x", 370, "y", 537))));
        assertTrue(valid("player.moveTo", Map.of("playerId", 1, "mode", "to", "target", Map.of("kind", "player", "id", 27943506))));
        Map<?, ?> moveTo = (Map<?, ?>) AgentOperationSchemaCatalog.describe("player.moveTo");
        Map<?, ?> moveResponse = (Map<?, ?>) moveTo.get("responseSchema");
        assertTrue(((Map<?, ?>) moveResponse.get("properties")).containsKey("targetPlayerId"));
        assertTrue(valid("player.moveTo", Map.of("playerId", 1, "mode", "by", "target", Map.of("x", -10, "y", 2))));
        assertTrue(valid("player.moveTo", Map.of("playerId", 1, "mode", "by", "target", Map.of("x", 1.5, "y", -2.5))));
        assertTrue(valid("player.moveTo", Map.of("playerId", 1, "mode", "to", "target", Map.of("x", -10, "y", -20))));
        assertTrue(valid("resources.block", Map.of("x", 1, "y", 2, "mode", "both")));
        assertFalse(valid("resources.block", Map.of("x", 1, "y", 2, "mode", "invalid")));
        assertTrue(valid("resources.core", Map.of()));
        assertTrue(valid("resources.core", Map.of("teamId", 1)));
        assertTrue(valid("resources.all", Map.of()));
        assertTrue(valid("chat.send", Map.of("message", "test", "team", true)));
        assertTrue(valid("chat.send", Map.of("message", "private", "playerId", 0)));
        assertTrue(valid("chat.send", Map.of("message", "x".repeat(AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH))));
        assertFalse(valid("chat.send", Map.of("message", "x".repeat(AgentOperationSchemaCatalog.MAX_CHAT_MESSAGE_LENGTH + 1))));
        assertTrue(valid("chat.messages", Map.of("since", 0, "limit", 10)));
        assertFalse(valid("chat.messages", Map.of("limit", 501)));
        assertTrue(valid("chat.sendServer", Map.of("message", "test")));
        assertFalse(valid("chat.sendServer", Map.of()));
        assertTrue(valid("chat.typing.set", Map.of("typing", true)));
        assertTrue(valid("chat.typing.set", Map.of("typing", true, "durationMs", 1500)));
        assertFalse(valid("chat.typing.set", Map.of("typing", true, "durationMs", 100)));
        assertTrue(valid("chat.typing.get", Map.of()));
    }

    @Test
    void validatesUnitPossessionAndControlContracts() {
        assertTrue(valid("player.possess", Map.of("playerId", 1, "target", "unit", "targetId", 2)));
        assertTrue(valid("player.possess", Map.of("playerId", 1, "target", "turret", "targetPos", Map.of("x", 5, "y", 7))));
        assertTrue(valid("player.possess", Map.of("playerId", 1, "target", "block", "targetPos", Map.of("x", 5, "y", 7))));
        assertTrue(valid("unit.list", Map.of("team", 1, "radius", 32)));
        assertTrue(valid("unit.command", Map.of("ids", List.of(1, 2), "command", "move", "target", Map.of("x", 5, "y", 7))));
        assertTrue(valid("unit.command", Map.of("ids", List.of(1), "command", "move", "target", Map.of("kind", "player", "id", 7))));
        assertTrue(valid("unit.command", Map.of("ids", List.of(1), "command", "move", "target", Map.of("kind", "nearestBlock", "block", "copper-wall", "radius", 24))));
        Map<String, Object> radarTarget = Map.of("origin", Map.of("kind", "nearestBlock", "block", "copper-wall", "radius", 24), "radius", 20);
        assertTrue(valid("world.query.radar", radarTarget), () -> AgentOperationSchemaCatalog.validatePayload("world.query.radar", radarTarget).diagnostics().toString());
        assertTrue(valid("world.query.radar", Map.of("origin", Map.of("kind", "player", "name", "Owner"), "radius", 20)));
        assertTrue(valid("unit.control", Map.of("id", 1, "action", "shoot")));
        assertTrue(valid("unit.controlMultiple", Map.of("ids", List.of(1), "action", "stop", "params", Map.of())));
    }

    @Test
    void validatesSnapshotCategoryAndAcknowledgementContracts() {
        assertTrue(valid("snapshot.create", Map.of("categories", List.of("messages", "blockChanges", "displays"), "maxBlocks", 100)));
        assertTrue(valid("snapshot.create", Map.of("categories", List.of("messages", "blockChanges"), "maxBlocks", Integer.MAX_VALUE, "maxMessages", Integer.MAX_VALUE)));
        assertTrue(valid("snapshot.create", Map.of("includeFull", true)));
        assertTrue(valid("snapshot.create", Map.of("since", "snap-1", "categories", List.of("chat"))));
        assertTrue(valid("tags.register", Map.of("tag", "factory", "events", List.of("blockChanges"))));
        assertTrue(valid("tags.list", Map.of()));
        assertTrue(valid("tags.remove", Map.of("tag", "factory")));
        assertTrue(valid("snapshot.playerChanges", Map.of("snapshotId", "snap-1", "playerId", 7)));
        assertTrue(valid("snapshot.ack", Map.of("snapshotId", "snap-1")));
        assertTrue(valid("snapshot.attentionDetail", Map.of("snapshotId", "snap-1", "category", "attention")));
    }

    @Test
    void validatesServerAndAdminContracts() {
        assertTrue(valid("servers.list", Map.of()));
        assertTrue(AgentOperationSchemaCatalog.validateResponse("servers.list", Map.of("servers", List.of(), "catalogReady", false)).valid());
        assertFalse(AgentOperationSchemaCatalog.validateResponse("servers.list", Map.of("servers", List.of())).valid());
        assertTrue(valid("servers.join", Map.of("id", "remote-1")));
        assertTrue(valid("servers.setReconnectTarget", Map.of("id", "31.76.108.228:6001")));
        assertTrue(valid("servers.setReconnectTarget", Map.of("id", "example.org", "enabled", false)));
        assertTrue(AgentOperationSchemaCatalog.validateResponse("servers.reconnectStatus",
            Map.of("enabled", true, "target", "example.org:6567", "connected", false,
                "connecting", true, "attempts", 2, "nextRetryMs", 3000)).valid());
        assertTrue(valid("admin.kick", Map.of("playerId", 4, "reason", "test")));
        assertTrue(valid("admin.ban", Map.of("ip", "127.0.0.1")));
        assertTrue(valid("admin.runCommand", Map.of("command", "status")));
        assertTrue(valid("admin.save", Map.of()));
    }

    @Test
    void validatesEditorContracts() {
        assertTrue(valid("editor.map.new", Map.of("width", 100, "height", 100)));
        assertTrue(valid("editor.tool.brush", Map.of("type", "stone", "radius", 3, "mode", "paint")));
        assertTrue(valid("editor.query.entities", Map.of("start", Map.of("x", 0, "y", 0), "end", Map.of("x", 10, "y", 10))));
    }

    @Test
    void validatesActivityPanelContracts() {
        assertTrue(valid("ui.activityPanel.enable", Map.of()));
        assertTrue(valid("ui.activityPanel.status", Map.of()));
        assertTrue(valid("ui.activityPanel.getLog", Map.of("limit", 20)));
        assertTrue(valid("ui.activityPanel.clear", Map.of()));
    }

    @Test
    void validatesRequiredTypesUnknownPropertiesAndNumericBounds() {
        assertTrue(valid("core.ping", Map.of()));
        assertFalse(valid("core.ping", Map.of("typo", true)));

        assertTrue(valid("processors.list", Map.of("offset", 0, "limit", 1000)));
        assertFalse(valid("processors.list", Map.of("offset", -1)));
        assertFalse(valid("processors.list", Map.of("limit", 1001)));
        assertFalse(valid("processors.getState", Map.of()));
        assertFalse(valid("processors.getState", Map.of("processorId", "7")));

        assertTrue(valid("commands.validateCommand", Map.of("code", "set result 1")));
        assertTrue(valid("commands.validateCommand", Map.of("command", "op add x 1 2", "processorId", 42)));
        assertFalse(valid("commands.validateCommand", Map.of("processorId", 42)));
        assertFalse(valid("commands.validateCommand", Map.of("code", "set x 1", "extra", true)));
    }

    @Test
    void validatesMemoryTargetAlternativesAndCapacityBounds() {
        assertTrue(valid("memory.readCell",
            Map.of("processorId", 7, "memoryId", 9, "address", 63)));
        assertTrue(valid("memory.readCell",
            Map.of("processorId", 7, "linkName", "cell", "address", 0)));
        assertFalse(valid("memory.readCell", Map.of("processorId", 7, "address", 0)));
        assertFalse(valid("memory.readCell",
            Map.of("processorId", 7, "memoryId", 9, "address", 64)));
        assertTrue(valid("memory.readBank",
            Map.of("processorId", 7, "linkName", "bank", "address", 511)));
        assertFalse(valid("memory.readBank",
            Map.of("processorId", 7, "linkName", "bank", "address", 512)));
        assertTrue(valid("memory.writeBank",
            Map.of("processorId", 7, "memoryId", 9, "address", 511, "value", 3.5)));
        assertFalse(valid("memory.writeCell",
            Map.of("processorId", 7, "memoryId", 9, "address", 0)));
    }

    @Test
    void requiresOptimisticRevisionWhenProgramCommitIsRequested() {
        assertTrue(valid("build.buildBlock",
            Map.of("processorId", 1, "code", "set x 1")));
        assertTrue(valid("build.buildBlock",
            Map.of("processorId", 1, "code", "set x 1", "commit", false)));
        assertFalse(valid("build.buildBlock",
            Map.of("processorId", 1, "code", "set x 1", "commit", true)));
        assertTrue(valid("build.buildBlock",
            Map.of("processorId", 1, "code", "set x 1", "commit", true, "expectedProgramRevision", "abc")));

        assertTrue(valid("build.patchProgram", Map.of(
            "processorId", 1, "expectedProgramRevision", "abc",
            "edits", List.of(Map.of("startLine", 0, "deleteLineCount", 1, "insertText", "set x 2")))));
        assertFalse(valid("build.patchProgram", Map.of(
            "processorId", 1, "expectedProgramRevision", "abc",
            "edits", List.of(Map.of("startLine", -1, "deleteLineCount", 1, "insertText", "set x 2")))));
    }

    @Test
    void validatesBuilderPlanOperations() {
        assertTrue(valid("build.plan.get", Map.of()));
        assertTrue(valid("build.plan.pause", Map.of()));
        assertTrue(valid("build.plan.resume", Map.of()));
        assertTrue(valid("build.plan.clear", Map.of()));
        assertTrue(valid("build.plan.edit", Map.of("index", 0, "mode", "break")));
        assertTrue(valid("build.plan.edit", Map.of("index", 2, "mode", "place",
            "x", 10, "y", 11, "type", "conveyor", "rotation", 1, "config", 42)));
        assertFalse(valid("build.plan.edit", Map.of("mode", "place")));
        assertFalse(valid("build.plan.edit", Map.of("index", -1, "mode", "break")));
        assertFalse(valid("build.plan.edit", Map.of("index", 0, "mode", "invalid")));
        assertFalse(valid("build.plan.edit", Map.of("index", 0, "mode", "place", "rotation", 4)));
    }

    @Test
    void astOperationOneOfUsesDiscriminatorAndRejectsCrossVariantFields() {
        Map<String, Object> base = Map.of(
            "processorId", 1,
            "expectedProgramRevision", "revision-1");

        for (Map<String, ?> operation : List.of(
            Map.of("type", "replace", "nodeId", "n1", "source", "set x 1"),
            Map.of("type", "delete", "nodeId", "n1"),
            Map.of("type", "insertBefore", "nodeId", "n1", "source", "set x 1"),
            Map.of("type", "insertAfter", "nodeId", "n1", "source", "set x 1"),
            Map.of("type", "setArgument", "nodeId", "n1", "argument", "to", "value", "x")
        )) {
            assertTrue(valid("build.patchProgramAst",
                Map.of("processorId", 1, "expectedProgramRevision", "revision-1",
                    "astOperations", List.of(new java.util.LinkedHashMap<>(operation)))), operation.toString());
        }

        assertFalse(valid("build.patchProgramAst", Map.of(
            "processorId", 1, "expectedProgramRevision", "revision-1",
            "astOperations", List.of(Map.of("type", "replace", "nodeId", "n1")))));
        assertFalse(valid("build.patchProgramAst", Map.of(
            "processorId", 1, "expectedProgramRevision", "revision-1",
            "astOperations", List.of(Map.of("type", "replace", "nodeId", "n1", "source", "set x 1",
                "argument", "to")))));
        // Duplicate node targets are a semantic patch constraint, not a JSON shape error.
        assertTrue(valid("build.patchProgramAst", Map.of(
            "processorId", 1, "expectedProgramRevision", "revision-1",
            "astOperations", List.of(Map.of("type", "replace", "nodeId", "n1", "source", "set x 1"),
                Map.of("type", "delete", "nodeId", "n1")))));
    }

    @Test
    void validatesSchematicLibraryAndWorldSelectionAlternatives() {
        assertTrue(valid("schematics.inspectBase64", Map.of("base64", "bXNjaA==")));
        assertFalse(valid("schematics.inspectBase64", Map.of()));
        assertTrue(valid("schematics.importBase64", Map.of("base64", "bXNjaA==", "commit", false)));
        assertTrue(valid("schematics.exportBase64", Map.of("libraryFile", "one.msch")));
        assertTrue(valid("schematics.exportBase64", Map.of("x", 0, "y", 0, "x2", 7, "y2", 7)));
        assertFalse(valid("schematics.exportBase64", Map.of("x", 0, "y", 0)));
        assertFalse(valid("schematics.exportBase64",
            Map.of("libraryFile", "one.msch", "x", 0, "y", 0, "x2", 7, "y2", 7)));
        assertFalse(valid("schematics.exportBase64", Map.of("libraryFile", "one.msch", "x", 0)));
    }

    @Test
    void mutationPolicyIsDerivedFromThePublishedOperationContract() {
        assertTrue(AgentOperationSchemaCatalog.isMutation("processors.setVar", Map.of()));
        assertTrue(AgentOperationSchemaCatalog.isMutation("memory.writeCell", Map.of()));
        assertTrue(AgentOperationSchemaCatalog.isMutation("objects.setState", Map.of()));
        assertTrue(AgentOperationSchemaCatalog.isMutation("build.buildBlock", Map.of("commit", true)));
        assertFalse(AgentOperationSchemaCatalog.isMutation("build.buildBlock", Map.of("commit", false)));
        assertTrue(AgentOperationSchemaCatalog.isMutation("schematics.importBase64", Map.of("commit", true)));
        assertFalse(AgentOperationSchemaCatalog.isMutation("schematics.importBase64", Map.of()));
        assertFalse(AgentOperationSchemaCatalog.isMutation("commands.validateCommand", Map.of()));
        assertFalse(AgentOperationSchemaCatalog.isMutation("unknown.operation", Map.of()));

        Map<?, ?> build = (Map<?, ?>) AgentOperationSchemaCatalog.describe("build.buildBlock");
        assertEquals("whenCommitTrue", build.get("mutability"));
        assertTrue(Boolean.TRUE.equals(build.get("idempotencyKeyRequired")));
        Map<?, ?> state = (Map<?, ?>) AgentOperationSchemaCatalog.describe("processors.setVar");
        assertEquals("always", state.get("idempotencyCondition"));
    }

    @Test
    void websocketOperationsAreDescribedButNotAcceptedOnHttpTransport() {
        assertTrue(AgentOperationSchemaCatalog.contains("debug.subscribeTrace"));
        assertFalse(AgentOperationSchemaCatalog.isHttpOperation("debug.subscribeTrace"));
        assertTrue(AgentOperationSchemaCatalog.isHttpOperation("debug.getTrace"));
        assertTrue(AgentOperationSchemaCatalog.namespaces().get("debug").contains("debug.unsubscribeState"));
    }

    private static boolean valid(String operation, Map<String, ?> payload) {
        Map<String, Object> copy = new java.util.LinkedHashMap<>();
        payload.forEach(copy::put);
        return AgentOperationSchemaCatalog.validatePayload(operation, copy).valid();
    }
    @Test
    void snapshotCreateIsReadOnlyAndNeverReservesIdempotency() {
        assertFalse(AgentOperationSchemaCatalog.isMutation("snapshot.create", Map.of("includeFull", true)));
        assertFalse(AgentOperationSchemaCatalog.isMutation("world.query.blocksInRadius", Map.of("x", 1, "y", 1, "radius", 20)));
        assertTrue(AgentOperationSchemaCatalog.isMutation("snapshot.ack", Map.of("snapshotId", "s1")));
    }

}
