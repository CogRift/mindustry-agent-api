package com.cogrift.mlogly.agent;

import mindustry.ctype.Content;
import mindustry.ctype.ContentType;
import mindustry.ctype.MappableContent;
import mindustry.ctype.UnlockableContent;
import mindustry.game.Team;
import mindustry.gen.Building;
import mindustry.gen.Unit;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * Versioned allow-list of object fields exposed through the Agent API.
 * The catalog is deliberately explicit: native object internals are never reflected or serialized.
 */
public final class ObjectPropertyCatalog {
    private static final String SCHEMA_VERSION = "mindustry-160.5-object-v2";

    public static Map<String, Object> revisions() {
        return AgentJson.object(
            "building", schemaRevision("building"),
            "unit", schemaRevision("unit"),
            "team", schemaRevision("team"),
            "content", schemaRevision("content")
        );
    }

    private ObjectPropertyCatalog() {}

    public static Map<String, Object> schema(String objectType) {
        return switch (objectType) {
            case "building" -> AgentJson.object(
                "objectType", "building",
                "schemaRevision", schemaRevision("building"),
                "properties", List.of(
                    property("objectId", "string", false, "Stable session object identity."),
                    property("id", "integer", false, "Mindustry building ID."),
                    property("blockName", "string", false, "Native block content name."),
                    property("x", "integer", false, "Building tile X coordinate."),
                    property("y", "integer", false, "Building tile Y coordinate."),
                    property("teamId", "integer", false, "Owning Mindustry team ID."),
                    property("health", "number", false, "Current health."),
                    property("maxHealth", "number", false, "Maximum health."),
                    property("enabled", "boolean", true, "Operational enabled flag.")
                )
            );
            case "unit" -> AgentJson.object(
                "objectType", "unit",
                "schemaRevision", schemaRevision("unit"),
                "properties", List.of(
                    property("objectId", "string", false, "Stable session object identity."),
                    property("id", "integer", false, "Mindustry unit ID."),
                    property("unitType", "string", false, "Native unit content name."),
                    property("x", "number", false, "World X coordinate."),
                    property("y", "number", false, "World Y coordinate."),
                    property("teamId", "integer", false, "Owning Mindustry team ID."),
                    property("health", "number", false, "Current health."),
                    property("rotation", "number", false, "Current unit rotation.")
                )
            );
            case "team" -> AgentJson.object(
                "objectType", "team",
                "schemaRevision", schemaRevision("team"),
                "properties", List.of(
                    property("objectId", "string", false, "Stable native team identity."),
                    property("id", "integer", false, "Mindustry team ID."),
                    property("name", "string", false, "Internal team name."),
                    property("localizedName", "string", false, "Localized team display name."),
                    property("color", "string", false, "Team color encoded as hexadecimal RGBA."),
                    property("active", "boolean", false, "Whether the team is active in the current world."),
                    property("alive", "boolean", false, "Whether the team currently has a live core."),
                    property("ai", "boolean", false, "Whether the team is controlled by AI.")
                )
            );
            case "content" -> AgentJson.object(
                "objectType", "content",
                "schemaRevision", schemaRevision("content"),
                "properties", List.of(
                    property("objectId", "string", false, "Stable content-type and content-ID identity."),
                    property("contentType", "string", false, "Mindustry native content type."),
                    property("id", "integer", false, "Content ID within its native content type."),
                    property("name", "string", false, "Internal native content name."),
                    property("localizedName", "string", false, "Localized display name where available."),
                    property("vanilla", "boolean", false, "Whether this is base-game content."),
                    property("modded", "boolean", false, "Whether this content is supplied by a mod."),
                    property("removed", "boolean", false, "Whether this content has been removed.")
                )
            );
            default -> throw new IllegalArgumentException("Unsupported objectType: " + objectType);
        };
    }

    public static String schemaRevision(String objectType) {
        return SCHEMA_VERSION + "-" + objectType;
    }

    public static boolean isWritable(String objectType, String property) {
        return "building".equals(objectType) && "enabled".equals(property);
    }

    public static List<Map<String, Object>> values(Building building) {
        List<Map<String, Object>> result = new ArrayList<>();
        result.add(value("objectId", "string", "building:" + building.id, false));
        result.add(value("id", "integer", building.id, false));
        result.add(value("blockName", "string", building.block.name, false));
        result.add(value("x", "integer", building.tileX(), false));
        result.add(value("y", "integer", building.tileY(), false));
        result.add(value("teamId", "integer", building.team.id, false));
        result.add(value("health", "number", building.health, false));
        result.add(value("maxHealth", "number", building.maxHealth, false));
        result.add(value("enabled", "boolean", building.enabled, true));
        return result;
    }

    public static List<Map<String, Object>> values(Unit unit) {
        List<Map<String, Object>> result = new ArrayList<>();
        result.add(value("objectId", "string", "unit:" + unit.id, false));
        result.add(value("id", "integer", unit.id, false));
        result.add(value("unitType", "string", unit.type == null ? "unknown" : unit.type.name, false));
        result.add(value("x", "number", unit.x, false));
        result.add(value("y", "number", unit.y, false));
        result.add(value("teamId", "integer", unit.team.id, false));
        result.add(value("health", "number", unit.health, false));
        result.add(value("rotation", "number", unit.rotation, false));
        return result;
    }

    public static List<Map<String, Object>> values(Team team) {
        List<Map<String, Object>> result = new ArrayList<>();
        result.add(value("objectId", "string", "team:" + team.id, false));
        result.add(value("id", "integer", team.id, false));
        result.add(value("name", "string", team.name, false));
        result.add(value("localizedName", "string", team.localized(), false));
        result.add(value("color", "string", team.color.toString(), false));
        result.add(value("active", "boolean", team.active(), false));
        result.add(value("alive", "boolean", team.isAlive(), false));
        result.add(value("ai", "boolean", team.isAI(), false));
        return result;
    }

    public static List<Map<String, Object>> values(Content content) {
        String name = content instanceof MappableContent mapped ? mapped.name : content.toString();
        String localizedName = content instanceof UnlockableContent unlockable
            && unlockable.localizedName != null && !unlockable.localizedName.isBlank()
            ? unlockable.localizedName : name;
        List<Map<String, Object>> result = new ArrayList<>();
        result.add(value("objectId", "string", "content:" + content.getContentType().name() + ":" + content.id, false));
        result.add(value("contentType", "string", content.getContentType().name(), false));
        result.add(value("id", "integer", (int) content.id, false));
        result.add(value("name", "string", name, false));
        result.add(value("localizedName", "string", localizedName, false));
        result.add(value("vanilla", "boolean", content.isVanilla(), false));
        result.add(value("modded", "boolean", content.isModded(), false));
        result.add(value("removed", "boolean", content.removed, false));
        return result;
    }

    private static Map<String, Object> property(String name, String type, boolean writable, String description) {
        return AgentJson.object(
            "name", name,
            "type", type,
            "readable", true,
            "writable", writable,
            "description", description
        );
    }

    private static Map<String, Object> value(String name, String type, Object value, boolean writable) {
        return AgentJson.object(
            "name", name,
            "type", type,
            "value", value,
            "readable", true,
            "writable", writable
        );
    }
}
