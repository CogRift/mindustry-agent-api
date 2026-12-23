package com.cogrift.mlogly.agent;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;

/** Bounded in-memory registry for independent asynchronous Agent API requests. */
public final class AgentTaskStore {
    private final int capacity;
    private final long retentionMs;
    private final LinkedHashMap<String, Task> tasks = new LinkedHashMap<>();

    public AgentTaskStore(int capacity, long retentionMs) {
        if (capacity < 1 || retentionMs < 1000) throw new IllegalArgumentException("Invalid task-store limits");
        this.capacity = capacity;
        this.retentionMs = retentionMs;
    }

    public synchronized Task create(String operation, Map<String, Object> payload, int timeoutMs) {
        purge();
        long active = tasks.values().stream().filter(Task::isRunning).count();
        if (active >= capacity) throw new IllegalStateException("The task registry is full; retry after active tasks finish");
        String id = UUID.randomUUID().toString();
        String serialized = AgentJson.stringify(payload == null ? Map.of() : payload);
        if (serialized.length() > 512) serialized = serialized.substring(0, 512) + "…";
        Task task = new Task(id, operation, List.copyOf((payload == null ? Map.<String,Object>of() : payload).keySet()),
            serialized, System.currentTimeMillis(), timeoutMs);
        tasks.put(id, task);
        return task;
    }

    public void attach(Task task, CompletableFuture<Object> future) {
        task.attach(future);
    }

    public synchronized Task find(String id) { purge(); return tasks.get(id); }

    private void purge() {
        long now = System.currentTimeMillis();
        tasks.values().removeIf(task -> !task.isRunning() && now - task.finishedAt() > retentionMs);
        while (tasks.size() >= capacity * 2) {
            String first = tasks.keySet().stream().filter(id -> !tasks.get(id).isRunning()).findFirst().orElse(null);
            if (first == null) break;
            tasks.remove(first);
        }
    }

    public static final class Task {
        private final String id, operation, payloadPreview;
        private final List<String> payloadKeys;
        private final long startedAt;
        private final int timeoutMs;
        private volatile Object result;
        private volatile Throwable failure;
        private volatile long finishedAt;
        private volatile boolean started;
        private volatile boolean cancelled;
        private volatile CompletableFuture<Object> future;

        private Task(String id, String operation, List<String> payloadKeys, String payloadPreview,
                     long startedAt, int timeoutMs) {
            this.id=id; this.operation=operation; this.payloadKeys=payloadKeys;
            this.payloadPreview=payloadPreview; this.startedAt=startedAt; this.timeoutMs=timeoutMs;
        }

        private void attach(CompletableFuture<Object> value) {
            future = value;
            value.whenComplete(this::complete);
            if (cancelled) value.cancel(false);
        }

        private synchronized void complete(Object value, Throwable error) {
            if (finishedAt != 0L) return;
            if (!cancelled) {
                if (error == null) result = value; else failure = error;
            }
            finishedAt = System.currentTimeMillis();
        }

        synchronized boolean markStarted() {
            if (cancelled || finishedAt != 0L) return false;
            started = true;
            return true;
        }

        public synchronized boolean cancel() {
            if (started || finishedAt != 0L) return false;
            cancelled = true;
            CompletableFuture<Object> current = future;
            if (current != null) current.cancel(false);
            if (finishedAt == 0L) finishedAt = System.currentTimeMillis();
            return true;
        }

        public String id() { return id; }
        private boolean isRunning() { return finishedAt == 0L; }
        private long finishedAt() { return finishedAt; }

        public Map<String,Object> status() {
            long now = System.currentTimeMillis();
            boolean running = isRunning();
            boolean timedOut = running && now - startedAt >= timeoutMs;
            String state = cancelled ? "CANCELLED" : running ? (timedOut ? "TIMEOUT" : (started ? "RUNNING" : "QUEUED")) : (failure == null ? "SUCCEEDED" : "FAILED");
            Map<String,Object> status = new LinkedHashMap<>();
            status.put("taskId", id);
            status.put("operation", operation);
            status.put("state", state);
            status.put("executionState", running ? (started ? "RUNNING" : "QUEUED") : state);
            status.put("elapsedMs", Math.max(0L, now - startedAt));
            status.put("timeoutMs", timeoutMs);
            status.put("stillRunning", running);
            status.put("call", AgentJson.object("op", operation, "payloadKeys", payloadKeys, "payloadPreview", payloadPreview));
            if (!cancelled && !running && failure == null) status.put("result", result);
            if (!running && failure != null) status.put("error", AgentJson.object("code", "TASK_FAILED", "message", safeMessage(failure)));
            if (timedOut) status.put("error", AgentJson.object("code", "TIMEOUT", "message", "Task exceeded its time limit and continues in the background"));
            return status;
        }

        private static String safeMessage(Throwable error) {
            Throwable cause = error;
            while (cause.getCause() != null && cause.getCause() != cause) cause = cause.getCause();
            String message = cause.getMessage();
            if (message == null || message.isBlank()) message = cause.getClass().getSimpleName();
            return message.length() > 240 ? message.substring(0, 240) : message;
        }
    }
}
