from __future__ import annotations

import csv
import math
import shutil
import subprocess
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .halo_ce import GuestMemoryBridge, build_guest_bridge, find_xemu_pid, probe_halo_ce, read_camera_probe


APP_NAME = "Nexy Xemu Memory Monitor"
DEFAULT_QMP_HOST = "127.0.0.1"
DEFAULT_QMP_PORT = 4444


class MemoryMonitorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1240x900")
        self.root.minsize(1080, 820)

        self.xemu_path_var = tk.StringVar(value=self._find_xemu_exe())
        self.pid_var = tk.StringVar(value=str(find_xemu_pid() or ""))
        self.qmp_host_var = tk.StringVar(value=DEFAULT_QMP_HOST)
        self.qmp_port_var = tk.IntVar(value=DEFAULT_QMP_PORT)
        self.allow_scan_fallback_var = tk.BooleanVar(value=False)
        self.manual_qmp_command_var = tk.StringVar(value="")
        self.monitor_button_text_var = tk.StringVar(value="Start Monitor")
        self.interval_var = tk.IntVar(value=100)
        self.local_players_var = tk.IntVar(value=4)
        self.status_var = tk.StringVar(value="Not connected")
        self.last_update_var = tk.StringVar(value="Last update: never")
        self.map_var = tk.StringVar(value="-")
        self.game_state_var = tk.StringVar(value="-")
        self.ticks_var = tk.StringVar(value="-")
        self.player_count_var = tk.StringVar(value="0")

        self.bridge: GuestMemoryBridge | None = None
        self.poll_after_id: str | None = None
        self.monitoring = False
        self.last_rows: list[dict[str, object]] = []

        self.camera_vars: list[dict[str, tk.StringVar]] = []
        for index in range(4):
            self.camera_vars.append(
                {
                    "title": tk.StringVar(value=f"Local {index + 1}"),
                    "pos": tk.StringVar(value="X - | Y - | Z -"),
                    "aim": tk.StringVar(value="Aim - | Yaw - | Pitch -"),
                    "rate": tk.StringVar(value="Yaw rate - | Pitch rate -"),
                    "control": tk.StringVar(value="Control addr -"),
                }
            )

        self._build_style()
        self._build_ui()
        self._bind_command_updates()
        self.update_manual_qmp_command()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_style(self) -> None:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 18, "bold"))
        style.configure("Value.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("SmallMuted.TLabel", foreground="#555555")
        style.configure("Primary.TButton", font=("Segoe UI", 10, "bold"))
        style.configure("Camera.TLabelframe.Label", font=("Segoe UI", 10, "bold"))

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(4, weight=1)

        header = ttk.Frame(self.root, padding=(14, 12, 14, 6))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text=APP_NAME, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, textvariable=self.status_var).grid(row=1, column=0, columnspan=8, sticky="w", pady=(6, 0))
        ttk.Button(header, text="Detect Xemu", command=self.detect_xemu).grid(row=0, column=2, padx=(8, 0))
        ttk.Button(header, text="Connect", style="Primary.TButton", command=self.connect).grid(row=0, column=3, padx=(8, 0))
        ttk.Button(
            header,
            textvariable=self.monitor_button_text_var,
            style="Primary.TButton",
            command=self.toggle_monitor,
        ).grid(row=0, column=4, padx=(8, 0))
        ttk.Button(header, text="Export CSV", command=self.export_csv).grid(row=0, column=5, padx=(8, 0))

        launch = ttk.LabelFrame(self.root, text="Launch Xemu With QMP", padding=10)
        launch.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 10))
        launch.columnconfigure(1, weight=1)
        launch.columnconfigure(4, weight=1)
        ttk.Label(launch, text="Xemu EXE").grid(row=0, column=0, sticky="e", padx=(0, 4))
        ttk.Entry(launch, textvariable=self.xemu_path_var).grid(row=0, column=1, sticky="ew", padx=(0, 8))
        ttk.Button(launch, text="Browse", command=self.browse_xemu).grid(row=0, column=2, padx=(0, 8))
        ttk.Button(launch, text="Launch Xemu + QMP", style="Primary.TButton", command=self.launch_xemu_with_qmp).grid(
            row=0, column=3, padx=(0, 8)
        )
        ttk.Label(launch, text="Manual command").grid(row=1, column=0, sticky="e", padx=(0, 4), pady=(8, 0))
        ttk.Entry(launch, textvariable=self.manual_qmp_command_var, state="readonly").grid(
            row=1, column=1, columnspan=4, sticky="ew", pady=(8, 0)
        )

        config = ttk.LabelFrame(self.root, text="Connection", padding=10)
        config.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 10))
        for column in range(12):
            config.columnconfigure(column, weight=1 if column in (1, 3, 5, 7) else 0)

        ttk.Label(config, text="Xemu PID").grid(row=0, column=0, sticky="e", padx=(0, 4))
        ttk.Entry(config, textvariable=self.pid_var, width=12).grid(row=0, column=1, sticky="ew", padx=(0, 12))
        ttk.Label(config, text="QMP host").grid(row=0, column=2, sticky="e", padx=(0, 4))
        ttk.Entry(config, textvariable=self.qmp_host_var, width=14).grid(row=0, column=3, sticky="ew", padx=(0, 12))
        ttk.Label(config, text="QMP port").grid(row=0, column=4, sticky="e", padx=(0, 4))
        ttk.Spinbox(config, from_=1, to=65535, textvariable=self.qmp_port_var, width=8).grid(
            row=0, column=5, sticky="w", padx=(0, 12)
        )
        ttk.Label(config, text="Poll ms").grid(row=0, column=6, sticky="e", padx=(0, 4))
        ttk.Spinbox(config, from_=33, to=5000, increment=10, textvariable=self.interval_var, width=8).grid(
            row=0, column=7, sticky="w", padx=(0, 12)
        )
        ttk.Label(config, text="Local cameras").grid(row=0, column=8, sticky="e", padx=(0, 4))
        ttk.Spinbox(config, from_=1, to=4, textvariable=self.local_players_var, width=5).grid(
            row=0, column=9, sticky="w", padx=(0, 12)
        )
        ttk.Label(config, textvariable=self.last_update_var).grid(row=0, column=10, columnspan=2, sticky="w")
        ttk.Checkbutton(
            config,
            text="Experimental RAM scan fallback if QMP fails",
            variable=self.allow_scan_fallback_var,
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(8, 0))
        ttk.Label(
            config,
            text="Default mode requires QMP. The fallback scans Xemu process memory and may be slower or less reliable.",
            style="SmallMuted.TLabel",
        ).grid(row=1, column=6, columnspan=6, sticky="w", pady=(8, 0))

        summary = ttk.Frame(self.root, padding=(14, 0, 14, 10))
        summary.grid(row=3, column=0, sticky="ew")
        for column in range(4):
            summary.columnconfigure(column, weight=1)
        self._summary_cell(summary, "Map", self.map_var, 0)
        self._summary_cell(summary, "State", self.game_state_var, 1)
        self._summary_cell(summary, "Ticks", self.ticks_var, 2)
        self._summary_cell(summary, "Players", self.player_count_var, 3)

        main = ttk.Frame(self.root, padding=(14, 0, 14, 10))
        main.grid(row=4, column=0, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(1, weight=1)

        cameras = ttk.LabelFrame(main, text="Live Camera Readouts", padding=10)
        cameras.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        for column in range(4):
            cameras.columnconfigure(column, weight=1)
        for index, vars_by_name in enumerate(self.camera_vars):
            frame = ttk.LabelFrame(cameras, text=f"Local Player {index + 1}", padding=8)
            frame.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0))
            ttk.Label(frame, textvariable=vars_by_name["pos"], style="Value.TLabel").grid(row=0, column=0, sticky="w")
            ttk.Label(frame, textvariable=vars_by_name["aim"]).grid(row=1, column=0, sticky="w", pady=(6, 0))
            ttk.Label(frame, textvariable=vars_by_name["rate"]).grid(row=2, column=0, sticky="w", pady=(4, 0))
            ttk.Label(frame, textvariable=vars_by_name["control"], style="SmallMuted.TLabel").grid(
                row=3, column=0, sticky="w", pady=(4, 0)
            )

        players = ttk.LabelFrame(main, text="Players", padding=10)
        players.grid(row=1, column=0, columnspan=2, sticky="nsew")
        players.columnconfigure(0, weight=1)
        players.rowconfigure(0, weight=1)
        columns = ("index", "name", "x", "y", "z", "object", "static", "handle")
        self.players_tree = ttk.Treeview(players, columns=columns, show="headings", height=12)
        headings = {
            "index": "#",
            "name": "Name",
            "x": "X",
            "y": "Y",
            "z": "Z",
            "object": "Object Addr",
            "static": "Player Addr",
            "handle": "Handle",
        }
        widths = {"index": 42, "name": 180, "x": 110, "y": 110, "z": 110, "object": 130, "static": 130, "handle": 110}
        for column in columns:
            self.players_tree.heading(column, text=headings[column])
            self.players_tree.column(column, width=widths[column], stretch=column == "name", anchor="e")
        self.players_tree.column("name", anchor="w")
        self.players_tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(players, orient="vertical", command=self.players_tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.players_tree.configure(yscrollcommand=scroll.set)

        footer = ttk.Frame(self.root, padding=(14, 0, 14, 12))
        footer.grid(row=5, column=0, sticky="ew")
        ttk.Label(
            footer,
            text="Preferred flow: Launch Xemu + QMP -> load Halo CE -> Detect Xemu -> Connect -> Start Monitor. RAM scanning is experimental and opt-in.",
        ).grid(row=0, column=0, sticky="w")

    def _summary_cell(self, parent: ttk.Frame, label: str, variable: tk.StringVar, column: int) -> None:
        frame = ttk.LabelFrame(parent, text=label, padding=10)
        frame.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 8, 0))
        ttk.Label(frame, textvariable=variable, style="Value.TLabel").grid(row=0, column=0, sticky="w")

    def _bind_command_updates(self) -> None:
        for variable in (self.xemu_path_var, self.qmp_host_var, self.qmp_port_var):
            variable.trace_add("write", lambda *_args: self.update_manual_qmp_command())

    def _find_xemu_exe(self) -> str:
        detected = shutil.which("xemu.exe") or shutil.which("xemu")
        if detected:
            return detected
        candidates = [
            Path.home() / "AppData" / "Local" / "Programs" / "xemu" / "xemu.exe",
            Path("C:/Program Files/xemu/xemu.exe"),
            Path("C:/Program Files (x86)/xemu/xemu.exe"),
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
        return "xemu.exe"

    def _qmp_argument(self) -> str:
        host = self.qmp_host_var.get().strip() or DEFAULT_QMP_HOST
        port = int(self.qmp_port_var.get())
        return f"tcp:{host}:{port},server,nowait"

    def update_manual_qmp_command(self) -> None:
        path = self.xemu_path_var.get().strip() or "xemu.exe"
        quoted_path = f'"{path}"' if " " in path else path
        try:
            qmp_arg = self._qmp_argument()
        except Exception:
            qmp_arg = f"tcp:{DEFAULT_QMP_HOST}:{DEFAULT_QMP_PORT},server,nowait"
        self.manual_qmp_command_var.set(f"{quoted_path} -qmp {qmp_arg}")

    def browse_xemu(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose xemu.exe",
            filetypes=[("Xemu executable", "xemu.exe"), ("Executable", "*.exe"), ("All files", "*.*")],
        )
        if path:
            self.xemu_path_var.set(path)

    def launch_xemu_with_qmp(self) -> None:
        path = self.xemu_path_var.get().strip()
        if not path:
            self.browse_xemu()
            path = self.xemu_path_var.get().strip()
        if not path:
            return

        try:
            qmp_arg = self._qmp_argument()
            cwd = str(Path(path).resolve().parent) if Path(path).exists() else None
            subprocess.Popen([path, "-qmp", qmp_arg], cwd=cwd)
        except Exception as exc:
            self.status_var.set(f"Could not launch Xemu with QMP: {exc}")
            return

        self.status_var.set(f"Launched Xemu with QMP at {self.qmp_host_var.get()}:{self.qmp_port_var.get()}.")
        self.root.after(1500, self.detect_xemu)

    def detect_xemu(self) -> None:
        pid = find_xemu_pid()
        if pid is None:
            self.status_var.set("xemu.exe was not found. Start Xemu, then click Detect Xemu again.")
            return
        self.pid_var.set(str(pid))
        self.status_var.set(f"Detected xemu.exe PID {pid}.")

    def connect(self) -> None:
        self.disconnect()
        try:
            pid = int(self.pid_var.get().strip())
            qmp_host = self.qmp_host_var.get().strip() or DEFAULT_QMP_HOST
            qmp_port = int(self.qmp_port_var.get())
        except Exception as exc:
            self.status_var.set(f"Invalid connection settings: {exc}")
            return

        self.status_var.set("Connecting to Xemu memory...")
        self.root.update_idletasks()
        try:
            self.bridge = build_guest_bridge(
                pid=pid,
                qmp_host=qmp_host,
                qmp_port=qmp_port,
                allow_scan_fallback=bool(self.allow_scan_fallback_var.get()),
            )
            probe = probe_halo_ce(self.bridge)
        except Exception as exc:
            self.disconnect()
            self.status_var.set(f"Connect failed: {exc}")
            return

        self._update_probe(probe)
        self.status_var.set(
            f"Connected to PID {pid}. RAM host base 0x{self.bridge.ram_mapping.host_base:016X}, size 0x{self.bridge.ram_mapping.size:X}."
        )

    def disconnect(self) -> None:
        self.stop_monitor()
        if self.bridge is not None:
            self.bridge.close()
            self.bridge = None

    def start_monitor(self) -> None:
        if self.bridge is None:
            self.connect()
        if self.bridge is None:
            return
        self.monitoring = True
        self.monitor_button_text_var.set("Stop Monitor")
        self.status_var.set("Monitoring live Halo CE memory.")
        self._poll_once()

    def stop_monitor(self) -> None:
        self.monitoring = False
        self.monitor_button_text_var.set("Start Monitor")
        if self.poll_after_id is not None:
            self.root.after_cancel(self.poll_after_id)
            self.poll_after_id = None

    def toggle_monitor(self) -> None:
        if self.monitoring:
            self.stop_monitor()
            self.status_var.set("Monitor stopped.")
            return
        self.start_monitor()

    def _poll_once(self) -> None:
        if not self.monitoring or self.bridge is None:
            return
        try:
            probe = probe_halo_ce(self.bridge)
            self._update_probe(probe)
            self._update_cameras()
            self.last_update_var.set(f"Last update: {datetime.now().strftime('%H:%M:%S')}")
        except Exception as exc:
            self.status_var.set(f"Read failed: {exc}")
            self.stop_monitor()
            return
        interval = max(33, int(self.interval_var.get()))
        self.poll_after_id = self.root.after(interval, self._poll_once)

    def _update_probe(self, probe) -> None:
        self.map_var.set(probe.map_name or "Unknown")
        state = "In game" if probe.in_game_active else "Menu/loading"
        if probe.can_score:
            state += " | scoring active"
        self.game_state_var.set(state)
        self.ticks_var.set(str(probe.ticks))
        self.player_count_var.set(str(probe.player_count))
        self._update_players(probe.players)

    def _update_players(self, players) -> None:
        self.last_rows = []
        for item in self.players_tree.get_children():
            self.players_tree.delete(item)
        for player in players:
            row = {
                "index": player.index + 1,
                "name": player.name,
                "x": player.x,
                "y": player.y,
                "z": player.z,
                "object": player.dynamic_addr,
                "static": player.static_addr,
                "handle": player.object_handle,
            }
            self.last_rows.append(row)
            self.players_tree.insert(
                "",
                "end",
                values=(
                    row["index"],
                    row["name"],
                    self._fmt_float(player.x),
                    self._fmt_float(player.y),
                    self._fmt_float(player.z),
                    self._fmt_addr(player.dynamic_addr),
                    self._fmt_addr(player.static_addr),
                    f"0x{player.object_handle & 0xFFFFFFFF:08X}",
                ),
            )

    def _update_cameras(self) -> None:
        if self.bridge is None:
            return
        camera_count = max(1, min(4, int(self.local_players_var.get())))
        for index, vars_by_name in enumerate(self.camera_vars):
            if index >= camera_count:
                vars_by_name["pos"].set("Disabled")
                vars_by_name["aim"].set("")
                vars_by_name["rate"].set("")
                vars_by_name["control"].set("")
                continue
            try:
                camera = read_camera_probe(self.bridge, index)
            except Exception as exc:
                vars_by_name["pos"].set("Unavailable")
                vars_by_name["aim"].set(str(exc))
                vars_by_name["rate"].set("")
                vars_by_name["control"].set("")
                continue
            vars_by_name["pos"].set(
                f"X {self._fmt_float(camera.observer_x)} | Y {self._fmt_float(camera.observer_y)} | Z {self._fmt_float(camera.observer_z)}"
            )
            vars_by_name["aim"].set(
                f"Aim {camera.observer_aim_x:.3f}, {camera.observer_aim_y:.3f}, {camera.observer_aim_z:.3f} | "
                f"Yaw {math.degrees(camera.desired_yaw):.2f} | Pitch {math.degrees(camera.desired_pitch):.2f}"
            )
            vars_by_name["rate"].set(
                f"Yaw rate {camera.look_yaw_rate:.3f} | Pitch rate {camera.look_pitch_rate:.3f}"
            )
            vars_by_name["control"].set(f"Control addr 0x{camera.player_control_addr:08X}")

    def export_csv(self) -> None:
        if not self.last_rows:
            messagebox.showinfo("No player rows", "Start monitoring before exporting player positions.")
            return
        path = filedialog.asksaveasfilename(
            title="Export player positions",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile=f"xemu_memory_players_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        )
        if not path:
            return
        with Path(path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["index", "name", "x", "y", "z", "object", "static", "handle"])
            writer.writeheader()
            writer.writerows(self.last_rows)
        self.status_var.set(f"Exported {len(self.last_rows)} player rows to {Path(path).name}.")

    @staticmethod
    def _fmt_float(value: float) -> str:
        return f"{value:.3f}"

    @staticmethod
    def _fmt_addr(value: int) -> str:
        return "-" if not value else f"0x{value:08X}"

    def on_close(self) -> None:
        self.disconnect()
        self.root.destroy()


def main() -> int:
    root = tk.Tk()
    MemoryMonitorApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
