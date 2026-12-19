package com.cogrift.mlogly.agent;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

class ObjectPropertyCatalogTest {
    @Test
    void buildingSchemaIsVersionedAndExplicitlyMarksOnlyEnabledWritable() {
        Map<String, Object> schema = ObjectPropertyCatalog.schema("building");
        assertEquals("building", schema.get("objectType"));
        assertTrue(String.valueOf(schema.get("schemaRevision")).startsWith("mindustry-160.5"));

        List<?> properties = (List<?>) schema.get("properties");
        assertTrue(properties.size() >= 8);
        long writable = properties.stream().map(Map.class::cast)
            .filter(property -> Boolean.TRUE.equals(property.get("writable"))).count();
        assertEquals(1, writable);
        assertTrue(ObjectPropertyCatalog.isWritable("building", "enabled"));
        assertFalse(ObjectPropertyCatalog.isWritable("building", "health"));
        assertFalse(ObjectPropertyCatalog.isWritable("building", "teamId"));
    }

    @Test
    void unitSchemaHasNoImplicitlyWritableProperties() {
        Map<String, Object> schema = ObjectPropertyCatalog.schema("unit");
        List<?> properties = (List<?>) schema.get("properties");
        assertFalse(properties.isEmpty());
        assertTrue(properties.stream().map(Map.class::cast)
            .noneMatch(property -> Boolean.TRUE.equals(property.get("writable"))));
        assertFalse(ObjectPropertyCatalog.isWritable("unit", "rotation"));
    }

    @Test
    void teamSchemaIsReadOnlyAndVersioned() {
        Map<String, Object> schema = ObjectPropertyCatalog.schema("team");
        assertEquals("team", schema.get("objectType"));
        assertTrue(String.valueOf(schema.get("schemaRevision")).endsWith("-team"));
        List<?> properties = (List<?>) schema.get("properties");
        assertTrue(properties.stream().map(Map.class::cast)
            .anyMatch(property -> "localizedName".equals(property.get("name"))));
        assertTrue(properties.stream().map(Map.class::cast)
            .noneMatch(property -> Boolean.TRUE.equals(property.get("writable"))));
        assertFalse(ObjectPropertyCatalog.isWritable("team", "name"));
    }

    @Test
    void contentSchemaIsReadOnlyAndVersioned() {
        Map<String, Object> schema = ObjectPropertyCatalog.schema("content");
        assertEquals("content", schema.get("objectType"));
        assertTrue(String.valueOf(schema.get("schemaRevision")).endsWith("-content"));
        List<?> properties = (List<?>) schema.get("properties");
        assertTrue(properties.stream().map(Map.class::cast)
            .anyMatch(property -> "contentType".equals(property.get("name"))));
        assertTrue(properties.stream().map(Map.class::cast)
            .noneMatch(property -> Boolean.TRUE.equals(property.get("writable"))));
        assertFalse(ObjectPropertyCatalog.isWritable("content", "name"));
    }

    @Test
    void publishesAllNativeObjectSchemaRevisions() {
        Map<String, Object> revisions = ObjectPropertyCatalog.revisions();
        assertEquals(4, revisions.size());
        assertTrue(revisions.containsKey("building"));
        assertTrue(revisions.containsKey("unit"));
        assertTrue(revisions.containsKey("team"));
        assertTrue(revisions.containsKey("content"));
    }

    @Test
    void rejectsUnknownObjectTypes() {
        assertThrows(IllegalArgumentException.class, () -> ObjectPropertyCatalog.schema("world"));
    }
}
