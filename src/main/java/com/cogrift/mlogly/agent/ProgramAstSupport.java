package com.cogrift.mlogly.agent;

import arc.struct.Seq;
import mindustry.logic.LAssembler;
import mindustry.logic.LStatement;
import mindustry.logic.LStatements;

import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Versioned, line-preserving projection of the native Mindustry MLOG statement AST.
 *
 * Node identifiers are bound to a complete source revision, so a client cannot silently
 * apply a stale edit to a different processor program.
 */
public final class ProgramAstSupport {
    public static final int API_VERSION = 1;
    public static final int MAX_NODES = 4096;
    public static final int MAX_OPERATIONS = 128;
    public static final int MAX_LINE_LENGTH = 8192;

    private ProgramAstSupport() {}

    public static Program parse(String source, boolean privileged) {
        String text = source == null ? "" : source;
        String separator = text.contains("\r\n") ? "\r\n" : text.contains("\r") ? "\r" : "\n";
        String[] lines = text.split("\\r\\n|\\r|\\n", -1);
        if (lines.length > MAX_NODES) throw new IllegalArgumentException("Program exceeds max AST nodes");

        String revision = sha256(text);
        List<Node> nodes = new ArrayList<>(lines.length);
        List<Map<String, Object>> diagnostics = new ArrayList<>();
        int statementCount = 0;

        for (int i = 0; i < lines.length; i++) {
            String line = lines[i];
            if (line.length() > MAX_LINE_LENGTH) {
                diagnostics.add(AgentJson.object("code", "LINE_TOO_LONG", "lineIndex", i));
                nodes.add(new Node(nodeId(revision, i, line), i, "invalid", null, null, line, Map.of()));
                continue;
            }
            if (line.isBlank()) {
                nodes.add(new Node(nodeId(revision, i, line), i, "blank", null, null, line, Map.of()));
                continue;
            }
            if (line.stripLeading().startsWith("#")) {
                nodes.add(new Node(nodeId(revision, i, line), i, "comment", null, null, line, Map.of()));
                continue;
            }

            try {
                Seq<LStatement> parsed = LAssembler.read(line, privileged);
                if (parsed.size != 1 || parsed.first() instanceof LStatements.InvalidStatement) {
                    diagnostics.add(AgentJson.object(
                        "code", parsed.size > 1 ? "MULTIPLE_STATEMENTS_ON_LINE" : "INVALID_STATEMENT",
                        "lineIndex", i));
                    nodes.add(new Node(nodeId(revision, i, line), i, "invalid", null, null, line, Map.of()));
                    continue;
                }

                LStatement statement = parsed.first();
                statementCount++;
                nodes.add(new Node(nodeId(revision, i, line), i, "statement", firstToken(line),
                    statement.getClass().getName(), line, readArguments(statement)));
            } catch (RuntimeException failure) {
                diagnostics.add(AgentJson.object(
                    "code", "STATEMENT_PARSE_FAILED", "lineIndex", i, "message", safeMessage(failure)));
                nodes.add(new Node(nodeId(revision, i, line), i, "invalid", null, null, line, Map.of()));
            }
        }

        return new Program(text, revision, separator, List.copyOf(nodes),
            List.copyOf(diagnostics), statementCount);
    }

    public static PatchResult apply(String source, List<Map<String, Object>> operations, boolean privileged) {
        Program program = parse(source, privileged);
        if (operations == null || operations.isEmpty() || operations.size() > MAX_OPERATIONS) {
            throw new IllegalArgumentException("AST patch must contain 1.." + MAX_OPERATIONS + " operations");
        }

        Map<String, Node> byId = new LinkedHashMap<>();
        for (Node node : program.nodes()) byId.put(node.nodeId(), node);

        Set<String> targeted = new HashSet<>();
        List<ResolvedOperation> resolved = new ArrayList<>(operations.size());
        for (int i = 0; i < operations.size(); i++) {
            Map<String, Object> operation = operations.get(i);
            if (operation == null) throw new IllegalArgumentException("operations[" + i + "] must be an object");

            String type = requiredString(operation, "type");
            String id = requiredString(operation, "nodeId");
            Node node = byId.get(id);
            if (node == null) throw new IllegalArgumentException("Unknown or stale AST nodeId: " + id);
            if (!targeted.add(id)) throw new IllegalArgumentException("Multiple edits target the same AST node");

            if (!Set.of("replace", "delete", "insertBefore", "insertAfter", "setArgument").contains(type)) {
                throw new IllegalArgumentException("Unsupported AST patch operation: " + type);
            }
            if ("setArgument".equals(type) && !"statement".equals(node.kind())) {
                throw new IllegalArgumentException("Only statement nodes have editable arguments");
            }

            String replacement = switch (type) {
                case "replace", "insertBefore", "insertAfter" ->
                    singleLine(requiredString(operation, "source"));
                case "setArgument" -> setArgument(
                    node.source(), requiredString(operation, "argument"), operation.get("value"), privileged);
                default -> null;
            };
            resolved.add(new ResolvedOperation(type, node.lineIndex(), replacement));
        }

        // Descending indexes keep every operation anchored to the original AST snapshot.
        resolved.sort(Comparator.comparingInt(ResolvedOperation::lineIndex).reversed());
        List<String> lines = new ArrayList<>(program.nodes().size() + resolved.size());
        for (Node node : program.nodes()) lines.add(node.source());
        for (ResolvedOperation operation : resolved) {
            int index = operation.lineIndex();
            switch (operation.type()) {
                case "replace", "setArgument" -> lines.set(index, operation.source());
                case "delete" -> lines.remove(index);
                case "insertBefore" -> lines.add(index, operation.source());
                case "insertAfter" -> lines.add(index + 1, operation.source());
                default -> throw new IllegalStateException("Unreachable AST patch operation");
            }
        }

        String result = String.join(program.lineSeparator(), lines);
        Program reparsed = parse(result, privileged);
        return new PatchResult(result, !result.equals(program.source()), resolved.size(),
            reparsed.diagnostics(), reparsed.revision(), reparsed.nodes().size(), reparsed.statementCount());
    }

    private static String setArgument(String source, String argument, Object value, boolean privileged) {
        Seq<LStatement> parsed = LAssembler.read(source, privileged);
        if (parsed.size != 1 || parsed.first() instanceof LStatements.InvalidStatement) {
            throw new IllegalArgumentException("Cannot edit arguments of an invalid MLOG statement");
        }

        LStatement statement = parsed.first();
        final Field field;
        try {
            field = statement.getClass().getField(argument);
        } catch (NoSuchFieldException missing) {
            throw new IllegalArgumentException("Unknown statement argument: " + argument);
        }

        int modifiers = field.getModifiers();
        if (!Modifier.isPublic(modifiers) || Modifier.isStatic(modifiers)
            || Modifier.isFinal(modifiers) || Modifier.isTransient(modifiers)) {
            throw new IllegalArgumentException("Statement argument is not writable: " + argument);
        }

        try {
            field.set(statement, convertValue(field.getType(), value, argument));
            StringBuilder output = new StringBuilder();
            statement.write(output);
            String rewritten = singleLine(output.toString());
            Seq<LStatement> verified = LAssembler.read(rewritten, privileged);
            if (verified.size != 1 || verified.first() instanceof LStatements.InvalidStatement) {
                throw new IllegalArgumentException("Updated statement does not parse as valid MLOG");
            }
            return rewritten;
        } catch (IllegalAccessException failure) {
            throw new IllegalArgumentException("Cannot update statement argument: " + argument);
        }
    }

    private static Object convertValue(Class<?> target, Object value, String name) {
        if (value == null) throw new IllegalArgumentException("Argument value cannot be null: " + name);

        if (target == String.class) {
            if (!(value instanceof String text)) {
                throw new IllegalArgumentException("Argument " + name + " must be a string");
            }
            return LStatement.sanitize(singleLine(text));
        }
        if (target.isEnum()) {
            if (!(value instanceof String text)) {
                throw new IllegalArgumentException("Argument " + name + " must be an enum name");
            }
            for (Object constant : target.getEnumConstants()) {
                if (((Enum<?>) constant).name().equalsIgnoreCase(text)) return constant;
            }
            throw new IllegalArgumentException("Unknown enum value for " + name + ": " + text);
        }
        if (target == boolean.class || target == Boolean.class) {
            if (!(value instanceof Boolean)) throw new IllegalArgumentException("Argument " + name + " must be boolean");
            return value;
        }
        if (value instanceof Number number) {
            if (target == int.class || target == Integer.class) {
                long exact = number.longValue();
                if (number.doubleValue() != exact || exact < Integer.MIN_VALUE || exact > Integer.MAX_VALUE) {
                    throw new IllegalArgumentException("Argument " + name + " must be a 32-bit integer");
                }
                return (int) exact;
            }
            if (target == long.class || target == Long.class) {
                if (number.doubleValue() != number.longValue()) {
                    throw new IllegalArgumentException("Argument " + name + " must be an integer");
                }
                return number.longValue();
            }
            if (target == float.class || target == Float.class) {
                float converted = number.floatValue();
                if (!Float.isFinite(converted)) throw new IllegalArgumentException("Argument " + name + " must be finite");
                return converted;
            }
            if (target == double.class || target == Double.class) {
                double converted = number.doubleValue();
                if (!Double.isFinite(converted)) throw new IllegalArgumentException("Argument " + name + " must be finite");
                return converted;
            }
        }
        throw new IllegalArgumentException("Unsupported argument type for " + name + ": " + target.getSimpleName());
    }

    private static Map<String, Object> readArguments(LStatement statement) {
        List<Field> fields = new ArrayList<>(List.of(statement.getClass().getFields()));
        fields.sort(Comparator.comparing(Field::getName));
        Map<String, Object> result = new LinkedHashMap<>();
        for (Field field : fields) {
            int modifiers = field.getModifiers();
            if (!Modifier.isPublic(modifiers) || Modifier.isStatic(modifiers) || Modifier.isTransient(modifiers)) continue;
            Class<?> type = field.getType();
            if (!(type == String.class || type.isPrimitive() || type.isEnum())) continue;
            try {
                Object value = field.get(statement);
                result.put(field.getName(), value instanceof Enum<?> enumValue ? enumValue.name() : value);
            } catch (IllegalAccessException ignored) {
                // A public field should be readable; omit defensively if a mod uses unusual access rules.
            }
        }
        return result;
    }

    private static String firstToken(String line) {
        String trimmed = line.stripLeading();
        int end = 0;
        while (end < trimmed.length() && !Character.isWhitespace(trimmed.charAt(end))) end++;
        return trimmed.substring(0, end);
    }

    private static String nodeId(String revision, int index, String line) {
        return "n-" + revision.substring(0, 16) + "-" + index + "-" + sha256(line).substring(0, 8);
    }

    private static String singleLine(String value) {
        if (value == null) throw new IllegalArgumentException("MLOG source value is required");
        if (value.indexOf('\n') >= 0 || value.indexOf('\r') >= 0) {
            throw new IllegalArgumentException("AST operation source must contain exactly one line");
        }
        if (value.length() > MAX_LINE_LENGTH) throw new IllegalArgumentException("AST operation line exceeds limit");
        return value;
    }

    private static String requiredString(Map<String, Object> values, String name) {
        Object value = values.get(name);
        if (!(value instanceof String text)) throw new IllegalArgumentException(name + " must be a string");
        return text;
    }

    private static String sha256(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte item : digest) hex.append(String.format("%02x", item & 0xff));
            return hex.toString();
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    private static String safeMessage(Throwable failure) {
        String message = failure.getMessage();
        if (message == null || message.isBlank()) return failure.getClass().getSimpleName();
        return message.length() > 200 ? message.substring(0, 200) : message;
    }

    private record ResolvedOperation(String type, int lineIndex, String source) {}

    public record Node(String nodeId, int lineIndex, String kind, String commandId,
                       String statementType, String source, Map<String, Object> arguments) {
        public Map<String, Object> toMap() {
            return AgentJson.object("nodeId", nodeId, "lineIndex", lineIndex, "kind", kind,
                "commandId", commandId, "statementType", statementType,
                "source", source, "arguments", arguments);
        }
    }

    public record Program(String source, String revision, String lineSeparator,
                          List<Node> nodes, List<Map<String, Object>> diagnostics, int statementCount) {
        public Map<String, Object> toMap() {
            List<Map<String, Object>> serializedNodes = new ArrayList<>(nodes.size());
            for (Node node : nodes) serializedNodes.add(node.toMap());
            return AgentJson.object("astApiVersion", API_VERSION, "programRevision", revision,
                "lineCount", nodes.size(), "statementCount", statementCount,
                "nodes", serializedNodes, "diagnostics", diagnostics);
        }
    }

    public record PatchResult(String source, boolean changed, int operationCount,
                              List<Map<String, Object>> diagnostics, String programRevision,
                              int lineCount, int statementCount) {}
}
