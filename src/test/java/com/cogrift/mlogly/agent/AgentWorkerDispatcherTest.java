package com.cogrift.mlogly.agent;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Path;
import static org.junit.jupiter.api.Assertions.*;
class AgentWorkerDispatcherTest {
 @TempDir Path dir;
 @Test void enforcesBoundAndLifecycleAndReports(){AgentWorkerDispatcher d=new AgentWorkerDispatcher(2,1);d.register("defense","guard core",90,true);d.register("mining","mine silicon",40,false);assertEquals(1,d.runnable(8).size());assertThrows(IllegalStateException.class,()->d.register("supply","supply turrets",30,true));d.pause("defense");assertEquals("mining",d.runnable(8).get(0).get("id"));d.report("mining","ok","queue active");assertEquals(1,d.reports(10).size());d.stop("mining");assertTrue(d.runnable(8).isEmpty());assertThrows(IllegalStateException.class,()->d.resume("mining"));assertTrue(d.remove("mining"));assertThrows(IllegalStateException.class,()->d.remove("defense"));}
 @Test void persistsPermanentAndTemporaryWorkerStateAndReports(){Path file=dir.resolve("workers.json");AgentWorkerDispatcher first=new AgentWorkerDispatcher(3,2,file);first.register("defense","guard core",90,true);first.register("scout","survey map",20,false);first.pause("defense");first.report("defense","watching","perimeter stable");AgentWorkerDispatcher loaded=new AgentWorkerDispatcher(3,2,file);assertEquals("PAUSED",loaded.list().get(0).get("state"));assertEquals(1,loaded.reports(10).size());assertEquals("defense",loaded.reports(10).get(0).get("workerId"));assertEquals(1,loaded.runnable(8).size());}
}
