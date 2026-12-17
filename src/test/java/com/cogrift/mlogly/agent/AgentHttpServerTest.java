package com.cogrift.mlogly.agent;

import com.cogrift.mlogly.GameIdentity;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import static org.junit.jupiter.api.Assertions.*;

class AgentHttpServerTest {
    private static final String TOKEN = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFG";
    private AgentHttpServer server;
    private HttpClient client;
    private String baseUrl;

    @BeforeEach
    void setUp() throws Exception {
        GameIdentity identity = new GameIdentity(8, 160, 5, "official", "release", "test-commit");
        server = new AgentHttpServer(0, TOKEN, identity);
        server.start();
        baseUrl = server.baseUrl();
        client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    }

    @AfterEach
    void tearDown() {
        if (server != null) server.close();
    }

    @Test
    void healthRequiresBearerTokenAndReturnsProviderIdentity() throws Exception {
        HttpResponse<String> denied = get("/health", null);
        assertEquals(401, denied.statusCode());

        HttpResponse<String> accepted = get("/health", TOKEN);
        assertEquals(200, accepted.statusCode());
        assertTrue(accepted.body().contains("\"status\":\"ok\""));
        assertTrue(accepted.body().contains("\"providerId\":\"com.cogrift.mlogly.agent\""));
        assertTrue(accepted.body().contains("Mindustry v8 build 160.5"));
        assertEquals("no-store", accepted.headers().firstValue("Cache-Control").orElseThrow());
        assertTrue(accepted.headers().firstValue("Access-Control-Allow-Origin").isEmpty());
    }

    @Test
    void capabilitiesReportOnlyImplementedBootstrapOperations() throws Exception {
        HttpResponse<String> response = get("/capabilities", TOKEN);
        assertEquals(200, response.statusCode());
        assertTrue(response.body().contains("\"apiVersion\":\"bootstrap/0.1\""));
        assertTrue(response.body().contains("\"core.ping\""));
        assertTrue(response.body().contains("\"core.getCapabilities\""));
        assertFalse(response.body().contains("commands.listCommands"));
        assertTrue(response.body().contains("\"externalBinding\":false"));
    }

    @Test
    void unknownPathsAndMethodsAreRejected() throws Exception {
        assertEquals(404, get("/not-a-route", TOKEN).statusCode());

        HttpRequest request = HttpRequest.newBuilder()
            .uri(URI.create(baseUrl + "/health"))
            .header("Authorization", "Bearer " + TOKEN)
            .POST(HttpRequest.BodyPublishers.noBody())
            .build();

        assertEquals(405, client.send(request, HttpResponse.BodyHandlers.ofString()).statusCode());
    }

    private HttpResponse<String> get(String path, String token) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder()
            .uri(URI.create(baseUrl + path))
            .timeout(Duration.ofSeconds(2))
            .GET();
        if (token != null) request.header("Authorization", "Bearer " + token);
        return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
    }
}
