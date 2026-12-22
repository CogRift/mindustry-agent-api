package com.cogrift.mlogly.agent;
import org.junit.jupiter.api.Test;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;
class AgentEventFeedTest {
 @Test void priorityAndBackoff(){AgentEventFeed f=new AgentEventFeed(4);assertTrue(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1000));assertFalse(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1200));assertTrue(f.publish("other",AgentEventFeed.Priority.LOW,Map.of("type","chat"),1000));assertEquals("threat",f.poll().key());assertNotNull(f.summary(1000,1000));assertNull(f.summary(1500,1000));assertTrue(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1600));f.clear("threat");assertTrue(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1700));}
}
