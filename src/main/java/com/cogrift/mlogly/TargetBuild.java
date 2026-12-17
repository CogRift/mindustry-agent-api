package com.cogrift.mlogly;

/**
 * Strict compatibility gate for the currently pinned Mlogly game target.
 * Kept independent of Mindustry classes so the rule can be unit-tested.
 */
public final class TargetBuild {
    public static final int GAME_VERSION_NUMBER = 8;
    public static final int BUILD = 160;
    public static final int REVISION = 5;

    private TargetBuild() {
    }

    public static boolean matches(int versionNumber, int build, int revision) {
        return versionNumber == GAME_VERSION_NUMBER && build == BUILD && revision == REVISION;
    }

    public static String expected() {
        return "Mindustry v8 build 160.5";
    }

    public static String describe(int versionNumber, int build, int revision) {
        return "Mindustry v" + versionNumber + " build " + build + "." + revision;
    }
}
