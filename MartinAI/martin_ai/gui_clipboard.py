"""Widget-local clipboard actions, including Windows RU-layout shortcuts."""

from __future__ import annotations

import sys
import tkinter as tk

WINDOWS_KEYS = {65: "select_all", 67: "copy", 86: "paste", 88: "cut"}
VIRTUAL = {
    "copy": "<<Copy>>",
    "paste": "<<Paste>>",
    "cut": "<<Cut>>",
    "select_all": "<<SelectAll>>",
}


class ClipboardActions:
    def __init__(self, widget, *, editable=False):
        self.widget = widget
        self.editable = editable
        self.is_text = isinstance(widget, tk.Text)
        widget.configure(exportselection=False)
        self.menu = tk.Menu(widget, tearoff=False)
        for label, action in (
            ("Копировать", "copy"),
            ("Вырезать", "cut"),
            ("Вставить", "paste"),
        ):
            if editable or action == "copy":
                self.menu.add_command(
                    label=label, command=lambda a=action: self.perform(a)
                )
        self.menu.add_separator()
        self.menu.add_command(
            label="Выделить всё", command=lambda: self.perform("select_all")
        )
        for action, virtual in VIRTUAL.items():
            widget.bind(virtual, lambda event, a=action: self.perform(a))
        widget.bind("<Control-KeyPress>", self.control_key)
        widget.bind("<Control-Insert>", lambda event: self.perform("copy"))
        widget.bind("<Shift-Insert>", lambda event: self.perform("paste"))
        widget.bind("<Shift-Delete>", lambda event: self.perform("cut"))
        widget.bind("<Button-3>", self.popup)
        widget.bind("<Shift-F10>", self.popup)
        widget.bind("<KeyPress-Menu>", self.popup)

    def control_key(self, event):
        # AltGr / Ctrl+Alt must not be interpreted as an editing shortcut.
        if event.state & (0x8 | 0x20000):
            return None
        action = WINDOWS_KEYS.get(event.keycode) if sys.platform == "win32" else None
        if action is None:
            action = {"a": "select_all", "c": "copy", "v": "paste", "x": "cut"}.get(
                event.keysym.lower()
            )
        return self.perform(action) if action else None

    def selection(self):
        if self.is_text:
            return self.widget.get("sel.first", "sel.last")
        start, end = self.widget.index("sel.first"), self.widget.index("sel.last")
        return self.widget.tk.call("string", "range", self.widget.get(), start, end - 1)

    def delete_selection(self):
        if self.is_text:
            self.widget.delete("sel.first", "sel.last")
        elif self.widget.selection_present():
            start, end = self.widget.index("sel.first"), self.widget.index("sel.last")
            self.widget.delete(start, end)
            self.widget.icursor(start)

    def perform(self, action):
        widget = self.widget
        try:
            if action == "select_all":
                if self.is_text:
                    widget.tag_add("sel", "1.0", "end-1c")
                else:
                    widget.selection_range(0, "end")
            elif action in {"copy", "cut"}:
                if action == "cut" and not self.can_edit():
                    return "break"
                text = self.selection()
                if text:
                    widget.clipboard_clear()
                    widget.clipboard_append(text)
                    if action == "cut":
                        self.delete_selection()
            elif action == "paste" and self.can_edit():
                text = widget.clipboard_get()
                # The dialogue protocol accepts one input line, never commands
                # split into multiple lines by a pasted paragraph.
                if not self.is_text:
                    text = (
                        text.replace("\r\n", " ")
                        .replace("\r", " ")
                        .replace("\n", " ")
                        .replace("\t", " ")
                    )
                try:
                    self.delete_selection()
                except tk.TclError:
                    pass  # No selection: insert at the caret.
                widget.insert("insert", text)
        except tk.TclError:
            pass  # Empty/non-text clipboard or no selection is a normal no-op.
        return "break"

    def can_edit(self):
        return self.editable and str(self.widget.cget("state")) == "normal"

    def popup(self, event):
        self.widget.focus_set()
        try:
            if event.type == tk.EventType.ButtonPress:
                x, y = event.x_root, event.y_root
            else:
                x = self.widget.winfo_rootx() + 12
                y = self.widget.winfo_rooty() + 12
            self.menu.tk_popup(x, y)
        finally:
            self.menu.grab_release()
        return "break"
