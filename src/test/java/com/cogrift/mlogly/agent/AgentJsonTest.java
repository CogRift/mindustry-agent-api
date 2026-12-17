package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

class AgentJsonTest {
    @Test
    void roundTripsNestedValuesAndNulls() {
        Map<String, Object> input = AgentJson.object(
            "name", "Mlogly",
            "enabled", true,
            "ratio", 1.25,
            "values", List.of(1, 2, "three"),
            "nullable", null,
            "escaped", "line\nquote\"slash\\"
        );

        Map<String, Object> decoded = AgentJson.parseObject(AgentJson.stringify(input));
        assertEquals("Mlogly", decoded.get("name"));
        assertEquals(Boolean.TRUE, decoded.get("enabled"));
        assertEquals(1.25, ((Number) decoded.get("ratio")).doubleValue());
        assertEquals(List.of(1L, 2L, "three"), decoded.get("values"));
        assertTrue(decoded.containsKey("nullable"));
        assertNull(decoded.get("nullable"));
        assertEquals(input.get("escaped"), decoded.get("escaped"));
    }

    @Test
    void rejectsDuplicateKeysTrailingDataAndInvalidNumbers() {
        assertThrows(IllegalArgumentException.class, () -> AgentJson.parse("{\"a\":1,\"a\":2}"));
        assertThrows(IllegalArgumentException.class, () -> AgentJson.parse("{} trailing"));
        assertThrows(IllegalArgumentException.class, () -> AgentJson.parse("01"));
        assertThrows(IllegalArgumentException.class, () -> AgentJson.parse("1e"));
        assertThrows(IllegalArgumentException.class, () -> AgentJson.parse("\"unterminated"));
    }

    @Test
    void rejectsExcessiveNestingAndNonFiniteOutput() {
        String deeplyNested = "[".repeat(66) + "0" + "]".repeat(66);
        assertThrows(IllegalArgumentException.class, () -> AgentJson.parse(deeplyNested));
        assertThrows(IllegalArgumentException.class, () -> AgentJson.stringify(Double.NaN));
    }
}
