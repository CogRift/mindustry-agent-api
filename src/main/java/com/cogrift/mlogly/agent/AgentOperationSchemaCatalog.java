package com.cogrift.mlogly.agent;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Machine-readable, versioned request/response contract for every public Agent API operation.
 *
 * The same payload schemas are published in capabilities and enforced before dispatch. This
 * avoids a documentation-only contract drifting away from what the running provider accepts.
 */
public final class AgentOperationSchemaCatalog {
    public static final int VERSION = 1;
    // Mindustry v160.5 NetClient rejects chat text above String.length() == 150.
    public static final int MAX_CHAT_MESSAGE_LENGTH = 150;
    public static final String SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema";
    private static final Map<String, Operation> OPERATIONS = new LinkedHashMap<>();

    static {
        add("core.ping", "http-json", "none", false, false,
            empty(), response(List.of("alive", "providerId", "gameVersion"),
                props("alive", bool(), "providerId", str(128), "gameVersion", str(128))));
        add("core.getCapabilities", "http-json", "none", false, false,
            empty(), response(List.of("supportedVersions", "namespaces", "operationSchemas"),
                props("supportedVersions", array(str(32), 8), "namespaces", objectAny(),
                    "operationSchemas", objectAny())));
        add("core.getVersion", "http-json", "none", false, false,
            empty(), response(List.of("apiVersion", "providerId", "providerVersion", "game"),
                props("apiVersion", str(32), "providerId", str(128), "providerVersion", str(64), "game", objectAny())));
        add("core.getOperationStatus", "http-json", "none", false, false,
            schema(List.of(), props(
                "operationId", str(128),
                "idempotencyKey", str(128)),
                anyOf(requiredOnly("operationId"), requiredOnly("idempotencyKey"))),
            response(List.of("operation"), props("operation", objectAny())));
        add("core.getTaskStatus", "http-json", "none", false, false,
            schema(List.of("taskId"), props("taskId", str(64))),
            response(List.of("task"), props("task", objectAny())));
        add("core.cancelTask", "http-json", "none", false, false,
            schema(List.of("taskId"), props("taskId", str(64))),
            response(List.of("taskId", "cancelled", "state"), props(
                "taskId", str(64), "cancelled", bool(), "state", str(16), "reason", nullableString(256))));

        add("processors.list", "http-json", "none", false, false,
            schema(List.of(), props(
                "offset", integer(0, 1_000_000, 0),
                "limit", integer(1, 1000, 100))),
            response(List.of("processors", "total", "offset", "limit", "hasMore"),
                props("processors", array(objectAny(), 1000), "total", integer(0, null, null),
                    "offset", integer(0, null, null), "limit", integer(1, null, null), "hasMore", bool())));
        for (String op : List.of("getState", "getCapabilities", "getTopology", "getVars")) {
            Map<String, Object> response = switch (op) {
                case "getState" -> response(List.of("processorId", "status", "enabled", "programRevision"),
                    props("processorId", integer(0, null, null), "status", str(32), "enabled", bool(),
                        "programRevision", str(64)));
                case "getCapabilities" -> response(List.of("processorId", "processorKind", "privileged",
                    "maxInstructions", "linkRange"), props("processorId", integer(0, null, null),
                        "processorKind", str(64), "privileged", bool(), "maxInstructions", integer(1, null, null),
                        "linkRange", number(0, null, null)));
                case "getTopology" -> response(List.of("processorId", "links", "linkCount"),
                    props("processorId", integer(0, null, null), "links", array(objectAny(), 256),
                        "linkCount", integer(0, 256, null)));
                default -> response(List.of("processorId", "variables"),
                    props("processorId", integer(0, null, null), "variables", array(objectAny(), 65536)));
            };
            add("processors." + op, "http-json", "none", false, true,
                schema(List.of("processorId"), props("processorId", integer(0, Integer.MAX_VALUE, null))), response);
        }
        add("processors.setVar", "http-json", "always", false, true,
            schema(List.of("processorId", "name", "value"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "name", str(128, "^[^\\s]+$"),
                "value", anyScalar())),
            response(List.of("processorId", "name", "oldValue", "newValue", "programRevision"),
                props("processorId", integer(0, null, null), "name", str(128), "oldValue", anyValue(),
                    "newValue", anyValue(), "programRevision", str(64))));
        for (String op : List.of("pause", "resume", "stop", "restart")) {
            add("processors." + op, "http-json", "always", false, true,
                schema(List.of("processorId"), props("processorId", integer(0, Integer.MAX_VALUE, null))),
                response(List.of("processorId", "action", "previousEnabled", "enabled", "programCounter"),
                    props("processorId", integer(0, null, null), "action", str(16), "previousEnabled", bool(),
                        "enabled", bool(), "programCounter", integer(-1, null, null))));
        }

        add("commands.listCommands", "http-json", "none", false, false, empty(),
            response(List.of("commands", "total", "schemaHash", "schemaRevision"),
                props("commands", array(objectAny(), 512), "total", integer(0, 512, null),
                    "schemaHash", str(64), "schemaRevision", str(64))));
        add("commands.getCommandArgs", "http-json", "none", false, false,
            schema(List.of("commandId"), props("commandId", str(64, "^[a-z][a-z0-9_]{0,63}$"))),
            response(List.of("command"), props("command", objectAny())));
        add("commands.validateCommand", "http-json", "none", false, false,
            schema(List.of(), props(
                "code", str(65536),
                "command", str(65536),
                "processorId", integer(0, Integer.MAX_VALUE, null)),
                anyOf(requiredOnly("code"), requiredOnly("command"))),
            response(List.of("valid", "validationComplete", "statementCount", "statements", "diagnostics"),
                props("valid", bool(), "validationComplete", bool(), "statementCount", integer(0, null, null),
                    "statements", array(objectAny(), 4096), "diagnostics", array(objectAny(), 4096))));

        addMemoryOperation("memory.readCell", false, 64);
        addMemoryOperation("memory.writeCell", true, 64);
        addMemoryOperation("memory.readBank", false, 512);
        addMemoryOperation("memory.writeBank", true, 512);

        Map<String, Object> point = schema(List.of("x", "y"), props(
            "x", integer(0, 32767, null), "y", integer(0, 32767, null)));
        Map<String, Object> playerVector = schema(List.of("x", "y"), props(
            "x", number(-1000000d, 1000000d, null), "y", number(-1000000d, 1000000d, null)));
        add("world.info", "http-json", "none", false, true, empty(), response(
            List.of("width","height","tileSize","mapName","mode","modeName","sandbox","attackMode","pvp","infiniteResources","editor"),
            props("width",integer(1,32767,null),"height",integer(1,32767,null),"tileSize",integer(1,32,8),
                "mapName",nullableString(128),"mode",objectWith("type","string","enum",List.of("survival","sandbox","attack","pvp","editor","unknown")),"modeName",nullableString(128),
                "sandbox",bool(),"attackMode",bool(),"pvp",bool(),"infiniteResources",bool(),"editor",bool())));
        add("world.query.blockCatalog", "http-json", "none", false, true,
            schema(List.of(), props("query", nullableString(128), "limit", integer(1, 200, 100))),
            response(List.of("blocks", "total", "returned", "query"), props(
                "blocks", array(objectAny(), 200), "total", integer(0, 10000, null),
                "returned", integer(0, 200, null), "query", str(128))));
        add("world.query.tile", "http-json", "none", false, true,
            schema(List.of("x", "y"), props("x", integer(0, 32767, null), "y", integer(0, 32767, null))),
            response(List.of("x", "y", "type", "floor", "overlay", "ore", "oreItem", "rotation", "team"), props(
                "x", integer(0, 32767, null), "y", integer(0, 32767, null), "type", str(128),
                "floor", nullableString(128), "overlay", nullableString(128), "ore", bool(), "oreItem", nullableString(128),
                "rotation", integer(0, 3, null), "team", integer(-1, 255, null), "health", nullableNumber(0, null),
                "config", anyValue())));
        add("world.query.blocksInRadius", "http-json", "none", false, true,
            schema(List.of("x", "y", "radius"), props("x", integer(0, 32767, null),
                "y", integer(0, 32767, null), "radius", number(0, 128.0, null),
                "types", array(str(128), 256), "chunkSize", integer(1, 200, 100))),
            response(List.of("cursor", "blocks", "total", "hasMore"), props(
                "cursor", nullableString(128), "blocks", array(objectAny(), 200),
                "total", integer(0, 100000, null), "hasMore", bool())));
        add("world.query.radar", "http-json", "none", false, true,
            schema(List.of("origin", "radius"), props("origin", schema(List.of("kind"), props(
                "kind", objectWith("type", "string", "enum", List.of("self", "player", "unit", "block", "nearestBlock", "core", "position")), "id", integer(0, Integer.MAX_VALUE, null),
                "name", str(128), "block", str(128), "radius", number(1, 128.0, 32.0), "team", integer(0, 255, null),
                "x", integer(0, 32767, null), "y", integer(0, 32767, null))),
                "radius", number(0, 128.0, null), "types", array(str(128), 256),
                "chunkSize", integer(1, 200, 100))),
            response(List.of("cursor", "blocks", "total", "hasMore", "origin", "center"), props(
                "cursor", nullableString(128), "blocks", array(objectAny(), 200),
                "total", integer(0, 100000, null), "hasMore", bool(), "origin", objectAny(), "center", objectAny())));
        add("world.query.teamBlocks","http-json","none",false,true,
            schema(List.of("teamId"),props("teamId",integer(0,255,null),"limit",integer(1,50,50))),
            response(List.of("blocks","teamId","total"),props("blocks",array(objectAny(),50),"teamId",integer(0,255,null),"total",integer(0,100000,null))));
        add("world.query.blocksInRadiusNext", "http-json", "none", false, true,
            schema(List.of("cursor"), props("cursor", str(128))),
            response(List.of("cursor", "blocks", "total", "hasMore"), props(
                "cursor", nullableString(128), "blocks", array(objectAny(), 200),
                "total", integer(0, 100000, null), "hasMore", bool())));
        add("world.query.blocksInRect", "http-json", "none", false, true,
            schema(List.of("start", "end"), props("start", point, "end", point,
                "types", array(str(128), 256), "chunkSize", integer(1, 200, 100))),
            response(List.of("cursor", "blocks", "total", "hasMore"), props(
                "cursor", nullableString(128), "blocks", array(objectAny(), 200),
                "total", integer(0, 100000, null), "hasMore", bool())));
        add("world.query.worldSnapshot", "http-json", "none", false, true,
            schema(List.of("start", "end", "chunkSize"), props("start", point, "end", point,
                "chunkSize", integer(1, 200, null))),
            response(List.of("cursor", "tiles", "total", "hasMore"), props(
                "cursor", nullableString(128), "tiles", array(objectAny(), 200),
                "total", integer(0, 100000, null), "hasMore", bool())));
        add("world.query.links", "http-json", "none", false, true,
            schema(List.of("x", "y"), props("x", integer(0, 32767, null), "y", integer(0, 32767, null))),
            response(List.of("links"), props("links", array(objectAny(), 256))));
        add("config.get", "http-json", "none", false, true,
            schema(List.of("x", "y"), props("x", integer(0, 32767, null), "y", integer(0, 32767, null))),
            response(List.of("current", "type"), props("current", anyValue(), "type", str(128))));

        add("config.listPossible", "http-json", "none", false, true,
            schema(List.of(), props("x", integer(0,32767,null), "y", integer(0,32767,null), "type", str(128)),
                anyOf(requiredOnly("x","y"), requiredOnly("type"))),
            response(List.of("values","supportsSetVar"), props("values",array(objectAny(),4096),"multi",bool(),"supportsSetVar",bool(),"type",str(128))));
        add("display.getContent", "http-json", "none", false, true,
            schema(List.of("x","y"),props("x",integer(0,32767,null),"y",integer(0,32767,null))),
            response(List.of("type","width","height","texts","drawOpsCount","coordinateSystem"),props(
                "type",str(64),"width",integer(1,4096,null),"height",integer(1,4096,null),"pixelsBase64",str(4000000),
                "texts",array(objectAny(),4096),"drawOpsCount",integer(0,Long.MAX_VALUE,null),"lastFlushTick",anyValue(),
                "coordinateSystem",enumString("bottom-left-origin, y-up"))));
        add("display.getPixels", "http-json", "none", false, true,
            schema(List.of("x","y","format"),props("x",integer(0,32767,null),"y",integer(0,32767,null),
                "format",objectWith("type","string","enum",List.of("rgba","png","base64")))),
            response(List.of("width","height","data","format","coordinateSystem"),props(
                "width",integer(1,4096,null),"height",integer(1,4096,null),"data",str(4000000),"format",str(16),
                "coordinateSystem",enumString("bottom-left-origin, y-up"))));

        Map<String,Object> editPlace=schema(List.of("x","y","type"),props("x",integer(0,32767,null),"y",integer(0,32767,null),"type",str(128),"rotation",integer(0,3,0),"config",anyValue(),"team",integer(0,255,null)));
        Map<String,Object> editPoint=schema(List.of("x","y"),props("x",integer(0,32767,null),"y",integer(0,32767,null)));
        Map<String,Object> editModify=schema(List.of("x","y"),props("x",integer(0,32767,null),"y",integer(0,32767,null),"type",str(128),"rotation",integer(0,3,null),"config",anyValue(),"team",integer(0,255,null)));
        Map<String,Object> editBatch=props("blocks",array(editPlace,256),"mode",objectWith("type","string","enum",List.of("single","batch")),"preview",bool(false));
        Map<String,Object> editResult=response(List.of("previewId","placed","failed"),props("previewId",nullableString(128),"placed",array(objectAny(),256),"failed",array(objectAny(),256),"willPlace",array(objectAny(),256),"willDestroy",array(objectAny(),Integer.MAX_VALUE),"willModify",array(objectAny(),256),"overlaps",array(objectAny(),256),"warnings",array(str(256),256),"nonUnitBlocks",array(objectAny(),4096)));
        add("world.edit.place","http-json","always",false,true,"write",schema(List.of("blocks"),editBatch),editResult);
        Map<String,Object> destroyArea=schema(List.of("x1","y1","x2","y2"),props("x1",integer(0,32767,null),"y1",integer(0,32767,null),"x2",integer(0,32767,null),"y2",integer(0,32767,null)));
        add("world.edit.destroy","http-json","always",false,true,"write",schema(List.of(),props("blocks",array(editPoint,Integer.MAX_VALUE),"rect",destroyArea,"line",destroyArea,"mode",objectWith("type","string","enum",List.of("single","batch")),"preview",bool(false))),editResult);
        add("world.edit.modify","http-json","always",false,true,"write",schema(List.of("blocks"),props("blocks",array(editModify,256),"mode",objectWith("type","string","enum",List.of("single","batch")),"preview",bool(false))),editResult);
        add("world.edit.setRotation","http-json","always",false,true,"write",schema(List.of("blocks","rotation"),props("blocks",array(editPoint,256),"rotation",integer(0,3,null),"preview",bool(false))),editResult);
        add("world.edit.setConfig","http-json","always",false,true,"write",schema(List.of("x","y","config"),props("x",integer(0,32767,null),"y",integer(0,32767,null),"config",anyValue())),response(List.of("ok","previousConfig"),props("ok",bool(),"previousConfig",anyValue(),"possibleValues",array(objectAny(),4096))));
        add("config.set","http-json","always",false,true,"write",schema(List.of("x","y","config"),props("x",integer(0,32767,null),"y",integer(0,32767,null),"config",anyValue())),response(List.of("ok","previous"),props("ok",bool(),"previous",anyValue(),"validationError",str(256))));
        Map<String,Object> configEntry=schema(List.of("x","y","config"),props("x",integer(0,32767,null),"y",integer(0,32767,null),"config",anyValue()));
        add("config.setBatch","http-json","always",false,true,"write",schema(List.of("blocks"),props("blocks",array(configEntry,256),"preview",bool(false))),editResult);
        add("world.edit.commit","http-json","always",false,true,"write",schema(List.of("previewId","confirm"),props("previewId",str(128),"confirm",objectWith("type","boolean","const",true),"acceptNonUnitBlocks",bool(false))),editResult);
        add("world.edit.cancel","http-json","always",false,true,"write",schema(List.of("previewId"),props("previewId",str(128))),response(List.of("ok"),props("ok",bool())));

        add("world.edit.select","http-json","none",false,true,schema(List.of("mode"),props("mode",objectWith("type","string","enum",List.of("rect","line","circle","radius","type")),"start",point,"end",point,"center",point,"radius",number(0,null,null),"type",str(128))),response(List.of("selectionId","count","bounds"),props("selectionId",str(128),"count",integer(0,null,null),"bounds",objectAny())));
        add("world.edit.selectionInfo","http-json","none",false,true,schema(List.of("selectionId"),props("selectionId",str(128),"offset",integer(0,null,null),"limit",integer(1,200,null))),response(List.of("blocks","total"),props("blocks",array(objectAny(),200),"total",integer(0,null,null))));
        add("world.edit.selectionCopy","http-json","none",false,true,schema(List.of("selectionId"),props("selectionId",str(128))),response(List.of("blocks","origin","bounds"),props("blocks",array(objectAny(),Integer.MAX_VALUE),"origin",objectAny(),"bounds",objectAny())));
        add("world.edit.selectionMirror","http-json","none",false,true,schema(List.of("selectionId","axis"),props("selectionId",str(128),"axis",objectWith("type","string","enum",List.of("x","y")))),response(List.of("blocks"),props("blocks",array(objectAny(),Integer.MAX_VALUE))));
        add("world.edit.selectionRotate","http-json","none",false,true,schema(List.of("selectionId","quarterTurns"),props("selectionId",str(128),"quarterTurns",integer(1,3,null))),response(List.of("blocks"),props("blocks",array(objectAny(),Integer.MAX_VALUE))));
        add("world.edit.selectionSaveToSchematic","http-json","none",false,true,schema(List.of("selectionId","name"),props("selectionId",str(128),"name",str(128),"tags",objectAny())),response(List.of("schematicId","base64"),props("schematicId",str(128),"base64",str(4000000))));
        add("world.edit.selectionClear","http-json","none",false,true,schema(List.of("selectionId"),props("selectionId",str(128))),response(List.of("ok"),props("ok",bool())));
        add("world.edit.selectionDelete","http-json","always",false,true,"write",schema(List.of("selectionId"),props("selectionId",str(128))),editResult);

        Map<String,Object> placementResult=response(List.of("placed","failed"),props("previewId",nullableString(128),"placed",array(objectAny(),100000),"failed",array(objectAny(),100000),"path",array(objectAny(),100000),"bridges",array(objectAny(),4096),"intersections",array(objectAny(),4096),"overlaps",array(objectAny(),4096),"nonUnitBlocks",array(objectAny(),4096),"warnings",array(str(256),256),"links",array(objectAny(),4096),"rangeChecks",array(objectAny(),4096),"rejected",array(objectAny(),4096)));
        add("world.place.line","http-json","always",false,true,"write",schema(List.of("start","end","type"),props("start",point,"end",point,"type",str(128),"rotation",integer(0,3,0),"direction",integer(0,3,null),"preview",bool(false))),placementResult);
        add("world.place.square","http-json","always",false,true,"write",schema(List.of("start","end","type"),props("start",point,"end",point,"type",str(128),"fill",bool(false),"border",bool(true),"rotation",integer(0,3,0),"preview",bool(false))),placementResult);
        add("world.place.circle","http-json","always",false,true,"write",schema(List.of("center","radius","type"),props("center",point,"radius",number(0,128.0,null),"type",str(128),"fill",bool(false),"preview",bool(false))),placementResult);
        add("world.place.conveyorAuto","http-json","always",false,true,"write",schema(List.of("start","end","type","preview"),props("start",point,"end",point,"type",str(128),"allowBridges",bool(false),"allowIntersections",bool(false),"preview",objectWith("type","boolean","const",true))),placementResult);
        add("world.place.conveyorAuto.commit","http-json","always",false,true,"write",schema(List.of("previewId","confirm"),props("previewId",str(128),"confirm",objectWith("type","boolean","const",true),"acceptNonUnitBlocks",bool(false))),placementResult);
        add("world.place.powerConnect","http-json","always",false,true,"write",schema(List.of("nodeBlock","targets","preview"),props("nodeBlock",point,"targets",array(point,256),"preview",objectWith("type","boolean","const",true))),placementResult);
        add("world.place.connect","http-json","always",false,true,"write",schema(List.of("a","b","mode","preview"),props("a",point,"b",point,"mode",objectWith("type","string","enum",List.of("conveyor","power","logic","liquid")),"preview",objectWith("type","boolean","const",true))),placementResult);
        add("world.place.setDirection","http-json","always",false,true,"write",schema(List.of("blocks","direction","preview"),props("blocks",array(point,256),"direction",integer(0,3,null),"preview",objectWith("type","boolean","const",true))),placementResult);
        add("world.place.bridge","http-json","always",false,true,"write",schema(List.of("start","end","type","preview"),props("start",point,"end",point,"type",str(128),"maxSpan",integer(1,64,6),"preview",objectWith("type","boolean","const",true))),placementResult);
        add("world.place.confirm","http-json","always",false,true,"write",schema(List.of("previewId","confirm"),props("previewId",str(128),"confirm",objectWith("type","boolean","const",true),"acceptNonUnitBlocks",bool(false))),placementResult);
        add("world.place.cancel","http-json","always",false,true,"write",schema(List.of("previewId"),props("previewId",str(128))),response(List.of("ok"),props("ok",bool())));

        add("player.list","http-json","none",false,true,schema(List.of(),props("team",integer(0,255,null))),response(List.of("players"),props("players",array(objectAny(),4096))));
        add("player.get","http-json","none",false,true,schema(List.of("id"),props("id",integer(0,Integer.MAX_VALUE,null))),response(List.of("id","name","team","x","y","dead"),props("id",integer(0,Integer.MAX_VALUE,null),"name",str(128),"team",integer(0,255,null),"x",number(-1000000d,1000000d,null),"y",number(-1000000d,1000000d,null),"dead",bool(),"unitId",anyValue(),"controllerType",nullableString(128),"controlledBlock",anyValue(),"health",number(0,null,null),"maxHealth",number(0,null,null),"movementTargetPlayerId",integer(0,Integer.MAX_VALUE,null))));
        add("player.moveTo","http-json","always",false,true,"write",schema(List.of("playerId","mode"),props("playerId",integer(0,Integer.MAX_VALUE,null),"mode",objectWith("type","string","enum",List.of("to","by","toPlayer","toBlock","stop")),"target",objectAny(),"follow",bool(),"playerTarget",integer(0,Integer.MAX_VALUE,null),"blockTarget",point,"offset",playerVector)),response(List.of("ok","x","y"),props("ok",bool(),"x",number(-1000000d,1000000d,null),"y",number(-1000000d,1000000d,null),"moving",bool(),"targetX",number(-1000000d,1000000d,null),"targetY",number(-1000000d,1000000d,null),"movement",str(64),"targetPlayerId",integer(0,Integer.MAX_VALUE,null))));
        add("player.respawn","http-json","always",false,true,"write",schema(List.of("playerId"),props("playerId",integer(0,Integer.MAX_VALUE,null),"coreBlock",point)),response(List.of("ok","pos"),props("ok",bool(),"pos",objectAny())));
        add("player.damage","http-json","none",false,true,schema(List.of("playerId"),props("playerId",integer(0,Integer.MAX_VALUE,null))),response(List.of("hp","maxHp"),props("hp",number(0,null,null),"maxHp",number(0,null,null),"lastDamage",anyValue(),"sourceType",anyValue())));
        add("resources.block","http-json","none",false,true,schema(List.of("x","y"),props("x",integer(0,32767,null),"y",integer(0,32767,null),"mode",objectWith("type","string","enum",List.of("items","liquids","both")))),response(List.of("items","liquids","capacity"),props("items",objectAny(),"liquids",objectAny(),"capacity",objectAny())));
        add("resources.core","http-json","none",false,true,schema(List.of(),props("teamId",integer(0,255,null))),response(List.of("items","liquids"),props("items",objectAny(),"liquids",objectAny(),"teamId",integer(0,255,null))));
        add("resources.all","http-json","none",false,true,schema(List.of(),props()),response(List.of("cores"),props("cores",array(objectAny(),256))));
        add("chat.send","http-json","always",false,true,"write",schema(List.of("message"),props("message",str(MAX_CHAT_MESSAGE_LENGTH),"team",bool(false),"playerId",integer(0,Integer.MAX_VALUE,null),"asAdmin",bool(false))),response(List.of("ok","messageId"),props("ok",bool(),"messageId",str(128))));
        add("chat.messages","http-json","none",false,true,schema(List.of(),props("since",number(0,null,null),"limit",integer(1,500,100),"team",bool(false))),response(List.of("messages"),props("messages",array(objectAny(),500))));
        add("chat.sendServer","http-json","always",false,true,"write",schema(List.of("message"),props("message",str(MAX_CHAT_MESSAGE_LENGTH))),response(List.of("ok","messageId"),props("ok",bool(),"messageId",str(128))));
        add("chat.typing.set","http-json","always",false,true,"write",schema(List.of("typing"),props("typing",bool(),"durationMs",integer(250,60000,5000))),response(List.of("typing","remainingMs","scope"),props("typing",bool(),"expiresAt",nullableNumber(0,null),"remainingMs",integer(0,60000,null),"scope",str(16))));
        add("chat.typing.get","http-json","none",false,true,schema(List.of(),props()),response(List.of("typing","remainingMs","scope"),props("typing",bool(),"expiresAt",nullableNumber(0,null),"remainingMs",integer(0,60000,null),"scope",str(16))));

        add("player.possess","http-json","always",false,true,"write",schema(List.of("playerId","target"),props("playerId",integer(0,Integer.MAX_VALUE,null),"target",objectWith("type","string","enum",List.of("unit","turret","block")),"targetId",integer(0,Integer.MAX_VALUE,null),"targetPos",point)),response(List.of("ok","possessedType","possessedId"),props("ok",bool(),"possessedType",str(32),"possessedId",integer(0,Integer.MAX_VALUE,null))));
        add("player.unpossess","http-json","always",false,true,"write",schema(List.of("playerId"),props("playerId",integer(0,Integer.MAX_VALUE,null),"restoreUnitId",integer(0,Integer.MAX_VALUE,null))),response(List.of("ok"),props("ok",bool(),"restoredUnitId",integer(0,Integer.MAX_VALUE,null))));
        add("unit.list","http-json","none",false,true,schema(List.of(),props("team",integer(0,255,null),"radius",number(0,512.0,null),"x",number(-1000000d,1000000d,null),"y",number(-1000000d,1000000d,null))),response(List.of("units"),props("units",array(objectAny(),10000))));
        add("unit.getState","http-json","none",false,true,schema(List.of("id"),props("id",integer(0,Integer.MAX_VALUE,null))),response(List.of("id","type","team","x","y","health"),props("id",integer(0,Integer.MAX_VALUE,null),"type",str(128),"team",integer(0,255,null),"x",number(-1000000d,1000000d,null),"y",number(-1000000d,1000000d,null),"health",number(0,null,null),"controller",nullableString(128),"command",nullableString(128),"target",anyValue(),"flags",array(str(128),128))));
        add("unit.command","http-json","always",false,true,"write",schema(List.of("ids","command"),props("ids",array(integer(0,Integer.MAX_VALUE,null),256),"command",objectWith("type","string","enum",List.of("move","attack","patrol","follow","stop","mine")),"target",objectAny(),"followId",integer(0,Integer.MAX_VALUE,null))),response(List.of("ok","applied"),props("ok",bool(),"applied",array(objectAny(),256))));
        add("unit.control","http-json","always",false,true,"write",schema(List.of("id","action"),props("id",integer(0,Integer.MAX_VALUE,null),"action",objectWith("type","string","enum",List.of("shoot","move","launch","drill","stop","aim")),"x",number(-1000000d,1000000d,null),"y",number(-1000000d,1000000d,null),"aimX",number(-1000000d,1000000d,null),"aimY",number(-1000000d,1000000d,null),"drillX",integer(0,32767,null),"drillY",integer(0,32767,null),"launch",bool())),response(List.of("ok"),props("ok",bool(),"state",objectAny())));
        add("unit.enemyCommands","http-json","none",false,true,schema(List.of(),props("team",integer(0,255,null))),response(List.of("units"),props("units",array(objectAny(),10000))));
        add("unit.controlMultiple","http-json","always",false,true,"write",schema(List.of("ids","action"),props("ids",array(integer(0,Integer.MAX_VALUE,null),256),"action",objectWith("type","string","enum",List.of("shoot","move","launch","drill","stop","aim")),"params",objectAny())),response(List.of("applied","failed"),props("applied",array(objectAny(),256),"failed",array(objectAny(),256))));

        add("snapshot.create","http-json","none",false,true,schema(List.of(),props("categories",array(objectWith("type","string","enum",List.of("messages","processorNotifications","blockChanges","attention","playerChanges","chat","resources","displays")),8),"since",str(128),"includeFull",bool(false),"maxBlocks",integer(1,Integer.MAX_VALUE,1000),"maxMessages",integer(1,Integer.MAX_VALUE,100))),response(List.of("snapshotId","since","deltas"),props("snapshotId",str(128),"since",nullableString(128),"deltas",objectAny(),"summaryOnly",bool(false),"includeFull",bool(false))));
        add("tags.register","http-json","always",false,true,"write",schema(List.of("tag","events"),props("tag",str(64),"events",array(str(64),16))),response(List.of("ok","tag","tagId","events"),props("ok",bool(),"tag",str(64),"tagId",str(128),"events",array(str(64),16))));
        add("tags.list","http-json","none",false,true,empty(),response(List.of("tags"),props("tags",objectAny())));
        add("tags.remove","http-json","always",false,true,"write",schema(List.of("tag"),props("tag",str(64))),response(List.of("ok"),props("ok",bool())));
        add("snapshot.playerChanges","http-json","none",false,true,schema(List.of("snapshotId","playerId"),props("snapshotId",str(128),"playerId",integer(0,Integer.MAX_VALUE,null),"categories",array(str(128),8))),response(List.of("playerId","changes"),props("playerId",integer(0,Integer.MAX_VALUE,null),"changes",objectAny())));
        add("snapshot.ack","http-json","always",false,true,"write",schema(List.of("snapshotId"),props("snapshotId",str(128))),response(List.of("ok"),props("ok",bool())));
        add("snapshot.listCategories","http-json","none",false,true,schema(List.of(),props()),response(List.of("categories"),props("categories",array(objectAny(),16))));
        add("snapshot.attentionDetail","http-json","none",false,true,schema(List.of("snapshotId","category"),props("snapshotId",str(128),"category",str(128),"pos",point)),response(List.of("details"),props("details",objectAny())));

        add("event.feed.poll", "http-json", "none", false, true, schema(List.of(), props("limit", integer(1,256,64),"waitMs",integer(0,1500,1000))), response(List.of("events","remaining"), props("events",array(objectAny(),256),"remaining",integer(0,null,null))));
        add("event.feed.summary", "http-json", "none", false, true, schema(List.of(), props("intervalMs",integer(1000,300000,10000))), response(List.of("summary"), props("summary",anyValue())));
        add("plan.save", "http-json", "always", false, true, "write", schema(List.of("name","blocks"), props("name",str(64),"blocks",array(objectAny(),4096),"tags",array(str(64),32))), response(List.of("name","blocks","meta","paused"), props("name",str(64),"blocks",array(objectAny(),4096),"meta",objectAny(),"paused",bool())));
        add("plan.list", "http-json", "none", false, true, empty(), response(List.of("plans","active"), props("plans",array(objectAny(),4096),"active",nullableString(64))));
        add("plan.get", "http-json", "none", false, true, schema(List.of("name"),props("name",str(64))), response(List.of("name","blocks","meta","paused"),props("name",str(64),"blocks",array(objectAny(),4096),"meta",objectAny(),"paused",bool())));
        add("plan.delete", "http-json", "always", false, true, "write", schema(List.of("name"),props("name",str(64))), response(List.of("deleted"),props("deleted",bool())));
        for(String op:List.of("pause","resume","activate")) add("plan."+op,"http-json","always",false,true,"write",schema(List.of("name"),props("name",str(64))),response(List.of(),props()));
        add("plan.restore", "http-json", "always", false, true, "write", schema(List.of("name"),props("name",str(64),"mode",objectWith("type","string","enum",List.of("append","replace")))), response(List.of("name","restoredVia","alreadyPresent","pendingCount","result"),props("name",str(64),"restoredVia",str(32),"alreadyPresent",array(objectAny(),256),"pendingCount",integer(0,256,null),"result",objectAny())));
        add("worker.register", "http-json", "always", false, true, "write", schema(List.of("id","task"),props("id",str(48),"task",str(2048),"priority",integer(0,100,50),"persistent",bool(false))), response(List.of("id","task","state"),props("id",str(48),"task",str(2048),"state",str(16))));
        add("worker.list", "http-json", "none", false, true, empty(), response(List.of("workers","runnable","reports"),props("workers",array(objectAny(),8),"runnable",array(objectAny(),3),"reports",array(objectAny(),100))));
        for(String op:List.of("pause","resume","stop")) add("worker."+op,"http-json","always",false,true,"write",schema(List.of("id"),props("id",str(48))),response(List.of("id","state"),props("id",str(48),"state",str(16))));
        add("worker.report", "http-json", "always", false, true, "write", schema(List.of("id","status"),props("id",str(48),"status",str(64),"detail",str(2048))), response(List.of("workerId","status","detail","time"),props("workerId",str(48),"status",str(64),"detail",str(2048),"time",number(0,null,null))));
        add("worker.remove", "http-json", "always", false, true, "write", schema(List.of("id"),props("id",str(48))), response(List.of("removed"),props("removed",bool())));

        add("servers.list","http-json","none",false,true,schema(List.of(),props()),response(List.of("servers","catalogReady"),props("servers",array(objectAny(),256),"catalogReady",bool())));
        add("servers.join","http-json","always",false,true,"admin",schema(List.of("id"),props("id",str(128),"asPlayerName",str(64),"password",str(128))),response(List.of("ok","sessionId"),props("ok",bool(),"sessionId",str(128))));
        add("servers.setReconnectTarget","http-json","always",false,true,"admin",
            schema(List.of("id"),props("id",str(128),"enabled",bool(true))),
            response(List.of("ok","target","enabled","state"),props("ok",bool(),"target",str(128),"enabled",bool(),"state",str(32))));
        add("servers.reconnectStatus","http-json","none",false,true,schema(List.of(),props()),
            response(List.of("enabled","target","connected","connecting","attempts","nextRetryMs"),
                props("enabled",bool(),"target",nullableString(128),"connected",bool(),"connecting",bool(),
                    "attempts",integer(0,100,null),"nextRetryMs",integer(0,null,null))));
        add("servers.leave","http-json","always",false,true,"admin",schema(List.of("sessionId"),props("sessionId",str(128))),response(List.of("ok"),props("ok",bool())));
        add("servers.launch","http-json","always",false,true,"admin",schema(List.of("mode"),props("mode",objectWith("type","string","enum",List.of("singleplayer","host","join")),"map",str(128),"port",integer(1,65535,null),"difficulty",str(32),"mods",array(str(128),128))),response(List.of("ok","serverId"),props("ok",bool(),"serverId",str(128),"address",str(256))));
        add("servers.stop","http-json","always",false,true,"admin",schema(List.of("serverId"),props("serverId",str(128))),response(List.of("ok"),props("ok",bool())));
        add("servers.settings","http-json","always",false,true,"admin",schema(List.of("serverId"),props("serverId",str(128),"read",bool(),"write",objectAny())),response(List.of("settings"),props("settings",objectAny())));
        add("admin.kick","http-json","always",false,true,"admin",schema(List.of("playerId"),props("playerId",integer(0,Integer.MAX_VALUE,null),"reason",str(256))),response(List.of("ok"),props("ok",bool())));
        add("admin.ban","http-json","always",false,true,"admin",schema(List.of(),props("playerId",integer(0,Integer.MAX_VALUE,null),"ip",str(64),"reason",str(256)),anyOf(requiredOnly("playerId"),requiredOnly("ip"))),response(List.of("ok"),props("ok",bool())));
        add("admin.runCommand","http-json","always",false,true,"admin",schema(List.of("command"),props("command",str(512))),response(List.of("output"),props("output",str(4096))));
        add("admin.config","http-json","always",false,true,"admin",schema(List.of("key","value"),props("key",str(128),"value",anyValue())),response(List.of("ok"),props("ok",bool())));
        add("admin.save","http-json","always",false,true,"admin",schema(List.of(),props()),response(List.of("ok","saveName"),props("ok",bool(),"saveName",str(128))));

        add("editor.map.load","http-json","always",false,true,"write",schema(List.of("name"),props("name",str(128))),response(List.of("ok","width","height"),props("ok",bool(),"width",integer(1,32767,null),"height",integer(1,32767,null))));
        add("editor.map.save","http-json","always",false,true,"write",schema(List.of(),props("name",str(128))),response(List.of("ok","name"),props("ok",bool(),"name",str(128))));
        add("editor.map.new","http-json","always",false,true,"write",schema(List.of("width","height"),props("width",integer(1,32767,null),"height",integer(1,32767,null))),response(List.of("ok"),props("ok",bool())));
        add("editor.tool.brush","http-json","always",false,true,"write",schema(List.of("type","radius","mode"),props("type",str(128),"radius",integer(1,64,null),"mode",objectWith("type","string","enum",List.of("paint","erase","flood")))),response(List.of("ok"),props("ok",bool())));
        add("editor.tool.symmetry","http-json","always",false,true,"write",schema(List.of("axis","enabled"),props("axis",objectWith("type","string","enum",List.of("x","y","xy")),"enabled",bool())),response(List.of("ok"),props("ok",bool())));
        add("editor.history.undo","http-json","always",false,true,"write",schema(List.of(),props()),response(List.of("ok","stepsLeft"),props("ok",bool(),"stepsLeft",integer(0,100000,null))));
        add("editor.history.redo","http-json","always",false,true,"write",schema(List.of(),props()),response(List.of("ok","stepsLeft"),props("ok",bool(),"stepsLeft",integer(0,100000,null))));
        add("editor.query.entities","http-json","none",false,true,schema(List.of("start","end"),props("start",point,"end",point)),response(List.of("spawns","units","buildings"),props("spawns",array(objectAny(),10000),"units",array(objectAny(),10000),"buildings",array(objectAny(),10000))));

        add("ui.activityPanel.enable","http-json","always",false,true,"write",schema(List.of(),props()),response(List.of("ok","enabled"),props("ok",bool(),"enabled",bool())));
        add("ui.activityPanel.disable","http-json","always",false,true,"write",schema(List.of(),props()),response(List.of("ok","enabled"),props("ok",bool(),"enabled",bool())));
        add("ui.activityPanel.toggle","http-json","always",false,true,"write",schema(List.of(),props()),response(List.of("ok","enabled"),props("ok",bool(),"enabled",bool())));
        add("ui.activityPanel.status","http-json","none",false,true,schema(List.of(),props()),response(List.of("enabled","visible","entriesCount","lastEntryTime"),props("enabled",bool(),"visible",bool(),"entriesCount",integer(0,100,null),"lastEntryTime",anyValue())));
        add("ui.activityPanel.getLog","http-json","none",false,true,schema(List.of(),props("limit",integer(1,100,50),"since",number(0,null,null))),response(List.of("entries"),props("entries",array(objectAny(),100))));
        add("ui.activityPanel.clear","http-json","always",false,true,"write",schema(List.of(),props()),response(List.of("ok"),props("ok",bool())));

        add("objects.getState", "http-json", "none", false, true,
            schema(List.of("objectId"), props("objectId", str(160))),
            response(List.of("objectId", "objectType", "properties", "schemaRevision", "revision"),
                props("objectId", str(160), "objectType", str(32), "properties", array(objectAny(), 256),
                    "schemaRevision", str(128), "revision", str(64))));
        add("objects.getSchema", "http-json", "none", false, true,
            schema(List.of(), props("objectType", str(32), "objectId", str(160)),
                anyOf(requiredOnly("objectType"), requiredOnly("objectId"))),
            response(List.of("objectType", "schemaRevision", "properties"),
                props("objectType", str(32), "schemaRevision", str(128), "properties", array(objectAny(), 256))));
        add("objects.setState", "http-json", "always", false, true,
            schema(List.of("objectId", "property", "value", "expectedRevision"), props(
                "objectId", str(160), "property", str(128), "value", bool(), "expectedRevision", str(64))),
            response(List.of("objectId", "property", "previousValue", "value", "revision"),
                props("objectId", str(160), "property", str(128), "previousValue", bool(), "value", bool(),
                    "revision", str(64))));

        add("debug.createSession", "http-json", "none", false, false, empty(),
            response(List.of("sessionId", "createdAt", "expiresAt", "gameVersion", "providerVersion"), props(
                "sessionId", str(128), "createdAt", integer(0, Long.MAX_VALUE, null),
                "expiresAt", integer(0, Long.MAX_VALUE, null), "gameVersion", str(128), "providerVersion", str(64))));
        add("debug.getState", "http-json", "none", true, true,
            schema(List.of(), props("processorId", integer(0, Integer.MAX_VALUE, null))),
            response(List.of(), objectAny()));
        add("debug.getTrace", "http-json", "none", true, true,
            schema(List.of(), props("afterSequence", integer(0, Long.MAX_VALUE, 0),
                "limit", integer(1, 1000, 200))),
            response(List.of("events", "coverage", "latestSequence"),
                props("events", array(objectAny(), 1000), "coverage", str(32), "latestSequence", integer(0, Long.MAX_VALUE, null))));
        add("debug.subscribeTrace", "websocket", "none", true, true,
            schema(List.of("sessionId"), props("sessionId", str(128), "afterSequence", integer(0, Long.MAX_VALUE, 0))),
            response(List.of("subscriptionId"), props("subscriptionId", str(128))));
        add("debug.subscribeState", "websocket", "none", true, true,
            schema(List.of("sessionId"), props("sessionId", str(128), "afterSequence", integer(0, Long.MAX_VALUE, 0))),
            response(List.of("subscriptionId"), props("subscriptionId", str(128))));
        add("debug.unsubscribeTrace", "websocket", "none", false, true,
            schema(List.of("subscriptionId"), props("subscriptionId", str(128))),
            response(List.of("removed"), props("removed", bool())));
        add("debug.unsubscribeState", "websocket", "none", false, true,
            schema(List.of("subscriptionId"), props("subscriptionId", str(128))),
            response(List.of("removed"), props("removed", bool())));

        add("build.buildBlock", "http-json", "whenCommitTrue", false, true,
            schema(List.of("processorId", "code"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "code", str(65536),
                "commit", bool(false),
                "expectedProgramRevision", str(64)),
                conditionalRequired("commit", true, "expectedProgramRevision")),
            response(List.of("accepted", "committed", "processorId", "instructionCount", "diagnostics"),
                props("accepted", bool(), "committed", bool(), "processorId", integer(0, null, null),
                    "instructionCount", integer(0, null, null), "programRevision", str(64),
                    "previousProgramRevision", str(64), "diagnostics", array(objectAny(), 4096))));

        add("build.plan.get", "http-json", "none", false, true,
            schema(List.of(), props()),
            response(List.of("unitId", "paused", "count", "plans"),
                props("unitId", integer(0, Integer.MAX_VALUE, null), "playerId", integer(0, Integer.MAX_VALUE, null), "paused", bool(),
                    "updateBuilding", bool(), "count", integer(0, 10000, null),
                    "plans", array(objectAny(), 10000), "syncState", str(32))));
        add("build.plan.pause", "http-json", "always", false, true, "write",
            schema(List.of(), props()),
            response(List.of("ok", "paused", "unitId"),
                props("ok", bool(), "paused", bool(), "previousPaused", bool(),
                    "unitId", integer(0, Integer.MAX_VALUE, null), "planCount", integer(0, 10000, null),
                    "syncState", str(32))));
        add("build.plan.resume", "http-json", "always", false, true, "write",
            schema(List.of(), props()),
            response(List.of("ok", "paused", "unitId"),
                props("ok", bool(), "paused", bool(), "previousPaused", bool(),
                    "unitId", integer(0, Integer.MAX_VALUE, null), "planCount", integer(0, 10000, null),
                    "syncState", str(32))));
        add("build.plan.edit", "http-json", "always", false, true, "write",
            schema(List.of("index", "mode"), props(
                "index", integer(0, 10000, null),
                "mode", objectWith("type", "string", "enum", List.of("place", "break")),
                "x", integer(0, 32767, null), "y", integer(0, 32767, null),
                "type", str(128), "rotation", integer(0, 3, null), "config", anyValue())),
            response(List.of("ok", "previous", "plan", "count"),
                props("ok", bool(), "previous", objectAny(), "plan", objectAny(),
                    "count", integer(0, 10000, null), "syncState", str(32))));
        add("build.plan.clear", "http-json", "always", false, true, "write",
            schema(List.of(), props()),
            response(List.of("ok", "cleared", "count", "unitId"),
                props("ok", bool(), "cleared", integer(0, 10000, null), "count", integer(0, 10000, null),
                    "unitId", integer(0, Integer.MAX_VALUE, null), "playerId", integer(0, Integer.MAX_VALUE, null), "syncState", str(32))));
        Map<String,Object> queuePlan=schema(List.of("x","y","type"),props("x",integer(0,32767,null),"y",integer(0,32767,null),"type",str(128),"rotation",integer(0,3,0),"config",anyValue()));
        add("game.fillArea","http-json","always",false,true,"write",schema(List.of("x1","y1","x2","y2","type"),props("x1",integer(0,32767,null),"y1",integer(0,32767,null),"x2",integer(0,32767,null),"y2",integer(0,32767,null),"type",str(128),"rotation",integer(0,3,0),"mode",objectWith("type","string","enum",List.of("append","replace","preview")))),response(List.of("accepted","rejected"),props("accepted",array(objectAny(),1000),"alreadyPresent",array(objectAny(),1000),"rejected",array(objectAny(),1000),"total",integer(0,10000,null),"syncState",str(32),"queueReadback",objectAny(),"requestedTiles",integer(0,10000,null),"freeTiles",integer(0,10000,null),"resourceCost",objectAny(),"resourceReadback",objectAny())));
        add("game.autodrill","http-json","always",false,true,"write",schema(List.of("x1","y1","x2","y2"),props("x1",integer(0,32767,null),"y1",integer(0,32767,null),"x2",integer(0,32767,null),"y2",integer(0,32767,null),"ore",str(64),"output",point,"maxDrills",integer(1,32,16),"mode",objectWith("type","string","enum",List.of("append","replace","preview")))),response(List.of("accepted","rejected"),props("accepted",array(objectAny(),256),"alreadyPresent",array(objectAny(),256),"rejected",array(objectAny(),256),"queueReadback",objectAny(),"drills",array(objectAny(),32),"resourceCheck",objectAny(),"logistics",objectAny())));
        add("game.conveyorRoute","http-json","always",false,true,"write",schema(List.of("start","end","type"),props("start",point,"end",point,"type",str(128),"allowBridges",bool(true),"bridgeType",str(128),"allowIntersections",bool(false),"avoid",array(point,32),"mode",objectWith("type","string","enum",List.of("append","replace","preview")))),response(List.of("accepted","rejected","path","bridges","resourceCheck"),props("accepted",array(objectAny(),1000),"alreadyPresent",array(objectAny(),1000),"rejected",array(objectAny(),1000),"queueReadback",objectAny(),"path",array(objectAny(),1000),"bridges",array(objectAny(),256),"resourceCheck",objectAny(),"total",integer(0,1000,null),"syncState",str(32))));
        add("game.powerRoute","http-json","always",false,true,"write",schema(List.of("from","to"),props("from",point,"to",point,"nodeType",str(128),"mode",objectWith("type","string","enum",List.of("append","replace","preview")))),response(List.of("accepted","rejected"),props("accepted",array(objectAny(),256),"alreadyPresent",array(objectAny(),256),"rejected",array(objectAny(),256),"queueReadback",objectAny(),"route",array(objectAny(),256),"linksOnlyBetweenNodes",bool(),"endpointsLeftUnconnected",bool(),"resourceCheck",objectAny(),"nodeType",str(128),"nodeRange",number(0,null,null),"total",integer(0,1000,null),"syncState",str(32))));
        add("game.schematicSearch","http-json","none",false,true,schema(List.of("query"),props("query",str(128),"limit",integer(1,100,20))),response(List.of("matches","total"),props("matches",array(objectAny(),100),"total",integer(0,100,null))));
        add("game.schematicPlace","http-json","always",false,true,"write",schema(List.of("name","x","y"),props("name",str(128),"x",integer(0,32767,null),"y",integer(0,32767,null),"mode",objectWith("type","string","enum",List.of("append","replace","preview")))),response(List.of("accepted","rejected","schematic","resourceCheck"),props("accepted",array(objectAny(),1000),"alreadyPresent",array(objectAny(),1000),"rejected",array(objectAny(),1000),"queueReadback",objectAny(),"schematic",str(128),"resourceCheck",objectAny(),"total",integer(0,1000,null),"syncState",str(32))));
        add("game.undo","http-json","always",false,true,"write",schema(List.of(),props("count",integer(1,32,1))),response(List.of("ok","reason"),props("ok",bool(),"reason",nullableString(64),"restoredCount",integer(0,10000,null),"undoDepth",integer(0,32,null),"redoDepth",integer(0,32,null),"scope",str(32),"queueReadback",objectAny())));
        add("game.redo","http-json","always",false,true,"write",schema(List.of(),props("count",integer(1,32,1))),response(List.of("ok","reason"),props("ok",bool(),"reason",nullableString(64),"restoredCount",integer(0,10000,null),"undoDepth",integer(0,32,null),"redoDepth",integer(0,32,null),"scope",str(32),"queueReadback",objectAny())));
        add("build.queue.add","http-json","always",false,true,"write",schema(List.of("plans"),props("plans",array(queuePlan,1000),"mode",objectWith("type","string","enum",List.of("append","replace","preview")))),response(List.of("accepted","rejected"),props("accepted",array(objectAny(),1000),"alreadyPresent",array(objectAny(),1000),"rejected",array(objectAny(),1000),"queueReadback",objectAny(),"preview",array(objectAny(),1000),"total",integer(0,10000,null),"syncState",str(32))));
        add("build.queue.list","http-json","none",false,true,schema(List.of(),props("playerId",integer(0,Integer.MAX_VALUE,null))),response(List.of("plans","total"),props("plans",array(objectAny(),10000),"total",integer(0,10000,null),"syncState",str(32))));
        add("build.queue.remove","http-json","always",false,true,"write",schema(List.of("indices"),props("indices",array(integer(0,10000,null),10000))),response(List.of("removed","total"),props("removed",array(integer(0,10000,null),10000),"total",integer(0,10000,null),"queueReadback",objectAny())));
        add("build.queue.clear","http-json","always",false,true,"write",empty(),response(List.of("ok","removedCount"),props("ok",bool(),"removedCount",integer(0,10000,null),"queueReadback",objectAny())));
        for(String action:List.of("pause","resume")) add("build.queue."+action,"http-json","always",false,true,"write",empty(),response(List.of("ok","paused"),props("ok",bool(),"paused",bool(),"previousPaused",bool(),"unitId",integer(0,Integer.MAX_VALUE,null),"planCount",integer(0,10000,null),"syncState",str(32))));
        add("build.queue.status","http-json","none",false,true,empty(),response(List.of("activePlan","progress","updateBuilding","buildingSpeed"),props("activePlan",anyValue(),"progress",anyValue(),"updateBuilding",bool(),"buildingSpeed",anyValue(),"queueTotal",integer(0,10000,null))));
        add("build.queue.preview","http-json","none",false,true,schema(List.of("plans"),props("plans",array(queuePlan,1000))),response(List.of("valid","invalid","conflicts","nonUnitBlocks"),props("valid",array(objectAny(),1000),"invalid",array(objectAny(),1000),"conflicts",array(objectAny(),1000),"nonUnitBlocks",array(objectAny(),1000))));

        add("build.patchProgram", "http-json", "whenCommitTrue", false, true,
            schema(List.of("processorId", "expectedProgramRevision", "edits"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "expectedProgramRevision", str(64),
                "commit", bool(false),
                "edits", array(schema(List.of("startLine", "deleteLineCount", "insertText"), props(
                    "startLine", integer(0, 4096, null),
                    "deleteLineCount", integer(0, 4096, null),
                    "insertText", str(65536))), 128))),
            response(List.of("accepted", "committed", "processorId", "programRevision",
                "previousProgramRevision", "previewSource", "instructionCount", "diagnostics"),
                props("accepted", bool(), "committed", bool(), "processorId", integer(0, null, null),
                    "programRevision", str(64), "previousProgramRevision", str(64), "previewSource", nullableString(65536),
                    "instructionCount", integer(0, null, null), "diagnostics", array(objectAny(), 4096))));
        add("build.getProgramAst", "http-json", "none", false, true,
            schema(List.of("processorId"), props("processorId", integer(0, Integer.MAX_VALUE, null))),
            response(List.of("astApiVersion", "processorId", "programRevision", "lineCount", "statementCount", "nodes", "diagnostics"),
                props("astApiVersion", integer(1, null, null), "processorId", integer(0, null, null),
                    "programRevision", str(64), "lineCount", integer(0, 4096, null),
                    "statementCount", integer(0, 4096, null), "nodes", array(objectAny(), 4096),
                    "diagnostics", array(objectAny(), 4096))));
        add("build.patchProgramAst", "http-json", "whenCommitTrue", false, true,
            schema(List.of("processorId", "expectedProgramRevision", "astOperations"), props(
                "processorId", integer(0, Integer.MAX_VALUE, null),
                "expectedProgramRevision", str(64),
                "commit", bool(false),
                "astOperations", array(astOperationSchema(), 128))),
            response(List.of("accepted", "committed", "processorId", "astApiVersion",
                "astOperationCount", "programRevision", "previousProgramRevision"),
                props("accepted", bool(), "committed", bool(), "processorId", integer(0, null, null),
                    "astApiVersion", integer(1, null, null), "astOperationCount", integer(1, 128, null),
                    "programRevision", str(64), "previousProgramRevision", str(64))));

        add("schematics.inspectBase64", "http-json", "none", false, false,
            schema(List.of("base64"), props("base64", str(2_000_000))),
            response(List.of("valid", "committed", "width", "height", "tileCount", "base64Sha256"),
                props("valid", bool(), "committed", bool(), "width", integer(1, 256, null),
                    "height", integer(1, 256, null), "tileCount", integer(0, 65536, null), "base64Sha256", str(64))));
        add("schematics.importBase64", "http-json", "whenCommitTrue", false, false,
            schema(List.of("base64"), props("base64", str(2_000_000), "name", str(100), "commit", bool(false))),
            response(List.of("accepted", "committed", "base64Sha256", "width", "height", "tileCount"),
                props("accepted", bool(), "committed", bool(), "base64Sha256", str(64),
                    "width", integer(1, 256, null), "height", integer(1, 256, null),
                    "tileCount", integer(0, 65536, null))));
        add("schematics.exportBase64", "http-json", "none", false, false,
            schema(List.of(), props(
                "libraryFile", str(255),
                "x", integer(0, 32767, null), "y", integer(0, 32767, null),
                "x2", integer(0, 32767, null), "y2", integer(0, 32767, null)),
                objectWith(
                    "oneOf", List.of(requiredOnly("libraryFile"), requiredOnly("x", "y", "x2", "y2")),
                    "allOf", List.of(objectWith(
                        "if", requiredOnly("libraryFile"),
                        "then", objectWith("not", objectWith("anyOf", List.of(
                            requiredOnly("x"), requiredOnly("y"), requiredOnly("x2"), requiredOnly("y2")))))))),
            response(List.of("base64", "base64Length", "base64Sha256", "format", "source", "width", "height", "tileCount"),
                props("base64", str(2_000_000), "base64Length", integer(1, 2_000_000, null),
                    "base64Sha256", str(64), "format", str(64), "source", str(32),
                    "width", integer(1, 256, null), "height", integer(1, 256, null),
                    "tileCount", integer(0, 65536, null))));
    }

    private AgentOperationSchemaCatalog() {}

    private static void add(String name, String transport, String mutationMode, boolean sessionRequired,
                            boolean gameThread, Map<String, Object> payload, Map<String, Object> response) {
        add(name, transport, mutationMode, sessionRequired, gameThread,
            "none".equals(mutationMode) ? "read" : "write", payload, response);
    }

    private static void add(String name, String transport, String mutationMode, boolean sessionRequired,
                            boolean gameThread, String permissionLevel, Map<String, Object> payload,
                            Map<String, Object> response) {
        if (!Set.of("read", "write", "privileged", "admin").contains(permissionLevel)) {
            throw new IllegalArgumentException("Invalid permission level: " + permissionLevel);
        }
        Operation value = new Operation(name, transport, mutationMode, sessionRequired, gameThread,
            permissionLevel, payload, response);
        if (OPERATIONS.putIfAbsent(name, value) != null) {
            throw new ExceptionInInitializerError("Duplicate Agent API operation schema: " + name);
        }
    }

    private static void addMemoryOperation(String name, boolean write, int capacity) {
        Map<String, Object> properties = props(
            "processorId", integer(0, Integer.MAX_VALUE, null),
            "memoryId", integer(0, Integer.MAX_VALUE, null),
            "linkName", str(128),
            "address", integer(0, capacity - 1, null));
        if (write) properties.put("value", anyScalar());
        List<String> required = write
            ? List.of("processorId", "address", "value")
            : List.of("processorId", "address");
        add(name, "http-json", write ? "always" : "none", false, true,
            schema(required, properties, anyOf(requiredOnly("memoryId"), requiredOnly("linkName"))),
            response(write
                ? List.of("processorId", "memoryId", "address", "capacity", "written", "oldValue", "newValue", "valueType")
                : List.of("processorId", "memoryId", "address", "capacity", "value", "valueType"),
                props("processorId", integer(0, null, null), "memoryId", integer(0, null, null),
                    "address", integer(0, capacity - 1, null), "capacity", integer(capacity, capacity, null),
                    "written", bool(), "oldValue", anyValue(), "newValue", anyValue(),
                    "value", anyValue(), "valueType", str(16))));
    }

    private static Map<String, Object> astOperationSchema() {
        Map<String, Object> replace = schema(List.of("type", "nodeId", "source"), props(
            "type", enumString("replace"), "nodeId", str(128), "source", str(8192)));
        Map<String, Object> delete = schema(List.of("type", "nodeId"), props(
            "type", enumString("delete"), "nodeId", str(128)));
        Map<String, Object> before = schema(List.of("type", "nodeId", "source"), props(
            "type", enumString("insertBefore"), "nodeId", str(128), "source", str(8192)));
        Map<String, Object> after = schema(List.of("type", "nodeId", "source"), props(
            "type", enumString("insertAfter"), "nodeId", str(128), "source", str(8192)));
        Map<String, Object> argument = schema(List.of("type", "nodeId", "argument", "value"), props(
            "type", enumString("setArgument"), "nodeId", str(128),
            "argument", str(64), "value", anyScalar()));
        return objectWith("type", "object", "oneOf", List.of(replace, delete, before, after, argument));
    }

    private static Map<String, Object> empty() {
        return schema(List.of(), props());
    }

    private static Map<String, Object> schema(List<String> required, Map<String, Object> properties) {
        return schema(required, properties, null);
    }

    private static Map<String, Object> schema(List<String> required, Map<String, Object> properties,
                                              Map<String, Object> combinator) {
        Map<String, Object> result = objectWith("type", "object", "properties", properties,
            "required", required, "additionalProperties", false);
        if (combinator != null) result.putAll(combinator);
        return result;
    }

    private static Map<String, Object> response(List<String> required, Map<String, Object> properties) {
        return objectWith("type", "object", "properties", properties, "required", required,
            "additionalProperties", true);
    }

    private static Map<String, Object> conditionalRequired(String property, Object value, String required) {
        return objectWith("allOf", List.of(objectWith(
            "if", objectWith("properties", props(property, objectWith("const", value)), "required", List.of(property)),
            "then", objectWith("required", List.of(required)))));
    }

    private static Map<String, Object> anyOf(Map<String, Object>... schemas) {
        return objectWith("anyOf", List.of(schemas));
    }

    private static Map<String, Object> requiredOnly(String... names) {
        return objectWith("required", List.of(names));
    }

    private static Map<String, Object> objectAny() {
        return objectWith("type", "object", "additionalProperties", true);
    }

    private static Map<String, Object> anyValue() {
        return objectWith("type", List.of("object", "array", "string", "number", "boolean", "null"));
    }

    private static Map<String, Object> anyScalar() {
        return objectWith("type", List.of("string", "number", "boolean", "null"));
    }

    private static Map<String, Object> nullableString(int maxLength) {
        return objectWith("type", List.of("string", "null"), "maxLength", maxLength);
    }

    private static Map<String, Object> str(int maxLength) {
        return objectWith("type", "string", "minLength", 1, "maxLength", maxLength);
    }

    private static Map<String, Object> str(int maxLength, String pattern) {
        return objectWith("type", "string", "minLength", 1, "maxLength", maxLength, "pattern", pattern);
    }

    private static Map<String, Object> enumString(String value) {
        return objectWith("const", value);
    }

    private static Map<String, Object> bool() {
        return objectWith("type", "boolean");
    }

    private static Map<String, Object> bool(boolean defaultValue) {
        return objectWith("type", "boolean", "default", defaultValue);
    }

    private static Map<String, Object> integer(long min, Long max, Long defaultValue) {
        Map<String, Object> result = objectWith("type", "integer", "minimum", min);
        if (max != null) result.put("maximum", max);
        if (defaultValue != null) result.put("default", defaultValue);
        return result;
    }

    private static Map<String, Object> integer(long min, long max, Object defaultValue) {
        return objectWith("type", "integer", "minimum", min, "maximum", max, "default", defaultValue);
    }

    private static Map<String, Object> number(double min, Double max, Double defaultValue) {
        Map<String, Object> result = objectWith("type", "number", "minimum", min);
        if (max != null) result.put("maximum", max);
        if (defaultValue != null) result.put("default", defaultValue);
        return result;
    }

    private static Map<String, Object> nullableNumber(double min, Double max) {
        Map<String, Object> result = objectWith("type", List.of("number", "null"), "minimum", min);
        if (max != null) result.put("maximum", max);
        return result;
    }

    private static Map<String, Object> array(Map<String, Object> items, int ignoredLegacyMaximum) {
        return objectWith("type", "array", "items", items);
    }

    private static Map<String, Object> objectWith(Object... values) {
        return AgentJson.object(values);
    }

    private static Map<String, Object> props(Object... values) {
        return AgentJson.object(values);
    }

    public static boolean contains(String operation) {
        return OPERATIONS.containsKey(operation);
    }

    public static boolean isMutation(String operationName, Map<String, Object> payload) {
        Operation operation = OPERATIONS.get(operationName);
        if (operation == null || "read".equals(operation.permissionLevel())) return false;
        return switch (operation.mutationMode()) {
            case "always" -> true;
            case "whenCommitTrue" -> Boolean.TRUE.equals(payload.get("commit"));
            default -> false;
        };
    }

    public static boolean isHttpOperation(String operation) {
        Operation value = OPERATIONS.get(operation);
        return value != null && "http-json".equals(value.transport());
    }

    public static Set<String> httpOperations() {
        Set<String> result = new LinkedHashSet<>();
        for (Operation operation : OPERATIONS.values()) {
            if ("http-json".equals(operation.transport())) result.add(operation.name());
        }
        return Collections.unmodifiableSet(result);
    }

    public static Map<String, List<String>> namespaces() {
        Map<String, List<String>> result = new LinkedHashMap<>();
        for (Operation operation : OPERATIONS.values()) {
            String namespace = operation.name().substring(0, operation.name().indexOf('.'));
            result.computeIfAbsent(namespace, ignored -> new ArrayList<>()).add(operation.name());
        }
        Map<String, List<String>> immutable = new LinkedHashMap<>();
        result.forEach((name, values) -> immutable.put(name, List.copyOf(values)));
        return Collections.unmodifiableMap(immutable);
    }

    public static String revision() {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256")
                .digest(AgentJson.stringify(describeAll()).getBytes(StandardCharsets.UTF_8));
            StringBuilder result = new StringBuilder(hash.length * 2);
            for (byte value : hash) result.append(String.format(Locale.ROOT, "%02x", value & 0xff));
            return result.substring(0, 16);
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }

    public static Map<String, Object> describeAll() {
        Map<String, Object> result = new LinkedHashMap<>();
        for (Operation operation : OPERATIONS.values()) {
            result.put(operation.name(), operation.describe());
        }
        return result;
    }

    public static Map<String, Object> describe(String name) {
        Operation operation = OPERATIONS.get(name);
        return operation == null ? null : operation.describe();
    }

    public static Validation validatePayload(String operationName, Map<String, Object> payload) {
        Operation operation = OPERATIONS.get(operationName);
        if (operation == null) return new Validation(false, List.of(AgentJson.object(
            "code", "UNSUPPORTED_OPERATION_SCHEMA", "message", "No operation schema is registered.")));
        List<Map<String, Object>> diagnostics = new ArrayList<>();
        validateObject(payload, operation.payloadSchema(), "$.payload", diagnostics);
        return new Validation(diagnostics.isEmpty(), List.copyOf(diagnostics));
    }

    public static Validation validateResponse(String operationName, Map<String, Object> response) {
        Operation operation = OPERATIONS.get(operationName);
        if (operation == null) return new Validation(false, List.of(AgentJson.object(
            "code", "UNSUPPORTED_OPERATION_SCHEMA", "message", "No operation schema is registered.")));
        List<Map<String, Object>> diagnostics = new ArrayList<>();
        validateObject(response, operation.responseSchema(), "$.payload", diagnostics);
        return new Validation(diagnostics.isEmpty(), List.copyOf(diagnostics));
    }

    private static void validateObject(Object value, Map<String, Object> schema, String path,
                                       List<Map<String, Object>> diagnostics) {
        if (!(value instanceof Map<?, ?> object)) {
            diagnostics.add(issue("TYPE_MISMATCH", path, "object", value == null ? "null" : value.getClass().getSimpleName()));
            return;
        }
        Object requiredRaw = schema.get("required");
        if (requiredRaw instanceof List<?> required) {
            for (Object name : required) {
                if (name instanceof String key && !object.containsKey(key)) {
                    diagnostics.add(issue("REQUIRED_PROPERTY_MISSING", path + "." + key, "present", "missing"));
                }
            }
        }
        Object propertiesRaw = schema.get("properties");
        Map<?, ?> properties = propertiesRaw instanceof Map<?, ?> map ? map : Map.of();
        if (Boolean.FALSE.equals(schema.get("additionalProperties"))) {
            for (Object key : object.keySet()) {
                if (!properties.containsKey(key)) {
                    diagnostics.add(issue("UNKNOWN_PROPERTY", path + "." + key, "declared property", "unknown"));
                }
            }
        }
        for (Map.Entry<?, ?> entry : object.entrySet()) {
            if (!(entry.getKey() instanceof String key)) continue;
            Object childSchemaRaw = properties.get(key);
            if (!(childSchemaRaw instanceof Map<?, ?> childSchema)) continue;
            @SuppressWarnings("unchecked")
            Map<String, Object> cast = (Map<String, Object>) childSchema;
            validateValue(entry.getValue(), cast, path + "." + key, diagnostics);
        }
        validateCombinators(object, schema, path, diagnostics);
    }

    private static void validateValue(Object value, Map<String, Object> schema, String path,
                                      List<Map<String, Object>> diagnostics) {
        Object typeRaw = schema.get("type");
        if (typeRaw instanceof String type && !matchesType(value, type)) {
            diagnostics.add(issue("TYPE_MISMATCH", path, type, value == null ? "null" : value.getClass().getSimpleName()));
            return;
        }
        if (typeRaw instanceof List<?> types && types.stream().noneMatch(type -> matchesType(value, String.valueOf(type)))) {
            diagnostics.add(issue("TYPE_MISMATCH", path, String.valueOf(types), value == null ? "null" : value.getClass().getSimpleName()));
            return;
        }
        if (schema.containsKey("const") && !schema.get("const").equals(value)) {
            diagnostics.add(issue("CONST_MISMATCH", path, String.valueOf(schema.get("const")), String.valueOf(value)));
        }
        if (schema.get("enum") instanceof List<?> values && !values.contains(value)) {
            diagnostics.add(issue("ENUM_MISMATCH", path, values.toString(), String.valueOf(value)));
        }
        if (value instanceof String text) {
            checkBound(text.length(), schema.get("minLength"), schema.get("maxLength"), path, diagnostics, "STRING_LENGTH");
            if (schema.get("pattern") instanceof String pattern && !Pattern.matches(pattern, text)) {
                diagnostics.add(issue("PATTERN_MISMATCH", path, pattern, text));
            }
        }
        if (value instanceof Number number) {
            if (schema.get("minimum") instanceof Number min && number.doubleValue() < min.doubleValue()) {
                diagnostics.add(issue("BELOW_MINIMUM", path, String.valueOf(min), String.valueOf(number)));
            }
            if (schema.get("maximum") instanceof Number max && number.doubleValue() > max.doubleValue()) {
                diagnostics.add(issue("ABOVE_MAXIMUM", path, String.valueOf(max), String.valueOf(number)));
            }
            if (!Double.isFinite(number.doubleValue())) diagnostics.add(issue("NON_FINITE_NUMBER", path, "finite", String.valueOf(number)));
            if ("integer".equals(typeRaw) && number.doubleValue() != Math.rint(number.doubleValue())) {
                diagnostics.add(issue("INTEGER_REQUIRED", path, "integer", String.valueOf(number)));
            }
        }
        if (value instanceof List<?> items) {
            if (schema.get("maxItems") instanceof Number max && items.size() > max.intValue()) {
                diagnostics.add(issue("TOO_MANY_ITEMS", path, "at most " + max, String.valueOf(items.size())));
            }
            Object itemSchema = schema.get("items");
            if (itemSchema instanceof Map<?, ?> map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> cast = (Map<String, Object>) map;
                for (int i = 0; i < items.size(); i++) validateValue(items.get(i), cast, path + "[" + i + "]", diagnostics);
            }
        }
        if (value instanceof Map<?, ?> object && schema.get("type") instanceof String type && "object".equals(type)) {
            @SuppressWarnings("unchecked")
            Map<String, Object> cast = (Map<String, Object>) schema;
            validateObject(object, cast, path, diagnostics);
        }
    }

    private static void validateCombinators(Map<?, ?> object, Map<String, Object> schema, String path,
                                            List<Map<String, Object>> diagnostics) {
        if (schema.get("anyOf") instanceof List<?> anyOf) {
            int matches = 0;
            for (Object option : anyOf) {
                if (option instanceof Map<?, ?> map && requiredMatches(object, map)) matches++;
            }
            if (matches == 0) diagnostics.add(issue("ANY_OF_FAILED", path, "one allowed alternative", "none"));
        }
        if (schema.get("oneOf") instanceof List<?> oneOf) {
            int matches = 0;
            Map<?, ?> matchedSchema = null;
            for (Object option : oneOf) {
                if (option instanceof Map<?, ?> map && schemaMatches(object, map)) {
                    matches++;
                    matchedSchema = map;
                }
            }
            if (matches != 1) {
                diagnostics.add(issue("ONE_OF_FAILED", path, "exactly one allowed alternative", String.valueOf(matches)));
            } else if (matchedSchema != null) {
                @SuppressWarnings("unchecked")
                Map<String, Object> cast = (Map<String, Object>) matchedSchema;
                validateObject(object, cast, path, diagnostics);
            }
        }
        if (schema.get("allOf") instanceof List<?> allOf) {
            for (Object item : allOf) {
                if (!(item instanceof Map<?, ?> rule)) continue;
                if (rule.get("if") instanceof Map<?, ?> condition && conditionMatches(object, condition)) {
                    if (rule.get("then") instanceof Map<?, ?> then) {
                        if (then.get("required") instanceof List<?> required) {
                            for (Object name : required) {
                                if (name instanceof String key && !object.containsKey(key)) {
                                    diagnostics.add(issue("CONDITIONAL_PROPERTY_MISSING",
                                        path + "." + key, "required when condition matches", "missing"));
                                }
                            }
                        }
                        if (then.get("not") instanceof Map<?, ?> forbidden
                            && schemaMatches(object, forbidden)) {
                            diagnostics.add(issue("CONDITIONAL_PROPERTY_FORBIDDEN",
                                path, "properties allowed by the active source alternative",
                                "forbidden property combination"));
                        }
                    }
                }
            }
        }
    }

    private static boolean requiredMatches(Map<?, ?> object, Map<?, ?> schema) {
        if (!(schema.get("required") instanceof List<?> required)) return true;
        for (Object name : required) {
            if (!(name instanceof String key) || !object.containsKey(key)) return false;
        }
        return true;
    }

    private static boolean schemaMatches(Object value, Map<?, ?> schema) {
        Object typeRaw = schema.get("type");
        if (typeRaw instanceof String type && !matchesType(value, type)) return false;
        if (typeRaw instanceof List<?> types
            && types.stream().noneMatch(type -> matchesType(value, String.valueOf(type)))) return false;
        if (schema.containsKey("const") && !schema.get("const").equals(value)) return false;
        if (schema.get("enum") instanceof List<?> values && !values.contains(value)) return false;

        if (value instanceof Map<?, ?> object) {
            if (!requiredMatches(object, schema)) return false;
            Map<?, ?> properties = schema.get("properties") instanceof Map<?, ?> map ? map : Map.of();
            if (Boolean.FALSE.equals(schema.get("additionalProperties"))) {
                for (Object key : object.keySet()) if (!properties.containsKey(key)) return false;
            }
            for (Map.Entry<?, ?> entry : object.entrySet()) {
                Object childSchema = properties.get(entry.getKey());
                if (childSchema instanceof Map<?, ?> child && !schemaMatches(entry.getValue(), child)) return false;
            }
        }
        if (value instanceof String text) {
            if (schema.get("minLength") instanceof Number min && text.length() < min.intValue()) return false;
            if (schema.get("maxLength") instanceof Number max && text.length() > max.intValue()) return false;
            if (schema.get("pattern") instanceof String pattern && !Pattern.matches(pattern, text)) return false;
        }
        if (value instanceof Number number) {
            if (!Double.isFinite(number.doubleValue())) return false;
            if (schema.get("minimum") instanceof Number min && number.doubleValue() < min.doubleValue()) return false;
            if (schema.get("maximum") instanceof Number max && number.doubleValue() > max.doubleValue()) return false;
        }
        if (value instanceof List<?> items) {
            if (schema.get("maxItems") instanceof Number max && items.size() > max.intValue()) return false;
            if (schema.get("items") instanceof Map<?, ?> itemSchema) {
                for (Object item : items) if (!schemaMatches(item, itemSchema)) return false;
            }
        }
        if (schema.get("anyOf") instanceof List<?> anyOf
            && anyOf.stream().noneMatch(option -> option instanceof Map<?, ?> map && schemaMatches(value, map))) {
            return false;
        }
        if (schema.get("oneOf") instanceof List<?> oneOf
            && oneOf.stream().filter(option -> option instanceof Map<?, ?> map && schemaMatches(value, map)).count() != 1) {
            return false;
        }
        if (schema.get("not") instanceof Map<?, ?> forbidden && schemaMatches(value, forbidden)) return false;
        return true;
    }

    private static boolean conditionMatches(Map<?, ?> object, Map<?, ?> condition) {
        boolean hasCondition = false;
        if (condition.get("required") instanceof List<?> required) {
            hasCondition = true;
            for (Object name : required) {
                if (!(name instanceof String key) || !object.containsKey(key)) return false;
            }
        }
        if (condition.get("properties") instanceof Map<?, ?> properties) {
            hasCondition = true;
            for (Map.Entry<?, ?> entry : properties.entrySet()) {
                if (!(entry.getKey() instanceof String key) || !object.containsKey(key)) return false;
                if (entry.getValue() instanceof Map<?, ?> expected && expected.containsKey("const")
                    && !expected.get("const").equals(object.get(key))) return false;
            }
        }
        return hasCondition;
    }

    private static void checkBound(int actual, Object minimum, Object maximum, String path,
                                   List<Map<String, Object>> diagnostics, String code) {
        if (minimum instanceof Number min && actual < min.intValue()) {
            diagnostics.add(issue(code, path, "at least " + min, String.valueOf(actual)));
        }
        if (maximum instanceof Number max && actual > max.intValue()) {
            diagnostics.add(issue(code, path, "at most " + max, String.valueOf(actual)));
        }
    }

    private static boolean matchesType(Object value, String type) {
        return switch (type) {
            case "object" -> value instanceof Map<?, ?>;
            case "array" -> value instanceof List<?>;
            case "string" -> value instanceof String;
            case "boolean" -> value instanceof Boolean;
            case "integer" -> value instanceof Number number && Double.isFinite(number.doubleValue())
                && number.doubleValue() == Math.rint(number.doubleValue());
            case "number" -> value instanceof Number number && Double.isFinite(number.doubleValue());
            case "null" -> value == null;
            default -> false;
        };
    }

    private static Map<String, Object> issue(String code, String path, String expected, String actual) {
        return AgentJson.object("code", code, "path", path, "expected", expected, "actual", actual);
    }

    private record Operation(String name, String transport, String mutationMode, boolean sessionRequired,
                             boolean gameThread, String permissionLevel, Map<String, Object> payloadSchema,
                             Map<String, Object> responseSchema) {
        Map<String, Object> describe() {
            return AgentJson.object(
                "operation", name,
                "transport", transport,
                "payloadSchema", payloadSchema,
                "responseSchema", responseSchema,
                "mutability", mutationMode,
                "permissionLevel", permissionLevel,
                "idempotencyKeyRequired", !"none".equals(mutationMode),
                "idempotencyCondition", "whenCommitTrue".equals(mutationMode) ? "payload.commit == true"
                    : "always".equals(mutationMode) ? "always" : "never",
                "debugSessionRequired", sessionRequired,
                "threadAffinity", gameThread ? "mindustry-application-thread" : "provider-thread"
            );
        }
    }

    public record Validation(boolean valid, List<Map<String, Object>> diagnostics) {}
}
