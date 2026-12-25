package com.cogrift.mlogly;

import arc.input.KeyCode;
import arc.input.KeyboardDevice;
import arc.input.InputEventQueue;
import java.util.concurrent.atomic.AtomicBoolean;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class PlayerListInputGuardTest {
    @Test
    void clearsStalePlayerListTapWithoutChangingOtherKeys() {
        KeyboardDevice keyboard = new KeyboardDevice();

        keyboard.keyDown(KeyCode.tab);
        keyboard.keyUp(KeyCode.tab);
        keyboard.keyDown(KeyCode.space);
        keyboard.keyUp(KeyCode.space);

        assertTrue(keyboard.isTapped(KeyCode.tab),
            "Arc retains justPressed after keyUp until postUpdate");
        assertTrue(keyboard.isTapped(KeyCode.space));

        PlayerListInputGuard.clearPendingInput(keyboard, KeyCode.tab);

        assertFalse(keyboard.isTapped(KeyCode.tab));
        assertFalse(keyboard.isReleased(KeyCode.tab));
        assertFalse(keyboard.isPressed(KeyCode.tab));
        assertTrue(keyboard.isTapped(KeyCode.space),
            "Unrelated key taps must remain available to the game");
        assertTrue(keyboard.isReleased(KeyCode.space));
    }

    @Test
    void tabRemainsUsableAfterFocusStateWasCleared() {
        KeyboardDevice keyboard = new KeyboardDevice();
        PlayerListInputGuard.clearPendingInput(keyboard, KeyCode.tab);

        keyboard.keyDown(KeyCode.tab);
        assertTrue(keyboard.isTapped(KeyCode.tab),
            "A real Tab press after focus restoration must still be detected");

        keyboard.postUpdate();
        assertFalse(keyboard.isTapped(KeyCode.tab));

        keyboard.keyDown(KeyCode.tab);
        assertTrue(keyboard.isTapped(KeyCode.tab));
    }
    @Test
    void focusCallbacksClearTabAfterQueuedSdlEventsAreDrained() {
        KeyboardDevice keyboard = new KeyboardDevice();
        InputEventQueue queue = new InputEventQueue(keyboard);
        AtomicBoolean focusWasCleared = new AtomicBoolean();

        PlayerListFocusGuard guard = new PlayerListFocusGuard(
            () -> PlayerListInputGuard.clearPendingInput(keyboard, KeyCode.tab),
            () -> focusWasCleared.set(true)
        );

        // SDL has queued these events but hasn't called KeyboardDevice yet.
        queue.keyDown(KeyCode.tab);
        queue.keyUp(KeyCode.tab);

        // A reset in pause()/resume() itself happens before the queue is drained.
        guard.resume();
        queue.drain();
        assertTrue(keyboard.isTapped(KeyCode.tab),
            "The queued Tab event appears after the SDL resume callback");

        // The guard's update runs after SdlInput.update() and before Mindustry's input update.
        guard.update();
        assertFalse(keyboard.isTapped(KeyCode.tab),
            "The stale queued Tab must be removed before DesktopInput reads it");
        assertTrue(focusWasCleared.get(),
            "A stale UI keyboard focus must be cleared on resume");

        // A new physical Tab press after the focus reset remains usable.
        queue.keyDown(KeyCode.tab);
        queue.drain();
        assertTrue(keyboard.isTapped(KeyCode.tab));
    }

    @Test
    void pauseAlsoClearsQueuedTabBeforeGameplayUpdate() {
        KeyboardDevice keyboard = new KeyboardDevice();
        InputEventQueue queue = new InputEventQueue(keyboard);
        AtomicBoolean focusWasCleared = new AtomicBoolean();

        PlayerListFocusGuard guard = new PlayerListFocusGuard(
            () -> PlayerListInputGuard.clearPendingInput(keyboard, KeyCode.tab),
            () -> focusWasCleared.set(true)
        );

        queue.keyDown(KeyCode.tab);
        queue.keyUp(KeyCode.tab);
        guard.pause();
        queue.drain();
        guard.update();

        assertFalse(keyboard.isTapped(KeyCode.tab));
        assertFalse(focusWasCleared.get(),
            "Losing focus must not steal focus from an active UI element");
    }

}
