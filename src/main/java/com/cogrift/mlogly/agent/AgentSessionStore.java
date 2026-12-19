package com.cogrift.mlogly.agent;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;

/**
 * Bounded ephemeral debug-session registry. Sessions are intentionally not persisted;
 * a provider restart invalidates all session identities.
 */
public final class AgentSessionStore {
    private static final int MAX_SESSIONS = 128;
    private static final long TTL_MILLIS = 30 * 60 * 1000L;

    private final LinkedHashMap<String, Session> sessions = new LinkedHashMap<>();

    public synchronized Session create(String gameVersion, String providerVersion) {
        purgeExpired();
        while (sessions.size() >= MAX_SESSIONS) {
            sessions.remove(sessions.keySet().iterator().next());
        }
        long createdAt = System.currentTimeMillis();
        Session session = new Session(
            UUID.randomUUID().toString(),
            createdAt,
            createdAt + TTL_MILLIS,
            gameVersion,
            providerVersion
        );
        sessions.put(session.sessionId(), session);
        return session;
    }

    public synchronized Session require(String sessionId) {
        purgeExpired();
        Session session = sessions.get(sessionId);
        if (session == null) {
            throw new IllegalArgumentException("DEBUG_SESSION_NOT_FOUND");
        }
        return session;
    }

    public synchronized Map<String, Object> status() {
        purgeExpired();
        return AgentJson.object(
            "activeSessions", sessions.size(),
            "maxSessions", MAX_SESSIONS,
            "ttlMs", TTL_MILLIS
        );
    }

    private void purgeExpired() {
        long now = System.currentTimeMillis();
        sessions.values().removeIf(session -> session.expiresAt() <= now);
    }

    public record Session(
        String sessionId,
        long createdAt,
        long expiresAt,
        String gameVersion,
        String providerVersion
    ) {
        public Map<String, Object> toJson() {
            return AgentJson.object(
                "sessionId", sessionId,
                "createdAt", createdAt,
                "expiresAt", expiresAt,
                "gameVersion", gameVersion,
                "providerVersion", providerVersion
            );
        }
    }
}
