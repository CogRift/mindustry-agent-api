package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;

import java.util.concurrent.atomic.AtomicLong;

import static org.junit.jupiter.api.Assertions.*;

class AgentRateLimiterTest {
    @Test
    void enforcesBurstAndReportsRetryDelay() {
        AtomicLong now = new AtomicLong(1_000_000_000L);
        AgentRateLimiter limiter = new AgentRateLimiter(2, 1d, now::get);

        assertTrue(limiter.acquire("127.0.0.1").allowed());
        assertTrue(limiter.acquire("127.0.0.1").allowed());

        AgentRateLimiter.Decision denied = limiter.acquire("127.0.0.1");
        assertFalse(denied.allowed());
        assertEquals(1000L, denied.retryAfterMs());

        now.addAndGet(500_000_000L);
        AgentRateLimiter.Decision halfway = limiter.acquire("127.0.0.1");
        assertFalse(halfway.allowed());
        assertEquals(500L, halfway.retryAfterMs());

        now.addAndGet(500_000_000L);
        assertTrue(limiter.acquire("127.0.0.1").allowed());
    }

    @Test
    void tracksPeersIndependentlyAndCapsBurst() {
        AtomicLong now = new AtomicLong(0L);
        AgentRateLimiter limiter = new AgentRateLimiter(1, 2d, now::get);

        assertTrue(limiter.acquire("127.0.0.1").allowed());
        assertTrue(limiter.acquire("127.0.0.2").allowed());
        assertFalse(limiter.acquire("127.0.0.1").allowed());

        now.addAndGet(500_000_000L);
        assertTrue(limiter.acquire("127.0.0.1").allowed());
    }

    @Test
    void rejectsInvalidConfiguration() {
        assertThrows(IllegalArgumentException.class, () -> new AgentRateLimiter(0, 1));
        assertThrows(IllegalArgumentException.class, () -> new AgentRateLimiter(1, 0));
        assertThrows(IllegalArgumentException.class, () -> new AgentRateLimiter(1, Double.NaN));
    }
}
