"""Small Tk canvas widgets for rounded cards and keyboard-accessible pill buttons."""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable


def rounded(canvas: tk.Canvas, box_width: int, box_height: int, radius: int, **kwargs) -> None:
    radius = max(0, min(radius, (box_width - 2) / 2, (box_height - 2) / 2))
    points = []
    for cx, cy, start in (
        (1 + radius, 1 + radius, 180),
        (box_width - 1 - radius, 1 + radius, 270),
        (box_width - 1 - radius, box_height - 1 - radius, 0),
        (1 + radius, box_height - 1 - radius, 90),
    ):
        for step in range(13):
            angle = math.radians(start + step * 7.5)
            points.extend((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    canvas.create_polygon(points, **kwargs)


class RoundedCard(tk.Canvas):
    def __init__(self, parent, *, padding: int = 20, radius: int = 22) -> None:
        super().__init__(parent, highlightthickness=0, borderwidth=0)
        self.padding = padding
        self.radius = radius
        self.fill = "white"
        self.outline = "white"
        self.body = tk.Frame(self, borderwidth=0)
        self.window = self.create_window(padding, padding, anchor="nw", window=self.body)
        self.bind("<Configure>", self._layout)
        self.body.bind("<Configure>", self._resize)

    def _resize(self, _event=None) -> None:
        height = self.body.winfo_reqheight() + self.padding * 2
        if self.winfo_reqheight() != height:
            self.configure(height=height)

    def _layout(self, event=None) -> None:
        width = event.width if event else self.winfo_width()
        height = event.height if event else self.winfo_height()
        self.itemconfigure(self.window, width=max(1, width - self.padding * 2))
        self.delete("shape")
        rounded(
            self,
            width,
            height,
            self.radius,
            fill=self.fill,
            outline=self.outline,
            width=1,
            tags="shape",
        )
        self.tag_lower("shape")

    def recolor(self, background: str, fill: str, outline: str | None = None) -> None:
        self.configure(bg=background)
        self.fill = fill
        self.outline = outline or fill
        self.body.configure(bg=fill)
        self._layout()


class PillButton(tk.Canvas):
    def __init__(
        self,
        parent,
        text: str,
        command: Callable[[], None],
        *,
        width: int = 104,
        height: int = 48,
        primary: bool = False,
    ) -> None:
        super().__init__(
            parent,
            width=width,
            height=height,
            highlightthickness=0,
            borderwidth=0,
            takefocus=True,
            cursor="hand2",
        )
        self.text = text
        self.command = command
        self.primary = primary
        self.danger = False
        self.colors: dict[str, str] = {}
        self.hover = False
        self.bind("<Configure>", lambda _: self.paint())
        self.bind("<Button-1>", lambda _: self.invoke())
        self.bind("<Return>", lambda _: self.invoke())
        self.bind("<space>", lambda _: self.invoke())
        self.bind("<Enter>", lambda _: self._hover(True))
        self.bind("<Leave>", lambda _: self._hover(False))
        self.bind("<FocusIn>", lambda _: self.paint())
        self.bind("<FocusOut>", lambda _: self.paint())

    def _hover(self, value: bool) -> None:
        self.hover = value
        self.paint()

    def invoke(self) -> None:
        if str(self.cget("state")) != "disabled":
            self.focus_set()
            self.command()

    def update_view(
        self, colors: dict, *, text: str | None = None, disabled: bool = False, danger: bool = False
    ) -> None:
        self.colors = colors
        if text is not None:
            self.text = text
        self.danger = danger
        self.configure(
            state="disabled" if disabled else "normal",
            takefocus=not disabled,
            cursor="arrow" if disabled else "hand2",
        )
        self.paint()

    def paint(self) -> None:
        if not self.colors:
            return
        c = self.colors
        disabled = str(self.cget("state")) == "disabled"
        self.configure(bg=c["card"])
        self.delete("all")
        if self.primary:
            key = "danger" if self.danger else "accent"
            fill = c["disabled"] if disabled else c[key + "_hover" if self.hover else key]
            text = c["disabled_text"] if disabled else "#ffffff"
            outline = fill
        else:
            fill = c["log"] if self.hover and not disabled else c["card"]
            text = c["disabled_text"] if disabled else c["muted"]
            outline = c["border"]
        if self.tk.call("focus") == str(self) and not disabled:
            outline = c["badge_text"]
        width, height = self.winfo_width(), self.winfo_height()
        rounded(self, width, height, height // 2, fill=fill, outline=outline, width=2)
        self.create_text(
            width / 2,
            height / 2,
            text=self.text,
            fill=text,
            font=("Segoe UI", 16 if self.primary else 12, "bold" if self.primary else "normal"),
        )
