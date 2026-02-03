# animot.py
# Animot — MP4 → animated WebP (ffmpeg/libwebp)
# GUI + CLI in one file
# - Cancel button (terminates ffmpeg)
# - Optional HW-accelerated decode (off/auto/cuda). Encode is still CPU (libwebp).
# - Persistent settings saved to animot_settings.json next to this script

import os
import sys
import json
import time
import shutil
import threading
import subprocess
from pathlib import Path
from typing import Optional

import tkinter as tk
from tkinter import ttk, filedialog, messagebox


APP_NAME = "Animot"
APP_VERSION = "0.1.0"
APP_TITLE = f"{APP_NAME} v{APP_VERSION} — MP4 → WebP (ffmpeg)"
SETTINGS_FILE = "animot_settings.json"


def default_ffmpeg_path() -> str:
    """Prefer ffmpeg next to the script; otherwise PATH; otherwise literal 'ffmpeg'."""
    here = Path(__file__).resolve().parent
    for name in ("ffmpeg.exe", "ffmpeg"):
        p = here / name
        if p.exists() and p.is_file():
            return str(p)

    found = shutil.which("ffmpeg")
    return found or "ffmpeg"


def load_settings() -> dict:
    here = Path(__file__).resolve().parent
    path = here / SETTINGS_FILE
    defaults = {
        "ffmpeg_path": default_ffmpeg_path(),
        "quality": 80,
        "fps": 24,
        "max_size": 800,
        "loop": 0,                  # 0 = infinite
        "compression_level": 4,      # 0..6
        "preset": "picture",         # good default
        "hwaccel": "off",            # off | auto | cuda
        "last_input_dir": str(Path.home()),
        "last_output_dir": str(Path.home()),
    }
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
    except Exception:
        # ignore corrupt settings
        pass
    return defaults


def save_settings(data: dict) -> None:
    here = Path(__file__).resolve().parent
    path = here / SETTINGS_FILE
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        # not fatal
        pass


def human_mib(num_bytes: int) -> str:
    return f"{(num_bytes / 1024 / 1024):.2f} MiB"


def build_ffmpeg_cmd(
    ffmpeg_path: str,
    input_file: Path,
    output_file: Path,
    quality: int,
    fps: int,
    max_size: int,
    loop: int,
    compression_level: int,
    preset: str,
    hwaccel: str,
) -> list:
    """
    Build ffmpeg command for MP4 -> animated WebP.

    NVIDIA note:
    - Output encoding is libwebp (CPU). No NVENC for WebP here.
    - hwaccel can help *decode* on supported builds.
    """
    cmd = [ffmpeg_path, "-hide_banner", "-y"]

    hwaccel = (hwaccel or "off").strip().lower()
    if hwaccel == "auto":
        cmd += ["-hwaccel", "auto"]
    elif hwaccel == "cuda":
        cmd += ["-hwaccel", "cuda"]

    # Keep aspect ratio within max_size x max_size, reduce frames to fps
    vf = (
        f"fps={fps},"
        f"scale={max_size}:{max_size}:flags=lanczos:force_original_aspect_ratio=decrease"
    )

    cmd += [
        "-i", str(input_file),
        "-an",                   # WebP animations have no audio
        "-vsync", "0",
        "-vcodec", "libwebp",
        "-preset", str(preset),
        "-loop", str(loop),      # 0 = infinite
        "-compression_level", str(compression_level),  # 0..6
        "-q:v", str(quality),    # 0..100
        "-vf", vf,
        str(output_file),
    ]
    return cmd


def convert_mp4_to_webp(
    input_path: str,
    output_path: Optional[str] = None,
    quality: int = 80,
    fps: int = 24,
    max_size: int = 800,
    loop: int = 0,
    compression_level: int = 4,
    preset: str = "picture",
    hwaccel: str = "off",
    ffmpeg_path: str = "ffmpeg",
    cancel_event: Optional[threading.Event] = None,
    proc_holder: Optional[dict] = None,   # expose Popen for GUI cancel
    log_fn=None,
) -> bool:
    def log(s: str) -> None:
        if log_fn:
            log_fn(s)
        else:
            print(s)

    input_file = Path(input_path)
    if not input_file.is_file():
        log(f"[FAIL] File not found: {input_file}")
        return False

    if output_path is None:
        output_file = input_file.with_suffix(".webp")
    else:
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)

    # clamp / sanitize
    try:
        quality = max(0, min(100, int(quality)))
        fps = max(1, int(fps))
        max_size = max(16, int(max_size))
        loop = max(0, int(loop))
        compression_level = max(0, min(6, int(compression_level)))
    except Exception:
        log("[FAIL] Invalid numeric settings.")
        return False

    # ffmpeg check: explicit path exists OR resolvable by PATH
    if not (Path(ffmpeg_path).exists() or shutil.which(ffmpeg_path)):
        log("[FAIL] ffmpeg not found. Put ffmpeg in PATH, next to this script, or browse to it.")
        return False

    log(f"[OK] {APP_NAME} v{APP_VERSION}")
    log(f"[OK] Input : {input_file}")
    log(f"[OK] Output: {output_file}")

    cmd = build_ffmpeg_cmd(
        ffmpeg_path=ffmpeg_path,
        input_file=input_file,
        output_file=output_file,
        quality=quality,
        fps=fps,
        max_size=max_size,
        loop=loop,
        compression_level=compression_level,
        preset=preset,
        hwaccel=hwaccel,
    )
    log("[CMD] " + " ".join(f'"{c}"' if " " in c else c for c in cmd))

    creationflags = 0
    if sys.platform.startswith("win"):
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        if proc_holder is not None:
            proc_holder["proc"] = proc

        stderr_lines = []
        lock = threading.Lock()

        def drain_stderr():
            try:
                for line in proc.stderr:
                    with lock:
                        stderr_lines.append(line.rstrip("\n"))
                        if len(stderr_lines) > 500:
                            stderr_lines[:] = stderr_lines[-500:]
            except Exception:
                pass

        t = threading.Thread(target=drain_stderr, daemon=True)
        t.start()

        # poll loop so cancel is responsive
        while proc.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                log("[WARN] Cancel requested. Stopping ffmpeg...")
                try:
                    proc.terminate()
                except Exception:
                    pass

                # give it a moment, then kill
                for _ in range(20):
                    if proc.poll() is not None:
                        break
                    time.sleep(0.05)
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass

                t.join(timeout=1.0)
                log("[FAIL] Canceled by user.")
                return False

            time.sleep(0.1)

        rc = proc.returncode
        t.join(timeout=1.0)

        if rc == 0:
            if output_file.exists():
                log(f"[OK] Done. Size: {human_mib(output_file.stat().st_size)}")
            else:
                log("[WARN] ffmpeg finished but output file not found (weird).")
            with lock:
                if stderr_lines:
                    log("[ffmpeg] " + stderr_lines[-1])
            return True

        # error case: show tail
        with lock:
            tail = "\n".join(stderr_lines[-40:]) if stderr_lines else "(no stderr captured)"
        log("[FAIL] ffmpeg error (tail):\n" + tail)
        return False

    except Exception as e:
        log(f"[FAIL] Unexpected error: {e}")
        return False

    finally:
        if proc_holder is not None:
            proc_holder["proc"] = None


class AnimotApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.minsize(900, 580)

        self.settings = load_settings()

        # Vars
        self.var_input = tk.StringVar()
        self.var_output = tk.StringVar()
        self.var_ffmpeg = tk.StringVar(value=self.settings.get("ffmpeg_path", default_ffmpeg_path()))

        self.var_quality = tk.IntVar(value=int(self.settings.get("quality", 80)))
        self.var_fps = tk.IntVar(value=int(self.settings.get("fps", 24)))
        self.var_max = tk.IntVar(value=int(self.settings.get("max_size", 800)))
        self.var_loop = tk.IntVar(value=int(self.settings.get("loop", 0)))
        self.var_comp = tk.IntVar(value=int(self.settings.get("compression_level", 4)))
        self.var_preset = tk.StringVar(value=str(self.settings.get("preset", "picture")))
        self.var_hwaccel = tk.StringVar(value=str(self.settings.get("hwaccel", "off")))

        self._worker: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()
        self._proc_holder = {"proc": None}

        self._build_ui()
        self.log(f"[OK] {APP_NAME} v{APP_VERSION} ready.")

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        pad = 10

        top = ttk.Frame(self, padding=pad)
        top.pack(fill="x")

        # Input
        r1 = ttk.Frame(top)
        r1.pack(fill="x", pady=(0, 6))
        ttk.Label(r1, text="Input MP4:").pack(side="left")
        ttk.Entry(r1, textvariable=self.var_input).pack(side="left", fill="x", expand=True, padx=(8, 8))
        ttk.Button(r1, text="Browse…", command=self.pick_input).pack(side="left")

        # Output
        r2 = ttk.Frame(top)
        r2.pack(fill="x", pady=(0, 6))
        ttk.Label(r2, text="Output WebP:").pack(side="left")
        ttk.Entry(r2, textvariable=self.var_output).pack(side="left", fill="x", expand=True, padx=(8, 8))
        ttk.Button(r2, text="Browse…", command=self.pick_output).pack(side="left")
        ttk.Button(r2, text="Auto-name", command=self.autoname_output).pack(side="left", padx=(8, 0))

        # ffmpeg
        r3 = ttk.Frame(top)
        r3.pack(fill="x")
        ttk.Label(r3, text="ffmpeg:").pack(side="left")
        ttk.Entry(r3, textvariable=self.var_ffmpeg).pack(side="left", fill="x", expand=True, padx=(8, 8))
        ttk.Button(r3, text="Browse…", command=self.pick_ffmpeg).pack(side="left")

        # Settings
        mid = ttk.LabelFrame(self, text="Settings", padding=pad)
        mid.pack(fill="x", padx=pad, pady=(0, pad))

        grid = ttk.Frame(mid)
        grid.pack(fill="x")

        def spin_row(row, label, var, frm, to, step=1, width=8, hint=""):
            ttk.Label(grid, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=4)
            ttk.Spinbox(grid, textvariable=var, from_=frm, to=to, increment=step, width=width).grid(
                row=row, column=1, sticky="w", pady=4
            )
            if hint:
                ttk.Label(grid, text=hint, foreground="#666").grid(
                    row=row, column=2, sticky="w", padx=(10, 0), pady=4
                )

        spin_row(0, "Quality", self.var_quality, 0, 100, 1, hint="0..100 (higher = nicer, bigger)")
        spin_row(1, "FPS", self.var_fps, 1, 60, 1, hint="lower FPS = smaller file")
        spin_row(2, "Max size", self.var_max, 64, 4096, 16, hint="max width/height (px)")
        spin_row(3, "Loop", self.var_loop, 0, 999999, 1, hint="0 = infinite loop")
        spin_row(4, "Compression", self.var_comp, 0, 6, 1, hint="0..6 (higher = smaller, slower)")

        ttk.Label(grid, text="Preset").grid(row=5, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Combobox(
            grid, textvariable=self.var_preset,
            values=["default", "picture", "photo", "drawing", "icon", "text"],
            width=12, state="readonly"
        ).grid(row=5, column=1, sticky="w", pady=4)
        ttk.Label(grid, text="(picture is a good default)").grid(row=5, column=2, sticky="w", padx=(10, 0), pady=4)

        ttk.Label(grid, text="HW decode").grid(row=6, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Combobox(
            grid, textvariable=self.var_hwaccel,
            values=["off", "auto", "cuda"],
            width=12, state="readonly"
        ).grid(row=6, column=1, sticky="w", pady=4)
        ttk.Label(
            grid,
            text="(encode stays CPU; this only helps decode. cuda needs CUDA-enabled ffmpeg)",
            foreground="#666"
        ).grid(row=6, column=2, sticky="w", padx=(10, 0), pady=4)

        # Actions
        actions = ttk.Frame(self, padding=(pad, 0, pad, 0))
        actions.pack(fill="x")

        self.btn_convert = ttk.Button(actions, text="Convert", command=self.on_convert)
        self.btn_convert.pack(side="left")

        self.btn_cancel = ttk.Button(actions, text="Cancel", command=self.on_cancel, state="disabled")
        self.btn_cancel.pack(side="left", padx=(8, 0))

        ttk.Button(actions, text="Open output folder", command=self.open_output_folder).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Clear log", command=self.clear_log).pack(side="left", padx=(8, 0))

        self.progress = ttk.Progressbar(actions, mode="indeterminate")
        self.progress.pack(side="right", fill="x", expand=True, padx=(8, 0))

        # Log
        bot = ttk.LabelFrame(self, text="Log", padding=pad)
        bot.pack(fill="both", expand=True, padx=pad, pady=pad)

        self.txt = tk.Text(bot, wrap="word", height=12)
        self.txt.pack(side="left", fill="both", expand=True)

        scroll = ttk.Scrollbar(bot, orient="vertical", command=self.txt.yview)
        scroll.pack(side="right", fill="y")
        self.txt.configure(yscrollcommand=scroll.set)

    def log(self, s: str) -> None:
        self.txt.insert("end", s + "\n")
        self.txt.see("end")

    def clear_log(self) -> None:
        self.txt.delete("1.0", "end")

    def pick_input(self) -> None:
        init_dir = self.settings.get("last_input_dir") or str(Path.home())
        path = filedialog.askopenfilename(
            title="Select input MP4",
            initialdir=init_dir,
            filetypes=[("MP4 files", "*.mp4"), ("All files", "*.*")],
        )
        if not path:
            return
        self.var_input.set(path)
        self.settings["last_input_dir"] = str(Path(path).parent)
        self.autoname_output()

    def pick_output(self) -> None:
        init_dir = self.settings.get("last_output_dir") or str(Path.home())
        path = filedialog.asksaveasfilename(
            title="Select output WebP",
            initialdir=init_dir,
            defaultextension=".webp",
            filetypes=[("WebP files", "*.webp"), ("All files", "*.*")],
        )
        if not path:
            return
        self.var_output.set(path)
        self.settings["last_output_dir"] = str(Path(path).parent)

    def autoname_output(self) -> None:
        inp = self.var_input.get().strip()
        if not inp:
            return
        p = Path(inp)
        if p.exists():
            self.var_output.set(str(p.with_suffix(".webp")))

    def pick_ffmpeg(self) -> None:
        init_dir = str(Path(self.var_ffmpeg.get()).parent) if self.var_ffmpeg.get() else str(Path.home())
        path = filedialog.askopenfilename(
            title="Select ffmpeg executable",
            initialdir=init_dir,
            filetypes=[("ffmpeg", "ffmpeg.exe"), ("All files", "*.*")],
        )
        if not path:
            return
        self.var_ffmpeg.set(path)

    def open_output_folder(self) -> None:
        out = self.var_output.get().strip()
        if not out:
            messagebox.showinfo(APP_TITLE, "No output path set.")
            return
        folder = Path(out).parent
        if not folder.exists():
            messagebox.showinfo(APP_TITLE, "Output folder does not exist yet.")
            return

        try:
            if sys.platform.startswith("win"):
                os.startfile(str(folder))
            elif sys.platform == "darwin":
                subprocess.run(["open", str(folder)])
            else:
                subprocess.run(["xdg-open", str(folder)])
        except Exception:
            messagebox.showwarning(APP_TITLE, f"Couldn't open folder:\n{folder}")

    def _validate(self) -> Optional[str]:
        inp = self.var_input.get().strip()
        out = self.var_output.get().strip()
        ffm = self.var_ffmpeg.get().strip()

        if not inp:
            return "Pick an input MP4."
        if not Path(inp).is_file():
            return "Input file not found."
        if not out:
            return "Set an output .webp path (or hit Auto-name)."

        try:
            q = int(self.var_quality.get())
            fps = int(self.var_fps.get())
            mx = int(self.var_max.get())
            comp = int(self.var_comp.get())
            loop = int(self.var_loop.get())
        except Exception:
            return "One of the numeric settings is invalid."

        if not (0 <= q <= 100):
            return "Quality must be 0..100."
        if fps < 1:
            return "FPS must be >= 1."
        if mx < 16:
            return "Max size must be >= 16."
        if not (0 <= comp <= 6):
            return "Compression must be 0..6."
        if loop < 0:
            return "Loop must be >= 0."

        if not (Path(ffm).exists() or shutil.which(ffm)):
            return "ffmpeg not found. Browse to ffmpeg.exe or put ffmpeg in PATH."

        return None

    def on_convert(self) -> None:
        if self._worker and self._worker.is_alive():
            messagebox.showinfo(APP_TITLE, "Already converting. Patience, human.")
            return

        err = self._validate()
        if err:
            messagebox.showerror(APP_TITLE, err)
            return

        # persist settings
        self.settings["ffmpeg_path"] = self.var_ffmpeg.get().strip()
        self.settings["quality"] = int(self.var_quality.get())
        self.settings["fps"] = int(self.var_fps.get())
        self.settings["max_size"] = int(self.var_max.get())
        self.settings["loop"] = int(self.var_loop.get())
        self.settings["compression_level"] = int(self.var_comp.get())
        self.settings["preset"] = self.var_preset.get().strip()
        self.settings["hwaccel"] = self.var_hwaccel.get().strip().lower()
        save_settings(self.settings)

        inp = self.var_input.get().strip()
        out = self.var_output.get().strip()

        self._cancel_event.clear()
        self._proc_holder["proc"] = None

        self.progress.start(12)
        self.btn_convert.config(state="disabled")
        self.btn_cancel.config(state="normal")

        self.log("[OK] Starting...")

        def worker():
            ok = convert_mp4_to_webp(
                input_path=inp,
                output_path=out,
                quality=int(self.var_quality.get()),
                fps=int(self.var_fps.get()),
                max_size=int(self.var_max.get()),
                loop=int(self.var_loop.get()),
                compression_level=int(self.var_comp.get()),
                preset=self.var_preset.get().strip(),
                hwaccel=self.var_hwaccel.get().strip().lower(),
                ffmpeg_path=self.var_ffmpeg.get().strip(),
                cancel_event=self._cancel_event,
                proc_holder=self._proc_holder,
                log_fn=lambda s: self._threadsafe_log(s),
            )
            self._threadsafe_done(ok)

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def on_cancel(self) -> None:
        if not (self._worker and self._worker.is_alive()):
            return
        self.log("[WARN] Cancel pressed.")
        self._cancel_event.set()

        # nudge process immediately (worker also handles it)
        proc = self._proc_holder.get("proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _threadsafe_log(self, s: str) -> None:
        self.after(0, lambda: self.log(s))

    def _threadsafe_done(self, ok: bool) -> None:
        def finish():
            self.progress.stop()
            self.btn_convert.config(state="normal")
            self.btn_cancel.config(state="disabled")
            if ok:
                self.log("[OK] Conversion complete.")
            else:
                if self._cancel_event.is_set():
                    self.log("[INFO] Stopped.")
                else:
                    self.log("[FAIL] Conversion failed.")
        self.after(0, finish)

    def on_close(self) -> None:
        if self._worker and self._worker.is_alive():
            self._cancel_event.set()
            proc = self._proc_holder.get("proc")
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        save_settings(self.settings)
        self.destroy()


def run_cli():
    import argparse

    parser = argparse.ArgumentParser(description=f"{APP_NAME} — MP4 to animated WebP using ffmpeg")
    parser.add_argument("input", help="Input MP4 file")
    parser.add_argument("output", nargs="?", help="Output WebP path (optional)")
    parser.add_argument("--quality", type=int, default=80, help="Quality 0–100 (default: 80)")
    parser.add_argument("--fps", type=int, default=24, help="Target frame rate (default: 24)")
    parser.add_argument("--max-size", type=int, default=800, help="Max width/height (default: 800px)")
    parser.add_argument("--loop", type=int, default=0, help="Loop count (0 = infinite)")
    parser.add_argument("--compression", type=int, default=4, help="Compression level 0–6 (default: 4)")
    parser.add_argument("--preset", default="picture", help="Preset: default/picture/photo/drawing/icon/text")
    parser.add_argument("--hwaccel", default="off", choices=["off", "auto", "cuda"], help="HW decode: off/auto/cuda")
    parser.add_argument("--ffmpeg", default=default_ffmpeg_path(), help="Path to ffmpeg executable")
    args = parser.parse_args()

    cancel = threading.Event()
    ok = convert_mp4_to_webp(
        input_path=args.input,
        output_path=args.output,
        quality=args.quality,
        fps=args.fps,
        max_size=args.max_size,
        loop=args.loop,
        compression_level=args.compression,
        preset=args.preset,
        hwaccel=args.hwaccel,
        ffmpeg_path=args.ffmpeg,
        cancel_event=cancel,
    )
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    # args => CLI; no args => GUI
    if len(sys.argv) > 1:
        run_cli()
    else:
        AnimotApp().mainloop()
