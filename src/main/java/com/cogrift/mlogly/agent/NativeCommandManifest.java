package com.cogrift.mlogly.agent;

import arc.struct.Seq;
import mindustry.ctype.Content;
import mindustry.Vars;
import mindustry.game.Team;
import mindustry.gen.Building;
import mindustry.gen.Unit;
import mindustry.logic.LAssembler;
import mindustry.logic.LStatement;
import mindustry.logic.LStatements;
import mindustry.logic.LVar;
import mindustry.world.blocks.logic.MemoryBlock;

import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Version-pinned native MLOG statement contract for Mindustry v8 build 160.5.
 *
 * The manifest intentionally describes syntax fields and compiler-facing parameter types,
 * not arbitrary Java internals. A native command is schema-complete only when every
 * exposed scalar syntax field is covered by this manifest and its parsed statement class
 * matches the pinned native class.
 */
public final class NativeCommandManifest {
    public static final int VERSION = 1;
    public static final int EFFECT_SCHEMA_VERSION = 1;
    public static final String REVISION = "mindustry-v160.5-native-command-manifest-v1";
    public static final String COST_MODEL_REVISION = "mindustry-v160.5-native-statement-cost-v1";

    private static final Set<String> EFFECTS = Set.of(
        "pure", "readOnly", "idempotentWrite", "nonIdempotentWrite", "blocking", "throws");
    private static final Map<String, Spec> SPECS = new LinkedHashMap<>();

    static {
        add("read", "native", effects("readOnly"), "always", "safe",
            "output:symbol", "target:memory-or-readable", "address:integer");
        add("write", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "input:expression-or-symbol", "target:memory-or-writable", "address:integer");
        add("draw", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "type:enum", "x:number", "y:number", "p1:expression-or-symbol",
            "p2:expression-or-symbol", "p3:expression-or-symbol", "p4:expression-or-symbol");
        add("print", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "value:expression-or-symbol");
        add("printchar", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "value:integer");
        add("format", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "value:expression-or-symbol");
        add("drawflush", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "target:building");
        add("printflush", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "target:building");
        add("getlink", "object", effects("readOnly"), "always", "safe",
            "output:symbol", "address:integer");
        add("control", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "type:enum", "target:building", "p1:expression-or-symbol",
            "p2:expression-or-symbol", "p3:expression-or-symbol", "p4:expression-or-symbol");
        add("radar", "object", effects("readOnly"), "always", "safe",
            "target1:enum", "target2:enum", "target3:enum", "sort:enum",
            "radar:building", "sortOrder:number", "output:symbol");
        add("sensor", "native", effects("readOnly"), "always", "safe",
            "to:symbol", "from:senseable", "type:senseable-property");
        add("set", "native", effects("pure"), "always", "safe",
            "to:symbol", "from:expression-or-symbol");
        add("op", "number", effects("pure"), "always", "safe",
            "op:enum", "dest:symbol", "a:expression-or-symbol", "b:expression-or-symbol");
        add("select", "native", effects("pure"), "always", "safe",
            "result:symbol", "op:enum", "comp0:expression-or-symbol",
            "comp1:expression-or-symbol", "a:expression-or-symbol", "b:expression-or-symbol");
        add("wait", "void", effects("blocking"), "conditional", "safe",
            "value:number");
        add("stop", "void", effects("blocking"), "always", "safe");
        add("lookup", "content", effects("readOnly"), "always", "safe",
            "type:enum", "result:symbol", "id:integer");
        add("packcolor", "number", effects("pure"), "always", "safe",
            "result:symbol", "r:number", "g:number", "b:number", "a:number");
        add("unpackcolor", "void", effects("pure"), "always", "safe",
            "r:symbol", "g:symbol", "b:symbol", "a:symbol", "value:expression-or-symbol");
        add("end", "void", effects("pure"), "always", "safe");
        add("jump", "void", effects("pure"), "always", "safe",
            "op:enum", "value:expression-or-symbol", "compare:expression-or-symbol");
        add("ubind", "unit", effects("pure"), "always", "safe",
            "type:unit-type");
        add("ucontrol", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "type:enum", "p1:expression-or-symbol", "p2:expression-or-symbol",
            "p3:expression-or-symbol", "p4:expression-or-symbol", "p5:expression-or-symbol");
        add("uradar", "unit", effects("readOnly"), "always", "safe",
            "target1:enum", "target2:enum", "target3:enum", "sort:enum",
            "radar:unit", "sortOrder:number", "output:symbol");
        add("ulocate", "native", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "locate:enum", "flag:enum", "enemy:boolean", "ore:item-type",
            "outX:symbol", "outY:symbol", "outFound:symbol", "outBuild:symbol");
        add("query", "native", effects("readOnly"), "always", "safe",
            "shape:enum", "type:enum", "team:team", "x:number", "y:number", "w:number", "h:number");
        add("getblock", "building", effects("readOnly"), "always", "safe",
            "layer:enum", "result:symbol", "x:integer", "y:integer");
        add("setblock", "void", effects("idempotentWrite"), "always", "safe",
            "layer:enum", "block:building-type", "x:integer", "y:integer",
            "team:team", "rotation:integer");
        add("spawn", "unit", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "type:unit-type", "x:number", "y:number", "rotation:number",
            "team:team", "result:symbol", "effect:boolean");
        add("bullet", "bullet", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "result:symbol", "from:unit-type", "index:integer", "x:number", "y:number",
            "rotation:number", "team:team", "owner:unit", "damage:number",
            "velocityScl:number", "lifeScl:number", "aimX:number", "aimY:number");
        add("status", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "clear:boolean", "effect:status-effect", "unit:unit", "duration:number");
        add("weathersense", "boolean", effects("readOnly"), "always", "safe",
            "to:symbol", "weather:weather");
        add("weatherset", "void", effects("idempotentWrite"), "always", "safe",
            "weather:weather", "state:boolean");
        add("spawnwave", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "x:number", "y:number", "natural:boolean");
        add("setrule", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "rule:enum", "value:expression-or-symbol", "p1:expression-or-symbol",
            "p2:expression-or-symbol", "p3:expression-or-symbol", "p4:expression-or-symbol");
        add("message", "boolean", effects("nonIdempotentWrite", "blocking"), "afterCommit", "unsafe",
            "type:enum", "duration:number", "outSuccess:symbol");
        add("cutscene", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "action:enum", "p1:expression-or-symbol", "p2:expression-or-symbol",
            "p3:expression-or-symbol", "p4:expression-or-symbol");
        add("effect", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "type:string", "x:number", "y:number", "sizerot:number",
            "color:color", "data:expression-or-symbol");
        add("explosion", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "team:team", "x:number", "y:number", "radius:number", "damage:number",
            "air:boolean", "ground:boolean", "pierce:boolean", "effect:boolean");
        add("setrate", "void", effects("idempotentWrite"), "always", "safe",
            "amount:number");
        add("fetch", "native", effects("readOnly"), "always", "safe",
            "type:enum", "result:symbol", "team:team", "index:integer", "extra:content");
        add("sync", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "variable:symbol");
        add("clientdata", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "channel:string", "value:expression-or-symbol", "reliable:boolean");
        add("getflag", "boolean", effects("readOnly"), "always", "safe",
            "result:symbol", "flag:string");
        add("setflag", "void", effects("idempotentWrite"), "always", "safe",
            "flag:string", "value:boolean");
        add("setprop", "void", effects("idempotentWrite"), "always", "safe",
            "type:property-key", "of:settable", "value:expression-or-symbol");
        add("playsound", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "positional:boolean", "id:sound", "volume:number", "pitch:number", "pan:number",
            "x:number", "y:number", "limit:boolean");
        add("playmusic", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "name:string", "interrupt:boolean");
        add("setmarker", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "type:enum", "id:integer", "p1:expression-or-symbol",
            "p2:expression-or-symbol", "p3:expression-or-symbol");
        add("makemarker", "void", effects("idempotentWrite"), "always", "safe",
            "type:marker-type", "id:integer", "x:number", "y:number", "replace:boolean");
        add("localeprint", "void", effects("nonIdempotentWrite"), "afterCommit", "unsafe",
            "value:string");
    }

    private NativeCommandManifest() {}

    private static List<String> effects(String... values) {
        return List.of(values);
    }

    private static void add(String commandId, String outputType, List<String> effectClasses,
                            String safePointAfter, String replayPolicy, String... arguments) {
        Map<String, String> argumentTypes = new LinkedHashMap<>();
        for (String item : arguments) {
            int separator = item.indexOf(':');
            if (separator <= 0 || separator == item.length() - 1) {
                throw new ExceptionInInitializerError("Invalid native argument descriptor for " + commandId);
            }
            String name = item.substring(0, separator);
            String type = item.substring(separator + 1);
            if (argumentTypes.putIfAbsent(name, type) != null) {
                throw new ExceptionInInitializerError("Duplicate native argument " + commandId + "." + name);
            }
        }
        Spec spec = new Spec(outputType, effectClasses, safePointAfter, replayPolicy, argumentTypes);
        if (SPECS.putIfAbsent(commandId, spec) != null) {
            throw new ExceptionInInitializerError("Duplicate native command manifest entry: " + commandId);
        }
    }

    public static boolean contains(String commandId) {
        return SPECS.containsKey(commandId);
    }

    public static Set<String> commandIds() {
        return Set.copyOf(SPECS.keySet());
    }

    public static String revision() {
        return REVISION;
    }

    public static int version() {
        return VERSION;
    }

    public static Map<String, Object> describe(String commandId, Class<?> statementType,
                                               LStatement statement, String syntax) {
        Spec spec = SPECS.get(commandId);
        if (spec == null || statement == null || statementType == null) return null;

        List<Map<String, Object>> arguments = new ArrayList<>();
        Set<String> foundFields = new LinkedHashSet<>();
        List<Field> fields = publicInstanceFields(statementType);
        boolean complete = true;

        for (Map.Entry<String, String> argument : spec.arguments().entrySet()) {
            Field field;
            try {
                field = statementType.getField(argument.getKey());
            } catch (NoSuchFieldException missing) {
                complete = false;
                arguments.add(AgentJson.object(
                    "name", argument.getKey(),
                    "type", argument.getValue(),
                    "required", true,
                    "available", false,
                    "diagnostic", "MANIFEST_FIELD_MISSING"));
                continue;
            }

            foundFields.add(field.getName());
            Object defaultValue;
            try {
                defaultValue = field.get(statement);
            } catch (IllegalAccessException unreadable) {
                complete = false;
                defaultValue = null;
            }
            Map<String, Object> descriptor = argumentDescriptor(field, defaultValue, argument.getValue());
            arguments.add(descriptor);
        }

        for (Field field : fields) {
            if (isInternalField(field)) continue;
            if (!foundFields.contains(field.getName())) {
                complete = false;
            }
        }

        boolean privileged = statement.privileged();
        CommandSchemaRegistry.EffectMetadata effects = new CommandSchemaRegistry.EffectMetadata(
            spec.effectClasses(), spec.safePointAfter(), spec.replayPolicy(),
            new CommandSchemaRegistry.CostModel(COST_MODEL_REVISION, 1, "exact"));

        return AgentJson.object(
            "commandId", commandId,
            "source", "mindustry-v160.5",
            "sourceClass", statementType.getName(),
            "displayName", statement.name(),
            "syntax", syntax,
            "category", statement.category() == null ? "unknown" : statement.category().name,
            "privileged", privileged,
            "nonPrivileged", statement.nonPrivileged(),
            "schemaAvailable", true,
            "schemaComplete", complete,
            "minArgs", arguments.size(),
            "maxArgs", arguments.size(),
            "argumentCount", arguments.size(),
            "arguments", arguments,
            "outputType", spec.outputType(),
            "effectSchemaVersion", EFFECT_SCHEMA_VERSION,
            "nativeManifestRevision", REVISION,
            "effectMetadataAvailable", true,
            "nativeManifestAvailable", true,
            "requiredCapabilities", privileged
                ? List.of("privileged-processor", "world-processor")
                : List.of("logic-processor"),
            "semanticValidatorAvailable", true,
            "effectClasses", effects.effectClasses(),
            "effectClass", effects.effectClasses().size() == 1
                ? effects.effectClasses().get(0) : "composite",
            "safePointAfter", effects.safePointAfter(),
            "replayPolicy", effects.replayPolicy(),
            "costModel", AgentJson.object(
                "available", true,
                "scope", "native-statement",
                "modelRevision", COST_MODEL_REVISION,
                "instructionEstimate", 1,
                "estimateKind", "exact")
        );
    }

    private static Map<String, Object> argumentDescriptor(Field field, Object defaultValue, String parameterType) {
        Class<?> javaType = field.getType();
        if (javaType.isEnum()) {
            List<String> values = new ArrayList<>();
            for (Object value : javaType.getEnumConstants()) values.add(((Enum<?>) value).name());
            return AgentJson.object(
                "name", field.getName(),
                "type", "enum",
                "parameterType", "enum",
                "javaType", javaType.getName(),
                "required", true,
                "enumValues", values,
                "defaultValue", defaultValue == null ? null : ((Enum<?>) defaultValue).name(),
                "description", "Native " + javaType.getSimpleName() + " selector.");
        }

        String type = javaType == String.class ? parameterType
            : javaType == boolean.class || javaType == Boolean.class ? "boolean"
            : javaType == int.class || javaType == Integer.class ? "integer"
            : javaType == float.class || javaType == Float.class
                || javaType == double.class || javaType == Double.class ? "number"
            : "native";

        Object jsonDefault = defaultValue instanceof Enum<?> enumValue ? enumValue.name()
            : defaultValue instanceof String || defaultValue instanceof Number
                || defaultValue instanceof Boolean ? defaultValue : null;

        return AgentJson.object(
            "name", field.getName(),
            "type", type,
            "parameterType", parameterType,
            "javaType", javaType.getName(),
            "required", true,
            "defaultValue", jsonDefault,
            "description", "Native " + parameterType + " argument.");
    }

    public static Validation validateStatement(String commandId, LStatement statement) {
        Spec spec = SPECS.get(commandId);
        if (spec == null || statement == null) {
            return new Validation(false, false, List.of(AgentJson.object(
                "code", "NATIVE_SCHEMA_UNAVAILABLE",
                "message", "No pinned native manifest entry or parsed statement is available.")));
        }

        List<Map<String, Object>> diagnostics = new ArrayList<>();
        boolean complete = true;
        for (Map.Entry<String, String> argument : spec.arguments().entrySet()) {
            Field field;
            try {
                field = statement.getClass().getField(argument.getKey());
            } catch (NoSuchFieldException missing) {
                complete = false;
                diagnostics.add(AgentJson.object(
                    "code", "NATIVE_ARGUMENT_FIELD_MISSING",
                    "argument", argument.getKey(),
                    "expectedType", argument.getValue()));
                continue;
            }

            final Object value;
            try {
                value = field.get(statement);
            } catch (IllegalAccessException unreadable) {
                complete = false;
                diagnostics.add(AgentJson.object(
                    "code", "NATIVE_ARGUMENT_FIELD_UNREADABLE",
                    "argument", argument.getKey()));
                continue;
            }

            Map<String, Object> result = validateValue(argument.getKey(), argument.getValue(), field, value);
            if (result != null) {
                diagnostics.add(result);
                if (Boolean.FALSE.equals(result.get("complete"))) complete = false;
            }
        }

        for (Field field : publicInstanceFields(statement.getClass())) {
            if (isInternalField(field) || spec.arguments().containsKey(field.getName())) continue;
            diagnostics.add(AgentJson.object(
                "code", "NATIVE_ARGUMENT_NOT_IN_MANIFEST",
                "argument", field.getName(),
                "javaType", field.getType().getName()));
            complete = false;
        }
        boolean valid = diagnostics.stream().noneMatch(diagnostic ->
            !Boolean.FALSE.equals(diagnostic.get("complete")));
        return new Validation(complete, valid, List.copyOf(diagnostics));
    }

    private static Map<String, Object> validateValue(String name, String expectedType, Field field, Object value) {
        if (value == null) {
            return diagnostic("NATIVE_ARGUMENT_NULL", name, expectedType, "null", true);
        }

        Class<?> declared = field.getType();
        if (declared.isEnum()) {
            return value instanceof Enum<?> ? null
                : diagnostic("NATIVE_ARGUMENT_TYPE_MISMATCH", name, "enum", value.getClass().getSimpleName(), true);
        }
        if (declared == boolean.class || declared == Boolean.class) {
            return value instanceof Boolean ? null
                : diagnostic("NATIVE_ARGUMENT_TYPE_MISMATCH", name, "boolean", value.getClass().getSimpleName(), true);
        }
        if (!(value instanceof String text)) {
            return diagnostic("NATIVE_ARGUMENT_TYPE_MISMATCH", name, expectedType, value.getClass().getSimpleName(), true);
        }

        if (isNumericType(expectedType)) return validateNumeric(name, expectedType, text);
        if ("boolean".equals(expectedType)) return validateBoolean(name, text);

        TokenValue resolved = resolveToken(text);
        if (isReferenceType(expectedType)) {
            if (!resolved.known()) return unresolved("NATIVE_ARGUMENT_REFERENCE_UNRESOLVED", name, expectedType);
            if (!resolved.object()) return diagnostic(
                "NATIVE_ARGUMENT_REFERENCE_TYPE_MISMATCH", name, expectedType, "number", true);
            Object constant = resolved.objectValue();
            if (constant == null || matchesReference(expectedType, constant)) return null;
            return diagnostic("NATIVE_ARGUMENT_REFERENCE_TYPE_MISMATCH", name,
                expectedType, constant.getClass().getSimpleName(), true);
        }
        if ("symbol".equals(expectedType)) {
            if (text.isBlank() || text.chars().anyMatch(Character::isWhitespace)) {
                return diagnostic("NATIVE_ARGUMENT_SYMBOL_INVALID", name, "symbol", text, true);
            }
            if (resolved.known()) return diagnostic("NATIVE_ARGUMENT_OUTPUT_NOT_WRITABLE",
                name, "writable-symbol", resolved.object() ? typeName(resolved.objectValue()) : "constant", true);
            return null;
        }
        if ("expression-or-symbol".equals(expectedType)) {
            return resolved.known() ? null : unresolved(
                "NATIVE_ARGUMENT_EXPRESSION_UNRESOLVED", name, expectedType);
        }
        if ("color".equals(expectedType)) {
            if (!resolved.known()) return unresolved("NATIVE_ARGUMENT_COLOR_UNRESOLVED", name, expectedType);
            return resolved.object()
                ? diagnostic("NATIVE_ARGUMENT_TYPE_MISMATCH", name, "color", typeName(resolved.objectValue()), true)
                : null;
        }
        if ("property-key".equals(expectedType) || "senseable-property".equals(expectedType)) {
            if (!resolved.known()) return unresolved("NATIVE_ARGUMENT_PROPERTY_UNRESOLVED", name, expectedType);
            Object constant = resolved.objectValue();
            if (constant == null || constant instanceof mindustry.logic.LAccess || constant instanceof Content) return null;
            return diagnostic("NATIVE_ARGUMENT_PROPERTY_INVALID", name, expectedType, typeName(constant), true);
        }
        if ("settable".equals(expectedType)) {
            if (!resolved.known()) return unresolved("NATIVE_ARGUMENT_REFERENCE_UNRESOLVED", name, expectedType);
            Object constant = resolved.objectValue();
            if (constant == null || constant instanceof Building || constant instanceof Unit) return null;
            return diagnostic("NATIVE_ARGUMENT_REFERENCE_TYPE_MISMATCH", name, expectedType, typeName(constant), true);
        }
        if ("string".equals(expectedType)) {
            if (!resolved.known()) return unresolved("NATIVE_ARGUMENT_STRING_UNRESOLVED", name, expectedType);
            if (resolved.object() && resolved.objectValue() instanceof String) return null;
            return diagnostic("NATIVE_ARGUMENT_TYPE_MISMATCH", name, "string", typeName(resolved.value()), true);
        }
        if ("marker-type".equals(expectedType) || "sound".equals(expectedType)) {
            return unresolved("NATIVE_ARGUMENT_DOMAIN_UNRESOLVED", name, expectedType);
        }
        return unresolved("NATIVE_ARGUMENT_VALIDATOR_MISSING", name, expectedType);
    }

    private static Map<String, Object> validateNumeric(String name, String expectedType, String text) {
        TokenValue value = resolveToken(text);
        if (!value.known()) return unresolved(
            "NATIVE_ARGUMENT_NUMERIC_EXPRESSION_UNRESOLVED", name, expectedType);
        if (value.object()) return diagnostic(
            "NATIVE_ARGUMENT_TYPE_MISMATCH", name, expectedType, typeName(value.objectValue()), true);
        double numeric = value.numberValue();
        if (!Double.isFinite(numeric)) return diagnostic(
            "NATIVE_ARGUMENT_NOT_FINITE", name, expectedType, String.valueOf(numeric), true);
        if ("integer".equals(expectedType) && numeric != Math.rint(numeric)) {
            return AgentJson.object("code", "NATIVE_ARGUMENT_INTEGER_REQUIRED",
                "argument", name, "expectedType", expectedType, "value", numeric, "complete", true);
        }
        return null;
    }

    private static Map<String, Object> validateBoolean(String name, String text) {
        TokenValue value = resolveToken(text);
        if (!value.known()) return unresolved("NATIVE_ARGUMENT_BOOLEAN_UNRESOLVED", name, "boolean");
        return value.object()
            ? diagnostic("NATIVE_ARGUMENT_TYPE_MISMATCH", name, "boolean", typeName(value.objectValue()), true)
            : null;
    }

    private static TokenValue resolveToken(String token) {
        if (Vars.logicVars != null) {
            LVar parsed = new LAssembler().var(token);
            if (!parsed.constant) return TokenValue.unknown();
            return parsed.isobj
                ? TokenValue.object(parsed.obj())
                : TokenValue.number(parsed.numval);
        }

        if (token.length() >= 2 && token.startsWith("\"") && token.endsWith("\"")) {
            return TokenValue.object(token.substring(1, token.length() - 1));
        }
        if ("true".equalsIgnoreCase(token)) return TokenValue.number(1d);
        if ("false".equalsIgnoreCase(token)) return TokenValue.number(0d);

        try {
            double value = Double.parseDouble(token);
            return Double.isFinite(value) ? TokenValue.number(value) : TokenValue.unknown();
        } catch (NumberFormatException ignored) {
            // MLOG accepts additional integer literal forms.
        }

        try {
            boolean negative = token.startsWith("-");
            boolean positive = token.startsWith("+");
            int prefix = negative || positive ? 3 : 2;
            if (token.startsWith("0x") || token.startsWith("+0x") || token.startsWith("-0x")) {
                long value = Long.parseUnsignedLong(token.substring(prefix), 16);
                return TokenValue.number(negative ? -((double) value) : value);
            }
            if (token.startsWith("0b") || token.startsWith("+0b") || token.startsWith("-0b")) {
                long value = Long.parseUnsignedLong(token.substring(prefix), 2);
                return TokenValue.number(negative ? -((double) value) : value);
            }
        } catch (NumberFormatException ignored) {
            return TokenValue.unknown();
        }
        return TokenValue.unknown();
    }

    private static Map<String, Object> unresolved(String code, String name, String expectedType) {
        return AgentJson.object("code", code, "argument", name, "expectedType", expectedType,
            "complete", false, "message", "The value depends on runtime processor/game state.");
    }

    private static Map<String, Object> diagnostic(String code, String name, String expectedType,
                                                  String actualType, boolean complete) {
        return AgentJson.object("code", code, "argument", name, "expectedType", expectedType,
            "actualType", actualType, "complete", complete);
    }

    private static String typeName(Object value) {
        return value == null ? "null" : value.getClass().getSimpleName();
    }

    private record TokenValue(boolean known, boolean object, Object objectValue, double numberValue) {
        static TokenValue unknown() { return new TokenValue(false, false, null, Double.NaN); }
        static TokenValue object(Object value) { return new TokenValue(true, true, value, Double.NaN); }
        static TokenValue number(double value) { return new TokenValue(true, false, null, value); }
        Object value() { return object ? objectValue : numberValue; }
    }

    private static boolean isNumericType(String type) {
        return "number".equals(type) || "integer".equals(type);
    }

    private static boolean isReferenceType(String type) {
        return Set.of("building", "unit", "team", "content", "memory-or-readable",
            "memory-or-writable", "senseable", "item-type", "unit-type", "building-type",
            "status-effect", "weather").contains(type);
    }

    private static boolean matchesReference(String type, Object value) {
        return switch (type) {
            case "building" -> value instanceof Building;
            case "unit" -> value instanceof Unit;
            case "team" -> value instanceof Team;
            case "content" -> value instanceof Content;
            case "item-type" -> hasContentType(value, "item");
            case "unit-type" -> hasContentType(value, "unit");
            case "building-type" -> hasContentType(value, "block");
            case "status-effect" -> hasContentType(value, "status");
            case "weather" -> hasContentType(value, "weather");
            case "memory-or-readable" -> value instanceof MemoryBlock.MemoryBuild
                || value instanceof mindustry.logic.LReadable;
            case "memory-or-writable" -> value instanceof MemoryBlock.MemoryBuild
                || value instanceof mindustry.logic.LWritable;
            case "senseable" -> value instanceof mindustry.logic.Senseable
                || value instanceof Content;
            default -> true;
        };
    }

    private static boolean hasContentType(Object value, String expected) {
        return value instanceof Content content
            && content.getContentType().name().equalsIgnoreCase(expected);
    }

    private static List<Field> publicInstanceFields(Class<?> type) {
        List<Field> result = new ArrayList<>(Arrays.asList(type.getFields()));
        result.removeIf(NativeCommandManifest::isInternalField);
        return result;
    }

    private static boolean isInternalField(Field field) {
        int modifiers = field.getModifiers();
        return Modifier.isStatic(modifiers) || Modifier.isTransient(modifiers)
            || field.isSynthetic() || "destIndex".equals(field.getName());
    }

    public record Validation(boolean complete, boolean valid, List<Map<String, Object>> diagnostics) {}
    private record Spec(String outputType, List<String> effectClasses, String safePointAfter,
                        String replayPolicy, Map<String, String> arguments) {}
}
