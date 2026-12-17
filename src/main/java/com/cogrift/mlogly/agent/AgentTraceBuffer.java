package com.cogrift.mlogly.agent;

import arc.util.Time;
import mindustry.gen.Building;
import mindustry.gen.Groups;
import mindustry.logic.LExecutor;
import mindustry.world.blocks.logic.LogicBlock;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Bounded sampled trace. Mindustry does not expose a per-instruction observer;
 * records are explicitly labelled as application-update samples.
 */
public final class AgentTraceBuffer {
    private static final int CAPACITY = 5000;

    private final ArrayDeque<Map<String, Object>> events = new ArrayDeque<>();
    private final Map<Integer, Snapshot> previous = new HashMap<>();
    private long sequence;

    public synchronized void sample() {
        Set<Integer> active = new HashSet<>();
        if (Groups.build == null) return;

        Groups.build.each(building -> {
            if (!(building instanceof LogicBlock.LogicBuild processor) || !processor.isValid()) return;

            int id = processor.id;
            active.add(id);
            LExecutor executor = processor.executor;
            int programCounter = executor == null || executor.counter == null
                ? -1 : (int) Math.floor(executor.counter.numval);
            boolean enabled = processor.enabled;
            Snapshot before = previous.put(id, new Snapshot(programCounter, enabled));

            if (before == null) {
                append("processor.observed", id, programCounter, enabled);
            } else if (before.programCounter != programCounter || before.enabled != enabled) {
                append("processor.state-sampled", id, programCounter, enabled);
            }
        });

        previous.keySet().removeIf(id -> !active.contains(id));
    }

    private void append(String eventType, int processorId, int programCounter, boolean enabled) {
        Map<String, Object> event = AgentJson.object(
            "sequence", ++sequence,
            "eventType", eventType,
            "processorId", processorId,
            "programCounter", programCounter,
            "enabled", enabled,
            "simulationTime", Time.time
        );
        events.addLast(event);
        while (events.size() > CAPACITY) events.removeFirst();
    }

    public synchronized Map<String, Object> after(long afterSequence, int limit) {
        long earliest = events.isEmpty() ? sequence + 1 : number(events.peekFirst().get("sequence"));
        boolean gap = afterSequence < earliest - 1;
        List<Map<String, Object>> selected = new ArrayList<>();
        long next = afterSequence;

        for (Map<String, Object> event : events) {
            long eventSequence = number(event.get("sequence"));
            if (eventSequence <= afterSequence) continue;
            if (selected.size() >= limit) break;
            selected.add(event);
            next = eventSequence;
        }

        return AgentJson.object(
            "events", selected,
            "nextSequence", next,
            "latestSequence", sequence,
            "earliestAvailableSequence", earliest,
            "gap", gap,
            "coverage", "sampled",
            "samplingMode", "application-update"
        );
    }

    private static long number(Object value) {
        return value instanceof Number number ? number.longValue() : 0L;
    }

    private record Snapshot(int programCounter, boolean enabled) {
    }
}
