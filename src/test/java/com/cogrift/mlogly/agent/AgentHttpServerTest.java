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
    private String agentUrl;

    @BeforeEach
    void setUp() throws Exception {
        GameIdentity identity = new GameIdentity(8, 160, 5, "official", "release", "test-commit");
        server = new AgentHttpServer(0, TOKEN, identity);
        server.start();
        baseUrl = server.baseUrl();
        agentUrl = server.agentApiUrl();
        client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    }

    @AfterEach
    void tearDown() {
        if (server != null) server.close();
    }

    @Test
    void healthRequiresBearerTokenAndReturnsProviderIdentity() throws Exception {
        HttpResponse<String> denied = get(baseUrl + "/health", null);
        assertEquals(401, denied.statusCode());

        HttpResponse<String> accepted = get(baseUrl + "/health", TOKEN);
        assertEquals(200, accepted.statusCode());
        assertTrue(accepted.body().contains("\"status\":\"ok\""));
        assertTrue(accepted.body().contains("\"providerId\":\"com.cogrift.mlogy.agent\"") ||
            accepted.body().contains("\"providerId\":\"com.cogrift.mlogly.agent\""));
        assertTrue(accepted.body().contains("Mindustry v8 build 160.5"));
        assertEquals("no-store", accepted.headers().firstValue("Cache-Control").orElseThrow());
        assertTrue(accepted.headers().firstValue("Access-Control-Allow-Origin").isEmpty());
    }

    @Test
    void bootstrapCapabilitiesRemainNarrowAndVersioned() throws Exception {
        HttpResponse<String> response = get(baseUrl + "/capabilities", TOKEN);
        assertEquals(200, response.statusCode());
        assertTrue(response.body().contains("\"apiVersion\":\"bootstrap/0.1\""));
        assertTrue(response.body().contains("\"core.ping\""));
        assertTrue(response.body().contains("\"core.getCapabilities\""));
        assertFalse(response.body().contains("commands.listCommands"));
        assertTrue(response.body().contains("\"externalBinding\":false"));
    }

    @Test
    void agentApiRequiresBearerAndAcceptsVersionedJson() throws Exception {
        HttpResponse<String> denied = post(agentUrl, null, "application/json",
            "{\"apiVersion\":\"1.0\",\"requestId\":\"r1\",\"op\":\"core.ping\",\"payload\":{},\"meta\":{}}", null);
        assertEquals(401, denied.statusCode());

        HttpResponse<String> accepted = post(agentUrl, TOKEN, "application/json",
            "{\"apiVersion\":\"1.0\",\"requestId\":\"r2\",\"op\":\"core.ping\",\"payload\":{},\"meta\":{}}", null);
        assertEquals(200, accepted.statusCode());
        assertTrue(accepted.body().contains("\"apiVersion\":\"1.0\""));
        assertTrue(accepted.body().contains("\"requestId\":\"r2\""));
        assertTrue(accepted.body().contains("\"status\":\"ok\""));
        assertTrue(accepted.body().contains("\"alive\":true"));
    }

    @Test
    void agentApiChecksContentTypeAndLocalOrigin() throws Exception {
        HttpResponse<String> unsupported = post(agentUrl, TOKEN, "text/plain", "{}", null);
        assertEquals(415, unsupported.statusCode());

        HttpResponse<String> deniedOrigin = post(agentUrl, TOKEN, "application/json", "{}",
            "https://not-local.example");
        assertEquals(403, deniedOrigin.statusCode());

        HttpRequest preflight = HttpRequest.newBuilder()
            .uri(URI.create(agentUrl))
            .header("Origin", "http://localhost:3000")
            .header("Access-Control-Request-Method", "POST")
            .header("Access-Control-Request-Headers", "authorization,content-type")
            .method("OPTIONS", HttpRequest.BodyPublishers.noBody())
            .build();
        HttpResponse<String> allowed = client.send(preflight, HttpResponse.BodyHandlers.ofString());
        assertEquals(204, allowed.statusCode());
        assertEquals("http://localhost:3000",
            allowed.headers().firstValue("Access-Control-Allow-Origin").orElseThrow());
        assertTrue(allowed.headers().firstValue("Access-Control-Allow-Headers").orElseThrow().contains("Authorization"));
    }

    @Test
    void unknownPathsAndMethodsAreRejected() throws Exception {
        assertEquals(404, get(baseUrl + "/not-a-route", TOKEN).statusCode());

        HttpRequest request = HttpRequest.newBuilder()
            .uri(URI.create(baseUrl + "/health"))
            .header("Authorization", "Bearer " + TOKEN)
            .POST(HttpRequest.BodyPublishers.noBody())
            .build();

        assertEquals(405, client.send(request, HttpResponse.BodyHandlers.ofString()).statusCode());
    }

    private HttpResponse<String> get(String url, String token) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder()
            .uri(URI.create(url))
            .timeout(Duration.ofSeconds(2))
            .GET();
        if (token != null) request.header("Authorization", "Bearer " + token);
        return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> post(String url, String token, String contentType, String body, String origin) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder()
            .uri(URI.create(url))
            .timeout(Duration.ofSeconds(3))
            .header("Content-Type", contentType)
            .POST(HttpRequest.BodyPublishers.ofString(body));
        if (token != null) request.header("Authorization", "Bearer " + token);
        if (origin != null) request.header("Origin", origin);
        return client.send(request.build(), HttpResponse.BodyHandlers.ofString());
    }
}
