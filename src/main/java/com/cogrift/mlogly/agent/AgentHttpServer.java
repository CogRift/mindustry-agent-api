package com.cogrift.mlogly.agent;

import com.cogrift.mlogly.GameIdentity;
import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Locale;
import java.util.Objects;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadFactory;
import java.util.concurrent.atomic.AtomicInteger;

public final class AgentHttpServer implements AutoCloseable {
    public static final String API_PREFIX = "/api/bootstrap/v0.1";
    public static final String PROVIDER_ID = "com.cogrift.mlogly.agent";
    public static final String PROVIDER_VERSION = "0.1.0";

    private final HttpServer server;
    private final ExecutorService executor;
    private final byte[] expectedToken;
    private final GameIdentity game;

    public AgentHttpServer(int port, String token, GameIdentity game) throws IOException {
        if (port < 0 || port > 65535) {
            throw new IllegalArgumentException("Port must be between 0 and 65535");
        }
        if (token == null || token.isBlank()) {
            throw new IllegalArgumentException("Bearer token must not be empty");
        }

        this.expectedToken = token.getBytes(StandardCharsets.US_ASCII);
        this.game = Objects.requireNonNull(game, "game");

        // Explicit IPv4 loopback binding: the provider is never exposed on LAN interfaces.
        InetAddress loopback = InetAddress.getByName("127.0.0.1");
        this.server = HttpServer.create(new InetSocketAddress(loopback, port), 16);

        AtomicInteger sequence = new AtomicInteger();
        ThreadFactory threads = runnable -> {
            Thread thread = new Thread(runnable, "mlogly-agent-http-" + sequence.incrementAndGet());
            thread.setDaemon(true);
            return thread;
        };
        this.executor = Executors.newFixedThreadPool(2, threads);
        this.server.setExecutor(executor);
        this.server.createContext("/", this::handle);
    }

    public void start() {
        server.start();
    }

    public int port() {
        return server.getAddress().getPort();
    }

    public String baseUrl() {
        return "http://127.0.0.1:" + port() + API_PREFIX;
    }

    private void handle(HttpExchange exchange) throws IOException {
        try {
            setCommonHeaders(exchange.getResponseHeaders());

            if (!authorized(exchange)) {
                exchange.getResponseHeaders().set("WWW-Authenticate", "Bearer");
                send(exchange, 401, error("UNAUTHORIZED", "A valid Bearer token is required"));
                return;
            }

            if (!"GET".equalsIgnoreCase(exchange.getRequestMethod())) {
                exchange.getResponseHeaders().set("Allow", "GET");
                send(exchange, 405, error("METHOD_NOT_ALLOWED", "Only GET is supported by bootstrap/0.1"));
                return;
            }

            String path = exchange.getRequestURI().getRawPath();
            if ((API_PREFIX + "/health").equals(path)) {
                send(exchange, 200, healthJson());
            } else if ((API_PREFIX + "/capabilities").equals(path)) {
                send(exchange, 200, capabilitiesJson());
            } else {
                send(exchange, 404, error("NOT_FOUND", "Unknown bootstrap endpoint"));
            }
        } catch (Throwable failure) {
            try {
                send(exchange, 500, error("INTERNAL_ERROR", "The provider could not process the request"));
            } catch (Throwable ignored) {
                // The peer may have disconnected while the response was being written.
            }
        } finally {
            exchange.close();
        }
    }

    private boolean authorized(HttpExchange exchange) {
        String header = exchange.getRequestHeaders().getFirst("Authorization");
        if (header == null || !header.startsWith("Bearer ")) {
            return false;
        }
        byte[] supplied = header.substring("Bearer ".length()).getBytes(StandardCharsets.US_ASCII);
        return MessageDigest.isEqual(expectedToken, supplied);
    }

    private String healthJson() {
        return "{"
            + "\"status\":\"ok\","
            + "\"providerId\":" + quote(PROVIDER_ID) + ","
            + "\"providerVersion\":" + quote(PROVIDER_VERSION) + ","
            + "\"gameVersion\":" + quote(game.displayVersion())
            + "}";
    }

    private String capabilitiesJson() {
        return "{"
            + "\"apiVersion\":\"bootstrap/0.1\","
            + "\"provider\":{"
                + "\"id\":" + quote(PROVIDER_ID) + ","
                + "\"version\":" + quote(PROVIDER_VERSION)
            + "},"
            + "\"game\":{"
                + "\"name\":\"Mindustry\","
                + "\"version\":" + quote(game.displayVersion()) + ","
                + "\"versionNumber\":" + game.versionNumber() + ","
                + "\"build\":" + game.build() + ","
                + "\"revision\":" + game.revision() + ","
                + "\"buildType\":" + quote(game.buildType()) + ","
                + "\"buildModifier\":" + quote(game.buildModifier()) + ","
                + "\"commitHash\":" + quote(game.commitHash())
            + "},"
            + "\"capabilities\":[\"core.ping\",\"core.getCapabilities\"],"
            + "\"transports\":[\"http-json\"],"
            + "\"security\":{"
                + "\"authentication\":\"bearer\","
                + "\"bindAddress\":\"127.0.0.1\","
                + "\"externalBinding\":false"
            + "}"
            + "}";
    }

    private static String error(String code, String message) {
        return "{\"error\":{\"code\":" + quote(code) + ",\"message\":" + quote(message) + "}}";
    }

    private static String quote(String value) {
        if (value == null) return "null";
        StringBuilder out = new StringBuilder(value.length() + 2).append('"');
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            switch (c) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\b' -> out.append("\\b");
                case '\f' -> out.append("\\f");
                case '\n' -> out.append("\\n");
                case '\r' -> out.append("\\r");
                case '\t' -> out.append("\\t");
                default -> {
                    if (c < 0x20) {
                        out.append(String.format(Locale.ROOT, "\\u%04x", (int)c));
                    } else {
                        out.append(c);
                    }
                }
            }
        }
        return out.append('"').toString();
    }

    private static void setCommonHeaders(Headers headers) {
        headers.set("Content-Type", "application/json; charset=utf-8");
        headers.set("Cache-Control", "no-store");
        headers.set("X-Content-Type-Options", "nosniff");
        headers.set("Referrer-Policy", "no-referrer");
    }

    private static void send(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.sendResponseHeaders(status, bytes.length);
        try (OutputStream output = exchange.getResponseBody()) {
            output.write(bytes);
        }
    }

    @Override
    public void close() {
        server.stop(0);
        executor.shutdownNow();
    }
}
