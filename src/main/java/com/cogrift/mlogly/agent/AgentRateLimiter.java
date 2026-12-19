package com.cogrift.mlogly.agent;

import java.util.HashMap;
import java.util.Map;
import java.util.function.LongSupplier;

/**
 * Small token-bucket rate limiter. The caller supplies an identity key; the
 * HTTP provider currently keys it by the loopback peer address.
 */
public final class AgentRateLimiter {
    private final int capacity;
    private final double tokensPerNano;
    private final LongSupplier clock;
    private final Map<String, Bucket> buckets = new HashMap<>();

    public AgentRateLimiter(int capacity, double refillPerSecond) {
        this(capacity, refillPerSecond, System::nanoTime);
    }

    AgentRateLimiter(int capacity, double refillPerSecond, LongSupplier clock) {
        if (capacity < 1) throw new IllegalArgumentException("capacity must be positive");
        if (!(refillPerSecond > 0) || !Double.isFinite(refillPerSecond)) {
            throw new IllegalArgumentException("refillPerSecond must be finite and positive");
        }
        this.capacity = capacity;
        this.tokensPerNano = refillPerSecond / 1_000_000_000d;
        this.clock = clock;
    }

    public synchronized Decision acquire(String key) {
        if (key == null || key.isBlank()) throw new IllegalArgumentException("Rate limit key is required");
        long now = clock.getAsLong();
        Bucket bucket = buckets.computeIfAbsent(key, ignored -> new Bucket(capacity, now));
        long elapsed = Math.max(0L, now - bucket.lastRefillNanos);
        bucket.tokens = Math.min(capacity, bucket.tokens + elapsed * tokensPerNano);
        bucket.lastRefillNanos = now;

        if (bucket.tokens >= 1d) {
            bucket.tokens -= 1d;
            return new Decision(true, 0L);
        }

        long retryAfterMs = (long) Math.ceil((1d - bucket.tokens) / tokensPerNano / 1_000_000d);
        return new Decision(false, Math.max(1L, retryAfterMs));
    }

    public record Decision(boolean allowed, long retryAfterMs) {
    }

    private static final class Bucket {
        private double tokens;
        private long lastRefillNanos;

        private Bucket(int capacity, long now) {
            this.tokens = capacity;
            this.lastRefillNanos = now;
        }
    }
}
