package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import static org.junit.jupiter.api.Assertions.*;

class AgentTaskStoreTest {
    @Test
    void timeoutKeepsTaskRunningAndLaterPublishesResult() throws Exception {
        AgentTaskStore store = new AgentTaskStore(10, 60_000);
        CompletableFuture<Object> future = new CompletableFuture<>();
        AgentTaskStore.Task task = store.create("world.query.tile", Map.of("x", 4, "y", 9), 50);
        store.attach(task, future);
        assertEquals("QUEUED", task.status().get("state"));
        Thread.sleep(70);
        Map<String,Object> timedOut = task.status();
        assertEquals("TIMEOUT", timedOut.get("state"));
        assertEquals(true, timedOut.get("stillRunning"));
        assertTrue(((Map<?,?>) timedOut.get("call")).containsKey("payloadPreview"));
        future.complete(Map.of("type", "air"));
        Map<String,Object> completed = task.status();
        assertEquals("SUCCEEDED", completed.get("state"));
        assertEquals(Map.of("type", "air"), completed.get("result"));
    }

    @Test
    void cancellationOnlySucceedsBeforeGameThreadExecutionStarts() {
        AgentTaskStore store = new AgentTaskStore(4, 60_000);
        CompletableFuture<Object> queuedFuture = new CompletableFuture<>();
        AgentTaskStore.Task queued = store.create("player.list", Map.of(), 5000);
        store.attach(queued, queuedFuture);
        assertTrue(queued.cancel());
        assertTrue(queuedFuture.isCancelled());
        assertEquals("CANCELLED", queued.status().get("state"));

        CompletableFuture<Object> runningFuture = new CompletableFuture<>();
        AgentTaskStore.Task running = store.create("player.list", Map.of(), 5000);
        store.attach(running, runningFuture);
        assertTrue(running.markStarted());
        assertEquals("RUNNING", running.status().get("state"));
        assertFalse(running.cancel());
        assertEquals("RUNNING", running.status().get("state"));
    }

    @Test
    void supportsTenIndependentTasksAndRejectsTheEleventhWithoutDispatch() {
        AgentTaskStore store = new AgentTaskStore(10, 60_000);
        Set<String> ids = new HashSet<>();
        for (int i = 0; i < 10; i++) {
            CompletableFuture<Object> future = new CompletableFuture<>();
            AgentTaskStore.Task task = store.create("player.list", Map.of("index", i), 5000);
            store.attach(task, future);
            ids.add(task.id());
        }
        assertEquals(10, ids.size());
        assertThrows(IllegalStateException.class,
            () -> store.create("player.list", Map.of(), 5000));
    }
}
