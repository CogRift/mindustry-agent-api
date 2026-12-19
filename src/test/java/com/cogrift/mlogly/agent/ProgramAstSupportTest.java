package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

class ProgramAstSupportTest {

    @Test
    void parsesNativeStatementsAndPreservesCommentsAndBlankLines() {
        String source = "# header\nset x 1\n\nprint x\n";
        ProgramAstSupport.Program program = ProgramAstSupport.parse(source, false);

        assertEquals(source, program.source());
        assertEquals(5, program.nodes().size());
        assertEquals(2, program.statementCount());
        assertTrue(program.diagnostics().isEmpty());
        assertEquals("comment", program.nodes().get(0).kind());
        assertEquals("statement", program.nodes().get(1).kind());
        assertEquals("set", program.nodes().get(1).commandId());
        assertEquals("x", program.nodes().get(1).arguments().get("to"));
        assertEquals("blank", program.nodes().get(2).kind());
        assertEquals("print", program.nodes().get(3).commandId());
        assertEquals("blank", program.nodes().get(4).kind());
    }

    @Test
    void nodeIdsAreRevisionBoundAndStableWithinASnapshot() {
        var first = ProgramAstSupport.parse("set x 1\n", false);
        var same = ProgramAstSupport.parse("set x 1\n", false);
        var changed = ProgramAstSupport.parse("set x 2\n", false);

        assertEquals(first.revision(), same.revision());
        assertEquals(first.nodes().get(0).nodeId(), same.nodes().get(0).nodeId());
        assertNotEquals(first.nodes().get(0).nodeId(), changed.nodes().get(0).nodeId());
    }

    @Test
    void editsNativeStatementArgumentsAndReturnsReparsedPreview() {
        var program = ProgramAstSupport.parse("set x 1\n", false);
        var patch = ProgramAstSupport.apply(program.source(), List.of(
            AgentJson.object("type", "setArgument", "nodeId", program.nodes().get(0).nodeId(),
                "argument", "to", "value", "target")
        ), false);

        assertTrue(patch.changed());
        assertEquals(1, patch.operationCount());
        assertEquals("set target 1\n", patch.source());
        assertTrue(patch.diagnostics().isEmpty());
        assertEquals(1, patch.statementCount());
        assertNotEquals(program.revision(), patch.programRevision());
    }

    @Test
    void supportsInsertReplaceAndDeleteAgainstOriginalNodeIndexes() {
        String source = "set a 1\nset b 2\nset c 3";
        var program = ProgramAstSupport.parse(source, false);
        var patch = ProgramAstSupport.apply(source, List.of(
            AgentJson.object("type", "insertBefore", "nodeId", program.nodes().get(0).nodeId(), "source", "set x 0"),
            AgentJson.object("type", "replace", "nodeId", program.nodes().get(1).nodeId(), "source", "set b 20"),
            AgentJson.object("type", "delete", "nodeId", program.nodes().get(2).nodeId())
        ), false);

        assertEquals("set x 0\nset a 1\nset b 20", patch.source());
        assertTrue(patch.diagnostics().isEmpty());
        assertEquals(3, patch.statementCount());
    }

    @Test
    void rejectsStaleAndDuplicateTargets() {
        var program = ProgramAstSupport.parse("set x 1\n", false);
        var other = ProgramAstSupport.parse("set x 2\n", false);

        assertThrows(IllegalArgumentException.class, () -> ProgramAstSupport.apply(program.source(), List.of(
            AgentJson.object("type", "delete", "nodeId", other.nodes().get(0).nodeId())
        ), false));

        assertThrows(IllegalArgumentException.class, () -> ProgramAstSupport.apply(program.source(), List.of(
            AgentJson.object("type", "delete", "nodeId", program.nodes().get(0).nodeId()),
            AgentJson.object("type", "replace", "nodeId", program.nodes().get(0).nodeId(), "source", "set y 2")
        ), false));
    }

    @Test
    void rejectsMultiLineInjectionAndNonEditableArguments() {
        var program = ProgramAstSupport.parse("set x 1\n", false);
        assertThrows(IllegalArgumentException.class, () -> ProgramAstSupport.apply(program.source(), List.of(
            AgentJson.object("type", "replace", "nodeId", program.nodes().get(0).nodeId(),
                "source", "set a 1\nstop")
        ), false));
        assertThrows(IllegalArgumentException.class, () -> ProgramAstSupport.apply(program.source(), List.of(
            AgentJson.object("type", "setArgument", "nodeId", program.nodes().get(0).nodeId(),
                "argument", "class", "value", "x")
        ), false));
    }

    @Test
    void enforcesOperationAndNodeBounds() {
        assertThrows(IllegalArgumentException.class, () -> ProgramAstSupport.apply("set x 1", List.of(), false));
        assertThrows(IllegalArgumentException.class, () -> ProgramAstSupport.apply("set x 1",
            java.util.Collections.nCopies(ProgramAstSupport.MAX_OPERATIONS + 1,
                AgentJson.object("type", "delete", "nodeId", "missing")), false));

        StringBuilder oversized = new StringBuilder();
        for (int i = 0; i <= ProgramAstSupport.MAX_NODES; i++) {
            if (i > 0) oversized.append('\n');
            oversized.append("#");
        }
        assertThrows(IllegalArgumentException.class,
            () -> ProgramAstSupport.parse(oversized.toString(), false));
    }
}
