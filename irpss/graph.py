"""Масштабируемая интерактивная схема из презентации."""
import tkinter as tk

from .network import BASE_CLOSED, LINES, NODES, SOURCES
from .optimizer import analyze_topology

BG = "#ffffff"
TEXT = "#202020"
MUTED = "#626970"
GREEN = "#2d6c48"
RED = "#b1262d"
BLUE = "#285f90"
AMBER = "#8c641b"


class NetworkCanvas(tk.Canvas):
    def __init__(self, parent, *, on_node=None, miniature=False, **kwargs):
        super().__init__(parent, background=BG, highlightthickness=0, **kwargs)
        self.on_node = on_node
        self.miniature = miniature
        self.closed = BASE_CLOSED
        self.faults = set()
        self.monitored = set()
        self.selected = None
        self.show_line_ids = False
        self.bind("<Configure>", lambda event: self.redraw())
        self.bind("<Button-1>", self.click)

    def set_state(self, *, closed=None, faults=(), monitored=(), selected=None):
        self.faults = set(faults)
        self.closed = (frozenset(i for i in BASE_CLOSED if LINES[i].a not in self.faults
                                 and LINES[i].b not in self.faults)
                       if closed is None else frozenset(closed))
        self.monitored = set(monitored)
        self.selected = selected
        self.redraw()

    def coords_for(self, node):
        width, height = max(100, self.winfo_width()), max(100, self.winfo_height())
        padding = 12 if self.miniature else 26
        return (padding + NODES[node].x * (width - 2 * padding),
                padding + NODES[node].y * (height - 2 * padding))

    def redraw(self):
        self.delete("all")
        if self.winfo_width() < 30:
            return
        radius = (8 if self.miniature else 15)
        topology = analyze_topology(self.closed, self.faults)
        powered = topology["powered"] if topology else set()
        for line in LINES.values():
            x1, y1 = self.coords_for(line.a)
            x2, y2 = self.coords_for(line.b)
            fault_line = line.a in self.faults or line.b in self.faults
            active = line.id in self.closed
            color = RED if fault_line else (BLUE if active and line.id not in BASE_CLOSED else (
                "#53616c" if active else "#b8bfc5"))
            dash = () if active and not fault_line else (3, 4)
            # Длинные межфидерные связи обходят узлы справа.
            if line.id in (41, 42):
                offset = 12 if self.miniature else 24
                right = max(x1, x2) + offset + (7 if line.id == 41 else 0)
                self.create_line(x1, y1, right, y1, right, y2, x2, y2,
                                 fill=color, width=1 if self.miniature else 2, dash=dash)
            else:
                self.create_line(x1, y1, x2, y2, fill=color,
                                 width=(1.3 if self.miniature else 2.2), dash=dash)
            if self.show_line_ids and not self.miniature:
                self.create_text((x1 + x2) / 2, (y1 + y2) / 2 - 9,
                                 text=f"V{line.id}", fill=MUTED, font=("Segoe UI", 7))
        for node in sorted(NODES):
            x, y = self.coords_for(node)
            fill = BG if node in powered else "#e5e7e9"
            outline = "#53616c" if node in powered else "#a4abb1"
            if node in SOURCES:
                fill, outline = "#deebf5", BLUE
            elif node in (3, 4):
                fill, outline = "#f7edce", AMBER
            if node in self.faults:
                fill, outline = "#f8d7da", RED
                self.create_oval(x - radius - 5, y - radius - 5, x + radius + 5, y + radius + 5,
                                 outline=RED, width=1)
            elif node in self.monitored and not self.miniature:
                self.create_oval(x - radius - 4, y - radius - 4, x + radius + 4, y + radius + 4,
                                 outline="#adb9c4", width=1)
            if node == self.selected:
                self.create_oval(x - radius - 7, y - radius - 7, x + radius + 7, y + radius + 7,
                                 outline=BLUE, width=1)
            self.create_oval(x - radius, y - radius, x + radius, y + radius,
                             fill=fill, outline=outline, width=1.5)
            self.create_text(x, y, text=str(node), fill=TEXT,
                             font=("Segoe UI", 7 if self.miniature else 10, "bold"))
        if not self.miniature:
            self.create_text(12, 8, anchor="nw", text="ПС «Р» — РП-3 — трансформаторные подстанции",
                             fill=MUTED, font=("Segoe UI", 8))

    def click(self, event):
        if self.on_node is None:
            return
        for node in NODES:
            x, y = self.coords_for(node)
            if (event.x - x) ** 2 + (event.y - y) ** 2 < 26 ** 2:
                self.on_node(node)
                return
