package com.cogrift.mlogly;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class TargetBuildTest {
    @Test
    void acceptsOnlyPinnedMindustryV8Build1605() {
        assertTrue(TargetBuild.matches(8, 160, 5));
    }

    @Test
    void rejectsOtherBuildsAndRevisions() {
        assertFalse(TargetBuild.matches(8, 160, 4));
        assertFalse(TargetBuild.matches(8, 160, 6));
        assertFalse(TargetBuild.matches(8, 161, 0));
        assertFalse(TargetBuild.matches(9, 160, 5));
    }

    @Test
    void describesTheExpectedTarget() {
        assertEquals("Mindustry v8 build 160.5", TargetBuild.expected());
        assertEquals("Mindustry v8 build 160.5", TargetBuild.describe(8, 160, 5));
    }
}
