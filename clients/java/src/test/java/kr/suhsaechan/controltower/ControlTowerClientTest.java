package kr.suhsaechan.controltower;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 클라이언트 동작 테스트: 로컬 127.0.0.1 HttpServer만 사용
 */
class ControlTowerClientTest {

    private static final String TOKEN = "secret-token-123";
    // 본문 지연(5초) 응답에서 timeout 300ms가 지켜졌다고 볼 상한 (여유 포함)
    private static final long STALLED_BODY_TIME_LIMIT_MILLISECONDS = 2000;
    private final List<FakeServer> servers = new ArrayList<>();

    @AfterEach
    void closeServers() {
        servers.forEach(FakeServer::close);
    }

    private FakeServer startServer() throws IOException {
        FakeServer server = new FakeServer();
        servers.add(server);
        return server;
    }

    private static ControlTowerClient makeClient(String baseUrl, Duration timeout) {
        return new ControlTowerClient(ControlTowerOptions.builder()
                .baseUrl(baseUrl).project("suh-ai").token(TOKEN).timeout(timeout).build());
    }

    private static ControlTowerClient makeClient(FakeServer server) {
        return makeClient(server.baseUrl(), Duration.ofSeconds(3));
    }

    @Test
    void redirectNotFollowedAndTokenNotForwarded() throws IOException {
        FakeServer target = startServer();
        FakeServer redirector = startServer().respond(302, FakeServer.DEFAULT_RESPONSE_BODY);
        redirector.extraHeaders.put("Location", target.baseUrl() + "/control/events");
        NotifyResult result = makeClient(redirector).notify(ControlTowerEvent.of("report", "제목"));
        assertEquals(new NotifyResult(false, 302, "http_302", false), result);
        assertTrue(target.receivedRequests.isEmpty());
    }

    @Test
    void toStringHasNoToken() throws IOException {
        FakeServer server = startServer();
        ControlTowerClient client = makeClient(server);
        assertFalse(client.toString().contains(TOKEN));
        assertTrue(client.toString().contains("suh-ai"));
    }

    private static boolean containsBytes(byte[] haystack, byte[] needle) {
        for (int start = 0; start + needle.length <= haystack.length; start++) {
            if (java.util.Arrays.equals(haystack, start, start + needle.length, needle, 0, needle.length)) {
                return true;
            }
        }
        return false;
    }
}
