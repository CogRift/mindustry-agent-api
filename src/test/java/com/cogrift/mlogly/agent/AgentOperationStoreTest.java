package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;

import java.util.Map;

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
        assertTrue(replay.operation().payload().containsKey("oldValue"));
        assertNull(replay.operation().payload().get("oldValue"));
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
}
