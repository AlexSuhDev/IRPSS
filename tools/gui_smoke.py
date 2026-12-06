"""Проверка вкладок, фонового ГА, редактора и отсутствия дочерних окон."""
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import ImageGrab

from irpss.paths import ROOT
from irpss.scenarios import SCENARIOS
from irpss.storage import Storage
from irpss.ui import App


def wait_for(app, predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while not predicate():
        app.update()
        if time.monotonic() > deadline:
            raise TimeoutError("GUI action timed out")
        time.sleep(0.03)
    app.update()


def capture(window, path):
    window.lift()
    window.update()
    time.sleep(0.2)
    x, y = window.winfo_rootx(), window.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + window.winfo_width(), y + window.winfo_height())).save(path)


def assert_single_window(app):
    assert all(child.winfo_toplevel() == app for child in app.winfo_children())
    assert app.graph.winfo_ismapped(), "Схема должна оставаться видимой при смене вкладок"


def main():
    failures = []
    with tempfile.TemporaryDirectory() as temporary, patch("tkinter.Toplevel", side_effect=AssertionError("Открыто дочернее окно")):
        app = App()
        app.service.storage = Storage(Path(temporary) / "smoke.sqlite3")
        app.report_callback_exception = lambda kind, value, tb: failures.append(str(value))
        try:
            app.update()
            print(f"screen={app.winfo_screenwidth()}x{app.winfo_screenheight()}")
            app.export_report()
            assert "Для экспорта" in app.status.get()
            # Валидация списка узлов и редактора не открывает модальных окон.
            app.nodes_text.set("5, 9")
            app.edit_nodes()
            assert len(app.rows) == 18
            app.nodes_text.set("5, 9, 13, 15, 23")
            app.edit_nodes()
            assert len(app.rows) == 15
            app.nodes_text.set("5, 9, 13, 15, 19, 23")
            app.edit_nodes()
            assert len(app.rows) == 18
            app.input_tree.selection_set("2")
            app.edit_measurement()
            app.update()
            assert app.inputs_notebook.select() == str(app.editor_tab)
            assert len(app.editor_values) == 21
            app.editor_values["earth_fault"].set("2")
            app.save_measurement()
            assert not app.rows[2]["edited"]
            assert "не сохранено" in app.status.get()
            app.editor_values["earth_fault"].set(str(app.rows[2]["earth_fault"]))
            app.editor_values["load_pct"].set("89,5")
            app.save_measurement()
            assert app.rows[2]["edited"] and app.rows[2]["load_pct"] == 89.5
            assert app.inputs_notebook.select() == str(app.input_list_tab)
            assert_single_window(app)
            for key, node in [("earth", 13), ("short", 15), ("overload", 23)]:
                app.scenario.set(SCENARIOS[key]["title"])
                app.load_scenario()
                assert len(app.current_tree.get_children()) == 6
                assert len(app.input_tree.get_children()) == 18
                app.start_analysis()
                wait_for(app, lambda: not app.busy)
                assert app.run_data is not None, app.status.get()
                assert app.classified["faults"] == [node]
                assert len(app.run_data["alternatives"]) == 6
                assert app.notebook.select() == str(app.tabs["alternatives"])
                assert len(app.alternatives_tree.get_children()) == 6
                assert len(app.mini_graphs) == 6
                assert node in app.graph.faults
                app.select_node(node)
                assert f"Ra{node}" in app.detail.get("1.0", "end")
                if key == "earth":
                    app.notebook.select(app.tabs["current"])
                    capture(app, ROOT / "reports" / "gui_main.png")
                    app.show_alternatives()
                    app.update()
                    capture(app, ROOT / "reports" / "gui_alternatives.png")
                    app.alternatives_tree.selection_set("2")
                    app.update()
                    assert app.preview_rank == 2 and app.selected_rank is None
                    assert app.graph.closed == frozenset(app.run_data["alternatives"][1].closed)
                    app.show_actions()
                    app.update()
                    assert app.notebook.select() == str(app.tabs["actions"])
                    assert len(app.actions_tree.get_children()) == app.run_data["alternatives"][1].switching_count
                    assert "B1–B70" in app.chromosome.get("1.0", "end")
                    capture(app, ROOT / "reports" / "gui_details.png")
                    app.choose_current_alternative()
                    assert app.selected_rank == 2
                    assert app.alternatives_tree.set("2", "chosen") == "Принят"
                    app.show_alternatives()
                    app.variant_view.set("Схемы вариантов")
                    app._switch_variant_view()
                    app.update()
                    capture(app, ROOT / "reports" / "gui_schemes.png")
                    app.variant_view.set("Таблица критериев")
                    app._switch_variant_view()
                    destination = Path(temporary) / "report.json"
                    app.export_report(destination)
                    assert len(json.loads(destination.read_text(encoding="utf-8"))["alternatives"]) == 6
                    app.export_report(Path(temporary) / "report.csv")
                assert_single_window(app)
                print(f"{key}: UI passed")
            # Настоящий прогноз обеих сохраненных моделей в том же интерфейсе.
            for title in ["LightGBM", "Случайный лес"]:
                app.mode.set(title)
                app._mode_changed()
                app.start_analysis()
                wait_for(app, lambda: not app.busy)
                assert 23 in app.classified["faults"]
                assert app.classified["current"][0]["confidence"] is not None
            app.scenario.set(SCENARIOS["normal"]["title"])
            app.mode.set("Заданный сбой")
            app.load_scenario()
            app.start_analysis()
            wait_for(app, lambda: not app.busy)
            assert app.run_data["alternatives"] == []
            assert app.classified["faults"] == []
            assert not app.alternatives_tree.get_children()
            assert not app.actions_tree.get_children()
            app.refresh_history()
            assert len(app.history_tree.get_children()) == 6
            app.history_tree.selection_set("1")
            app.open_history()
            app.update()
            assert app.run_data["run_id"] == 1
            assert app.selected_rank == 2
            assert app.preview_rank == 2
            assert app.notebook.select() == str(app.tabs["alternatives"])
            assert_single_window(app)
            # Проверка компоновки на минимальном разрешённом размере окна.
            app.geometry("1100x760+40+20")
            app.update()
            assert app.export_button.winfo_rootx() + app.export_button.winfo_width() <= app.winfo_rootx() + app.winfo_width()
            assert_single_window(app)
            assert not failures, failures
            print("GUI smoke passed: 6 runs, tabs, no child windows, editor, selection, history, JSON/CSV export")
        finally:
            app.destroy()


if __name__ == "__main__":
    main()
