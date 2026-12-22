package com.cogrift.mlogly.agent;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Path;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
class NamedPlanStoreTest {
 @TempDir Path dir;
 @Test void persistsNamedPlansAndLifecycle(){Path p=dir.resolve("plans.json");NamedPlanStore s=new NamedPlanStore(p);s.save("base",List.of(AgentJson.object("x",4,"y",7,"type","copper-wall","rotation",2,"config",null)),List.of("defense"));s.pause("base",true);s.activate("base");NamedPlanStore loaded=new NamedPlanStore(p);assertEquals("base",loaded.active());assertEquals(true,loaded.get("base").get("paused"));assertEquals(1,((List<?>)loaded.get("base").get("blocks")).size());loaded.pause("base",false);assertFalse((Boolean)loaded.get("base").get("paused"));assertTrue(loaded.delete("base"));assertTrue(loaded.list().isEmpty());}
 @Test void rejectsDuplicateCoordinates(){NamedPlanStore s=new NamedPlanStore(dir.resolve("p.json"));assertThrows(IllegalArgumentException.class,()->s.save("x",List.of(AgentJson.object("x",1,"y",1,"type","a"),AgentJson.object("x",1,"y",1,"type","b")),List.of()));}
}
