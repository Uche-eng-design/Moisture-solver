#!/usr/bin/env python3
"""Expanded workbench entry point for the foundry analysis project.

The original V1 vent/cast screens are retained. Additional tabs expose the
geometry, material-property, solver-availability, and optional AI services.
"""

from __future__ import annotations

import json
import math
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path

from vent_efficiency_gui import VentApp, BG, ENTRY_BG, INK
from foundry_app.geometry import (
    CavitySpec, CylindricalLadleSpec, Dimensions3D, check_cavity_enclosure,
    write_openscad_ladle, write_openscad_mould,
)
from foundry_app.materials import ALLOY_CP_LIBRARY, ThermalProperties
from foundry_app.solver_adapters import fluent_status, openfoam_status, discover_inspire_cast
from foundry_app.ai_review import load_evidence_pack, review_with_openai, review_with_anthropic
from foundry_app.cast_materials import discover_cast_material_libraries, read_cast_sand_materials, interpolate
from foundry_app.ui import GlowButton


class FoundryWorkbench(VentApp):
    APP_VERSION = "3.9.56-dev"
    APP_TITLE = "Foundry Analysis Workbench"

    def __init__(self):
        super().__init__()
        self._scrollable_canvases = []
        self.title("Foundry Analysis Workbench 3.9.56")
        self.geometry("1280x900")
        self._build_geometry_tab()
        self._build_materials_tab()
        self._build_phase_tab()
        self._build_moisture_tab()
        self._load_cast_sand_properties()
        self._build_integrations_tab()
        self._build_ai_tab()
        self._add_cast_region_export()
        self.tabs.add(self.geometry_tab, text="  Geometry  ")
        self.tabs.add(self.materials_tab, text="  Materials  ")
        self.tabs.add(self.phase_tab, text="  Heat Balance  ")
        self.tabs.add(self.moisture_tab, text="  Moisture Lab  ")
        self.tabs.add(self.integrations_tab, text="  Integrations  ")
        self.tabs.add(self.ai_tab, text="  AI Review  ")
        self.start_tab = ttk.Frame(self.tabs)
        self._build_start_tab()
        self.tabs.insert(0, self.start_tab, text="  Start Here  ")
        self.tabs.tab(self.inputs_tab, text="  Vent Setup  ")
        self.tabs.tab(self.results_tab, text="  Vent Results  ")
        self.tabs.select(self.start_tab)
        self.bind_all("<MouseWheel>", self._scroll_active_panel, add="+")
        self.bind_all("<Button-4>", self._scroll_active_panel, add="+")
        self.bind_all("<Button-5>", self._scroll_active_panel, add="+")
        self.bind_all("<F1>", self._show_context_help)
        self.tabs.bind("<<NotebookTabChanged>>", lambda _event: self._refresh_path_progress(), add="+")

    def _make_scrollable_content(self, parent, padding=18):
        shell = ttk.Frame(parent)
        shell.pack(fill="both", expand=True)
        canvas = tk.Canvas(shell, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        content = ttk.Frame(canvas, padding=padding)
        window = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        self._scrollable_canvases.append(canvas)
        return canvas, content

    def _scroll_active_panel(self, event):
        # Let multiline editors handle their own wheel scrolling.
        if isinstance(event.widget, tk.Text):
            return None
        widget_path = str(event.widget)
        canvas = next((item for item in reversed(self._scrollable_canvases)
                       if widget_path == str(item) or widget_path.startswith(str(item) + ".")), None)
        if canvas is None:
            return None
        if getattr(event, "num", None) == 4:
            units = -1
        elif getattr(event, "num", None) == 5:
            units = 1
        else:
            delta = getattr(event, "delta", 0)
            units = int(-delta / 120) or (-1 if delta > 0 else 1)
        canvas.yview_scroll(units, "units")
        return "break"

    def _build_start_tab(self):
        self.start_canvas, self.start_content = self._make_scrollable_content(self.start_tab, padding=24)
        welcome = ttk.Frame(self.start_content, style="Hero.TFrame", padding=(22, 20))
        welcome.pack(fill="x", pady=(0, 16))
        ttk.Label(welcome, text="Welcome to the Foundry Workbench", style="HeroTitle.TLabel").pack(anchor="w")
        ttk.Label(
            welcome,
            text="Choose what you are here to do. I’ll take you to the right screen and explain what each step needs.",
            style="HeroSub.TLabel", wraplength=1040, justify="left",
        ).pack(anchor="w", pady=(7, 0))

        progress_card = ttk.Frame(self.start_content, style="Card.TFrame", padding=16)
        progress_card.pack(fill="x", pady=(0, 14))
        progress_head = ttk.Frame(progress_card, style="Card.TFrame")
        progress_head.pack(fill="x")
        ttk.Label(progress_head, text="Your thermal and moisture check", style="Section.TLabel").pack(side="left")
        self.path_count_var = tk.StringVar(value="0 of 3 steps")
        ttk.Label(progress_head, textvariable=self.path_count_var, style="Sub.TLabel").pack(side="right")
        self.path_progress = ttk.Progressbar(progress_card, maximum=3, mode="determinate", length=480)
        self.path_progress.pack(fill="x", pady=(10, 8))
        self.path_step_vars = []
        path_steps = ttk.Frame(progress_card, style="Card.TFrame")
        path_steps.pack(fill="x", pady=(1, 6))
        for column, label in enumerate(("Bring in Cast temperatures", "Check sand properties", "Run and review the moisture model")):
            variable = tk.StringVar(value=f"○  {label}")
            self.path_step_vars.append(variable)
            ttk.Label(path_steps, textvariable=variable, style="PathTodo.TLabel", wraplength=280).grid(row=0, column=column, sticky="w", padx=(0, 18), pady=3)
            path_steps.columnconfigure(column, weight=1)
        self.path_hint_var = tk.StringVar(value="A few small steps make a useful first review.")
        ttk.Label(progress_card, textvariable=self.path_hint_var, style="Sub.TLabel", wraplength=1000).pack(anchor="w")

        ttk.Label(self.start_content, text="Pick a task to get started", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        cards = ttk.Frame(self.start_content)
        cards.pack(fill="x")
        workflows = [
            ("Estimate vent capacity", "Check vent capacity from your casting and vent measurements. A good first task.", self.inputs_tab, "Start a vent estimate"),
            ("Use Cast temperatures", "Import a history, then check its time range, units and coverage before analysis.", self.cast_tab, "Open Cast data"),
            ("Check mould dimensions", "Review stock, cavity and clearances. Geometry checks are advisory.", self.geometry_tab, "Check dimensions"),
            ("Set up sand properties", "Cast library values load automatically. Add your measured batch values whenever you have them.", self.materials_tab, "Review sand properties"),
        ]
        for index, (title, description, target, button_text) in enumerate(workflows):
            row, column = divmod(index, 2)
            card = ttk.Frame(cards, style="Card.TFrame", padding=14)
            card.grid(row=row, column=column, sticky="nsew", padx=(0 if column == 0 else 8, 0), pady=(0, 10))
            ttk.Label(card, text=title, style="Section.TLabel").pack(anchor="w")
            ttk.Label(card, text=description, style="Sub.TLabel", wraplength=440, justify="left").pack(anchor="w", pady=(7, 10))
            GlowButton(card, text=button_text, command=lambda page=target: self._open_tab(page)).pack(anchor="w")
            cards.columnconfigure(column, weight=1)

        guide = ttk.Frame(self.start_content, style="Card.TFrame", padding=16)
        guide.pack(fill="x", pady=(2, 10))
        ttk.Label(guide, text="New to the app? Start with real process values", style="Section.TLabel").pack(anchor="w", pady=(0, 7))
        ttk.Label(
            guide,
            text="Use the units shown beside each field. Select Calculate when the required values are ready, then read the result notes and assumptions before using the estimate. You can save the project at any point.",
            style="Sub.TLabel", wraplength=1040, justify="left",
        ).pack(anchor="w")

        self.advanced_toggle = GlowButton(self.start_content, text="Show advanced and research tools", command=self._toggle_advanced_tools)
        self.advanced_toggle.pack(anchor="w", pady=(0, 8))
        advanced = ttk.Frame(self.start_content, style="Card.TFrame", padding=16)
        self.advanced_tools_panel = advanced
        ttk.Label(advanced, text="Advanced and research tools", style="Section.TLabel").pack(anchor="w", pady=(0, 7))
        ttk.Label(
            advanced,
            text="Heat Balance needs regional temperature and heat-flux data. Moisture Lab is an experimental research model and is not validated for engineering predictions. Integrations and AI Review are optional. Use F1 on any screen for a short guide.",
            style="Sub.TLabel", wraplength=1040, justify="left",
        ).pack(anchor="w")
        actions = ttk.Frame(advanced)
        actions.pack(anchor="w", pady=(10, 0))
        for text, page in (("Heat Balance", self.phase_tab), ("Moisture Lab", self.moisture_tab), ("Integrations", self.integrations_tab), ("AI Review", self.ai_tab)):
            GlowButton(actions, text=text, command=lambda target=page: self._open_tab(target)).pack(side="left", padx=(0, 8))
        self._refresh_path_progress()

    def _toggle_advanced_tools(self):
        if self.advanced_tools_panel.winfo_manager():
            self.advanced_tools_panel.pack_forget()
            self.advanced_toggle.configure(text="Show advanced and research tools")
        else:
            self.advanced_tools_panel.pack(fill="x", pady=(0, 8))
            self.advanced_toggle.configure(text="Hide advanced and research tools")

    def _refresh_path_progress(self):
        if not hasattr(self, "path_count_var"):
            return
        cast = getattr(self, "cast_data", None)
        has_cast = bool(cast and getattr(cast, "samples", None))
        has_material = bool(hasattr(self, "mat_vars") and all(self.mat_vars.get(k) and self.mat_vars[k].get().strip() for k in ("rho", "cp", "k")))
        has_result = bool(getattr(self, "_moisture_result", None) or getattr(self, "_moisture3d_result", None))
        done = sum((has_cast, has_material, has_result))
        self.path_count_var.set(f"{done} of 3 steps")
        self._animate_path_progress(done)
        for variable, complete, label in zip(
            getattr(self, "path_step_vars", []),
            (has_cast, has_material, has_result),
            ("Bring in Cast temperatures", "Check sand properties", "Run and review the moisture model"),
        ):
            variable.set(("✓" if complete else "○") + "  " + label)
        if done == 3:
            self.path_hint_var.set("Nice work. Your thermal setup is ready, and you have a moisture-model result to review.")
        else:
            next_step = ("Import a Cast temperature history" if not has_cast else
                         "Load a sand record from Inspire Cast or enter measured properties" if not has_material else
                         "Run the moisture model and review its assumptions")
            self.path_hint_var.set(f"Next small step: {next_step}. No streaks or deadlines; this is just a guide through the first review.")

    def _animate_path_progress(self, target):
        if getattr(self, "_path_progress_job", None) is not None:
            try:
                self.after_cancel(self._path_progress_job)
            except tk.TclError:
                pass
            self._path_progress_job = None
        current = float(self.path_progress["value"])
        if abs(current-target) < 0.01:
            self.path_progress.configure(value=target)
            return
        current += 0.14 if target > current else -0.14
        current = min(target, current) if target > float(self.path_progress["value"]) else max(target, current)
        self.path_progress.configure(value=current)
        if abs(current-target) >= 0.01:
            self._path_progress_job = self.after(14, lambda: self._animate_path_progress(target))
        else:
            self._path_progress_job = None
    def _open_tab(self, page):
        self.tabs.select(page)

    def _show_context_help(self, _event=None):
        labels = {
            "Start Here": "Choose the task you want to complete. The vent workflow is the general starting point. Advanced research tools have separate input requirements and limitations.",
            "Vent Setup": "Replace the example values with your measured process data. Units appear beside each field. Scroll down for vent groups and remaining inputs. Then use Calculate efficiency and review Vent Results.",
            "Vent Results": "Review the calculated screening metrics and the written breakdown. Read warnings and assumptions before using the estimate. Export calculation report saves a record of this run.",
            "Cast Data": "Import supported CSV/TXT temperature histories or prepared HyperView nodal CSV. Check units, time range, component identity, and coverage notes. Binary H3D files are not imported directly.",
            "Geometry": "Enter mould stock and cavity dimensions in millimetres. Geometry checks are advisory; inspect generated or imported CAD in your CAD tool before use.",
            "Materials": "Enter measured material properties where possible. The source and method fields help you track where each value came from.",
            "Heat Balance": "This estimate requires regional temperature and heat-flux histories with the stated CSV columns. Temperature-only Cast data is not enough to calculate heat flow.",
            "Moisture Lab": "This experimental transport model requires temperature histories and sand properties. It is not calibrated or validated for production decisions; read the model limitations before running it.",
            "Integrations": "These are optional connections and export helpers. They do not automatically launch, solve, or validate an external casting or CFD model.",
            "AI Review": "AI output is a review aid, not a defect verdict. Review the source data and confirm every suggested mechanism. Credentials are read from environment variables.",
        }
        current = self.tabs.tab(self.tabs.select(), "text").strip()
        messagebox.showinfo(f"Help — {current}", labels.get(current, "Use the on-screen notes to check required input files, units, and model limitations."), parent=self)
        return "break"

    def _label_entry(self, parent, label, default, row, unit=""):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=5)
        value = tk.StringVar(value=str(default))
        entry = ttk.Entry(parent, textvariable=value, width=18)
        entry.grid(row=row, column=1, sticky="ew", pady=5)
        if unit:
            ttk.Label(parent, text=unit, style="Sub.TLabel").grid(row=row, column=2, sticky="w", padx=(8, 0))
        return value

    def _build_geometry_tab(self):
        self.geometry_tab = ttk.Frame(self.tabs, padding=18)
        ttk.Label(self.geometry_tab, text="Parametric mould and cavity", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self.geometry_tab, text="Dimensions are entered in mm. Clearances are measured from the mould's lower X/Y/Z faces.", style="Sub.TLabel").pack(anchor="w", pady=(4, 12))
        form = ttk.Frame(self.geometry_tab, style="Card.TFrame", padding=16); form.pack(anchor="nw", fill="x")
        self.geo_vars = {}
        fields = [
            ("mould_x", "Mould length X", 500), ("mould_y", "Mould width Y", 400), ("mould_z", "Mould height Z", 300),
            ("cavity_x", "Cavity size X", 100), ("cavity_y", "Cavity size Y", 100), ("cavity_z", "Cavity height Z", 80),
            ("offset_x", "Cavity X offset from mould", "auto-centre"), ("offset_y", "Cavity Y offset from mould", "auto-centre"), ("bottom", "Cavity bottom clearance", 30),
        ]
        for row, (key, label, default) in enumerate(fields):
            self.geo_vars[key] = self._label_entry(form, label, default, row, "mm")
        ttk.Label(form, text="Cavity shape").grid(row=9, column=0, sticky="w", padx=(0, 8), pady=5)
        self.geo_vars["cavity_shape"] = tk.StringVar(value="box")
        ttk.Combobox(form, textvariable=self.geo_vars["cavity_shape"], values=("box", "cylinder", "sphere"),
                     state="readonly", width=16).grid(row=9, column=1, sticky="ew", pady=5)
        ttk.Label(form, text="Cavity cylinder axis").grid(row=10, column=0, sticky="w", padx=(0, 8), pady=5)
        self.geo_vars["cavity_axis"] = tk.StringVar(value="z")
        ttk.Combobox(form, textvariable=self.geo_vars["cavity_axis"], values=("x", "y", "z"),
                     state="readonly", width=16).grid(row=10, column=1, sticky="ew", pady=5)
        self.geometry_report = tk.Text(self.geometry_tab, height=7, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.geometry_report.pack(fill="x", pady=12)
        actions = ttk.Frame(self.geometry_tab); actions.pack(anchor="w")
        GlowButton(actions, text="Check dimensions and clearances", command=self._check_geometry).pack(side="left", padx=(0, 8))
        GlowButton(actions, text="Generate OpenSCAD mould…", command=self._generate_geometry).pack(side="left")
        GlowButton(actions, text="Compare mould STEP envelope…", command=self._compare_mould_step).pack(side="left", padx=(8, 0))
        ttk.Label(self.geometry_tab, text="Mould generator: rectangular stock with box, aligned cylindrical, or spherical cavity. STEP comparison remains an advisory bounding-envelope check.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(14, 8))
        ttk.Label(self.geometry_tab, text="Cylindrical ladle check and simple model", style="Section.TLabel").pack(anchor="w", pady=(4, 4))
        ladle_card = ttk.Frame(self.geometry_tab, style="Card.TFrame", padding=14)
        ladle_card.pack(anchor="nw", fill="x")
        self.ladle_vars = {}
        for row, (key, label, default, unit) in enumerate([
            ("outer_d", "Ladle outer diameter", "", "mm"),
            ("height", "Overall ladle height", "", "mm"),
            ("side_lining", "Side lining thickness", "", "mm"),
            ("bottom_lining", "Bottom lining thickness", "", "mm"),
        ]):
            self.ladle_vars[key] = self._label_entry(ladle_card, label, default, row, unit)
        ladle_actions = ttk.Frame(self.geometry_tab)
        ladle_actions.pack(anchor="w", pady=8)
        GlowButton(ladle_actions, text="Check capacity and inner dimensions", command=self._check_ladle).pack(side="left", padx=(0, 8))
        GlowButton(ladle_actions, text="Generate OpenSCAD ladle…", command=self._generate_ladle).pack(side="left")
        GlowButton(ladle_actions, text="Compare with ladle STEP…", command=self._compare_ladle_step).pack(side="left", padx=(8, 0))
        self.ladle_report = tk.Text(self.geometry_tab, height=4, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.ladle_report.pack(fill="x")
        ttk.Label(self.geometry_tab, text="This shape is an open-top cylinder with uniform lining; it excludes a spout, lip, handle, wall taper and local wear. Compare the generated shape with the actual ladle or its STEP model before using it in a simulation.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(8, 0))

    def _geometry_values(self):
        vals = {key: value.get().strip() for key, value in self.geo_vars.items()}
        def number(key):
            return float(vals[key]) * 1e-3
        mould = Dimensions3D(number("mould_x"), number("mould_y"), number("mould_z"))
        cavity = Dimensions3D(number("cavity_x"), number("cavity_y"), number("cavity_z"))
        ox = None if vals["offset_x"].lower() in {"", "auto", "auto-centre", "center", "centre"} else number("offset_x")
        oy = None if vals["offset_y"].lower() in {"", "auto", "auto-centre", "center", "centre"} else number("offset_y")
        return mould, cavity, ox, oy, number("bottom")

    def _check_geometry(self):
        try:
            mould, cavity, ox, oy, bottom = self._geometry_values()
            check = check_cavity_enclosure(mould, cavity, cavity_offset_x_m=ox, cavity_offset_y_m=oy, cavity_bottom_m=bottom)
            shape = self.geo_vars["cavity_shape"].get()
            axis = self.geo_vars["cavity_axis"].get()
            cavity_volume = CavitySpec(shape, cavity, axis).volume_m3()
            self.geometry_report.delete("1.0", "end")
            axis_text = f"; cylinder axis: {axis}" if shape == "cylinder" else ""
            self.geometry_report.insert("1.0", f"Geometry check: ENCLOSED\n"
                f"Cavity shape: {shape}{axis_text}\n"
                f"Cavity geometric volume: {cavity_volume:.6g} m³\n"
                f"Minimum X-side clearance: {check.side_clearance_x_m*1000:.3f} mm\n"
                f"Minimum Y-side clearance: {check.side_clearance_y_m*1000:.3f} mm\n"
                f"Bottom clearance: {check.bottom_clearance_m*1000:.3f} mm\n"
                f"Top clearance: {check.top_clearance_m*1000:.3f} mm\n"
                "Check the drawing orientation and dimensions against the real mould.")
        except (ValueError, TypeError) as exc:
            self.geometry_report.delete("1.0", "end")
            self.geometry_report.insert("1.0", f"GEOMETRY ERROR\n{exc}")

    def _generate_geometry(self):
        try:
            mould, cavity, ox, oy, bottom = self._geometry_values()
            check_cavity_enclosure(mould, cavity, cavity_offset_x_m=ox, cavity_offset_y_m=oy, cavity_bottom_m=bottom)
            path = filedialog.asksaveasfilename(defaultextension=".scad", filetypes=[("OpenSCAD model", "*.scad")], initialfile="mould_block.scad")
            if not path: return
            write_openscad_mould(path, mould, cavity, cavity_bottom_m=bottom, cavity_offset_x_m=ox,
                                 cavity_offset_y_m=oy, cavity_shape=self.geo_vars["cavity_shape"].get(),
                                 cavity_axis=self.geo_vars["cavity_axis"].get())
            messagebox.showinfo("Geometry written", f"Editable OpenSCAD geometry saved to:\n{path}\n\nReview it before use; no mesh has been generated.", parent=self)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Could not generate geometry", str(exc), parent=self)

    def _compare_mould_step(self):
        path=filedialog.askopenfilename(title="Choose mould STEP model",filetypes=[("STEP models","*.step *.stp"),("All files","*.*")])
        if not path:return
        try:
            mould,_,_,_,_=self._geometry_values()
            from step_geometry import inspect_step
            result=inspect_step(path)
            overall=result["overall"]
            source_dims=(float(overall["x"]),float(overall["y"]),float(overall["z"]))
            target=(mould.x_m*1000,mould.y_m*1000,mould.z_m*1000)
            import itertools
            options=[]
            for perm in itertools.permutations(range(3)):
                dims=tuple(source_dims[i] for i in perm)
                rel=sum(abs(a-b)/max(b,1e-9) for a,b in zip(dims,target))
                options.append((rel,perm,dims))
            _,perm,best=min(options,key=lambda item:item[0])
            axes="XYZ"
            mapping=" / ".join(f"model {axis} ← STEP {axes[src]}" for axis,src in zip(axes,perm))
            lines=[f"STEP file: {Path(path).name}",f"STEP overall envelope: {source_dims[0]:.3f} × {source_dims[1]:.3f} × {source_dims[2]:.3f} mm",f"Entered mould stock: {target[0]:.3f} × {target[1]:.3f} × {target[2]:.3f} mm",f"Closest axis permutation: {mapping}","Per-axis differences for that permutation:"]
            lines.extend(f"{axis}: {actual-target[i]:+.3f} mm ({(actual-target[i])/target[i]*100:+.2f}%)" for i,(axis,actual) in enumerate(zip(axes,best)))
            lines.append(f"STEP solids: {result.get('solid_count','unknown')}. Envelope matching is not solid selection or geometry validation; inspect units, orientation, stock components and clearances in CAD.")
            self.geometry_report.delete("1.0","end");self.geometry_report.insert("1.0","\n".join(lines))
        except (OSError,RuntimeError,ValueError,TypeError,KeyError) as exc:
            messagebox.showerror("Could not compare mould STEP",str(exc),parent=self)

    def _ladle_spec(self):
        v = {key: var.get().strip() for key, var in self.ladle_vars.items()}
        return CylindricalLadleSpec(
            outer_diameter_m=float(v["outer_d"]) / 1000,
            overall_height_m=float(v["height"]) / 1000,
            side_lining_thickness_m=float(v["side_lining"]) / 1000,
            bottom_lining_thickness_m=float(v["bottom_lining"]) / 1000,
        )

    def _check_ladle(self):
        try:
            spec = self._ladle_spec()
            spec.validate()
            self.ladle_report.delete("1.0", "end")
            self.ladle_report.insert("1.0", f"Internal diameter: {spec.inner_diameter_m*1000:.3f} mm\n"
                f"Usable depth: {spec.usable_depth_m*1000:.3f} mm\n"
                f"Nominal geometric capacity: {spec.nominal_capacity_m3*1000:.3f} L (cylindrical brim-full volume; practical fill limit is lower).\n"
                "Compare these dimensions and the generated shape with the real ladle drawing or STEP geometry.")
        except (ValueError, TypeError) as exc:
            self.ladle_report.delete("1.0", "end")
            self.ladle_report.insert("1.0", f"LADLE INPUT ERROR\n{exc}")

    def _compare_ladle_step(self):
        path=filedialog.askopenfilename(title="Choose ladle STEP model",filetypes=[("STEP models","*.step *.stp"),("All files","*.*")])
        if not path:return
        try:
            spec=self._ladle_spec()
            from step_geometry import inspect_step
            result=inspect_step(path)
            candidates=result.get("vertical_cylinders",[])
            if not candidates:
                raise ValueError("No vertical cylindrical surfaces were detected. Use the STEP bounds/components and inspect the model manually; non-cylindrical or tapered ladles are not matched by this comparison.")
            target_d=spec.outer_diameter_m*1000
            target_h=spec.overall_height_m*1000
            ranked=sorted(candidates,key=lambda c: abs(c["diameter_mm"]-target_d)/max(target_d,1e-9)+abs(c["height_mm"]-target_h)/max(target_h,1e-9))
            lines=[f"STEP file: {Path(path).name}",f"Detected {len(candidates)} vertical-cylinder candidate group(s).",f"Entered outer dimensions: diameter {target_d:.3f} mm; height {target_h:.3f} mm.","Candidates (compare manually; candidate geometry may be a cavity or unrelated feature):"]
            for i,c in enumerate(ranked[:8],1):
                dd=c["diameter_mm"]-target_d; dh=c["height_mm"]-target_h
                lines.append(f"{i}. Ø {c['diameter_mm']:.3f} mm ({dd:+.3f}); height {c['height_mm']:.3f} mm ({dh:+.3f}); count {c['count']}")
            lines.append("This is a bounding-surface candidate ranking, not automatic ladle recognition. Verify the correct solid, units, lining, taper, spout and orientation in CAD before use.")
            self.ladle_report.delete("1.0","end");self.ladle_report.insert("1.0","\n".join(lines))
        except (OSError,RuntimeError,ValueError,TypeError,KeyError) as exc:
            messagebox.showerror("Could not compare ladle STEP",str(exc),parent=self)

    def _generate_ladle(self):
        try:
            spec = self._ladle_spec()
            spec.validate()
            path = filedialog.asksaveasfilename(defaultextension=".scad", initialfile="cylindrical_ladle.scad", filetypes=[("OpenSCAD model", "*.scad")])
            if not path:
                return
            write_openscad_ladle(path, spec)
            messagebox.showinfo("Ladle geometry written", f"Saved simplified cylindrical ladle geometry to:\n{path}\n\nOpen it in OpenSCAD and compare it against the actual ladle before use.", parent=self)
        except (ValueError, OSError) as exc:
            messagebox.showerror("Could not generate ladle geometry", str(exc), parent=self)

    def _build_materials_tab(self):
        self.materials_tab = ttk.Frame(self.tabs, padding=18)
        ttk.Label(self.materials_tab, text="Material thermal properties", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self.materials_tab, text="Load the sand record shipped with Inspire Cast, then replace it with measured batch data when available. The database is a starting estimate for the selected sand type, not a measurement of your prepared mould.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(4, 12))
        cast_materials = ttk.Frame(self.materials_tab, style="Card.TFrame", padding=12)
        cast_materials.pack(anchor="nw", fill="x", pady=(0, 10))
        self.cast_sand_choice = tk.StringVar(value="Green-Sand")
        ttk.Label(cast_materials, text="Cast sand material").pack(side="left", padx=(0, 8))
        ttk.Combobox(cast_materials, textvariable=self.cast_sand_choice, values=("Green-Sand", "Silica-Sand", "Furan-Sand"), state="readonly", width=18).pack(side="left")
        GlowButton(cast_materials, text="Load Cast properties", command=self._load_cast_sand_properties, style="Accent.TButton").pack(side="left", padx=(10, 0))
        self.cast_material_status = tk.StringVar(value="Cast material library will be detected from the installed Inspire Cast folders.")
        ttk.Label(self.materials_tab, textvariable=self.cast_material_status, style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(0, 8))
        card = ttk.Frame(self.materials_tab, style="Card.TFrame", padding=16); card.pack(anchor="nw", fill="x")
        self.mat_vars = {}
        for row, (key, label, default, unit) in enumerate([
            ("label", "Material / recipe", "Green sand", ""),
            ("rho", "Bulk density", "", "kg/m³"),
            ("cp", "Specific heat capacity", "", "J/(kg·K)"),
            ("k", "Thermal conductivity", "", "W/(m·K)"),
            ("alpha", "Thermal diffusivity", "", "m²/s"),
            ("temp", "Measurement temperature", "", "°C"),
            ("source", "Measurement method / citation", "", ""),
        ]):
            self.mat_vars[key] = self._label_entry(card, label, default, row, unit)
        GlowButton(self.materials_tab, text="Derive properties and apply to models", command=self._derive_materials).pack(anchor="w", pady=12)
        self.material_report = tk.Text(self.materials_tab, height=7, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.material_report.pack(fill="x")

        ttk.Label(self.materials_tab, text="Sand structure and measured transport properties", style="Section.TLabel").pack(anchor="w", pady=(16, 4))
        ttk.Label(self.materials_tab, text="Record recipe characterization and measured permeability conditions. The free-text fields are provenance only; the numeric permeability row can be explicitly applied to the 1D/3D Darcy inputs as m² or converted from an AFS number using the legacy 20 °C air reference. A 2024 correlation found in the literature was fitted to five 2% furan-resin samples and is not a green-sand default.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(0, 8))
        structure_card = ttk.Frame(self.materials_tab, style="Card.TFrame", padding=16)
        structure_card.pack(anchor="nw", fill="x")
        for row, (key, label, default, unit) in enumerate([
            ("sand_system", "Binder / sand system", "", "e.g. green sand; resin type"),
            ("grain_d50", "Median grain diameter (D50)", "", "µm"),
            ("grain_shape", "Grain shape / measurement method", "", "e.g. roundness, imaging"),
            ("compactibility", "Compactibility / compaction record", "", "value and test method"),
            ("measured_permeability", "Measured permeability", "", "value and unit as reported"),
            ("permeability_method", "Permeability test / conditions", "", "method, gas, pressure, temp"),
            ("clay_binder_moisture", "Clay, binder, and moisture record", "", "% and basis"),
        ]):
            self.mat_vars[key] = self._label_entry(structure_card, label, default, row, unit)
        perm_row = 7
        ttk.Label(structure_card, text="Numeric permeability for solver").grid(row=perm_row, column=0, sticky="w", padx=(0, 8), pady=5)
        self.mat_vars["measured_perm_value"] = tk.StringVar(value="")
        ttk.Entry(structure_card, textvariable=self.mat_vars["measured_perm_value"], width=18).grid(row=perm_row, column=1, sticky="ew", pady=5)
        self.mat_vars["measured_perm_unit"] = tk.StringVar(value="m²")
        ttk.Combobox(structure_card, textvariable=self.mat_vars["measured_perm_unit"], values=("m²", "AFS"), state="readonly", width=10).grid(row=perm_row, column=2, sticky="w", padx=(8, 0), pady=5)
        GlowButton(self.materials_tab, text="Apply numeric permeability to moisture models", command=self._apply_measured_permeability).pack(anchor="w", pady=(8, 0))

        ttk.Label(self.materials_tab, text="Casting alloy specific heat reference", style="Section.TLabel").pack(anchor="w", pady=(18, 4))
        ttk.Label(self.materials_tab, text="This separate lookup is for metal input review; it does not replace the green-sand properties above or a full casting enthalpy model. Displayed Cp spans summarize equation outputs or listed anchor points, not uncertainty bands.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(0, 8))
        alloy_card = ttk.Frame(self.materials_tab, style="Card.TFrame", padding=16)
        alloy_card.pack(anchor="nw", fill="x")
        self.alloy_vars = {
            "alloy": tk.StringVar(value="A356"),
            "temperature": tk.StringVar(value="25"),
            "cp": tk.StringVar(value=""),
            "custom_source": tk.StringVar(value=""),
        }
        ttk.Label(alloy_card, text="Reference alloy").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=5)
        alloy_combo = ttk.Combobox(alloy_card, textvariable=self.alloy_vars["alloy"], values=tuple(ALLOY_CP_LIBRARY), state="readonly", width=20)
        alloy_combo.grid(row=0, column=1, sticky="w", pady=5)
        alloy_combo.bind("<<ComboboxSelected>>", lambda _event: self._show_alloy_cp_info())
        ttk.Label(alloy_card, text="Evaluation temperature").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=5)
        ttk.Entry(alloy_card, textvariable=self.alloy_vars["temperature"], width=18).grid(row=1, column=1, sticky="w", pady=5)
        ttk.Label(alloy_card, text="°C", style="Sub.TLabel").grid(row=1, column=2, sticky="w", padx=(8, 0))
        GlowButton(alloy_card, text="Evaluate reference Cp", command=self._evaluate_alloy_cp).grid(row=2, column=0, columnspan=2, sticky="w", pady=8)
        ttk.Label(alloy_card, text="Cp at selected temperature (editable)").grid(row=3, column=0, sticky="w", padx=(0, 8), pady=5)
        ttk.Entry(alloy_card, textvariable=self.alloy_vars["cp"], width=18).grid(row=3, column=1, sticky="w", pady=5)
        ttk.Label(alloy_card, text="J/(kg·K)", style="Sub.TLabel").grid(row=3, column=2, sticky="w", padx=(8, 0))
        ttk.Label(alloy_card, text="Custom input source / composition").grid(row=4, column=0, sticky="w", padx=(0, 8), pady=5)
        ttk.Entry(alloy_card, textvariable=self.alloy_vars["custom_source"], width=58).grid(row=4, column=1, columnspan=2, sticky="ew", pady=5)
        self.alloy_report = tk.Text(alloy_card, height=7, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.alloy_report.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        alloy_card.columnconfigure(2, weight=1)
        self._show_alloy_cp_info()

    def _load_cast_sand_properties(self):
        selected = self.cast_sand_choice.get()
        try:
            libraries = discover_cast_material_libraries()
            records = read_cast_sand_materials(libraries[0] if libraries else None)
            fallback = False
            if not records and selected == "Green-Sand":
                records = {"Green-Sand": {
                    "name": "Green-Sand",
                    "density_kg_m3": ((20.0, 1550.0), (200.0, 1550.0)),
                    "specific_heat_j_kgk": ((25.0, 917.0), (200.0, 917.0), (400.0, 1025.0), (700.0, 1063.0), (1000.0, 1100.0)),
                    "conductivity_w_mk": ((25.0, 0.5), (200.0, 0.5), (400.0, 0.51), (700.0, 0.59), (1000.0, 0.77)),
                    "source_path": "Published Inspire Cast Green-Sand database values; Metals 2023, 13(10), 1777; doi:10.3390/met13101777",
                }}
                fallback = True
            record = records.get(selected)
            if record is None:
                raise ValueError(f"No {selected} record was found in the local Inspire Cast material library.")
            temp_c = max(25.0, record["density_kg_m3"][0][0], record["specific_heat_j_kgk"][0][0], record["conductivity_w_mk"][0][0])
            rho = interpolate(record["density_kg_m3"], temp_c)
            cp = interpolate(record["specific_heat_j_kgk"], temp_c)
            conductivity = interpolate(record["conductivity_w_mk"], temp_c)
            self.mat_vars["label"].set(selected.replace("-", " "))
            self.mat_vars["rho"].set(f"{rho:.8g}")
            self.mat_vars["cp"].set(f"{cp:.8g}")
            self.mat_vars["k"].set(f"{conductivity:.8g}")
            self.mat_vars["temp"].set(f"{temp_c:g}")
            source = ("Published Inspire Cast material database values; not measured for this sand batch" if fallback
                      else f"Inspire Cast local material database: {record['source_path']}; not measured for this sand batch")
            self.mat_vars["source"].set(source)
            self._moisture3d_property_table = self._cast_cp_k_table(record)
            self._moisture3d_property_table_source = source + "; Cp/k(T) interpolated from Cast database rows"
            property_low = self._moisture3d_property_table[0][0]
            property_high = self._moisture3d_property_table[-1][0]
            for key, value in (("density", rho), ("cp", cp), ("conductivity", conductivity)):
                if key in getattr(self, "moisture_vars", {}):
                    self.moisture_vars[key].set(f"{value:.8g}")
                phase_key = "density" if key == "density" else "cp" if key == "cp" else None
                if phase_key and phase_key in getattr(self, "phase_vars", {}):
                    self.phase_vars[phase_key].set(f"{value:.8g}")
            alpha = conductivity / (rho * cp)
            self.mat_vars["alpha"].set(f"{alpha:.8g}")
            if "alpha" in self.vars:
                self.vars["alpha"].set(f"{alpha:.8g}")
            note = "Published Cast database reference (fallback)." if fallback else "Read directly from the installed Cast XML database."
            self.cast_material_status.set(f"{note} Loaded density, Cp and conductivity at {temp_c:g} °C, plus {len(self._moisture3d_property_table)} paired Cp/k(T) rows ({property_low:g}–{property_high:g} °C) for both moisture models. The models hold endpoint values outside this range.")
            self.material_report.delete("1.0", "end")
            self.material_report.insert("1.0", f"Cast material: {selected}\nReference temperature: {temp_c:g} °C\nDensity: {rho:g} kg/m³\nSpecific heat: {cp:g} J/(kg·K)\nConductivity: {conductivity:g} W/(m·K)\nDiffusivity α = k/(ρcp): {alpha:.6g} m²/s\nCp/k(T) coverage: {property_low:g} to {property_high:g} °C. Solvers hold endpoint values outside this database range.\nSource: {source}\nThe temperature-dependent Cp/k rows are shared by the 1D and 3D experimental moisture solvers. Density remains a scalar reference value; the database recipe may not match your sand, binder, moisture, compaction, or mould preparation.")
            self._refresh_path_progress()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Could not load Cast sand properties", str(exc), parent=self)

    @staticmethod
    def _cast_cp_k_table(record):
        cp_rows = record["specific_heat_j_kgk"]
        k_rows = record["conductivity_w_mk"]
        low = max(cp_rows[0][0], k_rows[0][0])
        high = min(cp_rows[-1][0], k_rows[-1][0])
        if high <= low:
            raise ValueError("Cast Cp and conductivity tables do not have an overlapping temperature range.")
        temps = sorted({low, high, *(t for t, _ in cp_rows if low <= t <= high), *(t for t, _ in k_rows if low <= t <= high)})
        return tuple((t, interpolate(cp_rows, t), interpolate(k_rows, t)) for t in temps)

    def _show_alloy_cp_info(self):
        key = self.alloy_vars["alloy"].get()
        record = ALLOY_CP_LIBRARY.get(key)
        self.alloy_report.delete("1.0", "end")
        if record is None:
            self.alloy_report.insert("1.0", "Enter a user-supplied Cp and record its source, composition, and valid temperature interval.")
            return
        low, high = record.cp_range_j_kgk()
        if record.coefficients_j_gk is None:
            temp_text = "Listed Cp anchors: " + ", ".join(f"{t:g} °C → {cp:g} J/(kg·K)" for t, cp in record.anchor_points_c_j_kgk)
            range_text = f"Span of listed anchor values: {low:.1f} to {high:.1f} J/(kg·K); no interpolation is applied"
        else:
            temp_text = f"Source equation interval: {record.min_temperature_k - 273.15:.1f} to {record.max_temperature_k - 273.15:.1f} °C"
            range_text = f"Cp across that interval: {low:.1f} to {high:.1f} J/(kg·K) (range of equation outputs)"
        self.alloy_report.insert(
            "1.0",
            f"Nominal composition: {record.composition}\n"
            f"{temp_text}\n{range_text}\n"
            f"Source: {record.source}\n{record.source_url}\n"
            f"Limit: {record.source_note}\n"
            "This is Cp-only reference data. It does not include latent heat, phase fractions, density, conductivity, or a liquid/mushy-zone enthalpy curve."
        )

    def _evaluate_alloy_cp(self):
        try:
            record = ALLOY_CP_LIBRARY.get(self.alloy_vars["alloy"].get())
            if record is None:
                raise ValueError("Choose a listed alloy reference or enter a custom Cp value and source.")
            temperature = float(self.alloy_vars["temperature"].get())
            cp = record.cp_j_kgk(temperature)
            self.alloy_vars["cp"].set(f"{cp:.6g}")
            self.alloy_vars["custom_source"].set(f"{record.source}; composition: {record.composition}; evaluated at {temperature:g} °C; {record.source_url}")
            self._show_alloy_cp_info()
        except (ValueError, TypeError) as exc:
            messagebox.showerror("Alloy Cp reference", str(exc), parent=self)

    def _derive_materials(self):
        try:
            rho = float(self.mat_vars["rho"].get())
            cp = float(self.mat_vars["cp"].get())
            k = float(self.mat_vars["k"].get()) if self.mat_vars["k"].get().strip() else None
            alpha = float(self.mat_vars["alpha"].get()) if self.mat_vars["alpha"].get().strip() else None
            temp = float(self.mat_vars["temp"].get()) if self.mat_vars["temp"].get().strip() else None
            props = ThermalProperties(rho, cp, k, alpha, self.mat_vars["source"].get().strip() or "user-supplied", temp, self.mat_vars["label"].get().strip())
            full = props.complete()
            self.mat_vars["k"].set(f"{full.conductivity_w_mk:.8g}")
            self.mat_vars["alpha"].set(f"{full.diffusivity_m2_s:.8g}")
            if "alpha" in self.vars: self.vars["alpha"].set(f"{full.diffusivity_m2_s:.8g}")
            applied = []
            for key, value in (("density", full.density_kg_m3),
                               ("cp", full.specific_heat_j_kgk),
                               ("conductivity", full.conductivity_w_mk)):
                if key in getattr(self, "moisture_vars", {}):
                    self.moisture_vars[key].set(f"{value:.8g}")
                    applied.append("1D/3D moisture model")
                if key in getattr(self, "phase_vars", {}):
                    phase_key = "density" if key == "density" else "cp" if key == "cp" else None
                    if phase_key:
                        self.phase_vars[phase_key].set(f"{value:.8g}")
                        applied.append("phase-change estimate")
            applied_text = ", ".join(dict.fromkeys(applied))
            self.material_report.delete("1.0", "end")
            self.material_report.insert("1.0", f"Recipe: {full.material_label or 'unnamed'}\nρcp = {full.volumetric_heat_capacity_j_m3k:.6g} J/(m³·K)\nk = {full.conductivity_w_mk:.6g} W/(m·K)\nα = {full.diffusivity_m2_s:.6g} m²/s\nSource: {full.source}; measurement temperature: {full.temperature_c if full.temperature_c is not None else 'not recorded'} °C\nUse these values only over a justified temperature and recipe range.")
            if applied_text:
                self.material_report.insert("end", f"\nApplied measured density, Cp and conductivity to: {applied_text}. Confirm recipe and units before running.")
        except (ValueError, TypeError) as exc:
            messagebox.showerror("Check material values", str(exc), parent=self)

    def _apply_measured_permeability(self):
        try:
            value = float(self.mat_vars["measured_perm_value"].get())
            if not math.isfinite(value) or value <= 0:
                raise ValueError("Enter a positive finite permeability value.")
            unit = self.mat_vars["measured_perm_unit"].get()
            if unit == "AFS":
                from vent_efficiency_checker import afs_to_perm_m2
                permeability_m2 = afs_to_perm_m2(value)
                conversion_note = "AFS-to-m² conversion assumes the legacy calculator's air-viscosity reference at 20 °C."
            elif unit == "m²":
                permeability_m2 = value
                conversion_note = "Value was used directly as intrinsic permeability."
            else:
                raise ValueError("Choose m² or AFS as the numeric permeability unit.")
            if not math.isfinite(permeability_m2) or permeability_m2 <= 0:
                raise ValueError("Permeability conversion did not produce a positive finite value.")
            self.moisture_vars["permeability"].set(f"{permeability_m2:.10g}")
            for axis in ("x", "y", "z"):
                directional_key = f"permeability_{axis}"
                if directional_key in getattr(self, "moisture3d_vars", {}):
                    self.moisture3d_vars[directional_key].set("")
            self.material_report.delete("1.0", "end")
            self.material_report.insert(
                "1.0",
                f"Applied permeability: {value:.8g} {unit} → {permeability_m2:.8g} m²\n"
                f"{conversion_note}\n"
                f"Test record: {self.mat_vars['permeability_method'].get().strip() or 'not supplied'}\n"
                "This value is used as a constant scalar intrinsic permeability; applying it clears any optional 3D directional override. The conversion does not correct for moisture, compaction, anisotropy, or temperature effects; retain the measurement method and conditions.")
        except (ImportError, KeyError, ValueError, TypeError) as exc:
            messagebox.showerror("Check measured permeability", str(exc), parent=self)

    def _sand_property_provenance(self, density, cp, conductivity, permeability=None, permeability_xyz=None):
        """Snapshot the Materials tab record and state whether it matches a run."""
        record = {key: value.get() for key, value in getattr(self, "mat_vars", {}).items()}
        try:
            matches = all(math.isclose(float(record[key]), actual, rel_tol=1e-7, abs_tol=1e-12)
                          for key, actual in (("rho", density), ("cp", cp), ("k", conductivity)))
        except (KeyError, TypeError, ValueError):
            matches = False
        permeability_match = None
        if permeability_xyz is None and permeability is not None and record.get("measured_perm_value", "").strip():
            try:
                measured_value = float(record["measured_perm_value"])
                if record.get("measured_perm_unit") == "AFS":
                    from vent_efficiency_checker import afs_to_perm_m2
                    measured_value = afs_to_perm_m2(measured_value)
                permeability_match = math.isclose(measured_value, permeability, rel_tol=1e-7, abs_tol=1e-18)
            except (ImportError, TypeError, ValueError):
                permeability_match = False
        return {
            "materials_tab_record": record,
            "values_match_run_inputs": matches,
            "permeability_measurement_matches_run": permeability_match,
            "scalar_permeability_active": permeability_xyz is None,
            "permeability_match_note": ("Directional Kx/Ky/Kz inputs are user-entered separately; the scalar Materials-tab measurement is not treated as verification of the anisotropic tensor."
                                        if permeability_xyz is not None else None),
            "actual_run_values": {
                "dry_bulk_density_kg_m3": density,
                "sand_specific_heat_j_kgk": cp,
                "sand_conductivity_w_mk": conductivity,
                "intrinsic_permeability_m2": permeability,
                "intrinsic_permeability_xyz_m2": permeability_xyz,
            },
        }

    def _build_phase_tab(self):
        self.phase_tab = ttk.Frame(self.tabs, padding=18)
        ttk.Label(self.phase_tab, text="Regional evaporation energy balance", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self.phase_tab, text="Prototype estimate. Supply local temperature AND conductive heat fluxes; Cast temperature-only exports cannot determine evaporation rate.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(4, 12))
        card = ttk.Frame(self.phase_tab, style="Card.TFrame", padding=16); card.pack(anchor="nw", fill="x")
        self.phase_vars = {}
        for row, (key, label, default, unit) in enumerate([
            ("thickness", "Control-volume thickness", 0.01, "m"),
            ("density", "Prepared-sand bulk density", "", "kg/m³"),
            ("cp", "Sand specific heat capacity", "", "J/(kg·K)"),
            ("water", "Available mobile water per area", "", "kg/m²"),
            ("latent", "Water latent heat", 2256000, "J/kg"),
            ("threshold", "Evaporation threshold (assumed)", 100, "°C"),
        ]): self.phase_vars[key] = self._label_entry(card, label, default, row, unit)
        actions = ttk.Frame(self.phase_tab); actions.pack(anchor="w", pady=10)
        GlowButton(actions, text="Import region flux CSV…", command=self._import_phase_csv).pack(side="left", padx=(0, 8))
        GlowButton(actions, text="Calculate evaporation potential", command=self._calculate_phase).pack(side="left", padx=(0, 8))
        GlowButton(actions, text="Export rates…", command=self._export_phase).pack(side="left")
        self.phase_report = tk.Text(self.phase_tab, height=16, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.phase_report.pack(fill="both", expand=True)
        self.phase_report.insert("1.0", "Expected CSV headings: region,time_s,temperature_c,heat_flux_in_w_m2,heat_flux_out_w_m2,area_m2. One time-series row per region and timestep. Heat-flux sign convention: inward heat is positive; outward heat is a positive loss.\n\nPositive residual above the user-selected threshold is reported as a water-limited evaporation potential. A negative residual below the threshold is reported only as a latent-energy-equivalent condensation signal; it is not a condensation mass rate because incoming vapour and local partial pressure are unknown. Neither quantity predicts pore pressure, steam migration, or gas venting.")
        self._phase_csv_rows = None
        self._phase_results = None

    def _import_phase_csv(self):
        path = filedialog.askopenfilename(title="Choose region heat-flux histories", filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not path: return
        import csv
        try:
            with open(path, newline="", encoding="utf-8-sig") as stream:
                reader = csv.DictReader(stream)
                required = {"region", "time_s", "temperature_c", "heat_flux_in_w_m2", "heat_flux_out_w_m2", "area_m2"}
                fields = {field.strip().lower() for field in (reader.fieldnames or [])}
                missing = required - fields
                if missing: raise ValueError("Missing columns: " + ", ".join(sorted(missing)))
                self._phase_csv_rows = [{key.strip().lower(): value for key, value in row.items()} for row in reader]
            if not self._phase_csv_rows: raise ValueError("The selected CSV has no data rows.")
            self.phase_report.delete("1.0", "end")
            self.phase_report.insert("1.0", f"Loaded {len(self._phase_csv_rows)} regional samples from {Path(path).name}.\nCheck sign convention, units, regions, and time coverage before calculating.")
            self._phase_results = None
        except (OSError, csv.Error, ValueError) as exc:
            messagebox.showerror("Could not import heat-flux CSV", str(exc), parent=self)

    def _calculate_phase(self):
        if not self._phase_csv_rows:
            messagebox.showinfo("No heat-flux data", "Import a region heat-flux CSV first.", parent=self); return
        from collections import defaultdict
        from foundry_app.phase_change_balance import estimate_evaporation_potential
        try:
            settings = {key: float(var.get()) for key, var in self.phase_vars.items()}
            regions = defaultdict(list)
            for row in self._phase_csv_rows:
                regions[row["region"].strip() or "Unassigned"].append(row)
            results = []
            for region, entries in sorted(regions.items()):
                entries.sort(key=lambda item: float(item["time_s"]))
                times = [float(item["time_s"]) for item in entries]
                area_vals = [float(item["area_m2"]) for item in entries]
                if any(area <= 0 for area in area_vals) or max(area_vals) - min(area_vals) > max(area_vals) * 1e-6:
                    raise ValueError(f"Region {region!r}: area_m2 must be positive and constant across its history.")
                points = estimate_evaporation_potential(times, [float(item["temperature_c"]) for item in entries],
                    heat_flux_in_w_m2=[float(item["heat_flux_in_w_m2"]) for item in entries],
                    heat_flux_out_w_m2=[float(item["heat_flux_out_w_m2"]) for item in entries],
                    control_volume_thickness_m=settings["thickness"], bulk_density_kg_m3=settings["density"],
                    specific_heat_j_kgk=settings["cp"], initial_water_kg_m2=settings["water"],
                    latent_heat_j_kg=settings["latent"], evaporation_threshold_c=settings["threshold"])
                for point in points:
                    results.append({"region": region, "time_s": point.time_s, "temperature_C": point.temperature_c,
                        "evaporation_potential_kg_m2_s": point.evaporation_potential_kg_m2_s,
                        "evaporation_potential_kg_s": point.evaporation_potential_kg_m2_s * area_vals[0],
                        "condensation_energy_equivalent_kg_m2_s": point.condensation_equivalent_kg_m2_s,
                        "phase_energy_residual_W_m2": point.phase_energy_residual_w_m2,
                        "cumulative_evaporation_kg": point.cumulative_evaporated_kg_m2 * area_vals[0],
                        "sensible_storage_W_m2": point.sensible_storage_w_m2, "net_heat_W_m2": point.net_heat_w_m2,
                        "water_limited": point.water_limited, "area_m2": area_vals[0]})
            self._phase_results = results
            times_by_region = {
                region: {row["time_s"] for row in results if row["region"] == region}
                for region in regions
            }
            common_times = set.intersection(*times_by_region.values()) if times_by_region else set()
            if common_times:
                common_time = max(common_times)
                total_rate = sum(
                    row["evaporation_potential_kg_s"]
                    for row in results if row["time_s"] == common_time
                )
                rate_note = f"Sum of regional potentials at the latest common time ({common_time:.6g} s): {total_rate:.6g} kg/s"
            else:
                rate_note = "A simultaneous total rate is unavailable because the regions have no common timestamps."
            self.phase_report.delete("1.0", "end")
            self.phase_report.insert("1.0", f"Regions: {len(regions)}; result samples: {len(results)}\n{rate_note}\n\nThe regional sum assumes the supplied areas do not overlap. This is an energy-residual screening estimate, not net steam venting. The condensation column is an energy equivalent only. Water binding, saturation partial pressure, pressure-driven transport, and coupling back to temperature are not solved. Validate against measured mass/gas data before engineering use.")
        except (ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Could not calculate phase-change potential", str(exc), parent=self)

    def _export_phase(self):
        if not self._phase_results:
            messagebox.showinfo("No calculated results", "Calculate phase-change potential first.", parent=self); return
        import csv
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="regional_evaporation_potential.csv", filetypes=[("CSV", "*.csv")])
        if not path: return
        try:
            with open(path, "w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(self._phase_results[0]))
                writer.writeheader(); writer.writerows(self._phase_results)
            messagebox.showinfo("Potential rates exported", f"Saved to:\n{path}", parent=self)
        except OSError as exc:
            messagebox.showerror("Could not export rates", str(exc), parent=self)

    def _build_moisture_tab(self):
        self.moisture_tab = ttk.Frame(self.tabs)
        canvas = tk.Canvas(self.moisture_tab, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self.moisture_tab, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self._moisture_tab_content = ttk.Frame(canvas, padding=18)
        content_window = canvas.create_window((0, 0), window=self._moisture_tab_content, anchor="nw")
        self._moisture_tab_content.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(content_window, width=event.width))
        ttk.Label(self._moisture_tab_content, text="1D green-sand heat and moisture prototype", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self._moisture_tab_content, text="Research model: transient conduction, local liquid/vapour equilibrium, latent heat, and pressure-driven vapour Darcy flow through a planar slab.", style="Sub.TLabel", wraplength=1080).pack(anchor="w", pady=(4, 4))
        ttk.Label(self._moisture_tab_content, text="Requires a measured interface temperature history and measured sand properties. Enter mobile/free water only on the dry-sand basis; bound water is not included, and total measured moisture must not be assumed fully mobile without evidence. Uses a 1 m² planar column, ideal steam only, fixed latent heat, no bound/capillary water, and convective outer heat loss. Scalar sand Cp/k are constant unless a sourced Cp/k(T) table is loaded in the 3D tab. Not calibrated or validated for engineering predictions.", style="Sub.TLabel", wraplength=1080).pack(anchor="w", pady=(0, 12))
        card = ttk.Frame(self._moisture_tab_content, style="Card.TFrame", padding=14)
        card.pack(fill="x", anchor="nw")
        self.moisture_vars = {}
        fields = [
            ("thickness", "Sand thickness", "", "m"),
            ("cells", "Finite-volume cells", "30", "count"),
            ("density", "Dry bulk density", "", "kg/m³"),
            ("cp", "Sand specific heat", "", "J/(kg·K)"),
            ("conductivity", "Sand conductivity", "", "W/(m·K)"),
            ("porosity", "Porosity", "", "0–1"),
            ("permeability", "Intrinsic permeability", "", "m²"),
            ("moisture", "Initial mobile water / dry sand", "", "kg/kg"),
            ("initial_temp", "Initial sand temperature", "25", "°C"),
            ("ambient_temp", "Outside air temperature", "25", "°C"),
            ("relative_humidity", "Outside relative humidity", "", "0–1"),
            ("contact_h", "Interface contact coefficient", "", "W/(m²·K)"),
            ("outside_h", "Outside convection coefficient", "", "W/(m²·K)"),
            ("latent", "Water latent heat", "2256000", "J/kg"),
            ("viscosity", "Water-vapour viscosity", "0.000013", "Pa·s"),
            ("max_dt", "Maximum internal timestep", "0.5", "s"),
            ("max_steps", "Maximum internal steps", "200000", "count"),
        ]
        for row, (key, label, default, unit) in enumerate(fields):
            self.moisture_vars[key] = self._label_entry(card, label, default, row, unit)
        actions = ttk.Frame(self._moisture_tab_content)
        actions.pack(anchor="w", pady=10)
        GlowButton(actions, text="Import interface-temperature CSV…", command=self._import_moisture_boundary).pack(side="left", padx=(0, 8))
        GlowButton(actions, text="Import six-wall history…", command=self._import_cavity_wall_history).pack(side="left", padx=(0, 8))
        self.moisture_run_button = GlowButton(actions, text="Run 1D prototype", command=self._run_moisture_model)
        self.moisture_run_button.pack(side="left", padx=(0, 8))
        GlowButton(actions, text="Export spatial history…", command=self._export_moisture_model).pack(side="left")
        validation1d = ttk.Frame(self._moisture_tab_content)
        validation1d.pack(anchor="w", pady=(0, 4))
        GlowButton(validation1d, text="Compare temperature with thermocouples…", command=lambda: self._compare_moisture_measurements(1)).pack(side="left")
        GlowButton(validation1d, text="Compare moisture with sand samples…", command=lambda: self._compare_moisture_samples(1)).pack(side="left", padx=(8, 0))
        ttk.Label(self._moisture_tab_content, text="Experimental 3D mould moisture grid", style="Section.TLabel").pack(anchor="w", pady=(14, 4))
        ttk.Label(self._moisture_tab_content, text="The research grid can use the whole block with a prescribed x-min hot face, or an optional voxelized box, cylinder or sphere cavity from the Geometry tab. Scalar or six directional interface histories are supported; six spatially mapped cavity planes remain box-only. The model remains a structured-grid approximation, not a metal/mould coupled mesh.", style="Sub.TLabel", wraplength=1080).pack(anchor="w", pady=(0, 6))
        grid_card = ttk.Frame(self._moisture_tab_content, style="Card.TFrame", padding=10)
        grid_card.pack(fill="x", anchor="nw")
        self.moisture3d_vars = {}
        for pos, (key, label, default, unit) in enumerate([
            ("length_x", "Block X", 0.10, "m"), ("length_y", "Block Y", 0.10, "m"), ("length_z", "Block Z", 0.10, "m"),
            ("cells_x", "Cells X", 6, "count"), ("cells_y", "Cells Y", 6, "count"), ("cells_z", "Cells Z", 6, "count"),
        ]):
            row, group = divmod(pos, 3)
            base_col = group * 3
            ttk.Label(grid_card, text=label).grid(row=row, column=base_col, sticky="w", padx=(0, 4), pady=4)
            value = tk.StringVar(value=str(default))
            ttk.Entry(grid_card, textvariable=value, width=10).grid(row=row, column=base_col + 1, sticky="ew", padx=(0, 4), pady=4)
            ttk.Label(grid_card, text=unit, style="Sub.TLabel").grid(row=row, column=base_col + 2, sticky="w", padx=(0, 10))
            self.moisture3d_vars[key] = value
        use_cavity = tk.BooleanVar(value=False)
        self.moisture3d_vars["use_geometry_cavity"] = use_cavity
        ttk.Label(grid_card, text="Optional directional intrinsic permeability (m²); leave all blank to use the scalar permeability above").grid(row=2, column=0, columnspan=6, sticky="w", padx=4, pady=(6, 2))
        for group, axis in enumerate(("x", "y", "z")):
            base_col = group * 2
            ttk.Label(grid_card, text=f"K{axis}").grid(row=3, column=base_col, sticky="w", padx=(4, 2), pady=4)
            directional = tk.StringVar(value="")
            ttk.Entry(grid_card, textvariable=directional, width=14).grid(row=3, column=base_col + 1, sticky="ew", padx=(0, 8), pady=4)
            self.moisture3d_vars[f"permeability_{axis}"] = directional
        ttk.Checkbutton(grid_card, text="Use voxelized cavity from Geometry tab (gas-tight unless pressure history is loaded)", variable=use_cavity).grid(row=4, column=0, columnspan=6, sticky="w", padx=4, pady=(6, 2))
        vent_frame=ttk.Frame(grid_card)
        vent_frame.grid(row=5,column=0,columnspan=6,sticky="w",padx=4,pady=(3,5))
        ttk.Label(vent_frame,text="Vapour-open exterior faces (x-min opens only in cavity mode):").pack(side="left",padx=(0,8))
        self._moisture3d_vent_face_vars={}
        for face in ("x_min","x_max","y_min","y_max","z_min","z_max"):
            variable=tk.BooleanVar(value=face!="x_min")
            self._moisture3d_vent_face_vars[face]=variable
            self.moisture3d_vars[f"vent_{face}"]=variable
            ttk.Checkbutton(vent_frame,text=face.replace("_","-"),variable=variable).pack(side="left",padx=2)
        grid_actions = ttk.Frame(self._moisture_tab_content)
        grid_actions.pack(anchor="w", pady=8)
        GlowButton(grid_actions, text="Map HyperView nodes onto hot face…", command=self._import_hyperview_face).pack(side="left", padx=(0, 8))
        GlowButton(grid_actions, text="Map HyperView field to six cavity walls…", command=self._import_hyperview_cavity_walls).pack(side="left", padx=(0, 8))
        GlowButton(grid_actions, text="Import cavity vapour partial-pressure CSV…", command=self._import_cavity_pressure_history).pack(side="left", padx=(0, 8))
        GlowButton(grid_actions, text="Clear cavity vapour pressure", command=self._clear_cavity_pressure_history).pack(side="left", padx=(0, 8))
        GlowButton(grid_actions, text="Import shared sand Cp/k(T) CSV…", command=self._import_3d_sand_property_table).pack(side="left", padx=(0, 8))
        GlowButton(grid_actions, text="Clear shared Cp/k(T)", command=self._clear_3d_sand_property_table).pack(side="left", padx=(0, 8))
        self.moisture3d_run_button = GlowButton(grid_actions, text="Run experimental 3D model", command=self._run_moisture_3d)
        self.moisture3d_run_button.pack(side="left", padx=(0, 8))
        grid_exports = ttk.Frame(self._moisture_tab_content)
        grid_exports.pack(anchor="w", pady=(0, 6))
        GlowButton(grid_exports, text="Export 3D field…", command=self._export_moisture_3d).pack(side="left")
        GlowButton(grid_exports, text="Export regional steam rates…", command=self._export_moisture_regions).pack(side="left", padx=(8, 0))
        GlowButton(grid_exports, text="Export cavity exchange history…", command=self._export_cavity_exchange).pack(side="left", padx=(8, 0))
        GlowButton(grid_exports, text="Analyze cavity moisture enrichment…", command=self._export_cavity_moisture_layer).pack(side="left", padx=(8, 0))
        GlowButton(grid_exports, text="Screen against vent calculation…", command=self._screen_moisture_vent_capacity).pack(side="left", padx=(8, 0))
        grid_validation = ttk.Frame(self._moisture_tab_content)
        grid_validation.pack(anchor="w", pady=(0, 6))
        GlowButton(grid_validation, text="Compare temperature with thermocouples…", command=lambda: self._compare_moisture_measurements(3)).pack(side="left")
        GlowButton(grid_validation, text="Compare moisture with sand samples…", command=lambda: self._compare_moisture_samples(3)).pack(side="left", padx=(8, 0))
        self.moisture3d_report = tk.Text(self._moisture_tab_content, height=5, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.moisture3d_report.pack(fill="both", expand=True)
        self.moisture3d_report.insert("1.0", "Import a scalar interface-temperature history, six directional histories for a voxelized cavity, or (box only) map six spatial HyperView wall fields. Optional cavity water-vapour partial-pressure history (Pa; not total pressure including air) enables Darcy mass exchange across the sand/cavity interface. The pressure is prescribed; cavity gas storage, vent pressure, and feedback are not solved. Experimental and not calibrated or validated.")
        self._moisture3d_result = None
        self._moisture3d_result_source = None
        self._moisture3d_result_mapping = None
        self._moisture3d_busy = False
        self._moisture3d_boundary = None
        self._moisture3d_cavity_pressure = None
        self._moisture3d_property_table = None
        self._moisture3d_mapping = None
        self.moisture_report = tk.Text(self._moisture_tab_content, height=6, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.moisture_report.pack(fill="both", expand=True)
        self.moisture_report.insert("1.0", "Expected CSV columns: time_s,interface_temperature_c. Boundary samples must be strictly increasing. The model uses measured temperatures as the hot-side boundary; it does not infer interface heat flux from a temperature curve.\n\nOutput includes cell temperature, liquid/vapour water, vapour partial pressure, evaporation and condensation averages over each output interval, and vent flow. Balance residuals cover only the terms included in this simplified model. Verify material inputs and compare with instrumented data before using the results.")
        self._moisture_boundary = None
        self._moisture_result = None
        self._moisture_busy = False
        self._moisture3d_result = None
        self._moisture3d_busy = False

    def _import_moisture_boundary(self):
        path = filedialog.askopenfilename(title="Choose interface temperature history", filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        import csv
        try:
            with open(path, newline="", encoding="utf-8-sig") as stream:
                reader = csv.DictReader(stream)
                required = {"time_s", "interface_temperature_c"}
                headers = {name.strip().lower() for name in (reader.fieldnames or [])}
                missing = required - headers
                if missing:
                    raise ValueError("Missing columns: " + ", ".join(sorted(missing)))
                rows = [{key.strip().lower(): value for key, value in row.items() if key is not None} for row in reader]
            times = [float(row["time_s"]) for row in rows]
            temperatures = [float(row["interface_temperature_c"]) for row in rows]
            if len(rows) < 2 or any(b <= a for a, b in zip(times, times[1:])):
                raise ValueError("Provide at least two rows with strictly increasing time_s values.")
            if any(not math.isfinite(value) for value in times + temperatures):
                raise ValueError("All time and temperature values must be finite.")
            if any(value < 0 for value in temperatures):
                raise ValueError("This prototype does not model ice; interface temperatures must be at least 0 °C.")
            self._moisture_boundary = (times, temperatures, Path(path).name)
            self._moisture_result = None
            self._moisture3d_result = None
            self._moisture3d_result_source = None
            self._moisture3d_boundary = None
            self._moisture3d_mapping = None
            self.moisture_report.delete("1.0", "end")
            self.moisture_report.insert("1.0", f"Loaded {len(rows)} boundary samples from {Path(path).name}.\nTime: {times[0]:.6g}–{times[-1]:.6g} s; interface temperature: {min(temperatures):.6g}–{max(temperatures):.6g} °C.\n\nFill in the measured material and boundary inputs, then run the prototype.")
        except (OSError, csv.Error, ValueError, TypeError) as exc:
            messagebox.showerror("Could not import interface history", str(exc), parent=self)

    def _run_moisture_model(self):
        if self._moisture_busy:
            return
        if not self._moisture_boundary:
            messagebox.showinfo("No boundary history", "Import a time_s,interface_temperature_c CSV first.", parent=self)
            return
        from foundry_app.moisture_solver_1d import MoistureColumnConfig, simulate_moisture_column
        try:
            v = {key: value.get().strip() for key, value in self.moisture_vars.items()}
            config = MoistureColumnConfig(
                thickness_m=float(v["thickness"]), cell_count=int(v["cells"]),
                dry_bulk_density_kg_m3=float(v["density"]), sand_cp_j_kgk=float(v["cp"]),
                sand_k_w_mk=float(v["conductivity"]), porosity=float(v["porosity"]),
                intrinsic_permeability_m2=float(v["permeability"]),
                initial_moisture_kg_per_kg_dry_sand=float(v["moisture"]),
                initial_temperature_c=float(v["initial_temp"]), ambient_temperature_c=float(v["ambient_temp"]),
                ambient_relative_humidity=float(v["relative_humidity"]),
                contact_heat_transfer_w_m2k=float(v["contact_h"]),
                outside_heat_transfer_w_m2k=float(v["outside_h"]),
                latent_heat_j_kg=float(v["latent"]), vapour_viscosity_pa_s=float(v["viscosity"]),
                max_time_step_s=float(v["max_dt"]), max_steps=int(v["max_steps"]),
                sand_property_table=self._moisture3d_property_table,
            )
            times, temperatures, source_name = self._moisture_boundary
            self._moisture_result = None
            self._moisture1d_run_metadata = {
                "configuration": config.__dict__.copy(),
                "sand_property_provenance": self._sand_property_provenance(
                    config.dry_bulk_density_kg_m3, config.sand_cp_j_kgk, config.sand_k_w_mk,
                    config.intrinsic_permeability_m2),
                "temperature_property_table_source": getattr(self, "_moisture3d_property_table_source", None),
                "boundary_history_source": source_name,
            }
            self._moisture_busy = True
            self.moisture_run_button.configure(state="disabled")
            self.moisture_report.delete("1.0", "end")
            self.moisture_report.insert("1.0", "Running the 1D research prototype…")
        except (ValueError, TypeError) as exc:
            messagebox.showerror("Invalid model input", str(exc), parent=self)
            return

        def worker():
            try:
                result = simulate_moisture_column(times, temperatures, config)
                self.after(0, lambda: self._finish_moisture_model(result, None, source_name))
            except Exception as exc:
                self.after(0, lambda error=exc: self._finish_moisture_model(None, error, source_name))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_moisture_model(self, result, error, source_name):
        self._moisture_busy = False
        self.moisture_run_button.configure(state="normal")
        self.moisture_report.delete("1.0", "end")
        if error is not None:
            self._moisture_result = None
            self.moisture_report.insert("1.0", f"MODEL STOPPED\n{error}\n\nAdjust the inputs or timestep; no completed result was saved.")
            return
        self._moisture_result = result
        last_time = result.samples[-1].time_s
        last_rows = [row for row in result.samples if row.time_s == last_time]
        evap = sum(row.local_evaporation_kg_m3_s for row in last_rows) * result.cell_width_m
        cond = sum(row.local_condensation_kg_m3_s for row in last_rows) * result.cell_width_m
        vent = last_rows[0].vented_net_water_kg_m2_s
        water_scale = max(result.initial_water_kg_m2, 1e-12)
        energy_scale = max(abs(result.initial_energy_j_m2), abs(result.net_boundary_heat_j_m2), 1.0)
        water_tolerance = max(1e-10, 1e-8 * water_scale)
        energy_tolerance = 1e-6 * energy_scale
        water_status = "WITHIN BOOKKEEPING TOLERANCE" if abs(result.water_balance_error_kg_m2) <= water_tolerance else "CHECK"
        energy_status = "WITHIN BOOKKEEPING TOLERANCE" if abs(result.energy_balance_error_j_m2) <= energy_tolerance else "CHECK"
        table = self._moisture1d_run_metadata.get("temperature_property_table_source") if getattr(self, "_moisture1d_run_metadata", None) else None
        property_note = "piecewise-linear Cp/k(T) with endpoint holds" if result.config.sand_property_table is not None else "constant scalar Cp/k"
        self.moisture_report.insert("1.0", f"Completed research run from {source_name}\n"
            f"Cells: {len(last_rows)}; accepted steps: {result.internal_steps:,}; rejected transport trials: {result.rejected_transport_trials:,}; output frames: {len({s.time_s for s in result.samples})}\n"
            f"Sand thermal properties: {property_note}; table source: {table or 'scalar inputs'}\n"
            f"At final time ({last_time:.6g} s): evaporation {evap:.6g} kg/(m²·s), condensation {cond:.6g} kg/(m²·s), net vented water {vent:.6g} kg/(m²·s)\n"
            f"Water bookkeeping: {water_status}; residual {result.water_balance_error_kg_m2:.6g} kg/m²; tolerance {water_tolerance:.3g} kg/m²\n"
            f"Included-term energy bookkeeping: {energy_status}; residual {result.energy_balance_error_j_m2:.6g} J/m²; tolerance {energy_tolerance:.3g} J/m²\n"
            f"Net boundary heat: {result.net_boundary_heat_j_m2:.6g} J/m²; cumulative net vented water: {result.cumulative_vented_net_water_kg_m2:.6g} kg/m²\n\n"
            "Interpretation limits: 1D planar slab; pure-steam ideal-gas Darcy flow; no dry-air pressure, capillary/bound water, gas sensible enthalpy, radiation, or non-equilibrium evaporation kinetics. Constant latent heat is user-set. The closure residuals check bookkeeping only; they are not validation against a casting.")

    def _export_moisture_model(self):
        if self._moisture_result is None:
            messagebox.showinfo("No model result", "Run the 1D prototype first.", parent=self)
            return
        path = filedialog.asksaveasfilename(title="Save spatial moisture history", defaultextension=".csv", initialfile="moisture_column_history.csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        import csv
        from dataclasses import asdict
        result = self._moisture_result
        totals = {}
        by_time = {}
        for row in result.samples:
            by_time.setdefault(row.time_s, []).append(row)
        for time_s, rows in by_time.items():
            totals[time_s] = {
                "column_evaporation_kg_m2_s": sum(row.local_evaporation_kg_m3_s for row in rows) * result.cell_width_m,
                "column_condensation_kg_m2_s": sum(row.local_condensation_kg_m3_s for row in rows) * result.cell_width_m,
            }
        try:
            with open(path, "w", newline="", encoding="utf-8") as stream:
                fields = list(asdict(result.samples[0])) + ["column_evaporation_kg_m2_s", "column_condensation_kg_m2_s"]
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                for row in result.samples:
                    values = asdict(row)
                    values.update(totals[row.time_s])
                    writer.writerow(values)
            metadata_path = Path(path).with_suffix(".metadata.json")
            metadata = {
                "app_version": self.APP_VERSION,
                "model": "experimental 1D planar green-sand moisture column",
                "run": getattr(self, "_moisture1d_run_metadata", {}),
                "boundary_time_range_s": [result.samples[0].time_s, result.samples[-1].time_s],
                "internal_steps": result.internal_steps,
                "rejected_transport_trials": result.rejected_transport_trials,
                "water_balance_error_kg_m2": result.water_balance_error_kg_m2,
                "energy_balance_error_j_m2": result.energy_balance_error_j_m2,
                "interpretation": "Research estimate; conservation residuals are bookkeeping checks, not physical validation.",
            }
            with open(metadata_path, "w", encoding="utf-8") as stream:
                json.dump(metadata, stream, indent=2)
            messagebox.showinfo("Spatial history exported", f"Saved {len(result.samples):,} cell/time rows to:\n{path}\n\nRun and material provenance:\n{metadata_path}", parent=self)
        except OSError as exc:
            messagebox.showerror("Could not export spatial history", str(exc), parent=self)

    def _run_moisture_3d(self):
        if self._moisture3d_busy:
            return
        if self._moisture3d_boundary is None and not self._moisture_boundary:
            messagebox.showinfo("No hot-face history", "Import a scalar interface-temperature history or map a HyperView nodal field first.", parent=self)
            return
        try:
            from foundry_app.moisture_solver_3d import MoistureGrid3DConfig, simulate_moisture_grid_3d
            v = {key: value.get().strip() for key, value in self.moisture_vars.items()}
            g = {}
            for key, variable in self.moisture3d_vars.items():
                value = variable.get()
                g[key] = value.strip() if isinstance(value, str) else value
            cavity_bounds = None
            cavity_shape, cavity_axis = "box", "z"
            length_x_m, length_y_m, length_z_m = float(g["length_x"]), float(g["length_y"]), float(g["length_z"])
            if self.moisture3d_vars["use_geometry_cavity"].get():
                boundary_values = None if self._moisture3d_boundary is None else self._moisture3d_boundary[1]
                if boundary_values is not None and getattr(boundary_values, "ndim", 1) not in (1, 2):
                    raise ValueError("Cavity mode needs a scalar interface-temperature history. The currently mapped HyperView data describes one external face only; import a scalar interface history instead.")
                geometry = {key: value.get().strip() for key, value in self.geo_vars.items()}
                cavity_shape = geometry["cavity_shape"]
                cavity_axis = geometry["cavity_axis"]
                mould_x, mould_y, mould_z = (float(geometry[key]) / 1000.0 for key in ("mould_x", "mould_y", "mould_z"))
                cavity_x, cavity_y, cavity_z = (float(geometry[key]) / 1000.0 for key in ("cavity_x", "cavity_y", "cavity_z"))
                offset_x = (mould_x - cavity_x) / 2 if geometry["offset_x"].lower() == "auto-centre" else float(geometry["offset_x"]) / 1000.0
                offset_y = (mould_y - cavity_y) / 2 if geometry["offset_y"].lower() == "auto-centre" else float(geometry["offset_y"]) / 1000.0
                bottom = float(geometry["bottom"]) / 1000.0
                check_cavity_enclosure(Dimensions3D(mould_x, mould_y, mould_z), Dimensions3D(cavity_x, cavity_y, cavity_z), cavity_offset_x_m=offset_x, cavity_offset_y_m=offset_y, cavity_bottom_m=bottom)
                length_x_m, length_y_m, length_z_m = mould_x, mould_y, mould_z
                cavity_bounds = (offset_x, offset_x + cavity_x, offset_y, offset_y + cavity_y, bottom, bottom + cavity_z)
            directional_values = [g[f"permeability_{axis}"] for axis in ("x", "y", "z")]
            if any(directional_values) and not all(directional_values):
                raise ValueError("Enter all three directional permeabilities Kx, Ky, and Kz, or leave all blank for the scalar isotropic value.")
            permeability_xyz = tuple(float(value) for value in directional_values) if all(directional_values) else None
            if not v["permeability"] and permeability_xyz is None:
                raise ValueError("Enter the scalar permeability or all three directional 3D permeabilities.")
            config = MoistureGrid3DConfig(
                length_x_m=length_x_m, length_y_m=length_y_m, length_z_m=length_z_m,
                cells_x=int(g["cells_x"]), cells_y=int(g["cells_y"]), cells_z=int(g["cells_z"]),
                dry_bulk_density_kg_m3=float(v["density"]), sand_cp_j_kgk=float(v["cp"]),
                sand_k_w_mk=float(v["conductivity"]), porosity=float(v["porosity"]),
                intrinsic_permeability_m2=float(v["permeability"]) if v["permeability"] else 0.0,
                initial_moisture_kg_per_kg_dry_sand=float(v["moisture"]),
                initial_temperature_c=float(v["initial_temp"]), ambient_temperature_c=float(v["ambient_temp"]),
                ambient_relative_humidity=float(v["relative_humidity"]),
                hot_face_contact_w_m2k=float(v["contact_h"]), outside_heat_transfer_w_m2k=float(v["outside_h"]),
                latent_heat_j_kg=float(v["latent"]), vapour_viscosity_pa_s=float(v["viscosity"]),
                max_time_step_s=float(v["max_dt"]), max_steps=int(v["max_steps"]),
                cavity_bounds_m=cavity_bounds,
                cavity_shape=cavity_shape, cavity_axis=cavity_axis,
                open_vapour_faces=tuple(face for face,variable in self._moisture3d_vent_face_vars.items() if variable.get()),
                permeability_xyz_m2=permeability_xyz,
                sand_property_table=self._moisture3d_property_table,
            )
            if self._moisture3d_boundary is not None:
                times, temperatures, source = self._moisture3d_boundary[:3]
            else:
                times, temperatures, source = self._moisture_boundary
            cavity_pressure = None
            if self._moisture3d_cavity_pressure is not None:
                if cavity_bounds is None:
                    raise ValueError("Enable cavity mode to use a cavity vapour-pressure history.")
                p_times, p_values, _p_source = self._moisture3d_cavity_pressure
                if times[0] < p_times[0] or times[-1] > p_times[-1]:
                    raise ValueError("Cavity water-vapour partial-pressure history must cover the full temperature-boundary time range; extrapolation is not allowed.")
                import numpy as np
                cavity_pressure = np.interp(times, p_times, p_values)
            config.validate()
            self._moisture3d_run_material_provenance = self._sand_property_provenance(
                config.dry_bulk_density_kg_m3, config.sand_cp_j_kgk, config.sand_k_w_mk,
                config.intrinsic_permeability_m2, config.permeability_xyz_m2)
            self._moisture3d_busy = True
            self._moisture3d_result = None
            self._moisture3d_result_source = None
            self._moisture3d_result_mapping = dict(self._moisture3d_mapping) if self._moisture3d_mapping else None
            self._moisture3d_result_cavity_pressure_source = self._moisture3d_cavity_pressure[2] if cavity_pressure is not None else None
            self._moisture3d_result_property_table_source = self._moisture3d_property_table_source if self._moisture3d_property_table is not None else None
            self.moisture3d_run_button.configure(state="disabled")
            self.moisture3d_report.delete("1.0", "end")
            self.moisture3d_report.insert("1.0", "Running the experimental 3D grid model…")
        except (ImportError, ValueError, TypeError) as exc:
            messagebox.showerror("Invalid 3D model input", str(exc), parent=self)
            return

        def worker():
            try:
                result = simulate_moisture_grid_3d(times, temperatures, config, cavity_vapour_pressure_pa=cavity_pressure)
                self.after(0, lambda result=result: self._finish_moisture_3d(result, None, source))
            except Exception as exc:
                self.after(0, lambda error=exc: self._finish_moisture_3d(None, error, source))
        threading.Thread(target=worker, daemon=True).start()

    def _import_cavity_wall_history(self):
        path = filedialog.askopenfilename(title="Choose six-wall temperature CSV", filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not path: return
        required = ("time_s", "x_min_c", "x_max_c", "y_min_c", "y_max_c", "z_min_c", "z_max_c")
        try:
            with open(path, newline="", encoding="utf-8-sig") as stream:
                reader = csv.DictReader(stream)
                headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
                if not set(required) <= set(headers):
                    raise ValueError("CSV needs columns: " + ",".join(required))
                times, values = [], []
                for line, row in enumerate(reader, start=2):
                    try:
                        t = float(row[headers["time_s"]])
                        walls = [float(row[headers[key]]) for key in required[1:]]
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f"Invalid numeric value on row {line}.") from exc
                    if not math.isfinite(t) or any(not math.isfinite(v) or v < 0 for v in walls):
                        raise ValueError(f"Row {line} contains a non-finite value or temperature below 0 °C.")
                    times.append(t); values.append(walls)
            if len(times) < 2 or any(b <= a for a, b in zip(times, times[1:])):
                raise ValueError("Provide at least two rows with strictly increasing time_s values.")
            self._moisture3d_boundary = (times, values, f"Six cavity-wall histories: {Path(path).name}", str(path))
            self._moisture3d_mapping = None
            self._moisture3d_result = None
            self._moisture3d_result_source = None
            messagebox.showinfo("Six-direction history loaded", f"Loaded {len(times)} time points. Column order is x_min, x_max, y_min, y_max, z_min, z_max. On curved cavities these are Cartesian direction sectors, not geometric wall patches. Values are assumed to be °C.", parent=self)
        except (OSError, ValueError, csv.Error) as exc:
            messagebox.showerror("Could not import six-wall history", str(exc), parent=self)

    def _import_cavity_pressure_history(self):
        path = filedialog.askopenfilename(
            title="Choose cavity vapour-pressure CSV",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        import csv
        try:
            times, pressures = [], []
            with open(path, newline="", encoding="utf-8-sig") as stream:
                reader = csv.DictReader(stream)
                headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
                if not {"time_s", "cavity_vapour_pressure_pa"} <= set(headers):
                    raise ValueError("CSV must contain time_s and cavity_vapour_pressure_pa columns (water-vapour partial pressure in Pa; total pressure including air is unsupported).")
                for line, row in enumerate(reader, start=2):
                    try:
                        time_s = float(row[headers["time_s"]])
                        pressure_pa = float(row[headers["cavity_vapour_pressure_pa"]])
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f"Invalid numeric value on row {line}.") from exc
                    if not math.isfinite(time_s) or not math.isfinite(pressure_pa) or pressure_pa < 0:
                        raise ValueError(f"Row {line} must contain finite time and non-negative water-vapour partial pressure values in Pa.")
                    times.append(time_s)
                    pressures.append(pressure_pa)
            if len(times) < 2 or any(b <= a for a, b in zip(times, times[1:])):
                raise ValueError("Provide at least two rows with strictly increasing time_s values.")
            self._moisture3d_cavity_pressure = (times, pressures, str(path))
            self._moisture3d_result = None
            messagebox.showinfo(
                "Cavity vapour-pressure history loaded",
                f"Loaded {len(times)} water-vapour partial-pressure samples. Values will be linearly interpolated to the temperature-history times. The supplied pressure is a boundary condition; it is not predicted by the model.",
                parent=self)
        except (OSError, ValueError, csv.Error) as exc:
            messagebox.showerror("Could not import cavity vapour-pressure history", str(exc), parent=self)

    def _clear_cavity_pressure_history(self):
        if self._moisture3d_cavity_pressure is None:
            messagebox.showinfo("No cavity vapour-pressure history", "The 3D cavity boundary is already gas-tight.", parent=self)
            return
        self._moisture3d_cavity_pressure = None
        self._moisture3d_result = None
        self._moisture3d_result_source = None
        messagebox.showinfo("Cavity vapour pressure cleared", "The next 3D cavity run will use gas-tight cavity walls.", parent=self)

    def _import_3d_sand_property_table(self):
        path = filedialog.askopenfilename(
            title="Choose shared temperature-dependent sand property CSV",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")], parent=self)
        if not path:
            return
        import csv
        try:
            rows = []
            with open(path, newline="", encoding="utf-8-sig") as stream:
                reader = csv.DictReader(stream)
                headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
                required = ("temperature_c", "cp_j_kgk", "conductivity_w_mk")
                if not set(required) <= set(headers):
                    raise ValueError("CSV must contain temperature_c, cp_j_kgk, and conductivity_w_mk columns.")
                for line, row in enumerate(reader, start=2):
                    try:
                        values = tuple(float(row[headers[key]]) for key in required)
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f"Invalid numeric property on row {line}.") from exc
                    if any(not math.isfinite(value) for value in values):
                        raise ValueError(f"Row {line} contains a non-finite value.")
                    rows.append(values)
            from foundry_app.moisture_solver_3d import MoistureGrid3DConfig
            candidate = tuple(rows)
            probe = MoistureGrid3DConfig(
                length_x_m=0.1, length_y_m=0.1, length_z_m=0.1,
                cells_x=2, cells_y=2, cells_z=2,
                dry_bulk_density_kg_m3=1500.0, sand_cp_j_kgk=800.0,
                sand_k_w_mk=0.8, porosity=0.35, intrinsic_permeability_m2=0.0,
                initial_moisture_kg_per_kg_dry_sand=0.03, initial_temperature_c=25.0,
                ambient_temperature_c=25.0, ambient_relative_humidity=0.5,
                hot_face_contact_w_m2k=100.0, outside_heat_transfer_w_m2k=10.0,
                sand_property_table=candidate)
            probe.validate()
            from foundry_app.moisture_solver_1d import MoistureColumnConfig
            column_probe = MoistureColumnConfig(
                thickness_m=0.1, cell_count=3, dry_bulk_density_kg_m3=1500.0,
                sand_cp_j_kgk=800.0, sand_k_w_mk=0.8, porosity=0.35,
                intrinsic_permeability_m2=0.0,
                initial_moisture_kg_per_kg_dry_sand=0.03,
                initial_temperature_c=25.0, ambient_temperature_c=25.0,
                ambient_relative_humidity=0.5, contact_heat_transfer_w_m2k=100.0,
                outside_heat_transfer_w_m2k=10.0, sand_property_table=candidate)
            column_probe.validate()
            self._moisture3d_property_table = candidate
            self._moisture3d_result = None
            self._moisture3d_property_table_source = str(path)
            messagebox.showinfo(
                "Sand property table loaded",
                f"Loaded {len(candidate)} Cp/k(T) rows from {candidate[0][0]:g} to {candidate[-1][0]:g} °C. Values are linearly interpolated and held at the nearest endpoint outside this range. Confirm density and measurement provenance separately.",
                parent=self)
        except (OSError, ValueError, ImportError, TypeError) as exc:
            messagebox.showerror("Could not import sand property table", str(exc), parent=self)

    def _clear_3d_sand_property_table(self):
        if self._moisture3d_property_table is None:
            messagebox.showinfo("No Cp/k(T) table", "Both moisture solvers are already using their scalar Cp and conductivity inputs.", parent=self)
            return
        self._moisture3d_property_table = None
        self._moisture3d_property_table_source = None
        self._moisture3d_result = None
        messagebox.showinfo("Cp/k(T) table cleared", "The next 1D and 3D runs will use scalar sand Cp and conductivity.", parent=self)

    def _choose_hyperview_mould_part(self, csv_path, subcase_id):
        from foundry_app.hyperview_mapping import list_hyperview_part_identities
        identities = list_hyperview_part_identities(csv_path, subcase_id=subcase_id)
        if not identities:
            confirmed = messagebox.askyesno(
                "Confirm source geometry",
                "This export has no component identity metadata. Confirm in HyperView that the selected subcase/result contains only the intended mould nodes before mapping it.",
                parent=self)
            return confirmed, None
        if len(identities) == 1:
            identity = identities[0]
        else:
            choices = "\n".join(
                f"{index}. ID={item[0] or '?'} | pool={item[1] or '?'} | name={item[2] or '?'}"
                for index, item in enumerate(identities, start=1))
            selected = simpledialog.askinteger(
                "Select mould component",
                "Choose the component containing the mould/sand nodes. Confirm component identity in HyperView first:\n\n"
                + choices,
                minvalue=1, maxvalue=len(identities), parent=self)
            if selected is None:
                return False, None
            identity = identities[selected - 1]
        label = f"ID={identity[0] or '?'} | pool={identity[1] or '?'} | name={identity[2] or '?'}"
        confirmed = messagebox.askyesno(
            "Confirm mould component",
            f"Use this component as the mould temperature field?\n\n{label}\n\nVerify the identity in HyperView; the app cannot infer whether this is sand or metal.",
            parent=self)
        return confirmed, identity if confirmed else None

    def _import_hyperview_face(self):
        path = filedialog.askopenfilename(
            title="Choose generated HyperView nodal CSV",
            filetypes=[("HyperView export CSV", "*.csv"), ("All files", "*.*")])
        if not path: return
        import csv
        subcase_id = None
        try:
            with open(path, newline="", encoding="utf-8-sig") as stream:
                reader = csv.DictReader(stream)
                headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
                result_type_header = headers.get("result_type")
                result_types = set()
                if "subcase_id" not in headers:
                    raise ValueError("HyperView export has no subcase_id column.")
                subcases = {}
                for row in reader:
                    if result_type_header:
                        result_type = str(row.get(result_type_header, "")).strip()
                        if result_type:
                            result_types.add(result_type.casefold())
                    sid = str(row[headers["subcase_id"]]).strip()
                    label_key = headers.get("subcase_label_raw")
                    label = str(row[label_key]).strip() if label_key else ""
                    if sid:
                        subcases.setdefault(sid, label)
                if not subcases:
                    raise ValueError("HyperView export contains no subcase IDs.")
                if len(subcases) > 1:
                    choices = "\n".join(f"{sid}: {label}" for sid, label in subcases.items())
                    subcase_id = simpledialog.askstring(
                        "Select result subcase",
                        "This export contains multiple result subcases. Enter the subcase ID to map:\n\n" + choices,
                        initialvalue=next(iter(subcases)), parent=self)
                    if subcase_id is None: return
                    subcase_id = subcase_id.strip()
                    if subcase_id not in subcases:
                        raise ValueError(f"Subcase {subcase_id!r} is not present in the selected export.")
                else:
                    subcase_id = next(iter(subcases))
                if result_type_header and result_types not in ({"temperature"}, {"mold temperature"}):
                    raise ValueError("Thermal mapping requires rows tagged only as Temperature or only as Mold Temperature; found: " + (", ".join(sorted(result_types)) if result_types else "no result type tags"))
                if not result_type_header and not messagebox.askyesno(
                        "Confirm legacy HyperView result type",
                        "This CSV has no result_type tag. Confirm in HyperView that its contour values are Temperature or Mold Temperature before mapping them as a thermal boundary. Also confirm the selected component is the mould.",
                        parent=self):
                    return
        except (OSError, ValueError, csv.Error) as exc:
            messagebox.showerror("Could not inspect HyperView export", str(exc), parent=self)
            return
        try:
            part_confirmed, source_part_identity = self._choose_hyperview_mould_part(path, subcase_id)
            if not part_confirmed:
                return
        except (OSError, ValueError, csv.Error) as exc:
            messagebox.showerror("Could not inspect HyperView components", str(exc), parent=self)
            return
        axis = simpledialog.askstring("Source plane axis", "Which source coordinate axis is normal to the hot-face node plane? (x/y/z)", initialvalue="x", parent=self)
        if not axis: return
        axis = axis.strip().lower()
        length_unit = simpledialog.askstring("Coordinate unit", "Raw HyperView coordinate unit (m, cm, or mm):", initialvalue="mm", parent=self)
        if not length_unit: return
        length_unit = length_unit.strip().lower()
        default_tolerance = {"m": "0.00005", "cm": "0.005", "mm": "0.05"}.get(length_unit, "0.05")
        plane = simpledialog.askfloat("Plane position", f"Source {axis}-coordinate of the target plane, in {length_unit}:", parent=self)
        if plane is None: return
        tolerance = simpledialog.askfloat("Plane tolerance", f"Maximum distance from that plane, in {length_unit}:", initialvalue=float(default_tolerance), minvalue=0.0, parent=self)
        if tolerance is None: return
        use_time_map = messagebox.askyesno("Simulation time mapping", "Do you have an explicit subcase/simulation → time_s mapping CSV? Choose Yes for frame IDs or non-time labels.", parent=self)
        time_map_path = None
        if use_time_map:
            create_template = messagebox.askyesno(
                "Explicit time map",
                "Create a blank subcase_id,simulation_id,time_s template from this export? Fill in documented physical seconds, then import the field and completed map.",
                parent=self)
            if create_template:
                template_path = filedialog.asksaveasfilename(
                    title="Save blank physical-time map template", defaultextension=".csv",
                    initialfile="hyperview_time_mapping_template.csv", filetypes=[("CSV", "*.csv")])
                if not template_path: return
                try:
                    from foundry_app.hyperview_mapping import write_simulation_time_map_template
                    write_simulation_time_map_template(path, template_path)
                    messagebox.showinfo("Time-map template created", f"Fill the time_s column with physical times from the solver record, then import again and choose the completed mapping file.\n\n{template_path}", parent=self)
                except (ImportError, OSError, ValueError, csv.Error) as exc:
                    messagebox.showerror("Could not create time map", str(exc), parent=self)
                return
            time_map_path = filedialog.askopenfilename(
                title="Choose completed subcase/simulation time mapping CSV",
                filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
            if not time_map_path: return
            time_unit = "mapped"
        else:
            time_unit = simpledialog.askstring("Simulation time unit", "Numeric HyperView labels represent what unit? (s/ms/min/h)", initialvalue="s", parent=self)
            if not time_unit: return
        temp_unit = simpledialog.askstring("Temperature unit", "Raw HyperView contour values use what unit? (C/K/F)", initialvalue="C", parent=self)
        if not temp_unit: return
        swap_axes = messagebox.askyesno("Face orientation", "Swap the two source in-plane axes when mapping onto model y/z?", parent=self)
        flip_u = messagebox.askyesno("Face orientation", "Reverse the mapped model y direction?", parent=self)
        flip_v = messagebox.askyesno("Face orientation", "Reverse the mapped model z direction?", parent=self)
        try:
            from foundry_app.hyperview_mapping import map_hyperview_nodes_to_hot_face
            time_mapping = None
            if time_map_path:
                with open(time_map_path, newline="", encoding="utf-8-sig") as stream:
                    reader = csv.DictReader(stream)
                    headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
                    if not {"simulation_id", "time_s"} <= set(headers):
                        raise ValueError("Time map CSV must have simulation_id and time_s columns.")
                    time_mapping = {}
                    for line_number, row in enumerate(reader, start=2):
                        sim_id = str(row[headers["simulation_id"]]).strip()
                        row_subcase = str(row[headers["subcase_id"]]).strip() if "subcase_id" in headers else ""
                        time_s = float(row[headers["time_s"]])
                        if not sim_id or not math.isfinite(time_s):
                            raise ValueError(f"Invalid simulation_id/time_s at mapping row {line_number}.")
                        frame_key = f"{row_subcase}::{sim_id}" if "subcase_id" in headers else sim_id
                        if frame_key in time_mapping:
                            raise ValueError(f"Duplicate subcase/simulation key {frame_key!r} in time map.")
                        time_mapping[frame_key] = time_s
            g = {key: value.get().strip() for key, value in self.moisture3d_vars.items()}
            mapped = map_hyperview_nodes_to_hot_face(
                path, target_cells_y=int(g["cells_y"]), target_cells_z=int(g["cells_z"]),
                target_length_y_m=float(g["length_y"]), target_length_z_m=float(g["length_z"]),
                coordinate_axis_normal=axis, plane_position=plane, plane_tolerance=tolerance,
                coordinate_unit=length_unit, time_unit=time_unit.strip().lower(),
                temperature_unit=temp_unit.strip(), time_mapping=time_mapping,
                subcase_id=subcase_id, source_part_identity=source_part_identity,
                swap_in_plane_axes=swap_axes, flip_u=flip_u, flip_v=flip_v)
            note = f"{Path(path).name}; {mapped.mapping_note}; max nearest-node distance={mapped.max_nearest_node_distance_m:.6g} m"
            self._moisture3d_boundary = (list(mapped.times_s), mapped.temperatures_c, note, str(path))
            self._moisture3d_mapping = {
                "coordinate_axis_normal": axis, "plane_position": plane, "plane_tolerance": tolerance,
                "coordinate_unit": length_unit, "time_unit": time_unit.strip().lower(),
                "temperature_unit": temp_unit.strip().upper(),
                "subcase_id": subcase_id or "",
                "source_part_identity": mapped.source_part_identity,
                "swap_in_plane_axes": swap_axes, "flip_u": flip_u, "flip_v": flip_v,
                "explicit_time_map": str(time_map_path) if time_map_path else "",
            }
            self._moisture3d_result = None
            self._moisture3d_result_source = None
            messagebox.showinfo(
                "Spatial face history mapped",
                f"Selected {mapped.source_node_count:,} source nodes on the chosen plane.\n"
                f"Mapped {len(mapped.times_s)} times onto a {int(g['cells_z'])} × {int(g['cells_y'])} hot-face grid.\n"
                f"Time range: {mapped.times_s[0]:.6g}–{mapped.times_s[-1]:.6g} s.\n"
                f"Maximum nearest source-node distance: {mapped.max_nearest_node_distance_m:.6g} m.\n\n"
                "Check the selected node plane, source-axis orientation, units, time labels, and point coverage against HyperView before running.", parent=self)
        except (ImportError, OSError, ValueError, TypeError, csv.Error) as exc:
            messagebox.showerror("Could not map HyperView field", str(exc), parent=self)

    def _import_hyperview_cavity_walls(self):
        if not self.moisture3d_vars["use_geometry_cavity"].get():
            messagebox.showerror(
                "Cavity mode required",
                "Enable cavity mode before mapping six cavity-wall fields.",
                parent=self,
            )
            return
        if self.geo_vars["cavity_shape"].get() != "box":
            messagebox.showerror(
                "Spatial cavity mapping requires a box",
                "The six-plane HyperView mapper follows the six faces of a box cavity. Use a shared or six-direction history for a cylindrical or spherical voxel cavity.",
                parent=self,
            )
            return
        path = filedialog.askopenfilename(
            title="Choose generated HyperView nodal CSV",
            filetypes=[("HyperView export CSV", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        import csv
        try:
            with open(path, newline="", encoding="utf-8-sig") as stream:
                reader = csv.DictReader(stream)
                headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
                if not {"subcase_id", "subcase_label_raw"} <= set(headers):
                    raise ValueError("Generated HyperView CSV must include subcase_id and subcase_label_raw columns.")
                result_type_header = headers.get("result_type")
                result_types = set()
                subcases = {}
                for row in reader:
                    if result_type_header:
                        result_type = str(row.get(result_type_header, "")).strip()
                        if result_type:
                            result_types.add(result_type.casefold())
                    sid = str(row[headers["subcase_id"]]).strip()
                    label = str(row[headers["subcase_label_raw"]]).strip()
                    if sid:
                        subcases.setdefault(sid, label)
            if result_type_header and result_types not in ({"temperature"}, {"mold temperature"}):
                raise ValueError("Thermal mapping requires rows tagged only as Temperature or only as Mold Temperature; found: " + (", ".join(sorted(result_types)) if result_types else "no result type tags"))
            if not result_type_header and not messagebox.askyesno(
                    "Confirm legacy HyperView result type",
                    "This CSV has no result_type tag. Confirm in HyperView that its contour values are Temperature or Mold Temperature before mapping them to cavity walls. Also confirm the selected component is the mould.",
                    parent=self):
                return
            if not subcases:
                raise ValueError("No result subcase IDs were found in the selected CSV.")
            subcase_id = next(iter(subcases))
            if len(subcases) > 1:
                choices = "\n".join(f"{sid}: {label}" for sid, label in subcases.items())
                selected = simpledialog.askstring(
                    "Select result subcase",
                    "Enter the subcase ID containing the six cavity-wall temperature histories:\n\n" + choices,
                    initialvalue=subcase_id, parent=self)
                if selected is None:
                    return
                subcase_id = selected.strip()
                if subcase_id not in subcases:
                    raise ValueError(f"Subcase {subcase_id!r} is not present in the selected export.")

            part_confirmed, source_part_identity = self._choose_hyperview_mould_part(path, subcase_id)
            if not part_confirmed:
                return

            geometry = {key: value.get().strip() for key, value in self.geo_vars.items()}
            mould_x, mould_y, mould_z = (float(geometry[key]) / 1000.0 for key in ("mould_x", "mould_y", "mould_z"))
            cavity_x, cavity_y, cavity_z = (float(geometry[key]) / 1000.0 for key in ("cavity_x", "cavity_y", "cavity_z"))
            offset_x = (mould_x - cavity_x) / 2 if geometry["offset_x"].lower() == "auto-centre" else float(geometry["offset_x"]) / 1000.0
            offset_y = (mould_y - cavity_y) / 2 if geometry["offset_y"].lower() == "auto-centre" else float(geometry["offset_y"]) / 1000.0
            bottom = float(geometry["bottom"]) / 1000.0
            check_cavity_enclosure(
                Dimensions3D(mould_x, mould_y, mould_z),
                Dimensions3D(cavity_x, cavity_y, cavity_z),
                cavity_offset_x_m=offset_x, cavity_offset_y_m=offset_y,
                cavity_bottom_m=bottom)
            cavity_bounds = (offset_x, offset_x + cavity_x, offset_y,
                             offset_y + cavity_y, bottom, bottom + cavity_z)

            length_unit = simpledialog.askstring(
                "Cast coordinate units",
                "Raw HyperView coordinate units (m, cm, or mm). Coordinates must share the Geometry tab mould origin and axes:",
                initialvalue="mm", parent=self)
            if not length_unit:
                return
            length_unit = length_unit.strip().lower()
            tolerance_default = {"m": "0.00005", "cm": "0.005", "mm": "0.05"}.get(length_unit, "0.05")
            plane_tolerance = simpledialog.askfloat(
                "Cavity surface tolerance",
                f"Maximum source-coordinate distance from each of the six Geometry-tab cavity planes, in {length_unit}:",
                initialvalue=float(tolerance_default), minvalue=0.0, parent=self)
            if plane_tolerance is None:
                return

            use_time_map = messagebox.askyesno(
                "Simulation time mapping",
                "Use a completed subcase_id,simulation_id,time_s CSV? Choose Yes for frame IDs or non-time labels.",
                parent=self)
            time_mapping = None
            time_map_path = None
            if use_time_map:
                create_template = messagebox.askyesno(
                    "Explicit time map",
                    "Create a blank physical-time mapping template from this export? Fill time_s from documented solver times, then repeat this mapping step.",
                    parent=self)
                if create_template:
                    template_path = filedialog.asksaveasfilename(
                        title="Save physical-time map template", defaultextension=".csv",
                        initialfile="hyperview_time_mapping_template.csv",
                        filetypes=[("CSV", "*.csv")])
                    if not template_path:
                        return
                    from foundry_app.hyperview_mapping import write_simulation_time_map_template
                    write_simulation_time_map_template(path, template_path)
                    messagebox.showinfo(
                        "Time-map template created",
                        "Fill time_s with physical times from the solver record, then repeat the six-wall mapping and select the completed map.\n\n" + template_path,
                        parent=self)
                    return
                time_map_path = filedialog.askopenfilename(
                    title="Choose completed physical-time map",
                    filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
                if not time_map_path:
                    return
                with open(time_map_path, newline="", encoding="utf-8-sig") as stream:
                    reader = csv.DictReader(stream)
                    map_headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
                    if not {"simulation_id", "time_s"} <= set(map_headers):
                        raise ValueError("Time map CSV must include simulation_id and time_s columns.")
                    time_mapping = {}
                    for line_number, row in enumerate(reader, start=2):
                        sim_id = str(row[map_headers["simulation_id"]]).strip()
                        row_subcase = str(row[map_headers["subcase_id"]]).strip() if "subcase_id" in map_headers else ""
                        time_s = float(row[map_headers["time_s"]])
                        if not sim_id or not math.isfinite(time_s):
                            raise ValueError(f"Invalid simulation_id/time_s at time-map row {line_number}.")
                        key = f"{row_subcase}::{sim_id}" if "subcase_id" in map_headers else sim_id
                        if key in time_mapping:
                            raise ValueError(f"Duplicate subcase/simulation key {key!r} in time map.")
                        time_mapping[key] = time_s
                time_unit = "mapped"
            else:
                time_unit = simpledialog.askstring(
                    "Simulation time unit", "Numeric HyperView labels represent what unit? (s/ms/min/h)",
                    initialvalue="s", parent=self)
                if not time_unit:
                    return
                time_unit = time_unit.strip().lower()
            temperature_unit = simpledialog.askstring(
                "Temperature unit", "Raw HyperView contour values use what unit? (C/K/F)",
                initialvalue="C", parent=self)
            if not temperature_unit:
                return

            g = {key: value.get().strip() for key, value in self.moisture3d_vars.items()}
            from foundry_app.hyperview_mapping import map_hyperview_nodes_to_cavity_walls
            mapped = map_hyperview_nodes_to_cavity_walls(
                path, cavity_bounds_m=cavity_bounds,
                block_lengths_m=(mould_x, mould_y, mould_z),
                target_cells_x=int(g["cells_x"]), target_cells_y=int(g["cells_y"]), target_cells_z=int(g["cells_z"]),
                coordinate_unit=length_unit, plane_tolerance=plane_tolerance,
                temperature_unit=temperature_unit.strip(), time_unit=time_unit,
                time_mapping=time_mapping, subcase_id=subcase_id,
                source_part_identity=source_part_identity)
            nearest = ", ".join(f"{wall} {distance:.5g} m" for wall, distance in mapped.maximum_nearest_node_distance_m.items())
            note = f"{Path(path).name}; {mapped.mapping_note}; max nearest distances: {nearest}"
            self._moisture3d_boundary = (list(mapped.times_s), mapped.wall_temperatures_c, note, str(path))
            self._moisture3d_mapping = {
                "mapping_type": "six spatial cavity-wall fields",
                "subcase_id": subcase_id,
                "coordinate_unit": length_unit,
                "plane_tolerance": plane_tolerance,
                "time_unit": time_unit,
                "temperature_unit": temperature_unit.strip().upper(),
                "explicit_time_map": str(time_map_path) if time_map_path else "",
                "source_part_identity": mapped.source_part_identity,
                "cavity_bounds_m": list(cavity_bounds),
                "source_node_counts": mapped.source_node_counts,
                "maximum_nearest_node_distance_m": mapped.maximum_nearest_node_distance_m,
            }
            self._moisture3d_result = None
            self._moisture3d_result_source = None
            self.moisture3d_report.delete("1.0", "end")
            self.moisture3d_report.insert(
                "1.0",
                f"Mapped spatial temperatures to all six cavity walls for {len(mapped.times_s)} times, subcase {subcase_id}.\n"
                f"Nodes by wall: {mapped.source_node_counts}\n"
                f"Maximum nearest-node distances (m): {mapped.maximum_nearest_node_distance_m}\n"
                f"Time range: {mapped.times_s[0]:.6g}–{mapped.times_s[-1]:.6g} s.\n\n"
                "This requires the Cast mesh coordinates to use the mould axes and origin entered in Geometry. It uses IDW interpolation on each cavity face, no mesh-conformal registration, and no metal/steam coupling. Review units, face positions and point values in HyperView before running.")
        except (ImportError, OSError, ValueError, TypeError, csv.Error) as exc:
            messagebox.showerror("Could not map cavity-wall fields", str(exc), parent=self)

    def _finish_moisture_3d(self, result, error, source):
        self._moisture3d_busy = False
        self.moisture3d_run_button.configure(state="normal")
        self.moisture3d_report.delete("1.0", "end")
        if error is not None:
            self._moisture3d_result = None
            self._moisture3d_result_source = None
            self.moisture3d_report.insert("1.0", f"MODEL STOPPED\n{error}\n\nNo completed result was saved.")
            return
        self._moisture3d_result = result
        self._moisture3d_result_source = source
        water_tol = max(1e-12, 1e-8 * result.initial_water_kg)
        energy_tol = 1e-6 * max(abs(result.initial_energy_j), abs(result.net_boundary_heat_j), 1.0)
        water_status = "WITHIN BOOKKEEPING TOLERANCE" if abs(result.water_balance_error_kg) <= water_tol else "CHECK: OUTSIDE BOOKKEEPING TOLERANCE"
        energy_status = "WITHIN INCLUDED-TERM BOOKKEEPING TOLERANCE" if abs(result.energy_balance_error_j) <= energy_tol else "CHECK: OUTSIDE INCLUDED-TERM BOOKKEEPING TOLERANCE"
        cell_volume = math.prod(result.lengths_m) / (result.grid_shape[0] * result.grid_shape[1] * result.grid_shape[2])
        evaporation_rate = float(result.evaporation_kg_m3_s[-1][result.sand_mask].sum() * cell_volume)
        condensation_rate = float(result.condensation_kg_m3_s[-1][result.sand_mask].sum() * cell_volume)
        cavity_peak_frame = int(max(range(len(result.cavity_exchange_rate_kg_s)), key=lambda i: abs(result.cavity_exchange_rate_kg_s[i])))
        permeability_summary = (f"scalar isotropic K={result.config.intrinsic_permeability_m2:.6g} m²"
                               if result.config.permeability_xyz_m2 is None else
                               "diagonal Kx/Ky/Kz=" + "/".join(f"{value:.6g}" for value in result.config.permeability_xyz_m2) + " m²")
        cell_count = result.grid_shape[0] * result.grid_shape[1] * result.grid_shape[2]
        sand_cells = int(result.sand_mask.sum())
        open_faces = ", ".join(result.config.open_vapour_faces) if result.config.open_vapour_faces else "none (closed to ambient vapour exchange)"
        domain_label = f"voxelized {result.config.cavity_shape} cavity in sand mould" if result.config.cavity_bounds_m is not None else "all-sand block"
        if result.config.cavity_bounds_m is not None:
            mapping_type = (self._moisture3d_result_mapping or {}).get("mapping_type", "")
            if mapping_type == "six spatial cavity-wall fields":
                wall_mode = "six spatially varying mapped cavity-wall fields"
            elif "six" in str(source).lower() or "averaged to cavity walls" in str(source).lower():
                wall_mode = ("six separate uniform-per-wall histories" if result.config.cavity_shape == "box"
                             else "six uniform Cartesian-direction interface histories")
            else:
                wall_mode = "one prescribed history shared by all cavity walls"
            cavity_flow_note = ("user-prescribed cavity water-vapour partial-pressure boundary with Darcy mass exchange" if result.cavity_pressure_history_pa is not None else "gas-tight cavity faces")
            property_note = "piecewise-linear Cp/k(T) with endpoint holds" if result.config.sand_property_table is not None else "constant sand properties"
            model_limits = f"Voxelized {result.config.cavity_shape} cavity with {wall_mode}; {cavity_flow_note}; external block faces lose heat by convection; pure-steam Darcy flow; instantaneous equilibrium; {property_note}."
        else:
            property_note = "piecewise-linear Cp/k(T) with endpoint holds" if result.config.sand_property_table is not None else "constant sand properties"
            model_limits = f"Uniform all-sand Cartesian block, one prescribed hot x-min face, ambient convection on five other faces, pure-steam Darcy flow, instantaneous equilibrium, {property_note}."
        sand_temperature = result.temperature_c[-1][result.sand_mask]
        sand_pressure = result.vapour_partial_pressure_pa[-1][result.sand_mask]
        self.moisture3d_report.insert("1.0", f"Completed experimental 3D {domain_label} run from {source}\n"
            f"Grid (z,y,x): {result.grid_shape}; total cells: {cell_count:,}; sand cells: {sand_cells:,}; accepted steps: {result.internal_steps:,}; rejected transport trials: {result.rejected_transport_trials:,}\n"
            f"Final time: {result.times_s[-1]:.6g} s; max sand temperature: {sand_temperature.max():.6g} °C; max sand vapour pressure: {sand_pressure.max():.6g} Pa\n"
            f"Permeability used: {permeability_summary}\n"
            f"Sand thermal properties: {property_note}; table source: {getattr(self, '_moisture3d_result_property_table_source', None) or 'scalar inputs'}\n"
            f"Configured vapour-open mould faces: {open_faces}\n"
            f"Final output-interval gross evaporation: {evaporation_rate:.6g} kg/s; condensation: {condensation_rate:.6g} kg/s\n"
            f"Cumulative net venting: {result.cumulative_vented_kg:.6g} kg\n"
            f"Final-interval net sand-to-cavity transfer: {result.cavity_exchange_rate_kg_s[-1]:.6g} kg/s; largest-magnitude interval: {result.cavity_exchange_rate_kg_s[cavity_peak_frame]:.6g} kg/s at {result.times_s[cavity_peak_frame]:.6g} s\n"
            f"Cumulative net sand-to-cavity vapour transfer: {result.cumulative_cavity_exchange_kg:.6g} kg (signed; pressure is prescribed, not solved)\n"
            f"Water balance: {water_status}; residual {result.water_balance_error_kg:.6g} kg (tolerance {water_tol:.3g})\n"
            f"Included-term energy balance: {energy_status}; residual {result.energy_balance_error_j:.6g} J (tolerance {energy_tol:.3g})\n\n"
            f"Limits: {model_limits} No metal energy balance, air mixture, capillary/bound water, non-equilibrium kinetics, gas sensible heat, or experimental validation. The cavity is voxelized by cell-centre inclusion and is not mesh-conformal. Bookkeeping is not validation.")

    def _export_moisture_regions(self):
        import csv
        result=self._moisture3d_result
        if result is None:
            return messagebox.showinfo("No 3D result","Complete a 3D run first.",parent=self)
        definitions=filedialog.askopenfilename(title="Choose axis-aligned region CSV",filetypes=[("CSV","*.csv"),("All files","*.*")])
        if not definitions:
            if messagebox.askyesno("Create region template?","Create a CSV template containing one region spanning the current model block? Edit or add rows, then choose it here.",parent=self):
                template=filedialog.asksaveasfilename(title="Save region definitions template",defaultextension=".csv",initialfile="moisture_regions_template.csv",filetypes=[("CSV","*.csv")])
                if template:
                    with open(template,"w",newline="",encoding="utf-8") as stream:
                        writer=csv.writer(stream); writer.writerow(("region","x_min_m","x_max_m","y_min_m","y_max_m","z_min_m","z_max_m"))
                        writer.writerow(("ROI_1",0,result.lengths_m[0],0,result.lengths_m[1],0,result.lengths_m[2]))
                    messagebox.showinfo("Template created","Edit/add regions as axis-aligned bounds in metres, then select the edited file and export again.",parent=self)
            return
        try:
            with open(definitions,newline="",encoding="utf-8-sig") as stream:
                reader=csv.DictReader(stream)
                required=("region","x_min_m","x_max_m","y_min_m","y_max_m","z_min_m","z_max_m")
                headers={str(h).strip().lower():h for h in (reader.fieldnames or [])}
                if not set(required)<=set(headers):
                    raise ValueError("Region CSV needs columns: "+",".join(required))
                regions={}
                for line,row in enumerate(reader,start=2):
                    name=str(row[headers["region"]]).strip()
                    if not name or name in regions:
                        raise ValueError(f"Region name is blank or repeated on row {line}.")
                    regions[name]=tuple(float(row[headers[key]]) for key in required[1:])
            from foundry_app.moisture_solver_3d import integrate_moisture_regions
            rows=integrate_moisture_regions(result,regions)
            destination=filedialog.asksaveasfilename(title="Save regional evaporation/condensation rates",defaultextension=".csv",initialfile="moisture_region_rates.csv",filetypes=[("CSV","*.csv")])
            if not destination: return
            fields=("time_s","state_time_basis","interval_start_s","interval_end_s","interval_duration_s","rate_basis","region","sand_cells","mean_temperature_c","maximum_temperature_c","maximum_vapour_pressure_pa","liquid_water_inventory_kg","vapour_water_inventory_kg","gross_evaporation_kg_s","gross_condensation_kg_s","net_phase_transfer_to_vapour_kg_s","gross_evaporation_interval_kg","gross_condensation_interval_kg","net_phase_transfer_interval_kg")
            with open(destination,"w",newline="",encoding="utf-8") as stream:
                writer=csv.DictWriter(stream,fieldnames=fields); writer.writeheader(); writer.writerows(rows)
            metadata_path=Path(destination).with_suffix(".metadata.json")
            metadata={"app_version":self.APP_VERSION,"model":"experimental 3D green-sand moisture grid",
                      "configuration":result.config.__dict__,"region_bounds_m":regions,
                      "internal_steps":result.internal_steps,
                      "rejected_transport_trials":result.rejected_transport_trials,
                      "sand_property_provenance":getattr(self,"_moisture3d_run_material_provenance",{}),
                      "selected_vapour_open_faces":list(result.config.open_vapour_faces),
                      "source_boundary":self._moisture3d_result_source,
                      "state_time_basis":"temperature, vapour pressure and water inventories are snapshots at time_s",
                      "regional_rate_basis":"interval average ending at each output time; initial output frame is zero",
                      "interpretation":"Regional gross evaporation/condensation are integrated model phase-change source terms, not vented flow or validated production predictions.",
                      "spatial_rule":"Cell-centre inclusion; only sand cells counted."}
            with open(metadata_path,"w",encoding="utf-8") as stream:
                json.dump(metadata,stream,indent=2,default=list)
            messagebox.showinfo("Regional rates exported",f"Saved {len(rows):,} region/time rows, including the total sand domain, plus configuration metadata. Rates are model phase-change source terms, not vented flow.\n\n{destination}",parent=self)
        except (OSError,ValueError,ImportError,csv.Error) as exc:
            messagebox.showerror("Could not export regional rates",str(exc),parent=self)

    def _export_cavity_moisture_layer(self):
        result = self._moisture3d_result
        if result is None:
            return messagebox.showinfo("No 3D result", "Complete a 3D run first.", parent=self)
        if result.config.cavity_bounds_m is None:
            return messagebox.showinfo("No cavity in result", "Run the 3D model with a Geometry-tab cavity enabled first.", parent=self)
        threshold = simpledialog.askfloat(
            "Moisture enrichment threshold",
            "Minimum liquid-water increase above the initial mobile-moisture level (kg water/kg dry sand):",
            initialvalue=0.01, minvalue=1e-9, parent=self)
        if threshold is None:
            return
        path = filedialog.asksaveasfilename(
            title="Save cavity-interface moisture-enrichment diagnostic", defaultextension=".csv",
            initialfile="cavity_interface_moisture_enrichment.csv", filetypes=[("CSV", "*.csv")], parent=self)
        if not path:
            return
        try:
            import csv
            from foundry_app.moisture_layers import analyze_cavity_interface_moisture_enrichment
            rows, metadata = analyze_cavity_interface_moisture_enrichment(
                result, excess_water_kg_per_kg_dry=threshold)
            metadata.update({
                "app_version": self.APP_VERSION,
                "configuration": result.config.__dict__,
                "internal_steps": result.internal_steps,
                "rejected_transport_trials": result.rejected_transport_trials,
                "sand_property_provenance": getattr(self, "_moisture3d_run_material_provenance", {}),
                "temperature_property_table_source": getattr(self, "_moisture3d_result_property_table_source", None),
                "temperature_property_table": None if result.config.sand_property_table is None else [list(row) for row in result.config.sand_property_table],
                "source_boundary": self._moisture3d_result_source,
                "spatial_boundary_mapping": self._moisture3d_result_mapping,
                "units": {"time": "s", "thickness": "m", "water fraction": "kg/kg dry sand"},
            })
            with open(path, "w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            metadata_path = Path(path).with_suffix(".metadata.json")
            with open(metadata_path, "w", encoding="utf-8") as stream:
                json.dump(metadata, stream, indent=2, default=list)
            messagebox.showinfo(
                "Moisture-enrichment diagnostic exported",
                f"Saved {len(rows)} time/orientation summaries for the voxelized cavity interface. For curved shapes, orientation bins combine separate patches and are not physical walls. The thresholded band is grid-resolution dependent and is not a measured condensation boundary.\n\nCSV: {path}\nAssumptions: {metadata_path}",
                parent=self)
        except (OSError, ValueError, TypeError, ImportError, csv.Error) as exc:
            messagebox.showerror("Could not analyze cavity moisture enrichment", str(exc), parent=self)

    def _compare_moisture_samples(self, dimensions):
        result = self._moisture_result if dimensions == 1 else self._moisture3d_result
        if result is None:
            return messagebox.showinfo("No moisture result", f"Complete the {dimensions}D run first.", parent=self)
        path = filedialog.askopenfilename(
            title="Choose gravimetric moisture-sample CSV",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")], parent=self)
        if not path:
            if messagebox.askyesno("Create moisture-sample template?", "Create a CSV template with the required explicit-unit columns?", parent=self):
                template = filedialog.asksaveasfilename(
                    title="Save moisture-sample template", defaultextension=".csv",
                    initialfile=f"moisture_sample_validation_{dimensions}d_template.csv", filetypes=[("CSV", "*.csv")], parent=self)
                if template:
                    import csv
                    with open(template, "w", newline="", encoding="utf-8") as stream:
                        columns = (("sample_id", "time_s", "x_m", "moisture_kg_per_kg_dry_sand", "measurement_basis")
                                   if dimensions == 1 else
                                   ("sample_id", "time_s", "x_m", "y_m", "z_m", "moisture_kg_per_kg_dry_sand", "measurement_basis"))
                        csv.writer(stream).writerow(columns)
                    messagebox.showinfo("Template created", "Enter coordinates and time in metres and seconds. measurement_basis must be mobile_liquid or total_mobile_water.", parent=self)
            return
        if dimensions == 1:
            default_tolerance = result.cell_width_m / 2
        else:
            nz, ny, nx = result.grid_shape
            dx, dy, dz = (result.lengths_m[0] / nx, result.lengths_m[1] / ny, result.lengths_m[2] / nz)
            default_tolerance = math.sqrt(dx * dx + dy * dy + dz * dz) / 2
        tolerance = simpledialog.askfloat(
            "Moisture sample mapping tolerance",
            "Maximum distance from each sample location to a sand-cell centre (m):",
            initialvalue=default_tolerance,
            minvalue=0, parent=self)
        if tolerance is None:
            return
        destination = filedialog.asksaveasfilename(
            title="Save moisture comparison", defaultextension=".csv",
            initialfile="moisture_validation_comparison.csv", filetypes=[("CSV", "*.csv")], parent=self)
        if not destination:
            return
        try:
            import csv
            from foundry_app.moisture_validation import (
                read_moisture_samples_csv, compare_1d_moisture_samples,
                compare_3d_moisture_samples,
            )
            observations = read_moisture_samples_csv(path, dimensions=dimensions)
            if dimensions == 1:
                run = getattr(self, "_moisture1d_run_metadata", {})
                config = run.get("configuration", {})
                rows, metadata = compare_1d_moisture_samples(
                    result, observations,
                    dry_bulk_density_kg_m3=float(config["dry_bulk_density_kg_m3"]),
                    max_mapping_distance_m=tolerance)
                metadata.update({
                    "model_configuration": config,
                    "model_boundary_source": run.get("boundary_history_source"),
                    "sand_property_provenance": run.get("sand_property_provenance", {}),
                })
            else:
                rows, metadata = compare_3d_moisture_samples(
                    result, observations, max_mapping_distance_m=tolerance)
                metadata.update({
                    "model_configuration": result.config.__dict__,
                    "model_boundary_source": self._moisture3d_result_source,
                    "sand_property_provenance": getattr(self, "_moisture3d_run_material_provenance", {}),
                })
            metadata.update({
                "app_version": self.APP_VERSION,
                "model_dimensions": dimensions,
                "internal_steps": result.internal_steps,
                "rejected_transport_trials": result.rejected_transport_trials,
                "measurement_file": str(Path(path).resolve()),
                "validation_status": "comparison only; no acceptance criteria or validation gate has been passed",
            })
            with open(destination, "w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            metadata_path = Path(destination).with_suffix(".metadata.json")
            with open(metadata_path, "w", encoding="utf-8") as stream:
                json.dump(metadata, stream, indent=2, default=list)
            metric_summary = "\n".join(
                f"{item['measurement_basis']}: n={item['sample_count']}, MAE={item['mean_absolute_error_kg_per_kg_dry_sand']:.5g} kg/kg"
                for item in metadata["metrics"])
            messagebox.showinfo(
                "Moisture comparison exported",
                f"{dimensions}D model comparison\n{metric_summary}\n\nThis compares nearest-cell model values with sample points; it does not establish validation and does not include bound water.\n\nCSV: {destination}\nAssumptions: {metadata_path}",
                parent=self)
        except (OSError, ValueError, TypeError, KeyError, ImportError, csv.Error) as exc:
            messagebox.showerror("Could not compare moisture samples", str(exc), parent=self)

    def _export_moisture_3d(self):
        if self._moisture3d_result is None:
            messagebox.showinfo("No 3D result", "Complete a 3D block run first.", parent=self)
            return
        path = filedialog.asksaveasfilename(title="Save 3D moisture field", defaultextension=".csv", initialfile="moisture_grid_3d.csv", filetypes=[("CSV", "*.csv")])
        if not path: return
        import csv
        result = self._moisture3d_result
        nz, ny, nx = result.grid_shape
        length_x, length_y, length_z = result.lengths_m
        dx, dy, dz = length_x / nx, length_y / ny, length_z / nz
        try:
            with open(path, "w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["time_s", "i", "j", "k", "x_m", "y_m", "z_m", "material_region", "temperature_c", "liquid_water_kg_m3", "vapour_water_kg_m3", "vapour_partial_pressure_pa", "evaporation_kg_m3_s", "condensation_kg_m3_s"])
                for frame, time_s in enumerate(result.times_s):
                    for k in range(nz):
                        for j in range(ny):
                            for i in range(nx):
                                region = "sand" if result.sand_mask[k, j, i] else "cavity"
                                writer.writerow([time_s, i, j, k, (i+.5)*dx, (j+.5)*dy, (k+.5)*dz, region,
                                    result.temperature_c[frame,k,j,i], result.liquid_water_kg_m3[frame,k,j,i],
                                    result.vapour_water_kg_m3[frame,k,j,i], result.vapour_partial_pressure_pa[frame,k,j,i],
                                    result.evaporation_kg_m3_s[frame,k,j,i], result.condensation_kg_m3_s[frame,k,j,i]])
            metadata_path = Path(path).with_suffix(".metadata.json")
            metadata = {
                "app_version": self.APP_VERSION,
                "model": "experimental structured 3D green-sand moisture grid",
                "geometry_mode": f"voxelized {result.config.cavity_shape} cavity" if result.config.cavity_bounds_m is not None else "all-sand block",
                "configuration": result.config.__dict__,
                "internal_steps": result.internal_steps,
                "rejected_transport_trials": result.rejected_transport_trials,
                "sand_property_provenance": getattr(self, "_moisture3d_run_material_provenance", {}),
                "boundary_source": self._moisture3d_result_source,
                "spatial_boundary_mapping": self._moisture3d_result_mapping,
                "boundary_note": self._moisture3d_result_source,
                "cavity_pressure_boundary_source": getattr(self, "_moisture3d_result_cavity_pressure_source", None),
                "cavity_pressure_boundary_basis": "water-vapour partial pressure in Pa; total cavity pressure including air is unsupported by the pure-steam pore-gas model",
                "array_order": "z,y,x",
                "units": {"time": "s", "coordinates": "m", "temperature": "degC", "liquid_water": "kg/m3", "water_vapour": "kg/m3", "vapour_partial_pressure": "Pa", "evaporation_rate": "kg/m3/s", "condensation_rate": "kg/m3/s"},
                "cumulative_net_vented_water_kg": result.cumulative_vented_kg,
                "cumulative_net_sand_to_cavity_water_kg": result.cumulative_cavity_exchange_kg,
                "cavity_exchange_latent_energy_j": result.config.latent_heat_j_kg * result.cumulative_cavity_exchange_kg,
                "cavity_pressure_history_pa": None if result.cavity_pressure_history_pa is None else result.cavity_pressure_history_pa.tolist(),
                "temperature_property_table_source": getattr(self, "_moisture3d_result_property_table_source", None),
                "temperature_property_table": None if result.config.sand_property_table is None else [list(row) for row in result.config.sand_property_table],
                "water_balance_error_kg": result.water_balance_error_kg,
                "energy_balance_error_j": result.energy_balance_error_j,
                "water_balance_tolerance_kg": max(1e-12, 1e-8 * result.initial_water_kg),
                "water_balance_within_bookkeeping_tolerance": abs(result.water_balance_error_kg) <= max(1e-12, 1e-8 * result.initial_water_kg),
                "included_term_energy_balance_tolerance_j": 1e-6 * max(abs(result.initial_energy_j), abs(result.net_boundary_heat_j), 1.0),
                "included_term_energy_balance_within_bookkeeping_tolerance": abs(result.energy_balance_error_j) <= 1e-6 * max(abs(result.initial_energy_j), abs(result.net_boundary_heat_j), 1.0),
                "net_boundary_heat_j": result.net_boundary_heat_j,
                "vented_latent_energy_j": result.vented_latent_energy_j,
                "validation_status": "unvalidated research prototype; bookkeeping residuals are not physical validation",
            }
            with open(metadata_path, "w", encoding="utf-8") as stream:
                json.dump(metadata, stream, indent=2)
            messagebox.showinfo("3D field exported", f"Saved {len(result.times_s)*nx*ny*nz:,} cell-time rows to:\n{path}\n\nRun settings and assumptions:\n{metadata_path}", parent=self)
        except OSError as exc:
            messagebox.showerror("Could not export 3D field", str(exc), parent=self)

    def _export_cavity_exchange(self):
        import csv
        result = self._moisture3d_result
        if result is None:
            return messagebox.showinfo("No 3D result", "Complete a 3D run first.", parent=self)
        if result.cavity_pressure_history_pa is None:
            return messagebox.showinfo("No cavity exchange", "This run used gas-tight cavity walls. Import a cavity vapour-pressure history and run again to calculate sand/cavity exchange.", parent=self)
        path = filedialog.asksaveasfilename(title="Save sand/cavity vapour exchange history", defaultextension=".csv", initialfile="cavity_vapour_exchange.csv", filetypes=[("CSV", "*.csv"), ("All files", "*.*")], parent=self)
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(("time_s", "cavity_vapour_pressure_pa", "net_sand_to_cavity_rate_kg_s", "interval_net_transfer_kg", "rate_basis"))
                for i, time_s in enumerate(result.times_s):
                    dt = 0.0 if i == 0 else float(time_s - result.times_s[i - 1])
                    writer.writerow((float(time_s), float(result.cavity_pressure_history_pa[i]), float(result.cavity_exchange_rate_kg_s[i]), float(result.cavity_exchange_rate_kg_s[i] * dt), "initial_zero" if i == 0 else "average_over_previous_output_interval"))
            messagebox.showinfo("Cavity exchange exported", f"Saved signed sand-to-cavity transfer history. Positive values leave the sand; negative values enter the sand. Cumulative signed transfer: {result.cumulative_cavity_exchange_kg:.6g} kg. This uses prescribed water-vapour partial pressure and is not coupled to cavity venting.\n\n{path}", parent=self)
        except OSError as exc:
            messagebox.showerror("Could not export cavity exchange", str(exc), parent=self)

    def _screen_moisture_vent_capacity(self):
        if self._moisture3d_result is None:
            messagebox.showinfo("No 3D moisture result", "Run the experimental 3D moisture model first.", parent=self)
            return
        if not self.last_calculation:
            messagebox.showinfo("No vent calculation", "Run the vent-capacity calculation first, using the vent groups you want to screen.", parent=self)
            return
        times = self._moisture3d_result.times_s
        pour_start = simpledialog.askfloat(
            "Align the pour interval",
            "Pour start time on the moisture model time axis (s):",
            initialvalue=float(times[0]), parent=self)
        if pour_start is None:
            return
        try:
            from foundry_app.transient_vent_screen import screen_3d_evaporation_against_vent_report
            import csv
            rows, metadata = screen_3d_evaporation_against_vent_report(
                self._moisture3d_result, self.last_calculation, pour_start_s=pour_start)
            metadata["moisture_configuration"] = self._moisture3d_result.config.__dict__
            metadata["moisture_internal_steps"] = self._moisture3d_result.internal_steps
            metadata["moisture_rejected_transport_trials"] = self._moisture3d_result.rejected_transport_trials
            metadata["moisture_boundary_source"] = self._moisture3d_result_source
            metadata["spatial_boundary_mapping"] = self._moisture3d_result_mapping
            path = filedialog.asksaveasfilename(
                title="Save transient vent-capacity screen", defaultextension=".csv",
                initialfile="transient_vent_capacity_screen.csv", filetypes=[("CSV", "*.csv")])
            if not path:
                return
            with open(path, "w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader(); writer.writerows(rows)
            metadata_path = Path(path).with_suffix(".metadata.json")
            with open(metadata_path, "w", encoding="utf-8") as stream:
                json.dump(metadata, stream, indent=2)
            min_fraction = metadata["fixed_capacity_fraction_minimum"]
            fraction_text = "not defined (no positive screened gas demand)" if min_fraction is None else f"{100*min_fraction:.1f}% at the worst saved interval"
            minimum_ratio = metadata.get("minimum_fixed_capacity_to_demand_ratio")
            ratio_text = "not defined" if minimum_ratio is None else f"{minimum_ratio:.3g}×"
            max_deficit = metadata.get("maximum_fixed_capacity_deficit_m3_s")
            maximum_pressure = metadata.get("maximum_quasi_steady_required_back_pressure_pa")
            if pressure_curve := metadata.get("quasi_steady_pressure_curve_status", ""):
                pressure_text = ("not available" if maximum_pressure is None else f"{maximum_pressure:,.0f} Pa")
                if metadata.get("quasi_steady_intervals_above_model_limit", 0):
                    pressure_text += f"; {metadata['quasi_steady_intervals_above_model_limit']} interval(s) exceed the pressure-model limit"
                pressure_text += f"\nQuasi-steady pressure curve: {pressure_curve}"
            else:
                pressure_text = "not available"
            messagebox.showinfo(
                "Vent capacity screen exported",
                f"Minimum fixed-capacity fraction: {fraction_text}.\n"
                f"Minimum capacity-to-demand ratio: {ratio_text}; maximum fixed-capacity deficit: {max_deficit:.6g} m³/s.\n"
                f"Maximum interval quasi-steady required pressure: {pressure_text}.\n"
                f"Peak gross evaporation: {metadata['peak_gross_evaporation_kg_s']:.6g} kg/s.\n\n"
                "The capacity comparison assumes all gross sand evaporation immediately enters the casting gas stream; any prescribed-pressure sand/cavity exchange is shown separately in the CSV and is not used by that comparison. The pressure estimate is algebraic and does not feed back to the moisture model. "
                "Treat both values as upper-bound screening results, not a coupled vent prediction.\n\n"
                f"CSV: {path}\nAssumptions: {metadata_path}", parent=self)
        except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
            messagebox.showerror("Could not screen vent capacity", str(exc), parent=self)

    def _compare_moisture_measurements(self, dimensions):
        result = self._moisture_result if dimensions == 1 else self._moisture3d_result
        if result is None:
            messagebox.showinfo("No model result", f"Complete the {dimensions}D moisture run first.", parent=self)
            return
        path = filedialog.askopenfilename(
            title="Choose thermocouple point histories",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")], parent=self)
        if not path:
            return
        if dimensions == 1:
            default_distance = result.cell_width_m / 2
        else:
            nz, ny, nx = result.grid_shape
            dx, dy, dz = (result.lengths_m[0] / nx, result.lengths_m[1] / ny, result.lengths_m[2] / nz)
            default_distance = math.sqrt(dx * dx + dy * dy + dz * dz) / 2
        tolerance = simpledialog.askfloat(
            "Sensor-to-cell mapping tolerance",
            "Maximum distance from measured sensor coordinate to nearest model cell centre (m):",
            initialvalue=default_distance, minvalue=0.0, parent=self)
        if tolerance is None:
            return
        try:
            from foundry_app.validation_compare import (
                compare_1d_temperatures, compare_3d_temperatures, read_thermocouple_csv,
            )
            observations = read_thermocouple_csv(path, dimensions=dimensions)
            compare = compare_1d_temperatures if dimensions == 1 else compare_3d_temperatures
            rows, metadata = compare(result, observations, max_mapping_distance_m=tolerance)
            metadata["measurement_source_file"] = Path(path).name
            metadata["maximum_mapping_distance_m"] = tolerance
            metadata["internal_steps"] = result.internal_steps
            metadata["rejected_transport_trials"] = result.rejected_transport_trials
            if dimensions == 1:
                metadata["moisture_configuration"] = getattr(self, "_moisture1d_run_metadata", {})
                metadata["model_boundary_source"] = getattr(self, "_moisture_boundary", (None, None, "unknown"))[2]
            else:
                metadata["moisture_configuration"] = result.config.__dict__
                metadata["sand_property_provenance"] = getattr(self, "_moisture3d_run_material_provenance", {})
                metadata["model_boundary_source"] = self._moisture3d_result_source
            destination = filedialog.asksaveasfilename(
                title="Save thermocouple comparison", defaultextension=".csv",
                initialfile=f"moisture_{dimensions}d_thermocouple_comparison.csv",
                filetypes=[("CSV", "*.csv")], parent=self)
            if not destination:
                return
            import csv
            with open(destination, "w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader(); writer.writerows(rows)
            metadata_path = Path(destination).with_suffix(".metadata.json")
            with open(metadata_path, "w", encoding="utf-8") as stream:
                json.dump(metadata, stream, indent=2)
            overall = metadata["metrics"][-1]
            messagebox.showinfo(
                "Temperature comparison exported",
                f"{overall['sample_count']} matched measurements; bias {overall['bias_predicted_minus_measured_c']:+.3g} °C; "
                f"RMSE {overall['root_mean_square_error_c']:.3g} °C; MAE {overall['mean_absolute_error_c']:.3g} °C.\n\n"
                "This pointwise temperature comparison is an input to validation; it does not establish model validity or validate moisture/steam rates.\n\n"
                f"CSV: {destination}\nMetrics and mapping: {metadata_path}", parent=self)
        except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
            messagebox.showerror("Could not compare model with measurements", str(exc), parent=self)

    def _build_integrations_tab(self):
        self.integrations_tab = ttk.Frame(self.tabs, padding=18)
        ttk.Label(self.integrations_tab, text="Solver connections", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self.integrations_tab, text="Connections are optional and depend on the matching installed application, license, and prepared case.", style="Sub.TLabel").pack(anchor="w", pady=(4, 12))
        self.integration_text = tk.Text(self.integrations_tab, height=12, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        self.integration_text.pack(fill="x")
        controls = ttk.Frame(self.integrations_tab); controls.pack(anchor="w", pady=10)
        GlowButton(controls, text="Refresh detection", command=self._refresh_integrations).pack(side="left", padx=(0, 8))
        GlowButton(controls, text="Generate Cast 2025.1 API script…", command=self._generate_cast_script).pack(side="left")
        GlowButton(controls, text="Generate HyperView result export…", command=self._generate_hyperview_script).pack(side="left", padx=(8, 0))
        GlowButton(controls, text="Use Cast run manifest…", command=self._generate_hyperview_from_manifest).pack(side="left", padx=(8, 0))
        GlowButton(controls, text="Open Fluent case…", command=self._open_fluent_case).pack(side="left", padx=(8, 0))
        GlowButton(controls, text="Run OpenFOAM case…", command=self._run_openfoam_case).pack(side="left", padx=(8, 0))
        cast_controls = ttk.Frame(self.integrations_tab); cast_controls.pack(anchor="w", pady=(0, 8))
        GlowButton(cast_controls, text="Generate HyperView 2024.1 Tcl (if H3D exists)…", command=self._generate_hyperview_2024_tcl_script).pack(side="left")
        fluent_controls = ttk.Frame(self.integrations_tab); fluent_controls.pack(anchor="w", pady=(0, 8))
        GlowButton(fluent_controls, text="Export Fluent BC template…", command=self._export_fluent_boundary_template).pack(side="left", padx=(0, 8))
        GlowButton(fluent_controls, text="Apply Fluent BC profile…", command=self._apply_fluent_boundary_profile).pack(side="left")
        ttk.Label(self.integrations_tab, text="If your Cast 2024.1 workflow already produced a HyperView-readable H3D, the generated Tcl exporter can query a selected node-bound thermal result across the active subcase and inventory available result types/components. Cast 2024.1 full-field H3D output is not confirmed; the documented fallback is point sensors. Cast 2025.1 documents an all-part H3D preference. Its generated run script requests meshing, filling and solidification, then inventories H3D outputs if that preference is enabled. See foundry_app/docs/inspire_cast_workflow.md for the exact steps and limits. Fluent and OpenFOAM require their own prepared cases. The Fluent profile editor applies user-edited named-zone JSON settings to an open session but has not been checked against a real Fluent case. This workbench does not convert Ansys cases to OpenFOAM.", style="Sub.TLabel", wraplength=1050).pack(anchor="w")
        self._refresh_integrations()

    def _refresh_integrations(self):
        statuses = [discover_inspire_cast(), fluent_status(), openfoam_status()]
        self.integration_text.delete("1.0", "end")
        for item in statuses:
            self.integration_text.insert("end", f"{item.name}: {'DETECTED' if item.available else 'NOT DETECTED'}\n{item.detail}\nExecutable: {item.executable or '—'}\n\n")

    def _generate_cast_script(self):
        from foundry_app.cast_api_bridge import write_cast_2025_api_script
        model = filedialog.askopenfilename(title="Choose Inspire Cast model", filetypes=[("Inspire Cast model", "*.icast"), ("All files", "*.*")])
        if not model: return
        target = filedialog.asksaveasfilename(title="Save Cast Python script", defaultextension=".py", initialfile="run_cast_thermal_2025.py", filetypes=[("Python script", "*.py")])
        if not target: return
        try:
            write_cast_2025_api_script(model, target)
            messagebox.showinfo("Script created", f"Open and run this script inside the matching Inspire Cast 2025.1 Python window:\n{target}", parent=self)
        except OSError as exc:
            messagebox.showerror("Could not create script", str(exc), parent=self)

    def _generate_hyperview_2024_tcl_script(self):
        from foundry_app.cast_api_bridge import write_hyperview_2024_tcl_temperature_export_script
        data_type = simpledialog.askstring(
            "Cast temperature result",
            "Which nodal result should the exporter request?\nUse 'Mold Temperature' for the mould, or 'Temperature' for the casting/other selected part.",
            initialvalue="Mold Temperature", parent=self)
        if not data_type:
            return
        target = filedialog.asksaveasfilename(
            title="Save HyperView 2024.1 Tcl Temperature exporter",
            defaultextension=".tcl", initialfile="export_cast_temperature_hyperview_2024_1.tcl",
            filetypes=[("HyperView Tcl script", "*.tcl"), ("All files", "*.*")], parent=self)
        if not target:
            return
        try:
            script = write_hyperview_2024_tcl_temperature_export_script(target, data_type=data_type)
            output_dir = script.parent
            messagebox.showinfo(
                "HyperView Tcl exporter created",
                f"Script: {script}\n\n"
                "Before running it:\n"
                "1. Make sure a HyperView-readable H3D with the selected nodal thermal result exists. Cast 2024.1's documented sensor route is available; its all-parts H3D export route is not confirmed.\n"
                "2. Open the relevant Cast H3D in HyperView 2024.1 and select the time-dependent subcase.\n"
                f"3. In HyperView's Tcl command window, run: source [list {{{script.as_posix()}}}]\n\n"
                f"It writes an all-node {data_type.strip()} CSV and a result-type inventory beside the script ({output_dir}). "
                "It stops if the result is not node-bound. Then use Cast Data > Import HyperView nodal CSV. "
                "The exporter checks node/part identity and coordinates across frames. Raw time and temperature units must be selected during import. "
                "This route has not been validated against a representative Cast H3D.",
                parent=self)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not create HyperView Tcl exporter", str(exc), parent=self)

    def _generate_hyperview_from_manifest(self):
        from foundry_app.cast_api_bridge import load_cast_run_manifest
        manifest_path = filedialog.askopenfilename(
            title="Choose Foundry Cast run manifest",
            filetypes=[("Foundry Cast manifest", "foundry_cast_run_manifest.json"), ("JSON", "*.json"), ("All files", "*.*")])
        if not manifest_path:
            return
        try:
            manifest = load_cast_run_manifest(manifest_path)
            lines = [f"{index + 1}. {entry.path} ({entry.bytes_on_disk:,} bytes)"
                     for index, entry in enumerate(manifest.h3d_files)]
            messagebox.showinfo(
                "Cast H3D inventory",
                f"Manifest created: {manifest.created_utc or 'time not recorded'}\n"
                f"Run folder: {manifest.run_folder}\n"
                f"Model recorded: {manifest.model_path or 'not recorded'}\n\n"
                "Current H3D files (paths exist and sizes match the manifest):\n" + "\n".join(lines) +
                "\n\nThe manifest verifies file inventory only, not result contents, units, part coverage, or time steps.",
                parent=self)
            if len(manifest.h3d_files) == 1:
                selected = 0
            else:
                answer = simpledialog.askinteger(
                    "Choose H3D result", "Enter the number of the H3D result to export:",
                    initialvalue=1, minvalue=1, maxvalue=len(manifest.h3d_files), parent=self)
                if answer is None:
                    return
                selected = answer - 1
            model_path = filedialog.askopenfilename(
                title="Choose HyperView-readable model/deck for selected H3D",
                initialdir=str(manifest.model_path.parent) if manifest.model_path else str(manifest.run_folder),
                initialfile=manifest.model_path.name if manifest.model_path else "",
                filetypes=[("Model/deck or H3D", "*.h3d *.fem *.key *.rad *.inp *.bdf *.nas *.dat *.unv"), ("All files", "*.*")])
            if not model_path:
                return
            self._generate_hyperview_script(
                result_override=str(manifest.h3d_files[selected].path),
                manifest_path=manifest.manifest_path,
                model_override=model_path)
        except (OSError, ValueError, TypeError) as exc:
            messagebox.showerror("Could not use Cast run manifest", str(exc), parent=self)

    def _generate_hyperview_script(self, result_override=None, manifest_path=None, model_override=None):
        from foundry_app.cast_api_bridge import write_hyperview_temperature_export_script
        model = model_override or filedialog.askopenfilename(
            title="Choose HyperView-readable model or solver deck (Cast H3D may include its model)",
            filetypes=[("Model/deck or H3D", "*.h3d *.fem *.key *.rad *.inp *.bdf *.nas *.dat *.unv"), ("All files", "*.*")])
        if not model: return
        result = result_override or filedialog.askopenfilename(
            title="Choose HyperView-readable result file",
            filetypes=[("Result files", "*.h3d *.odb *.op2 *.d3plot *.rst *.unv"), ("All files", "*.*")])
        if not result: return
        data_type = simpledialog.askstring(
            "HyperView thermal result",
            "Enter the exact result type shown in HyperView. Use 'Mold Temperature' for the mould.",
            initialvalue="Mold Temperature", parent=self)
        if not data_type: return
        component = simpledialog.askstring(
            "HyperView component", "Scalar component label exactly as listed by HyperView:",
            initialvalue="Mag", parent=self)
        if not component: return
        target = filedialog.asksaveasfilename(
            title="Save experimental HyperView Python script", defaultextension=".py",
            initialfile="export_cast_temperature_hyperview.py",
            filetypes=[("Python script", "*.py")])
        if not target: return
        try:
            write_hyperview_temperature_export_script(
                model, result, target, data_type=data_type.strip(), data_component=component.strip())
            output_dir = Path(target).resolve().parent / "hyperview_temperature_export"
            messagebox.showinfo(
                "Experimental script created",
                f"Run this script inside HyperView 2025 or newer:\n{target}\n\n"
                f"Expected output folder:\n{output_dir}\n\n"
                + (f"Selected result from manifest:\n{manifest_path}\n\n" if manifest_path else "") +
                "For Cast-generated H3D, try the H3D as both model and result only if HyperView accepts it; verify one file and its part coverage first. "
                "The script keeps HyperView's raw simulation labels; map their time unit before importing. "
                "Cast result compatibility is not confirmed until this runs successfully on your files.", parent=self)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not create script", str(exc), parent=self)

    def _open_fluent_case(self):
        from foundry_app.solver_adapters import launch_fluent_case
        path = filedialog.askopenfilename(title="Choose prepared Fluent case", filetypes=[("Fluent case", "*.cas *.cas.h5 *.h5"), ("All files", "*.*")])
        if not path: return
        try:
            self._fluent_session = launch_fluent_case(path)
            self._fluent_case_path = str(Path(path).expanduser().resolve())
            messagebox.showinfo("Fluent case loaded", "The prepared case was loaded in a Fluent session. Export its current named-zone boundary settings to JSON, edit and review that profile, then apply it to this open session. This workbench does not certify the case or start the solve.", parent=self)
        except Exception as exc:
            messagebox.showerror("Could not open Fluent case", str(exc), parent=self)

    def _export_fluent_boundary_template(self):
        session = getattr(self, "_fluent_session", None)
        if session is None:
            messagebox.showinfo("No Fluent session", "Open a prepared Fluent case first.", parent=self)
            return
        path = filedialog.asksaveasfilename(
            title="Export current Fluent boundary settings",
            defaultextension=".json", initialfile="fluent_boundary_profile.json",
            filetypes=[("JSON", "*.json")], parent=self)
        if not path:
            return
        try:
            from foundry_app.solver_adapters import export_fluent_boundary_profile
            output = export_fluent_boundary_profile(
                session, path, case_file_path=getattr(self, "_fluent_case_path", ""))
            messagebox.showinfo("Boundary template exported", f"Saved current named-zone settings to:\n{output}\n\nEdit the JSON values, verify units and boundary meaning in Fluent, then apply it to the still-open case. This template is not a validated foundry setup.", parent=self)
        except Exception as exc:
            messagebox.showerror("Could not export Fluent boundary settings", str(exc), parent=self)

    def _apply_fluent_boundary_profile(self):
        session = getattr(self, "_fluent_session", None)
        if session is None:
            messagebox.showinfo("No Fluent session", "Open a prepared Fluent case first.", parent=self)
            return
        path = filedialog.askopenfilename(
            title="Choose edited Fluent boundary profile",
            filetypes=[("JSON boundary profile", "*.json"), ("All files", "*.*")], parent=self)
        if not path:
            return
        if not messagebox.askyesno(
                "Apply Fluent boundary settings?",
                "This edits the named zones in the open Fluent session. It does not save or run the case. Confirm that you have reviewed the zone names, physical units, and settings and kept an original case copy.",
                parent=self):
            return
        try:
            from foundry_app.solver_adapters import apply_fluent_boundary_profile
            case_path = getattr(self, "_fluent_case_path", "")
            if not case_path:
                raise RuntimeError("The loaded Fluent case path is unknown. Reopen the case from this workbench first.")
            changed = apply_fluent_boundary_profile(
                session, path, expected_case_file_path=case_path)
            lines = [f"{row['boundary_type']} / {row['zone_name']}: {', '.join(row['updated_top_level_settings'])}"
                     for row in changed]
            messagebox.showinfo("Boundary profile applied", "Updated zones:\n" + "\n".join(lines) +
                                "\n\nReview the resulting settings in Fluent and save a new case manually if correct. No solve was started.", parent=self)
        except Exception as exc:
            messagebox.showerror("Could not apply Fluent boundary profile", str(exc), parent=self)

    def _run_openfoam_case(self):
        from foundry_app.solver_adapters import launch_openfoam_case
        case_dir = filedialog.askdirectory(title="Choose prepared OpenFOAM case")
        if not case_dir: return
        dialog = tk.Toplevel(self); dialog.title("OpenFOAM solver command"); dialog.transient(self); dialog.grab_set()
        ttk.Label(dialog, text="Solver executable (for example, simpleFoam):").pack(padx=14, pady=(14, 4), anchor="w")
        command = tk.StringVar(value="simpleFoam")
        ttk.Entry(dialog, textvariable=command, width=42).pack(padx=14, pady=4)
        def launch():
            try:
                self._openfoam_process = launch_openfoam_case(case_dir, [command.get().strip()])
                messagebox.showinfo("OpenFOAM started", "The requested solver process was started. Monitor its log and verify convergence in the case folder.", parent=dialog)
                dialog.destroy()
            except Exception as exc:
                messagebox.showerror("Could not start OpenFOAM", str(exc), parent=dialog)
        GlowButton(dialog, text="Start solver", command=launch).pack(padx=14, pady=12, anchor="e")

    def _add_cast_region_export(self):
        from foundry_app.cast_api_bridge import summarize_regions
        GlowButton(self.cast_tab, text="Export region temperature means…", command=self._export_region_means).pack(anchor="e", pady=(8, 0))
        GlowButton(self.cast_tab, text="Use selected sensor history as 1D boundary", command=self._use_cast_history_as_boundary).pack(anchor="e", pady=(4, 0))

    def _use_cast_history_as_boundary(self):
        if not self.cast_data or not self.cast_tree.selection():
            messagebox.showinfo("Select a Cast history", "Import Cast temperature data and select a single sensor history first.", parent=self)
            return
        series = self.cast_tree.item(self.cast_tree.selection()[0], "values")[0]
        samples = self.cast_data.grouped().get(series, [])
        if len(samples) < 2 or any(b.time_s <= a.time_s for a, b in zip(samples, samples[1:])):
            messagebox.showerror("History cannot be used", "The selected history needs at least two unique, increasing timestamps.", parent=self)
            return
        self._moisture_boundary = (
            [sample.time_s for sample in samples],
            [sample.temperature_c for sample in samples],
            f"Cast history: {series}",
        )
        self._moisture_result = None
        self._moisture3d_result = None
        self._moisture3d_boundary = None
        self._moisture3d_mapping = None
        self.tabs.select(self.moisture_tab)
        self.moisture_report.delete("1.0", "end")
        self.moisture_report.insert("1.0", f"Selected Cast history: {series}\n"
            f"Samples: {len(samples)}; time {samples[0].time_s:.6g}–{samples[-1].time_s:.6g} s.\n\n"
            "Confirm this is the correct mould-side interface temperature history. A sensor curve elsewhere in the casting is not an interchangeable boundary condition. Fill in the measured sand inputs before running the 1D prototype.")

    def _export_region_means(self):
        if not self.cast_data:
            messagebox.showinfo("No Cast data", "Import temperature files first.", parent=self); return
        from foundry_app.cast_api_bridge import summarize_regions
        import csv
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="region_temperature_means.csv", filetypes=[("CSV", "*.csv")])
        if not path: return
        rows = summarize_regions(self.cast_data)
        try:
            with open(path, "w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream); writer.writerow(("region", "time_s", "mean_temperature_C", "sample_count", "weighting"))
                for row in rows: writer.writerow((row.region, row.time_s, row.mean_temperature_c, row.sample_count, row.weighting))
            messagebox.showinfo("Region means exported", "Exported node means. They are not volume-integrated unless mesh weights are supplied.", parent=self)
        except OSError as exc:
            messagebox.showerror("Could not export region means", str(exc), parent=self)

    def _build_ai_tab(self):
        self.ai_tab = ttk.Frame(self.tabs)
        self.ai_canvas, self.ai_content = self._make_scrollable_content(self.ai_tab, padding=18)
        ttk.Label(self.ai_content, text="Evidence-grounded defect review", style="Title.TLabel").pack(anchor="w")
        ttk.Label(self.ai_content, text="AI output is a review aid, not a defect verdict. Provider keys are read from environment variables and never saved in the project. Scroll this page for all controls and the response.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(4, 10))
        bar = ttk.Frame(self.ai_content); bar.pack(fill="x")
        ttk.Label(bar, text="Provider").pack(side="left")
        self.ai_provider = tk.StringVar(value="OpenAI")
        ttk.Combobox(bar, textvariable=self.ai_provider, values=("OpenAI", "Claude"), state="readonly", width=12).pack(side="left", padx=(6, 16))
        ttk.Label(bar, text="Model ID").pack(side="left")
        self.ai_model = tk.StringVar(value="")
        ttk.Entry(bar, textvariable=self.ai_model, width=34).pack(side="left", padx=6)
        ttk.Label(self.ai_content, text="Run data / report excerpt", style="Section.TLabel").pack(anchor="w", pady=(10, 4))
        input_frame = ttk.Frame(self.ai_content); input_frame.pack(fill="x")
        self.ai_input = tk.Text(input_frame, height=7, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        input_scroll = ttk.Scrollbar(input_frame, orient="vertical", command=self.ai_input.yview)
        self.ai_input.configure(yscrollcommand=input_scroll.set)
        self.ai_input.pack(side="left", fill="x", expand=True); input_scroll.pack(side="right", fill="y")
        GlowButton(self.ai_content, text="Review run", command=self._run_ai_review).pack(anchor="w", pady=8)
        GlowButton(self.ai_content, text="Use latest vent calculation report", command=self._use_latest_report).pack(anchor="w", pady=(0, 8))
        GlowButton(self.ai_content, text="Use imported Cast history summary", command=self._use_cast_summary).pack(anchor="w", pady=(0, 8))
        GlowButton(self.ai_content, text="Use latest moisture model summary", command=self._use_moisture_summary).pack(anchor="w", pady=(0, 8))
        GlowButton(self.ai_content, text="Add fluid red-flag checks to JSON metrics…", command=self._add_fluid_red_flags).pack(anchor="w", pady=(0, 8))
        output_frame = ttk.Frame(self.ai_content); output_frame.pack(fill="both", expand=True)
        self.ai_output = tk.Text(output_frame, height=10, wrap="word", bg=ENTRY_BG, fg=INK, relief="flat")
        output_scroll = ttk.Scrollbar(output_frame, orient="vertical", command=self.ai_output.yview)
        self.ai_output.configure(yscrollcommand=output_scroll.set)
        self.ai_output.pack(side="left", fill="both", expand=True); output_scroll.pack(side="right", fill="y")
        ttk.Label(self.ai_content, text="AI responses can be wrong. Confirm suggested mechanisms against the actual run fields, process records, cited sources, and measurements.", style="Sub.TLabel", wraplength=1050).pack(anchor="w", pady=(8, 0))

    def _run_ai_review(self):
        payload = self.ai_input.get("1.0", "end").strip()
        model = self.ai_model.get().strip()
        if not payload or not model:
            messagebox.showinfo("More input needed", "Enter the run data and the provider's current model ID.", parent=self); return
        provider = self.ai_provider.get()
        self.ai_output.delete("1.0", "end"); self.ai_output.insert("1.0", "Review in progress…")
        def worker():
            try:
                evidence = load_evidence_pack(Path(__file__).parent / "foundry_app" / "evidence_pack.md")
                result = review_with_openai(payload, evidence, model=model) if provider == "OpenAI" else review_with_anthropic(payload, evidence, model=model)
            except Exception as exc:
                result = f"Review unavailable: {exc}"
            self.after(0, lambda: (self.ai_output.delete("1.0", "end"), self.ai_output.insert("1.0", result)))
        threading.Thread(target=worker, daemon=True).start()

    def _use_latest_report(self):
        if not self.last_calculation:
            messagebox.showinfo("No calculation report", "Run the vent calculation first.", parent=self); return
        self.ai_input.delete("1.0", "end")
        self.ai_input.insert("1.0", json.dumps(self.last_calculation, indent=2))

    def _use_cast_summary(self):
        if not self.cast_data or not self.cast_data.samples:
            messagebox.showinfo("No Cast data", "Import Cast temperature data first.", parent=self); return
        groups = self.cast_data.grouped()
        payload = {
            "source_files": self.cast_data.files,
            "samples": len(self.cast_data.samples),
            "time_range_s": self.cast_data.time_range,
            "temperature_range_C": self.cast_data.temperature_range,
            "import_assumptions": self.cast_data.assumptions,
            "histories": [
                {"series": name, "samples": len(items),
                 "time_range_s": [items[0].time_s, items[-1].time_s],
                 "temperature_range_C": [min(s.temperature_c for s in items), max(s.temperature_c for s in items)],
                 "component": items[0].component, "region": items[0].region,
                 "entity_id": items[0].entity_id}
                for name, items in groups.items()
            ],
            "limitation": "Summary only; not a heat-flux field and not sufficient by itself for local steam generation.",
        }
        self.ai_input.delete("1.0", "end")
        self.ai_input.insert("1.0", json.dumps(payload, indent=2))

    def _use_moisture_summary(self):
        """Prepare compact run aggregates for AI review; never upload full fields implicitly."""
        result_3d = getattr(self, "_moisture3d_result", None)
        result_1d = getattr(self, "_moisture_result", None)
        if result_3d is None and result_1d is None:
            messagebox.showinfo("No moisture model result", "Complete a 1D or 3D moisture run first.", parent=self)
            return
        if result_3d is not None and result_1d is not None:
            choice = simpledialog.askstring(
                "Choose moisture result",
                "Prepare a compact summary for which completed model? Enter 1 for 1D or 3 for 3D:",
                initialvalue="3", parent=self)
            if choice is None:
                return
            if choice.strip() not in {"1", "3"}:
                messagebox.showinfo("Choose 1D or 3D", "Enter 1 for 1D or 3 for 3D.", parent=self)
                return
            if choice.strip() == "1":
                result_3d = None
            else:
                result_1d = None
        payload = {"summary_kind": "user-requested aggregate summary; full cell histories are not included",
                   "interpretation_status": "unvalidated research estimate; bookkeeping residuals do not establish physical accuracy"}
        if result_3d is not None:
            import numpy as np
            mask = result_3d.sand_mask
            volume = (result_3d.lengths_m[0] / result_3d.grid_shape[2] *
                      result_3d.lengths_m[1] / result_3d.grid_shape[1] *
                      result_3d.lengths_m[2] / result_3d.grid_shape[0])
            final_temp = result_3d.temperature_c[-1][mask]
            final_liquid = result_3d.liquid_water_kg_m3[-1][mask]
            final_vapour = result_3d.vapour_water_kg_m3[-1][mask]
            final_pressure = result_3d.vapour_partial_pressure_pa[-1][mask]
            peak_temp_by_frame = [float(np.max(result_3d.temperature_c[i][mask])) for i in range(len(result_3d.times_s))]
            peak_pressure_by_frame = [float(np.max(result_3d.vapour_partial_pressure_pa[i][mask])) for i in range(len(result_3d.times_s))]
            evaporation_by_frame = [float(np.sum(result_3d.evaporation_kg_m3_s[i][mask]) * volume) for i in range(len(result_3d.times_s))]
            condensation_by_frame = [float(np.sum(result_3d.condensation_kg_m3_s[i][mask]) * volume) for i in range(len(result_3d.times_s))]
            peak_temp_frame = int(np.argmax(peak_temp_by_frame))
            peak_pressure_frame = int(np.argmax(peak_pressure_by_frame))
            peak_evaporation_frame = int(np.argmax(evaporation_by_frame))
            peak_condensation_frame = int(np.argmax(condensation_by_frame))
            peak_cavity_exchange_frame = int(np.argmax(np.abs(result_3d.cavity_exchange_rate_kg_s)))
            payload.update({
                "model": "experimental 3D green-sand moisture grid",
                "time_range_s": [float(result_3d.times_s[0]), float(result_3d.times_s[-1])],
                "grid_shape_zyx": result_3d.grid_shape,
                "sand_cells": int(mask.sum()),
                "cavity_bounds_m": result_3d.config.cavity_bounds_m,
                "cavity_pressure_boundary_applied": result_3d.cavity_pressure_history_pa is not None,
                "temperature_property_table_applied": result_3d.config.sand_property_table is not None,
                "temperature_property_table_source": getattr(self, "_moisture3d_result_property_table_source", None),
                "temperature_property_table_rows": None if result_3d.config.sand_property_table is None else [list(row) for row in result_3d.config.sand_property_table],
                "cavity_pressure_boundary_source": getattr(self, "_moisture3d_result_cavity_pressure_source", None),
                "cavity_pressure_boundary_basis": "water-vapour partial pressure in Pa; total cavity pressure including air is unsupported by the pure-steam pore-gas model",
                "cavity_vapour_pressure_boundary_min_max_pa": (
                    None if result_3d.cavity_pressure_history_pa is None else
                    [float(np.min(result_3d.cavity_pressure_history_pa)),
                     float(np.max(result_3d.cavity_pressure_history_pa))]),
                "cumulative_net_sand_to_cavity_transfer_kg": result_3d.cumulative_cavity_exchange_kg,
                "largest_magnitude_interval_net_sand_to_cavity_rate_kg_s": float(max(result_3d.cavity_exchange_rate_kg_s, key=abs)),
                "largest_magnitude_cavity_exchange_time_s": float(result_3d.times_s[peak_cavity_exchange_frame]),
                "peak_sand_temperature_c": peak_temp_by_frame[peak_temp_frame],
                "peak_sand_temperature_time_s": float(result_3d.times_s[peak_temp_frame]),
                "sand_temperature_final_min_mean_max_c": [float(np.min(final_temp)), float(np.mean(final_temp)), float(np.max(final_temp))],
                "liquid_water_final_min_mean_max_kg_m3": [float(np.min(final_liquid)), float(np.mean(final_liquid)), float(np.max(final_liquid))],
                "vapour_water_final_min_mean_max_kg_m3": [float(np.min(final_vapour)), float(np.mean(final_vapour)), float(np.max(final_vapour))],
                "maximum_vapour_partial_pressure_final_pa": float(np.max(final_pressure)),
                "peak_vapour_partial_pressure_pa": peak_pressure_by_frame[peak_pressure_frame],
                "peak_vapour_partial_pressure_time_s": float(result_3d.times_s[peak_pressure_frame]),
                "final_interval_gross_evaporation_kg_s": float(np.sum(result_3d.evaporation_kg_m3_s[-1][mask]) * volume),
                "final_interval_gross_condensation_kg_s": float(np.sum(result_3d.condensation_kg_m3_s[-1][mask]) * volume),
                "peak_interval_gross_evaporation_kg_s": evaporation_by_frame[peak_evaporation_frame],
                "peak_evaporation_time_s": float(result_3d.times_s[peak_evaporation_frame]),
                "peak_interval_gross_condensation_kg_s": condensation_by_frame[peak_condensation_frame],
                "peak_condensation_time_s": float(result_3d.times_s[peak_condensation_frame]),
                "cumulative_net_exterior_venting_kg": result_3d.cumulative_vented_kg,
                "water_balance_error_kg": result_3d.water_balance_error_kg,
                "included_term_energy_balance_error_j": result_3d.energy_balance_error_j,
                "water_balance_tolerance_kg": max(1e-12, 1e-8 * result_3d.initial_water_kg),
                "water_balance_within_bookkeeping_tolerance": abs(result_3d.water_balance_error_kg) <= max(1e-12, 1e-8 * result_3d.initial_water_kg),
                "included_term_energy_balance_tolerance_j": 1e-6 * max(abs(result_3d.initial_energy_j), abs(result_3d.net_boundary_heat_j), 1.0),
                "included_term_energy_balance_within_bookkeeping_tolerance": abs(result_3d.energy_balance_error_j) <= 1e-6 * max(abs(result_3d.initial_energy_j), abs(result_3d.net_boundary_heat_j), 1.0),
                "accepted_internal_steps": result_3d.internal_steps,
                "rejected_transport_trials": result_3d.rejected_transport_trials,
                "configuration": result_3d.config.__dict__,
                "boundary_source": getattr(self, "_moisture3d_result_source", "unknown"),
                "sand_property_provenance": getattr(self, "_moisture3d_run_material_provenance", {}),
                "limitations": ["pure-steam gas", "prescribed cavity pressure with no cavity storage or vent-pressure feedback", "no metal solve", "no capillary or bound water", "constant density, porosity and permeability", "unvalidated prototype"],
            })
        else:
            last_time = result_1d.samples[-1].time_s
            final_rows = [row for row in result_1d.samples if row.time_s == last_time]
            peak_temperature = max(result_1d.samples, key=lambda row: row.temperature_c)
            interval_rates = {}
            for row in result_1d.samples:
                values = interval_rates.setdefault(row.time_s, [0.0, 0.0, row.vented_net_water_kg_m2_s])
                values[0] += row.local_evaporation_kg_m3_s * result_1d.cell_width_m
                values[1] += row.local_condensation_kg_m3_s * result_1d.cell_width_m
            peak_evap_time, peak_evap_values = max(interval_rates.items(), key=lambda item: item[1][0])
            peak_cond_time, peak_cond_values = max(interval_rates.items(), key=lambda item: item[1][1])
            peak_vent_time, peak_vent_values = max(interval_rates.items(), key=lambda item: item[1][2])
            payload.update({
                "model": "experimental 1D planar green-sand moisture column",
                "time_range_s": [result_1d.samples[0].time_s, last_time],
                "cell_count": len(final_rows),
                "final_temperature_min_mean_max_c": [min(row.temperature_c for row in final_rows),
                                                       sum(row.temperature_c for row in final_rows) / len(final_rows),
                                                       max(row.temperature_c for row in final_rows)],
                "peak_temperature_c": peak_temperature.temperature_c,
                "peak_temperature_time_s": peak_temperature.time_s,
                "final_interval_gross_evaporation_kg_m2_s": sum(row.local_evaporation_kg_m3_s for row in final_rows) * result_1d.cell_width_m,
                "final_interval_gross_condensation_kg_m2_s": sum(row.local_condensation_kg_m3_s for row in final_rows) * result_1d.cell_width_m,
                "peak_interval_gross_evaporation_kg_m2_s": peak_evap_values[0],
                "peak_evaporation_time_s": peak_evap_time,
                "peak_interval_gross_condensation_kg_m2_s": peak_cond_values[1],
                "peak_condensation_time_s": peak_cond_time,
                "final_net_vented_water_kg_m2_s": final_rows[0].vented_net_water_kg_m2_s,
                "peak_net_vented_water_kg_m2_s": peak_vent_values[2],
                "peak_venting_time_s": peak_vent_time,
                "cumulative_net_vented_water_kg_m2": result_1d.cumulative_vented_net_water_kg_m2,
                "water_balance_error_kg_m2": result_1d.water_balance_error_kg_m2,
                "included_term_energy_balance_error_j_m2": result_1d.energy_balance_error_j_m2,
                "accepted_internal_steps": result_1d.internal_steps,
                "rejected_transport_trials": result_1d.rejected_transport_trials,
                "configuration_and_provenance": getattr(self, "_moisture1d_run_metadata", {}),
                "temperature_property_table_applied": result_1d.config.sand_property_table is not None,
                "temperature_property_table_source": getattr(self, "_moisture1d_run_metadata", {}).get("temperature_property_table_source"),
                "temperature_property_table_rows": None if result_1d.config.sand_property_table is None else [list(row) for row in result_1d.config.sand_property_table],
                "limitations": ["pure-steam gas", "1D planar slab", "no capillary or bound water", "constant density, porosity and permeability", "unvalidated prototype"],
            })
        self.ai_input.delete("1.0", "end")
        self.ai_input.insert("1.0", json.dumps(payload, indent=2, default=list))

    def _add_fluid_red_flags(self):
        """Screen explicitly supplied CFD metrics and add the result to review JSON."""
        from dataclasses import asdict
        try:
            payload = json.loads(self.ai_input.get("1.0", "end").strip())
            if not isinstance(payload, dict):
                raise ValueError("Run data must be a JSON object.")
            accepted = {
                "mach_numbers", "reynolds_numbers", "mass_imbalance_fraction",
                "max_courant_number", "pressure_pa", "pressure_reference_pa",
                "forchheimer_to_darcy_ratio", "free_surface_fill",
            }
            metric_keys = accepted - {"pressure_reference_pa"}
            supplied = {key: payload[key] for key in accepted if key in payload and payload[key] is not None}
            if not any(key in supplied for key in metric_keys):
                raise ValueError("JSON must include at least one supported CFD metric: Mach/Reynolds values, mass imbalance, Courant number, pressure values, Forchheimer ratio, or free_surface_fill.")
            from foundry_app.fluid_red_flags import assess_fluid_results
            flags = assess_fluid_results(**supplied)
            payload["fluid_dynamics_screening"] = {
                "input_metric_keys": sorted(key for key in supplied if key != "pressure_reference_pa"),
                "flags": [asdict(flag) for flag in flags],
                "interpretation": "Threshold-based review prompts only; not defect findings, solver acceptance criteria, or casting validation.",
            }
            self.ai_input.delete("1.0", "end")
            self.ai_input.insert("1.0", json.dumps(payload, indent=2))
            messagebox.showinfo("Fluid checks added", f"Added {len(flags)} screening result(s) to the JSON run data. Review them in the input box; they are not defect verdicts.", parent=self)
        except (json.JSONDecodeError, ValueError, TypeError, ImportError) as exc:
            messagebox.showerror("Could not check fluid metrics", str(exc), parent=self)

    def _extra_project_payload(self):
        provider = getattr(self, "ai_provider", None)
        model = getattr(self, "ai_model", None)
        face_boundary = getattr(self, "_moisture3d_boundary", None)
        face_data = None
        if face_boundary:
            field = face_boundary[1]
            def count_values(value):
                if isinstance(value, dict):
                    return sum(count_values(item) for item in value.values())
                if hasattr(value, "size"):
                    return int(value.size)
                if isinstance(value, (list, tuple)):
                    return sum(count_values(item) for item in value)
                return 1
            def json_values(value):
                if hasattr(value, "tolist"):
                    return value.tolist()
                if isinstance(value, dict):
                    return {key: json_values(item) for key, item in value.items()}
                if isinstance(value, (list, tuple)):
                    return [json_values(item) for item in value]
                return value
            field_size = count_values(field)
            field_values = json_values(field)
            face_data = {
                "times_s": face_boundary[0],
                "temperatures_c": field_values if field_size <= 500_000 else None,
                "source": face_boundary[2],
                "source_file": face_boundary[3] if len(face_boundary) > 3 else "",
                "mapping": getattr(self, "_moisture3d_mapping", None),
                "reload_required": field_size > 500_000,
            }
        return {
            "geometry": {key: value.get() for key, value in getattr(self, "geo_vars", {}).items()},
            "ladle": {key: value.get() for key, value in getattr(self, "ladle_vars", {}).items()},
            "materials": {key: value.get() for key, value in getattr(self, "mat_vars", {}).items()},
            "alloy_cp_reference": {key: value.get() for key, value in getattr(self, "alloy_vars", {}).items()},
            "phase_change": {key: value.get() for key, value in getattr(self, "phase_vars", {}).items()},
            "moisture_model": {key: value.get() for key, value in getattr(self, "moisture_vars", {}).items()},
            "moisture_3d": {key: value.get() for key, value in getattr(self, "moisture3d_vars", {}).items()},
            "moisture_3d_property_table": {
                "rows": None if getattr(self, "_moisture3d_property_table", None) is None else [list(row) for row in self._moisture3d_property_table],
                "source": getattr(self, "_moisture3d_property_table_source", None),
            },
            "moisture_boundary": ({
                "times_s": self._moisture_boundary[0],
                "temperatures_c": self._moisture_boundary[1],
                "source": self._moisture_boundary[2],
            } if getattr(self, "_moisture_boundary", None) else None),
            "moisture_3d_boundary": face_data,
            "ai_provider": provider.get() if provider else "OpenAI",
            "ai_model": model.get() if model else "",
        }

    def _load_extra_project_payload(self, data):
        self._moisture_boundary = None
        self._moisture_result = None
        self._moisture3d_result = None
        self._moisture3d_boundary = None
        self._moisture3d_mapping = None
        self._moisture3d_property_table = None
        self._moisture3d_property_table_source = None
        for key, value in data.get("geometry", {}).items():
            if key in getattr(self, "geo_vars", {}): self.geo_vars[key].set(str(value))
        for key, value in data.get("ladle", {}).items():
            if key in getattr(self, "ladle_vars", {}): self.ladle_vars[key].set(str(value))
        for key, value in data.get("materials", {}).items():
            if key in getattr(self, "mat_vars", {}): self.mat_vars[key].set(str(value))
        for key, value in data.get("alloy_cp_reference", {}).items():
            if key in getattr(self, "alloy_vars", {}): self.alloy_vars[key].set(str(value))
        if getattr(self, "alloy_vars", None): self._show_alloy_cp_info()
        for key, value in data.get("phase_change", {}).items():
            if key in getattr(self, "phase_vars", {}): self.phase_vars[key].set(str(value))
        for key, value in data.get("moisture_model", {}).items():
            if key in getattr(self, "moisture_vars", {}): self.moisture_vars[key].set(str(value))
        for key, value in data.get("moisture_3d", {}).items():
            if key in getattr(self, "moisture3d_vars", {}): self.moisture3d_vars[key].set(str(value))
        property_data = data.get("moisture_3d_property_table", {})
        if property_data.get("rows") is not None:
            self._moisture3d_property_table = tuple(tuple(float(v) for v in row) for row in property_data["rows"])
            self._moisture3d_property_table_source = property_data.get("source")
        boundary = data.get("moisture_boundary")
        if boundary and hasattr(self, "_moisture_boundary"):
            self._moisture_boundary = (
                [float(value) for value in boundary.get("times_s", [])],
                [float(value) for value in boundary.get("temperatures_c", [])],
                str(boundary.get("source", "Saved project boundary")),
            )
            self._moisture_result = None
            self._moisture3d_result = None
        face = data.get("moisture_3d_boundary")
        if face and face.get("temperatures_c") is not None:
            self._moisture3d_boundary = (
                [float(value) for value in face.get("times_s", [])],
                face["temperatures_c"],
                str(face.get("source", "Saved spatial face history")),
                str(face.get("source_file", "")),
            )
            self._moisture3d_mapping = face.get("mapping")
            self._moisture3d_result = None
        elif face and face.get("reload_required"):
            self._moisture3d_boundary = None
            self._moisture3d_mapping = face.get("mapping")
            if hasattr(self, "moisture3d_report"):
                self.moisture3d_report.delete("1.0", "end")
                self.moisture3d_report.insert("1.0", "Saved spatial field was too large to embed in the project. Reimport the source HyperView CSV before running.\n"
                    f"Recorded source path: {face.get('source_file', 'unknown')}")
        if hasattr(self, "ai_provider"): self.ai_provider.set(data.get("ai_provider", "OpenAI"))
        if hasattr(self, "ai_model"): self.ai_model.set(data.get("ai_model", ""))


if __name__ == "__main__":
    FoundryWorkbench().mainloop()
