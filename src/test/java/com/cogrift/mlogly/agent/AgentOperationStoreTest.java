package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

class AgentOperationStoreTest {
    @Test
    void replaysIdenticalMutationAndPreservesNullValues() {
        AgentOperationStore store = new AgentOperationStore();
        AgentOperationStore.Begin first = store.begin("key-1", "request-1", "memory.writeCell", "fingerprint");
        assertTrue(first.created());
        assertFalse(first.conflict());

        first.operation().complete(AgentJson.object("written", true, "oldValue", null, "newValue", 4));
        AgentOperationStore.Begin replay = store.begin("key-1", "request-2", "memory.writeCell", "fingerprint");

        assertFalse(replay.created());
        assertFalse(replay.conflict());
        assertEquals("COMPLETED", replay.operation().state());
        assertNull(replay.operation().payload());
        assertEquals(64, replay.operation().responseHash().length());
    }

    @Test
    void rejectsKeyReuseWithDifferentPayloadOrOperation() {
        AgentOperationStore store = new AgentOperationStore();
        store.begin("key-1", "request-1", "processors.pause", "fingerprint-a");

        assertTrue(store.begin("key-1", "request-2", "processors.pause", "fingerprint-b").conflict());
        assertTrue(store.begin("key-2", "request-1", "processors.pause", "fingerprint-a").conflict());
    }

    @Test
    void exposesRunningAndFailedOperationStatus() {
        AgentOperationStore store = new AgentOperationStore();
        AgentOperationStore.Operation operation =
            store.begin("key-1", "request-1", "processors.stop", "fingerprint").operation();

        assertEquals("RUNNING", store.find("request-1").state());
        operation.fail(AgentJson.object("code", "FAILED"));
        assertEquals("FAILED", store.find("key-1").state());
        assertEquals("FAILED", store.find("request-1").status().get("state"));
    }
    @Test
    void ambiguousClientTimeoutCanBeResolvedWithoutReexecutingMutation() {
        AgentOperationStore store = new AgentOperationStore();
        AgentOperationStore.Operation dispatched = store.begin(
            "timeout-key", "request-timeout", "processors.pause", "fingerprint").operation();

        // Simulate the HTTP caller timing out while the game-thread mutation is still running.
        assertEquals("RUNNING", store.find("request-timeout").state());
        AgentOperationStore.Begin retry = store.begin(
            "timeout-key", "request-retry", "processors.pause", "fingerprint");
        assertFalse(retry.created());
        assertSame(dispatched, retry.operation());
        assertEquals("RUNNING", retry.operation().state());

        // The original dispatched operation eventually reports its outcome.
        dispatched.complete(AgentJson.object("paused", true));
        AgentOperationStore.Begin resolved = store.begin(
            "timeout-key", "request-replay", "processors.pause", "fingerprint");
        assertFalse(resolved.created());
        assertEquals("COMPLETED", resolved.operation().state());
        assertEquals(64, resolved.operation().responseHash().length());
    }

    @Test
    void persistsCompletedMutationAcrossProviderRestart(@TempDir Path directory) {
        Path journal = directory.resolve("operation-journal.json");
        AgentOperationStore first = new AgentOperationStore(journal);
        AgentOperationStore.Operation operation = first.begin(
            "durable-key", "request-before-restart", "memory.writeCell", "same-fingerprint").operation();
        operation.complete(AgentJson.object("written", true, "oldValue", null, "newValue", 19,
            "metadata", AgentJson.object("bank", 2)));

        AgentOperationStore restarted = new AgentOperationStore(journal);
        AgentOperationStore.Operation restored = restarted.find("durable-key");
        assertNotNull(restored);
        assertEquals("COMPLETED", restored.state());
        assertNull(restored.payload());
        assertEquals(64, restored.responseHash().length());

        AgentOperationStore.Begin replay = restarted.begin(
            "durable-key", "new-request-id", "memory.writeCell", "same-fingerprint");
        assertFalse(replay.created());
        assertFalse(replay.conflict());
        assertEquals("COMPLETED", replay.operation().state());
        assertEquals(Boolean.TRUE, restarted.status().get("durable"));
    }

    @Test
    void recoversRunningMutationAsAbortedAndNeverReplaysIt(@TempDir Path directory) {
        Path journal = directory.resolve("operation-journal.json");
        AgentOperationStore first = new AgentOperationStore(journal);
        first.begin("pending-key", "request-pending", "processors.pause", "fingerprint");

        AgentOperationStore restarted = new AgentOperationStore(journal);
        AgentOperationStore.Operation restored = restarted.find("pending-key");
        assertNotNull(restored);
        assertEquals("ABORTED", restored.state());
        assertEquals("PROVIDER_RESTARTED", restored.error().get("code"));

        AgentOperationStore.Begin replay = restarted.begin(
            "pending-key", "retry-request", "processors.pause", "fingerprint");
        assertFalse(replay.created());
        assertEquals("ABORTED", replay.operation().state());
        assertEquals("ABORTED", restarted.find("request-pending").state());
    }

    @Test
    void refusesNewMutationWhenTheBoundedJournalIsFull(@TempDir Path directory) {
        AgentOperationStore store = new AgentOperationStore(directory.resolve("operation-journal.json"), 4);
        for (int i = 0; i < 4; i++) {
            store.begin("key-" + i, "request-" + i, "processors.pause", "fingerprint-" + i);
        }
        assertThrows(IllegalStateException.class,
            () -> store.begin("overflow", "request-overflow", "processors.pause", "fingerprint-overflow"));
        assertEquals(4, store.status().get("activeOperations"));
        assertEquals(4, store.status().get("maxOperations"));
    }

    @Test
    void persistsFailedOutcomeAndRejectsCorruptJournal(@TempDir Path directory) throws IOException {
        Path journal = directory.resolve("operation-journal.json");
        AgentOperationStore first = new AgentOperationStore(journal);
        first.begin("failed-key", "request-failed", "processors.stop", "fingerprint")
            .operation().fail(AgentJson.object("code", "FAILED", "retryable", false));
        AgentOperationStore restarted = new AgentOperationStore(journal);
        assertEquals("FAILED", restarted.find("failed-key").state());
        assertEquals("FAILED", restarted.find("failed-key").error().get("code"));

        Path corrupt = directory.resolve("corrupt.json");
        Files.writeString(corrupt, "{not-json");
        assertThrows(IllegalStateException.class, () -> new AgentOperationStore(corrupt));
    }


    @Test
    void completedResponsesAreNotPersistedAndJournalReportsSize(@TempDir Path directory) throws IOException {
        Path journal = directory.resolve("operation-journal.json");
        AgentOperationStore store = new AgentOperationStore(journal);
        store.begin("large-key", "large-request", "processors.pause", "fp")
            .operation().complete(AgentJson.object("large", "x".repeat(500_000)));
        String persisted = Files.readString(journal);
        assertFalse(persisted.contains("x".repeat(1000)));
        assertTrue(persisted.contains("responseHash"));
        assertEquals(Files.size(journal), ((Number) store.status().get("sizeBytes")).longValue());
        assertEquals(32 * 1024 * 1024, ((Number) store.status().get("maxBytes")).longValue());
    }

    @Test
    void migrationPreservesLegacyTerminalAndPendingMutationsAndHashesLegacyResponses(@TempDir Path directory) throws IOException {
        Path journal = directory.resolve("operation-journal.json");
        long old = System.currentTimeMillis() - 60 * 60 * 1000L;
        long expires = System.currentTimeMillis() + 60 * 60 * 1000L;
        Map<String, Object> legacyCompleted = AgentJson.object(
            "idempotencyKey", "legacy-completed-key", "operationId", "legacy-completed-id",
            "operationName", "processors.pause", "fingerprint", "a".repeat(64),
            "expiresAt", expires, "updatedAt", old, "state", "COMPLETED",
            "payload", AgentJson.object("paused", true, "large", "z".repeat(100_000)), "error", null);
        Map<String, Object> legacyFailed = AgentJson.object(
            "idempotencyKey", "legacy-failed-key", "operationId", "legacy-failed-id",
            "operationName", "processors.resume", "fingerprint", "b".repeat(64),
            "expiresAt", expires, "updatedAt", old, "state", "FAILED",
            "payload", null, "error", AgentJson.object("code", "FAILED"));
        Map<String, Object> legacyRunning = AgentJson.object(
            "idempotencyKey", "legacy-running-key", "operationId", "legacy-running-id",
            "operationName", "processors.stop", "fingerprint", "c".repeat(64),
            "expiresAt", expires, "updatedAt", old, "state", "RUNNING", "payload", null, "error", null);
        Map<String, Object> legacyRead = AgentJson.object(
            "idempotencyKey", "legacy-read-key", "operationId", "legacy-read-id",
            "operationName", "snapshot.create", "fingerprint", "d".repeat(64),
            "expiresAt", expires, "updatedAt", old, "state", "COMPLETED",
            "payload", AgentJson.object("snapshotId", "legacy-snapshot"), "error", null);
        Map<String, Object> legacyExpired = AgentJson.object(
            "idempotencyKey", "legacy-expired-key", "operationId", "legacy-expired-id",
            "operationName", "processors.pause", "fingerprint", "e".repeat(64),
            "expiresAt", old, "updatedAt", old, "state", "FAILED", "payload", null,
            "error", AgentJson.object("code", "EXPIRED"));
        Files.writeString(journal, AgentJson.stringify(AgentJson.object("version", 1,
            "operations", List.of(legacyCompleted, legacyFailed, legacyRunning, legacyRead, legacyExpired))));

        AgentOperationStore migrated = new AgentOperationStore(journal);
        assertEquals("COMPLETED", migrated.find("legacy-completed-id").state());
        assertNull(migrated.find("legacy-completed-id").payload());
        assertEquals(64, migrated.find("legacy-completed-id").responseHash().length());
        assertEquals("FAILED", migrated.find("legacy-failed-id").state());
        assertEquals("ABORTED", migrated.find("legacy-running-id").state());
        assertNull(migrated.find("legacy-read-id"));
        assertNull(migrated.find("legacy-expired-id"));
        String rewritten = Files.readString(journal);
        assertFalse(rewritten.contains("z".repeat(1000)));
        assertFalse(rewritten.contains("snapshot.create"));
        assertTrue(rewritten.contains("responseHash"));
    }

}
