"""Real Tk widgets with an isolated clipboard; no model, mic or OS clipboard."""

import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace

import pytest

from martin_ai import gui_clipboard as module
from martin_ai.gui_clipboard import ClipboardActions


@pytest.fixture(scope="module")
def root():
    window = tk.Tk()
    window.withdraw()
    yield window
    window.destroy()


def isolated(widget, monkeypatch, *, editable=False):
    clipboard = {"text": "old clipboard"}
    monkeypatch.setattr(widget, "clipboard_clear", lambda: clipboard.update(text=""))
    monkeypatch.setattr(
        widget, "clipboard_append", lambda text: clipboard.update(text=text)
    )
    monkeypatch.setattr(widget, "clipboard_get", lambda: clipboard["text"])
    return ClipboardActions(widget, editable=editable), clipboard


def test_entry_copy_uses_own_selection(root, monkeypatch):
    entry = ttk.Entry(root)
    entry.insert(0, "Мартин, привет")
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    entry.selection_range(0, 6)
    assert actions.perform("copy") == "break"
    assert clipboard["text"] == "Мартин"
    assert entry.get() == "Мартин, привет"


def test_paste_replaces_selection_flattens_lines_without_submit(root, monkeypatch):
    entry = ttk.Entry(root)
    entry.insert(0, "До старый после")
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    entry.selection_range(3, 9)
    clipboard["text"] = "новый\r\nтекст\tздесь"
    entry.bind("<Return>", lambda event: pytest.fail("Paste must not submit"))
    entry.event_generate("<<Paste>>")
    assert entry.get() == "До новый текст здесь после"


def test_paste_at_caret_and_cut(root, monkeypatch):
    entry = ttk.Entry(root)
    entry.insert(0, "Привет!")
    entry.icursor(6)
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    clipboard["text"] = ", Мартин"
    actions.perform("paste")
    assert entry.get() == "Привет, Мартин!"
    entry.selection_range(0, 6)
    actions.perform("cut")
    assert clipboard["text"] == "Привет"
    assert entry.get() == ", Мартин!"


def test_readonly_log_copies_but_never_cut_pastes(root, monkeypatch):
    text = tk.Text(root)
    text.insert("1.0", "Мартин: ответ\nДиагностика")
    text.configure(state="disabled")
    actions, clipboard = isolated(text, monkeypatch)
    text.event_generate("<<SelectAll>>")
    text.event_generate("<<Copy>>")
    assert clipboard["text"] == "Мартин: ответ\nДиагностика"
    before = text.get("1.0", "end-1c")
    actions.perform("cut")
    actions.perform("paste")
    assert text.get("1.0", "end-1c") == before
    assert text.cget("state") == "disabled"
    assert actions.menu.entrycget(0, "label") == "Копировать"
    assert actions.menu.index("end") == 2


def test_disabled_entry_does_not_mutate_or_cut_clipboard(root, monkeypatch):
    entry = ttk.Entry(root)
    entry.insert(0, "Сохранено")
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    entry.selection_range(0, "end")
    entry.configure(state="disabled")
    actions.perform("cut")
    actions.perform("paste")
    assert entry.get() == "Сохранено"
    assert clipboard["text"] == "old clipboard"


def test_missing_clipboard_or_selection_keeps_data(root, monkeypatch):
    entry = ttk.Entry(root)
    entry.insert(0, "Текст")
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    actions.perform("copy")
    assert clipboard["text"] == "old clipboard"
    entry.selection_range(0, "end")

    def unavailable():
        raise tk.TclError("No text format")

    monkeypatch.setattr(entry, "clipboard_get", unavailable)
    assert actions.perform("paste") == "break"
    assert entry.get() == "Текст"


@pytest.mark.parametrize(
    "code,keysym",
    [
        (65, "Cyrillic_ef"),
        (67, "Cyrillic_es"),
        (86, "Cyrillic_em"),
        (88, "Cyrillic_che"),
    ],
)
def test_windows_physical_shortcuts_with_ru_keysyms(root, monkeypatch, code, keysym):
    monkeypatch.setattr(module.sys, "platform", "win32")
    entry = ttk.Entry(root)
    entry.insert(0, "Мартин")
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    entry.selection_range(0, "end")
    clipboard["text"] = "Вставлено"
    assert (
        actions.control_key(SimpleNamespace(keycode=code, keysym=keysym, state=4))
        == "break"
    )
    if code == 65:
        assert entry.index("sel.first") == 0 and entry.index("sel.last") == 6
    elif code == 67:
        assert clipboard["text"] == "Мартин"
    elif code == 86:
        assert entry.get() == "Вставлено"
    else:
        assert entry.get() == "" and clipboard["text"] == "Мартин"


@pytest.mark.parametrize("state", [4 | 8, 4 | 0x20000])
def test_altgr_not_intercepted(root, monkeypatch, state):
    entry = ttk.Entry(root)
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    assert (
        actions.control_key(SimpleNamespace(keycode=86, keysym="v", state=state))
        is None
    )
    assert entry.get() == ""


def test_input_context_menu(root, monkeypatch):
    actions, _ = isolated(ttk.Entry(root), monkeypatch, editable=True)
    assert [actions.menu.entrycget(i, "label") for i in (0, 1, 2, 4)] == [
        "Копировать",
        "Вырезать",
        "Вставить",
        "Выделить всё",
    ]


def test_entry_selection_after_emoji_uses_tcl_character_indices(root, monkeypatch):
    entry = ttk.Entry(root)
    entry.insert(0, "🙂Мартин")
    actions, clipboard = isolated(entry, monkeypatch, editable=True)
    prefix_length = entry.tk.call("string", "length", "🙂")
    entry.selection_range(prefix_length, "end")
    actions.perform("copy")
    assert clipboard["text"] == "Мартин"
