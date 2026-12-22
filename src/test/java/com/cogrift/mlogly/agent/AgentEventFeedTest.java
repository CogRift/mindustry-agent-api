package com.cogrift.mlogly.agent;
import org.junit.jupiter.api.Test;
import java.util.Map;
import static org.junit.jupiter.api.Assertions.*;
class AgentEventFeedTest {
 @Test void priorityAndClearResetDedup(){
  AgentEventFeed f=new AgentEventFeed(4);
  assertTrue(f.publish("low",AgentEventFeed.Priority.LOW,Map.of("type","chat"),1000));
  assertTrue(f.publish("normal",AgentEventFeed.Priority.NORMAL,Map.of("type","blockChanged"),1000));
  assertTrue(f.publish("high",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1000));
  assertEquals("high",f.poll().key());assertEquals("normal",f.poll().key());assertEquals("low",f.poll().key());
  assertTrue(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1000));
  assertFalse(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1499));
  assertTrue(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),1500));
  assertFalse(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),2499));
  f.clear("threat");assertTrue(f.publish("threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),2000));
 }
 @Test void exponentialBackoffCapsAtThirtyTwoSeconds(){
  AgentEventFeed f=new AgentEventFeed(8);long now=10_000;
  long[] delays={500,1000,2000,4000,8000,16000,32000,32000};
  for(long delay:delays){
   assertTrue(f.publish("same-threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),now));
   assertFalse(f.publish("same-threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),now+delay-1));
   f.poll();now+=delay;
  }
  assertTrue(f.publish("same-threat",AgentEventFeed.Priority.HIGH,Map.of("type","coreDamage"),now));
 }
 @Test void highPriorityEvictsLowPriorityWhenCapacityIsFull(){
  AgentEventFeed f=new AgentEventFeed(2);
  assertTrue(f.publish("low-a",AgentEventFeed.Priority.LOW,Map.of(),1000));
  assertTrue(f.publish("normal",AgentEventFeed.Priority.NORMAL,Map.of(),1000));
  assertTrue(f.publish("high",AgentEventFeed.Priority.HIGH,Map.of(),1000));
  assertEquals("high",f.poll().key());assertEquals("normal",f.poll().key());assertEquals(1L,f.summary(1000,1000).get("dropped"));
 }
 @Test void summaryIsRateLimitedAndReportsSyntheticEventCounts(){
  AgentEventFeed f=new AgentEventFeed(4);
  assertTrue(f.publish("synthetic-fire",AgentEventFeed.Priority.HIGH,Map.of("type","fire"),1000));
  Map<String,Object> first=f.summary(1000,1000);assertEquals(1L,first.get("accepted"));assertEquals(1,first.get("queued"));
  assertNull(f.summary(1500,1000));assertNotNull(f.summary(2000,1000));
 }
}
