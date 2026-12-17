package com.cogrift.mlogly.agent;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Bounded in-memory idempotency journal. A process restart invalidates its entries;
 * clients must negotiate a new Agent session after provider restart.
 */
public final class AgentOperationStore {
    private static final int MAX_ENTRIES = 1024;
    private static final long RETENTION_MILLIS = 5 * 60 * 1000L;

    private final LinkedHashMap<String, Operation> byKey = new LinkedHashMap<>();
    private final LinkedHashMap<String, Operation> byId = new LinkedHashMap<>();

    public synchronized Begin begin(String key, String operationId, String operationName, String fingerprint) {
        purgeExpired();
        Operation existing = byKey.get(key);
        if (existing != null) {
            if (!existing.operationName.equals(operationName) || !existing.fingerprint.equals(fingerprint)) {
                return new Begin(false, null, true);
            }
            return new Begin(false, existing, false);
        }

        Operation sameId = byId.get(operationId);
        if (sameId != null) return new Begin(false, null, true);

        Operation created = new Operation(key, operationId, operationName, fingerprint,
            System.currentTimeMillis() + RETENTION_MILLIS);
        byKey.put(key, created);
        byId.put(operationId, created);
        trim();
        return new Begin(true, created, false);
    }

    public synchronized Operation find(String operationIdOrKey) {
        purgeExpired();
        Operation operation = byId.get(operationIdOrKey);
        return operation != null ? operation : byKey.get(operationIdOrKey);
    }

    private void purgeExpired() {
        long now = System.currentTimeMillis();
        byKey.values().removeIf(operation -> operation.expiresAt < now);
        byId.values().removeIf(operation -> operation.expiresAt < now);
    }

    private void trim() {
        while (byKey.size() > MAX_ENTRIES) {
            String oldestKey = byKey.keySet().iterator().next();
            Operation removed = byKey.remove(oldestKey);
            if (removed != null) byId.remove(removed.operationId, removed);
        }
        while (byId.size() > MAX_ENTRIES) {
            String oldestId = byId.keySet().iterator().next();
            Operation removed = byId.remove(oldestId);
            if (removed != null) byKey.remove(removed.idempotencyKey, removed);
        }
    }

    private static Map<String, Object> immutableCopy(Map<String, Object> source) {
        return Collections.unmodifiableMap(new LinkedHashMap<>(source));
    }

    public record Begin(boolean created, Operation operation, boolean conflict) {
    }

    public static final class Operation {
        private final String idempotencyKey;
        private final String operationId;
        private final String operationName;
        private final String fingerprint;
        private final long expiresAt;

        private String state = "RUNNING";
        private Map<String, Object> payload;
        private Map<String, Object> error;
        private long updatedAt = System.currentTimeMillis();

        private Operation(String idempotencyKey, String operationId, String operationName,
                          String fingerprint, long expiresAt) {
            this.idempotencyKey = idempotencyKey;
            this.operationId = operationId;
            this.operationName = operationName;
            this.fingerprint = fingerprint;
            this.expiresAt = expiresAt;
        }

        public synchronized void complete(Map<String, Object> result) {
            if (!"RUNNING".equals(state)) return;
            payload = immutableCopy(result == null ? Map.of() : result);
            state = "COMPLETED";
            updatedAt = System.currentTimeMillis();
        }

        public synchronized void fail(Map<String, Object> errorValue) {
            if (!"RUNNING".equals(state)) return;
            error = immutableCopy(errorValue == null ? Map.of() : errorValue);
            state = "FAILED";
            updatedAt = System.currentTimeMillis();
        }

        public synchronized String state() {
            return state;
        }

        public synchronized Map<String, Object> payload() {
            return payload == null ? null : immutableCopy(payload);
        }

        public synchronized Map<String, Object> error() {
            return error == null ? null : immutableCopy(error);
        }

        public String operationId() { return operationId; }
        public String operationName() { return operationName; }
        public String idempotencyKey() { return idempotencyKey; }
        public long expiresAt() { return expiresAt; }

        public synchronized Map<String, Object> status() {
            Map<String, Object> result = AgentJson.object(
                "operationId", operationId,
                "idempotencyKey", idempotencyKey,
                "op", operationName,
                "state", state,
                "updatedAt", updatedAt,
                "expiresAt", expiresAt
            );
            if (payload != null) result.put("payload", payload);
            if (error != null) result.put("error", error);
            return result;
        }
    }
}
