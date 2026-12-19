package com.cogrift.mlogly.agent;

import mindustry.logic.LAssembler;
import mindustry.logic.LStatement;
import mindustry.logic.LStatements;
import org.junit.jupiter.api.Test;

import java.lang.reflect.Constructor;
import java.lang.reflect.Modifier;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.*;

class NativeCommandManifestTest {

    @Test
    void manifestCoversEveryExecutableNativeStatementAndNoEditorOnlyPseudoCommands() throws Exception {
        Set<String> discovered = new LinkedHashSet<>();
        Map<String, LStatement> statements = new LinkedHashMap<>();
        Map<String, Class<?>> classes = new LinkedHashMap<>();

        for (Class<?> type : LStatements.class.getDeclaredClasses()) {
            if (!LStatement.class.isAssignableFrom(type) || Modifier.isAbstract(type.getModifiers())) continue;
            if (type == LStatements.CommentStatement.class || type == LStatements.InvalidStatement.class) continue;

            Constructor<?> constructor = type.getDeclaredConstructor();
            constructor.setAccessible(true);
            LStatement statement = (LStatement) constructor.newInstance();
            StringBuilder serialized = new StringBuilder();
            statement.write(serialized);
            String syntax = serialized.toString().trim();
            String commandId = syntax.split("\\s+", 2)[0].toLowerCase();
            discovered.add(commandId);
            statements.put(commandId, statement);
            classes.put(commandId, type);
        }

        assertEquals(discovered, NativeCommandManifest.commandIds());
        assertFalse(discovered.contains("#"));
        assertFalse(discovered.contains("noop"));

        for (String commandId : discovered) {
            LStatement statement = statements.get(commandId);
            StringBuilder serialized = new StringBuilder();
            statement.write(serialized);
            Map<String, Object> descriptor = NativeCommandManifest.describe(
                commandId, classes.get(commandId), statement, serialized.toString().trim());

            assertNotNull(descriptor, commandId);
            assertEquals(Boolean.TRUE, descriptor.get("schemaAvailable"), commandId);
            assertEquals(Boolean.TRUE, descriptor.get("schemaComplete"), commandId);
            assertEquals(Boolean.TRUE, descriptor.get("nativeManifestAvailable"), commandId);
            assertEquals(Boolean.TRUE, descriptor.get("effectMetadataAvailable"), commandId);
            assertEquals(NativeCommandManifest.revision(), descriptor.get("nativeManifestRevision"));
            assertNotEquals(List.of("unclassified"), descriptor.get("effectClasses"), commandId);

            Map<?, ?> cost = (Map<?, ?>) descriptor.get("costModel");
            assertEquals(Boolean.TRUE, cost.get("available"), commandId);
            assertEquals(1, cost.get("instructionEstimate"), commandId);
            assertEquals("exact", cost.get("estimateKind"), commandId);
            assertEquals("native-statement", cost.get("scope"), commandId);

            @SuppressWarnings("unchecked")
            List<Map<String, Object>> arguments = (List<Map<String, Object>>) descriptor.get("arguments");
            assertEquals(descriptor.get("minArgs"), arguments.size(), commandId);
            assertEquals(descriptor.get("maxArgs"), arguments.size(), commandId);
            Set<String> names = new LinkedHashSet<>();
            for (Map<String, Object> argument : arguments) {
                String name = String.valueOf(argument.get("name"));
                assertTrue(names.add(name), commandId + "." + name);
                assertTrue(argument.containsKey("parameterType"), commandId + "." + name);
                assertEquals(Boolean.TRUE, argument.get("required"), commandId + "." + name);
                if ("enum".equals(argument.get("type"))) {
                    assertFalse(((List<?>) argument.get("enumValues")).isEmpty(), commandId + "." + name);
                    assertTrue(((List<?>) argument.get("enumValues"))
                        .contains(argument.get("defaultValue")), commandId + "." + name);
                }
            }
        }
    }

    @Test
    void exposesExactEnumDomainsAndPinnedNativeEffectMetadata() {
        LStatement radar = LAssembler.read("radar enemy any any distance turret1 1 result", false).first();
        NativeCommandManifest.Validation radarValidation =
            NativeCommandManifest.validateStatement("radar", radar);
        assertTrue(radarValidation.valid(), radarValidation.diagnostics().toString());
        assertFalse(radarValidation.complete(), radarValidation.diagnostics().toString());
        assertTrue(radarValidation.diagnostics().stream()
            .anyMatch(diagnostic -> "NATIVE_ARGUMENT_REFERENCE_UNRESOLVED".equals(diagnostic.get("code"))));

        LStatement wait = LAssembler.read("wait 0.5", false).first();
        NativeCommandManifest.Validation waitValidation =
            NativeCommandManifest.validateStatement("wait", wait);
        assertTrue(waitValidation.valid(), waitValidation.diagnostics().toString());
        assertTrue(waitValidation.complete(), waitValidation.diagnostics().toString());

        Map<String, Object> write = NativeCommandManifest.describe(
            "write", LStatements.WriteStatement.class, new LStatements.WriteStatement(), "write result cell1 0");
        assertEquals(List.of("nonIdempotentWrite"), write.get("effectClasses"));
        assertEquals("afterCommit", write.get("safePointAfter"));
        assertEquals("unsafe", write.get("replayPolicy"));

        Map<String, Object> read = NativeCommandManifest.describe(
            "read", LStatements.ReadStatement.class, new LStatements.ReadStatement(), "read result cell1 0");
        assertEquals(List.of("readOnly"), read.get("effectClasses"));
        assertEquals("safe", read.get("replayPolicy"));

        Map<String, Object> waitDescriptor = NativeCommandManifest.describe(
            "wait", LStatements.WaitStatement.class, new LStatements.WaitStatement(), "wait 0.5");
        assertEquals(List.of("blocking"), waitDescriptor.get("effectClasses"));
        assertEquals("conditional", waitDescriptor.get("safePointAfter"));
    }

    @Test
    void distinguishesInvalidStaticArgumentsFromUnresolvedRuntimeValues() {
        LStatement validWait = LAssembler.read("wait 0.5", false).first();
        NativeCommandManifest.Validation valid =
            NativeCommandManifest.validateStatement("wait", validWait);
        assertTrue(valid.valid(), valid.diagnostics().toString());
        assertTrue(valid.complete(), valid.diagnostics().toString());

        LStatement invalidWait = LAssembler.read("wait \"not-a-number\"", false).first();
        NativeCommandManifest.Validation invalid =
            NativeCommandManifest.validateStatement("wait", invalidWait);
        assertFalse(invalid.valid());
        assertTrue(invalid.diagnostics().stream()
            .anyMatch(diagnostic -> "NATIVE_ARGUMENT_TYPE_MISMATCH".equals(diagnostic.get("code"))));

        LStatement dynamicWait = LAssembler.read("wait delay", false).first();
        NativeCommandManifest.Validation dynamic =
            NativeCommandManifest.validateStatement("wait", dynamicWait);
        assertTrue(dynamic.valid(), dynamic.diagnostics().toString());
        assertFalse(dynamic.complete());
        assertTrue(dynamic.diagnostics().stream()
            .anyMatch(diagnostic -> "NATIVE_ARGUMENT_NUMERIC_EXPRESSION_UNRESOLVED".equals(diagnostic.get("code"))));
    }

    @Test
    void usesTheCompilerEffectJoinAlgebraWithoutGuessingUnknowns() {
        assertEquals(List.of("nonIdempotentWrite", "blocking", "throws"),
            CommandSchemaRegistry.joinEffectClasses(
                List.of("pure", "idempotentWrite", "blocking"),
                List.of("nonIdempotentWrite", "throws")));
        assertEquals(List.of("readOnly", "blocking"),
            CommandSchemaRegistry.joinEffectClasses(
                List.of("readOnly"), List.of("blocking")));
    }
}
