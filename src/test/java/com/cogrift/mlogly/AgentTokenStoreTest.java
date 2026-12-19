package com.cogrift.mlogly;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermission;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.*;

class AgentTokenStoreTest {
    @TempDir
    Path temporaryDirectory;

    @Test
    void createsStableHighEntropyTokenAndRestrictsPosixPermissions() throws Exception {
        Path tokenFile = temporaryDirectory.resolve("agent.token");

        String first = AgentTokenStore.loadOrCreate(tokenFile);
        String second = AgentTokenStore.loadOrCreate(tokenFile);

        assertEquals(first, second);
        assertTrue(first.matches("[A-Za-z0-9_-]{43}"));
        assertEquals(first, Files.readString(tokenFile).trim());

        if (Files.getFileStore(tokenFile).supportsFileAttributeView("posix")) {
            assertEquals(
                Set.of(PosixFilePermission.OWNER_READ, PosixFilePermission.OWNER_WRITE),
                Files.getPosixFilePermissions(tokenFile)
            );
        }
    }

    @Test
    void rejectsMalformedExistingCredentials() throws Exception {
        Path tokenFile = temporaryDirectory.resolve("agent.token");
        Files.writeString(tokenFile, "not-a-valid-agent-token");

        assertThrows(java.io.IOException.class, () -> AgentTokenStore.loadOrCreate(tokenFile));
    }
}
