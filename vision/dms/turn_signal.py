"""Turn-signal input.

keyboard : a = left, d = right, s = off (in the preview window). For the demo.
gpio     : two switches on the Pi (BCM pins, wired to GND) – e.g. a real
           indicator stalk or two push buttons. Later this can be replaced by a
           CAN-bus reader without touching the rest of the code.
none     : always off.
"""
from __future__ import annotations


class TurnSignal:
    def __init__(self, cfg: dict):
        c = cfg["turn_signal"]
        self.mode = c.get("mode", "keyboard")
        self._key_state: str | None = None
        self.last_active_t: float | None = None
        self._left = self._right = None
        if self.mode == "gpio":
            try:
                from gpiozero import Button

                self._left = Button(c["gpio_left"], pull_up=True)
                self._right = Button(c["gpio_right"], pull_up=True)
            except Exception as e:  # noqa: BLE001
                print(f"[turn_signal] GPIO unavailable ({e}); falling back to keyboard")
                self.mode = "keyboard"

    def handle_key(self, key: int):
        if key == ord("a"):
            self._key_state = None if self._key_state == "left" else "left"
        elif key == ord("d"):
            self._key_state = None if self._key_state == "right" else "right"
        elif key == ord("s"):
            self._key_state = None

    def state(self) -> str | None:
        if self.mode == "gpio":
            if self._left.is_pressed:
                return "left"
            if self._right.is_pressed:
                return "right"
            return None
        if self.mode == "keyboard":
            return self._key_state
        return None

    def update(self, t: float) -> str | None:
        s = self.state()
        if s is not None:
            self.last_active_t = t
        return s
