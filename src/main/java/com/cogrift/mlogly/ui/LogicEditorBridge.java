package com.cogrift.mlogly.ui;

import arc.Core;
import arc.scene.ui.Label;
import arc.scene.ui.layout.Table;
import mindustry.Vars;
import mindustry.logic.LAssembler;
import mindustry.logic.LExecutor;
import mindustry.logic.LStatement;
import mindustry.logic.LStatements;
import mindustry.logic.LogicDialog;
import mindustry.ui.dialogs.BaseDialog;

import com.cogrift.mlogly.agent.CommandSchemaRegistry;

import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.function.Supplier;

/**
 * Adds a non-invasive command-registry and validation surface to Mindustry's built-in LogicDialog.
 * It never executes edited code and never mutates the editor buffer.
 */
public final class LogicEditorBridge {
    private static final String BUTTON_NAME = "mlogly-agent-bridge";
    private static final int MAX_EDITOR_CODE_CHARS = 100_000;
    private static final int MAX_DETAILS_CHARS = 2_000;
    private static volatile boolean installed;

    private LogicEditorBridge() {}

    public static void install(Supplier<String> providerStatus, Supplier<String> apiEndpoint,
                               Supplier<List<Map<String, Object>>> commandDescriptors) {
        if (Vars.headless || Vars.ui == null || Vars.ui.logic == null || installed) return;
        Objects.requireNonNull(providerStatus, "providerStatus");
        Objects.requireNonNull(apiEndpoint, "apiEndpoint");
        Objects.requireNonNull(commandDescriptors, "commandDescriptors");

        LogicDialog editor = Vars.ui.logic;
        editor.shown(() -> {
            if (editor.buttons.find(BUTTON_NAME) != null) return;
            editor.buttons.button("Mlogly", () -> showBridge(
                    editor, providerStatus, apiEndpoint, commandDescriptors))
                .size(160f, 64f)
                .name(BUTTON_NAME);
        });
        installed = true;
    }

    private static void showBridge(LogicDialog editor, Supplier<String> providerStatus,
                                   Supplier<String> apiEndpoint,
                                   Supplier<List<Map<String, Object>>> commandDescriptors) {
        BaseDialog dialog = new BaseDialog("Mlogly Agent");
        dialog.cont.defaults().left().growX();

        String endpoint = safeValue(apiEndpoint);
        dialog.cont.add("Provider: " + safeValue(providerStatus)).left().pad(6f).row();
        dialog.cont.add("Agent API: " + (endpoint.isBlank() ? "unavailable" : endpoint))
            .left().pad(6f).row();
        dialog.cont.add("The bridge validates and exports the editor buffer; it does not run or rewrite it.")
            .wrap().left().pad(6f).row();

        Label validation = dialog.cont.add("Validation: not run").left().pad(6f).wrap().get();
        dialog.cont.button("Validate current program", () -> {
            Validation result = validate(editor.canvas.save(), editorPrivilege(editor));
            validation.setText(result.summary());
        }).width(340f).pad(6f).row();

        dialog.cont.button("Browse live command registry", () ->
            showCommandRegistry(commandDescriptors)).width(340f).pad(6f).row();

        dialog.cont.button("Copy current program", () -> {
            Core.app.setClipboardText(editor.canvas.save());
            validation.setText("Current program copied to clipboard.");
        }).width(340f).pad(6f).row();

        if (!endpoint.isBlank()) {
            dialog.cont.button("Copy Agent API endpoint", () -> {
                Core.app.setClipboardText(endpoint);
                validation.setText("Agent API endpoint copied to clipboard.");
            }).width(340f).pad(6f).row();
        }

        dialog.addCloseButton();
        dialog.show();
    }

    private static void showCommandRegistry(Supplier<List<Map<String, Object>>> source) {
        BaseDialog dialog = new BaseDialog("Mlogly Command Registry");
        List<Map<String, Object>> commands = safeCommands(source);
        Table commandRows = new Table();
        Table details = new Table();
        String[] selectedCommand = {""};

        dialog.cont.defaults().left().growX();
        dialog.cont.add("Commands are discovered from the active Mindustry and mod parser registries.")
            .wrap().left().pad(6f).row();
        dialog.cont.add("Search by command ID, display name, category or syntax.")
            .left().pad(6f).row();
        dialog.cont.field("", query -> renderCommandRows(
            commandRows, details, commands, query, selectedCommand))
            .growX().pad(6f).row();
        dialog.cont.pane(commandRows).growX().height(280f).pad(4f).row();
        dialog.cont.add("Selected command").left().pad(6f).row();
        dialog.cont.pane(details).growX().height(250f).pad(4f).row();

        renderCommandRows(commandRows, details, commands, "", selectedCommand);
        if (commands.isEmpty()) {
            details.add("The live command registry is unavailable.").wrap().left().pad(6f);
        }

        dialog.addCloseButton();
        dialog.show();
    }

    private static void renderCommandRows(Table rows, Table details,
                                          List<Map<String, Object>> commands,
                                          String query, String[] selectedCommand) {
        rows.clearChildren();
        String needle = query == null ? "" : query.strip().toLowerCase(java.util.Locale.ROOT);
        List<Map<String, Object>> filtered = new ArrayList<>();
        for (Map<String, Object> command : commands) {
            String id = string(command.get("commandId"));
            String display = string(command.get("displayName"));
            String category = string(command.get("category"));
            String syntax = string(command.get("syntax"));
            String searchable = (id + " " + display + " " + category + " " + syntax)
                .toLowerCase(java.util.Locale.ROOT);
            if (!needle.isEmpty() && !searchable.contains(needle)) continue;

            filtered.add(command);
            String caption = id + (display.isBlank() ? "" : " — " + display);
            rows.button(caption, () -> {
                selectedCommand[0] = id;
                renderCommandDetails(details, command);
            }).growX().pad(2f).row();
        }
        if (filtered.isEmpty()) rows.add("No matching commands.").left().pad(6f).row();

        boolean selectionVisible = filtered.stream().anyMatch(
            command -> selectedCommand[0].equals(string(command.get("commandId"))));
        if (!selectionVisible) {
            selectedCommand[0] = filtered.isEmpty() ? "" : string(filtered.get(0).get("commandId"));
        }
        if (selectedCommand[0].isBlank()) {
            details.clearChildren();
        } else {
            for (Map<String, Object> command : filtered) {
                if (selectedCommand[0].equals(string(command.get("commandId")))) {
                    renderCommandDetails(details, command);
                    break;
                }
            }
        }
    }

    private static void renderCommandDetails(Table details, Map<String, Object> command) {
        details.clearChildren();
        String commandId = string(command.get("commandId"));
        addDetail(details, string(command.get("displayName")).isBlank()
            ? commandId : string(command.get("displayName")));
        addDetail(details, "ID: " + commandId);
        addDetail(details, "Category: " + valueOrUnknown(command.get("category")));
        addDetail(details, "Source: " + valueOrUnknown(command.get("source")));
        addDetail(details, "Syntax/default: " + valueOrUnknown(
            command.getOrDefault("syntax", command.get("syntaxKey"))));
        addDetail(details, "Schema available: " + command.getOrDefault("schemaAvailable", false)
            + "; complete: " + command.getOrDefault("schemaComplete", false));

        Object note = command.get("schemaNote");
        if (note != null) addDetail(details, "Schema note: " + note);

        Object argumentsValue = command.get("arguments");
        if (argumentsValue instanceof List<?> arguments && !arguments.isEmpty()) {
            addDetail(details, "Arguments (" + arguments.size() + "):");
            for (Object raw : arguments) {
                if (!(raw instanceof Map<?, ?> argument)) continue;
                StringBuilder line = new StringBuilder("• ")
                    .append(string(argument.get("name")))
                    .append(" : ").append(valueOrUnknown(argument.get("type")));
                Object required = argument.get("required");
                if (Boolean.TRUE.equals(required)) line.append(" — required");
                else if (Boolean.FALSE.equals(required)) line.append(" — optional");
                Object defaultValue = argument.get("defaultValue");
                if (defaultValue != null) line.append("; default=").append(defaultValue);
                Object enumValues = argument.get("enumValues");
                if (enumValues instanceof List<?> values && !values.isEmpty()) {
                    line.append("; allowed=").append(values);
                }
                if (argument.get("minValue") != null || argument.get("maxValue") != null) {
                    line.append("; range=[")
                        .append(argument.get("minValue") == null ? "−∞" : argument.get("minValue"))
                        .append(", ")
                        .append(argument.get("maxValue") == null ? "+∞" : argument.get("maxValue"))
                        .append("]");
                }
                if (argument.get("description") != null
                    && !string(argument.get("description")).isBlank()) {
                    line.append("; ").append(argument.get("description"));
                }
                addDetail(details, line.toString());
            }
        } else {
            addDetail(details, "Argument schema is not supplied by this parser owner.");
        }

        Object effectClasses = command.get("effectClasses");
        addDetail(details, "Effect metadata: "
            + (Boolean.TRUE.equals(command.get("effectMetadataAvailable"))
                ? effectClasses : "unclassified / unavailable"));
        if (command.get("safePointAfter") != null) {
            addDetail(details, "Safe point: " + command.get("safePointAfter")
                + "; replay: " + valueOrUnknown(command.get("replayPolicy")));
        }

        details.button("Copy command ID", () -> Core.app.setClipboardText(commandId))
            .width(220f).pad(4f).row();
        Object syntax = command.get("syntax");
        if (syntax instanceof String text && !text.isBlank()) {
            details.button("Copy native default syntax", () -> Core.app.setClipboardText(text))
                .width(220f).pad(4f).row();
        } else if (command.get("syntaxKey") instanceof String key && !key.isBlank()) {
            details.button("Copy syntax key", () -> Core.app.setClipboardText(key))
                .width(220f).pad(4f).row();
        }
    }

    private static void addDetail(Table details, String value) {
        String safe = value == null ? "" : value;
        if (safe.length() > MAX_DETAILS_CHARS) safe = safe.substring(0, MAX_DETAILS_CHARS) + "…";
        details.add(safe).wrap().left().growX().pad(3f).row();
    }

    private static List<Map<String, Object>> safeCommands(
        Supplier<List<Map<String, Object>>> source) {
        try {
            List<Map<String, Object>> result = source.get();
            return result == null ? List.of() : List.copyOf(result);
        } catch (RuntimeException unavailable) {
            return List.of();
        }
    }

    private static boolean editorPrivilege(LogicDialog editor) {
        try {
            Field field = LogicDialog.class.getDeclaredField("privileged");
            field.setAccessible(true);
            return field.getBoolean(editor);
        } catch (ReflectiveOperationException | RuntimeException unavailable) {
            // Conservative fallback: non-privileged validation is safer than silently granting syntax access.
            return false;
        }
    }

    private static String safeValue(Supplier<String> supplier) {
        try {
            String value = supplier.get();
            return value == null ? "" : value;
        } catch (RuntimeException unavailable) {
            return "unavailable";
        }
    }

    public static Validation validate(String code, boolean privileged) {
        if (code == null) code = "";
        if (code.length() > MAX_EDITOR_CODE_CHARS) {
            return new Validation(false, 0, 0, 0, 0, 0, List.of(),
                "Source exceeds " + MAX_EDITOR_CODE_CHARS + " characters.");
        }

        int sourceLines = code.isEmpty() ? 0 : code.split("\\r\\n|\\r|\\n", -1).length;
        if (sourceLines > LExecutor.maxInstructions + 1) {
            return new Validation(false, 0, 0, 0, 0, 0, List.of(),
                "Source exceeds Mindustry's instruction limit of " + LExecutor.maxInstructions + ".");
        }

        try {
            arc.struct.Seq<LStatement> statements = LAssembler.read(code, privileged);
            int invalid = 0;
            List<String> typedDiagnostics = new ArrayList<>();
            int typedCommands = 0;
            int incompleteTypedCommands = 0;

            for (LStatement statement : statements) {
                if (statement instanceof LStatements.InvalidStatement) {
                    invalid++;
                    continue;
                }

                StringBuilder statementSource = new StringBuilder();
                statement.write(statementSource);
                String source = statementSource.toString();
                String commandId = firstToken(source);
                if (CommandSchemaRegistry.find(commandId) == null) continue;

                typedCommands++;
                CommandSchemaRegistry.ArgumentValidation typed =
                    CommandSchemaRegistry.validateArguments(commandId, statement);
                for (Map<String, Object> diagnostic : typed.diagnostics()) {
                    typedDiagnostics.add(commandId + ": " + diagnostic.getOrDefault("message",
                        diagnostic.getOrDefault("code", "typed argument validation failed")));
                }
                if (!typed.complete()) incompleteTypedCommands++;

                CommandSchemaRegistry.Validation semantic = CommandSchemaRegistry.validate(
                    commandId, source, new CommandSchemaRegistry.ValidationContext(null, null, privileged));
                for (Map<String, Object> diagnostic : semantic.diagnostics()) {
                    typedDiagnostics.add(commandId + ": " + diagnostic.getOrDefault("message",
                        diagnostic.getOrDefault("code", "semantic validation failed")));
                }
            }

            if (invalid > 0) {
                return new Validation(false, statements.size, 0, invalid, typedCommands,
                    incompleteTypedCommands, List.copyOf(typedDiagnostics),
                    invalid + " statement(s) were rejected by Mindustry's parser.");
            }

            LAssembler assembler = LAssembler.assemble(code, privileged);
            int instructions = assembler.instructions == null ? 0 : assembler.instructions.length;
            boolean valid = typedDiagnostics.isEmpty();
            String summary = (valid ? "Valid" : "Invalid") + " MLOG program: "
                + statements.size + " statement(s), " + instructions + " instruction(s).";
            if (typedCommands > 0) {
                summary += " Typed mod commands: " + typedCommands + ".";
                if (incompleteTypedCommands > 0) {
                    summary += " Validation incomplete for " + incompleteTypedCommands
                        + " command(s); expression-valued arguments may need a semantic validator.";
                }
                if (!typedDiagnostics.isEmpty()) {
                    summary += " Diagnostics: " + String.join("; ", typedDiagnostics);
                }
            }
            return new Validation(valid, statements.size, instructions, 0, typedCommands,
                incompleteTypedCommands, List.copyOf(typedDiagnostics), summary);
        } catch (RuntimeException failure) {
            String message = failure.getMessage();
            if (message == null || message.isBlank()) message = failure.getClass().getSimpleName();
            if (message.length() > 240) message = message.substring(0, 240);
            return new Validation(false, 0, 0, 1, 0, 0, List.of(), "Assembly failed: " + message);
        }
    }

    private static String firstToken(String source) {
        String trimmed = source == null ? "" : source.stripLeading();
        int end = 0;
        while (end < trimmed.length() && !Character.isWhitespace(trimmed.charAt(end))) end++;
        return trimmed.substring(0, end).toLowerCase(java.util.Locale.ROOT);
    }

    private static String string(Object value) {
        return value == null ? "" : String.valueOf(value);
    }

    private static String valueOrUnknown(Object value) {
        String result = string(value);
        return result.isBlank() ? "unknown" : result;
    }

    public record Validation(boolean valid, int statementCount, int instructionCount,
                             int invalidStatementCount, int typedCommandCount,
                             int incompleteTypedCommandCount, List<String> typedDiagnostics,
                             String diagnostic) {
        public Validation {
            typedDiagnostics = typedDiagnostics == null ? List.of() : List.copyOf(typedDiagnostics);
        }

        public String summary() {
            return (valid ? "VALID — " : "INVALID — ") + diagnostic;
        }
    }
}
