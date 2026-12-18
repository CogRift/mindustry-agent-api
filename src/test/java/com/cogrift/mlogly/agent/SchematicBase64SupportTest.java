package com.cogrift.mlogly.agent;

import arc.struct.Seq;
import arc.struct.StringMap;
import mindustry.game.Schematic;
import mindustry.game.Schematics;
import org.junit.jupiter.api.Test;

import java.util.Base64;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

class SchematicBase64SupportTest {
    private static String encodedHeader(int version) {
        byte[] bytes = {'m', 's', 'c', 'h', (byte) version};
        return Base64.getEncoder().encodeToString(bytes);
    }

    @Test
    void acceptsNativeMindustryHeaderAndNormalizesOuterWhitespace() {
        String encoded = encodedHeader(1);
        assertEquals(encoded, SchematicBase64Support.validateEncoded("  " + encoded + "\n"));
    }

    @Test
    void rejectsWrongPrefixAndInvalidBase64() {
        assertThrows(IllegalArgumentException.class,
            () -> SchematicBase64Support.validateEncoded("not-a-schematic"));
        assertThrows(IllegalArgumentException.class,
            () -> SchematicBase64Support.validateEncoded("bXNjaA!!"));
    }

    @Test
    void rejectsUnsupportedNativeSchematicVersion() {
        assertThrows(IllegalArgumentException.class,
            () -> SchematicBase64Support.validateEncoded(encodedHeader(2)));
    }

    @Test
    void rejectsOversizedBase64BeforeNativeDecompression() {
        String encoded = "bXNjaA" + "A".repeat(SchematicBase64Support.MAX_BASE64_CHARS);
        assertThrows(IllegalArgumentException.class,
            () -> SchematicBase64Support.validateEncoded(encoded));
    }

    @Test
    void roundTripsThroughTheNativeMindustrySchematicCodec() {
        Schematic source = new Schematic(new Seq<>(), new StringMap(), 1, 1);
        String encoded = new Schematics().writeBase64(source);

        assertTrue(encoded.startsWith("bXNjaA"));
        assertEquals(encoded, SchematicBase64Support.validateEncoded(encoded));

        Schematic decoded = Schematics.readBase64(encoded);
        Map<String, Object> metadata = SchematicBase64Support.metadata(decoded);
        assertEquals(1, metadata.get("width"));
        assertEquals(1, metadata.get("height"));
        assertEquals(0, metadata.get("tileCount"));
    }

    @Test
    void extractsBoundedMetadataFromDecodedSchematic() {
        Schematic schematic = new Schematic(new Seq<>(), new StringMap(), 4, 7);
        schematic.tags.put("name", "roundtrip");
        Map<String, Object> metadata = SchematicBase64Support.metadata(schematic);

        assertEquals("roundtrip", metadata.get("name"));
        assertEquals(4, metadata.get("width"));
        assertEquals(7, metadata.get("height"));
        assertEquals(0, metadata.get("tileCount"));
        assertEquals(Map.of(), metadata.get("blockCounts"));
    }

    @Test
    void rejectsImpossibleSchematicDimensions() {
        Schematic schematic = new Schematic(new Seq<>(), new StringMap(), 129, 1);
        assertThrows(IllegalArgumentException.class,
            () -> SchematicBase64Support.metadata(schematic));
    }

    @Test
    void computesStableSha256ForBase64Text() {
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            SchematicBase64Support.sha256("abc"));
    }
}
