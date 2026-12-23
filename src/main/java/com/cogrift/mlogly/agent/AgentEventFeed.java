package com.cogrift.mlogly.agent;
import java.util.*;
import java.util.concurrent.PriorityBlockingQueue;
import java.util.concurrent.atomic.AtomicLong;
/** Bounded priority event feed with per-key exponential suppression. */
public final class AgentEventFeed {
 public enum Priority { HIGH, NORMAL, LOW }
 private final int capacity; private final PriorityBlockingQueue<Entry> queue=new PriorityBlockingQueue<>();
 private final Map<String,Gate> gates=new HashMap<>(); private final AtomicLong sequence=new AtomicLong();
 private long dropped,lastSummaryAt,accepted;
 public AgentEventFeed(int capacity){if(capacity<1)throw new IllegalArgumentException("capacity");this.capacity=capacity;}
 public synchronized boolean publish(String key,Priority priority,Map<String,Object> payload,long now){
  Objects.requireNonNull(key);Objects.requireNonNull(priority);Objects.requireNonNull(payload);Gate gate=gates.computeIfAbsent(key,k->new Gate());
  if(now<gate.nextAllowedAt){gate.suppressed++;return false;}
  if(queue.size()>=capacity){Entry lowest=queue.stream().max(Comparator.naturalOrder()).orElse(null);if(lowest==null||lowest.priority.ordinal()<=priority.ordinal()){dropped++;return false;}queue.remove(lowest);dropped++;}
  queue.add(new Entry(priority,sequence.incrementAndGet(),now,key,Collections.unmodifiableMap(new LinkedHashMap<>(payload))));accepted++;
  gate.nextAllowedAt=now+Math.min(60000L,500L<<Math.min(gate.exponent,6));gate.exponent=Math.min(7,gate.exponent+1);gate.suppressed=0;notifyAll();return true;
 }
 public synchronized void clear(String key){gates.remove(key);queue.removeIf(entry->entry.key().equals(key));}
 public synchronized Entry poll(){return queue.poll();}
 public synchronized List<Entry> drain(int max){List<Entry> out=new ArrayList<>();while(out.size()<max){Entry e=queue.poll();if(e==null)break;out.add(e);}return List.copyOf(out);}
 public synchronized List<Entry> awaitDrain(int max,long waitMs){long deadline=System.currentTimeMillis()+Math.max(0,Math.min(1000,waitMs));while(queue.isEmpty()&&waitMs>0){long left=deadline-System.currentTimeMillis();if(left<=0)break;try{wait(left);}catch(InterruptedException e){Thread.currentThread().interrupt();break;}}return drain(max);}
 public synchronized Map<String,Object> summary(long now,long interval){if(now-lastSummaryAt<interval)return null;lastSummaryAt=now;return AgentJson.object("time",now,"queued",queue.size(),"accepted",accepted,"dropped",dropped,"dedupKeys",gates.size(),"suppressed",gates.values().stream().mapToLong(g->g.suppressed).sum());}
 public synchronized int size(){return queue.size();}
 public record Entry(Priority priority,long sequence,long time,String key,Map<String,Object> payload) implements Comparable<Entry>{public int compareTo(Entry o){int p=Integer.compare(priority.ordinal(),o.priority.ordinal());return p!=0?p:Long.compare(sequence,o.sequence);}}
 private static final class Gate{long nextAllowedAt;int exponent;long suppressed;}
}
