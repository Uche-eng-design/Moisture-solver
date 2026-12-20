#!/usr/bin/env python3
"""Desktop GUI for the vent efficiency tracker."""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import os
import threading
import sys
import json
from datetime import datetime, timezone
from PIL import Image, ImageTk
from foundry_app.ui import GlowButton
from vent_vision_pipeline import build_conditions
from step_geometry import inspect_step
from cast_results import (audit_temperature_coverage, read_temperature_files,
                          read_temperature_text,
                          read_cast_sensor_history_with_locations,
                          read_hyperview_temperature_export, read_hyperview_time_mapping_csv,
                          write_normalized_csv, write_sensor_grid_from_cast_template,
                          collapse_cast_sensors_to_six_wall_history,
                          inspect_cast_run_folder, write_cast_run_inventory_json)

BG = '#F5F7F5'
INK = '#19343B'
TEAL = '#126F68'
GOLD = '#936000'
GOLD_LIGHT = '#DCA92F'
SURFACE = '#E5EEEB'
CARD = '#F5F7F5'
MUTED = '#465C62'
ENTRY_BG = '#FFFFFF'
BORDER = '#B9CAC5'

def resource_path(name):
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)

class VentApp(tk.Tk):
    APP_VERSION = '1.0.0'
    APP_TITLE = 'Vent Efficiency Tracker'

    def __init__(self):
        super().__init__()
        self.title(f'{self.APP_TITLE} {self.APP_VERSION}')
        self.geometry('1120x800')
        self.minsize(900, 650)
        self.configure(bg=BG)
        self.vars = {}
        self.cast_data = None
        self.last_calculation = None
        self.step_status_var = tk.StringVar(value='No STEP model imported')
        self.cast_status_var = tk.StringVar(value='No Inspire Cast results imported')
        self._style()
        self._build()
        self.after(0, self._show_splash)

    def _style(self):
        s=ttk.Style(self); s.theme_use('clam')
        s.configure('.', background=BG, foreground=INK, font=('Segoe UI', 10))
        s.configure('TFrame', background=BG)
        s.configure('Hero.TFrame', background='#0B5E58')
        s.configure('HeroTitle.TLabel', background='#0B5E58', foreground='#FFFFFF', font=('Segoe UI Semibold', 25))
        s.configure('HeroSub.TLabel', background='#0B5E58', foreground='#E0EFEB', font=('Segoe UI', 10))
        s.configure('Card.TFrame', background=CARD, bordercolor=BORDER, relief='solid', borderwidth=1)
        s.configure('TLabel', background=BG, foreground=INK, font=('Segoe UI', 10))
        s.configure('Title.TLabel', background=BG, foreground='#123D46', font=('Segoe UI Semibold', 23))
        s.configure('Sub.TLabel', background=BG, foreground=MUTED, font=('Segoe UI', 10))
        s.configure('Section.TLabel', background=CARD, foreground='#176B63', font=('Segoe UI Semibold', 12))
        s.configure('PathDone.TLabel', background=CARD, foreground=TEAL, font=('Segoe UI Semibold', 10))
        s.configure('PathTodo.TLabel', background=CARD, foreground=MUTED, font=('Segoe UI', 10))
        s.configure('TButton', font=('Segoe UI Semibold', 10), padding=(14,9), background=SURFACE, foreground=INK, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
        s.map('TButton', background=[('active','#D7E8E2'),('pressed','#C8DDD6')], foreground=[('disabled','#6D7E80')])
        s.configure('Accent.TButton', background=TEAL, foreground='#FFFFFF', bordercolor=TEAL, font=('Segoe UI Semibold',10))
        s.map('Accent.TButton', background=[('active','#0B5E58'),('pressed','#084C48')], foreground=[('active','#FFFFFF')])
        s.configure('TEntry', fieldbackground=ENTRY_BG, foreground=INK, insertcolor=TEAL, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, padding=8)
        s.map('TEntry', fieldbackground=[('focus','#F0F8F5')], bordercolor=[('focus',TEAL)])
        s.configure('Treeview', rowheight=34, font=('Segoe UI',10), background='#FFFFFF', fieldbackground='#FFFFFF', foreground=INK, bordercolor=BORDER)
        s.map('Treeview', background=[('selected',TEAL)], foreground=[('selected','#FFFFFF')])
        s.configure('Treeview.Heading', font=('Segoe UI Semibold',10), background=SURFACE, foreground=INK, relief='flat')
        s.map('Treeview.Heading', background=[('active','#D7E8E2')])
        metric_roles = {
            'MetricBlue': ('#EAF3F7', '#205F75'),
            'MetricTeal': ('#E8F4F0', '#176B63'),
            'MetricViolet': ('#F1EFF8', '#594780'),
            'MetricCoral': ('#FFF1E7', '#8A4B1C'),
        }
        for role, (surface, accent) in metric_roles.items():
            s.configure(f'{role}.TFrame', background=surface, bordercolor=BORDER, relief='solid', borderwidth=1)
            s.configure(f'{role}.TLabel', background=surface, foreground=accent, font=('Segoe UI Semibold', 22))
            s.configure(f'{role}Caption.TLabel', background=surface, foreground=INK, font=('Segoe UI Semibold', 10))
        s.configure('TNotebook', background=BG, borderwidth=0, tabmargins=(0,0,0,0))
        s.configure('TNotebook.Tab', padding=(18,12), font=('Segoe UI Semibold',10), background=SURFACE, foreground=MUTED)
        s.map('TNotebook.Tab', background=[('selected','#FFFFFF'),('active','#D7E8E2')], foreground=[('selected',TEAL),('active',INK)])
        s.configure('TScrollbar', background='#C8D8D3', troughcolor=BG, bordercolor=BG, arrowcolor=TEAL)
        s.configure('Horizontal.TProgressbar', troughcolor='#DCE7E3', background=TEAL, bordercolor='#DCE7E3', lightcolor=TEAL, darkcolor=TEAL)

    def _show_splash(self):
        try:
            image=Image.open(resource_path('monarch_splash.png')).convert('RGB')
            image.thumbnail((660,660), Image.Resampling.LANCZOS)
            self.splash_photo=ImageTk.PhotoImage(image)
            splash=tk.Toplevel(self); splash.overrideredirect(True); splash.configure(bg='#050608')
            width,height=splash.winfo_screenwidth(),splash.winfo_screenheight()
            splash.geometry(f'{width}x{height}+0+0')
            splash.attributes('-topmost',True); splash.attributes('-alpha',0.0)
            image_box=tk.Frame(splash,bg='#050608'); image_box.pack(expand=True,fill='both')
            tk.Label(image_box,image=self.splash_photo,bg='#050608',borderwidth=0).place(relx=0.5,rely=0.5,anchor='center')
            rail=tk.Frame(splash,bg='#29251b',height=3); rail.place(relx=0.18,rely=0.86,relwidth=0.64,height=3)
            fill=tk.Frame(rail,bg=GOLD,height=3,width=0); fill.place(x=0,y=0,relheight=1)
            splash.update_idletasks()
            self._splash_window=splash; self._splash_fill=fill; self._splash_rail=rail
            self._fade_splash_in(0.0,0)
        except Exception:
            self.deiconify()

    def _fade_splash_in(self,alpha,step):
        if not self.winfo_exists() or not getattr(self,'_splash_window',None): return
        alpha=min(1.0,alpha+0.12); self._splash_window.attributes('-alpha',alpha)
        width=max(1,int(self._splash_rail.winfo_width()*min(1,step/18)))
        self._splash_fill.configure(width=width)
        if step<18: self.after(24,lambda:self._fade_splash_in(alpha,step+1))
        else: self.after(1050,lambda:self._fade_splash_out(1.0))

    def _fade_splash_out(self,alpha):
        if not self.winfo_exists() or not getattr(self,'_splash_window',None): return
        alpha=max(0.0,alpha-0.14); self._splash_window.attributes('-alpha',alpha)
        if alpha>0: self.after(22,lambda:self._fade_splash_out(alpha))
        else:
            self._splash_window.destroy(); self._splash_window=None

    def _fade_main_in(self,alpha):
        if not self.winfo_exists(): return
        alpha=min(1.0,alpha+0.1); self.attributes('-alpha',alpha)
        if alpha<1: self.after(20,lambda:self._fade_main_in(alpha))

    def _animate_progress(self,target,current=0,steps=18):
        target=max(0,min(100,float(target)))
        current=min(target,current+max(1,target/steps))
        self.progress['value']=current
        if current<target: self.after(16,lambda:self._animate_progress(target,current,steps))

    def _build(self):
        head=ttk.Frame(self,style='Hero.TFrame',padding=(28,20,28,20)); head.pack(fill='x')
        actions=ttk.Frame(head,style='Hero.TFrame'); actions.pack(side='right',anchor='center',padx=(16,0))
        GlowButton(actions,text='Open project…',command=self.open_project).pack(side='left',padx=(0,8))
        GlowButton(actions,text='Save project…',command=self.save_project).pack(side='left',padx=(0,8))
        GlowButton(actions,text='Import Cast results…',command=self.import_cast_results).pack(side='left',padx=(0,8))
        GlowButton(actions,text='Import STEP…',command=self.import_step).pack(side='left',padx=(0,8))
        GlowButton(actions,text='Calculate efficiency  →',style='Accent.TButton',command=self.calculate).pack(side='left')
        ttk.Label(head,text='VENT / FOUNDRY ANALYTICS',style='HeroSub.TLabel').pack(anchor='w')
        ttk.Label(head,text='Foundry Analysis Workbench',style='HeroTitle.TLabel').pack(anchor='w',pady=(3,0))
        ttk.Label(head,text='Start with a task below. The vent screen is the quickest workflow; research tools are marked clearly.',style='HeroSub.TLabel').pack(anchor='w',pady=(4,0))
        ttk.Label(head,textvariable=self.step_status_var,style='HeroSub.TLabel').pack(anchor='w',pady=(7,0))
        self.tabs=ttk.Notebook(self); self.tabs.pack(fill='both',expand=True,padx=24,pady=(4,12))
        self.inputs_tab=ttk.Frame(self.tabs,padding=18); self.tabs.add(self.inputs_tab,text='  Vent Setup  ')
        self.results_tab=ttk.Frame(self.tabs,padding=18); self.tabs.add(self.results_tab,text='  Vent Results  ')
        self.cast_tab=ttk.Frame(self.tabs,padding=18); self.tabs.add(self.cast_tab,text='  Cast Data  ')
        self._inputs(); self._results(); self._cast_data_view()
        foot=ttk.Frame(self,padding=(24,0,24,14)); foot.pack(side='bottom',fill='x')
        ttk.Label(foot,text=f'{self.APP_VERSION} · Screen estimates only · See README_FULL_APP.md for scope and limits',style='Sub.TLabel').pack(side='left')

    def _cast_data_view(self):
        ttk.Label(self.cast_tab,text='Inspire Cast temperature data',style='Title.TLabel').pack(anchor='w')
        ttk.Label(self.cast_tab,textvariable=self.cast_status_var,style='Sub.TLabel').pack(anchor='w',pady=(4,12))
        ttk.Label(self.cast_tab,
                  text='Import compatible Cast CSV/TXT histories, paste a copied Cast callout table, or import the generated HyperView all-node CSV with explicit subcase, selected Temperature or Mold Temperature result, time, temperature and coordinate units. This route does not read H3D directly. Cast 2024.1 sensor histories can be joined to a separate sensor-location export when IDs match. The planner creates volume or six-wall point grids. XYZ-tagged histories can be averaged by cavity wall and loaded into the experimental 3D moisture model; this loses within-wall variation and does not infer heat flux.',
                  style='Sub.TLabel',wraplength=1000,justify='left').pack(anchor='w',pady=(0,12))
        bar=ttk.Frame(self.cast_tab); bar.pack(fill='x',pady=(0,4))
        GlowButton(bar,text='Import / replace files…',command=self.import_cast_results).pack(side='left')
        GlowButton(bar,text='Paste copied Cast callout table…',command=self.import_cast_clipboard).pack(side='left',padx=(8,0))
        GlowButton(bar,text='Join sensor history + locations…',command=self.import_cast_sensor_histories).pack(side='left',padx=(8,0))
        GlowButton(bar,text='Import HyperView nodal CSV…',command=self.import_hyperview_results).pack(side='left',padx=(8,0))
        GlowButton(bar,text='Inspect Cast run folder…',command=self.inspect_cast_run_folder_dialog).pack(side='left',padx=(8,0))
        export_bar=ttk.Frame(self.cast_tab); export_bar.pack(fill='x',pady=(0,8))
        GlowButton(export_bar,text='Audit expected time grid…',command=self.audit_cast_expected_grid).pack(side='left')
        GlowButton(export_bar,text='Generate Cast sensor grid…',command=self.open_cast_sensor_grid_dialog).pack(side='left',padx=(8,0))
        GlowButton(export_bar,text='Create six-wall history…',command=self.export_cast_six_wall_history).pack(side='left',padx=(8,0))
        self.cast_export_button=GlowButton(export_bar,text='Export normalized CSV…',command=self.export_cast_results,state='disabled')
        self.cast_export_button.pack(side='left',padx=(8,0))
        columns=('series','samples','time','temperature','component','region','entity')
        self.cast_tree=ttk.Treeview(self.cast_tab,columns=columns,show='headings',height=12)
        headings=(('series','History / series',250),('samples','Samples',80),('time','Time range (s)',160),
                  ('temperature','Temperature range (°C)',190),('component','Component',120),
                  ('region','Region',120),('entity','Sensor / node',130))
        for col,label,width in headings:
            self.cast_tree.heading(col,text=label); self.cast_tree.column(col,width=width,anchor='w' if col=='series' else 'center')
        self.cast_tree.pack(fill='both',expand=True)
        self.cast_notes=tk.Text(self.cast_tab,wrap='word',font=('Segoe UI',9),bg=ENTRY_BG,fg=INK,
                                insertbackground=GOLD_LIGHT,relief='flat',height=5,padx=8,pady=8)
        self.cast_notes.pack(fill='x',pady=(10,0)); self.cast_notes.insert('1.0','Imported file notes and unit assumptions will appear here.')
        self.cast_notes.configure(state='disabled')
        ttk.Label(self.cast_tab,text='Selected history',style='Section.TLabel').pack(anchor='w',pady=(12,5))
        self.cast_plot=tk.Canvas(self.cast_tab,height=230,bg=ENTRY_BG,highlightthickness=1,highlightbackground=BORDER)
        self.cast_plot.pack(fill='x')
        self.cast_tree.bind('<<TreeviewSelect>>',self._plot_selected_cast_series)

    def inspect_cast_run_folder_dialog(self):
        folder=filedialog.askdirectory(title='Choose completed Inspire Cast run folder',parent=self)
        if not folder:return
        self.cast_notes.configure(state='normal'); self.cast_notes.delete('1.0','end')
        self.cast_notes.insert('1.0','Inspecting run-folder file inventory…\nNo files will be changed or decoded.')
        self.cast_notes.configure(state='disabled')

        def worker():
            try:
                inventory=inspect_cast_run_folder(folder)
                self.after(0,lambda inventory=inventory:self._finish_cast_folder_inspection(inventory,None))
            except Exception as exc:
                self.after(0,lambda error=exc:self._finish_cast_folder_inspection(None,error))
        threading.Thread(target=worker,daemon=True).start()

    def _finish_cast_folder_inspection(self,inventory,error):
        if error:
            messagebox.showerror('Cast folder inspection failed',str(error),parent=self)
            return
        counts=inventory['extension_counts']
        ext_text=', '.join(f'{key}: {value}' for key,value in counts.items()) or 'No files found'
        candidates=inventory['temperature_table_candidates']
        preview='\n'.join(f"• {row['relative_path']} (header row {row['candidate_header']['row_1based']})" for row in candidates[:20])
        if len(candidates)>20: preview+=f"\n… and {len(candidates)-20} more candidate file(s)"
        if not preview: preview='No text file with an obvious time and temperature header was found in the scanned sample.'
        report=(f"Read-only Cast run-folder inventory\nRoot: {inventory['root']}\n"
                f"Files scanned: {inventory['files_scanned']:,} · total file size: {inventory['total_file_size_bytes']:,} bytes"
                f"{' · scan limit reached' if inventory['truncated'] else ''}\n"
                f"Extensions: {ext_text}\n\nCandidate temperature tables (heuristic only):\n{preview}\n\n"
                "Binary result files were not decoded. A candidate table still needs manual checks for Cast provenance, field, units, mesh/node coverage, and timestamps.")
        self.cast_notes.configure(state='normal'); self.cast_notes.delete('1.0','end')
        self.cast_notes.insert('1.0',report); self.cast_notes.configure(state='disabled')
        destination=filedialog.asksaveasfilename(parent=self,title='Save Cast run-folder inventory',
            defaultextension='.json',initialfile='cast_run_inventory.json',filetypes=[('JSON','*.json')])
        if not destination:return
        try:
            write_cast_run_inventory_json(inventory,destination)
            messagebox.showinfo('Cast folder inventory saved',f"Saved read-only inventory JSON to:\n{destination}",parent=self)
        except OSError as exc:
            messagebox.showerror('Could not save inventory',str(exc),parent=self)

    def export_cast_six_wall_history(self):
        if not self.cast_data:
            return messagebox.showinfo('No Cast data','Import temperature histories first.',parent=self)
        labels=('X minimum','X maximum','Y minimum','Y maximum','Z minimum','Z maximum')
        bounds=[]
        for label in labels:
            value=simpledialog.askfloat('Cavity bounds',f'{label} (mm, Cast coordinates):',parent=self)
            if value is None: return
            bounds.append(value)
        tolerance=simpledialog.askfloat('Sensor-to-wall tolerance','Maximum sensor distance from cavity wall (mm):',initialvalue=1.0,minvalue=0.0,parent=self)
        if tolerance is None: return
        try:
            times,values,summary=collapse_cast_sensors_to_six_wall_history(self.cast_data,bounds_mm=tuple(bounds),tolerance_mm=tolerance)
            path=filedialog.asksaveasfilename(parent=self,title='Save six-wall boundary history',defaultextension='.csv',initialfile='six_wall_temperature_history.csv',filetypes=[('CSV','*.csv')])
            if not path: return
            import csv
            headers=('time_s','x_min_c','x_max_c','y_min_c','y_max_c','z_min_c','z_max_c')
            with open(path,'w',newline='',encoding='utf-8') as stream:
                writer=csv.writer(stream); writer.writerow(headers)
                writer.writerows([[f'{t:.12g}']+[f'{v:.12g}' for v in row] for t,row in zip(times,values)])
            if hasattr(self,'_moisture3d_boundary'):
                self._moisture3d_boundary=(times,values,f"Cast sensors averaged to cavity walls ({Path(path).name})",str(path))
                self._moisture3d_mapping=None
                self._moisture3d_result=None
                self._moisture3d_result_source=None
            messagebox.showinfo('Six-wall history created',f'Saved {len(times)} time rows. Minimum sensors contributing to each wall per time: {summary["wall_samples_by_time"]}.\n\nThis averages sensor readings over each wall; it does not preserve temperature variation across the wall.\n{path}',parent=self)
        except (OSError,ValueError) as exc:
            messagebox.showerror('Could not create six-wall history',str(exc),parent=self)

    def audit_cast_expected_grid(self):
        if not self.cast_data:
            return messagebox.showinfo('No Cast data','Import temperature histories first.',parent=self)
        start=simpledialog.askfloat('Expected Cast output grid','Expected first output time (s):',parent=self)
        if start is None: return
        end=simpledialog.askfloat('Expected Cast output grid','Expected last output time (s):',parent=self,initialvalue=start)
        if end is None: return
        step=simpledialog.askfloat('Expected Cast output grid','Expected output interval (s):',parent=self,minvalue=1e-12)
        if step is None: return
        try:
            if end <= start or step <= 0:
                raise ValueError('End time must be after start time and interval must be positive.')
            count=int(round((end-start)/step))
            if count > 100000:
                raise ValueError('The expected grid is over 100,001 frames; use a larger output interval.')
            if abs(start + count*step - end) > max(1e-9, abs(step)*1e-6):
                raise ValueError('The interval must divide the selected time range evenly.')
            expected=[start+i*step for i in range(count+1)]
            audit=audit_temperature_coverage(self.cast_data,expected_times_s=expected,time_tolerance_s=max(1e-6,abs(step)*1e-4))
            text=(f'Expected grid: {len(expected)} frames from {start:g} to {end:g} s at {step:g} s.\n'
                  f'Histories: {audit.history_count}; missing history/time pairs: {audit.missing_history_time_pairs}; '
                  f'duplicate pairs: {audit.duplicate_history_time_rows}.\n\n'
                  'This checks imported tables against the interval you entered. Confirm those times match the Cast run settings; it cannot verify expected mesh-node count or full-field coverage.')
            messagebox.showinfo('Expected time-grid audit',text,parent=self)
        except ValueError as exc:
            messagebox.showerror('Invalid expected time grid',str(exc),parent=self)

    def open_cast_sensor_grid_dialog(self):
        template=filedialog.askopenfilename(title='Choose a sensor-location file exported from Inspire Cast',
            filetypes=[('CSV or text sensor files','*.csv *.txt'),('All files','*.*')])
        if not template: return
        win=tk.Toplevel(self); win.title('Plan an Inspire Cast sensor grid'); win.transient(self); win.grab_set(); win.resizable(False,False)
        ttk.Label(win,text='Plan Inspire Cast point sensors',style='Section.TLabel').grid(row=0,column=0,columnspan=4,sticky='w',padx=16,pady=(14,4))
        ttk.Label(win,text='Use a sensor-location CSV/TXT exported from Cast as the template. Bounds are in millimetres in Cast model coordinates. Spacing is the maximum nominal pitch. Both layouts create point sensors, not a full mesh export.',style='Sub.TLabel',wraplength=560).grid(row=1,column=0,columnspan=4,sticky='w',padx=16,pady=(0,10))
        variables={key:tk.StringVar(value='10' if key=='Spacing' else '')
                   for key in ('X min','X max','Y min','Y max','Z min','Z max','Spacing')}
        ttk.Label(win,text='Axis').grid(row=2,column=0,sticky='w',padx=16)
        ttk.Label(win,text='Minimum (mm)',style='Sub.TLabel').grid(row=2,column=1,sticky='w',padx=8)
        ttk.Label(win,text='Maximum (mm)',style='Sub.TLabel').grid(row=2,column=2,sticky='w',padx=8)
        for row,(low,high) in enumerate((('X min','X max'),('Y min','Y max'),('Z min','Z max')),start=3):
            ttk.Label(win,text=low.split()[0]).grid(row=row,column=0,sticky='w',padx=16,pady=4)
            ttk.Entry(win,textvariable=variables[low],width=12).grid(row=row,column=1,sticky='w',padx=8,pady=4)
            ttk.Entry(win,textvariable=variables[high],width=12).grid(row=row,column=2,sticky='w',padx=8,pady=4)
        ttk.Label(win,text='Spacing (mm)').grid(row=6,column=0,sticky='w',padx=16,pady=4)
        ttk.Entry(win,textvariable=variables['Spacing'],width=12).grid(row=6,column=1,sticky='w',padx=8,pady=4)
        layout=tk.StringVar(value='Volume grid')
        ttk.Label(win,text='Sensor layout').grid(row=7,column=0,sticky='w',padx=16,pady=4)
        ttk.Combobox(win,textvariable=layout,values=('Volume grid','Six rectangular cavity walls'),state='readonly',width=30).grid(row=7,column=1,columnspan=2,sticky='w',padx=8,pady=4)
        ttk.Label(win,text='Six-wall mode places sensors only on the six faces of the bounding box and deduplicates edges/corners.',style='Sub.TLabel',wraplength=560).grid(row=8,column=0,columnspan=4,sticky='w',padx=16,pady=(2,8))
        def generate():
            try:
                bounds=tuple((float(variables[f'{axis} min'].get()),float(variables[f'{axis} max'].get())) for axis in 'XYZ')
                spacing=float(variables['Spacing'].get())
            except ValueError:
                return messagebox.showerror('Check sensor bounds','Enter numeric minimums, maximums, and spacing.',parent=win)
            destination=filedialog.asksaveasfilename(parent=win,title='Save Cast sensor-location file',defaultextension='.csv',initialfile='cast_sensor_grid.csv',filetypes=[('CSV files','*.csv'),('Text files','*.txt')])
            if not destination: return
            try:
                surface_only=layout.get() == 'Six rectangular cavity walls'
                path,count=write_sensor_grid_from_cast_template(template,destination,bounds_mm=bounds,spacing_mm=spacing,surface_only=surface_only)
                layout_name='six-wall surface' if surface_only else 'volume'
                messagebox.showinfo('Sensor grid created',f'Created {count:,} planned {layout_name} point sensors in:\n{path}\n\nIn Cast, import this file in Run Analysis > Advanced > Sensors. Confirm Cast accepts the file and spot-check sensor positions before running. Results still need to be exported from Cast into a compatible time/temperature table; the file does not contain sensor results.',parent=win)
                win.destroy()
            except (OSError,ValueError) as exc:
                messagebox.showerror('Could not create sensor grid',str(exc),parent=win)
        actions=ttk.Frame(win); actions.grid(row=9,column=0,columnspan=4,sticky='e',padx=16,pady=14)
        GlowButton(actions,text='Cancel',command=win.destroy).pack(side='right',padx=(8,0))
        GlowButton(actions,text='Create sensor file…',command=generate).pack(side='right')

    def _plot_selected_cast_series(self,_event=None):
        if not self.cast_data: return
        selected=self.cast_tree.selection()
        if not selected: return
        series=self.cast_tree.item(selected[0],'values')[0]
        samples=self.cast_data.grouped().get(series,[])
        canvas=self.cast_plot; canvas.delete('all')
        width=max(canvas.winfo_width(),500); height=max(canvas.winfo_height(),180)
        left,right,top,bottom=62,width-22,22,height-38
        if len(samples)<2:
            canvas.create_text(width/2,height/2,text='At least two samples are needed to plot this history.',fill=INK)
            return
        t0,t1=min(s.time_s for s in samples),max(s.time_s for s in samples)
        v0,v1=min(s.temperature_c for s in samples),max(s.temperature_c for s in samples)
        if t1==t0: t1=t0+1
        if v1==v0: v1=v0+1
        canvas.create_line(left,top,left,bottom,fill=MUTED)
        canvas.create_line(left,bottom,right,bottom,fill=MUTED)
        canvas.create_text(left-8,top,text=f'{v1:.4g} °C',anchor='e',fill=MUTED,font=('Segoe UI',8))
        canvas.create_text(left-8,bottom,text=f'{v0:.4g} °C',anchor='e',fill=MUTED,font=('Segoe UI',8))
        canvas.create_text(left,bottom+18,text=f'{t0:.4g} s',anchor='w',fill=MUTED,font=('Segoe UI',8))
        canvas.create_text(right,bottom+18,text=f'{t1:.4g} s',anchor='e',fill=MUTED,font=('Segoe UI',8))
        coords=[]
        for sample in samples:
            x=left+(sample.time_s-t0)/(t1-t0)*(right-left)
            y=bottom-(sample.temperature_c-v0)/(v1-v0)*(bottom-top)
            coords.extend((x,y))
        if len(coords)>=4: canvas.create_line(*coords,fill=GOLD_LIGHT,width=2,smooth=False)
        canvas.create_text(width/2,8,text=series,anchor='n',fill=INK,font=('Segoe UI Semibold',9))

    def import_cast_results(self):
        paths=filedialog.askopenfilenames(title='Import Inspire Cast temperature exports',
            filetypes=[('CSV or text exports','*.csv *.txt'),('All files','*.*')])
        if not paths: return
        try:
            dataset=read_temperature_files(paths)
            self._display_cast_dataset(dataset)
        except (OSError,ValueError) as exc:
            messagebox.showerror('Could not import Cast data',str(exc),parent=self)

    def import_cast_clipboard(self):
        try:
            text=self.clipboard_get()
        except tk.TclError as exc:
            messagebox.showerror('Could not read clipboard',
                f'Copy a Cast sensor/callout table first. Clipboard access failed: {exc}',parent=self)
            return
        try:
            dataset=read_temperature_text(text,source_label='Cast clipboard')
            if self.cast_data and not messagebox.askyesno('Replace current Cast data?',
                    'Importing this copied callout table will replace the currently displayed Cast dataset.',parent=self):
                return
            self._display_cast_dataset(dataset)
        except ValueError as exc:
            messagebox.showerror('Could not import copied Cast table',
                f'{exc}\n\nThe copied text needs a header row containing time and temperature columns. If Cast copies a different layout, paste it into a CSV/TXT file and use file import or ask Codex to adapt the parser to that sample.',
                parent=self)

    def import_cast_sensor_histories(self):
        history_source=None
        if self.cast_data and self.cast_data.samples:
            use_current=messagebox.askyesnocancel('Choose sensor history source',
                'Join the currently displayed Cast dataset (including pasted clipboard data) to the location file?\n\nChoose No to import history CSV/TXT files instead.',parent=self)
            if use_current is None:return
            if use_current:
                history_source=self.cast_data
        if history_source is None:
            history_source=filedialog.askopenfilenames(title='Choose Cast sensor time-history table(s)',
                filetypes=[('CSV or text exports','*.csv *.txt'),('All files','*.*')],parent=self)
            if not history_source:return
        location_path=filedialog.askopenfilename(title='Choose matching Cast sensor-location export',
            filetypes=[('CSV or text exports','*.csv *.txt'),('All files','*.*')],parent=self)
        if not location_path:return
        try:
            dataset=read_cast_sensor_history_with_locations(history_source,location_path)
            self._display_cast_dataset(dataset)
        except (OSError,ValueError) as exc:
            messagebox.showerror('Could not join Cast sensor data',str(exc),parent=self)

    def _display_cast_dataset(self,dataset):
        self.cast_data=dataset
        for item in self.cast_tree.get_children(): self.cast_tree.delete(item)
        groups=dataset.grouped()
        for series,samples in groups.items():
            times=[s.time_s for s in samples]; temps=[s.temperature_c for s in samples]
            sample=samples[0]
            self.cast_tree.insert('','end',values=(series,len(samples),
                f'{min(times):.5g}–{max(times):.5g}',f'{min(temps):.5g}–{max(temps):.5g}',
                sample.component or '—',sample.region or '—',sample.entity_id or '—'))
        first=self.cast_tree.get_children()
        if first:
            self.cast_tree.selection_set(first[0])
            self._plot_selected_cast_series()
        tr=dataset.time_range; temp=dataset.temperature_range
        self.cast_status_var.set(f'{len(dataset.samples):,} samples · {len(groups):,} histories · '
            f'{len(dataset.files)} file(s) · time {tr[0]:.5g}–{tr[1]:.5g} s · temperature {temp[0]:.5g}–{temp[1]:.5g} °C')
        notes=[f'Source: {name}' for name in dataset.files] + dataset.assumptions
        audit=audit_temperature_coverage(dataset)
        notes += [
            '',
            'Coverage screen (relative only to timestamps present in the selected files):',
            f'{audit.history_count} histories; {audit.observed_time_count} distinct timestamps; '
            f'{audit.minimum_frames_per_history}–{audit.maximum_frames_per_history} frames per history.',
            f'Missing history/time pairs: {audit.missing_history_time_pairs}; repeated history/time rows: {audit.duplicate_history_time_rows}.',
            f'Histories with XYZ coordinates on every sample: {audit.histories_with_coordinates}; '
            f'without complete coordinates: {audit.histories_without_coordinates}.',
            'This does not verify the expected Cast node count, full-field coverage, pouring interval, or omitted first/last frames.'
        ]
        if audit.duplicate_history_time_rows:
            notes.append('Review repeated history/time rows; they can result from overlapping exports or duplicate records.')
        if audit.missing_history_time_pairs:
            notes.append('Some histories are absent at timestamps present elsewhere. Confirm whether this is expected for the selected result stages.')
        self.cast_notes.configure(state='normal'); self.cast_notes.delete('1.0','end')
        self.cast_notes.insert('1.0','\n'.join(notes) if notes else 'No import assumptions.')
        self.cast_notes.configure(state='disabled')
        self.cast_export_button.configure(state='normal')
        self.tabs.select(self.cast_tab)

    def import_hyperview_results(self):
        import csv
        path=filedialog.askopenfilename(parent=self,title='Choose generated HyperView nodal CSV',
            filetypes=[('CSV files','*.csv'),('All files','*.*')])
        if not path:return
        try:
            with open(path,newline='',encoding='utf-8-sig') as stream:
                reader=csv.DictReader(stream)
                names={str(name).strip().lower():name for name in (reader.fieldnames or [])}
                if 'subcase_id' not in names:
                    raise ValueError('Selected file has no subcase_id column; choose hyperview_temperature_raw.csv from the generated export.')
                result_type_header=names.get('result_type')
                result_types=set()
                subcases=set()
                for row in reader:
                    sid=str(row[names['subcase_id']]).strip()
                    if sid: subcases.add(sid)
                    if result_type_header:
                        value=str(row.get(result_type_header,'')).strip()
                        if value: result_types.add(value.casefold())
                subcases=sorted(subcases)
            if result_type_header and result_types not in ({'temperature'},{'mold temperature'}):
                raise ValueError('Thermal import requires rows tagged only as Temperature or only as Mold Temperature; found: '+(', '.join(sorted(result_types)) if result_types else 'no result type tags'))
            if not result_type_header and not messagebox.askyesno('Confirm legacy HyperView result type',
                    'This CSV has no result_type tag. Confirm in HyperView that its contour values are Temperature or Mold Temperature before importing them as thermal histories.',parent=self):
                return
            if not subcases:
                raise ValueError('No subcase IDs were found in the selected CSV.')
            if len(subcases)==1:
                subcase=subcases[0]
            else:
                subcase=simpledialog.askstring('Select HyperView subcase',
                    'Available subcase IDs: '+', '.join(subcases)+'\nEnter the subcase to import:',parent=self)
                if subcase is None:return
                subcase=subcase.strip()
                if subcase not in subcases:raise ValueError(f'Subcase {subcase!r} is not in the file.')
            use_map=messagebox.askyesno('Map simulation labels to physical time?',
                'Use a subcase_id,simulation_id,time_s CSV map? Choose No only when HyperView simulation labels are physical time values in one known unit.',parent=self)
            time_mapping=None; time_unit=None
            if use_map:
                map_path=filedialog.askopenfilename(parent=self,title='Choose explicit HyperView physical-time map',
                    filetypes=[('CSV files','*.csv'),('All files','*.*')])
                if not map_path:return
                time_mapping=read_hyperview_time_mapping_csv(map_path)
            else:
                time_unit=simpledialog.askstring('HyperView time unit',
                    'Unit of numeric simulation_label_raw values (s, ms, min, h):',initialvalue='s',parent=self)
                if time_unit is None:return
                time_unit=time_unit.strip().lower()
            temp_unit=simpledialog.askstring('HyperView temperature unit','Unit of contour_value_raw (C, K, F):',initialvalue='C',parent=self)
            if temp_unit is None:return
            coord_unit=simpledialog.askstring('HyperView coordinate unit','Unit of x_raw, y_raw, z_raw (m, cm, mm):',initialvalue='mm',parent=self)
            if coord_unit is None:return
            if self.cast_data and not messagebox.askyesno('Replace current Cast data?',
                    'Importing this full-field history will replace the currently displayed Cast dataset.',parent=self):
                return
            dataset=read_hyperview_temperature_export(path,temperature_unit=temp_unit,
                coordinate_unit=coord_unit,time_unit=time_unit,time_mapping=time_mapping,subcase_id=subcase)
            self._display_cast_dataset(dataset)
        except (OSError,ValueError,csv.Error) as exc:
            messagebox.showerror('Could not import HyperView results',str(exc),parent=self)

    def export_cast_results(self):
        if not self.cast_data: return
        path=filedialog.asksaveasfilename(title='Save normalized temperature data',
            defaultextension='.csv',initialfile='cast_temperature_normalized.csv',
            filetypes=[('CSV files','*.csv')])
        if not path: return
        try:
            write_normalized_csv(self.cast_data,path)
            messagebox.showinfo('Cast data exported',f'Normalized samples saved to:\n{path}',parent=self)
        except OSError as exc:
            messagebox.showerror('Could not export Cast data',str(exc),parent=self)

    def _project_payload(self):
        return {'format':'vent-efficiency-project','format_version':1,
                'app_version':self.APP_VERSION,'saved_utc':datetime.now(timezone.utc).isoformat(),
                'inputs':{key:var.get() for key,var in self.vars.items()},
                'vents':[list(self.tree.item(item,'values')) for item in self.tree.get_children()],
                'cast_source_files':list(self.cast_data.files) if self.cast_data else [],
                'extensions':self._extra_project_payload() if hasattr(self,'_extra_project_payload') else {}}

    def save_project(self):
        path=filedialog.asksaveasfilename(title='Save vent project',defaultextension='.ventproj',
            initialfile='vent_project.ventproj',filetypes=[('Vent project','*.ventproj'),('JSON','*.json')])
        if not path: return
        try:
            with open(path,'w',encoding='utf-8') as stream:
                json.dump(self._project_payload(),stream,indent=2,ensure_ascii=False)
        except OSError as exc:
            messagebox.showerror('Could not save project',str(exc),parent=self)
        else:
            messagebox.showinfo('Project saved',f'Project saved to:\n{path}',parent=self)

    def open_project(self):
        path=filedialog.askopenfilename(title='Open vent project',
            filetypes=[('Vent project','*.ventproj *.json'),('All files','*.*')])
        if not path: return
        try:
            with open(path,'r',encoding='utf-8') as stream: data=json.load(stream)
            if data.get('format')!='vent-efficiency-project' or data.get('format_version')!=1:
                raise ValueError('Unsupported project format or version.')
            for key,value in data.get('inputs',{}).items():
                if key in self.vars: self.vars[key].set(str(value))
            for item in self.tree.get_children(): self.tree.delete(item)
            for row in data.get('vents',[]):
                if len(row)==3: self.tree.insert('','end',values=row)
            if hasattr(self,'_load_extra_project_payload'):
                self._load_extra_project_payload(data.get('extensions',{}))
            self._invalidate_report()
            self.last_calculation=None
        except (OSError,ValueError,json.JSONDecodeError) as exc:
            messagebox.showerror('Could not open project',str(exc),parent=self)
        else:
            sources=data.get('cast_source_files',[])
            note=(' Cast source paths are recorded; re-import the files to review their histories.' if sources else '')
            messagebox.showinfo('Project opened','Inputs and vent groups restored.'+note,parent=self)

    def export_calculation_report(self):
        if not self.last_calculation: return
        path=filedialog.asksaveasfilename(title='Export calculation report',defaultextension='.json',
            initialfile='vent_calculation_report.json',filetypes=[('JSON report','*.json')])
        if not path: return
        try:
            with open(path,'w',encoding='utf-8') as stream:
                json.dump(self.last_calculation,stream,indent=2,ensure_ascii=False)
        except OSError as exc:
            messagebox.showerror('Could not export report',str(exc),parent=self)
        else:
            messagebox.showinfo('Report exported',f'Calculation report saved to:\n{path}',parent=self)

    def _card(self,parent,title,fields,defaults):
        card=ttk.Frame(parent,style='Card.TFrame',padding=16)
        ttk.Label(card,text=title,style='Section.TLabel').grid(row=0,column=0,columnspan=6,sticky='w',pady=(0,12))
        for i,(key,label,unit) in enumerate(fields):
            row=i//2; col=(i%2)*3
            ttk.Label(card,text=label,background=CARD).grid(row=row+1,column=col,sticky='w',padx=(0,8),pady=6)
            v=tk.StringVar(value=str(defaults.get(key,''))); self.vars[key]=v
            ent=ttk.Entry(card,textvariable=v,width=13); ent.grid(row=row+1,column=col+1,sticky='ew',padx=(0,18),pady=6)
            ttk.Label(card,text=unit,background=CARD,foreground=MUTED).grid(row=row+1,column=col+2,sticky='w')
        card.columnconfigure(1,weight=1); card.columnconfigure(4,weight=1)
        return card

    def _inputs(self):
        canvas=tk.Canvas(self.inputs_tab,bg=BG,highlightthickness=0)
        sb=ttk.Scrollbar(self.inputs_tab,orient='vertical',command=canvas.yview)
        inner=ttk.Frame(canvas); inner.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.create_window((0,0),window=inner,anchor='nw',width=canvas.winfo_width())
        canvas.configure(yscrollcommand=sb.set); canvas.pack(side='left',fill='both',expand=True); sb.pack(side='right',fill='y')
        canvas.bind('<Configure>',lambda e:canvas.itemconfigure(1,width=e.width))
        ttk.Label(inner,text='Vent capacity screen',style='Title.TLabel').pack(anchor='w',pady=(0,4))
        ttk.Label(inner,text='Enter the mould, metal, gas-source and vent information below, then choose “Calculate efficiency”. Units are printed beside each field. Existing numbers are example starting values; replace them with your process data before relying on the result. Press F1 for help on this screen.',style='Sub.TLabel',wraplength=1000,justify='left').pack(anchor='w',pady=(0,14))
        geometry=[('L','Mould box length','mm'),('W','Mould box width','mm'),('Hb','Mould box height','mm'),('rho_sand','Sand bulk density','kg/m³'),('V_l','Cavity volume','L'),('h_cav','Cavity height','mm'),('H_s','Basin top to cavity bottom','mm'),('rho_m','Molten metal density','kg/m³'),('T_pour','Pouring temperature','°C'),('T_amb','Ambient temperature','°C'),('t_fill','Fill time','s')]
        gas=[('m_binder','Binder mass','kg'),('comb_pct','Binder combustible content','%'),('moist_pct','Sand moisture content','%'),('A_cav_cm2','Cavity area (blank = estimate)','cm²'),('alpha','Sand thermal diffusivity','m²/s'),('M_comb_g','Combustion gas molar mass','g/mol'),('theta','Vent gas temperature fraction','0–1')]
        perm=[('P_afs','Sand permeability (0 disables)','AFS'),('L_perm_mm','Sand path (blank = estimate)','mm'),('psi','Cavity area exposed to sand','0–1'),('K','Entrance + exit loss coefficient','K'),('loss','Gating pressure loss','Pa')]
        for card in (self._card(inner,'Mould and casting',geometry,dict(L=500,W=400,Hb=300,rho_sand=1600,V_l=2,h_cav=80,H_s=180,rho_m=7000,T_pour=1400,T_amb=25,t_fill=8)),self._card(inner,'Gas sources and assumptions',gas,dict(m_binder=2,comb_pct=50,moist_pct=3,A_cav_cm2='',alpha=5e-7,M_comb_g=28,theta=.3)),self._card(inner,'Permeability and pressure',perm,dict(P_afs=0,L_perm_mm='',psi=.5,K=1.5,loss=0))): card.pack(fill='x',pady=(0,12))
        vents=ttk.Frame(inner,style='Card.TFrame',padding=16); vents.pack(fill='x',pady=(0,12))
        ttk.Label(vents,text='Vent groups',style='Section.TLabel').pack(anchor='w',pady=(0,10))
        bar=ttk.Frame(vents,style='Card.TFrame'); bar.pack(fill='x')
        self.tree=ttk.Treeview(bar,columns=('count','diameter','height'),show='headings',height=4)
        for c,t,w in [('count','Vent count',140),('diameter','Diameter (mm)',180),('height','Height above cavity (mm)',250)]: self.tree.heading(c,text=t); self.tree.column(c,width=w,anchor='center')
        self.tree.pack(side='left',fill='x',expand=True)
        controls=ttk.Frame(bar,style='Card.TFrame',padding=(12,0)); controls.pack(side='left',fill='y')
        for label,cmd in [('Add group',self.add_vent),('Edit selected',self.edit_vent),('Remove',self.remove_vent)]: GlowButton(controls,text=label,command=cmd).pack(fill='x',pady=3)
        self.tree.insert('', 'end', values=(4,4,150))

    def _results(self):
        self.banner=ttk.Label(self.results_tab,text='Enter the design inputs, then calculate.',font=('Segoe UI Semibold',16),padding=18,background='#E8F4F0',foreground='#176B63')
        self.banner.pack(fill='x',pady=(0,12))
        cards=ttk.Frame(self.results_tab); cards.pack(fill='x')
        self.metrics={}
        metric_styles=[('MetricBlue.TFrame','Blue'),('MetricTeal.TFrame','Teal'),('MetricViolet.TFrame','Violet'),('MetricCoral.TFrame','Coral')]
        for i,(key,label) in enumerate([('eta','Evacuation efficiency'),('allow','Allowable pressure'),('required','Required pressure'),('margin','Safety margin')]):
            frame_style,color=metric_styles[i]
            c=ttk.Frame(cards,style=frame_style,padding=16); c.grid(row=0,column=i,sticky='nsew',padx=(0 if i==0 else 6,0))
            ttk.Label(c,text=label,style=f'Metric{color}Caption.TLabel').pack(anchor='w')
            v=ttk.Label(c,text='—',style=f'Metric{color}.TLabel'); v.pack(anchor='w',pady=(8,0)); self.metrics[key]=v
        for i in range(4): cards.columnconfigure(i,weight=1)
        self.progress=ttk.Progressbar(self.results_tab,maximum=100,mode='determinate',length=450)
        self.progress.pack(fill='x',pady=(13,0))
        self.progress_label=ttk.Label(self.results_tab,text='Capacity score',style='Sub.TLabel'); self.progress_label.pack(anchor='e')
        breakdown=ttk.Frame(self.results_tab,style='Card.TFrame',padding=16); breakdown.pack(fill='both',expand=True,pady=14)
        ttk.Label(breakdown,text='Capacity and vent breakdown',style='Section.TLabel').pack(anchor='w',pady=(0,10))
        self.summary=tk.Text(breakdown,wrap='word',font=('Consolas',10),bg=ENTRY_BG,fg=INK,insertbackground=GOLD_LIGHT,relief='flat',height=18,padx=4,pady=4)
        self.summary.pack(fill='both',expand=True)
        GlowButton(self.results_tab,text='Export calculation report…',command=self.export_calculation_report,state='disabled').pack(anchor='e',pady=(0,6))
        self.report_button=self.results_tab.winfo_children()[-1]
        for variable in self.vars.values():
            variable.trace_add('write',self._invalidate_report)

    def _invalidate_report(self,*_args):
        self.last_calculation=None
        if hasattr(self,'report_button'):
            self.report_button.configure(state='disabled')

    def _number(self,key,optional=False):
        raw=self.vars[key].get().strip()
        if optional and not raw: return None
        return float(raw)

    def import_step(self):
        path=filedialog.askopenfilename(
            title='Import STEP model',
            filetypes=[('STEP CAD files','*.step *.stp'),('All files','*.*')])
        if not path: return
        self.step_status_var.set('Reading STEP geometry…')
        threading.Thread(target=self._step_worker,args=(path,),daemon=True).start()

    def _step_worker(self,path):
        try:
            data=inspect_step(path)
            self.after(0,self._review_step,path,data)
        except Exception as exc:
            self.after(0,self._step_import_failed,str(exc))

    def _step_import_failed(self,error):
        self.step_status_var.set('STEP import failed')
        messagebox.showerror('STEP import failed',error,parent=self)

    def _review_step(self,path,data):
        win=tk.Toplevel(self); win.title('Review STEP dimensions'); win.transient(self); win.geometry('900x650'); win.minsize(760,540)
        outer=ttk.Frame(win,padding=20); outer.pack(fill='both',expand=True)
        ttk.Label(outer,text='STEP geometry found',style='Title.TLabel').pack(anchor='w')
        overall=data['overall']
        summary=(f"{os.path.basename(path)}  ·  {data['solid_count']} solid(s)  ·  "
                 f"overall X {overall['x']:.2f} × Y {overall['y']:.2f} × Z {overall['z']:.2f} mm")
        ttk.Label(outer,text=summary,style='Sub.TLabel').pack(anchor='w',pady=(5,8))
        ttk.Label(outer,text='X and Y become mould length and width; Z is treated as vertical. '
                  'Choose the solid representing the casting cavity before applying its volume, '
                  'height and surface area. Review every imported value.',style='Sub.TLabel',wraplength=840).pack(anchor='w',pady=(0,14))

        body=ttk.Frame(outer); body.pack(fill='both',expand=True)
        left=ttk.Frame(body); left.pack(side='left',fill='both',expand=True,padx=(0,10))
        ttk.Label(left,text='Solid candidates',style='Section.TLabel').pack(anchor='w',pady=(0,6))
        solids=ttk.Treeview(left,columns=('name','volume','bbox'),show='headings',selectmode='browse',height=8)
        solids.heading('name',text='Component'); solids.heading('volume',text='Volume (L)'); solids.heading('bbox',text='X × Y × Z (mm)')
        solids.column('name',width=70,anchor='w'); solids.column('volume',width=90,anchor='e'); solids.column('bbox',width=205,anchor='center')
        solids.pack(fill='both',expand=True)
        solid_items={}
        for comp in data.get('components',[]):
            b=comp['bounds']; item=solids.insert('','end',values=(comp['name'],f"{comp['volume_mm3']/1e6:.4f}",f"{b['x']:.1f} × {b['y']:.1f} × {b['z']:.1f}"))
            solid_items[item]=comp
        if solid_items:
            largest=max(solid_items,key=lambda i:solid_items[i]['volume_mm3'])
            solids.selection_set(largest)

        right=ttk.Frame(body); right.pack(side='left',fill='both',expand=True,padx=(10,0))
        ttk.Label(right,text='Vertical cylindrical features',style='Section.TLabel').pack(anchor='w',pady=(0,6))
        ttk.Label(right,text='Possible vent features; inspect and select only true vents.',style='Sub.TLabel',wraplength=400).pack(anchor='w',pady=(0,6))
        candidates=ttk.Treeview(right,columns=('count','diameter','height'),show='headings',selectmode='extended',height=8)
        for col,label,width in [('count','Count',65),('diameter','Dia. (mm)',100),('height','Axial span (mm)',125)]:
            candidates.heading(col,text=label); candidates.column(col,width=width,anchor='center')
        candidates.pack(fill='both',expand=True)
        for group in data.get('vertical_cylinders',[]):
            candidates.insert('','end',values=(group['count'],f"{group['diameter_mm']:.2f}",f"{group['height_mm']:.1f}"))
        if not data.get('vertical_cylinders'):
            ttk.Label(right,text='No vertical cylindrical faces detected.',style='Sub.TLabel').pack(anchor='w',pady=8)

        def add_candidates():
            selection=candidates.selection()
            if not selection: return messagebox.showinfo('Select candidate features','Select one or more cylindrical groups first.',parent=win)
            groups=data.get('vertical_cylinders',[])
            for item in selection:
                idx=candidates.index(item); group=groups[idx]
                self.tree.insert('','end',values=(group['count'],f"{group['diameter_mm']:.2f}",f"{group['height_mm']:.1f}"))
            self._invalidate_report()
            messagebox.showinfo('Vent candidates added','Review the vent count, diameter and height in the main Vent groups table. The STEP feature span was used as the initial height.',parent=win)

        def apply_geometry():
            b=data['overall']
            for key,value in [('L',b['x']),('W',b['y']),('Hb',b['z'])]: self.vars[key].set(f'{value:.3f}')
            selection=solids.selection()
            chosen=solid_items.get(selection[0]) if selection else None
            if chosen:
                self.vars['V_l'].set(f"{chosen['volume_mm3']/1e6:.6f}")
                self.vars['h_cav'].set(f"{chosen['bounds']['z']:.3f}")
                self.vars['A_cav_cm2'].set(f"{chosen['area_mm2']/100:.3f}")
            self.step_status_var.set(f"Loaded {os.path.basename(path)} · dimensions in mm · Z treated as vertical")
            win.destroy()
            messagebox.showinfo('Dimensions imported',
                'Overall STEP bounds filled the mould length, width and height. '
                + ('Selected solid filled cavity volume, height and surface area. ' if chosen else 'No solid was selected, so cavity values were left unchanged. ')
                + 'Basin-top-to-cavity-bottom height is not inferred; enter or verify it manually. '
                + 'STEP names and cylindrical features do not identify foundry roles automatically.',parent=self)

        controls=ttk.Frame(outer); controls.pack(fill='x',pady=(14,0))
        GlowButton(controls,text='Add selected cylinders to vent groups',command=add_candidates).pack(side='left')
        GlowButton(controls,text='Apply selected dimensions',style='Accent.TButton',command=apply_geometry).pack(side='right')

    def _show_result_popup(self, eta, allow, required, margin):
        win=tk.Toplevel(self)
        win.title('Calculation result')
        win.transient(self)
        win.resizable(False,False)
        passed=eta>=1.0
        color='#176B63' if passed else '#8A4B1C'
        bg='#E8F4F0' if passed else '#FFF1E7'
        win.configure(bg=BG)
        tk.Frame(win,bg=color,height=4).pack(fill='x')
        body=tk.Frame(win,bg=CARD,padx=28,pady=24); body.pack(fill='both',expand=True)
        tk.Label(body,text='DESIGN CHECK',bg=CARD,fg=MUTED,font=('Segoe UI Semibold',10)).pack(anchor='w')
        tk.Label(body,text=f'{eta*100:.1f}%',bg=CARD,fg=color,font=('Segoe UI Semibold',34)).pack(anchor='w',pady=(4,0))
        tk.Label(body,text='PASS — capacity meets the gas load' if passed else 'BELOW TARGET — review vent capacity',bg=bg,fg=color,font=('Segoe UI Semibold',11),padx=12,pady=10).pack(fill='x',pady=(10,18))
        rows=[('Allowable back-pressure',f'{allow:,.0f} Pa'),('Required back-pressure','Above model limit' if required is None else f'{required:,.0f} Pa'),('Safety margin','—' if required is None or required==0 else f'{margin:.2f}×')]
        for label,value in rows:
            line=tk.Frame(body,bg=CARD); line.pack(fill='x',pady=4)
            tk.Label(line,text=label,bg=CARD,fg=MUTED,font=('Segoe UI',10)).pack(side='left')
            tk.Label(line,text=value,bg=CARD,fg=INK,font=('Segoe UI Semibold',10)).pack(side='right')
        actions=tk.Frame(body,bg=CARD); actions.pack(fill='x',pady=(20,0))
        GlowButton(actions,text='View full breakdown',style='Accent.TButton',command=lambda:(self.tabs.select(self.results_tab),win.destroy())).pack(side='left')
        GlowButton(actions,text='Close',command=win.destroy).pack(side='right')
        win.update_idletasks()
        x=self.winfo_rootx()+(self.winfo_width()-win.winfo_width())//2
        y=self.winfo_rooty()+(self.winfo_height()-win.winfo_height())//2
        win.geometry(f'+{x}+{y}')
        win.lift(); win.focus_force()

    def add_vent(self): self._vent_dialog()
    def edit_vent(self):
        sel=self.tree.selection()
        if not sel: return messagebox.showinfo('Select a vent group','Choose a row to edit.')
        self._vent_dialog(sel[0],self.tree.item(sel[0],'values'))
    def remove_vent(self):
        selection=self.tree.selection()
        for item in selection: self.tree.delete(item)
        if selection: self._invalidate_report()
    def _vent_dialog(self,item=None,values=('', '', '')):
        win=tk.Toplevel(self); win.title('Vent group'); win.transient(self); win.grab_set(); win.resizable(False,False)
        fields=[]
        for i,(label,value) in enumerate(zip(('Number of vents','Diameter (mm)','Height above cavity (mm)'),values)):
            ttk.Label(win,text=label).grid(row=i,column=0,padx=16,pady=8,sticky='w'); v=tk.StringVar(value=str(value)); ttk.Entry(win,textvariable=v,width=20).grid(row=i,column=1,padx=16,pady=8); fields.append(v)
        def save():
            try:
                vals=[int(fields[0].get()),float(fields[1].get()),float(fields[2].get())]
                if min(vals)<=0: raise ValueError()
            except ValueError: return messagebox.showerror('Check values','Enter a positive whole number of vents and positive dimensions.',parent=win)
            if item: self.tree.item(item,values=vals)
            else: self.tree.insert('','end',values=vals)
            self._invalidate_report()
            win.destroy()
        GlowButton(win,text='Save group',style='Accent.TButton',command=save).grid(row=3,column=0,columnspan=2,pady=12)

    def calculate(self):
        try:
            p={}
            for k in ('L','W','Hb'): p[k]=self._number(k)*1e-3
            p.update(rho_sand=self._number('rho_sand'),V_cav=self._number('V_l')*1e-3,h_cav=self._number('h_cav')*1e-3,H_s=self._number('H_s')*1e-3,rho_m=self._number('rho_m'),T_pour=self._number('T_pour')+273.15,T_amb=self._number('T_amb')+273.15,t_fill=self._number('t_fill'),m_binder=self._number('m_binder'),comb_pct=self._number('comb_pct'),moist_pct=self._number('moist_pct'),alpha=self._number('alpha'),M_comb=self._number('M_comb_g')*1e-3,theta=self._number('theta'),K=self._number('K'),loss=self._number('loss'))
            if min(p[k] for k in ('L','W','Hb','rho_sand','V_cav','h_cav','H_s','rho_m','t_fill','alpha','M_comb')) <= 0:
                raise ValueError('Dimensions, densities, fill time, and physical constants must be greater than zero.')
            if p['T_pour'] < 373.15 or p['T_amb'] < 233.15: raise ValueError('Pour temperature must be at least 100 °C and ambient temperature at least −40 °C.')
            if not 0<=p['comb_pct']<=100 or not 0<=p['moist_pct']<=100 or not 0<p['theta']<=1: raise ValueError('Percentages must be 0–100 and temperature fraction must be above 0 and at most 1.')
            if min(p['m_binder'],p['loss'],p['K'])<0: raise ValueError('Binder mass, gating loss, and K cannot be negative.')
            p['A_cav']=self._number('A_cav_cm2',True); p['A_cav']=p['A_cav']*1e-4 if p['A_cav'] else 6*p['V_cav']**(2/3)
            p['P_afs']=self._number('P_afs'); p['perm']=0; p['A_perm']=0; p['L_perm']=1
            if p['P_afs']<0: raise ValueError('Permeability cannot be negative.')
            if p['P_afs']>0:
                from vent_efficiency_checker import afs_to_perm_m2
                psi=self._number('psi')
                if not 0<psi<=1: raise ValueError('Exposed fraction must be above 0 and at most 1.')
                p['perm']=afs_to_perm_m2(p['P_afs']); p['A_perm']=p['A_cav']*psi
                li=self._number('L_perm_mm',True)
                if li is not None and li<=0: raise ValueError('Sand path must be greater than zero.')
                p['L_perm']=li*1e-3 if li else max((min(p['L'],p['W'],p['Hb'])-p['V_cav']**(1/3))/2,.005)
            p['vents']=[(int(v[0]),float(v[1])*1e-3,float(v[2])*1e-3) for v in (self.tree.item(x,'values') for x in self.tree.get_children())]
            if not p['vents']: raise ValueError('Add at least one vent group.')
            p['provenance']={}
            c,d=build_conditions(p)
            eta=c.efficiency(p['vents']); req=c.required_dP(p['vents']); qv=c.vent_flow(p['vents'],c.dP_all); qs=c.Cp*c.dP_all
            self.last_calculation={
                'format':'vent-efficiency-report','format_version':1,'app_version':self.APP_VERSION,
                'calculated_utc':datetime.now(timezone.utc).isoformat(),
                'result':{'efficiency_fraction':eta,'efficiency_percent':eta*100,
                    'allowable_back_pressure_Pa':c.dP_all,
                    'required_back_pressure_Pa':req,
                    'safety_margin':None if req is None or req==0 else c.dP_all/req,
                    'required_flow_m3_s':c.Q_req,'metal_fill_flow_m3_s':c.Q_m,
                    'estimated_gas_flow_m3_s':c.Q_g,'vent_capacity_m3_s':qv,
                    'sand_capacity_m3_s':qs,'steam_mass_estimate_kg':d['m_moist'],
                    'binder_gas_mass_estimate_kg':d['m_comb'],
                    'total_gas_mass_estimate_kg':d['m_gas'],
                    'estimated_vent_gas_temperature_C':c.T_gas-273.15},
                'inputs':{key:var.get() for key,var in self.vars.items()},
                'vent_groups':[{'count':n,'diameter_m':diam,'height_m':h} for n,diam,h in p['vents']],
                'limitations':['Quasi-steady vent flow model; not a transient CFD calculation.',
                    'Gas generation is a heated-skin estimate and does not resolve evaporation or condensation locations.',
                    'Imported Inspire Cast temperature histories are not used in this calculation.']}
            self.report_button.configure(state='normal')
            self.banner.configure(text=('✓  PASS — design clears the gas load' if eta>=1 else f'⚠  BELOW TARGET — {100*(1-eta):.1f}% of required flow exceeds capacity'),background='#E8F4F0' if eta>=1 else '#FFF1E7',foreground='#176B63' if eta>=1 else '#8A4B1C')
            self._animate_progress(eta*100)
            self.progress_label.configure(text=f'Capacity score  ·  {eta*100:.1f}%')
            self.metrics['eta'].configure(text=f'{eta*100:.1f}%'); self.metrics['allow'].configure(text=f'{c.dP_all:,.0f} Pa'); self.metrics['required'].configure(text=('> model limit' if req is None else f'{req:,.0f} Pa'))
            self.metrics['margin'].configure(text=('—' if req is None or req==0 else f'{c.dP_all/req:.2f}×'))
            lines=[f'Total flow required:       {c.Q_req:.3e} m³/s',f'Metal fill flow:           {c.Q_m:.3e} m³/s',f'Gas generation flow:       {c.Q_g:.3e} m³/s',f'Vent capacity at limit:    {qv:.3e} m³/s',f'Sand capacity at limit:    {qs:.3e} m³/s',f'Gas evolved:               {d["m_gas"]:.4g} kg',f'Vent gas temperature:      {c.T_gas-273.15:.1f} °C','',f'{"Group":<8}{"Count":>7}{"Dia mm":>10}{"Height mm":>13}{"Flow m³/s":>15}']
            for i,(n,diam,h) in enumerate(p['vents'],1):
                v=c.vent_velocity(diam,h,min(req or c.dP_all,c.dP_all)); flow=n*3.14159265*diam**2/4*v
                lines.append(f'{i:<8}{n:>7}{diam*1000:>10.1f}{h*1000:>13.1f}{flow:>15.3e}')
            if eta<1:
                scale=c.diameter_scale_for_full(p['vents']); lines+=['',('Resize hint: even 10× diameter is insufficient.' if scale is None else f'Resize hint: scale diameters by ×{scale:.2f}.')]
            lines+=['','Model notes: heated-skin gas generation is an estimate. 100% efficiency is necessary, not sufficient, for defect-free filling.']
            self.summary.configure(state='normal'); self.summary.delete('1.0','end'); self.summary.insert('1.0','\n'.join(lines)); self.summary.configure(state='disabled'); self.tabs.select(self.results_tab)
            self.update_idletasks()
            self._show_result_popup(eta,c.dP_all,req,0 if req is None or req==0 else c.dP_all/req)
        except Exception as e: messagebox.showerror('Could not calculate',str(e))

if __name__=='__main__': VentApp().mainloop()


