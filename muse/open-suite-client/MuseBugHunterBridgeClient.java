import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;

/**
 * Zero-dependency Java 11+ guardrail & bridge client for integrating Open Suite (Java Swing)
 * with the Muse-BugHunter Local Bridge (http://127.0.0.1:8765).
 *
 * Enforce fail-closed scope checks BEFORE Open Suite opens a new tab or executes
 * any Muse AI-triggered browser/HTTP action.
 */
public final class MuseBugHunterBridgeClient {

    public static final class ScopeViolationException extends RuntimeException {
        public ScopeViolationException(String message) {
            super(message);
        }
    }

    private final String baseUrl;
    private final String bearerToken;
    private final HttpClient http;

    public MuseBugHunterBridgeClient() {
        this("http://127.0.0.1:8765", System.getenv("MUSE_BRIDGE_TOKEN"));
    }

    public MuseBugHunterBridgeClient(String baseUrl, String bearerToken) {
        this.baseUrl = baseUrl.replaceAll("/+$", "");
        this.bearerToken = bearerToken == null ? "" : bearerToken.trim();
        this.http = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(5))
                .build();
    }

    private HttpRequest.Builder req(String path) {
        HttpRequest.Builder b = HttpRequest.newBuilder()
                .uri(URI.create(baseUrl + path))
                .timeout(Duration.ofSeconds(15))
                .header("Content-Type", "application/json")
                .header("Accept", "application/json");
        if (!bearerToken.isEmpty()) {
            b.header("Authorization", "Bearer " + bearerToken);
        }
        return b;
    }

    private static String jsonEscape(String s) {
        if (s == null) return "";
        StringBuilder sb = new StringBuilder(s.length() + 16);
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\""); break;
                case '\': sb.append("\\"); break;
                case '
': sb.append("\n"); break;
                case '': sb.append("\r"); break;
                case '	': sb.append("\t"); break;
                default:
                    if (c < 0x20) sb.append(String.format("\u%04x", (int) c));
                    else sb.append(c);
            }
        }
        return sb.toString();
    }

    public String health() throws IOException, InterruptedException {
        HttpResponse<String> r = http.send(req("/health").GET().build(), HttpResponse.BodyHandlers.ofString());
        return r.body();
    }

    /**
     * Deterministic fail-closed scope check. Returns raw JSON response from /api/scope/check.
     */
    public String checkScopeRaw(String targetUrl, String scopePath) throws IOException, InterruptedException {
        StringBuilder body = new StringBuilder();
        body.append("{"targets":["").append(jsonEscape(targetUrl)).append(""]");
        if (scopePath != null && !scopePath.isBlank()) {
            String key = scopePath.endsWith(".json") ? "scope_file" : "scope_md";
            body.append(","").append(key).append("":"").append(jsonEscape(scopePath)).append(""");
        }
        body.append("}");
        HttpResponse<String> r = http.send(
                req("/api/scope/check").POST(HttpRequest.BodyPublishers.ofString(body.toString())).build(),
                HttpResponse.BodyHandlers.ofString()
        );
        if (r.statusCode() != 200) {
            throw new ScopeViolationException("Bridge returned HTTP " + r.statusCode() + " (fail-closed): " + r.body());
        }
        return r.body();
    }

    /**
     * Mandatory pre-flight guardrail for Open Suite tab-open / click / HTTP handlers.
     * Throws ScopeViolationException whenever targetUrl is not explicitly IN-SCOPE.
     */
    public void checkScopeOrThrow(String targetUrl, String scopePath) throws IOException, InterruptedException {
        String resp = checkScopeRaw(targetUrl, scopePath);
        if (!resp.contains(""all_in_scope": true") && !resp.contains(""all_in_scope":true")) {
            throw new ScopeViolationException("OUT-OF-SCOPE blocked by Muse-BugHunter guardrail: " + targetUrl + " -> " + resp);
        }
    }

    public String getSkill(String skillName) throws IOException, InterruptedException {
        String enc = URLEncoder.encode(skillName, StandardCharsets.UTF_8);
        HttpResponse<String> r = http.send(req("/api/skill/" + enc).GET().build(), HttpResponse.BodyHandlers.ofString());
        return r.body();
    }

    public String classifyUrl(String url) throws IOException, InterruptedException {
        String body = "{"url":"" + jsonEscape(url) + ""}";
        HttpResponse<String> r = http.send(
                req("/api/classify").POST(HttpRequest.BodyPublishers.ofString(body)).build(),
                HttpResponse.BodyHandlers.ofString()
        );
        return r.body();
    }

    public String triageFinding(String findingMarkdown) throws IOException, InterruptedException {
        String body = "{"finding_markdown":"" + jsonEscape(findingMarkdown) + ""}";
        HttpResponse<String> r = http.send(
                req("/api/triage").POST(HttpRequest.BodyPublishers.ofString(body)).build(),
                HttpResponse.BodyHandlers.ofString()
        );
        return r.body();
    }

    public String renderReport(String findingMarkdown, String platform) throws IOException, InterruptedException {
        String body = "{"finding_markdown":"" + jsonEscape(findingMarkdown)
                + "","platform":"" + jsonEscape(platform) + ""}";
        HttpResponse<String> r = http.send(
                req("/api/report").POST(HttpRequest.BodyPublishers.ofString(body)).build(),
                HttpResponse.BodyHandlers.ofString()
        );
        return r.body();
    }

    public String pollNextTask() throws IOException, InterruptedException {
        HttpResponse<String> r = http.send(req("/api/tasks/next").GET().build(), HttpResponse.BodyHandlers.ofString());
        return r.body();
    }

    public String submitTaskResult(String taskId, String resultText, String errorOrNull) throws IOException, InterruptedException {
        StringBuilder body = new StringBuilder();
        body.append("{"result":"").append(jsonEscape(resultText)).append(""");
        if (errorOrNull != null && !errorOrNull.isBlank()) {
            body.append(","error":"").append(jsonEscape(errorOrNull)).append(""");
        }
        body.append("}");
        String enc = URLEncoder.encode(taskId, StandardCharsets.UTF_8);
        HttpResponse<String> r = http.send(
                req("/api/tasks/" + enc + "/result").POST(HttpRequest.BodyPublishers.ofString(body.toString())).build(),
                HttpResponse.BodyHandlers.ofString()
        );
        return r.body();
    }
}
