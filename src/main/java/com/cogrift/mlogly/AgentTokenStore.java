package com.cogrift.mlogly;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermission;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.EnumSet;
import java.util.Set;

public final class AgentTokenStore {
    private static final SecureRandom RANDOM = new SecureRandom();

    private AgentTokenStore() {
    }

    public static String loadOrCreate(Path tokenFile) throws IOException {
        Path absolute = tokenFile.toAbsolutePath();
        Path parent = absolute.getParent();
        if (parent == null) {
            throw new IOException("Token path has no parent directory");
        }
        Files.createDirectories(parent);

        if (!Files.exists(absolute)) {
            byte[] secret = new byte[32];
            RANDOM.nextBytes(secret);
            String generated = Base64.getUrlEncoder().withoutPadding().encodeToString(secret);
            try {
                try {
                    Set<PosixFilePermission> ownerOnly = EnumSet.of(
                        PosixFilePermission.OWNER_READ,
                        PosixFilePermission.OWNER_WRITE
                    );
                    Files.createFile(absolute, PosixFilePermissions.asFileAttribute(ownerOnly));
                } catch (UnsupportedOperationException unsupportedPosix) {
                    Files.createFile(absolute);
                }
                Files.writeString(
                    absolute,
                    generated + System.lineSeparator(),
                    StandardCharsets.US_ASCII
                );
            } catch (FileAlreadyExistsException concurrentCreation) {
                // Another process created the credential first; read and validate it below.
            } catch (IOException failure) {
                Files.deleteIfExists(absolute);
                throw failure;
            }
        }

        String token = Files.readString(absolute, StandardCharsets.US_ASCII).trim();
        if (!token.matches("[A-Za-z0-9_-]{43}")) {
            throw new IOException("The stored Agent token is malformed; remove it and restart the mod to rotate credentials");
        }

        try {
            Set<PosixFilePermission> ownerOnly = EnumSet.of(
                PosixFilePermission.OWNER_READ,
                PosixFilePermission.OWNER_WRITE
            );
            Files.setPosixFilePermissions(absolute, ownerOnly);
        } catch (UnsupportedOperationException ignored) {
            // Non-POSIX filesystems do not expose POSIX permission bits.
        }

        return token;
    }
}
