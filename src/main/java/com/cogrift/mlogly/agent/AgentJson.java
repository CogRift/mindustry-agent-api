package com.cogrift.mlogly.agent;

import java.lang.reflect.Array;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Small bounded JSON codec for the local Agent wire protocol.
 * Avoids adding a second JSON runtime to Mindustry's classpath.
 */
public final class AgentJson {
    private AgentJson() {
    }

    public static Object parse(String source) {
        if (source == null) throw new IllegalArgumentException("JSON body is missing");
        Parser parser = new Parser(source);
        Object value = parser.value(0);
        parser.whitespace();
        if (!parser.end()) throw parser.error("Trailing data");
        return value;
    }

    @SuppressWarnings("unchecked")
    public static Map<String, Object> parseObject(String source) {
        Object value = parse(source);
        if (!(value instanceof Map<?, ?>)) {
            throw new IllegalArgumentException("JSON request must be an object");
        }
        return (Map<String, Object>) value;
    }

    public static String stringify(Object value) {
        StringBuilder out = new StringBuilder();
        write(value, out, 0);
        return out.toString();
    }

    public static Map<String, Object> object(Object... pairs) {
        if ((pairs.length & 1) != 0) throw new IllegalArgumentException("Object pairs must be key/value pairs");
        Map<String, Object> result = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) {
            result.put(String.valueOf(pairs[i]), pairs[i + 1]);
        }
        return result;
    }

    private static void write(Object value, StringBuilder out, int depth) {
        if (depth > 64) throw new IllegalArgumentException("JSON nesting is too deep");
        if (value == null) {
            out.append("null");
        } else if (value instanceof String text) {
            string(text, out);
        } else if (value instanceof Boolean) {
            out.append(value);
        } else if (value instanceof Number number) {
            double asDouble = number.doubleValue();
            if (!Double.isFinite(asDouble)) throw new IllegalArgumentException("JSON numbers must be finite");
            out.append(number);
        } else if (value instanceof Map<?, ?> map) {
            out.append('{');
            boolean first = true;
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (!(entry.getKey() instanceof String key)) {
                    throw new IllegalArgumentException("JSON object keys must be strings");
                }
                if (!first) out.append(',');
                first = false;
                string(key, out);
                out.append(':');
                write(entry.getValue(), out, depth + 1);
            }
            out.append('}');
        } else if (value instanceof Iterable<?> values) {
            out.append('[');
            boolean first = true;
            for (Object item : values) {
                if (!first) out.append(',');
                first = false;
                write(item, out, depth + 1);
            }
            out.append(']');
        } else if (value.getClass().isArray()) {
            out.append('[');
            for (int i = 0; i < Array.getLength(value); i++) {
                if (i > 0) out.append(',');
                write(Array.get(value, i), out, depth + 1);
            }
            out.append(']');
        } else if (value instanceof Enum<?> enumValue) {
            string(enumValue.name(), out);
        } else {
            throw new IllegalArgumentException("Unsupported JSON value type: " + value.getClass().getName());
        }
    }

    private static void string(String value, StringBuilder out) {
        out.append('"');
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            switch (c) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\b' -> out.append("\\b");
                case '\f' -> out.append("\\f");
                case '\n' -> out.append("\\n");
                case '\r' -> out.append("\\r");
                case '\t' -> out.append("\\t");
                default -> {
                    if (c < 0x20) {
                        out.append(String.format("\\u%04x", (int) c));
                    } else {
                        out.append(c);
                    }
                }
            }
        }
        out.append('"');
    }

    private static final class Parser {
        private final String source;
        private int index;

        private Parser(String source) {
            this.source = source;
        }

        private boolean end() {
            return index >= source.length();
        }

        private IllegalArgumentException error(String message) {
            return new IllegalArgumentException(message + " at character " + index);
        }

        private void whitespace() {
            while (!end()) {
                char c = source.charAt(index);
                if (c == ' ' || c == '\n' || c == '\r' || c == '\t') index++;
                else break;
            }
        }

        private Object value(int depth) {
            if (depth > 64) throw error("JSON nesting is too deep");
            whitespace();
            if (end()) throw error("Unexpected end of JSON");
            return switch (source.charAt(index)) {
                case '{' -> object(depth + 1);
                case '[' -> array(depth + 1);
                case '"' -> string();
                case 't' -> literal("true", Boolean.TRUE);
                case 'f' -> literal("false", Boolean.FALSE);
                case 'n' -> literal("null", null);
                default -> number();
            };
        }

        private Map<String, Object> object(int depth) {
            index++;
            whitespace();
            Map<String, Object> result = new LinkedHashMap<>();
            if (take('}')) return result;

            while (true) {
                whitespace();
                if (end() || source.charAt(index) != '"') throw error("Expected an object key");
                String key = string();
                whitespace();
                if (!take(':')) throw error("Expected ':' after object key");
                Object value = value(depth);
                if (result.containsKey(key)) throw error("Duplicate object key '" + key + "'");
                result.put(key, value);
                whitespace();
                if (take('}')) return result;
                if (!take(',')) throw error("Expected ',' or '}'");
            }
        }

        private List<Object> array(int depth) {
            index++;
            whitespace();
            List<Object> result = new ArrayList<>();
            if (take(']')) return result;

            while (true) {
                result.add(value(depth));
                whitespace();
                if (take(']')) return result;
                if (!take(',')) throw error("Expected ',' or ']'");
            }
        }

        private String string() {
            if (!take('"')) throw error("Expected string");
            StringBuilder result = new StringBuilder();
            while (!end()) {
                char c = source.charAt(index++);
                if (c == '"') return result.toString();
                if (c < 0x20) throw error("Unescaped control character in string");
                if (c != '\\') {
                    result.append(c);
                    continue;
                }
                if (end()) throw error("Unterminated escape sequence");
                char escaped = source.charAt(index++);
                switch (escaped) {
                    case '"', '\\', '/' -> result.append(escaped);
                    case 'b' -> result.append('\b');
                    case 'f' -> result.append('\f');
                    case 'n' -> result.append('\n');
                    case 'r' -> result.append('\r');
                    case 't' -> result.append('\t');
                    case 'u' -> result.append(unicode());
                    default -> throw error("Invalid escape sequence");
                }
            }
            throw error("Unterminated string");
        }

        private char unicode() {
            if (index + 4 > source.length()) throw error("Incomplete Unicode escape");
            int value = 0;
            for (int i = 0; i < 4; i++) {
                int digit = Character.digit(source.charAt(index++), 16);
                if (digit < 0) throw error("Invalid Unicode escape");
                value = (value << 4) | digit;
            }
            return (char) value;
        }

        private Object number() {
            int start = index;
            if (take('-') && end()) throw error("Incomplete number");
            if (take('0')) {
                if (!end() && Character.isDigit(source.charAt(index))) {
                    throw error("Leading zero in number");
                }
            } else {
                digits(true);
            }

            boolean decimal = false;
            if (take('.')) {
                decimal = true;
                digits(true);
            }
            if (take('e') || take('E')) {
                decimal = true;
                if (!take('+')) take('-');
                digits(true);
            }
            if (start == index) throw error("Expected JSON value");

            String token = source.substring(start, index);
            try {
                if (!decimal) return Long.parseLong(token);
                double parsed = Double.parseDouble(token);
                if (!Double.isFinite(parsed)) throw error("JSON number is out of range");
                return parsed;
            } catch (NumberFormatException invalid) {
                throw error("Invalid JSON number");
            }
        }

        private void digits(boolean requireOne) {
            int start = index;
            while (!end() && Character.isDigit(source.charAt(index))) index++;
            if (requireOne && start == index) throw error("Expected a digit");
        }

        private Object literal(String token, Object result) {
            if (!source.startsWith(token, index)) throw error("Invalid literal");
            index += token.length();
            return result;
        }

        private boolean take(char expected) {
            if (!end() && source.charAt(index) == expected) {
                index++;
                return true;
            }
            return false;
        }
    }
}
