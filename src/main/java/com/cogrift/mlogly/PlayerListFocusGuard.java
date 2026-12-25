package com.cogrift.mlogly;

import arc.ApplicationListener;

/**
 * Runs before Mindustry's main update when SDL focus changes.
 *
 * SDL queues keyboard events before dispatching pause/resume. SdlInput drains
 * that queue before ApplicationListener.update(), so clearing KeyboardDevice
 * directly in pause()/resume() is too early. This listener is inserted at index
 * zero and performs the reset after SdlInput has drained the queue, but before
 * DesktopInput consumes the player-list binding.
 */
final class PlayerListFocusGuard implements ApplicationListener {
    private final Runnable clearInput;
    private final Runnable clearKeyboardFocus;
    private boolean resetPending;
    private boolean keyboardFocusResetPending;

    PlayerListFocusGuard(Runnable clearInput, Runnable clearKeyboardFocus) {
        this.clearInput = clearInput;
        this.clearKeyboardFocus = clearKeyboardFocus;
    }

    @Override
    public void pause() {
        resetPending = true;
    }

    @Override
    public void resume() {
        resetPending = true;
        keyboardFocusResetPending = true;
    }

    @Override
    public void update() {
        if (!resetPending) return;

        resetPending = false;
        clearInput.run();

        if (keyboardFocusResetPending) {
            keyboardFocusResetPending = false;
            clearKeyboardFocus.run();
        }
    }
}
