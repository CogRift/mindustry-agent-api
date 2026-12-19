package com.cogrift.mlogly;

public record GameIdentity(
    int versionNumber,
    int build,
    int revision,
    String buildType,
    String buildModifier,
    String commitHash
) {
    public String displayVersion() {
        return TargetBuild.describe(versionNumber, build, revision);
    }
}
