"""Masked OpenAI key setup; never write credentials to project settings."""

from tkinter import messagebox, simpledialog, ttk

from . import engine_settings as engines
from .chasm_memory_policy import HomeError
from .gui_clipboard import ClipboardActions


class EngineDialog(simpledialog.Dialog):
    def __init__(self, parent, project):
        self.project = project
        self.settings = engines.load(project)
        super().__init__(parent, "Настройка OpenAI API")

    def body(self, master):
        ttk.Label(master, text="ID модели OpenAI:").grid(row=0, column=0, sticky="w")
        self.model = ttk.Entry(master, width=48)
        self.model.insert(0, self.settings["model"])
        self.model.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        ClipboardActions(self.model, editable=True)
        ttk.Label(master, text="API-ключ (пусто — сохранить прежний):").grid(
            row=2, column=0, sticky="w"
        )
        self.key = ttk.Entry(master, show="•", width=48)
        self.key.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        ClipboardActions(self.key, editable=True)
        ttk.Label(
            master,
            text=(
                "Ключ хранится в Диспетчере учётных данных Windows.\n"
                "API оплачивается отдельно от подписки ChatGPT.\n"
                "Эта настройка не отправляет запросов."
            ),
            wraplength=410,
        ).grid(row=4, column=0, sticky="w")
        return self.model

    def validate(self):
        self.pending = dict(self.settings, model=self.model.get().strip())
        try:
            engines.validate(self.pending)
            key = self.key.get().strip()
            if key and not engines.valid_key(key):
                raise HomeError("openai_key_invalid")
            return True
        except HomeError as error:
            messagebox.showerror(
                "OpenAI", engines.public_error(str(error)), parent=self
            )
            return False

    def apply(self):
        try:
            key = self.key.get().strip()
            if key:
                engines.set_key(key)
            self.key.delete(0, "end")
            engines.save(self.project, self.pending)
            self.result = self.pending
        except (HomeError, OSError):
            self.result = None
            messagebox.showerror(
                "OpenAI",
                "Не удалось сохранить настройку или ключ. Данные памяти не изменены.",
                parent=self,
            )
