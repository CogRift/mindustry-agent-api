package com.cogrift.mlogly.agent;
import java.io.IOException;
import java.nio.file.*;
import java.util.*;
/** Durable named construction plans, independent from snapshot cursors. */
public final class NamedPlanStore {
 private final Path file;private final Map<String,Map<String,Object>> plans=new LinkedHashMap<>();private String active;
 public NamedPlanStore(Path file){this.file=Objects.requireNonNull(file);load();}
 public synchronized Map<String,Object> save(String name,List<Map<String,Object>> blocks,List<String> tags){
  validateName(name);if(blocks==null||blocks.isEmpty()||blocks.size()>4096)throw new IllegalArgumentException("blocks must contain 1..4096 entries");
  List<Map<String,Object>> copy=new ArrayList<>();Set<String> positions=new HashSet<>();
  for(Map<String,Object>b:blocks){int x=number(b,"x"),y=number(b,"y"),rotation=b.get("rotation") instanceof Number n?n.intValue():0;String type=String.valueOf(b.get("type"));if(type.isBlank()||rotation<0||rotation>3)throw new IllegalArgumentException("invalid block");if(!positions.add(x+":"+y))throw new IllegalArgumentException("duplicate block position");copy.add(AgentJson.object("x",x,"y",y,"type",type,"rotation",rotation,"config",b.get("config")));}
  Map<String,Object> plan=AgentJson.object("name",name,"blocks",List.copyOf(copy),"meta",AgentJson.object("createdAt",System.currentTimeMillis(),"tags",tags==null?List.of():List.copyOf(tags)),"paused",false);plans.put(name,plan);persist();return plan;
 }
 public synchronized List<Map<String,Object>> list(){return plans.values().stream().map(p->AgentJson.object("name",p.get("name"),"blockCount",((List<?>)p.get("blocks")).size(),"paused",p.get("paused"),"active",Objects.equals(active,p.get("name")),"meta",p.get("meta"))).toList();}
 public synchronized Map<String,Object> get(String name){Map<String,Object>p=plans.get(name);if(p==null)throw new IllegalArgumentException("PLAN_NOT_FOUND");return p;}
 public synchronized boolean delete(String name){boolean removed=plans.remove(name)!=null;if(Objects.equals(active,name))active=null;if(removed)persist();return removed;}
 public synchronized Map<String,Object> pause(String name,boolean paused){Map<String,Object>p=new LinkedHashMap<>(get(name));p.put("paused",paused);plans.put(name,p);persist();return p;}
 public synchronized Map<String,Object> activate(String name){get(name);active=name;persist();return AgentJson.object("active",active);}
 public synchronized String active(){return active;}
 private static int number(Map<String,Object>m,String k){if(!(m.get(k) instanceof Number n))throw new IllegalArgumentException(k+" required");return n.intValue();}
 private static void validateName(String n){if(n==null||!n.matches("[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}"))throw new IllegalArgumentException("invalid plan name");}
 private void load(){if(!Files.isRegularFile(file))return;try{Map<String,Object>root=AgentJson.parseObject(Files.readString(file));Object raw=root.get("plans");if(raw instanceof List<?> list)for(Object item:list)if(item instanceof Map<?,?> m){Map<String,Object>p=new LinkedHashMap<>();m.forEach((k,v)->p.put(String.valueOf(k),v));if(p.get("name") instanceof String n)plans.put(n,p);}if(root.get("active") instanceof String s&&plans.containsKey(s))active=s;}catch(Exception ignored){plans.clear();active=null;}}
 private void persist(){try{Files.createDirectories(file.toAbsolutePath().getParent());Path tmp=file.resolveSibling(file.getFileName()+".tmp");Files.writeString(tmp,AgentJson.stringify(AgentJson.object("active",active,"plans",plans.values())));try{Files.move(tmp,file,StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);}catch(AtomicMoveNotSupportedException e){Files.move(tmp,file,StandardCopyOption.REPLACE_EXISTING);}}catch(IOException e){throw new IllegalStateException("PLAN_STORE_IO",e);}}
}
