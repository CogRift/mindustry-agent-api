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
        assertEquals(38, all.size());
        assertEquals(34, AgentOperationSchemaCatalog.httpOperations().size());
        assertTrue(all.keySet().containsAll(AgentOperationSchemaCatalog.httpOperations()));
        assertEquals(1, AgentOperationSchemaCatalog.VERSION);
        assertEquals(7, AgentOperationSchemaCatalog.namespaces().get("debug").size());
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
            assertTrue(descriptor.get("idempotencyKeyRequired") instanceof Boolean, entry.getKey());
            assertTrue(descriptor.get("threadAffinity") instanceof String, entry.getKey());
            assertTrue(descriptor.get("debugSessionRequired") instanceof Boolean, entry.getKey());
        }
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
}
