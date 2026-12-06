"""Графический запуск с записью ошибок запуска в reports/startup.log."""
import traceback
from pathlib import Path

if __name__ == "__main__":
    try:
        from irpss.ui import App
        App().mainloop()
    except Exception:
        message = traceback.format_exc()
        directory = Path(__file__).resolve().parent / "reports"
        directory.mkdir(exist_ok=True)
        (directory / "startup.log").write_text(message, encoding="utf-8")
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("IRPSS — ошибка запуска", "Не удалось открыть приложение.\n"
                             "Подробности: reports/startup.log\n"
                             "Для установки зависимостей используйте Установить.cmd.")
        root.destroy()
