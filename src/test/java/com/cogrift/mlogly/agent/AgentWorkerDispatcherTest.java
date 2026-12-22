package com.cogrift.mlogly.agent;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
class AgentWorkerDispatcherTest {
 @Test void enforcesBoundAndLifecycleAndReports(){AgentWorkerDispatcher d=new AgentWorkerDispatcher(2,1);d.register("defense","guard core",90,true);d.register("mining","mine silicon",40,false);assertEquals(1,d.runnable(8).size());assertThrows(IllegalStateException.class,()->d.register("supply","supply turrets",30,true));d.pause("defense");assertEquals("mining",d.runnable(8).get(0).get("id"));d.report("mining","ok","queue active");assertEquals(1,d.reports(10).size());d.stop("mining");assertTrue(d.runnable(8).isEmpty());assertThrows(IllegalStateException.class,()->d.resume("mining"));assertTrue(d.remove("mining"));assertThrows(IllegalStateException.class,()->d.remove("defense"));}
}
