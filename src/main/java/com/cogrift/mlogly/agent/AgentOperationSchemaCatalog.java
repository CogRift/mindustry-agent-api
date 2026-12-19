package com.cogrift.mlogly.agent;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Machine-readable, versioned request/response contract for every public Agent API operation.
 *
 * The same payload schemas are published in capabilities and enforced before dispatch. This
 * avoids a documentation-only contract drifting away from what the running provider accepts.
 */
public final class AgentOperationSchemaCatalog {
    public static final int VERSION = 1;
    public static final String SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema";
    private static final Map<String, Operation> OPERATIONS = new LinkedHashMap<>();

    static {
        add("core.ping", "http-json", "none", false, false,
            empty(), response(List.of("alive", "providerId", "gameVersion"),
                props("alive", bool(), "providerId", str(128), "gameVersion", str(128))));
        add("core.getCapabilities", "http-json", "none", false, false,
            empty(), response(List.of("supportedVersions", "namespaces", "operationSchemas"),
                props("supportedVersions", array(str(32), 8), "namespaces", objectAny(),
                    "operationSchemas", objectAny())));
        add("core.getVersion", "http-json", "none", false, false,
            empty(), response(List.of("apiVersion", "providerId", "providerVersion", "game"),
                props("apiVersion", str(32), "providerId", str(128), "providerVersion", str(64), "game", objectAny())));
        add("core.getOperationStatus", "http-json", "none", false, false,
            schema(List.of(), props(
                "operationId", str(128),
                "idempotencyKey", str(128)),
                anyOf(requiredOnly("operationId"), requiredOnly("idempotencyKey"))),
            response(List.of("operation"), props("operation", objectAny())));

        add("processors.list", "http-json", "none", false, false,
            schema(List.of(), props(
                "offset", integer(0, 1_000_000, 0),
                "limit", integer(1, 1000, 100))),
            response(List.of("processors", "total", "offset", "limit", "hasMore"),
                props("processors", array(objectAny(), 1000), "total", integer(0, null, null),
                    "offset", integer(0, null, null), "limit", integer(1, null, null), "hasMore", bool())));
        for (String op : List.of("getState", "getCapabilities", "getTopology", "getVars")) {
            Map<String, Object> response = switch (op) {
                case "getState" -> response(List.of("processorId", "status", "enabled", "programRevision"),
                    props("processorId", integer(0, null, null), "status", str(32), "enabled", bool(),
                        "programRevision", str(64)));
                case "getCapabilities" -> response(List.of("processorId", "processorKind", "privileged",
                    "maxInstructions", "linkRange"), props("processorId", integer(0, null, null),
                        "processorKind", str(64), "privileged", bool(), "maxInstructions", integer(1, null, null),
                        "linkRange", number(0, null, null)));
                case "getTopology" -> response(List.of("processorId", "links", "linkCount"),
                    props("processorId", integer(0, null, null), "links", array(objectAny(), 256),
                        "linkCount", integer(0, 256, null)));
                default -> response(List.of("processorId", "variables"),
                    props("processorId", integer(0, null, null), "variables", array(objectAny(), 65536)));
            };
            add("processors." + op, "http-json", "none", false, true,
                schema(List.of("processorId"), props("processorId", integer(0, Integer.MAX_VALUE, null))), response);
        }
        add("processors.setVar", "http-json", "always", false, true,
            schema(List.of("processorId", "name", "value"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "name", str(128, "^[^\\s]+$"),
                "value", anyScalar())),
            response(List.of("processorId", "name", "oldValue", "newValue", "programRevision"),
                props("processorId", integer(0, null, null), "name", str(128), "oldValue", anyValue(),
                    "newValue", anyValue(), "programRevision", str(64))));
        for (String op : List.of("pause", "resume", "stop", "restart")) {
            add("processors." + op, "http-json", "always", false, true,
                schema(List.of("processorId"), props("processorId", integer(0, Integer.MAX_VALUE, null))),
                response(List.of("processorId", "action", "previousEnabled", "enabled", "programCounter"),
                    props("processorId", integer(0, null, null), "action", str(16), "previousEnabled", bool(),
                        "enabled", bool(), "programCounter", integer(-1, null, null))));
        }

        add("commands.listCommands", "http-json", "none", false, false, empty(),
            response(List.of("commands", "total", "schemaHash", "schemaRevision"),
                props("commands", array(objectAny(), 512), "total", integer(0, 512, null),
                    "schemaHash", str(64), "schemaRevision", str(64))));
        add("commands.getCommandArgs", "http-json", "none", false, false,
            schema(List.of("commandId"), props("commandId", str(64, "^[a-z][a-z0-9_]{0,63}$"))),
            response(List.of("command"), props("command", objectAny())));
        add("commands.validateCommand", "http-json", "none", false, false,
            schema(List.of(), props(
                "code", str(65536),
                "command", str(65536),
                "processorId", integer(0, Integer.MAX_VALUE, null)),
                anyOf(requiredOnly("code"), requiredOnly("command"))),
            response(List.of("valid", "validationComplete", "statementCount", "statements", "diagnostics"),
                props("valid", bool(), "validationComplete", bool(), "statementCount", integer(0, null, null),
                    "statements", array(objectAny(), 4096), "diagnostics", array(objectAny(), 4096))));

        addMemoryOperation("memory.readCell", false, 64);
        addMemoryOperation("memory.writeCell", true, 64);
        addMemoryOperation("memory.readBank", false, 512);
        addMemoryOperation("memory.writeBank", true, 512);

        add("objects.getState", "http-json", "none", false, true,
            schema(List.of("objectId"), props("objectId", str(160))),
            response(List.of("objectId", "objectType", "properties", "schemaRevision", "revision"),
                props("objectId", str(160), "objectType", str(32), "properties", array(objectAny(), 256),
                    "schemaRevision", str(128), "revision", str(64))));
        add("objects.getSchema", "http-json", "none", false, true,
            schema(List.of(), props("objectType", str(32), "objectId", str(160)),
                anyOf(requiredOnly("objectType"), requiredOnly("objectId"))),
            response(List.of("objectType", "schemaRevision", "properties"),
                props("objectType", str(32), "schemaRevision", str(128), "properties", array(objectAny(), 256))));
        add("objects.setState", "http-json", "always", false, true,
            schema(List.of("objectId", "property", "value", "expectedRevision"), props(
                "objectId", str(160), "property", str(128), "value", bool(), "expectedRevision", str(64))),
            response(List.of("objectId", "property", "previousValue", "value", "revision"),
                props("objectId", str(160), "property", str(128), "previousValue", bool(), "value", bool(),
                    "revision", str(64))));

        add("debug.createSession", "http-json", "none", false, false, empty(),
            response(List.of("sessionId", "createdAt", "expiresAt", "gameVersion", "providerVersion"), props(
                "sessionId", str(128), "createdAt", integer(0, Long.MAX_VALUE, null),
                "expiresAt", integer(0, Long.MAX_VALUE, null), "gameVersion", str(128), "providerVersion", str(64))));
        add("debug.getState", "http-json", "none", true, true,
            schema(List.of(), props("processorId", integer(0, Integer.MAX_VALUE, null))),
            response(List.of(), objectAny()));
        add("debug.getTrace", "http-json", "none", true, true,
            schema(List.of(), props("afterSequence", integer(0, Long.MAX_VALUE, 0),
                "limit", integer(1, 1000, 200))),
            response(List.of("events", "coverage", "latestSequence"),
                props("events", array(objectAny(), 1000), "coverage", str(32), "latestSequence", integer(0, Long.MAX_VALUE, null))));
        add("debug.subscribeTrace", "websocket", "none", true, true,
            schema(List.of("sessionId"), props("sessionId", str(128), "afterSequence", integer(0, Long.MAX_VALUE, 0))),
            response(List.of("subscriptionId"), props("subscriptionId", str(128))));
        add("debug.subscribeState", "websocket", "none", true, true,
            schema(List.of("sessionId"), props("sessionId", str(128), "afterSequence", integer(0, Long.MAX_VALUE, 0))),
            response(List.of("subscriptionId"), props("subscriptionId", str(128))));
        add("debug.unsubscribeTrace", "websocket", "none", false, true,
            schema(List.of("subscriptionId"), props("subscriptionId", str(128))),
            response(List.of("removed"), props("removed", bool())));
        add("debug.unsubscribeState", "websocket", "none", false, true,
            schema(List.of("subscriptionId"), props("subscriptionId", str(128))),
            response(List.of("removed"), props("removed", bool())));

        add("build.buildBlock", "http-json", "whenCommitTrue", false, true,
            schema(List.of("processorId", "code"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "code", str(65536),
                "commit", bool(false),
                "expectedProgramRevision", str(64)),
                conditionalRequired("commit", true, "expectedProgramRevision")),
            response(List.of("accepted", "committed", "processorId", "instructionCount", "diagnostics"),
                props("accepted", bool(), "committed", bool(), "processorId", integer(0, null, null),
                    "instructionCount", integer(0, null, null), "programRevision", str(64),
                    "previousProgramRevision", str(64), "diagnostics", array(objectAny(), 4096))));
        add("build.patchProgram", "http-json", "whenCommitTrue", false, true,
            schema(List.of("processorId", "expectedProgramRevision", "edits"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "expectedProgramRevision", str(64),
                "commit", bool(false),
                "edits", array(schema(List.of("startLine", "deleteLineCount", "insertText"), props(
                    "startLine", integer(0, 4096, null),
                    "deleteLineCount", integer(0, 4096, null),
                    "insertText", str(65536))), 128))),
            response(List.of("accepted", "committed", "processorId", "programRevision",
                "previousProgramRevision", "previewSource", "instructionCount", "diagnostics"),
                props("accepted", bool(), "committed", bool(), "processorId", integer(0, null, null),
                    "programRevision", str(64), "previousProgramRevision", str(64), "previewSource", nullableString(65536),
                    "instructionCount", integer(0, null, null), "diagnostics", array(objectAny(), 4096))));
        add("build.getProgramAst", "http-json", "none", false, true,
            schema(List.of("processorId"), props("processorId", integer(0, Integer.MAX_VALUE, null))),
            response(List.of("astApiVersion", "processorId", "programRevision", "lineCount", "statementCount", "nodes", "diagnostics"),
                props("astApiVersion", integer(1, null, null), "processorId", integer(0, null, null),
                    "programRevision", str(64), "lineCount", integer(0, 4096, null),
                    "statementCount", integer(0, 4096, null), "nodes", array(objectAny(), 4096),
                    "diagnostics", array(objectAny(), 4096))));
        add("build.patchProgramAst", "http-json", "whenCommitTrue", false, true,
            schema(List.of("processorId", "expectedProgramRevision", "astOperations"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "expectedProgramRevision", str(64),
                "commit", bool(false),
                "astOperations", array(astOperationSchema(), 128))),
            response(List.of("accepted", "committed", "processorId", "astApiVersion",
                "astOperationCount", "programRevision", "previousProgramRevision"),
                props("accepted", bool(), "committed", bool(), "processorId", integer(0, null, null),
                    "astApiVersion", integer(1, null, null), "astOperationCount", integer(1, 128, null),
                    "programRevision", str(64), "previousProgramRevision", str(64))));

        add("schematics.inspectBase64", "http-json", "none", false, false,
            schema(List.of("base64"), props("base64", str(2_000_000))),
            response(List.of("valid", "committed", "width", "height", "tileCount", "base64Sha256"),
                props("valid", bool(), "committed", bool(), "width", integer(1, 256, null),
                    "height", integer(1, 256, null), "tileCount", integer(0, 65536, null), "base64Sha256", str(64))));
        add("schematics.importBase64", "http-json", "whenCommitTrue", false, false,
            schema(List.of("base64"), props("base64", str(2_000_000), "name", str(100), "commit", bool(false))),
            response(List.of("accepted", "committed", "base64Sha256", "width", "height", "tileCount"),
                props("accepted", bool(), "committed", bool(), "base64Sha256", str(64),
                    "width", integer(1, 256, null), "height", integer(1, 256, null),
                    "tileCount", integer(0, 65536, null))));
        add("schematics.exportBase64", "http-json", "none", false, false,
            schema(List.of(), props(
                "libraryFile", str(255),
                "x", integer(0, 32767, null), "y", integer(0, 32767, null),
                "x2", integer(0, 32767, null), "y2", integer(0, 32767, null)),
                objectWith(
                    "oneOf", List.of(requiredOnly("libraryFile"), requiredOnly("x", "y", "x2", "y2")),
                    "allOf", List.of(objectWith(
                        "if", requiredOnly("libraryFile"),
                        "then", objectWith("not", objectWith("anyOf", List.of(
                            requiredOnly("x"), requiredOnly("y"), requiredOnly("x2"), requiredOnly("y2")))))))),
            response(List.of("base64", "base64Length", "base64Sha256", "format", "source", "width", "height", "tileCount"),
                props("base64", str(2_000_000), "base64Length", integer(1, 2_000_000, null),
                    "base64Sha256", str(64), "format", str(64), "source", str(32),
                    "width", integer(1, 256, null), "height", integer(1, 256, null),
                    "tileCount", integer(0, 65536, null))));
    }

    private AgentOperationSchemaCatalog() {}

    private static void add(String name, String transport, String mutationMode, boolean sessionRequired,
                            boolean gameThread, Map<String, Object> payload, Map<String, Object> response) {
        Operation value = new Operation(name, transport, mutationMode, sessionRequired, gameThread, payload, response);
        if (OPERATIONS.putIfAbsent(name, value) != null) {
            throw new ExceptionInInitializerError("Duplicate Agent API operation schema: " + name);
        }
    }

    private static void addMemoryOperation(String name, boolean write, int capacity) {
        Map<String, Object> properties = props(
            "processorId", integer(0, Integer.MAX_VALUE, null),
            "memoryId", integer(0, Integer.MAX_VALUE, null),
            "linkName", str(128),
            "address", integer(0, capacity - 1, null));
        if (write) properties.put("value", anyScalar());
        List<String> required = write
            ? List.of("processorId", "address", "value")
            : List.of("processorId", "address");
        add(name, "http-json", write ? "always" : "none", false, true,
            schema(required, properties, anyOf(requiredOnly("memoryId"), requiredOnly("linkName"))),
            response(write
                ? List.of("processorId", "memoryId", "address", "capacity", "written", "oldValue", "newValue", "valueType")
                : List.of("processorId", "memoryId", "address", "capacity", "value", "valueType"),
                props("processorId", integer(0, null, null), "memoryId", integer(0, null, null),
                    "address", integer(0, capacity - 1, null), "capacity", integer(capacity, capacity, null),
                    "written", bool(), "oldValue", anyValue(), "newValue", anyValue(),
                    "value", anyValue(), "valueType", str(16))));
    }

    private static Map<String, Object> astOperationSchema() {
        Map<String, Object> replace = schema(List.of("type", "nodeId", "source"), props(
            "type", enumString("replace"), "nodeId", str(128), "source", str(8192)));
        Map<String, Object> delete = schema(List.of("type", "nodeId"), props(
            "type", enumString("delete"), "nodeId", str(128)));
        Map<String, Object> before = schema(List.of("type", "nodeId", "source"), props(
            "type", enumString("insertBefore"), "nodeId", str(128), "source", str(8192)));
        Map<String, Object> after = schema(List.of("type", "nodeId", "source"), props(
            "type", enumString("insertAfter"), "nodeId", str(128), "source", str(8192)));
        Map<String, Object> argument = schema(List.of("type", "nodeId", "argument", "value"), props(
            "type", enumString("setArgument"), "nodeId", str(128),
            "argument", str(64), "value", anyScalar()));
        return objectWith("type", "object", "oneOf", List.of(replace, delete, before, after, argument));
    }

    private static Map<String, Object> empty() {
        return schema(List.of(), props());
    }

    private static Map<String, Object> schema(List<String> required, Map<String, Object> properties) {
        return schema(required, properties, null);
    }

    private static Map<String, Object> schema(List<String> required, Map<String, Object> properties,
                                              Map<String, Object> combinator) {
        Map<String, Object> result = objectWith("type", "object", "properties", properties,
            "required", required, "additionalProperties", false);
        if (combinator != null) result.putAll(combinator);
        return result;
    }

    private static Map<String, Object> response(List<String> required, Map<String, Object> properties) {
        return objectWith("type", "object", "properties", properties, "required", required,
            "additionalProperties", true);
    }

    private static Map<String, Object> conditionalRequired(String property, Object value, String required) {
        return objectWith("allOf", List.of(objectWith(
            "if", objectWith("properties", props(property, objectWith("const", value)), "required", List.of(property)),
            "then", objectWith("required", List.of(required)))));
    }

    private static Map<String, Object> anyOf(Map<String, Object>... schemas) {
        return objectWith("anyOf", List.of(schemas));
    }

    private static Map<String, Object> requiredOnly(String... names) {
        return objectWith("required", List.of(names));
    }

    private static Map<String, Object> objectAny() {
        return objectWith("type", "object", "additionalProperties", true);
    }

    private static Map<String, Object> anyValue() {
        return objectWith("type", List.of("object", "array", "string", "number", "boolean", "null"));
    }

    private static Map<String, Object> anyScalar() {
        return objectWith("type", List.of("string", "number", "boolean", "null"));
    }

    private static Map<String, Object> nullableString(int maxLength) {
        return objectWith("type", List.of("string", "null"), "maxLength", maxLength);
    }

    private static Map<String, Object> str(int maxLength) {
        return objectWith("type", "string", "minLength", 1, "maxLength", maxLength);
    }

    private static Map<String, Object> str(int maxLength, String pattern) {
        return objectWith("type", "string", "minLength", 1, "maxLength", maxLength, "pattern", pattern);
    }

    private static Map<String, Object> enumString(String value) {
        return objectWith("const", value);
    }

    private static Map<String, Object> bool() {
        return objectWith("type", "boolean");
    }

    private static Map<String, Object> bool(boolean defaultValue) {
        return objectWith("type", "boolean", "default", defaultValue);
    }

    private static Map<String, Object> integer(long min, Long max, Long defaultValue) {
        Map<String, Object> result = objectWith("type", "integer", "minimum", min);
        if (max != null) result.put("maximum", max);
        if (defaultValue != null) result.put("default", defaultValue);
        return result;
    }

    private static Map<String, Object> integer(long min, long max, Object defaultValue) {
        return objectWith("type", "integer", "minimum", min, "maximum", max, "default", defaultValue);
    }

    private static Map<String, Object> number(double min, Double max, Double defaultValue) {
        Map<String, Object> result = objectWith("type", "number", "minimum", min);
        if (max != null) result.put("maximum", max);
        if (defaultValue != null) result.put("default", defaultValue);
        return result;
    }

    private static Map<String, Object> array(Map<String, Object> items, int maxItems) {
        return objectWith("type", "array", "items", items, "maxItems", maxItems);
    }

    private static Map<String, Object> objectWith(Object... values) {
        return AgentJson.object(values);
    }

    private static Map<String, Object> props(Object... values) {
        return AgentJson.object(values);
    }

    public static boolean contains(String operation) {
        return OPERATIONS.containsKey(operation);
    }

    public static boolean isMutation(String operationName, Map<String, Object> payload) {
        Operation operation = OPERATIONS.get(operationName);
        if (operation == null) return false;
        return switch (operation.mutationMode()) {
            case "always" -> true;
            case "whenCommitTrue" -> Boolean.TRUE.equals(payload.get("commit"));
            default -> false;
        };
    }

    public static boolean isHttpOperation(String operation) {
        Operation value = OPERATIONS.get(operation);
        return value != null && "http-json".equals(value.transport());
    }

    public static Set<String> httpOperations() {
        Set<String> result = new LinkedHashSet<>();
        for (Operation operation : OPERATIONS.values()) {
            if ("http-json".equals(operation.transport())) result.add(operation.name());
        }
        return Collections.unmodifiableSet(result);
    }

    public static Map<String, List<String>> namespaces() {
        Map<String, List<String>> result = new LinkedHashMap<>();
        for (Operation operation : OPERATIONS.values()) {
            String namespace = operation.name().substring(0, operation.name().indexOf('.'));
            result.computeIfAbsent(namespace, ignored -> new ArrayList<>()).add(operation.name());
        }
        Map<String, List<String>> immutable = new LinkedHashMap<>();
        result.forEach((name, values) -> immutable.put(name, List.copyOf(values)));
        return Collections.unmodifiableMap(immutable);
    }

    public static String revision() {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256")
                .digest(AgentJson.stringify(describeAll()).getBytes(StandardCharsets.UTF_8));
            StringBuilder result = new StringBuilder(hash.length * 2);
            for (byte value : hash) result.append(String.format(Locale.ROOT, "%02x", value & 0xff));
            return result.substring(0, 16);
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    public static Map<String, Object> describeAll() {
        Map<String, Object> result = new LinkedHashMap<>();
        for (Operation operation : OPERATIONS.values()) {
            result.put(operation.name(), operation.describe());
        }
        return result;
    }

    public static Map<String, Object> describe(String name) {
        Operation operation = OPERATIONS.get(name);
        return operation == null ? null : operation.describe();
    }

    public static Validation validatePayload(String operationName, Map<String, Object> payload) {
        Operation operation = OPERATIONS.get(operationName);
        if (operation == null) return new Validation(false, List.of(AgentJson.object(
            "code", "UNSUPPORTED_OPERATION_SCHEMA", "message", "No operation schema is registered.")));
        List<Map<String, Object>> diagnostics = new ArrayList<>();
        validateObject(payload, operation.payloadSchema(), "$.payload", diagnostics);
        return new Validation(diagnostics.isEmpty(), List.copyOf(diagnostics));
    }

    public static Validation validateResponse(String operationName, Map<String, Object> response) {
        Operation operation = OPERATIONS.get(operationName);
        if (operation == null) return new Validation(false, List.of(AgentJson.object(
            "code", "UNSUPPORTED_OPERATION_SCHEMA", "message", "No operation schema is registered.")));
        List<Map<String, Object>> diagnostics = new ArrayList<>();
        validateObject(response, operation.responseSchema(), "$.payload", diagnostics);
        return new Validation(diagnostics.isEmpty(), List.copyOf(diagnostics));
    }

    private static void validateObject(Object value, Map<String, Object> schema, String path,
                                       List<Map<String, Object>> diagnostics) {
        if (!(value instanceof Map<?, ?> object)) {
            diagnostics.add(issue("TYPE_MISMATCH", path, "object", value == null ? "null" : value.getClass().getSimpleName()));
            return;
        }
        Object requiredRaw = schema.get("required");
        if (requiredRaw instanceof List<?> required) {
            for (Object name : required) {
                if (name instanceof String key && !object.containsKey(key)) {
                    diagnostics.add(issue("REQUIRED_PROPERTY_MISSING", path + "." + key, "present", "missing"));
                }
            }
        }
        Object propertiesRaw = schema.get("properties");
        Map<?, ?> properties = propertiesRaw instanceof Map<?, ?> map ? map : Map.of();
        if (Boolean.FALSE.equals(schema.get("additionalProperties"))) {
            for (Object key : object.keySet()) {
                if (!properties.containsKey(key)) {
                    diagnostics.add(issue("UNKNOWN_PROPERTY", path + "." + key, "declared property", "unknown"));
                }
            }
        }
        for (Map.Entry<?, ?> entry : object.entrySet()) {
            if (!(entry.getKey() instanceof String key)) continue;
            Object childSchemaRaw = properties.get(key);
            if (!(childSchemaRaw instanceof Map<?, ?> childSchema)) continue;
            @SuppressWarnings("unchecked")
            Map<String, Object> cast = (Map<String, Object>) childSchema;
            validateValue(entry.getValue(), cast, path + "." + key, diagnostics);
        }
        validateCombinators(object, schema, path, diagnostics);
    }

    private static void validateValue(Object value, Map<String, Object> schema, String path,
                                      List<Map<String, Object>> diagnostics) {
        Object typeRaw = schema.get("type");
        if (typeRaw instanceof String type && !matchesType(value, type)) {
            diagnostics.add(issue("TYPE_MISMATCH", path, type, value == null ? "null" : value.getClass().getSimpleName()));
            return;
        }
        if (typeRaw instanceof List<?> types && types.stream().noneMatch(type -> matchesType(value, String.valueOf(type)))) {
            diagnostics.add(issue("TYPE_MISMATCH", path, String.valueOf(types), value == null ? "null" : value.getClass().getSimpleName()));
            return;
        }
        if (schema.containsKey("const") && !schema.get("const").equals(value)) {
            diagnostics.add(issue("CONST_MISMATCH", path, String.valueOf(schema.get("const")), String.valueOf(value)));
        }
        if (schema.get("enum") instanceof List<?> values && !values.contains(value)) {
            diagnostics.add(issue("ENUM_MISMATCH", path, values.toString(), String.valueOf(value)));
        }
        if (value instanceof String text) {
            checkBound(text.length(), schema.get("minLength"), schema.get("maxLength"), path, diagnostics, "STRING_LENGTH");
            if (schema.get("pattern") instanceof String pattern && !Pattern.matches(pattern, text)) {
                diagnostics.add(issue("PATTERN_MISMATCH", path, pattern, text));
            }
        }
        if (value instanceof Number number) {
            if (schema.get("minimum") instanceof Number min && number.doubleValue() < min.doubleValue()) {
                diagnostics.add(issue("BELOW_MINIMUM", path, String.valueOf(min), String.valueOf(number)));
            }
            if (schema.get("maximum") instanceof Number max && number.doubleValue() > max.doubleValue()) {
                diagnostics.add(issue("ABOVE_MAXIMUM", path, String.valueOf(max), String.valueOf(number)));
            }
            if (!Double.isFinite(number.doubleValue())) diagnostics.add(issue("NON_FINITE_NUMBER", path, "finite", String.valueOf(number)));
            if ("integer".equals(typeRaw) && number.doubleValue() != Math.rint(number.doubleValue())) {
                diagnostics.add(issue("INTEGER_REQUIRED", path, "integer", String.valueOf(number)));
            }
        }
        if (value instanceof List<?> items) {
            if (schema.get("maxItems") instanceof Number max && items.size() > max.intValue()) {
                diagnostics.add(issue("TOO_MANY_ITEMS", path, "at most " + max, String.valueOf(items.size())));
            }
            Object itemSchema = schema.get("items");
            if (itemSchema instanceof Map<?, ?> map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> cast = (Map<String, Object>) map;
                for (int i = 0; i < items.size(); i++) validateValue(items.get(i), cast, path + "[" + i + "]", diagnostics);
            }
        }
        if (value instanceof Map<?, ?> object && schema.get("type") instanceof String type && "object".equals(type)) {
            @SuppressWarnings("unchecked")
            Map<String, Object> cast = (Map<String, Object>) schema;
            validateObject(object, cast, path, diagnostics);
        }
    }

    private static void validateCombinators(Map<?, ?> object, Map<String, Object> schema, String path,
                                            List<Map<String, Object>> diagnostics) {
        if (schema.get("anyOf") instanceof List<?> anyOf) {
            int matches = 0;
            for (Object option : anyOf) {
                if (option instanceof Map<?, ?> map && requiredMatches(object, map)) matches++;
            }
            if (matches == 0) diagnostics.add(issue("ANY_OF_FAILED", path, "one allowed alternative", "none"));
        }
        if (schema.get("oneOf") instanceof List<?> oneOf) {
            int matches = 0;
            Map<?, ?> matchedSchema = null;
            for (Object option : oneOf) {
                if (option instanceof Map<?, ?> map && schemaMatches(object, map)) {
                    matches++;
                    matchedSchema = map;
                }
            }
            if (matches != 1) {
                diagnostics.add(issue("ONE_OF_FAILED", path, "exactly one allowed alternative", String.valueOf(matches)));
            } else if (matchedSchema != null) {
                @SuppressWarnings("unchecked")
                Map<String, Object> cast = (Map<String, Object>) matchedSchema;
                validateObject(object, cast, path, diagnostics);
            }
        }
        if (schema.get("allOf") instanceof List<?> allOf) {
            for (Object item : allOf) {
                if (!(item instanceof Map<?, ?> rule)) continue;
                if (rule.get("if") instanceof Map<?, ?> condition && conditionMatches(object, condition)) {
                    if (rule.get("then") instanceof Map<?, ?> then) {
                        if (then.get("required") instanceof List<?> required) {
                            for (Object name : required) {
                                if (name instanceof String key && !object.containsKey(key)) {
                                    diagnostics.add(issue("CONDITIONAL_PROPERTY_MISSING",
                                        path + "." + key, "required when condition matches", "missing"));
                                }
                            }
                        }
                        if (then.get("not") instanceof Map<?, ?> forbidden
                            && schemaMatches(object, forbidden)) {
                            diagnostics.add(issue("CONDITIONAL_PROPERTY_FORBIDDEN",
                                path, "properties allowed by the active source alternative",
                                "forbidden property combination"));
                        }
                    }
                }
            }
        }
    }

    private static boolean requiredMatches(Map<?, ?> object, Map<?, ?> schema) {
        if (!(schema.get("required") instanceof List<?> required)) return true;
        for (Object name : required) {
            if (!(name instanceof String key) || !object.containsKey(key)) return false;
        }
        return true;
    }

    private static boolean schemaMatches(Object value, Map<?, ?> schema) {
        Object typeRaw = schema.get("type");
        if (typeRaw instanceof String type && !matchesType(value, type)) return false;
        if (typeRaw instanceof List<?> types
            && types.stream().noneMatch(type -> matchesType(value, String.valueOf(type)))) return false;
        if (schema.containsKey("const") && !schema.get("const").equals(value)) return false;
        if (schema.get("enum") instanceof List<?> values && !values.contains(value)) return false;

        if (value instanceof Map<?, ?> object) {
            if (!requiredMatches(object, schema)) return false;
            Map<?, ?> properties = schema.get("properties") instanceof Map<?, ?> map ? map : Map.of();
            if (Boolean.FALSE.equals(schema.get("additionalProperties"))) {
                for (Object key : object.keySet()) if (!properties.containsKey(key)) return false;
            }
            for (Map.Entry<?, ?> entry : object.entrySet()) {
                Object childSchema = properties.get(entry.getKey());
                if (childSchema instanceof Map<?, ?> child && !schemaMatches(entry.getValue(), child)) return false;
            }
        }
        if (value instanceof String text) {
            if (schema.get("minLength") instanceof Number min && text.length() < min.intValue()) return false;
            if (schema.get("maxLength") instanceof Number max && text.length() > max.intValue()) return false;
            if (schema.get("pattern") instanceof String pattern && !Pattern.matches(pattern, text)) return false;
        }
        if (value instanceof Number number) {
            if (!Double.isFinite(number.doubleValue())) return false;
            if (schema.get("minimum") instanceof Number min && number.doubleValue() < min.doubleValue()) return false;
            if (schema.get("maximum") instanceof Number max && number.doubleValue() > max.doubleValue()) return false;
        }
        if (value instanceof List<?> items) {
            if (schema.get("maxItems") instanceof Number max && items.size() > max.intValue()) return false;
            if (schema.get("items") instanceof Map<?, ?> itemSchema) {
                for (Object item : items) if (!schemaMatches(item, itemSchema)) return false;
            }
        }
        if (schema.get("anyOf") instanceof List<?> anyOf
            && anyOf.stream().noneMatch(option -> option instanceof Map<?, ?> map && schemaMatches(value, map))) {
            return false;
        }
        if (schema.get("oneOf") instanceof List<?> oneOf
            && oneOf.stream().filter(option -> option instanceof Map<?, ?> map && schemaMatches(value, map)).count() != 1) {
            return false;
        }
        if (schema.get("not") instanceof Map<?, ?> forbidden && schemaMatches(value, forbidden)) return false;
        return true;
    }

    private static boolean conditionMatches(Map<?, ?> object, Map<?, ?> condition) {
        boolean hasCondition = false;
        if (condition.get("required") instanceof List<?> required) {
            hasCondition = true;
            for (Object name : required) {
                if (!(name instanceof String key) || !object.containsKey(key)) return false;
            }
        }
        if (condition.get("properties") instanceof Map<?, ?> properties) {
            hasCondition = true;
            for (Map.Entry<?, ?> entry : properties.entrySet()) {
                if (!(entry.getKey() instanceof String key) || !object.containsKey(key)) return false;
                if (entry.getValue() instanceof Map<?, ?> expected && expected.containsKey("const")
                    && !expected.get("const").equals(object.get(key))) return false;
            }
        }
        return hasCondition;
    }

    private static void checkBound(int actual, Object minimum, Object maximum, String path,
                                   List<Map<String, Object>> diagnostics, String code) {
        if (minimum instanceof Number min && actual < min.intValue()) {
            diagnostics.add(issue(code, path, "at least " + min, String.valueOf(actual)));
        }
        if (maximum instanceof Number max && actual > max.intValue()) {
            diagnostics.add(issue(code, path, "at most " + max, String.valueOf(actual)));
        }
    }

    private static boolean matchesType(Object value, String type) {
        return switch (type) {
            case "object" -> value instanceof Map<?, ?>;
            case "array" -> value instanceof List<?>;
            case "string" -> value instanceof String;
            case "boolean" -> value instanceof Boolean;
            case "integer" -> value instanceof Number number && Double.isFinite(number.doubleValue())
                && number.doubleValue() == Math.rint(number.doubleValue());
            case "number" -> value instanceof Number number && Double.isFinite(number.doubleValue());
            case "null" -> value == null;
            default -> false;
        };
    }

    private static Map<String, Object> issue(String code, String path, String expected, String actual) {
        return AgentJson.object("code", code, "path", path, "expected", expected, "actual", actual);
    }

    private record Operation(String name, String transport, String mutationMode, boolean sessionRequired,
                             boolean gameThread, Map<String, Object> payloadSchema,
                             Map<String, Object> responseSchema) {
        Map<String, Object> describe() {
            return AgentJson.object(
                "operation", name,
                "transport", transport,
                "payloadSchema", payloadSchema,
                "responseSchema", responseSchema,
                "mutability", mutationMode,
                "idempotencyKeyRequired", !"none".equals(mutationMode),
                "idempotencyCondition", "whenCommitTrue".equals(mutationMode) ? "payload.commit == true"
                    : "always".equals(mutationMode) ? "always" : "never",
                "debugSessionRequired", sessionRequired,
                "threadAffinity", gameThread ? "mindustry-application-thread" : "provider-thread"
            );
        }
    }

    public record Validation(boolean valid, List<Map<String, Object>> diagnostics) {}
}
