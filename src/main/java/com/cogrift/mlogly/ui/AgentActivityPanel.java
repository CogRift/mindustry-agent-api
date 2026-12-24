package com.cogrift.mlogly.ui;

import arc.Core;
import arc.graphics.Color;
import arc.scene.event.ClickListener;
import arc.scene.event.DragListener;
import arc.scene.event.InputEvent;
import arc.scene.event.InputListener;
import arc.scene.Element;
import arc.scene.ui.Label;
import arc.scene.ui.ScrollPane;
import arc.scene.ui.TextButton;
import arc.scene.ui.layout.Table;
import arc.util.Time;
import mindustry.ui.Styles;
import com.cogrift.mlogly.agent.AgentHttpServer;

import java.util.ArrayList;
import java.util.EnumMap;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

public final class AgentActivityPanel {
    private final AgentHttpServer server;
    private final Table root = new Table();
    private final Table header = new Table();
    private final Table tabs = new Table();
    private final Table entries = new Table();
    private final ScrollPane scroll = new ScrollPane(entries, Styles.smallPane);
    private final TextButton launcher = new TextButton("AI", Styles.defaultt);
    private enum View { TASKS, WORLD, AI_TRACE, PROBLEMS }
    private View view = View.TASKS;
    private final Map<View, Float> savedScroll = new EnumMap<>(View.class);
    // API log is append-only. Preserve the distance from its tail while the
    // entries table is rebuilt, rather than reusing an absolute pixel offset.
    private float savedApiDistanceFromBottom;
    private boolean collapsed;
    private long lastRefreshAt;

    public AgentActivityPanel(AgentHttpServer server) {
        this.server = server;
        root.background(Styles.black6);
        root.setSize(590, 440);

        Label title = new Label("Mlogly AI · ACTIVITY", Styles.outlineLabel);
        header.add(title).left().expandX();
        header.add(button("—", () -> {
            collapsed = !collapsed;
            tabs.visible = !collapsed;
            scroll.visible = !collapsed;
            root.setHeight(collapsed ? 38 : 440);
        })).width(34).right();
        header.add(button("×", () -> setVisible(false))).width(34).right();
        header.left().top();
        // The free header area is a wide drag handle; reserve the rightmost
        // 72px for collapse/close buttons so dragging never steals their clicks.
        header.addListener(new DragListener() {
            @Override public boolean touchDown(InputEvent event, float x, float y, int pointer, int button) {
                if (pointer != 0 || button != 0 || x >= header.getWidth() - 72f) return false;
                return super.touchDown(event, x, y, pointer, button);
            }

            @Override public void drag(InputEvent event, float x, float y, int pointer) {
                if (!isDragging()) return;
                root.moveBy(getDeltaX(), getDeltaY());
                clampPosition();
            }
        });
        root.add(header).growX().height(34).row();
        tabs.add(tab("TASKS", View.TASKS)).width(160).height(30);
        tabs.add(tab("WORLD CHANGES", View.WORLD)).width(180).height(30);
        tabs.add(tab("AI TRACE", View.AI_TRACE)).width(125).height(30);
        tabs.add(tab("PROBLEMS", View.PROBLEMS)).width(125).height(30);
        root.add(tabs).growX().pad(5).row();
        root.add(scroll).grow().pad(5);
        scroll.setScrollingDisabled(true, false);
        scroll.setOverscroll(false, false);
        scroll.setFadeScrollBars(false);
        // Arc's ScrollPane keeps Scene.scrollFocus after pointer exit. Release it so
        // the game camera resumes receiving the wheel outside this exact panel.
        scroll.addListener(new InputListener() {
            @Override public void enter(InputEvent event, float x, float y, int pointer, Element fromActor) {
                if (root.visible) Core.scene.setScrollFocus(scroll);
            }

            @Override public void exit(InputEvent event, float x, float y, int pointer, Element toActor) {
                if (Core.scene.getScrollFocus() == scroll) Core.scene.setScrollFocus(null);
            }
        });

        launcher.clicked(() -> setVisible(true));
        launcher.setSize(54, 30);
        Core.scene.root.addChild(launcher);
        Core.scene.root.addChild(root);
        setVisible(server.activityPanelVisible());
        positionInitially();
    }

    private TextButton button(String text, Runnable action) {
        TextButton result = new TextButton(text, Styles.defaultt);
        result.addListener(new ClickListener() {
            @Override public void clicked(InputEvent event, float x, float y) { action.run(); }
        });
        return result;
    }

    private TextButton tab(String text, View target) {
        TextButton result = button(text, () -> {
            savedScroll.put(view, scroll.getScrollY());
            view = target;
            refreshEntries(true);
        });
        return result;
    }

    private void positionInitially() {
        root.setPosition(16, 105);
        launcher.setPosition(Math.max(8, Core.graphics.getWidth() - 72), 72);
        clampPosition();
    }

    private void clampPosition() {
        float maxX = Math.max(0, Core.graphics.getWidth() - root.getWidth());
        float maxY = Math.max(0, Core.graphics.getHeight() - root.getHeight());
        root.setPosition(Math.max(0, Math.min(root.x, maxX)),
            Math.max(0, Math.min(root.y, maxY)));
    }

    private void setVisible(boolean visible) {
        server.setActivityPanelVisible(visible);
        if (!visible && Core.scene.getScrollFocus() == scroll) Core.scene.setScrollFocus(null);
        root.visible = visible;
        launcher.visible = !visible;
        if (visible) refreshEntries();
    }

    public void update() {
        boolean visible = server.activityPanelVisible();
        root.visible = visible;
        launcher.visible = !visible;
        // Other HUD layers can be re-added after ClientLoad. Keep the launcher
        // above them and anchored to the current viewport on every frame.
        launcher.setPosition(Math.max(8f, Core.graphics.getWidth() - 72f), 72f);
        launcher.toFront();
        if (!visible) {
            if (Core.scene.getScrollFocus() == scroll) Core.scene.setScrollFocus(null);
            return;
        }
        long now = Time.millis();
        if (now - lastRefreshAt < 1250) return;
        lastRefreshAt = now;
        refreshEntries();
        clampPosition();
    }

    private void refreshEntries() { refreshEntries(false); }

    private void refreshEntries(boolean switchedTab) {
        float previousScroll = scroll.getScrollY();
        float previousMax = scroll.getMaxY();
        float apiDistanceFromBottom = Math.max(0f, previousMax - previousScroll);
        boolean followApiTail = view == View.AI_TRACE
            && (switchedTab || apiDistanceFromBottom <= 24f);
        if (!switchedTab) {
            savedScroll.put(view, previousScroll);
            if (view == View.AI_TRACE) savedApiDistanceFromBottom = apiDistanceFromBottom;
        }
        entries.clearChildren();
        switch (view) {
            case TASKS -> renderTasks();
            case WORLD -> renderWorldChanges();
            case AI_TRACE -> renderAiTrace();
            case PROBLEMS -> renderProblems();
        }
        scroll.layout();
        // Force the ScrollPane to measure its rebuilt widget before restoring.
        scroll.invalidateHierarchy();
        scroll.validate();
        float newMax = scroll.getMaxY();
        float restore = view == View.AI_TRACE
            ? (followApiTail ? newMax : Math.max(0f, newMax - (switchedTab ? savedApiDistanceFromBottom : apiDistanceFromBottom)))
            : (switchedTab ? savedScroll.getOrDefault(view, 0f) : previousScroll);
        scroll.setScrollY(Math.max(0f, Math.min(restore, newMax)));
        savedScroll.put(view, scroll.getScrollY());
        if (view == View.AI_TRACE) savedApiDistanceFromBottom = Math.max(0f, newMax - scroll.getScrollY());
    }

    @SuppressWarnings("unchecked")
    private void renderTasks() {
        Map<String, Object> status = server.workerStatus();
        List<Map<String, Object>> workers = (List<Map<String, Object>>) status.getOrDefault("workers", List.of());
        List<Map<String, Object>> reports = (List<Map<String, Object>>) status.getOrDefault("reports", List.of());
        Map<String, Map<String, Object>> latest = new HashMap<>();
        for (Map<String, Object> report : reports) latest.put(String.valueOf(report.get("workerId")), report);
        section("CURRENT TASKS");
        if (workers.isEmpty()) card("No registered workers", "The controller has not published any tasks.");
        for (Map<String, Object> worker : workers) {
            String id = String.valueOf(worker.getOrDefault("id", "worker"));
            Map<String, Object> report = latest.get(id);
            String state = report == null ? "IDLE" : String.valueOf(report.getOrDefault("status", "idle")).toUpperCase();
            String priority = String.valueOf(worker.getOrDefault("priority", "?"));
            String task = String.valueOf(worker.getOrDefault("task", "No task description"));
            String detail = report == null ? "" : String.valueOf(report.getOrDefault("detail", ""));
            card("P" + priority + "   " + id + "   [" + state + "]",
                task + (detail.isBlank() ? "" : "\n\nLatest report: " + detail));
        }
    }

    private void renderWorldChanges() {
        List<Map<String, Object>> changes = server.blockChangeLog();
        section("CONFIRMED AI BLOCK CHANGES");
        int shown = 0;
        for (int i = changes.size() - 1; i >= 0 && shown < 40; i--) {
            Map<String, Object> change = changes.get(i);
            if (!Boolean.TRUE.equals(change.get("isAiPlayer"))) continue;
            boolean removed = "destroyed".equals(change.get("change"));
            String block = String.valueOf(removed ? change.get("type") : change.get("newType"));
            String actor = String.valueOf(change.getOrDefault("actorName", "AI"));
            card((removed ? "REMOVED  " : "PLACED  ") + block,
                "Position: (" + change.get("x") + ", " + change.get("y") + ")\nActor: " + actor
                    + "   Team: " + change.getOrDefault("teamId", "?"));
            shown++;
        }
        if (shown == 0) card("No verified block edits yet",
            "Only confirmed world changes appear here; queued or attempted builds are not counted.");
    }

    private void renderAiTrace() {
        List<Map<String, Object>> trace = server.agentTraceLog();
        section("MODEL THINKING, OUTPUT AND TOOL FEEDBACK · newest at bottom");
        List<Map<String, Object>> display = new ArrayList<>();
        Map<String, Integer> activeInference = new HashMap<>();
        Map<String, Integer> liveCards = new HashMap<>();
        int inferenceSequence = 0;
        for (Map<String, Object> source : trace) {
            String direction = String.valueOf(source.getOrDefault("direction", ""));
            String channel = String.valueOf(source.getOrDefault("channel", ""));
            if (direction.equals("inference_start")) {
                activeInference.put(channel, ++inferenceSequence);
                liveCards.remove(channel + ":chat_output_delta");
                Map<String, Object> start = new HashMap<>(source);
                start.put("text", "Model inference started · " + source.getOrDefault("text", ""));
                display.add(start);
                continue;
            }
            if (direction.equals("thinking_delta") || direction.equals("output_delta") || direction.equals("chat_output_delta")) {
                int generation = activeInference.getOrDefault(channel, 0);
                String key = direction.equals("chat_output_delta")
                    ? channel + ":chat_output_delta" : channel + ":" + generation + ":" + direction;
                Integer index = liveCards.get(key);
                if (index == null) {
                    Map<String, Object> live = new HashMap<>(source);
                    live.put("text", String.valueOf(source.getOrDefault("text", "")));
                    liveCards.put(key, display.size());
                    display.add(live);
                } else {
                    Map<String, Object> live = display.get(index);
                    live.put("text", String.valueOf(live.getOrDefault("text", "")) + source.getOrDefault("text", ""));
                    live.put("time", source.getOrDefault("time", live.get("time")));
                }
                continue;
            }
            if (direction.equals("thinking_complete")) continue;
            if (direction.equals("model_output")) {
                // The controller records streamed output_delta chunks and then the
                // completed model_output for the same inference. Keep one card: the
                // live card, finalized with the authoritative complete response.
                int generation = activeInference.getOrDefault(channel, 0);
                Integer liveIndex = liveCards.get(channel + ":" + generation + ":output_delta");
                if (liveIndex != null) {
                    Map<String, Object> live = display.get(liveIndex);
                    live.put("text", String.valueOf(source.getOrDefault("text", "")));
                    live.put("time", source.getOrDefault("time", live.get("time")));
                    continue;
                }
            }
            display.add(new HashMap<>(source));
        }
        int first = Math.max(0, display.size() - 30);
        for (int i = first; i < display.size(); i++) {
            Map<String, Object> entry = display.get(i);
            String direction = String.valueOf(entry.getOrDefault("direction", ""));
            String channel = String.valueOf(entry.getOrDefault("channel", ""));
            String body = String.valueOf(entry.getOrDefault("text", ""));
            String heading;
            Color color;
            if (direction.equals("api_result")) { heading = "API RESULT · " + channel; color = Color.valueOf("#79d98b"); }
            else if (direction.equals("thinking_delta")) { heading = "THINKING · LIVE · " + channel; color = Color.valueOf("#78baff"); }
            else if (direction.equals("output_delta")) { heading = "MODEL OUTPUT · LIVE · " + channel; color = Color.valueOf("#55c8ff"); }
            else if (direction.equals("chat_output_delta")) { heading = "CHAT OUTPUT · LIVE · " + channel; color = Color.valueOf("#DCE8F2"); }
            else if (direction.equals("inference_start")) { heading = "INFERENCE START · " + channel; color = Color.valueOf("#e5c07b"); }
            else if (direction.equals("model_output")) { heading = "MODEL OUTPUT · " + channel; color = Color.valueOf("#55c8ff"); }
            else { heading = direction.toUpperCase() + " · " + channel; color = Color.lightGray; }
            if (body.length() > 12000) body = body.substring(0, 11997) + "...";
            Table item = new Table(); item.background(Styles.black6);
            Label headingLabel = new Label(heading, Styles.outlineLabel); headingLabel.setColor(color);
            item.add(headingLabel).left().growX().pad(6).row();
            Label bodyLabel = new Label(body, Styles.defaultLabel); bodyLabel.setWrap(true); bodyLabel.setColor(color);
            item.add(bodyLabel).left().growX().padLeft(8).padRight(8).padBottom(8).row();
            entries.add(item).growX().pad(4).row();
        }
        if (display.isEmpty()) card("No AI trace yet", "Only model thinking/output and responses returned by its tool calls appear here. Background polling is excluded.");
    }

    private void renderProblems() {
        List<Map<String, Object>> log = server.activityLog();
        List<Map<String, Object>> changes = server.blockChangeLog();
        section("API FAILURES");
        int failures=0;
        for(int i=log.size()-1;i>=0 && failures<30;i--){
            Map<String,Object> entry=log.get(i);
            String state=String.valueOf(entry.getOrDefault("status",""));
            if(!state.equalsIgnoreCase("error") && !state.equalsIgnoreCase("failed")) continue;
            String detail=String.valueOf(entry.getOrDefault("responseSummary",entry.getOrDefault("payloadSummary","")));
            card("ERROR  "+entry.getOrDefault("op","unknown"),detail);
            failures++;
        }
        if(failures==0) card("No API failures","No failed API operations in the retained log.");
        section("TEAM BLOCKS DESTROYED");
        int destroyed=0;
        for(int i=changes.size()-1;i>=0 && destroyed<30;i--){
            Map<String,Object> change=changes.get(i);
            if(!"destroyed".equals(change.get("change")) || !Boolean.TRUE.equals(change.get("isOurBlock"))) continue;
            card("DESTROYED  "+change.getOrDefault("type","block"),
                "Position: ("+change.get("x")+", "+change.get("y")+")  Team: "+change.getOrDefault("teamId","?"));
            destroyed++;
        }
        if(destroyed==0) card("No recent team block losses","Destroyed team-owned blocks appear here when the mod observes them.");
    }

    private void card(String title, String body) {
        Table item = new Table();
        item.background(Styles.black6);
        item.add(title, Styles.outlineLabel).left().growX().pad(6).row();
        Label description = new Label(body, Styles.defaultLabel);
        description.setWrap(true);
        item.add(description).left().growX().padLeft(8).padRight(8).padBottom(8).row();
        entries.add(item).growX().pad(4).row();
    }

    private void section(String text) {
        entries.add(text, Styles.outlineLabel).left().padTop(7).padBottom(3).row();
    }

}
