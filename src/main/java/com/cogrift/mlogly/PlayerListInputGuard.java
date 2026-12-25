package com.cogrift.mlogly;

import arc.input.KeyCode;
import arc.input.KeyboardDevice;
import arc.struct.IntSet;

import java.lang.reflect.Field;
import java.util.List;

/**
 * Clears only the active player-list key after an SDL focus transition.
 *
 * Arc can receive keyDown and keyUp in the same SDL event batch before the
 * next frame. KeyboardDevice.keyUp removes the held key but leaves justPressed
 * intact until postUpdate(), so DesktopInput can mistake that stale tap for a
 * deliberate player-list toggle.
 */
final class PlayerListInputGuard {
    private static final List<String> KEY_STATE_FIELDS =
        List.of("pressed", "justReleased", "lastFramePressed", "justPressed");

    private PlayerListInputGuard() {}

    static void clearPendingInput(KeyboardDevice keyboard, KeyCode key) {
        if (keyboard == null || key == null) return;

        int ordinal = key.ordinal();
        try {
            for (String name : KEY_STATE_FIELDS) {
                Field field = KeyboardDevice.class.getDeclaredField(name);
                field.setAccessible(true);
                IntSet state = (IntSet) field.get(keyboard);
                state.remove(ordinal);
            }
        } catch (ReflectiveOperationException | RuntimeException failure) {
            throw new IllegalStateException("Unable to clear stale player-list key state", failure);
        }
    }
}
