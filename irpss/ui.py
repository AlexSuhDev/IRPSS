"""Рабочая форма диспетчера: схема сети и вкладки, без дочерних окон."""
import csv
import json
import math
import queue
import threading
import tkinter as tk
from copy import deepcopy
from pathlib import Path
from tkinter import ttk

from .dataset import ANALOG, BINARY, CLASSES, LABELS
from .graph import BG, BLUE, GREEN, MUTED, RED, TEXT, NetworkCanvas
from .network import NODES, equipment_tuple
from .optimizer import CRITERIA, Alternative
from .paths import ROOT
from .scenarios import DEFAULT_NODES, SCENARIOS, current_rows, make_scenario
from .service import MonitorService

BACKGROUND = "#f0f0f0"
MODES = {"Заданный сбой": "demo", "LightGBM": "lightgbm", "Случайный лес": "random_forest"}


def label(parent, text="", *, color=TEXT, bold=False, size=9, **kwargs):
    return ttk.Label(parent, text=text, foreground=color,
                     font=("Segoe UI", size, "bold" if bold else "normal"), **kwargs)


def make_tree(parent, columns, *, height=6):
    wrapper = ttk.Frame(parent)
    wrapper.pack(fill="both", expand=True)
    tree = ttk.Treeview(wrapper, columns=[c[0] for c in columns], show="headings", height=height)
    for key, title, width in columns:
        tree.heading(key, text=title)
        tree.column(key, width=width, minwidth=40, anchor="center", stretch=True)
    vertical = ttk.Scrollbar(wrapper, orient="vertical", command=tree.yview)
    horizontal = ttk.Scrollbar(wrapper, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    wrapper.rowconfigure(0, weight=1)
    wrapper.columnconfigure(0, weight=1)
    tree.tag_configure("emergency", foreground=RED, background="#fbe9e9")
    tree.tag_configure("post_emergency", foreground="#805c15", background="#fff7de")
    tree.tag_configure("chosen", foreground=BLUE, background="#e9f1f8")
    return tree


def scrollable_frame(parent):
    wrapper = ttk.Frame(parent)
    wrapper.pack(fill="both", expand=True)
    canvas = tk.Canvas(wrapper, background=BACKGROUND, highlightthickness=0)
    bar = ttk.Scrollbar(wrapper, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=bar.set)
    canvas.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    content = ttk.Frame(canvas)
    item = canvas.create_window((0, 0), window=content, anchor="nw")
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
    content.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<MouseWheel>", lambda event: canvas.yview_scroll(int(-event.delta / 120), "units"))
    return content


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ИРПСС — управление электрической сетью")
        self.geometry("1380x940+40+20")
        self.minsize(1100, 760)
        self.configure(background=BACKGROUND)
        self.service = MonitorService()
        self.nodes = DEFAULT_NODES
        self.rows = []
        self.run_data = None
        self.classified = None
        self.busy = False
        self.events = queue.Queue()
        self.worker = None
        self.selected_rank = None
        self.preview_rank = None
        self.editor_index = None
        self.scenario_keys = list(SCENARIOS)
        self.scenario = tk.StringVar(value=SCENARIOS["earth"]["title"])
        self.mode = tk.StringVar(value=next(iter(MODES)))
        self.line_labels = tk.BooleanVar(value=False)
        self.weights = [tk.DoubleVar(value=1.0) for _ in range(6)]
        self.nodes_text = tk.StringVar(value=", ".join(map(str, self.nodes)))
        self.export_format = tk.StringVar(value="JSON")
        self.variant_view = tk.StringVar(value="Таблица критериев")
        self.status = tk.StringVar(value="Готово")
        self.network_summary = tk.StringVar()
        self.regime = tk.StringVar(value="Режим не определён")
        self._theme()
        self._build()
        self.load_scenario()
        self.refresh_history()
        self.after(80, self._drain_events)

    def _theme(self):
        self.option_add("*Font", ("Segoe UI", 9))
        style = ttk.Style(self)
        style.theme_use("vista" if "vista" in style.theme_names() else "clam")
        style.configure(".", font=("Segoe UI", 9))
        style.configure("TFrame", background=BACKGROUND)
        style.configure("TLabel", background=BACKGROUND, foreground=TEXT)
        style.configure("TButton", padding=(8, 3))
        style.configure("Run.TButton", font=("Segoe UI", 9, "bold"))
        style.configure("TNotebook.Tab", padding=(10, 4))
        style.configure("Treeview", background=BG, fieldbackground=BG, foreground=TEXT,
                        rowheight=25, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI", 9))
        style.configure("TLabelframe.Label", font=("Segoe UI", 9))

    def _build(self):
        shell = ttk.Frame(self, padding=8)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(3, weight=1)
        toolbar = ttk.Frame(shell)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        toolbar.columnconfigure(1, weight=1)
        label(toolbar, "Сценарий:").grid(row=0, column=0, padx=(0, 5))
        self.scenario_combo = ttk.Combobox(toolbar, textvariable=self.scenario,
                                          values=[x["title"] for x in SCENARIOS.values()], state="readonly", width=43)
        self.scenario_combo.grid(row=0, column=1, sticky="ew")
        self.scenario_combo.bind("<<ComboboxSelected>>", lambda event: self.load_scenario())
        label(toolbar, "Классификатор:").grid(row=0, column=2, padx=(12, 5))
        self.mode_combo = ttk.Combobox(toolbar, textvariable=self.mode, values=list(MODES), state="readonly", width=17)
        self.mode_combo.grid(row=0, column=3)
        self.mode_combo.bind("<<ComboboxSelected>>", lambda event: self._mode_changed())
        self.next_button = ttk.Button(toolbar, text="Следующий сценарий", command=self.next_scenario)
        self.next_button.grid(row=0, column=4, padx=(12, 5))
        self.run_button = ttk.Button(toolbar, text="Выполнить анализ", style="Run.TButton", command=self.start_analysis)
        self.run_button.grid(row=0, column=5)
        summary = ttk.Frame(shell)
        summary.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        label(summary, textvariable=self.network_summary, color=MUTED).pack(side="left")
        self.regime_label = label(summary, textvariable=self.regime, bold=True)
        self.regime_label.pack(side="right")
        ttk.Separator(shell).grid(row=2, column=0, sticky="ew", pady=(0, 5))

        self.workspace = ttk.Panedwindow(shell, orient="vertical")
        self.workspace.grid(row=3, column=0, sticky="nsew")
        monitor = ttk.Frame(self.workspace)
        self.workspace.add(monitor, weight=1)
        monitor.columnconfigure(0, weight=1)
        monitor.columnconfigure(1, minsize=330)
        monitor.rowconfigure(0, weight=1)
        scheme = ttk.LabelFrame(monitor, text="Схема сети 6/10 кВ", padding=6)
        scheme.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        scheme.columnconfigure(0, weight=1)
        scheme.rowconfigure(1, weight=1)
        scheme_bar = ttk.Frame(scheme)
        scheme_bar.grid(row=0, column=0, sticky="ew", pady=(0, 3))
        self.graph_caption = label(scheme_bar, "Исходная схема", color=MUTED)
        self.graph_caption.pack(side="left")
        ttk.Button(scheme_bar, text="Схема до восстановления", command=self.show_fault_scheme).pack(side="right", padx=(6, 0))
        ttk.Checkbutton(scheme_bar, text="Номера линий", variable=self.line_labels, command=self._toggle_lines).pack(side="right")
        self.graph = NetworkCanvas(scheme, height=265, on_node=self.select_node)
        self.graph.grid(row=1, column=0, sticky="nsew")
        legend = ttk.Frame(scheme)
        legend.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        for text, color in [("Линия в работе", "#53616c"), ("Источник", BLUE), ("Авария", RED),
                            ("Резерв / отключено", MUTED), ("Новый путь", BLUE)]:
            label(legend, text, color=color, size=8).pack(side="left", padx=(0, 16))
        info = ttk.LabelFrame(monitor, text="Узел и аварийные параметры", padding=6)
        info.grid(row=0, column=1, sticky="nsew")
        self.detail = tk.Text(info, wrap="word", background=BG, foreground=TEXT, relief="sunken", borderwidth=1,
                              padx=8, pady=6, width=36, height=15, font=("Segoe UI", 9), state="disabled")
        scrollbar = ttk.Scrollbar(info, orient="vertical", command=self.detail.yview)
        self.detail.configure(yscrollcommand=scrollbar.set)
        self.detail.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.detail.tag_configure("fault", foreground=RED, font=("Segoe UI", 9, "bold"))
        self.detail.tag_configure("accent", foreground=TEXT, font=("Segoe UI", 9, "bold"))
        self.detail.tag_configure("muted", foreground=MUTED)

        self.notebook = ttk.Notebook(self.workspace, height=330)
        self.workspace.add(self.notebook, weight=1)
        self.tabs = {}
        for key, title in [("current", "Текущие измерения"), ("inputs", "Исходные данные"),
                           ("alternatives", "Варианты восстановления"), ("actions", "Переключения"),
                           ("history", "Журнал происшествий"), ("settings", "Модели и критерии")]:
            frame = ttk.Frame(self.notebook, padding=6)
            self.notebook.add(frame, text=title)
            self.tabs[key] = frame
        self._build_current_tab()
        self._build_inputs_tab()
        self._build_alternatives_tab()
        self._build_actions_tab()
        self._build_history_tab()
        self._build_models_tab()
        footer = ttk.Frame(shell)
        footer.grid(row=4, column=0, sticky="ew", pady=(5, 0))
        footer.columnconfigure(0, weight=1)
        self.status_label = label(footer, textvariable=self.status, color=MUTED, width=1, anchor="w")
        self.status_label.grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(footer, maximum=75, length=115, mode="determinate")
        self.progress.grid(row=0, column=1, padx=8)
        ttk.Combobox(footer, textvariable=self.export_format, values=("JSON", "CSV"), state="readonly", width=6).grid(row=0, column=2)
        self.export_button = ttk.Button(footer, text="Сохранить отчёт", command=self.export_report)
        self.export_button.grid(row=0, column=3, padx=(5, 0))

    def _build_current_tab(self):
        parent = self.tabs["current"]
        label(parent, "Последний часовой срез каждого наблюдаемого узла. Выберите строку, чтобы увидеть оборудование.",
              color=MUTED).pack(anchor="w", pady=(0, 5))
        self.current_tree = make_tree(parent, [
            ("node", "Узел", 50), ("time", "Час", 60), ("u", "U, кВ", 72), ("i", "I, А", 80),
            ("u0", "3U₀, кВ", 75), ("i0", "3I₀, А", 75), ("temp", "T, °C", 70),
            ("load", "Загрузка, %", 100), ("class", "Режим", 140), ("confidence", "Уверенность", 100)])
        self.current_tree.bind("<<TreeviewSelect>>", lambda event: self._current_selected())

    def _build_inputs_tab(self):
        parent = self.tabs["inputs"]
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 6))
        label(bar, "Наблюдаемые узлы:").pack(side="left", padx=(0, 6))
        self.nodes_entry = ttk.Entry(bar, textvariable=self.nodes_text, width=29)
        self.nodes_entry.pack(side="left")
        self.nodes_button = ttk.Button(bar, text="Применить", command=self.edit_nodes)
        self.nodes_button.pack(side="left", padx=6)
        label(bar, "5–6 разных узлов из диапазона 1–25", color=MUTED).pack(side="left")
        self.inputs_notebook = ttk.Notebook(parent)
        self.inputs_notebook.pack(fill="both", expand=True)
        self.input_list_tab = ttk.Frame(self.inputs_notebook, padding=4)
        self.editor_tab = ttk.Frame(self.inputs_notebook, padding=4)
        self.inputs_notebook.add(self.input_list_tab, text="Часовые срезы")
        self.inputs_notebook.add(self.editor_tab, text="Редактирование среза")
        table_bar = ttk.Frame(self.input_list_tab)
        table_bar.pack(fill="x", pady=(0, 4))
        label(table_bar, "Три среза на узел с интервалом 1 час.", color=MUTED).pack(side="left")
        self.edit_button = ttk.Button(table_bar, text="Изменить выбранный срез", command=self.edit_measurement)
        self.edit_button.pack(side="right")
        self.input_tree = make_tree(self.input_list_tab, [
            ("node", "Узел", 50), ("time", "Время эмуляции", 155), ("u", "U, кВ", 70), ("i", "I, А", 75),
            ("u0", "3U₀, кВ", 75), ("i0", "3I₀, А", 75), ("temp", "T, °C", 70),
            ("load", "Загрузка, %", 95), ("source", "Строка файла", 100), ("type", "Источник среза", 150)])
        self.input_tree.bind("<Double-1>", lambda event: self.edit_measurement())
        self._build_measurement_editor()

    def _build_measurement_editor(self):
        controls = ttk.Frame(self.editor_tab)
        controls.pack(fill="x", pady=(0, 4))
        self.editor_title = label(controls, "Выберите срез в таблице и нажмите «Изменить выбранный срез».")
        self.editor_title.pack(side="left")
        self.editor_save = ttk.Button(controls, text="Сохранить изменения", command=self.save_measurement, state="disabled")
        self.editor_save.pack(side="right")
        content = scrollable_frame(self.editor_tab)
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)
        self.editor_values = {}
        self.editor_entries = []
        for col, (title, names) in enumerate((("Телеизмерения", ANALOG), ("Телесигнализация (0 / 1)", BINARY))):
            group = ttk.LabelFrame(content, text=title, padding=6)
            group.grid(row=0, column=col, sticky="nsew", padx=(0, 8 if col == 0 else 0))
            group.columnconfigure(1, weight=1)
            for index, key in enumerate(names):
                title, unit = LABELS[key]
                label(group, title + (f", {unit}" if unit else "")).grid(row=index, column=0, sticky="w", padx=(0, 12), pady=2)
                value = tk.StringVar()
                self.editor_values[key] = value
                entry = ttk.Entry(group, textvariable=value, width=18, state="disabled")
                entry.grid(row=index, column=1, sticky="ew", pady=2)
                self.editor_entries.append(entry)

    def _build_alternatives_tab(self):
        parent = self.tabs["alternatives"]
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 5))
        self.alternatives_summary = label(bar, "Выполните анализ для поиска схем восстановления.", color=MUTED)
        self.alternatives_summary.pack(side="left")
        self.variant_view_combo = ttk.Combobox(bar, textvariable=self.variant_view,
                                              values=("Таблица критериев", "Схемы вариантов"), state="readonly", width=23)
        self.variant_view_combo.pack(side="right")
        self.variant_view_combo.bind("<<ComboboxSelected>>", lambda event: self._switch_variant_view())
        self.variant_body = ttk.Frame(parent)
        self.variant_body.pack(fill="both", expand=True)
        self.variant_table_frame = ttk.Frame(self.variant_body)
        self.variant_table_frame.pack(fill="both", expand=True)
        columns = [("rank", "Вариант", 65)] + [(key, key, 75) for key, _ in CRITERIA]
        columns += [("score", "C*", 100), ("switches", "Переключения", 100), ("supplied", "Нагрузки", 80),
                    ("chosen", "Рекомендация", 105)]
        self.alternatives_tree = make_tree(self.variant_table_frame, columns)
        self.alternatives_tree.bind("<<TreeviewSelect>>", lambda event: self._variant_selected())
        self.alternatives_tree.bind("<Double-1>", lambda event: self.show_actions())
        self.variant_gallery_frame = ttk.Frame(self.variant_body)
        self.gallery = scrollable_frame(self.variant_gallery_frame)
        self.mini_graphs = []
        bottom = ttk.Frame(parent)
        bottom.pack(fill="x", pady=(5, 0))
        label(bottom, "c1 — переключения; c2 — тип аппарата; c3 — потребители; c4 — социальные; c5 — надежность; c6 — мощность.",
              color=MUTED, size=8).pack(side="left")
        self.actions_button = ttk.Button(bottom, text="Программа переключений", command=self.show_actions, state="disabled")
        self.actions_button.pack(side="right", padx=(5, 0))
        self.choose_button = ttk.Button(bottom, text="Принять вариант", command=self.choose_current_alternative, state="disabled")
        self.choose_button.pack(side="right", padx=(8, 0))

    def _build_actions_tab(self):
        parent = self.tabs["actions"]
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 5))
        self.actions_title = label(bar, "Выберите вариант во вкладке «Варианты восстановления».", bold=True)
        self.actions_title.pack(side="left")
        self.action_choose_button = ttk.Button(bar, text="Принять вариант", command=self.choose_current_alternative, state="disabled")
        self.action_choose_button.pack(side="right")
        self.actions_metrics = label(parent, "", color=MUTED)
        self.actions_metrics.pack(anchor="w", pady=(0, 4))
        self.actions_tree = make_tree(parent, [("step", "Шаг", 45), ("action", "Действие", 110),
                                              ("switch", "Выключатель", 120), ("line", "Линия", 80),
                                              ("nodes", "Узлы", 100)], height=5)
        self.chromosome = tk.Text(parent, height=2, wrap="word", relief="sunken", borderwidth=1,
                                  background=BG, foreground=MUTED, font=("Consolas", 9), padx=5, pady=4, state="disabled")
        self.chromosome.pack(fill="x", pady=(5, 0))

    def _build_history_tab(self):
        parent = self.tabs["history"]
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 5))
        label(bar, "Сохранённые запуски, аварийные узлы и выбранные рекомендации.", color=MUTED).pack(side="left")
        self.history_button = ttk.Button(bar, text="Открыть запуск", command=self.open_history)
        self.history_button.pack(side="right")
        self.history_tree = make_tree(parent, [("id", "Запуск", 65), ("created", "Дата и время", 155),
                                              ("scenario", "Сценарий", 275), ("mode", "Классификатор", 110),
                                              ("faults", "Аварийные узлы", 120), ("count", "Схемы", 65),
                                              ("chosen", "Выбрано", 70)])
        self.history_tree.bind("<Double-1>", lambda event: self.open_history())

    def _build_models_tab(self):
        content = scrollable_frame(self.tabs["settings"])
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)
        models_frame = ttk.LabelFrame(content, text="Предварительно обученные модели", padding=8)
        models_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        metrics = self.service.models.metrics
        for key, title in [("lightgbm", "LightGBM"), ("random_forest", "Случайный лес")]:
            item = metrics.get("models", {}).get(key)
            text = (f"{title}: Accuracy {item['accuracy']:.1%}; F1 {item['f1_weighted']:.3f}" if item
                    else f"{title}: модель отсутствует; выполните python main.py train")
            label(models_frame, text).pack(anchor="w", pady=3)
        label(models_frame, "Обучение: 800 строк. Тест: 200 строк узлов 2, 6, 11, 18, 24.\n"
                            "В режиме «Заданный сбой» авария определяется сценарием.\n"
                            "LightGBM и случайный лес выполняют собственный прогноз.",
              color=MUTED).pack(anchor="w", pady=(8, 0))
        criteria_frame = ttk.LabelFrame(content, text="Веса критериев: C* = ∏ ci^pi", padding=8)
        criteria_frame.grid(row=0, column=1, sticky="nsew")
        self.weight_entries = []
        for index, (key, title) in enumerate(CRITERIA):
            col = (index // 3) * 2
            row = index % 3
            label(criteria_frame, f"{key}: {title}").grid(row=row, column=col, sticky="w", padx=(0, 6), pady=5)
            entry = ttk.Entry(criteria_frame, width=6, textvariable=self.weights[index])
            entry.grid(row=row, column=col + 1, padx=(0, 12))
            self.weight_entries.append(entry)
        label(content, "Датасет синтетический. Нагрузки, сопротивления и надежность линий заданы для эмуляции. "
                       "Расчёт напряжений и потерь приближенный.", color=MUTED).grid(
                           row=1, column=0, columnspan=2, sticky="w", pady=(12, 0))

    def _set_status(self, text, *, error=False):
        self.status.set(text)
        self.status_label.configure(foreground=RED if error else MUTED)

    def _scenario_key(self):
        return next(key for key, value in SCENARIOS.items() if value["title"] == self.scenario.get())

    def _toggle_lines(self):
        self.graph.show_line_ids = self.line_labels.get()
        self.graph.redraw()

    def _update_summary(self):
        self.network_summary.set(f"Сеть: 28 узлов, 42 линии, 70 выключателей.   Наблюдается узлов: {len(self.nodes)}.   Интервал: 1 час.")
        self.nodes_text.set(", ".join(map(str, self.nodes)))
        self.notebook.tab(self.tabs["inputs"], text=f"Исходные данные ({len(self.rows)})")

    def _mode_changed(self):
        if not self.busy:
            self._invalidate_result()
            self._set_status("Классификатор изменён. Выполните анализ текущих измерений.")

    def _invalidate_result(self):
        self.run_data = None
        self.classified = None
        self.selected_rank = None
        self.preview_rank = None
        self.regime.set("Режим не определён")
        self.regime_label.configure(foreground=TEXT)
        self.graph_caption.configure(text="Исходная схема")
        self.graph.set_state(monitored=self.nodes)
        self._set_detail([("Результаты анализа сброшены.\n\n", "accent"),
                          ("Выполните анализ текущих измерений для определения режима сети.", None)])
        self.render_current()
        self._render_alternatives()

    def _reset_editor(self):
        self.editor_index = None
        for value in self.editor_values.values():
            value.set("")
        for entry in self.editor_entries:
            entry.configure(state="disabled")
        self.editor_save.configure(state="disabled")
        self.editor_title.configure(text="Выберите срез в таблице и нажмите «Изменить выбранный срез».")
        self.inputs_notebook.select(self.input_list_tab)

    def load_scenario(self):
        if self.busy:
            return
        key = self._scenario_key()
        required = SCENARIOS[key]["faults"]
        if not required.issubset(self.nodes):
            remaining = [n for n in self.nodes if n not in required]
            self.nodes = tuple(sorted(required | set(remaining[:len(self.nodes) - len(required)])))
        try:
            rows = make_scenario(self.service.dataset, key, self.nodes)
        except ValueError as error:
            self._set_status(str(error), error=True)
            return
        self.rows = rows
        self._reset_editor()
        self._invalidate_result()
        self.render_inputs()
        self._update_summary()
        self._set_detail([
            ("Параметры узла\n\n", "accent"),
            ("Выберите узел на схеме или строку в таблице измерений.\n\n", None),
            ("Для каждого узла загружены три часовых среза. Текущий режим определяется по последнему срезу.\n\n", "muted"),
            ("Нажмите «Выполнить анализ».", None),
        ])
        self.notebook.select(self.tabs["current"])
        self._set_status(f"Загружено срезов: {len(self.rows)}. Сценарий: {SCENARIOS[key]['title']}.")

    def next_scenario(self):
        if not self.busy:
            index = (self.scenario_keys.index(self._scenario_key()) + 1) % len(self.scenario_keys)
            self.scenario.set(SCENARIOS[self.scenario_keys[index]]["title"])
            self.load_scenario()

    def render_current(self):
        self.current_tree.delete(*self.current_tree.get_children())
        rows = self.classified["current"] if self.classified else current_rows(self.rows)
        for row in rows:
            predicted, confidence = row.get("predicted"), row.get("confidence")
            values = (row["node_id"], row["timestamp"][11:16], f"{row['U_shin_kV']:.2f}", f"{row['I_vvod_A']:.1f}",
                      f"{row['3U0_kV']:.3f}", f"{row['3I0_A']:.2f}", f"{row['T_tr_C']:.1f}", f"{row['load_pct']:.1f}",
                      CLASSES.get(predicted, "Не определён"), f"{confidence:.1%}" if confidence is not None else (
                          "По сценарию" if predicted else "—"))
            self.current_tree.insert("", "end", iid=str(row["node_id"]), values=values,
                                     tags=(predicted,) if predicted else ())

    def render_inputs(self):
        self.input_tree.delete(*self.input_tree.get_children())
        for index, row in enumerate(self.rows):
            source = "Изменено вручную" if row.get("edited") else ("Аварийный пример" if row.get("injected_fault") else "Нормальный пример")
            self.input_tree.insert("", "end", iid=str(index), values=(
                row["node_id"], row["timestamp"], f"{row['U_shin_kV']:.2f}", f"{row['I_vvod_A']:.1f}",
                f"{row['3U0_kV']:.3f}", f"{row['3I0_A']:.2f}", f"{row['T_tr_C']:.1f}", f"{row['load_pct']:.1f}",
                row["source_row"], source), tags=("emergency",) if row.get("injected_fault") else ())

    def _set_detail(self, parts):
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        for text, tag in parts:
            self.detail.insert("end", text, tag or ())
        self.detail.configure(state="disabled")

    def _current_selected(self):
        selection = self.current_tree.selection()
        if selection:
            self.select_node(int(selection[0]))

    def select_node(self, node):
        self.graph.selected = node
        self.graph.redraw()
        parts = [(f"Узел {node}. {NODES[node].name}\n\n", "accent"),
                 (equipment_tuple(node) + "\n\n", "accent")]
        rows = self.classified["current"] if self.classified else current_rows(self.rows)
        row = next((r for r in rows if r["node_id"] == node), None)
        if row and row.get("predicted") == "emergency":
            parts.append(("Аварийный режим\n", "fault"))
            for finding in row["diagnostics"]:
                value = f"{finding['value']:.3g} {finding['unit']}" if finding["value"] is not None else ""
                parts.append((f"{finding['label']}: {value}\n", "fault" if finding["severity"] >= 8 else None))
                parts.append((f"{finding['description']}; {finding['rule']}\n", "muted"))
            parts.append(("\n", None))
        elif row:
            parts.append((f"Режим: {CLASSES.get(row.get('predicted'), 'не определён')}\n\n", None))
        else:
            parts.append(("Измерений в выбранном наборе нет.\n" + (
                "Узлы 26–28 отсутствуют в Класс_1.txt.\n" if node >= 26 else "") + "\n", "muted"))
        if row:
            parts.append((f"U = {row['U_shin_kV']:.2f} кВ; I = {row['I_vvod_A']:.1f} А\n"
                          f"P = {row['P_vvod_MW']:.2f} МВт; Q = {row['Q_vvod_MVAr']:.2f} МВАр\n"
                          f"cos φ = {row['cos_phi']:.3f}; f = {row['f_Hz']:.2f} Гц\n\n", None))
            parts.append((f"Время эмуляции: {row['timestamp']}\nСтрока файла: {row['source_row']}\n"
                          f"Исходное время: {row['source_timestamp']}", "muted"))
        self._set_detail(parts)

    def _set_busy(self, busy):
        self.busy = busy
        state = "disabled" if busy else "normal"
        for button in (self.run_button, self.next_button, self.nodes_button, self.export_button,
                       self.edit_button, self.history_button):
            button.configure(state=state)
        for entry in (self.nodes_entry, *self.weight_entries):
            entry.configure(state=state)
        for entry in self.editor_entries:
            entry.configure(state="normal" if self.editor_index is not None and not busy else "disabled")
        self.editor_save.configure(state="normal" if self.editor_index is not None and not busy else "disabled")
        self.scenario_combo.configure(state="disabled" if busy else "readonly")
        self.mode_combo.configure(state="disabled" if busy else "readonly")

    def start_analysis(self):
        if self.busy:
            return
        try:
            weights = tuple(w.get() for w in self.weights)
            if not all(math.isfinite(w) and w > 0 for w in weights):
                raise ValueError("Веса должны быть положительными конечными числами")
        except (ValueError, tk.TclError):
            self.notebook.select(self.tabs["settings"])
            self._set_status("Проверьте веса: нужны шесть положительных конечных чисел.", error=True)
            return
        self._invalidate_result()
        self._set_busy(True)
        self.notebook.select(self.tabs["current"])
        self.progress["value"] = 0
        self._set_status("Определение текущего режима…")
        rows, mode, scenario = deepcopy(self.rows), MODES[self.mode.get()], self._scenario_key()

        def work():
            try:
                output = self.service.run(rows, mode, scenario, weights=weights,
                                          progress=lambda stage, payload: self.events.put((stage, payload)))
                self.events.put(("done", output))
            except Exception as error:
                self.events.put(("error", error))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _display_classification(self):
        self.render_current()
        faults = self.classified["faults"]
        self.graph.set_state(faults=faults, monitored=self.nodes)
        self.graph_caption.configure(text="Аварийная схема: неисправные узлы изолированы" if faults else "Исходная схема")
        self.regime.set(f"Аварийный режим. Узлы: {', '.join(map(str, faults))}" if faults else (
            "Послеаварийный режим" if any(r["predicted"] == "post_emergency" for r in self.classified["current"]) else "Нормальный режим"))
        self.regime_label.configure(foreground=RED if faults else GREEN)
        if faults:
            self.select_node(faults[0])
        else:
            self._set_detail([("Аварий не обнаружено\n\n", "accent"),
                              ("В текущих срезах нет аварийного режима. Генетический алгоритм не запускается.", None)])

    def _drain_events(self):
        try:
            while True:
                stage, payload = self.events.get_nowait()
                if stage == "classified":
                    self.classified = payload
                    self._display_classification()
                elif stage == "genetic":
                    self.progress["value"] = payload["generation"]
                    self._set_status(f"Генетический алгоритм: поколение {payload['generation']}/{payload['total']}. "
                                     f"Допустимых схем: {payload['found']}.")
                elif stage == "done":
                    self.run_data = payload
                    self.classified = payload["result"]
                    self._set_busy(False)
                    self.progress["value"] = 75
                    self._render_alternatives()
                    self.refresh_history()
                    count = len(payload["alternatives"])
                    if count:
                        self.show_alternatives()
                    else:
                        self.notebook.select(self.tabs["current"])
                    self._set_status(f"Запуск №{payload['run_id']} сохранён. " + (
                        f"Найдено схем: {count}. Проверено вариантов: {payload['stats']['evaluated']}."
                        if count else payload["stats"]["reason"]))
                elif stage == "error":
                    self._set_busy(False)
                    self._set_status(f"Анализ не завершён: {payload}", error=True)
        except queue.Empty:
            pass
        self.after(80, self._drain_events)

    def edit_nodes(self):
        if self.busy:
            return
        try:
            nodes = tuple(int(part.strip()) for part in self.nodes_text.get().split(","))
            make_scenario(self.service.dataset, self._scenario_key(), nodes)
        except ValueError as error:
            self._set_status(f"Наблюдаемые узлы: {error}", error=True)
            return
        self.nodes = nodes
        self.load_scenario()
        self.notebook.select(self.tabs["inputs"])

    def edit_measurement(self):
        if self.busy:
            return
        if not self.input_tree.selection():
            self._set_status("Выберите строку исходных данных для редактирования.")
            return
        self.editor_index = int(self.input_tree.selection()[0])
        row = self.rows[self.editor_index]
        self.editor_title.configure(text=f"Узел {row['node_id']}; {row['timestamp']}; исходная строка {row['source_row']}.")
        for key, value in self.editor_values.items():
            value.set(repr(row[key]))
        for entry in self.editor_entries:
            entry.configure(state="normal")
        self.editor_save.configure(state="normal")
        self.notebook.select(self.tabs["inputs"])
        self.inputs_notebook.select(self.editor_tab)

    def save_measurement(self):
        if self.busy or self.editor_index is None:
            return
        try:
            values = {key: float(value.get().replace(",", ".")) for key, value in self.editor_values.items()}
            if not all(math.isfinite(value) for value in values.values()):
                raise ValueError("Все параметры должны быть конечными числами")
            if any(values[key] not in (0, 1) for key in BINARY):
                raise ValueError("Телесигнализация принимает только 0 или 1")
        except ValueError as error:
            self._set_status(f"Измерение не сохранено: {error}.", error=True)
            return
        index = self.editor_index
        self.rows[index].update(values)
        self.rows[index]["edited"] = True
        self._invalidate_result()
        self.render_inputs()
        self.input_tree.selection_set(str(index))
        self.input_tree.see(str(index))
        self.inputs_notebook.select(self.input_list_tab)
        self._set_status("Измерение сохранено. Выполните анализ заново. Для распознавания изменений выберите обученную модель.")

    def _switch_variant_view(self):
        self.variant_table_frame.pack_forget()
        self.variant_gallery_frame.pack_forget()
        frame = self.variant_table_frame if self.variant_view.get() == "Таблица критериев" else self.variant_gallery_frame
        frame.pack(fill="both", expand=True)

    def _render_alternatives(self):
        self.alternatives_tree.delete(*self.alternatives_tree.get_children())
        self.actions_tree.delete(*self.actions_tree.get_children())
        for child in self.gallery.winfo_children():
            child.destroy()
        self.mini_graphs = []
        alternatives = self.run_data["alternatives"] if self.run_data else []
        state = "normal" if alternatives else "disabled"
        for button in (self.choose_button, self.actions_button, self.action_choose_button):
            button.configure(state=state)
        self.actions_title.configure(text="Выберите вариант во вкладке «Варианты восстановления».")
        self.actions_metrics.configure(text="")
        self._set_chromosome("")
        if not alternatives:
            self.preview_rank = None
            self.alternatives_summary.configure(text=(self.run_data["stats"]["reason"] if self.run_data else "Выполните анализ для поиска схем восстановления."))
            return
        stats = self.run_data["stats"]
        self.alternatives_summary.configure(text=f"Запуск №{self.run_data['run_id']}. Схем: {len(alternatives)}. "
                                                 f"Поколений: {stats['generations']}. Проверено: {stats['evaluated']}. Сортировка по C*.")
        for rank, item in enumerate(alternatives, 1):
            self.alternatives_tree.insert("", "end", iid=str(rank), values=(
                rank, *(f"{value:.5f}" for value in item.criteria), f"{item.score:.6f}", item.switching_count,
                f"{len(item.restored)}/24", "Принят" if rank == self.selected_rank else ""),
                tags=("chosen",) if rank == self.selected_rank else ())
            group = ttk.LabelFrame(self.gallery, text=f"Вариант {rank}. C* = {item.score:.6f}", padding=5)
            group.grid(row=(rank - 1) // 3, column=(rank - 1) % 3, sticky="nsew", padx=3, pady=3)
            self.gallery.columnconfigure((rank - 1) % 3, weight=1, uniform="scheme")
            graph = NetworkCanvas(group, miniature=True, height=125, on_node=lambda node, r=rank: self.preview_alternative(r))
            graph.pack(fill="x")
            graph.set_state(closed=item.closed, faults=self.classified["faults"])
            self.mini_graphs.append(graph)
            label(group, "   ".join(f"c{i + 1}={item.criteria[i]:.4f}" for i in range(3)), size=8).pack(anchor="w")
            label(group, "   ".join(f"c{i + 1}={item.criteria[i]:.4f}" for i in range(3, 6)), size=8).pack(anchor="w")
            ttk.Button(group, text="Показать схему", command=lambda r=rank: self.preview_alternative(r)).pack(side="left", pady=(4, 0))
            ttk.Button(group, text="Переключения", command=lambda r=rank: self.show_actions(r)).pack(side="right", pady=(4, 0))
        self.preview_rank = None

    def _variant_selected(self):
        selection = self.alternatives_tree.selection()
        if selection:
            self.preview_alternative(int(selection[0]))

    def _alternative(self, rank):
        if not self.run_data or not 1 <= rank <= len(self.run_data["alternatives"]):
            return None
        return self.run_data["alternatives"][rank - 1]

    def preview_alternative(self, rank):
        item = self._alternative(rank)
        if item is None or self.busy:
            return
        self.preview_rank = rank
        self.graph.set_state(closed=item.closed, faults=self.classified["faults"], monitored=self.nodes)
        self.graph_caption.configure(text=f"Вариант {rank}. C* = {item.score:.6f}" + (". Принят" if rank == self.selected_rank else ". Просмотр"))
        if self.alternatives_tree.selection() != (str(rank),):
            self.alternatives_tree.selection_set(str(rank))
            self.alternatives_tree.see(str(rank))
        self._render_actions(rank)

    def show_fault_scheme(self):
        self.graph.set_state(faults=self.classified["faults"] if self.classified else (), monitored=self.nodes)
        self.graph_caption.configure(text="Схема до восстановления" if self.classified else "Исходная схема")

    def show_alternatives(self):
        self.notebook.select(self.tabs["alternatives"])

    def _set_chromosome(self, text):
        self.chromosome.configure(state="normal")
        self.chromosome.delete("1.0", "end")
        self.chromosome.insert("1.0", text)
        self.chromosome.configure(state="disabled")

    def _render_actions(self, rank):
        item = self._alternative(rank)
        if item is None:
            return
        self.actions_title.configure(text=f"Вариант {rank}. C* = {item.score:.6f}. Переключений: {item.switching_count}.")
        self.actions_metrics.configure(text=f"Umin = {item.min_voltage_kv:.3f} кВ; макс. загрузка = {item.max_loading_pct:.1f}%; "
                                           f"потери = {item.losses_mw:.5f} МВт. Обесточенные узлы: {', '.join(map(str, item.unpowered)) or 'нет'}.")
        self.actions_tree.delete(*self.actions_tree.get_children())
        for step, action in enumerate(item.actions, 1):
            self.actions_tree.insert("", "end", values=(step, action["action"], f"B{action['switch']}",
                                                        f"V{action['line']}", " — ".join(map(str, action["nodes"]))))
        self._set_chromosome("Состояния B1–B70 (1 — включён, 0 — отключён):\n" + ";".join(map(str, item.chromosome)))

    def show_actions(self, rank=None):
        rank = rank or self.preview_rank or 1
        if self._alternative(rank) is None:
            self._set_status("Сначала выполните анализ и выберите вариант восстановления.")
            return
        self.preview_alternative(rank)
        self.notebook.select(self.tabs["actions"])

    def choose_current_alternative(self):
        if self.preview_rank is None:
            self._set_status("Выберите вариант в таблице или среди схем восстановления.")
            return
        self.choose_alternative(self.preview_rank)

    def choose_alternative(self, rank):
        if self.busy or self._alternative(rank) is None:
            return
        self.service.storage.select_alternative(self.run_data["run_id"], rank)
        self.selected_rank = rank
        for iid in self.alternatives_tree.get_children():
            chosen = int(iid) == rank
            self.alternatives_tree.set(iid, "chosen", "Принят" if chosen else "")
            self.alternatives_tree.item(iid, tags=("chosen",) if chosen else ())
        self.preview_alternative(rank)
        self.refresh_history()
        self._set_status(f"Запуск №{self.run_data['run_id']}: принят вариант {rank}. Рекомендация сохранена в журнале.")

    def refresh_history(self):
        self.history_tree.delete(*self.history_tree.get_children())
        for run in self.service.storage.history():
            self.history_tree.insert("", "end", iid=str(run["id"]), values=(
                run["id"], run["created_at"][:19].replace("T", " "),
                SCENARIOS.get(run["scenario"], {}).get("title", run["scenario"]),
                {"demo": "Заданный сбой", "lightgbm": "LightGBM", "random_forest": "Случайный лес"}.get(run["mode"], run["mode"]),
                ", ".join(map(str, json.loads(run["faults"]))) or "Нет", run["alternatives_count"], run["selected_rank"] or "—"))

    def open_history(self):
        if self.busy or not self.history_tree.selection():
            return
        run_id = int(self.history_tree.selection()[0])
        try:
            run, rows, alternatives = self.service.storage.load_run(run_id)
            result = {"rows": rows, "current": current_rows(rows), "faults": json.loads(run["faults"]),
                      "scenario": run["scenario"], "mode": run["mode"], "dataset_sha256": run["dataset_sha256"]}
            self.run_data = {"run_id": run_id, "result": result,
                             "alternatives": [Alternative(**item) for item in alternatives], "stats": json.loads(run["stats"])}
            self.classified, self.rows = result, rows
            self.nodes = tuple(sorted({r["node_id"] for r in rows}))
            if run["scenario"] in SCENARIOS:
                self.scenario.set(SCENARIOS[run["scenario"]]["title"])
            self.mode.set(next(key for key, value in MODES.items() if value == run["mode"]))
            for value, saved in zip(self.weights, self.run_data["stats"].get("weights", [1] * 6)):
                value.set(saved)
            self._reset_editor()
            self.render_inputs()
            self._update_summary()
            self._display_classification()
            self.selected_rank = run["selected_rank"]
            self._render_alternatives()
            if self.selected_rank:
                self.preview_alternative(self.selected_rank)
            if alternatives:
                self.show_alternatives()
            else:
                self.notebook.select(self.tabs["current"])
            self._set_status(f"Открыт сохранённый запуск №{run_id}.")
        except (ValueError, KeyError) as error:
            self._set_status(f"Не удалось открыть запуск: {error}", error=True)

    def export_report(self, destination=None):
        if not self.run_data:
            self._set_status("Для экспорта выполните анализ или откройте запуск из журнала.")
            return
        destination = Path(destination) if destination is not None else (
            ROOT / "reports" / f"irpss_run_{self.run_data['run_id']}.{self.export_format.get().lower()}")
        try:
            destination.parent.mkdir(exist_ok=True, parents=True)
            if destination.suffix.lower() == ".csv":
                with destination.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.writer(handle, delimiter=";")
                    writer.writerow(["rank", "c1", "c2", "c3", "c4", "c5", "c6", "C_star", "switching_count", "losses_MW", "min_U_kV", "max_loading_pct"])
                    for rank, item in enumerate(self.run_data["alternatives"], 1):
                        writer.writerow([rank, *item.criteria, item.score, item.switching_count, item.losses_mw,
                                         item.min_voltage_kv, item.max_loading_pct])
            else:
                report = {**self.run_data, "alternatives": [a.to_dict() for a in self.run_data["alternatives"]],
                          "selected_rank": self.selected_rank, "notice": "Прототип; электрические параметры сети заданы для эмуляции"}
                destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            self._set_status(f"Отчёт сохранён: {destination}")
        except OSError as error:
            self._set_status(f"Отчёт не сохранён: {error}", error=True)
