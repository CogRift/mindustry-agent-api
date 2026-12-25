package com.cogrift.mlogly;

import arc.ApplicationListener;
import arc.Core;
import arc.Events;
import arc.files.Fi;
import arc.util.CommandHandler;
import arc.util.Log;
import arc.input.KeyCode;
import com.cogrift.mlogly.agent.AgentHttpServer;
import com.cogrift.mlogly.agent.AgentApiV1;
import com.cogrift.mlogly.agent.AgentTraceBuffer;
import com.cogrift.mlogly.testing.HeadlessTestFixtures;
import com.cogrift.mlogly.ui.LogicEditorBridge;
import com.cogrift.mlogly.ui.AgentActivityPanel;
import mindustry.core.Version;
import mindustry.game.EventType.ClientLoadEvent;
import mindustry.mod.Mod;

import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.file.Path;

public final class MloglyAgentMod extends Mod {
    private AgentHttpServer agentServer;
    private AgentActivityPanel activityPanel;
    private AgentTraceBuffer traceBuffer;
    private GameIdentity identity;
    private String state = "not-started";
    private String failureCode = "";
    private int boundPort = -1;

    @Override
    public void init() {
        identity = new GameIdentity(
            Version.number,
            Version.build,
            Version.revision,
            Version.type,
            Version.modifier,
            Version.commitHash
        );

        if (!TargetBuild.matches(Version.number, Version.build, Version.revision)) {
            state = "unsupported-game-build";
            Log.err("[Mlogly] Agent disabled: expected @, running @",
                TargetBuild.expected(), identity.displayVersion());
            return;
        }

        Events.on(ClientLoadEvent.class, event -> LogicEditorBridge.install(
            () -> state,
            () -> agentServer == null ? "" : agentServer.agentApiUrl(),
            () -> agentServer == null ? java.util.List.of() : agentServer.commandDescriptors()
        ));

        try {
            int port = configuredPort();
            Fi tokenFile = getConfigFolder().child("agent.token");
            String token = AgentTokenStore.loadOrCreate(Path.of(tokenFile.absolutePath()));

            Fi traceHistory = getConfigFolder().child("trace-history.json");
            traceBuffer = new AgentTraceBuffer(Path.of(traceHistory.absolutePath()));
            Fi operationJournal = getConfigFolder().child("operation-journal.json");
            agentServer = new AgentHttpServer(port, token, identity, traceBuffer,
                Path.of(operationJournal.absolutePath()));
            agentServer.start();
            boundPort = agentServer.port();
            Events.on(ClientLoadEvent.class, event -> { if(agentServer != null) activityPanel = new AgentActivityPanel(agentServer); });
            state = "ready";
            startAiController();

            Core.app.addListener(new ApplicationListener() {
                @Override
                public void update() {
                    if (traceBuffer != null) traceBuffer.sample();
                    if (activityPanel != null) activityPanel.update();
                }

                // Desktop focus changes can swallow the physical Tab key-up event.
                // Mindustry's player-list binding is hold-based, so the scoreboard
                // then remains open and subsequent Tab presses cannot close it.
                @Override
                public void pause() {
                    releaseTabKey();
                }

                @Override
                public void resume() {
                    releaseTabKey();
                }

                private void releaseTabKey() {
                    if (Core.input != null) {
                        // Clear Arc's processed key binding state after a lost Tab key-up.
                        Core.input.keyRelease(KeyCode.tab);
                    }
                    // Mindustry's scoreboard is hold-based; close a stale instance on
                    // both focus loss and regain so it never opens by itself.
                    if (mindustry.Vars.ui != null && mindustry.Vars.ui.listfrag != null) {
                        try {
                            Field visible = mindustry.ui.fragments.PlayerListFragment.class.getDeclaredField("visible");
                            visible.setAccessible(true);
                            if (visible.getBoolean(mindustry.Vars.ui.listfrag)) {
                                mindustry.Vars.ui.listfrag.toggle();
                            }
                        } catch (ReflectiveOperationException failure) {
                            Log.warn("[Mlogly] Could not close player list after focus change: @", failure.getClass().getSimpleName());
                        }
                    }
                }

                @Override
                public void dispose() {
                    closeServer();
                }
            });

            Log.info("[Mlogly] Agent API ready: @ (bootstrap: @, WebSocket events: @, Bearer token file: @)",
                agentServer.agentApiUrl(), agentServer.baseUrl(), agentServer.webSocketUrl(), tokenFile.absolutePath());
        } catch (IOException | RuntimeException failure) {
            state = "failed";
            failureCode = failure.getClass().getSimpleName();
            Log.err("[Mlogly] Agent bootstrap failed closed: @", failure);
            closeServer();
        }
    }

    @Override
    public void registerClientCommands(CommandHandler handler) {
        handler.register(
            "mlogly-server",
            "<host[:port]>",
            "Switch to a server and save it as the automatic reconnect target.",
            args -> {
                try {
                    String target = AgentApiV1.configureServerReconnectTarget(args[0], true);
                    Log.info("[Mlogly] Server target set to @; connecting and enabling auto-reconnect.", target);
                } catch (RuntimeException failure) {
                    Log.err("[Mlogly] Invalid server target: @", failure.getMessage());
                }
            }
        );
        handler.register(
            "mlogly-autoreconnect",
            "<on|off>",
            "Enable or disable automatic server reconnect.",
            args -> {
                String value = args[0].trim().toLowerCase(java.util.Locale.ROOT);
                if (!value.equals("on") && !value.equals("off")) {
                    Log.info("[Mlogly] Usage: /mlogly-autoreconnect on|off");
                    return;
                }
                boolean enabled = value.equals("on");
                AgentApiV1.configureServerAutoReconnect(enabled);
                Log.info("[Mlogly] Automatic server reconnect @.", enabled ? "enabled" : "disabled");
            }
        );
    }

    @Override
    public void registerServerCommands(CommandHandler handler) {
        if ("1".equals(System.getenv("MLOGLY_TEST_FIXTURES"))) {
            handler.register(
                "mlogly-agent-test-fixture",
                "Create a deterministic processor and memory fixture for the headless conformance test.",
                args -> {
                    try {
                        HeadlessTestFixtures.Fixture fixture = HeadlessTestFixtures.createProcessorMemoryWorld();
                        Log.info("[MLOGLY_TEST_FIXTURE] microProcessorId=@ memoryCellId=@ logicProcessorId=@ memoryBankId=@ peerLogicProcessorId=@",
                            fixture.microProcessorId(), fixture.memoryCellId(),
                            fixture.logicProcessorId(), fixture.memoryBankId(), fixture.peerLogicProcessorId());
                    } catch (RuntimeException failure) {
                        Log.err("[MLOGLY_TEST_FIXTURE] creation failed: @", failure);
                    }
                }
            );
        }

        handler.register(
            "mlogly-agent-status",
            "Display Mlogly Agent provider status.",
            args -> Log.info(
                "[Mlogly] provider=@ version=@ state=@ game=@ bind=127.0.0.1 port=@ failure=@",
                AgentHttpServer.PROVIDER_ID,
                AgentHttpServer.PROVIDER_VERSION,
                state,
                identity == null ? "unknown" : identity.displayVersion(),
                boundPort,
                failureCode.isEmpty() ? "none" : failureCode
            )
        );
    }

    private void startAiController() {
        try {
            Path controller = Path.of(System.getProperty("user.home"), ".local", "bin", "mlogly-ai-controller");
            if (!java.nio.file.Files.isExecutable(controller)) {
                controller = Path.of(System.getProperty("user.home"), "Проекты", "Mlogly", "scripts", "mlogly-ai-controller");
            }
            if (!java.nio.file.Files.isExecutable(controller)) {
                Log.warn("[Mlogly] AI controller autostart unavailable; install scripts/mlogly-ai-controller into ~/.local/bin");
                return;
            }
            Path logFile = Path.of(System.getProperty("user.home"), ".local/share/Mindustry/mods/mlogly-agent/ai-autostart.log");
            java.nio.file.Files.createDirectories(logFile.getParent());
            Process process = new ProcessBuilder(controller.toString(), "start")
                .redirectErrorStream(true)
                .redirectOutput(ProcessBuilder.Redirect.appendTo(logFile.toFile()))
                .start();
            Log.info("[Mlogly] AI controller start requested (launcher pid=@)", process.pid());
        } catch (IOException failure) {
            Log.err("[Mlogly] AI controller autostart failed", failure);
        }
    }

    private static int configuredPort() {
        String configured = System.getenv("MLOGLY_AGENT_PORT");
        if (configured == null || configured.isBlank()) return 8769;

        try {
            int port = Integer.parseInt(configured);
            if (port < 1024 || port > 65535) {
                throw new IllegalArgumentException("MLOGLY_AGENT_PORT must be between 1024 and 65535");
            }
            return port;
        } catch (NumberFormatException invalid) {
            throw new IllegalArgumentException("MLOGLY_AGENT_PORT must be an integer", invalid);
        }
    }

    private void closeServer() {
        if (agentServer != null) {
            agentServer.close();
            agentServer = null;
        }
        if (traceBuffer != null) {
            traceBuffer.close();
            traceBuffer = null;
        }
    }
}
