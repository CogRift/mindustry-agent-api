package com.cogrift.mlogly.ui;

import arc.Core;
import arc.scene.event.ClickListener;
import arc.scene.event.DragListener;
import arc.scene.event.InputEvent;
import arc.scene.ui.Label;
import arc.scene.ui.ScrollPane;
import arc.scene.ui.TextButton;
import arc.scene.ui.layout.Table;
import arc.util.Time;
import mindustry.ui.Styles;
import com.cogrift.mlogly.agent.AgentHttpServer;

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
    private enum View { TASKS, WORLD, API }
    private View view = View.TASKS;
    private boolean collapsed;
    private long lastRefreshAt;

    public AgentActivityPanel(AgentHttpServer server) {
        this.server = server;
        root.background(Styles.black6);
        root.setSize(520, 390);

        Label title = new Label("Mlogly AI · ACTIVITY", Styles.outlineLabel);
        header.add(title).left().expandX();
        header.add(button("—", () -> {
            collapsed = !collapsed;
            tabs.visible = !collapsed;
            scroll.visible = !collapsed;
            root.setHeight(collapsed ? 38 : 390);
        })).width(34).right();
        header.add(button("×", () -> setVisible(false))).width(34).right();
        header.left().top();
        header.addListener(new DragListener() {
            @Override public void drag(InputEvent event, float x, float y, int pointer) {
                root.moveBy(getDeltaX(), getDeltaY());
                clampPosition();
            }
        });
        root.add(header).growX().height(34).row();
        tabs.add(tab("TASKS", View.TASKS)).width(150).height(30);
        tabs.add(tab("WORLD CHANGES", View.WORLD)).width(170).height(30);
        tabs.add(tab("API LOG", View.API)).width(130).height(30);
        root.add(tabs).growX().pad(5).row();
        root.add(scroll).grow().pad(5);
        scroll.setScrollingDisabled(true, false);
        scroll.setOverscroll(false, false);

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
        TextButton result = button(text, () -> { view = target; refreshEntries(); });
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
        root.visible = visible;
        launcher.visible = !visible;
        if (visible) refreshEntries();
    }

    public void update() {
        boolean visible = server.activityPanelVisible();
        root.visible = visible;
        launcher.visible = !visible;
        if (!visible) return;
        long now = Time.millis();
        if (now - lastRefreshAt < 1000) return;
        lastRefreshAt = now;
        refreshEntries();
        clampPosition();
    }

    private void refreshEntries() {
        entries.clearChildren();
        switch (view) {
            case TASKS -> renderTasks();
            case WORLD -> renderWorldChanges();
            case API -> renderApiLog();
        }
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
                task + (detail.isBlank() ? "" : "\\n\\nLatest report: " + detail));
        }
    }

    private void renderWorldChanges() {
        List<Map<String, Object>> changes = server.blockChangeLog();
        section("CONFIRMED AI BLOCK CHANGES");
        int shown = 0;
        for (int i = changes.size() - 1; i >= 0 && shown < 20; i--) {
            Map<String, Object> change = changes.get(i);
            if (!Boolean.TRUE.equals(change.get("isAiPlayer"))) continue;
            boolean removed = "destroyed".equals(change.get("change"));
            String block = String.valueOf(removed ? change.get("type") : change.get("newType"));
            String actor = String.valueOf(change.getOrDefault("actorName", "AI"));
            card((removed ? "REMOVED  " : "PLACED  ") + block,
                "Position: (" + change.get("x") + ", " + change.get("y") + ")\\nActor: " + actor
                    + "   Team: " + change.getOrDefault("teamId", "?"));
            shown++;
        }
        if (shown == 0) card("No verified block edits yet",
            "Only confirmed world changes appear here; queued or attempted builds are not counted.");
    }

    private void renderApiLog() {
        List<Map<String, Object>> log = server.activityLog();
        section("RECENT API OPERATIONS");
        int shown = 0;
        for (int i = log.size() - 1; i >= 0 && shown < 20; i--) {
            Map<String, Object> entry = log.get(i);
            String op = String.valueOf(entry.get("op"));
            if (op.equals("event.feed.poll") || op.equals("core.getCapabilities")
                || op.equals("snapshot.create") || op.equals("player.list")) continue;
            String state = String.valueOf(entry.getOrDefault("status", "unknown")).toUpperCase();
            String duration = String.valueOf(entry.getOrDefault("durationMs", "?"));
            card(state + "   " + op + "   ·   " + duration + " ms",
                String.valueOf(entry.getOrDefault("detail", " ")));
            shown++;
        }
        if (shown == 0) card("No gameplay operations", "Routine polling and capability checks are hidden.");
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
