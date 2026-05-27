import json
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

ROOT_DIR = Path(r"F:\mixon2_notebook")
RUNNER_PS1 = ROOT_DIR / "run_full_1_to_3.ps1"
CONFIG_PATH = ROOT_DIR / "config" / "app_ui_defaults.json"
REFS_DEFAULT = ROOT_DIR / "config" / "refs.txt"
REFS_UI_PATH = ROOT_DIR / "config" / "refs_from_ui.txt"
FASE5_SCRIPT_DEFAULT = Path(r"F:\mixon2_notebook\AUTOMATIZACION\fase 5\subtitular_7.py")


class PipelineApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Mixon Pipeline Runner (Fases)")
        self.root.geometry("1040x760")

        self.proc = None
        self.log_queue: queue.Queue[str] = queue.Queue()

        self.vars = {
            "master_video": tk.StringVar(),
            "master_name": tk.StringVar(),
            "refs": tk.StringVar(value=str(REFS_DEFAULT)),
            "analysis_dir": tk.StringVar(),
            "program": tk.StringVar(value="giro_perfecto"),
            "prefix": tk.StringVar(value="gp_auto"),
            "only_clip": tk.StringVar(),
            "before_sec": tk.StringVar(value="12"),
            "after_sec": tk.StringVar(value="180"),
            "run_fase1": tk.BooleanVar(value=True),
            "run_fase2": tk.BooleanVar(value=True),
            "run_fase3": tk.BooleanVar(value=True),
            "run_fase5": tk.BooleanVar(value=False),
            "fase3_mode": tk.StringVar(value="auto_por_secuencia"),
            "fase5_script": tk.StringVar(value=str(FASE5_SCRIPT_DEFAULT)),
            "fase5_mp3_dir": tk.StringVar(),
            "start_executor": tk.BooleanVar(value=True),
            "no_queue": tk.BooleanVar(value=False),
        }

        self._build_ui()
        self._load_defaults()
        self._poll_logs()

    def _build_ui(self):
        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill="both", expand=True)

        title = ttk.Label(frame, text="Mixon Runner Modular (1/2/3/5)", font=("Segoe UI", 15, "bold"))
        title.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))

        fases = ttk.Frame(frame)
        fases.grid(row=1, column=0, columnspan=4, sticky="w", pady=(0, 6))
        ttk.Label(fases, text="Fases a correr:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Checkbutton(fases, text="Fase 1 (recorte)", variable=self.vars["run_fase1"]).grid(row=0, column=1, sticky="w", padx=(0, 12))
        ttk.Checkbutton(fases, text="Fase 2 (transcripción)", variable=self.vars["run_fase2"]).grid(row=0, column=2, sticky="w", padx=(0, 12))
        ttk.Checkbutton(fases, text="Fase 3 (Claude + JSX)", variable=self.vars["run_fase3"]).grid(row=0, column=3, sticky="w", padx=(0, 12))
        ttk.Checkbutton(fases, text="Fase 5 (subtítulos)", variable=self.vars["run_fase5"]).grid(row=0, column=4, sticky="w")

        fase3_mode_row = ttk.Frame(fases)
        fase3_mode_row.grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
        ttk.Label(fase3_mode_row, text="Modo Fase 3:").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Radiobutton(
            fase3_mode_row,
            text="Auto ejecutar por secuencia (SECUENCIA 01/02/...)",
            variable=self.vars["fase3_mode"],
            value="auto_por_secuencia",
        ).grid(row=0, column=1, sticky="w", padx=(0, 12))
        ttk.Radiobutton(
            fase3_mode_row,
            text="Solo generar scripts (manual)",
            variable=self.vars["fase3_mode"],
            value="solo_generar",
        ).grid(row=0, column=2, sticky="w")

        self._row_file(frame, 2, "Master Video (.mp4)", "master_video", pick_file=True)
        self._row_text(frame, 3, "Master Name", "master_name")
        self._row_file(frame, 4, "Refs File (.txt)", "refs", pick_file=True)
        self._row_file(frame, 5, "Analysis Dir", "analysis_dir", pick_dir=True)
        self._row_combo(frame, 6, "Programa (prompt Claude)", "program", ["giro_perfecto", "hoy_hay_que_ganar"])
        self._row_text(frame, 7, "Prefix", "prefix")
        self._row_text(frame, 8, "Retry Clip Slug (solo Fase 3)", "only_clip")

        ttk.Label(frame, text="Refs (texto en app, opcional: pisa Refs File)").grid(row=9, column=0, columnspan=4, sticky="w", pady=(8, 2))
        self.refs_text = tk.Text(frame, height=7, wrap="word", font=("Consolas", 10))
        self.refs_text.grid(row=10, column=0, columnspan=4, sticky="nsew", pady=(0, 4))

        self._row_file(frame, 11, "Fase 5 Script (subtitular_7.py)", "fase5_script", pick_file=True)
        self._row_file(frame, 12, "Fase 5 MP3 Dir", "fase5_mp3_dir", pick_dir=True)

        ttk.Label(frame, text="Before Sec").grid(row=13, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.vars["before_sec"], width=12).grid(row=13, column=1, sticky="w", pady=4)
        ttk.Label(frame, text="After Sec").grid(row=13, column=2, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.vars["after_sec"], width=12).grid(row=13, column=3, sticky="w", pady=4)

        opts = ttk.Frame(frame)
        opts.grid(row=14, column=0, columnspan=4, sticky="w", pady=(10, 6))
        ttk.Checkbutton(opts, text="Start Executor (Premiere, solo fase 3)", variable=self.vars["start_executor"]).grid(row=0, column=0, sticky="w", padx=(0, 18))
        ttk.Checkbutton(opts, text="No Queue (solo fase 3)", variable=self.vars["no_queue"]).grid(row=0, column=1, sticky="w")

        btns = ttk.Frame(frame)
        btns.grid(row=15, column=0, columnspan=4, sticky="w", pady=(6, 10))
        self.run_btn = ttk.Button(btns, text="Run Fases", command=self.run_pipeline)
        self.run_btn.grid(row=0, column=0, padx=(0, 8))
        self.retry_btn = ttk.Button(btns, text="Retry Clip (Fase 3)", command=self.retry_clip_fase3)
        self.retry_btn.grid(row=0, column=1, padx=(0, 8))
        self.stop_btn = ttk.Button(btns, text="Stop", command=self.stop_pipeline, state="disabled")
        self.stop_btn.grid(row=0, column=2, padx=(0, 8))
        ttk.Button(btns, text="Save Defaults", command=self.save_defaults).grid(row=0, column=3, padx=(0, 8))
        ttk.Button(btns, text="Load Defaults", command=self._load_defaults).grid(row=0, column=4, padx=(0, 8))
        ttk.Button(btns, text="Clear Log", command=self.clear_log).grid(row=0, column=5)

        log_label = ttk.Label(frame, text="Execution Log")
        log_label.grid(row=16, column=0, columnspan=4, sticky="w")
        self.log_text = tk.Text(frame, height=24, wrap="word", font=("Consolas", 10))
        self.log_text.grid(row=17, column=0, columnspan=4, sticky="nsew", pady=(5, 0))

        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        scrollbar.grid(row=17, column=4, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)

        frame.rowconfigure(10, weight=1)
        frame.rowconfigure(17, weight=2)
        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(3, weight=1)

    def _row_text(self, parent, row, label, key):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=self.vars[key], width=80).grid(row=row, column=1, columnspan=3, sticky="ew", pady=4)

    def _row_file(self, parent, row, label, key, pick_file=False, pick_dir=False):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=self.vars[key], width=72).grid(row=row, column=1, columnspan=2, sticky="ew", pady=4)

        def browse():
            if pick_file:
                path = filedialog.askopenfilename()
            elif pick_dir:
                path = filedialog.askdirectory()
            else:
                path = ""
            if path:
                self.vars[key].set(path)

        ttk.Button(parent, text="Browse", command=browse).grid(row=row, column=3, sticky="w", pady=4)

    def _row_combo(self, parent, row, label, key, options):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        combo = ttk.Combobox(parent, textvariable=self.vars[key], values=options, state="readonly")
        combo.grid(row=row, column=1, columnspan=3, sticky="ew", pady=4)

    def _append_log(self, line: str):
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")

    def clear_log(self):
        self.log_text.delete("1.0", "end")

    def _poll_logs(self):
        try:
            while True:
                line = self.log_queue.get_nowait()
                self._append_log(line)
        except queue.Empty:
            pass
        self.root.after(120, self._poll_logs)

    def _validate_inputs(self):
        errs = []
        run1 = self.vars["run_fase1"].get()
        run2 = self.vars["run_fase2"].get()
        run3 = self.vars["run_fase3"].get()
        run5 = self.vars["run_fase5"].get()

        if not any([run1, run2, run3, run5]):
            errs.append("Seleccioná al menos una fase.")

        if run1:
            mv = self.vars["master_video"].get().strip()
            if not mv or not Path(mv).exists():
                errs.append("Fase 1: Master Video no existe.")

            refs_inline = self.refs_text.get("1.0", "end").strip()
            refs = self.vars["refs"].get().strip()
            if not refs_inline and (not refs or not Path(refs).exists()):
                errs.append("Fase 1: cargá texto en Refs o elegí un Refs file.")

            if not self.vars["master_name"].get().strip():
                errs.append("Fase 1: Master Name es obligatorio.")

            try:
                int(self.vars["before_sec"].get().strip())
                int(self.vars["after_sec"].get().strip())
            except ValueError:
                errs.append("Fase 1: Before/After deben ser enteros.")

        if run2 or run3:
            analysis = self.vars["analysis_dir"].get().strip()
            if not analysis:
                errs.append("Fase 2/3: Analysis Dir es obligatorio.")
        if run3:
            if self.vars["program"].get().strip() not in {"giro_perfecto", "hoy_hay_que_ganar"}:
                errs.append("Fase 3: programa inválido.")

        if run5:
            s = self.vars["fase5_script"].get().strip()
            d = self.vars["fase5_mp3_dir"].get().strip()
            if not s or not Path(s).exists():
                errs.append("Fase 5: script subtitular_7.py no existe.")
            if not d or not Path(d).exists():
                errs.append("Fase 5: MP3 Dir no existe.")

        if not RUNNER_PS1.exists():
            errs.append(f"No existe runner: {RUNNER_PS1}")

        return errs

    def _resolve_refs_path(self):
        refs_inline = self.refs_text.get("1.0", "end").strip()
        if refs_inline:
            REFS_UI_PATH.parent.mkdir(parents=True, exist_ok=True)
            REFS_UI_PATH.write_text(refs_inline + "\n", encoding="utf-8")
            return str(REFS_UI_PATH)
        return self.vars["refs"].get().strip()

    def _build_command(self):
        phase3_mode = self.vars["fase3_mode"].get().strip()
        auto_seq = phase3_mode == "auto_por_secuencia"
        only_generate = phase3_mode == "solo_generar"

        effective_no_queue = self.vars["no_queue"].get()
        effective_start_executor = self.vars["start_executor"].get()
        effective_sequence_mode = "active"

        if self.vars["run_fase3"].get():
            if auto_seq:
                effective_no_queue = False
                effective_start_executor = True
                effective_sequence_mode = "manifest"
            elif only_generate:
                effective_no_queue = True
                effective_start_executor = False
                effective_sequence_mode = "active"

        cmd = [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(RUNNER_PS1),
            "-MasterVideo",
            self.vars["master_video"].get().strip(),
            "-MasterName",
            self.vars["master_name"].get().strip(),
            "-Refs",
            self._resolve_refs_path(),
            "-AnalysisDir",
            self.vars["analysis_dir"].get().strip(),
            "-Program",
            self.vars["program"].get().strip(),
            "-SequenceMode",
            effective_sequence_mode,
            "-OnlyClip",
            self.vars["only_clip"].get().strip(),
            "-Prefix",
            self.vars["prefix"].get().strip(),
            "-BeforeSec",
            self.vars["before_sec"].get().strip(),
            "-AfterSec",
            self.vars["after_sec"].get().strip(),
            "-Fase5Script",
            self.vars["fase5_script"].get().strip(),
            "-Fase5Mp3Dir",
            self.vars["fase5_mp3_dir"].get().strip(),
        ]

        if self.vars["run_fase1"].get():
            cmd.append("-RunFase1")
        if self.vars["run_fase2"].get():
            cmd.append("-RunFase2")
        if self.vars["run_fase3"].get():
            cmd.append("-RunFase3")
        if self.vars["run_fase5"].get():
            cmd.append("-RunFase5")
        if effective_no_queue:
            cmd.append("-NoQueue")
        if effective_start_executor:
            cmd.append("-StartExecutor")

        return cmd

    def _start_process_with_cmd(self, cmd):
        self._append_log("=" * 80)
        self._append_log("RUN CMD: " + " ".join([f'"{x}"' if " " in x else x for x in cmd]))
        self.run_btn.configure(state="disabled")
        self.retry_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")

        self.proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        def worker():
            assert self.proc is not None
            for line in self.proc.stdout:
                self.log_queue.put(line.rstrip("\n"))
            rc = self.proc.wait()
            self.log_queue.put(f"[EXIT CODE] {rc}")
            self.root.after(0, self._on_proc_end)

        threading.Thread(target=worker, daemon=True).start()

    def run_pipeline(self):
        errs = self._validate_inputs()
        if errs:
            messagebox.showerror("Datos incompletos", "\n".join(errs))
            return

        if self.proc and self.proc.poll() is None:
            messagebox.showwarning("En ejecución", "Ya hay un proceso corriendo.")
            return

        cmd = self._build_command()
        self._start_process_with_cmd(cmd)

    def retry_clip_fase3(self):
        clip = self.vars["only_clip"].get().strip()
        if not clip:
            messagebox.showerror("Falta clip", "Cargá 'Retry Clip Slug' para reintentar.")
            return
        if self.proc and self.proc.poll() is None:
            messagebox.showwarning("En ejecución", "Ya hay un proceso corriendo.")
            return

        analysis = self.vars["analysis_dir"].get().strip()
        if not analysis:
            messagebox.showerror("Falta Analysis Dir", "Completá Analysis Dir para reintentar Fase 3.")
            return

        phase3_mode = self.vars["fase3_mode"].get().strip()
        auto_seq = phase3_mode == "auto_por_secuencia"
        only_generate = phase3_mode == "solo_generar"
        effective_no_queue = self.vars["no_queue"].get()
        effective_start_executor = self.vars["start_executor"].get()
        effective_sequence_mode = "active"
        if auto_seq:
            effective_no_queue = False
            effective_start_executor = True
            effective_sequence_mode = "manifest"
        elif only_generate:
            effective_no_queue = True
            effective_start_executor = False
            effective_sequence_mode = "active"

        cmd = [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(RUNNER_PS1),
            "-RunFase3",
            "-AnalysisDir",
            analysis,
            "-Program",
            self.vars["program"].get().strip(),
            "-SequenceMode",
            effective_sequence_mode,
            "-OnlyClip",
            clip,
        ]
        if effective_no_queue:
            cmd.append("-NoQueue")
        if effective_start_executor:
            cmd.append("-StartExecutor")

        self._start_process_with_cmd(cmd)

    def _on_proc_end(self):
        self.run_btn.configure(state="normal")
        self.retry_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")

    def stop_pipeline(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self._append_log("[STOP] Se solicitó detener el proceso.")

    def save_defaults(self):
        data = {
            k: v.get() if not isinstance(v, tk.BooleanVar) else bool(v.get())
            for k, v in self.vars.items()
        }
        data["refs_inline"] = self.refs_text.get("1.0", "end").strip()
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        messagebox.showinfo("OK", f"Guardado en {CONFIG_PATH}")

    def _load_defaults(self):
        if not CONFIG_PATH.exists():
            return
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            for k, v in self.vars.items():
                if k not in data:
                    continue
                if isinstance(v, tk.BooleanVar):
                    v.set(bool(data[k]))
                else:
                    v.set(str(data[k]))
            self.refs_text.delete("1.0", "end")
            self.refs_text.insert("1.0", str(data.get("refs_inline", "")))
        except Exception as e:
            messagebox.showwarning("Warning", f"No se pudo leer defaults:\n{e}")


def main():
    root = tk.Tk()
    PipelineApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()


