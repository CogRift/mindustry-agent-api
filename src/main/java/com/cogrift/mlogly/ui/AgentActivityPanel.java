package com.cogrift.mlogly.ui;

import arc.Core;
import arc.scene.event.ClickListener;
import arc.scene.event.DragListener;
import arc.scene.event.InputEvent;
import arc.scene.ui.Label;
import arc.scene.ui.ScrollPane;
import arc.scene.ui.TextButton;
import arc.scene.ui.layout.Table;
import mindustry.ui.Styles;
import com.cogrift.mlogly.agent.AgentHttpServer;

import java.util.List;
import java.util.Map;

public final class AgentActivityPanel {
    private final AgentHttpServer server;
    private final Table root = new Table();
    private final Table entries = new Table();
    private final ScrollPane scroll = new ScrollPane(entries, Styles.smallPane);
    private boolean collapsed;
    private long renderedLastEntry;

    public AgentActivityPanel(AgentHttpServer server) {
        this.server = server;
        root.background(Styles.black6);
        Table header = new Table();
        header.add("Agent API Activity", Styles.outlineLabel).left().expandX();
        TextButton collapse = new TextButton("Collapse", Styles.defaultt);
        collapse.addListener(new ClickListener(){@Override public void clicked(InputEvent event,float x,float y){collapsed=!collapsed;refreshVisibility();}});
        header.add(collapse).right();
        root.add(header).growX().row();
        root.add(scroll).size(440,250).row();
        TextButton clear = new TextButton("Clear", Styles.defaultt);
        clear.addListener(new ClickListener(){@Override public void clicked(InputEvent event,float x,float y){server.clearActivityLog();renderedLastEntry=0;refreshEntries();}});
        root.add(clear).right().pad(4);
        root.setSize(470,310);
        root.setPosition(Math.max(8,Core.graphics.getWidth()-root.getWidth()-16),48);
        root.addListener(new DragListener(){@Override public void drag(InputEvent event,float x,float y,int pointer){root.moveBy(getDeltaX(),getDeltaY());}});
        Core.scene.root.addChild(root);
        root.visible=false;
    }

    public void update(){boolean visible=server.activityPanelVisible();root.visible=visible;if(!visible)return;List<Map<String,Object>>log=server.activityLog();long newest=log.isEmpty()?0:((Number)log.get(log.size()-1).get("time")).longValue();if(newest!=renderedLastEntry){refreshEntries();renderedLastEntry=newest;}}
    private void refreshVisibility(){scroll.visible=!collapsed;}
    private void refreshEntries(){entries.clearChildren();List<Map<String,Object>>log=server.activityLog();int start=Math.max(0,log.size()-20);for(int i=start;i<log.size();i++){Map<String,Object>entry=log.get(i);String line=entry.get("time")+"  "+entry.get("status")+"  "+entry.get("op")+"  #"+entry.get("requestId")+"  "+entry.get("durationMs")+"ms  "+entry.get("payloadSummary")+" → "+entry.get("responseSummary");entries.add(new Label(line,Styles.outlineLabel)).left().growX().row();}}
}
