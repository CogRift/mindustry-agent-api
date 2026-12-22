package com.cogrift.mlogly.agent;
import java.util.*;
/** Bounded named worker registry; task execution is delegated to the AI controller. */
public final class AgentWorkerDispatcher {
 public enum State{RUNNING,PAUSED,STOPPED}
 private final int limit,parallelism;private final Map<String,Worker> workers=new LinkedHashMap<>();private final List<Map<String,Object>> reports=new ArrayList<>();
 public AgentWorkerDispatcher(int limit,int parallelism){if(limit<1||parallelism<1)throw new IllegalArgumentException();this.limit=limit;this.parallelism=parallelism;}
 public synchronized Map<String,Object> register(String id,String task,int priority,boolean persistent){if(id==null||!id.matches("[A-Za-z0-9_.-]{1,48}")||task==null||task.isBlank())throw new IllegalArgumentException("invalid worker");if(!workers.containsKey(id)&&workers.size()>=limit)throw new IllegalStateException("WORKER_LIMIT");Worker w=new Worker(id,task,Math.max(0,Math.min(100,priority)),persistent);workers.put(id,w);return view(w);}
 public synchronized Map<String,Object> pause(String id){Worker w=require(id);w.state=State.PAUSED;return view(w);}
 public synchronized Map<String,Object> resume(String id){Worker w=require(id);if(w.state==State.STOPPED)throw new IllegalStateException("WORKER_STOPPED");w.state=State.RUNNING;return view(w);}
 public synchronized Map<String,Object> stop(String id){Worker w=require(id);w.state=State.STOPPED;return view(w);}
 public synchronized boolean remove(String id){Worker w=require(id);if(w.persistent)throw new IllegalStateException("PERSISTENT_WORKER_CANNOT_BE_REMOVED");workers.remove(id);return true;}
 public synchronized List<Map<String,Object>> list(){return workers.values().stream().map(this::view).toList();}
 public synchronized Map<String,Object> report(String id,String status,String detail){Worker w=require(id);Map<String,Object> r=AgentJson.object("workerId",id,"time",System.currentTimeMillis(),"status",status,"detail",detail==null?"":detail);reports.add(r);if(reports.size()>200)reports.remove(0);w.lastReport=(Long)r.get("time");return r;}
 public synchronized List<Map<String,Object>> reports(int max){return List.copyOf(reports.subList(Math.max(0,reports.size()-Math.max(1,Math.min(100,max))),reports.size()));}
 public synchronized List<Map<String,Object>> runnable(int max){return workers.values().stream().filter(w->w.state==State.RUNNING).sorted(Comparator.comparingInt((Worker w)->w.priority).reversed()).limit(Math.min(parallelism,Math.max(0,max))).map(this::view).toList();}
 private Worker require(String id){Worker w=workers.get(id);if(w==null)throw new IllegalArgumentException("WORKER_NOT_FOUND");return w;}
 private Map<String,Object> view(Worker w){return AgentJson.object("id",w.id,"task",w.task,"priority",w.priority,"persistent",w.persistent,"state",w.state.name(),"lastReport",w.lastReport);}
 private static final class Worker{final String id,task;final int priority;final boolean persistent;State state=State.RUNNING;Long lastReport;Worker(String i,String t,int p,boolean x){id=i;task=t;priority=p;persistent=x;}}
}
