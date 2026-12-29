"""
MIT License

Copyright (c) 2026 Sniper_TVmc

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
import tkinter as tk
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from tkinter import filedialog

import customtkinter as ctk

if sys.platform == "win32":
    try:
        import winsound
    except Exception:
        winsound = None
else:
    winsound = None

try:
    import psutil
except Exception:
    psutil = None

SERVERS_FILE = "servers.json"
SETTINGS_FILE = "settings.json"
APP_TITLE = "MC Pocket Manager"

SERVER_TYPES = ["Paper", "Purpur", "Spigot", "Fabric", "Forge", "NeoForge", "Vanilla", "Other"]

GAMEMODE_CHOICES = [
    ("survival", "Survival (survival)"),
    ("creative", "Creative (creative)"),
    ("adventure", "Adventure (adventure · 1.3+)"),
    ("spectator", "Spectator (spectator · 1.8+)"),
]
GAMEMODE_LABEL_TO_VAL = {label: val for val, label in GAMEMODE_CHOICES}
GAMEMODE_VAL_TO_LABEL = {val: label for val, label in GAMEMODE_CHOICES}

GAMEMODE_VERSION_MIN = {
    "adventure": (1, 3, 0),
    "spectator": (1, 8, 0),
}
GAMEMODE_NUMERIC_MAP = {
    "survival": "0",
    "creative": "1",
    "adventure": "2",
    "spectator": "3",
}
GAMEMODE_REVERSE_NUMERIC = {v: k for k, v in GAMEMODE_NUMERIC_MAP.items()}

ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
TIMESTAMP_PREFIX_RE = re.compile(
    r"^\s*(?:\[\d{2,4}[-/:.]\d{2}[-/:.]\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)?\]|\[\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\]|\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)\s*"
)

DEFAULT_SETTINGS = {
    "servers_root": "servers",
    "jars_dir": os.path.expanduser("~/Downloads"),
    "java_root": r"C:\Program Files\Java",
    "enable_sounds": True,
    "sounds": {
        "ready": "",
        "stop": "",
        "error": "",
    },
    "defaults": {
        "eula_true": True,
        "motd_template": "{type} {version} · MC Pocket Manager",
        "gamemode": "creative",
        "level_type": "minecraft:flat",
        "spawn_protection": 0,
        "server_port": 25565,
        "allow_nether": False,
        "allow_end": False,
        "online_mode": False,
        "copy_jar_to_server": True,
        "min_ram": "2G",
        "max_ram": "4G",
    },
}

# Dark palette
BG_APP = "#0B0F19"
BG_PANEL = "#121826"
BG_CARD = "#171F30"
BG_INPUT = "#0E1420"
BORDER = "#243049"
ACCENT = "#3B82F6"
ACCENT_HOVER = "#2563EB"
GREEN = "#22C55E"
AMBER = "#F59E0B"
ORANGE = "#FB923C"
RED = "#EF4444"
RED_HOVER = "#DC2626"
TEXT = "#F1F5F9"
TEXT_SOFT = "#94A3B8"
TEXT_MUTED = "#64748B"


# ---------- Per-server runtime state ----------

@dataclass
class ServerRuntime:
    process: subprocess.Popen | None = None
    ps_proc: object | None = None
    log_queue: queue.Queue = field(default_factory=queue.Queue)
    state: str = "stopped"  # stopped | starting | online | stopping | error
    started_at: float | None = None
    pending_restart: bool = False
    cpu_pct: float = 0.0
    ram_pct: float = 0.0
    last_metrics_ts: float = 0.0
    logs: list = field(default_factory=list)
    log_filter: str = "ALL"
    search_query: str = ""
    auto_scroll: bool = True
    group_duplicates: bool = True
    cmd_history: list = field(default_factory=list)
    cmd_hist_pos: int = -1

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None


# ---------- System, file & sound helpers ----------

def strip_ansi(text: str) -> str:
    """Removes ANSI sequences from server logs."""
    return ANSI_ESCAPE_RE.sub("", text or "")


def normalize_log_message(text: str) -> str:
    """Normalizes a log line by removing the timestamp to detect duplicates."""
    stripped = text.strip()
    if not stripped:
        return ""
    return TIMESTAMP_PREFIX_RE.sub("", stripped).strip()


def script_dir() -> str:
    """Returns the directory where this script is located."""
    return os.path.dirname(os.path.abspath(__file__))


def resolve_from_script(path_str: str) -> str:
    """Resolves a path relative to the script directory, expanding ~ and environment variables."""
    expanded = os.path.expanduser((path_str or "").strip())
    if not expanded:
        return script_dir()
    if os.path.isabs(expanded):
        return os.path.abspath(expanded)
    return os.path.abspath(os.path.join(script_dir(), expanded))


def atomic_write_json(path: str, data: dict) -> None:
    """Atomic writing to prevent JSON files from becoming corrupted."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def play_ui_sound(kind: str, enabled: bool, custom_sounds: dict | None = None) -> None:
    """Plays a custom .wav sound or falls back to the default Windows system sound."""
    if not enabled or winsound is None:
        return

    custom_path = ""
    if isinstance(custom_sounds, dict):
        raw_path = str(custom_sounds.get(kind, "") or "").strip()
        if raw_path:
            resolved = resolve_from_script(raw_path)
            if os.path.isfile(resolved):
                custom_path = resolved

    def _worker() -> None:
        try:
            if custom_path and custom_path.lower().endswith(".wav"):
                winsound.PlaySound(custom_path, winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                return
            if kind == "ready":
                try:
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:
                    winsound.Beep(880, 120)
            elif kind == "error":
                try:
                    winsound.MessageBeep(winsound.MB_ICONHAND)
                except Exception:
                    winsound.Beep(320, 220)
            elif kind == "stop":
                try:
                    winsound.MessageBeep(winsound.MB_OK)
                except Exception:
                    winsound.Beep(520, 100)
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()


def center_window(win: ctk.CTkToplevel, master: ctk.CTk, width: int, height: int) -> None:
    """Centers a window relative to its master."""
    win.update_idletasks()
    x = master.winfo_x() + (master.winfo_width() // 2) - (width // 2)
    y = master.winfo_y() + (master.winfo_height() // 2) - (height // 2)
    win.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")


def metric_color(pct: float) -> str:
    """Color according to the percentage: green, yellow, orange, red."""
    if pct >= 85.0:
        return "#F87171"  # rouge
    if pct >= 65.0:
        return "#FB923C"  # orange
    if pct >= 40.0:
        return "#FACC15"  # jaune
    return "#4ADE80"      # vert


def get_folder_size_bytes(path: str) -> int:
    """Returns the total size of a folder in bytes, ignoring errors."""
    total = 0
    if not os.path.isdir(path):
        return 0
    try:
        for root, _, files in os.walk(path):
            for name in files:
                fp = os.path.join(root, name)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    except OSError:
        pass
    return total


def format_bytes_human(num_bytes: int) -> str:
    """Formats bytes into a human-readable string with appropriate units."""
    if num_bytes <= 0:
        return "0 MB"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num_bytes)
    idx = 0
    while val >= 1024.0 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    if idx >= 3:
        return f"{val:.2f} {units[idx]}"
    if idx == 2:
        return f"{val:.1f} {units[idx]}"
    return f"{int(round(val))} {units[idx]}"


def get_system_memory_mb() -> tuple[int, int]:
    """Returns (total_mb, used_mb)."""
    if sys.platform == "win32":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_mb = int(stat.ullTotalPhys // (1024 * 1024))
                avail_mb = int(stat.ullAvailPhys // (1024 * 1024))
                return total_mb, max(0, total_mb - avail_mb)
        except Exception:
            pass

    if os.path.isfile("/proc/meminfo"):
        try:
            info = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        info[parts[0].rstrip(":")] = int(parts[1])
            total_kb = info.get("MemTotal", 16 * 1024 * 1024)
            avail_kb = info.get("MemAvailable", info.get("MemFree", 8 * 1024 * 1024))
            return total_kb // 1024, max(0, (total_kb - avail_kb) // 1024)
        except Exception:
            pass

    return 16384, 8192


def snap_512(mb: int | float) -> int:
    """Snaps a memory value to the nearest multiple of 512 MB, with a minimum of 512 MB."""
    return max(512, int(round(mb / 512.0) * 512))


def parse_ram_to_mb(value: str | int | float) -> int:
    """Parses a RAM value from a string like '2G', '512M', or a number, and returns the value in MB."""
    if isinstance(value, (int, float)):
        return snap_512(value)
    raw = str(value or "").strip().upper().replace(",", ".")
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([GMK]?B?)$", raw)
    if not m:
        return 2048
    num = float(m.group(1))
    unit = m.group(2)
    if unit.startswith("G"):
        mb = num * 1024.0
    elif unit.startswith("K"):
        mb = num / 1024.0
    else:
        mb = num
    return snap_512(mb)


def format_mb_to_jvm(mb: int) -> str:
    """Formats a memory value in MB to a string suitable for JVM arguments, like '2G' or '512M'."""
    mb = snap_512(mb)
    if mb % 1024 == 0:
        return f"{mb // 1024}G"
    return f"{mb}M"


def format_mb_human(mb: int) -> str:
    """Formats a memory value in MB to a human-readable string, like '2 GB' or '512 MB'."""
    if mb >= 1024:
        gb = mb / 1024.0
        if abs(gb - round(gb)) < 0.01:
            return f"{int(round(gb))} GB"
        return f"{gb:.1f} GB"
    return f"{int(mb)} MB"


def format_uptime(seconds: float) -> str:
    """Formats a duration in seconds to a string like 'HH:MM:SS' or 'MM:SS'."""
    total = max(0, int(seconds))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def get_server_port(srv: dict) -> int:
    """Returns the configured port of a server (default is 25565)."""
    cfg = srv.get("config") or {}
    val = srv.get("port", cfg.get("server_port", 25565))
    try:
        p = int(val)
        return p if 1 <= p <= 65535 else 25565
    except (TypeError, ValueError):
        return 25565


# ---------- Minecraft & Java detection ----------

def parse_version_tuple(version_str: str) -> tuple[int, ...] | None:
    """Parses a version string like '1.19.4' into a tuple of integers (1, 19, 4)."""
    m = re.search(r"(\d+(?:\.\d+)+)", version_str or "")
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def normalize_gamemode_name(value: str) -> str:
    """Normalizes a gamemode name or numeric value to a standard string ('survival', 'creative', etc.)."""
    raw = (value or "").strip().lower()
    raw = re.sub(r"\s*\([^)]*\)", "", raw).strip()
    if raw in GAMEMODE_REVERSE_NUMERIC:
        return GAMEMODE_REVERSE_NUMERIC[raw]
    if raw in {"survival", "creative", "adventure", "spectator"}:
        return raw
    return "creative"


def format_gamemode_for_version(value: str, version_str: str) -> tuple[str, str | None]:
    """Formats a gamemode value for a specific Minecraft version, returning the appropriate string and any warning."""
    mode = normalize_gamemode_name(value)
    ver_tuple = parse_version_tuple(version_str)
    warning = None
    if ver_tuple and ver_tuple[0] == 1:
        min_req = GAMEMODE_VERSION_MIN.get(mode)
        if min_req and ver_tuple < min_req:
            req_str = ".".join(str(x) for x in min_req[:2])
            warning = f"Gamemode '{mode}' was added in {req_str} (detected version: {version_str})."
        if ver_tuple < (1, 14, 0):
            return GAMEMODE_NUMERIC_MAP.get(mode, "1"), warning
    return mode, warning


def is_paper_1_21_9_or_later(srv_type: str, version_str: str) -> bool:
    """Checks if the server type is Paper or Purpur and the version is 1.21.9 or later."""
    if (srv_type or "").strip().lower() not in {"paper", "purpur"}:
        return False
    ver_tuple = parse_version_tuple(version_str)
    if not ver_tuple:
        return False
    if ver_tuple[0] > 1:
        return True
    return ver_tuple[0] == 1 and ver_tuple >= (1, 21, 9)


def test_java_binary(java_exe: str) -> tuple[bool, str]:
    """Tests if a Java binary is valid by running 'java -version' and capturing the output."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            [java_exe, "-version"],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=flags,
        )
        out = (proc.stderr or proc.stdout or "").strip()
        if proc.returncode == 0 and out:
            return True, out
        return False, out or "No output from Java."
    except Exception as exc:
        return False, str(exc)


def detect_java_installations(java_root: str) -> list[dict[str, str]]:
    """Detects Java installations under the specified root directory and returns a list of dictionaries with 'label' and 'path'."""
    base = resolve_from_script(java_root)
    if not os.path.isdir(base):
        return []
    candidates: list[str] = []
    exe_name = "java.exe" if sys.platform == "win32" else "java"

    direct = os.path.join(base, "bin", exe_name)
    if os.path.isfile(direct):
        candidates.append(direct)

    try:
        for entry in sorted(os.listdir(base)):
            sub = os.path.join(base, entry)
            if not os.path.isdir(sub):
                continue
            p1 = os.path.join(sub, "bin", exe_name)
            if os.path.isfile(p1):
                candidates.append(p1)
            for sub_entry in sorted(os.listdir(sub)):
                p2 = os.path.join(sub, sub_entry, "bin", exe_name)
                if os.path.isfile(p2):
                    candidates.append(p2)
    except OSError:
        pass

    results: list[dict[str, str]] = []
    seen = set()
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    for java_exe in candidates:
        norm = os.path.abspath(java_exe)
        if norm in seen:
            continue
        seen.add(norm)
        version_label = "Java"
        try:
            proc = subprocess.run(
                [norm, "-version"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=flags,
            )
            out = (proc.stderr or proc.stdout or "").splitlines()
            if out:
                m = re.search(r'"([^"]+)"', out[0])
                version_label = m.group(1) if m else out[0].strip()
        except Exception:
            pass
        parent_name = os.path.basename(os.path.dirname(os.path.dirname(norm)))
        results.append({"label": f"Java {version_label} · {parent_name}", "path": norm})
    return results


def detect_jar_metadata(jar_path: str) -> dict[str, str]:
    """Detects the server type and version from a Minecraft server JAR file."""
    server_type = ""
    version = ""
    filename = os.path.basename(jar_path)
    low_name = filename.lower()
    for t in ["purpur", "paper", "spigot", "fabric", "neoforge", "forge", "vanilla"]:
        if t in low_name:
            server_type = t.capitalize()
            break
    ver_match = re.search(r"(\d+\.\d+(?:\.\d+)?)", filename)
    if ver_match:
        version = ver_match.group(1)
    try:
        with zipfile.ZipFile(jar_path, "r") as zf:
            names = set(zf.namelist())
            if "patch.properties" in names:
                content = zf.read("patch.properties").decode("utf-8", errors="ignore")
                if not server_type and "paper" in content.lower():
                    server_type = "Paper"
                m = re.search(r"version\s*=\s*(.+)", content)
                if m:
                    version = m.group(1).strip()
            if "version.json" in names:
                try:
                    data = json.loads(zf.read("version.json").decode("utf-8", errors="ignore"))
                    if isinstance(data, dict):
                        ver = data.get("id") or data.get("name")
                        if ver:
                            version = str(ver)
                        if not server_type:
                            server_type = "Vanilla"
                except Exception:
                    pass
            if "META-INF/MANIFEST.MF" in names:
                manifest = zf.read("META-INF/MANIFEST.MF").decode("utf-8", errors="ignore")
                if not server_type:
                    low_m = manifest.lower()
                    for t in ["purpur", "paper", "spigot", "fabric", "neoforge", "forge"]:
                        if t in low_m:
                            server_type = t.capitalize()
                            break
                if not version:
                    m = re.search(r"Implementation-Version:\s*(.+)", manifest)
                    if m:
                        version = m.group(1).strip()
    except Exception:
        pass
    return {"type": server_type, "version": version}


# ---------- Server config readers / writers ----------

def read_properties_file(path: str) -> tuple[list[str], dict[str, str]]:
    """Reads a properties file and returns the lines and a dictionary of key-value pairs."""
    if not os.path.isfile(path):
        return [], {}
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    data: dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip()
    return lines, data


def write_properties_updates(
    path: str,
    updates: dict[str, str],
    header_comment: str = "# Generated by MC Pocket Manager",
) -> None:
    """Updates a properties file with the given key-value pairs."""
    lines, _ = read_properties_file(path)
    if not lines:
        lines = [header_comment]
    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and "=" in line:
            k = line.split("=", 1)[0].strip()
            if k in remaining:
                new_lines.append(f"{k}={remaining.pop(k)}")
                continue
        new_lines.append(line)
    for k, v in remaining.items():
        new_lines.append(f"{k}={v}")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")


def write_yaml_section_key(path: str, section: str, key: str, value: str) -> None:
    """Writes or updates a key-value pair under a specific section in a YAML file."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if not os.path.isfile(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"{section}:\n  {key}: {value}\n")
        return
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    in_section = False
    section_indent = 0
    section_line_idx = -1
    child_indent = "  "
    key_updated = False
    insert_idx = len(lines)
    sec_pattern = re.compile(rf"^(\s*){re.escape(section)}\s*:\s*(?:#.*)?$")
    key_pattern = re.compile(rf"^(\s+){re.escape(key)}\s*:")
    for i, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if not in_section:
            if sec_pattern.match(line):
                in_section = True
                section_indent = indent
                section_line_idx = i
                child_indent = " " * (section_indent + 2)
        else:
            if indent <= section_indent:
                insert_idx = i
                in_section = False
                break
            child_indent = " " * indent
            if key_pattern.match(line):
                lines[i] = f"{child_indent}{key}: {value}"
                key_updated = True
                break
    if not key_updated:
        if section_line_idx == -1:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(f"{section}:")
            lines.append(f"  {key}: {value}")
        else:
            lines.insert(
                insert_idx if insert_idx != len(lines) else section_line_idx + 1,
                f"{child_indent}{key}: {value}",
            )
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def apply_default_config(server_dir: str, srv: dict, defaults: dict) -> list[str]:
    """Applies default configuration values to a server directory based on the provided defaults."""
    notes: list[str] = []
    os.makedirs(os.path.join(server_dir, "plugins"), exist_ok=True)
    srv_type = srv.get("type", "Paper")
    srv_ver = srv.get("version", "")
    motd_tpl = defaults.get("motd_template", "{type} {version} · MC Pocket Manager")
    motd = motd_tpl.format(type=srv_type, version=srv_ver).strip()

    ver_tuple = parse_version_tuple(srv_ver)
    level_type = str(defaults.get("level_type", "minecraft:flat")).strip()
    if ver_tuple and ver_tuple[0] == 1 and ver_tuple < (1, 19, 0) and level_type.startswith("minecraft:"):
        level_type = level_type.replace("minecraft:", "", 1)

    gamemode_val, gamemode_warn = format_gamemode_for_version(
        str(defaults.get("gamemode", "creative")), srv_ver
    )
    if gamemode_warn:
        notes.append(gamemode_warn)

    if defaults.get("eula_true", True):
        write_properties_updates(os.path.join(server_dir, "eula.txt"), {"eula": "true"})

    nether_val = "true" if defaults.get("allow_nether", False) else "false"
    end_val = "true" if defaults.get("allow_end", False) else "false"
    paper_modern_nether = is_paper_1_21_9_or_later(srv_type, srv_ver)
    port_val = str(defaults.get("server_port", srv.get("port", 25565)))

    prop_updates = {
        "motd": motd,
        "gamemode": gamemode_val,
        "level-type": level_type,
        "spawn-protection": str(defaults.get("spawn_protection", 0)),
        "server-port": port_val,
        "online-mode": "true" if defaults.get("online_mode", False) else "false",
    }
    if not paper_modern_nether:
        prop_updates["allow-nether"] = nether_val
    write_properties_updates(os.path.join(server_dir, "server.properties"), prop_updates)

    if paper_modern_nether or (
        srv_type.lower() in {"paper", "purpur"}
        and os.path.isfile(os.path.join(server_dir, "config", "paper-global.yml"))
    ):
        write_yaml_section_key(
            os.path.join(server_dir, "config", "paper-global.yml"),
            "misc",
            "enable-nether",
            nether_val,
        )

    if srv_type.lower() in {"paper", "purpur", "spigot"}:
        write_yaml_section_key(
            os.path.join(server_dir, "bukkit.yml"),
            "settings",
            "allow-end",
            end_val,
        )
    return notes


# ---------- Custom in-app modals (no native OS popups) ----------

class AppNoticeDialog(ctk.CTkToplevel):
    """Stylized Information/Error/Warning Dialog Box."""
    def __init__(self, master: ctk.CTk, title: str, message: str, accent: str = ACCENT) -> None:
        super().__init__(master)
        self.title(title)
        self.configure(fg_color=BG_APP)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        center_window(self, master, 460, 210)

        card = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=14, border_width=1, border_color=BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(16, 6))
        ctk.CTkLabel(head, text="●", font=ctk.CTkFont(size=14), text_color=accent).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(head, text=title, font=ctk.CTkFont(size=16, weight="bold"), text_color=TEXT).pack(side="left")

        ctk.CTkLabel(
            card, text=message, font=ctk.CTkFont(size=12), text_color=TEXT_SOFT,
            justify="left", wraplength=400, anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 14))

        ctk.CTkButton(
            card, text="OK", width=104, height=34, fg_color=accent, hover_color=ACCENT_HOVER,
            command=self.destroy,
        ).pack(side="right", padx=18, pady=(0, 14))


class AppConfirmDialog(ctk.CTkToplevel):
    """Stylized Confirmation Dialog Box."""
    def __init__(
        self,
        master: ctk.CTk,
        title: str,
        message: str,
        confirm_text: str = "Confirm",
        cancel_text: str = "Cancel",
        confirm_color: str = ACCENT,
        confirm_hover: str = ACCENT_HOVER,
        on_confirm=None,
    ) -> None:
        super().__init__(master)
        self.on_confirm = on_confirm
        self.title(title)
        self.configure(fg_color=BG_APP)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        center_window(self, master, 470, 230)

        card = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=14, border_width=1, border_color=BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)

        ctk.CTkLabel(
            card, text=title, font=ctk.CTkFont(size=16, weight="bold"), text_color=TEXT,
        ).pack(anchor="w", padx=18, pady=(16, 6))
        ctk.CTkLabel(
            card, text=message, font=ctk.CTkFont(size=12), text_color=TEXT_SOFT,
            justify="left", wraplength=410, anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 16))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            btns, text=cancel_text, width=100, height=34, fg_color="transparent",
            hover_color=BG_CARD, border_width=1, border_color=BORDER, command=self.destroy,
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            btns, text=confirm_text, width=128, height=34, fg_color=confirm_color,
            hover_color=confirm_hover, command=self._confirm,
        ).pack(side="right")

    def _confirm(self) -> None:
        self.destroy()
        if self.on_confirm:
            self.on_confirm()


class CloseAppDialog(ctk.CTkToplevel):
    """Stylized custom modal for when the application is closed while one or more servers are still running."""
    def __init__(self, master: "MCPocketManagerApp", running_names: list[str], on_stop_all, on_kill_all) -> None:
        super().__init__(master)
        self.on_stop_all = on_stop_all
        self.on_kill_all = on_kill_all
        self.title("Servers Still Running")
        self.configure(fg_color=BG_APP)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        center_window(self, master, 500, 290)

        card = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=14, border_width=1, border_color=BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)

        count = len(running_names)
        heading = f"{count} server is still running" if count == 1 else f"{count} servers are still running"
        ctk.CTkLabel(
            card, text=heading, font=ctk.CTkFont(size=17, weight="bold"), text_color=TEXT,
        ).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            card, text="How would you like to close MC Pocket Manager?",
            font=ctk.CTkFont(size=12), text_color=TEXT_SOFT,
        ).pack(anchor="w", padx=18, pady=(0, 10))

        lst = ctk.CTkFrame(card, fg_color=BG_CARD, corner_radius=10, border_width=1, border_color=BORDER)
        lst.pack(fill="x", padx=18, pady=(0, 16))
        preview = "\n".join(f"•  {name}" for name in running_names[:6])
        if len(running_names) > 6:
            preview += f"\n•  … and {len(running_names) - 6} more"
        ctk.CTkLabel(
            lst, text=preview, font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#86EFAC", justify="left", anchor="w",
        ).pack(fill="x", padx=14, pady=10)

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            btns, text="Cancel", width=90, height=34, fg_color="transparent",
            hover_color=BG_CARD, border_width=1, border_color=BORDER, command=self.destroy,
        ).pack(side="left")
        ctk.CTkButton(
            btns, text="Kill All & Exit", width=124, height=34, fg_color=RED,
            hover_color=RED_HOVER, command=self._kill,
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            btns, text="Stop All & Exit", width=130, height=34, fg_color=ACCENT,
            hover_color=ACCENT_HOVER, command=self._stop,
        ).pack(side="right")

    def _stop(self) -> None:
        self.destroy()
        self.on_stop_all()

    def _kill(self) -> None:
        self.destroy()
        self.on_kill_all()


class DeleteServerDialog(ctk.CTkToplevel):
    """Stylized custom modal for confirming server deletion."""
    def __init__(self, master: "MCPocketManagerApp", srv: dict, on_confirm) -> None:
        super().__init__(master)
        self.on_confirm = on_confirm
        self.title("Delete Server")
        self.configure(fg_color=BG_APP)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        center_window(self, master, 470, 250)

        card = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=14, border_width=1, border_color=BORDER)
        card.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            card, text=f"Delete “{srv.get('name', 'Server')}”?",
            font=ctk.CTkFont(size=17, weight="bold"), text_color=TEXT,
        ).pack(anchor="w", padx=18, pady=(16, 4))

        srv_path = resolve_from_script(srv.get("path", ""))
        ctk.CTkLabel(
            card,
            text=f"The server will be removed from MC Pocket Manager.\nFolder: {srv_path}",
            font=ctk.CTkFont(size=12), text_color=TEXT_SOFT, justify="left", wraplength=400,
        ).pack(anchor="w", padx=18, pady=(0, 12))

        self.var_delete_folder = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            card,
            text="Also delete the server folder from disk",
            variable=self.var_delete_folder,
            fg_color=RED,
            hover_color=RED_HOVER,
            border_color=BORDER,
            text_color="#FCA5A5",
        ).pack(anchor="w", padx=18, pady=(4, 16))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            btns, text="Cancel", width=100, fg_color="transparent", hover_color=BG_CARD,
            border_width=1, border_color=BORDER, command=self.destroy,
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            btns, text="Delete", width=116, fg_color=RED, hover_color=RED_HOVER,
            command=self._confirm,
        ).pack(side="right")

    def _confirm(self) -> None:
        delete_folder = bool(self.var_delete_folder.get())
        self.destroy()
        self.on_confirm(delete_folder)


# ---------- Settings dialog ----------

class SettingsDialog(ctk.CTkToplevel):
    """Settings dialog for global paths, custom sounds, and credits."""
    def __init__(self, master: "MCPocketManagerApp") -> None:
        super().__init__(master)
        self.app = master
        self.title("Settings")
        self.minsize(580, 560)
        self.resizable(True, True)
        self.configure(fg_color=BG_APP)
        self.transient(master)
        self.grab_set()
        center_window(self, master, 620, 620)

        wrap = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=14, border_width=1, border_color=BORDER)
        wrap.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(wrap, text="Settings", font=ctk.CTkFont(size=18, weight="bold"), text_color=TEXT).pack(
            anchor="w", padx=18, pady=(14, 2)
        )
        ctk.CTkLabel(
            wrap,
            text="Global paths, sound preferences, and credits for MC Pocket Manager.",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
        ).pack(anchor="w", padx=18, pady=(0, 8))

        scroll = ctk.CTkScrollableFrame(wrap, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        self.e_servers = self._add_folder_row(scroll, "Servers root folder", self.app.settings.get("servers_root", "servers"))
        self.e_jars = self._add_folder_row(scroll, "JARs folder", self.app.settings.get("jars_dir", ""))
        self.e_java = self._add_folder_row(scroll, "Java folder", self.app.settings.get("java_root", ""))

        sounds_card = ctk.CTkFrame(scroll, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER)
        sounds_card.pack(fill="x", padx=12, pady=(14, 6))

        sound_head = ctk.CTkFrame(sounds_card, fg_color="transparent")
        sound_head.pack(fill="x", padx=14, pady=(10, 6))
        self.var_sounds = ctk.BooleanVar(value=bool(self.app.settings.get("enable_sounds", True)))
        ctk.CTkCheckBox(
            sound_head,
            text="Enable sound notifications",
            variable=self.var_sounds,
            fg_color=ACCENT,
            border_color=BORDER,
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(side="left")
        ctk.CTkLabel(
            sound_head,
            text="Custom .wav files (leave empty for default)",
            font=ctk.CTkFont(size=11),
            text_color=TEXT_MUTED,
        ).pack(side="right")

        cur_sounds = self.app.settings.get("sounds") or {}
        self.e_sound_ready = self._add_sound_row(sounds_card, "Ready sound", "ready", cur_sounds.get("ready", ""))
        self.e_sound_stop = self._add_sound_row(sounds_card, "Stop sound", "stop", cur_sounds.get("stop", ""))
        self.e_sound_error = self._add_sound_row(sounds_card, "Error sound", "error", cur_sounds.get("error", ""))

        credits_card = ctk.CTkFrame(scroll, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER)
        credits_card.pack(fill="x", padx=12, pady=(10, 6))

        ctk.CTkLabel(
            credits_card, text="Credits", font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT,
        ).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(
            credits_card,
            text="MC Pocket Manager · © 2026 Sniper_TVmc\nBuilt with the assistance of AI.",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_SOFT,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(0, 6))

        gh_url = "https://github.com/SniperTVmc/MC-Pocket-Manager"
        gh_row = ctk.CTkFrame(credits_card, fg_color="transparent")
        gh_row.pack(fill="x", padx=14, pady=(0, 10))
        ctk.CTkLabel(gh_row, text="GitHub:", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(
            side="left", padx=(0, 6)
        )
        ctk.CTkButton(
            gh_row,
            text="github.com/SniperTVmc/MC-Pocket-Manager",
            height=24,
            fg_color="transparent",
            hover_color=BORDER,
            text_color="#60A5FA",
            font=ctk.CTkFont(size=11, underline=True),
            command=lambda: webbrowser.open(gh_url),
        ).pack(side="left")

        btns = ctk.CTkFrame(wrap, fg_color="transparent")
        btns.pack(side="bottom", fill="x", padx=18, pady=(8, 14))
        ctk.CTkButton(
            btns, text="Cancel", width=100, height=34, fg_color="transparent", hover_color=BG_CARD,
            border_width=1, border_color=BORDER, command=self.destroy,
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            btns, text="Save", width=120, height=34, fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._save,
        ).pack(side="right")

    def _add_folder_row(self, parent, label: str, initial: str) -> ctk.CTkEntry:
        ctk.CTkLabel(parent, text=label, font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).pack(
            anchor="w", padx=12, pady=(6, 2)
        )
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=12)
        entry = ctk.CTkEntry(row, fg_color=BG_INPUT, border_color=BORDER)
        entry.insert(0, initial)
        entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            row, text="Browse", width=90, fg_color=BG_CARD, hover_color=BORDER,
            command=lambda e=entry: self._pick(e),
        ).pack(side="right")
        return entry

    def _add_sound_row(self, parent, label: str, kind: str, initial: str) -> ctk.CTkEntry:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 8))
        ctk.CTkLabel(row, text=label, width=90, anchor="w", font=ctk.CTkFont(size=11), text_color=TEXT_SOFT).pack(
            side="left"
        )
        entry = ctk.CTkEntry(
            row, fg_color=BG_INPUT, border_color=BORDER, height=28,
            placeholder_text="Default Windows sound",
        )
        entry.insert(0, initial)
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            row, text="Browse", width=72, height=28, fg_color=BG_INPUT, hover_color=BORDER,
            command=lambda e=entry: self._pick_sound(e),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            row, text="Test", width=56, height=28, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda e=entry, k=kind: play_ui_sound(k, True, {k: e.get().strip()}),
        ).pack(side="left")
        return entry

    def _pick(self, entry: ctk.CTkEntry) -> None:
        start = resolve_from_script(entry.get())
        if not os.path.isdir(start):
            start = script_dir()
        path = filedialog.askdirectory(initialdir=start, parent=self)
        if path:
            entry.delete(0, "end")
            entry.insert(0, path)

    def _pick_sound(self, entry: ctk.CTkEntry) -> None:
        current = entry.get().strip()
        start = os.path.dirname(resolve_from_script(current)) if current else script_dir()
        if not os.path.isdir(start):
            start = script_dir()
        path = filedialog.askopenfilename(
            initialdir=start,
            filetypes=[("WAV Audio", "*.wav"), ("All files", "*.*")],
            parent=self,
        )
        if path:
            entry.delete(0, "end")
            entry.insert(0, path)

    def _save(self) -> None:
        self.app.settings["servers_root"] = self.e_servers.get().strip() or "servers"
        self.app.settings["jars_dir"] = self.e_jars.get().strip()
        self.app.settings["java_root"] = self.e_java.get().strip()
        self.app.settings["enable_sounds"] = bool(self.var_sounds.get())
        self.app.settings["sounds"] = {
            "ready": self.e_sound_ready.get().strip(),
            "stop": self.e_sound_stop.get().strip(),
            "error": self.e_sound_error.get().strip(),
        }
        self.app._save_settings()
        self.app.refresh_java_cache()
        self.destroy()


# ---------- Create / Edit tabbed dialog ----------

class ServerDialog(ctk.CTkToplevel):
    """Tabbed dialog for creating or editing a Minecraft server instance."""
    def __init__(self, master: "MCPocketManagerApp", edit_index: int | None = None, clone_from: dict | None = None) -> None:
        super().__init__(master)
        self.app = master
        self.edit_index = edit_index
        self.is_edit = edit_index is not None and 0 <= edit_index < len(master.servers)
        self.srv = dict(clone_from) if clone_from else (master.servers[edit_index] if self.is_edit else {})
        self.cfg = dict(self.srv.get("config") or master.settings.get("defaults", {}))

        self.total_mb, self.used_mb = get_system_memory_mb()
        self.ram_cap_mb = max(1024, (self.total_mb // 512) * 512)

        self.title("Edit Server" if self.is_edit else "New Server")
        self.minsize(650, 560)
        self.configure(fg_color=BG_APP)
        self.transient(master)
        self.grab_set()
        center_window(self, master, 710, 620)

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 6))
        title_txt = "Edit Instance" if self.is_edit else ("Clone Instance" if clone_from else "New Instance")
        ctk.CTkLabel(head, text=title_txt, font=ctk.CTkFont(size=19, weight="bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(
            head,
            text="Configure your server across tabs: General, Java & RAM, and Minecraft.",
            font=ctk.CTkFont(size=12),
            text_color=TEXT_MUTED,
        ).pack(anchor="w", pady=(2, 0))

        self.tabs = ctk.CTkTabview(
            self,
            fg_color=BG_PANEL,
            segmented_button_fg_color=BG_CARD,
            segmented_button_selected_color=ACCENT,
            segmented_button_selected_hover_color=ACCENT_HOVER,
            segmented_button_unselected_color=BG_CARD,
            segmented_button_unselected_hover_color=BORDER,
            corner_radius=14,
            border_width=1,
            border_color=BORDER,
        )
        self.tabs.pack(fill="both", expand=True, padx=18, pady=(6, 10))

        self.tab_gen = self.tabs.add("General")
        self.tab_java = self.tabs.add("Java & RAM")
        self.tab_mc = self.tabs.add("Minecraft")

        self._build_general_tab()
        self._build_java_tab()
        self._build_minecraft_tab()

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=18, pady=(0, 16))

        ctk.CTkButton(
            footer, text="Cancel", width=100, fg_color="transparent", hover_color=BG_CARD,
            border_width=1, border_color=BORDER, command=self.destroy,
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            footer, text="Save", width=130, fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._save,
        ).pack(side="right")

    def _build_general_tab(self) -> None:
        p = self.tab_gen

        ctk.CTkLabel(p, text="Server JAR file", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).pack(
            anchor="w", padx=14, pady=(12, 3)
        )
        jar_row = ctk.CTkFrame(p, fg_color="transparent")
        jar_row.pack(fill="x", padx=14)
        self.e_jar = ctk.CTkEntry(jar_row, fg_color=BG_INPUT, border_color=BORDER, placeholder_text="e.g. paper-1.21.4.jar")
        self.e_jar.insert(0, self.srv.get("jar_source", ""))
        self.e_jar.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(jar_row, text="Browse", width=100, fg_color=BG_CARD, hover_color=BORDER, command=self._pick_jar).pack(
            side="right"
        )

        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x", padx=14, pady=(14, 0))
        grid.grid_columnconfigure((0, 1), weight=1, uniform="g")

        ctk.CTkLabel(grid, text="Server name", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 3)
        )
        self.e_name = ctk.CTkEntry(grid, fg_color=BG_INPUT, border_color=BORDER, placeholder_text="e.g. Paper_1.21.4")
        self.e_name.insert(0, self.srv.get("name", ""))
        self.e_name.grid(row=1, column=0, sticky="ew", padx=(0, 8))

        ctk.CTkLabel(grid, text="Type", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=0, column=1, sticky="w", padx=(8, 0), pady=(0, 3)
        )
        self.cb_type = ctk.CTkComboBox(
            grid, values=SERVER_TYPES, fg_color=BG_INPUT, border_color=BORDER, button_color=BG_CARD,
        )
        self.cb_type.set(self.srv.get("type", "Paper"))
        self.cb_type.grid(row=1, column=1, sticky="ew", padx=(8, 0))

        ctk.CTkLabel(grid, text="Minecraft version", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=(14, 3)
        )
        self.e_version = ctk.CTkEntry(grid, fg_color=BG_INPUT, border_color=BORDER, placeholder_text="e.g. 1.21.4")
        self.e_version.insert(0, self.srv.get("version", ""))
        self.e_version.grid(row=3, column=0, sticky="ew", padx=(0, 8))

        self.var_copy_jar = ctk.BooleanVar(value=self.cfg.get("copy_jar_to_server", True))
        ctk.CTkCheckBox(
            grid, text="Copy JAR into server folder", variable=self.var_copy_jar,
            fg_color=ACCENT, border_color=BORDER,
        ).grid(row=3, column=1, sticky="w", padx=(8, 0))

        ctk.CTkLabel(p, text="Server folder", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).pack(
            anchor="w", padx=14, pady=(16, 3)
        )
        dir_row = ctk.CTkFrame(p, fg_color="transparent")
        dir_row.pack(fill="x", padx=14)
        self.e_path = ctk.CTkEntry(
            dir_row, fg_color=BG_INPUT, border_color=BORDER,
            placeholder_text="Leave empty to create automatically inside servers root",
        )
        self.e_path.insert(0, self.srv.get("path", ""))
        self.e_path.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(dir_row, text="Browse", width=100, fg_color=BG_CARD, hover_color=BORDER, command=self._pick_dir).pack(
            side="right"
        )

    def _build_java_tab(self) -> None:
        p = self.tab_java

        ctk.CTkLabel(p, text="Java version for this server", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).pack(
            anchor="w", padx=14, pady=(12, 3)
        )
        java_row = ctk.CTkFrame(p, fg_color="transparent")
        java_row.pack(fill="x", padx=14)

        self.java_map: dict[str, str] = {}
        self.cb_java = ctk.CTkComboBox(java_row, values=["java (system PATH)"], fg_color=BG_INPUT, border_color=BORDER, button_color=BG_CARD)
        self.cb_java.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(java_row, text="Test", width=70, fg_color=BG_CARD, hover_color=BORDER, command=self._test_java).pack(
            side="right", padx=(6, 0)
        )
        ctk.CTkButton(java_row, text="Scan", width=66, fg_color=BG_CARD, hover_color=BORDER, command=self._populate_java).pack(
            side="right"
        )
        self._populate_java(initial_path=self.srv.get("java_path", ""))

        ram_card = ctk.CTkFrame(p, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER)
        ram_card.pack(fill="x", padx=14, pady=(14, 0))

        ram_head = ctk.CTkFrame(ram_card, fg_color="transparent")
        ram_head.pack(fill="x", padx=14, pady=(10, 6))
        ctk.CTkLabel(ram_head, text="Allocated Memory (512 MB step)", font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT).pack(
            side="left"
        )
        free_mb = max(0, self.total_mb - self.used_mb)
        ctk.CTkLabel(
            ram_head,
            text=f"PC: {format_mb_human(self.used_mb)} / {format_mb_human(self.total_mb)} ({format_mb_human(free_mb)} free)",
            font=ctk.CTkFont(size=11), text_color=TEXT_MUTED,
        ).pack(side="right")

        steps = max(1, (self.ram_cap_mb - 512) // 512)
        min_init = min(self.ram_cap_mb, parse_ram_to_mb(self.srv.get("min_ram", self.app.settings["defaults"].get("min_ram", "2G"))))
        max_init = min(self.ram_cap_mb, max(min_init, parse_ram_to_mb(self.srv.get("max_ram", self.app.settings["defaults"].get("max_ram", "4G")))))

        row_min = ctk.CTkFrame(ram_card, fg_color="transparent")
        row_min.pack(fill="x", padx=14, pady=(2, 5))
        ctk.CTkLabel(row_min, text="Min (-Xms)", width=82, anchor="w", text_color=TEXT_SOFT).pack(side="left")
        self.lbl_min_ram = ctk.CTkLabel(row_min, text=format_mb_human(min_init), width=78, anchor="e", font=ctk.CTkFont(weight="bold"), text_color="#60A5FA")
        self.lbl_min_ram.pack(side="right")
        self.sl_min_ram = ctk.CTkSlider(
            row_min, from_=512, to=self.ram_cap_mb, number_of_steps=steps,
            progress_color=ACCENT, button_color=ACCENT, button_hover_color=ACCENT_HOVER,
            command=lambda v: self._on_ram_change("min", v),
        )
        self.sl_min_ram.set(min_init)
        self.sl_min_ram.pack(side="left", fill="x", expand=True, padx=10)

        row_max = ctk.CTkFrame(ram_card, fg_color="transparent")
        row_max.pack(fill="x", padx=14, pady=(2, 8))
        ctk.CTkLabel(row_max, text="Max (-Xmx)", width=82, anchor="w", text_color=TEXT_SOFT).pack(side="left")
        self.lbl_max_ram = ctk.CTkLabel(row_max, text=format_mb_human(max_init), width=78, anchor="e", font=ctk.CTkFont(weight="bold"), text_color="#60A5FA")
        self.lbl_max_ram.pack(side="right")
        self.sl_max_ram = ctk.CTkSlider(
            row_max, from_=512, to=self.ram_cap_mb, number_of_steps=steps,
            progress_color=ACCENT, button_color=ACCENT, button_hover_color=ACCENT_HOVER,
            command=lambda v: self._on_ram_change("max", v),
        )
        self.sl_max_ram.set(max_init)
        self.sl_max_ram.pack(side="left", fill="x", expand=True, padx=10)

        presets = ctk.CTkFrame(ram_card, fg_color="transparent")
        presets.pack(fill="x", padx=14, pady=(0, 12))
        ctk.CTkLabel(presets, text="Presets:", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED).pack(side="left", padx=(0, 8))
        for label, mn, mx in [("1G / 2G", 1024, 2048), ("2G / 4G", 2048, 4096), ("4G / 6G", 4096, 6144), ("4G / 8G", 4096, 8192)]:
            if mx <= self.ram_cap_mb:
                ctk.CTkButton(
                    presets, text=label, width=70, height=26, font=ctk.CTkFont(size=11),
                    fg_color=BG_INPUT, hover_color=BORDER, border_width=1, border_color=BORDER,
                    command=lambda a=mn, b=mx: self._apply_ram_preset(a, b),
                ).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(p, text="Extra JVM arguments (optional)", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).pack(
            anchor="w", padx=14, pady=(12, 3)
        )
        self.e_extra = ctk.CTkEntry(p, fg_color=BG_INPUT, border_color=BORDER, placeholder_text="e.g. -XX:+UseG1GC")
        self.e_extra.insert(0, self.srv.get("java_extra", ""))
        self.e_extra.pack(fill="x", padx=14)
        self.e_extra.bind("<KeyRelease>", lambda _e: self._update_cmd_preview())

        ctk.CTkLabel(p, text="Command preview", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED).pack(
            anchor="w", padx=14, pady=(10, 2)
        )
        self.lbl_cmd_preview = ctk.CTkLabel(
            p, text="", font=ctk.CTkFont(family="Consolas", size=11), text_color=TEXT_SOFT,
            fg_color=BG_INPUT, corner_radius=8, anchor="w", padx=10, pady=6,
        )
        self.lbl_cmd_preview.pack(fill="x", padx=14)
        self._update_cmd_preview()

    def _build_minecraft_tab(self) -> None:
        p = self.tab_mc

        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x", padx=14, pady=(12, 0))
        grid.grid_columnconfigure((0, 1), weight=1, uniform="m")

        ctk.CTkLabel(grid, text="MOTD", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 3)
        )
        self.e_motd = ctk.CTkEntry(grid, fg_color=BG_INPUT, border_color=BORDER)
        self.e_motd.insert(0, self.cfg.get("motd_template", "{type} {version} · MC Pocket Manager"))
        self.e_motd.grid(row=1, column=0, sticky="ew", padx=(0, 8))

        ctk.CTkLabel(grid, text="Gamemode", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=0, column=1, sticky="w", padx=(8, 0), pady=(0, 3)
        )
        gm_val = normalize_gamemode_name(str(self.cfg.get("gamemode", "creative")))
        self.cb_gamemode = ctk.CTkComboBox(
            grid, values=[lbl for _, lbl in GAMEMODE_CHOICES],
            fg_color=BG_INPUT, border_color=BORDER, button_color=BG_CARD,
        )
        self.cb_gamemode.set(GAMEMODE_VAL_TO_LABEL.get(gm_val, GAMEMODE_CHOICES[1][1]))
        self.cb_gamemode.grid(row=1, column=1, sticky="ew", padx=(8, 0))

        ctk.CTkLabel(grid, text="Level type", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=2, column=0, sticky="w", padx=(0, 8), pady=(14, 3)
        )
        self.e_level = ctk.CTkEntry(grid, fg_color=BG_INPUT, border_color=BORDER, placeholder_text="minecraft:flat")
        self.e_level.insert(0, str(self.cfg.get("level_type", "minecraft:flat")))
        self.e_level.grid(row=3, column=0, sticky="ew", padx=(0, 8))

        ctk.CTkLabel(grid, text="Spawn protection", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=2, column=1, sticky="w", padx=(8, 0), pady=(14, 3)
        )
        self.e_spawn = ctk.CTkEntry(grid, fg_color=BG_INPUT, border_color=BORDER)
        self.e_spawn.insert(0, str(self.cfg.get("spawn_protection", 0)))
        self.e_spawn.grid(row=3, column=1, sticky="ew", padx=(8, 0))

        ctk.CTkLabel(grid, text="Server port", font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_SOFT).grid(
            row=4, column=0, sticky="w", padx=(0, 8), pady=(14, 3)
        )
        self.e_port = ctk.CTkEntry(grid, fg_color=BG_INPUT, border_color=BORDER, placeholder_text="25565")
        self.e_port.insert(0, str(get_server_port(self.srv) if self.srv else 25565))
        self.e_port.grid(row=5, column=0, sticky="ew", padx=(0, 8))

        checks = ctk.CTkFrame(p, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER)
        checks.pack(fill="x", padx=14, pady=(16, 0))
        checks.grid_columnconfigure((0, 1), weight=1)

        self.var_eula = ctk.BooleanVar(value=bool(self.cfg.get("eula_true", True)))
        self.var_nether = ctk.BooleanVar(value=bool(self.cfg.get("allow_nether", False)))
        self.var_end = ctk.BooleanVar(value=bool(self.cfg.get("allow_end", False)))
        self.var_online = ctk.BooleanVar(value=bool(self.cfg.get("online_mode", False)))

        ctk.CTkCheckBox(checks, text="Accept EULA (eula=true)", variable=self.var_eula, fg_color=ACCENT).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 8)
        )
        ctk.CTkCheckBox(checks, text="Enable Nether", variable=self.var_nether, fg_color=ACCENT).grid(
            row=0, column=1, sticky="w", padx=16, pady=(14, 8)
        )
        ctk.CTkCheckBox(checks, text="Enable End", variable=self.var_end, fg_color=ACCENT).grid(
            row=1, column=0, sticky="w", padx=16, pady=(8, 14)
        )
        ctk.CTkCheckBox(checks, text="Online mode (online-mode)", variable=self.var_online, fg_color=ACCENT).grid(
            row=1, column=1, sticky="w", padx=16, pady=(8, 14)
        )

        ctk.CTkButton(
            p, text="Reset to defaults", width=160, height=30,
            fg_color="transparent", hover_color=BG_CARD, border_width=1, border_color=BORDER,
            text_color=TEXT_SOFT, command=self._reset_mc_defaults,
        ).pack(anchor="w", padx=14, pady=(12, 0))

    def _reset_mc_defaults(self) -> None:
        d = self.app.settings.get("defaults", {})
        self.e_motd.delete(0, "end")
        self.e_motd.insert(0, d.get("motd_template", "{type} {version} · MC Pocket Manager"))
        self.cb_gamemode.set(GAMEMODE_VAL_TO_LABEL.get(d.get("gamemode", "creative"), GAMEMODE_CHOICES[1][1]))
        self.e_level.delete(0, "end")
        self.e_level.insert(0, d.get("level_type", "minecraft:flat"))
        self.e_spawn.delete(0, "end")
        self.e_spawn.insert(0, str(d.get("spawn_protection", 0)))
        self.e_port.delete(0, "end")
        self.e_port.insert(0, str(d.get("server_port", 25565)))
        self.var_eula.set(bool(d.get("eula_true", True)))
        self.var_nether.set(bool(d.get("allow_nether", False)))
        self.var_end.set(bool(d.get("allow_end", False)))
        self.var_online.set(bool(d.get("online_mode", False)))

    def _populate_java(self, initial_path: str = "") -> None:
        self.app.refresh_java_cache()
        self.java_map = {"java (system PATH)": "java"}
        labels = ["java (system PATH)"]
        selected_label = labels[0]
        for item in self.app.java_list:
            lbl = item["label"]
            self.java_map[lbl] = item["path"]
            labels.append(lbl)
            if initial_path and os.path.abspath(item["path"]) == os.path.abspath(initial_path):
                selected_label = lbl
        self.cb_java.configure(values=labels)
        if initial_path and selected_label == labels[0] and initial_path != "java":
            custom_lbl = f"Custom · {initial_path}"
            self.java_map[custom_lbl] = initial_path
            labels.append(custom_lbl)
            self.cb_java.configure(values=labels)
            selected_label = custom_lbl
        self.cb_java.set(selected_label)

    def _test_java(self) -> None:
        java_exe = self.java_map.get(self.cb_java.get(), "java")
        ok, out = test_java_binary(java_exe)
        if ok:
            AppNoticeDialog(self, "Java OK", f"Binary: {java_exe}\n\n{out}", accent=GREEN)
        else:
            AppNoticeDialog(self, "Java Error", f"Failed to run:\n{java_exe}\n\n{out}", accent=RED)

    def _apply_ram_preset(self, min_mb: int, max_mb: int) -> None:
        self.sl_min_ram.set(min_mb)
        self.sl_max_ram.set(max_mb)
        self.lbl_min_ram.configure(text=format_mb_human(min_mb))
        self.lbl_max_ram.configure(text=format_mb_human(max_mb))
        self._update_cmd_preview()

    def _on_ram_change(self, which: str, val: float) -> None:
        snapped = snap_512(val)
        min_v = snap_512(self.sl_min_ram.get())
        max_v = snap_512(self.sl_max_ram.get())
        if which == "min":
            min_v = snapped
            if min_v > max_v:
                max_v = min_v
                self.sl_max_ram.set(max_v)
        else:
            max_v = snapped
            if max_v < min_v:
                min_v = max_v
                self.sl_min_ram.set(min_v)
        self.lbl_min_ram.configure(text=format_mb_human(min_v))
        self.lbl_max_ram.configure(text=format_mb_human(max_v))
        self._update_cmd_preview()

    def _update_cmd_preview(self) -> None:
        if not hasattr(self, "lbl_cmd_preview"):
            return
        min_r = format_mb_to_jvm(snap_512(self.sl_min_ram.get()))
        max_r = format_mb_to_jvm(snap_512(self.sl_max_ram.get()))
        extra = self.e_extra.get().strip()
        jar = os.path.basename(self.e_jar.get().strip()) if self.e_jar.get().strip() else "server.jar"
        parts = ["java", f"-Xms{min_r}", f"-Xmx{max_r}"]
        if extra:
            parts.append(extra)
        parts.extend(["-jar", jar, "nogui"])
        self.lbl_cmd_preview.configure(text=" ".join(parts))

    def _pick_jar(self) -> None:
        init_dir = resolve_from_script(self.app.settings.get("jars_dir", "") or ".")
        if not os.path.isdir(init_dir):
            init_dir = script_dir()
        path = filedialog.askopenfilename(
            initialdir=init_dir,
            filetypes=[("Java JAR", "*.jar"), ("All files", "*.*")],
            parent=self,
        )
        if not path:
            return
        self.e_jar.delete(0, "end")
        self.e_jar.insert(0, path)
        meta = detect_jar_metadata(path)
        if meta["type"] in SERVER_TYPES:
            self.cb_type.set(meta["type"])
        if meta["version"]:
            self.e_version.delete(0, "end")
            self.e_version.insert(0, meta["version"])
        if not self.e_name.get().strip():
            t = meta["type"] or self.cb_type.get()
            v = meta["version"] or self.e_version.get()
            self.e_name.insert(0, f"{t}_{v}".strip("_"))
        self._update_cmd_preview()

    def _pick_dir(self) -> None:
        init_dir = resolve_from_script(self.e_path.get() or self.app.settings.get("servers_root", "servers"))
        os.makedirs(init_dir, exist_ok=True)
        path = filedialog.askdirectory(initialdir=init_dir, parent=self)
        if path:
            self.e_path.delete(0, "end")
            self.e_path.insert(0, path)

    def _parse_port(self) -> int:
        raw = self.e_port.get().strip()
        if not raw:
            return 25565
        try:
            p = int(raw)
            if 1 <= p <= 65535:
                return p
        except ValueError:
            pass
        return 25565

    def _collect_config(self) -> dict:
        try:
            spawn_p = max(0, int(self.e_spawn.get().strip() or "0"))
        except ValueError:
            spawn_p = 0
        gm_label = self.cb_gamemode.get()
        return {
            "eula_true": bool(self.var_eula.get()),
            "motd_template": self.e_motd.get().strip() or "{type} {version} · MC Pocket Manager",
            "gamemode": GAMEMODE_LABEL_TO_VAL.get(gm_label, normalize_gamemode_name(gm_label)),
            "level_type": self.e_level.get().strip() or "minecraft:flat",
            "spawn_protection": spawn_p,
            "server_port": self._parse_port(),
            "allow_nether": bool(self.var_nether.get()),
            "allow_end": bool(self.var_end.get()),
            "online_mode": bool(self.var_online.get()),
            "copy_jar_to_server": bool(self.var_copy_jar.get()),
        }

    def _save(self) -> None:
        name = self.e_name.get().strip()
        if not name:
            self.tabs.set("General")
            AppNoticeDialog(self, "Name Required", "Please enter a name for the server.", accent=AMBER)
            return

        srv_type = self.cb_type.get().strip() or "Paper"
        version = self.e_version.get().strip()
        jar_src = self.e_jar.get().strip()
        raw_path = self.e_path.get().strip()
        if not raw_path:
            slug = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
            raw_path = os.path.join(self.app.settings.get("servers_root", "servers"), slug)
        srv_dir = resolve_from_script(raw_path)

        cfg = self._collect_config()
        jar_filename = os.path.basename(jar_src) if jar_src else "server.jar"
        if cfg["copy_jar_to_server"] and os.path.isfile(jar_src):
            os.makedirs(srv_dir, exist_ok=True)
            dest_jar = os.path.join(srv_dir, jar_filename)
            if os.path.abspath(jar_src) != os.path.abspath(dest_jar):
                shutil.copy2(jar_src, dest_jar)

        min_mb = snap_512(self.sl_min_ram.get())
        max_mb = max(min_mb, snap_512(self.sl_max_ram.get()))
        java_path = self.java_map.get(self.cb_java.get(), "java")

        entry = {
            "name": name,
            "type": srv_type,
            "version": version,
            "path": srv_dir,
            "port": cfg["server_port"],
            "jar": jar_filename,
            "jar_source": jar_src,
            "min_ram": format_mb_to_jvm(min_mb),
            "max_ram": format_mb_to_jvm(max_mb),
            "java_path": java_path,
            "java_extra": self.e_extra.get().strip(),
            "config": cfg,
        }

        if self.is_edit and self.edit_index is not None:
            self.app.servers[self.edit_index] = entry
            self.app.selected_index = self.edit_index
            target_idx = self.edit_index
        else:
            self.app.servers.append(entry)
            target_idx = len(self.app.servers) - 1
            self.app.runtimes[target_idx] = ServerRuntime()
            self.app.selected_index = target_idx

        # Application immédiate des paramètres aux fichiers serveur lors du Save
        notes = apply_default_config(srv_dir, entry, cfg)
        self.app.log_for_server(target_idx, f"[OK] Configuration saved & applied for {name}.\n", "ok")
        for n in notes:
            self.app.log_for_server(target_idx, f"[WARN] {n}\n", "warn")

        self.app._save_servers()
        self.app.refresh_folder_sizes()
        self.app.refresh_sidebar_filter_values()
        self.app.render_server_list(rebuild=True)
        self.app.sync_ui()
        self.app._rebuild_console_view()
        self.destroy()


# ---------- Main application ----------

class MCPocketManagerApp(ctk.CTk):
    """Main application window for MCPocketManager."""
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(APP_TITLE)
        self.geometry("1360x820")
        self.minsize(1100, 680)
        self.configure(fg_color=BG_APP)

        icon_path = os.path.join(script_dir(), "icon.ico")
        if os.path.isfile(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        self.settings_path = os.path.join(script_dir(), SETTINGS_FILE)
        self.servers_path = os.path.join(script_dir(), SERVERS_FILE)
        self.settings: dict = {}
        self.servers: list[dict] = []
        self.runtimes: dict[int, ServerRuntime] = {}
        self.java_list: list[dict[str, str]] = []
        self.selected_index: int | None = None

        self.folder_sizes: dict[str, str] = {}
        self._server_cards: dict[int, dict] = {}
        self._rendered_order: list[int] = []
        self._closing_app = False
        self._sidebar_open = True

        self._load_settings()
        self._load_servers()
        self.refresh_java_cache()
        self.refresh_folder_sizes()
        self._build_ui()
        self.refresh_sidebar_filter_values()
        self._bind_shortcuts()
        self.render_server_list(rebuild=True)
        self.sync_ui()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._poll_logs)

    def _get_rt(self, idx: int) -> ServerRuntime:
        if idx not in self.runtimes:
            self.runtimes[idx] = ServerRuntime()
        return self.runtimes[idx]

    def _running_indices(self) -> list[int]:
        return [i for i in range(len(self.servers)) if self._get_rt(i).is_running()]

    def _is_any_running(self) -> bool:
        return bool(self._running_indices())

    def _load_settings(self) -> None:
        self.settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        if not os.path.exists(self.settings_path):
            self._save_settings()
            return
        try:
            with open(self.settings_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for k, v in loaded.items():
                    if k == "defaults" and isinstance(v, dict):
                        self.settings["defaults"].update(v)
                    elif k == "sounds" and isinstance(v, dict):
                        self.settings["sounds"].update(v)
                    else:
                        self.settings[k] = v
        except Exception:
            pass

    def _save_settings(self) -> None:
        atomic_write_json(self.settings_path, self.settings)

    def _load_servers(self) -> None:
        if not os.path.exists(self.servers_path):
            self.servers = []
            self._save_servers()
            return
        try:
            with open(self.servers_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.servers = data.get("servers", []) if isinstance(data, dict) else []
        except Exception:
            self.servers = []
        self.runtimes = {i: ServerRuntime() for i in range(len(self.servers))}

    def _save_servers(self) -> None:
        atomic_write_json(self.servers_path, {"servers": self.servers})

    def refresh_java_cache(self) -> None:
        self.java_list = detect_java_installations(self.settings.get("java_root", ""))

    def refresh_folder_sizes(self) -> None:
        servers_copy = list(self.servers)

        def worker() -> None:
            sizes: dict[str, str] = {}
            for srv in servers_copy:
                raw_path = srv.get("path", "")
                if raw_path:
                    resolved = resolve_from_script(raw_path)
                    sizes[resolved] = format_bytes_human(get_folder_size_bytes(resolved))
            self.folder_sizes = sizes
            self.after(0, lambda: self.render_server_list(rebuild=False))

        threading.Thread(target=worker, daemon=True).start()

    def _update_process_metrics(self, idx: int) -> None:
        rt = self._get_rt(idx)
        if not rt.is_running() or rt.process is None or psutil is None:
            rt.cpu_pct = 0.0
            rt.ram_pct = 0.0
            return
        now = time.time()
        if now - rt.last_metrics_ts < 1.0:
            return
        rt.last_metrics_ts = now
        try:
            if rt.ps_proc is None or rt.ps_proc.pid != rt.process.pid:
                rt.ps_proc = psutil.Process(rt.process.pid)
                rt.ps_proc.cpu_percent(interval=None)
            cpu_raw = rt.ps_proc.cpu_percent(interval=None)
            cpu_count = psutil.cpu_count() or 1
            rt.cpu_pct = min(100.0, max(0.0, cpu_raw / cpu_count))
            rt.ram_pct = min(100.0, max(0.0, rt.ps_proc.memory_percent()))
        except Exception:
            rt.cpu_pct = 0.0
            rt.ram_pct = 0.0


    def _toggle_sidebar(self) -> None:
        self._sidebar_open = not self._sidebar_open
        if self._sidebar_open:
            self.side_panel.grid(row=0, column=0, sticky="nsew", padx=(12, 6), pady=12)
            self.btn_open_sidebar.grid_forget()
        else:
            self.side_panel.grid_remove()
            self.btn_open_sidebar.grid(row=0, column=0, padx=(14, 0), pady=14, sticky="w")

    def _bind_shortcuts(self) -> None:
        self.bind("<Control-l>", lambda _e: self._clear_console())
        self.bind("<Control-L>", lambda _e: self._clear_console())
        self.bind("<Control-f>", lambda _e: self.e_search.focus_set())
        self.bind("<Control-F>", lambda _e: self.e_search.focus_set())

    def _build_ui(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Sidebar (rétractable)
        self.side_panel = ctk.CTkFrame(self, width=310, fg_color=BG_PANEL, corner_radius=16, border_width=1, border_color=BORDER)
        self.side_panel.grid(row=0, column=0, sticky="nsew", padx=(12, 6), pady=12)
        self.side_panel.grid_propagate(False)
        side = self.side_panel

        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.pack(fill="x", padx=16, pady=(16, 6))
        brand_top = ctk.CTkFrame(brand, fg_color="transparent")
        brand_top.pack(fill="x")
        ctk.CTkLabel(brand_top, text=APP_TITLE, font=ctk.CTkFont(size=17, weight="bold"), text_color=TEXT).pack(side="left")
        ctk.CTkButton(
            brand_top, text="◀", width=28, height=26, corner_radius=8,
            fg_color=BG_CARD, hover_color=BORDER, text_color=TEXT_SOFT,
            command=self._toggle_sidebar,
        ).pack(side="right")

        # Résumé des états (Running / Starting-Stopping / Offline)
        status_summary = ctk.CTkFrame(brand, fg_color="transparent")
        status_summary.pack(fill="x", pady=(6, 2))
        self.lbl_count_running = ctk.CTkLabel(
            status_summary, text="● 0", font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#86EFAC", fg_color="#112A1D", corner_radius=6, padx=7, pady=2,
        )
        self.lbl_count_running.pack(side="left", padx=(0, 5))
        self.lbl_count_trans = ctk.CTkLabel(
            status_summary, text="● 0", font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#FCD34D", fg_color="#2A210F", corner_radius=6, padx=7, pady=2,
        )
        self.lbl_count_trans.pack(side="left", padx=(0, 5))
        self.lbl_count_offline = ctk.CTkLabel(
            status_summary, text="● 0", font=ctk.CTkFont(size=11, weight="bold"),
            text_color=TEXT_SOFT, fg_color=BG_CARD, corner_radius=6, padx=7, pady=2,
        )
        self.lbl_count_offline.pack(side="left")

        head = ctk.CTkFrame(side, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(6, 6))
        ctk.CTkLabel(head, text="INSTANCES", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_MUTED).pack(side="left")
        ctk.CTkButton(
            head, text="+ New", width=90, height=28, corner_radius=9,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=lambda: ServerDialog(self, None),
        ).pack(side="right")

        # Recherche + Filtres (Type, État, Version) — toujours trié par nom
        search_row = ctk.CTkFrame(side, fg_color="transparent")
        search_row.pack(fill="x", padx=14, pady=(0, 5))
        self.e_inst_search = ctk.CTkEntry(
            search_row, height=28, fg_color=BG_INPUT, border_color=BORDER,
            font=ctk.CTkFont(size=11), placeholder_text="Search name…",
        )
        self.e_inst_search.pack(fill="x")
        self.e_inst_search.bind("<KeyRelease>", lambda _e: self.render_server_list(rebuild=True))

        filter_row = ctk.CTkFrame(side, fg_color="transparent")
        filter_row.pack(fill="x", padx=14, pady=(0, 8))
        filter_row.grid_columnconfigure((0, 1, 2), weight=1, uniform="flt")

        self.cb_filter_type = ctk.CTkComboBox(
            filter_row, values=["Type: All"], height=26,
            fg_color=BG_CARD, border_color=BORDER, button_color=BORDER,
            font=ctk.CTkFont(size=10),
            command=lambda _v: self.render_server_list(rebuild=True),
        )
        self.cb_filter_type.set("Type: All")
        self.cb_filter_type.grid(row=0, column=0, sticky="ew", padx=(0, 3))

        self.cb_filter_status = ctk.CTkComboBox(
            filter_row, values=["Status: All", "Running", "Start/Stop", "Offline"], height=26,
            fg_color=BG_CARD, border_color=BORDER, button_color=BORDER,
            font=ctk.CTkFont(size=10),
            command=lambda _v: self.render_server_list(rebuild=True),
        )
        self.cb_filter_status.set("Status: All")
        self.cb_filter_status.grid(row=0, column=1, sticky="ew", padx=2)

        self.cb_filter_version = ctk.CTkComboBox(
            filter_row, values=["Ver: All"], height=26,
            fg_color=BG_CARD, border_color=BORDER, button_color=BORDER,
            font=ctk.CTkFont(size=10),
            command=lambda _v: self.render_server_list(rebuild=True),
        )
        self.cb_filter_version.set("Ver: All")
        self.cb_filter_version.grid(row=0, column=2, sticky="ew", padx=(3, 0))

        self.list_frame = ctk.CTkScrollableFrame(side, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        foot = ctk.CTkFrame(side, fg_color="transparent")
        foot.pack(fill="x", padx=14, pady=(0, 14))
        row2 = ctk.CTkFrame(foot, fg_color="transparent")
        row2.pack(fill="x", pady=(0, 8))
        row2.grid_columnconfigure((0, 1), weight=1)
        self.btn_edit = ctk.CTkButton(
            row2, text="Edit", height=34, fg_color=BG_CARD, hover_color=BORDER,
            command=self._edit_selected,
        )
        self.btn_edit.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.btn_remove = ctk.CTkButton(
            row2, text="Delete", height=34, fg_color="#2A161A", hover_color=RED_HOVER,
            text_color="#FCA5A5", command=self._remove_selected,
        )
        self.btn_remove.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        ctk.CTkButton(
            foot, text="Settings", height=34, fg_color="transparent", hover_color=BG_CARD,
            border_width=1, border_color=BORDER, text_color=TEXT_SOFT,
            command=lambda: SettingsDialog(self),
        ).pack(fill="x")

        # Main workspace
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=(6, 12), pady=12)
        main.grid_rowconfigure(2, weight=1)
        main.grid_columnconfigure(0, weight=1)

        # Header + badges Type / Version + status badge + IP/uptime (grid pour ne jamais écraser le badge)
        header = ctk.CTkFrame(main, fg_color=BG_PANEL, corner_radius=16, border_width=1, border_color=BORDER)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        header.grid_columnconfigure(1, weight=1)

        self.btn_open_sidebar = ctk.CTkButton(
            header, text="▶", width=32, height=32, corner_radius=8,
            fg_color=BG_CARD, hover_color=BORDER, text_color=TEXT_SOFT,
            command=self._toggle_sidebar,
        )
        # Masqué tant que la barre latérale est ouverte

        info_col = ctk.CTkFrame(header, fg_color="transparent")
        info_col.grid(row=0, column=1, sticky="ew", padx=(18, 10), pady=14)
        info_col.grid_columnconfigure(0, weight=1)

        title_row = ctk.CTkFrame(info_col, fg_color="transparent")
        title_row.pack(anchor="w")
        self.lbl_title = ctk.CTkLabel(
            title_row, text="No server selected",
            font=ctk.CTkFont(size=20, weight="bold"), text_color=TEXT, anchor="w",
        )
        self.lbl_title.pack(side="left")

        self.badge_type = ctk.CTkLabel(
            title_row, text="", font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#93C5FD", fg_color="#172554", corner_radius=6, padx=8, pady=2,
        )
        self.badge_version = ctk.CTkLabel(
            title_row, text="", font=ctk.CTkFont(size=11, weight="bold"),
            text_color=TEXT_SOFT, fg_color=BG_CARD, corner_radius=6, padx=8, pady=2,
        )

        self.lbl_meta = ctk.CTkLabel(
            info_col, text="Select an instance or click “+ New”.",
            font=ctk.CTkFont(size=12), text_color=TEXT_MUTED, anchor="w",
        )
        self.lbl_meta.pack(fill="x", anchor="w", pady=(3, 0))

        status_col = ctk.CTkFrame(header, fg_color="transparent")
        status_col.grid(row=0, column=2, sticky="e", padx=(6, 18), pady=12)
        self.status_badge = ctk.CTkFrame(status_col, fg_color=BG_CARD, corner_radius=999, border_width=1, border_color=BORDER)
        self.status_badge.pack(anchor="e")
        self.status_dot = ctk.CTkLabel(self.status_badge, text="●", font=ctk.CTkFont(size=14), text_color=TEXT_MUTED)
        self.status_dot.pack(side="left", padx=(14, 6), pady=6)
        self.status_text = ctk.CTkLabel(
            self.status_badge, text="OFFLINE", font=ctk.CTkFont(size=11, weight="bold"), text_color=TEXT_SOFT,
        )
        self.status_text.pack(side="left", padx=(0, 14), pady=6)
        self.lbl_uptime = ctk.CTkLabel(status_col, text="", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED)
        self.lbl_uptime.pack(anchor="e", pady=(2, 0))

        # Action bar
        actions = ctk.CTkFrame(main, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        self.btn_start = ctk.CTkButton(
            actions, text="▶  Start", width=106, height=36,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._start_selected,
        )
        self.btn_start.pack(side="left", padx=(0, 6))
        self.btn_restart = ctk.CTkButton(
            actions, text="↻  Restart", width=102, height=36,
            fg_color=BG_CARD, hover_color=BORDER, command=self._restart_selected,
        )
        self.btn_restart.pack(side="left", padx=(0, 6))
        self.btn_stop = ctk.CTkButton(
            actions, text="■  Stop", width=84, height=36,
            fg_color=BG_CARD, hover_color=BORDER, command=self._stop_selected,
        )
        self.btn_stop.pack(side="left", padx=(0, 6))
        self.btn_kill = ctk.CTkButton(
            actions, text="Kill", width=66, height=36,
            fg_color="#2A161A", hover_color=RED_HOVER, text_color="#FCA5A5", command=self._kill_selected,
        )
        self.btn_kill.pack(side="left", padx=(0, 6))

        self.btn_folder = ctk.CTkButton(
            actions, text="Open folder", width=112, height=36,
            fg_color=BG_CARD, hover_color=BORDER, command=self._open_folder,
        )
        self.btn_folder.pack(side="right")

        self.btn_copy_ip = ctk.CTkButton(
            actions, text="Copy IP", width=98, height=36,
            fg_color=BG_CARD, hover_color=BORDER, command=self._copy_ip_selected,
        )
        self.btn_copy_ip.pack(side="right", padx=(0, 6))

        # Console + log toolbar
        con_wrap = ctk.CTkFrame(main, fg_color=BG_PANEL, corner_radius=16, border_width=1, border_color=BORDER)
        con_wrap.grid(row=2, column=0, sticky="nsew", pady=(0, 10))
        con_wrap.grid_rowconfigure(1, weight=1)
        con_wrap.grid_columnconfigure(0, weight=1)

        log_bar = ctk.CTkFrame(con_wrap, fg_color="transparent")
        log_bar.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))

        log_top = ctk.CTkFrame(log_bar, fg_color="transparent")
        log_top.pack(fill="x", pady=(0, 5))

        self.seg_filter = ctk.CTkSegmentedButton(
            log_top, values=["ALL", "INFO", "WARN", "ERROR"],
            fg_color=BG_CARD, selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
            unselected_color=BG_CARD, unselected_hover_color=BORDER, height=28,
            font=ctk.CTkFont(size=11),
            command=self._on_filter_change,
        )
        self.seg_filter.set("ALL")
        self.seg_filter.pack(side="left", padx=(0, 8))

        # Compteurs WARN / ERROR
        self.lbl_warn_count = ctk.CTkLabel(
            log_top, text="⚠ 0", font=ctk.CTkFont(size=11, weight="bold"),
            text_color=AMBER, fg_color="#2A210F", corner_radius=6, padx=7, pady=2,
        )
        self.lbl_warn_count.pack(side="left", padx=(0, 4))
        self.lbl_error_count = ctk.CTkLabel(
            log_top, text="✖ 0", font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#F87171", fg_color="#2A161A", corner_radius=6, padx=7, pady=2,
        )
        self.lbl_error_count.pack(side="left")

        ctk.CTkButton(
            log_top, text="Clear", width=58, height=28, fg_color="transparent",
            hover_color=BG_CARD, border_width=1, border_color=BORDER, text_color=TEXT_SOFT,
            font=ctk.CTkFont(size=11), command=self._clear_console,
        ).pack(side="right", padx=(0, 2))
        ctk.CTkButton(
            log_top, text="Export", width=62, height=28, fg_color=BG_CARD,
            hover_color=BORDER, font=ctk.CTkFont(size=11), command=self._export_logs,
        ).pack(side="right", padx=(0, 6))

        log_bottom = ctk.CTkFrame(log_bar, fg_color="transparent")
        log_bottom.pack(fill="x")

        self.e_search = ctk.CTkEntry(
            log_bottom, height=28, fg_color=BG_INPUT, border_color=BORDER,
            font=ctk.CTkFont(size=12),
            placeholder_text="Filter logs (Ctrl+F)…",
        )
        self.e_search.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.e_search.bind("<KeyRelease>", self._on_search_change)

        self.btn_dupes = ctk.CTkButton(
            log_bottom, text="Dupes: HIDE", width=98, height=28, fg_color=BG_CARD,
            hover_color=BORDER, font=ctk.CTkFont(size=11), command=self._toggle_dupes,
        )
        self.btn_dupes.pack(side="right", padx=(0, 0))
        self.btn_autoscroll = ctk.CTkButton(
            log_bottom, text="Auto-scroll: ON", width=112, height=28, fg_color=BG_CARD,
            hover_color=BORDER, font=ctk.CTkFont(size=11), command=self._toggle_autoscroll,
        )
        self.btn_autoscroll.pack(side="right", padx=(0, 6))

        self.console = ctk.CTkTextbox(
            con_wrap, fg_color="#0A0E17", text_color="#DCE7F7",
            font=ctk.CTkFont(family="Consolas", size=12), corner_radius=12, wrap="word",
        )
        self.console.grid(row=1, column=0, sticky="nsew", padx=10, pady=(4, 10))
        self.console.configure(state="disabled")
        self.console.tag_config("warn", foreground=AMBER)
        self.console.tag_config("error", foreground="#F87171")
        self.console.tag_config("sys", foreground="#60A5FA")
        self.console.tag_config("ok", foreground="#4ADE80")

        # Command bar + quick chips
        cmd_wrap = ctk.CTkFrame(main, fg_color="transparent")
        cmd_wrap.grid(row=3, column=0, sticky="ew")
        cmd_row = ctk.CTkFrame(cmd_wrap, fg_color="transparent")
        cmd_row.pack(fill="x")
        self.e_cmd = ctk.CTkEntry(
            cmd_row, height=38, fg_color=BG_PANEL, border_color=BORDER,
            placeholder_text="Console command (↑/↓ history, Enter to send)…",
        )
        self.e_cmd.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.e_cmd.bind("<Return>", lambda _e: self._send_command())
        self.e_cmd.bind("<Up>", self._history_up)
        self.e_cmd.bind("<Down>", self._history_down)
        self.btn_send = ctk.CTkButton(
            cmd_row, text="Send", width=104, height=38,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._send_command,
        )
        self.btn_send.pack(side="right")

        chips = ctk.CTkFrame(cmd_wrap, fg_color="transparent")
        chips.pack(fill="x", pady=(6, 0))
        ctk.CTkLabel(chips, text="Quick:", font=ctk.CTkFont(size=11), text_color=TEXT_MUTED).pack(side="left", padx=(0, 6))
        for qcmd in ["list", "tps", "plugins", "save-all", "whitelist list", "version", "help"]:
            ctk.CTkButton(
                chips, text=qcmd, width=0, height=24, font=ctk.CTkFont(size=11),
                fg_color=BG_PANEL, hover_color=BG_CARD, border_width=1, border_color=BORDER,
                text_color=TEXT_SOFT, command=lambda c=qcmd: self._send_command(c),
            ).pack(side="left", padx=(0, 6))

    # ---- Sidebar filtering (always sorted by name) & rendering ----

    def refresh_sidebar_filter_values(self) -> None:
        if not hasattr(self, "cb_filter_type"):
            return
        cur_type = self.cb_filter_type.get()
        cur_ver = self.cb_filter_version.get()

        types = sorted({(s.get("type") or "").strip() for s in self.servers if (s.get("type") or "").strip()})
        type_vals = ["Type: All"] + types
        self.cb_filter_type.configure(values=type_vals)
        self.cb_filter_type.set(cur_type if cur_type in type_vals else "Type: All")

        versions = sorted(
            {(s.get("version") or "").strip() for s in self.servers if (s.get("version") or "").strip()},
            key=lambda v: parse_version_tuple(v) or (0,),
            reverse=True,
        )
        ver_vals = ["Ver: All"] + versions
        self.cb_filter_version.configure(values=ver_vals)
        self.cb_filter_version.set(cur_ver if cur_ver in ver_vals else "Ver: All")

    def _filtered_sorted_indices(self) -> list[int]:
        q = self.e_inst_search.get().strip().lower() if hasattr(self, "e_inst_search") else ""
        flt_type = self.cb_filter_type.get() if hasattr(self, "cb_filter_type") else "Type: All"
        flt_status = self.cb_filter_status.get() if hasattr(self, "cb_filter_status") else "Status: All"
        flt_ver = self.cb_filter_version.get() if hasattr(self, "cb_filter_version") else "Ver: All"

        indices: list[int] = []
        for i, s in enumerate(self.servers):
            name = s.get("name", "")
            stype = s.get("type", "")
            sver = s.get("version", "")
            if q and q not in name.lower() and q not in stype.lower() and q not in sver.lower():
                continue
            if flt_type != "Type: All" and stype != flt_type:
                continue
            if flt_ver != "Ver: All" and sver != flt_ver:
                continue
            if flt_status != "Status: All":
                st = self._get_rt(i).state
                if flt_status == "Running" and st != "online":
                    continue
                if flt_status == "Start/Stop" and st not in {"starting", "stopping"}:
                    continue
                if flt_status == "Offline" and st not in {"stopped", "error"}:
                    continue
            indices.append(i)

        # Toujours trier par nom
        indices.sort(key=lambda i: self.servers[i].get("name", "").lower())
        return indices

    def render_server_list(self, rebuild: bool = True) -> None:
        order = self._filtered_sorted_indices()
        if rebuild or order != self._rendered_order:
            for w in self.list_frame.winfo_children():
                w.destroy()
            self._server_cards.clear()
            self._rendered_order = list(order)

            if not order:
                msg = "No instances yet.\nClick “+ New”." if not self.servers else "No matching servers."
                ctk.CTkLabel(
                    self.list_frame, text=msg,
                    text_color=TEXT_MUTED, font=ctk.CTkFont(size=12), justify="center",
                ).pack(pady=40)
                return

            for idx in order:
                srv = self.servers[idx]
                card = ctk.CTkFrame(
                    self.list_frame,
                    fg_color=BG_CARD,
                    border_width=1,
                    border_color=BORDER,
                    corner_radius=12,
                    cursor="hand2",
                )
                card.pack(fill="x", padx=4, pady=4)

                top = ctk.CTkFrame(card, fg_color="transparent")
                top.pack(fill="x", padx=12, pady=(9, 0))
                name_lbl = ctk.CTkLabel(
                    top, text=srv.get("name", "Server"),
                    font=ctk.CTkFont(size=13, weight="bold"), text_color=TEXT, anchor="w",
                )
                name_lbl.pack(side="left")
                dot_lbl = ctk.CTkLabel(top, text="●", font=ctk.CTkFont(size=11), text_color=GREEN)
                dot_lbl.pack(side="right")
                dot_lbl.pack_forget()

                meta_lbl = ctk.CTkLabel(
                    card, text="", font=ctk.CTkFont(size=11), text_color=TEXT_SOFT, anchor="w",
                )
                meta_lbl.pack(anchor="w", padx=12, pady=(1, 9))

                stats_row = ctk.CTkFrame(card, fg_color="transparent")
                cpu_lbl = ctk.CTkLabel(stats_row, text="", font=ctk.CTkFont(size=10, weight="bold"))
                cpu_lbl.pack(side="left")
                sep_lbl = ctk.CTkLabel(stats_row, text="  ·  ", font=ctk.CTkFont(size=10), text_color=TEXT_MUTED)
                sep_lbl.pack(side="left")
                ram_lbl = ctk.CTkLabel(stats_row, text="", font=ctk.CTkFont(size=10, weight="bold"))
                ram_lbl.pack(side="left")

                self._server_cards[idx] = {
                    "card": card,
                    "top": top,
                    "name": name_lbl,
                    "dot": dot_lbl,
                    "meta": meta_lbl,
                    "stats_row": stats_row,
                    "cpu": cpu_lbl,
                    "sep": sep_lbl,
                    "ram": ram_lbl,
                }

                for w in [card, top, name_lbl, meta_lbl, stats_row, cpu_lbl, sep_lbl, ram_lbl]:
                    w.bind("<Button-1>", lambda _e, i=idx: self._select(i))
                    w.bind("<Double-Button-1>", lambda _e, i=idx: self._double_click_server(i))
                    w.bind("<Button-3>", lambda e, i=idx: self._show_context_menu(e, i))

        for idx in order:
            widgets = self._server_cards.get(idx)
            if not widgets:
                continue
            srv = self.servers[idx]
            rt = self._get_rt(idx)
            active = idx == self.selected_index
            is_this_running = rt.is_running()

            widgets["card"].configure(
                fg_color="#1D2B47" if active else BG_CARD,
                border_color=ACCENT if active else BORDER,
            )
            widgets["name"].configure(text=srv.get("name", "Server"))

            if is_this_running:
                dot_color = GREEN if rt.state == "online" else AMBER
                widgets["dot"].configure(text_color=dot_color)
                widgets["dot"].pack(side="right")
            elif rt.state == "error":
                widgets["dot"].configure(text_color=RED)
                widgets["dot"].pack(side="right")
            else:
                widgets["dot"].pack_forget()

            resolved = resolve_from_script(srv.get("path", ""))
            size_txt = self.folder_sizes.get(resolved, "…")
            port_txt = str(get_server_port(srv))
            meta_parts = [x for x in [srv.get("type", ""), srv.get("version", ""), port_txt, size_txt] if x]
            widgets["meta"].configure(text=" · ".join(meta_parts))

            if is_this_running:
                widgets["meta"].pack_configure(pady=(1, 2))
                if psutil is not None:
                    widgets["cpu"].configure(text=f"CPU {rt.cpu_pct:.0f}%", text_color=metric_color(rt.cpu_pct))
                    widgets["sep"].pack(side="left")
                    widgets["ram"].configure(text=f"RAM {rt.ram_pct:.0f}%", text_color=metric_color(rt.ram_pct))
                    widgets["ram"].pack(side="left")
                else:
                    widgets["cpu"].configure(
                        text="ONLINE" if rt.state == "online" else rt.state.upper(),
                        text_color="#86EFAC" if rt.state == "online" else "#FCD34D",
                    )
                    widgets["sep"].pack_forget()
                    widgets["ram"].pack_forget()
                widgets["stats_row"].pack(anchor="w", padx=12, pady=(0, 8))
            else:
                widgets["stats_row"].pack_forget()
                widgets["meta"].pack_configure(pady=(1, 9))

    def _select(self, idx: int) -> None:
        self.selected_index = idx
        rt = self._get_rt(idx)
        self.seg_filter.set(rt.log_filter)
        self.e_search.delete(0, "end")
        if rt.search_query:
            self.e_search.insert(0, rt.search_query)
        self.btn_autoscroll.configure(text=f"Auto-scroll: {'ON' if rt.auto_scroll else 'OFF'}")
        self.btn_dupes.configure(text=f"Dupes: {'HIDE' if rt.group_duplicates else 'SHOW'}")
        self.render_server_list(rebuild=False)
        self.sync_ui()
        self._rebuild_console_view()

    def _double_click_server(self, idx: int) -> None:
        self._select(idx)
        if not self._get_rt(idx).is_running():
            self._start_index(idx)

    def _show_context_menu(self, event, idx: int) -> None:
        self._select(idx)
        srv = self.servers[idx]
        rt = self._get_rt(idx)
        run = rt.is_running()
        state = rt.state
        menu = tk.Menu(self, tearoff=0, bg=BG_CARD, fg=TEXT, activebackground=ACCENT, activeforeground=TEXT, bd=0)

        # Action principale dynamique selon l'état
        if state == "stopping":
            menu.add_command(label="Force Stop", command=lambda: self._kill_index(idx))
        elif run:
            menu.add_command(label="Stop", command=lambda: self._stop_index(idx))
        else:
            menu.add_command(label="Start", command=lambda: self._start_index(idx))

        # Afficher "Edit" uniquement lorsque l'option est disponible (serveur arrêté)
        if not run:
            menu.add_command(label="Edit", command=self._edit_selected)

        menu.add_command(label="Clone", command=lambda: self._clone_server(idx))
        menu.add_separator()
        menu.add_command(label=f"Copy IP (127.0.0.1:{get_server_port(srv)})", command=lambda: self._copy_ip_index(idx))
        menu.add_command(label="Open folder", command=self._open_folder)
        menu.add_command(label="Copy path", command=lambda: self._copy_path(srv.get("path", "")))
        if not run:
            menu.add_separator()
            menu.add_command(label="Delete…", command=self._remove_selected)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _clone_server(self, idx: int) -> None:
        src = json.loads(json.dumps(self.servers[idx]))
        src["name"] = src.get("name", "Server") + "_copy"
        src["path"] = ""
        ServerDialog(self, edit_index=None, clone_from=src)

    def _copy_ip_selected(self) -> None:
        if self.selected_index is not None:
            self._copy_ip_index(self.selected_index)

    def _copy_ip_index(self, idx: int) -> None:
        port = get_server_port(self.servers[idx])
        addr = f"127.0.0.1:{port}"
        self.clipboard_clear()
        self.clipboard_append(addr)
        self.log_for_server(idx, f"[SYS] IP copied: {addr}\n", "sys")

    def _copy_path(self, raw_path: str) -> None:
        path = resolve_from_script(raw_path)
        self.clipboard_clear()
        self.clipboard_append(path)
        if self.selected_index is not None:
            self.log_for_server(self.selected_index, f"[SYS] Path copied: {path}\n", "sys")

    # ---- UI sync & states ----

    def sync_ui(self) -> None:
        n_run = 0
        n_trans = 0
        n_off = 0
        for i in range(len(self.servers)):
            st = self._get_rt(i).state
            if st == "online":
                n_run += 1
            elif st in {"starting", "stopping"}:
                n_trans += 1
            else:
                n_off += 1

        self.lbl_count_running.configure(text=f"● {n_run} Running")
        self.lbl_count_trans.configure(text=f"● {n_trans} Start/Stop")
        self.lbl_count_offline.configure(text=f"● {n_off} Offline")

        has = self.selected_index is not None and 0 <= self.selected_index < len(self.servers)
        if has:
            s = self.servers[self.selected_index]
            rt = self._get_rt(self.selected_index)
            run = rt.is_running()
            state = rt.state
            port = get_server_port(s)
            self.lbl_title.configure(text=s.get("name", "Server"))
            stype = (s.get("type") or "").strip()
            sver = (s.get("version") or "").strip()
            if stype:
                self.badge_type.configure(text=stype)
                self.badge_type.pack(side="left", padx=(10, 0))
            else:
                self.badge_type.pack_forget()
            if sver:
                self.badge_version.configure(text=sver)
                self.badge_version.pack(side="left", padx=(6, 0))
            else:
                self.badge_version.pack_forget()

            min_h = format_mb_human(parse_ram_to_mb(s.get("min_ram", "2G")))
            max_h = format_mb_human(parse_ram_to_mb(s.get("max_ram", "4G")))
            raw_path = s.get("path", "")
            short_path = raw_path if len(raw_path) <= 46 else "…" + raw_path[-45:]
            self.lbl_meta.configure(text=f"IP: 127.0.0.1:{port}  ·  RAM: {min_h} / {max_h}  ·  {short_path}")
        else:
            rt = None
            run = False
            state = "stopped"
            self.lbl_title.configure(text="No server selected")
            self.badge_type.pack_forget()
            self.badge_version.pack_forget()
            self.lbl_meta.configure(text="Select an instance or click “+ New”.")

        self._update_log_counters()

        if state == "online":
            self.status_badge.configure(fg_color="#112A1D", border_color=GREEN)
            self.status_dot.configure(text_color=GREEN)
            self.status_text.configure(text="ONLINE", text_color="#86EFAC")
        elif state == "starting":
            self.status_badge.configure(fg_color="#2A210F", border_color=AMBER)
            self.status_dot.configure(text_color=AMBER)
            self.status_text.configure(text="STARTING…", text_color="#FCD34D")
        elif state == "stopping":
            self.status_badge.configure(fg_color="#2A210F", border_color=AMBER)
            self.status_dot.configure(text_color=AMBER)
            self.status_text.configure(text="STOPPING…", text_color="#FCD34D")
        elif state == "error":
            self.status_badge.configure(fg_color="#2A161A", border_color=RED)
            self.status_dot.configure(text_color=RED)
            self.status_text.configure(text="ERROR", text_color="#FCA5A5")
        else:
            self.status_badge.configure(fg_color=BG_CARD, border_color=BORDER)
            self.status_dot.configure(text_color=TEXT_MUTED)
            self.status_text.configure(text="OFFLINE", text_color=TEXT_SOFT)

        if run and rt and rt.started_at is not None:
            self.lbl_uptime.configure(text=f"Uptime: {format_uptime(time.time() - rt.started_at)}")
        else:
            self.lbl_uptime.configure(text="")

        self.btn_edit.configure(state="normal" if (has and not run) else "disabled")
        self.btn_remove.configure(state="normal" if (has and not run) else "disabled")
        self.btn_folder.configure(state="normal" if has else "disabled")
        self.btn_copy_ip.configure(state="normal" if has else "disabled")
        self.btn_start.configure(state="normal" if (has and not run) else "disabled")
        self.btn_restart.configure(state="normal" if run else "disabled")
        self.btn_stop.configure(state="normal" if run else "disabled")
        self.btn_kill.configure(state="normal" if run else "disabled")
        self.btn_send.configure(state="normal" if run else "disabled")

    def _edit_selected(self) -> None:
        if self.selected_index is not None:
            ServerDialog(self, self.selected_index)

    def _remove_selected(self) -> None:
        if self.selected_index is None:
            return
        idx = self.selected_index
        if self._get_rt(idx).is_running():
            return
        srv = self.servers[idx]

        def on_confirm(delete_folder: bool) -> None:
            srv_path = resolve_from_script(srv.get("path", ""))
            if delete_folder and os.path.isdir(srv_path):
                try:
                    shutil.rmtree(srv_path)
                except Exception as exc:
                    AppNoticeDialog(self, "Delete Error", f"Could not delete folder:\n{exc}", accent=RED)
                    return
            # Re-index runtimes safely after deletion
            del self.servers[idx]
            new_runtimes: dict[int, ServerRuntime] = {}
            for old_i, rt in self.runtimes.items():
                if old_i < idx:
                    new_runtimes[old_i] = rt
                elif old_i > idx:
                    new_runtimes[old_i - 1] = rt
            self.runtimes = new_runtimes
            self.selected_index = None
            self._save_servers()
            self.refresh_folder_sizes()
            self.refresh_sidebar_filter_values()
            self.render_server_list(rebuild=True)
            self.sync_ui()
            self._rebuild_console_view()

        DeleteServerDialog(self, srv, on_confirm)

    # ---- Start / stop / restart ----

    def _check_before_start(self, idx: int) -> tuple[str, str]:
        srv = self.servers[idx]
        srv_dir = resolve_from_script(srv.get("path", ""))
        if not os.path.isdir(srv_dir):
            return "error", f"Folder not found:\n{srv_dir}"
        jar_path = os.path.join(srv_dir, srv.get("jar", "server.jar"))
        if not os.path.isfile(jar_path):
            return "error", f"JAR file not found:\n{jar_path}"

        # Port conflict check against other running servers
        my_port = get_server_port(srv)
        for other_idx in self._running_indices():
            if other_idx == idx:
                continue
            other_srv = self.servers[other_idx]
            if get_server_port(other_srv) == my_port:
                return (
                    "warning",
                    f"Port conflict detected: port {my_port} is already used by the running server “{other_srv.get('name')}”.\n\n"
                    "Start anyway? (It will likely fail to bind.)",
                )

        min_mb = parse_ram_to_mb(srv.get("min_ram", "2G"))
        max_mb = parse_ram_to_mb(srv.get("max_ram", "4G"))
        total_mb, used_mb = get_system_memory_mb()
        free_mb = max(0, total_mb - used_mb)

        if used_mb + min_mb > total_mb:
            return (
                "error",
                f"Not enough RAM: {format_mb_human(used_mb)} used out of {format_mb_human(total_mb)} "
                f"({format_mb_human(free_mb)} free).\nCannot allocate minimum {format_mb_human(min_mb)}.",
            )
        if used_mb + max_mb > total_mb:
            return (
                "warning",
                f"Warning: {format_mb_human(used_mb)} used out of {format_mb_human(total_mb)}.\n"
                f"Minimum ({format_mb_human(min_mb)}) fits, but maximum ({format_mb_human(max_mb)}) may exhaust RAM.\n\n"
                "Start anyway?",
            )
        return "ok", ""

    def _start_selected(self) -> None:
        if self.selected_index is not None:
            self._start_index(self.selected_index)

    def _start_index(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.servers):
            return
        if self._get_rt(idx).is_running():
            return
        level, msg = self._check_before_start(idx)
        if level == "error":
            AppNoticeDialog(self, "Cannot Start", msg, accent=RED)
            return
        if level == "warning":
            AppConfirmDialog(
                self,
                title="Start Warning",
                message=msg,
                confirm_text="Start Anyway",
                confirm_color=AMBER,
                confirm_hover="#D97706",
                on_confirm=lambda: self._do_launch(idx),
            )
            return
        self._do_launch(idx)

    def _do_launch(self, idx: int) -> None:
        srv = self.servers[idx]
        rt = self._get_rt(idx)
        srv_dir = resolve_from_script(srv.get("path", ""))
        java_exe = srv.get("java_path") or "java"
        min_ram = srv.get("min_ram", "2G")
        max_ram = srv.get("max_ram", "4G")
        extra = (srv.get("java_extra") or "").strip()
        jar = srv.get("jar", "server.jar")

        args = [java_exe, f"-Xms{min_ram}", f"-Xmx{max_ram}"]
        if extra:
            args.extend(extra.split())
        args.extend(["-jar", jar, "nogui"])

        rt.logs.clear()
        if self.selected_index == idx:
            self._rebuild_console_view()
        self.log_for_server(idx, f"[SYS] Starting {srv.get('name')} on port {get_server_port(srv)}…\n", "sys")
        self.log_for_server(idx, f"[SYS] {' '.join(args)}\n\n", "sys")

        try:
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            env = os.environ.copy()
            env["NO_COLOR"] = "1"
            rt.process = subprocess.Popen(
                args,
                cwd=srv_dir,
                shell=False,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=flags,
            )
        except Exception as exc:
            rt.state = "error"
            self.log_for_server(idx, f"[ERROR] Failed to launch: {exc}\n", "error")
            play_ui_sound("error", self.settings.get("enable_sounds", True), self.settings.get("sounds"))
            self.render_server_list(rebuild=False)
            self.sync_ui()
            return

        rt.ps_proc = None
        rt.state = "starting"
        rt.started_at = time.time()
        self.render_server_list(rebuild=False)
        self.sync_ui()
        threading.Thread(target=self._reader_thread, args=(idx, rt.process), daemon=True).start()

    def _reader_thread(self, idx: int, proc: subprocess.Popen) -> None:
        rt = self._get_rt(idx)
        exit_code = 0
        try:
            assert proc.stdout is not None
            for raw_line in iter(proc.stdout.readline, ""):
                line = strip_ansi(raw_line)
                tag = ""
                if "ERROR" in line or "Exception" in line or "FATAL" in line:
                    tag = "error"
                elif "WARN" in line:
                    tag = "warn"
                elif "Done (" in line and "For help" in line:
                    tag = "ok"
                    rt.log_queue.put(("__EVENT_READY__", "sys"))
                rt.log_queue.put((line, tag))
        finally:
            exit_code = proc.wait()
            rt.log_queue.put((f"__EVENT_EXIT__{exit_code}", "sys"))

    def _restart_selected(self) -> None:
        if self.selected_index is None:
            return
        idx = self.selected_index
        rt = self._get_rt(idx)
        if not rt.is_running():
            return
        rt.pending_restart = True
        self._stop_index(idx)

    def _stop_selected(self) -> None:
        if self.selected_index is not None:
            self._stop_index(self.selected_index)

    def _stop_index(self, idx: int) -> None:
        rt = self._get_rt(idx)
        if rt.is_running() and rt.process and rt.process.stdin:
            try:
                rt.process.stdin.write("stop\n")
                rt.process.stdin.flush()
                rt.state = "stopping"
                self.log_for_server(idx, "[SYS] Graceful stop requested ('stop').\n", "sys")
                self.render_server_list(rebuild=False)
                if self.selected_index == idx:
                    self.sync_ui()
            except Exception as exc:
                self.log_for_server(idx, f"[ERROR] Failed to send stop command: {exc}\n", "error")

    def _kill_selected(self) -> None:
        if self.selected_index is not None:
            self._kill_index(self.selected_index)

    def _kill_index(self, idx: int) -> None:
        rt = self._get_rt(idx)
        if not rt.is_running() or not rt.process:
            return
        pid = rt.process.pid
        if sys.platform == "win32":
            subprocess.call(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            rt.process.kill()
        rt.process = None
        rt.ps_proc = None
        rt.state = "stopped"
        rt.started_at = None
        rt.pending_restart = False
        rt.cpu_pct = 0.0
        rt.ram_pct = 0.0
        self.log_for_server(idx, "[ERROR] Process force-killed.\n", "error")
        play_ui_sound("stop", self.settings.get("enable_sounds", True), self.settings.get("sounds"))
        self.refresh_folder_sizes()
        self.render_server_list(rebuild=False)
        if self.selected_index == idx:
            self.sync_ui()

    # ---- Commands & history (per server) ----

    def _send_command(self, forced_cmd: str | None = None) -> None:
        if self.selected_index is None:
            return
        idx = self.selected_index
        rt = self._get_rt(idx)
        cmd = (forced_cmd if forced_cmd is not None else self.e_cmd.get()).strip()
        if not cmd:
            return
        if forced_cmd is None:
            self.e_cmd.delete(0, "end")
        if not rt.cmd_history or rt.cmd_history[-1] != cmd:
            rt.cmd_history.append(cmd)
        rt.cmd_hist_pos = len(rt.cmd_history)

        if rt.is_running() and rt.process and rt.process.stdin:
            try:
                rt.process.stdin.write(cmd + "\n")
                rt.process.stdin.flush()
                self.log_for_server(idx, f"> {cmd}\n", "sys")
            except Exception as exc:
                self.log_for_server(idx, f"[ERROR] Could not send command: {exc}\n", "error")
        else:
            self.log_for_server(idx, "[WARN] Server is not currently online.\n", "warn")

    def _history_up(self, _e) -> None:
        if self.selected_index is None:
            return
        rt = self._get_rt(self.selected_index)
        if not rt.cmd_history:
            return
        rt.cmd_hist_pos = max(0, rt.cmd_hist_pos - 1)
        self.e_cmd.delete(0, "end")
        self.e_cmd.insert(0, rt.cmd_history[rt.cmd_hist_pos])

    def _history_down(self, _e) -> None:
        if self.selected_index is None:
            return
        rt = self._get_rt(self.selected_index)
        if not rt.cmd_history:
            return
        rt.cmd_hist_pos = min(len(rt.cmd_history), rt.cmd_hist_pos + 1)
        self.e_cmd.delete(0, "end")
        if rt.cmd_hist_pos < len(rt.cmd_history):
            self.e_cmd.insert(0, rt.cmd_history[rt.cmd_hist_pos])

    # ---- Logs, counters, duplicate collapsing & filters (per server) ----

    def _update_log_counters(self) -> None:
        if not hasattr(self, "lbl_warn_count"):
            return
        if self.selected_index is None:
            self.lbl_warn_count.configure(text="⚠ 0")
            self.lbl_error_count.configure(text="✖ 0")
            return
        rt = self._get_rt(self.selected_index)
        warns = sum(1 for _t, tag in rt.logs if tag == "warn")
        errors = sum(1 for _t, tag in rt.logs if tag == "error")
        self.lbl_warn_count.configure(text=f"⚠ {warns}")
        self.lbl_error_count.configure(text=f"✖ {errors}")

    def _line_matches_filter(self, rt: ServerRuntime, text: str, tag: str) -> bool:
        if rt.log_filter == "WARN" and tag != "warn":
            return False
        if rt.log_filter == "ERROR" and tag != "error":
            return False
        if rt.log_filter == "INFO" and tag in {"warn", "error"}:
            return False
        q = rt.search_query.strip().lower()
        if q and q not in text.lower():
            return False
        return True

    def _on_filter_change(self, val: str) -> None:
        if self.selected_index is not None:
            self._get_rt(self.selected_index).log_filter = val
            self._rebuild_console_view()

    def _on_search_change(self, _e) -> None:
        if self.selected_index is not None:
            self._get_rt(self.selected_index).search_query = self.e_search.get()
            self._rebuild_console_view()

    def _toggle_autoscroll(self) -> None:
        if self.selected_index is None:
            return
        rt = self._get_rt(self.selected_index)
        rt.auto_scroll = not rt.auto_scroll
        self.btn_autoscroll.configure(text=f"Auto-scroll: {'ON' if rt.auto_scroll else 'OFF'}")

    def _toggle_dupes(self) -> None:
        if self.selected_index is None:
            return
        rt = self._get_rt(self.selected_index)
        rt.group_duplicates = not rt.group_duplicates
        self.btn_dupes.configure(text=f"Dupes: {'HIDE' if rt.group_duplicates else 'SHOW'}")
        self._rebuild_console_view()

    def _clear_console(self) -> None:
        if self.selected_index is None:
            return
        self._get_rt(self.selected_index).logs.clear()
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")
        self._update_log_counters()

    def _collapse_consecutive_logs(self, entries: list[tuple[str, str]]) -> list[tuple[str, str, int]]:
        """Regroupe uniquement les doublons consécutifs en ignorant l'horodatage."""
        grouped: list[tuple[str, str, int]] = []
        last_norm = None
        for text, tag in entries:
            norm = normalize_log_message(text)
            if grouped and norm and norm == last_norm:
                prev_text, prev_tag, prev_count = grouped[-1]
                grouped[-1] = (prev_text, prev_tag, prev_count + 1)
            else:
                grouped.append((text, tag, 1))
                last_norm = norm
        return grouped

    def _rebuild_console_view(self) -> None:
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        if self.selected_index is not None:
            rt = self._get_rt(self.selected_index)
            filtered = [(t, tag) for t, tag in rt.logs if self._line_matches_filter(rt, t, tag)]
            if rt.group_duplicates:
                to_render = self._collapse_consecutive_logs(filtered)
            else:
                to_render = [(t, tag, 1) for t, tag in filtered]
            for text, tag, count in to_render:
                if count > 1:
                    if text.endswith("\n"):
                        display = f"{text[:-1]}  [x{count}]\n"
                    else:
                        display = f"{text}  [x{count}]"
                else:
                    display = text
                if tag:
                    self.console.insert("end", display, tag)
                else:
                    self.console.insert("end", display)
            if rt.auto_scroll:
                self.console.see("end")
        self.console.configure(state="disabled")
        self._update_log_counters()

    def log_for_server(self, idx: int, text: str, tag: str = "") -> None:
        rt = self._get_rt(idx)
        clean = strip_ansi(text)
        rt.logs.append((clean, tag))
        if len(rt.logs) > 4000:
            rt.logs = rt.logs[-3000:]
        if idx == self.selected_index:
            self._update_log_counters()
            if self._line_matches_filter(rt, clean, tag):
                if rt.group_duplicates:
                    self._rebuild_console_view()
                else:
                    self.console.configure(state="normal")
                    if tag:
                        self.console.insert("end", clean, tag)
                    else:
                        self.console.insert("end", clean)
                    if rt.auto_scroll:
                        self.console.see("end")
                    self.console.configure(state="disabled")

    def _export_logs(self) -> None:
        if self.selected_index is None:
            return
        rt = self._get_rt(self.selected_index)
        if not rt.logs:
            AppNoticeDialog(self, "Empty Logs", "No logs to export for this server.", accent=AMBER)
            return
        srv_name = self.servers[self.selected_index].get("name", "server")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            defaultextension=".log",
            initialfile=f"{srv_name}_{stamp}.log",
            filetypes=[("Log file", "*.log"), ("Text file", "*.txt")],
            parent=self,
        )
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            for text, _ in rt.logs:
                f.write(text)
        self.log_for_server(self.selected_index, f"[OK] Logs exported to {path}\n", "ok")

    def _open_folder(self) -> None:
        if self.selected_index is None:
            return
        path = resolve_from_script(self.servers[self.selected_index].get("path", ""))
        if not os.path.exists(path):
            AppNoticeDialog(self, "Folder Not Found", path, accent=RED)
            return
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    # ---- Polling loop across ALL servers ----

    def _poll_logs(self) -> None:
        ui_dirty = False
        for idx in range(len(self.servers)):
            rt = self._get_rt(idx)
            batch = []
            while len(batch) < 120:
                try:
                    batch.append(rt.log_queue.get_nowait())
                except queue.Empty:
                    break

            for text, tag in batch:
                if text == "__EVENT_READY__":
                    rt.state = "online"
                    play_ui_sound("ready", self.settings.get("enable_sounds", True), self.settings.get("sounds"))
                    ui_dirty = True
                    continue
                if text.startswith("__EVENT_EXIT__"):
                    code_str = text.replace("__EVENT_EXIT__", "", 1)
                    try:
                        code = int(code_str)
                    except ValueError:
                        code = 0
                    rt.process = None
                    rt.ps_proc = None
                    rt.started_at = None
                    rt.cpu_pct = 0.0
                    rt.ram_pct = 0.0
                    if code != 0 and rt.state != "stopping":
                        rt.state = "error"
                        self.log_for_server(idx, f"\n[ERROR] Server crashed / stopped with exit code {code}.\n", "error")
                        play_ui_sound("error", self.settings.get("enable_sounds", True), self.settings.get("sounds"))
                    else:
                        rt.state = "stopped"
                        self.log_for_server(idx, f"\n[SYS] Server stopped (exit code {code}).\n", "sys")
                        play_ui_sound("stop", self.settings.get("enable_sounds", True), self.settings.get("sounds"))
                    self.refresh_folder_sizes()
                    ui_dirty = True
                    if rt.pending_restart and not self._closing_app:
                        rt.pending_restart = False
                        self.after(400, lambda i=idx: self._start_index(i))
                    continue
                self.log_for_server(idx, text, tag)

            if rt.is_running():
                self._update_process_metrics(idx)
                ui_dirty = True

        if self._closing_app and not self._is_any_running():
            self.destroy()
            return

        if ui_dirty:
            self.render_server_list(rebuild=False)
            self.sync_ui()

        self.after(250 if self._is_any_running() else 600, self._poll_logs)

    def _on_close(self) -> None:
        running = self._running_indices()
        if not running:
            self.destroy()
            return
        names = [self.servers[i].get("name", f"Server {i + 1}") for i in running]

        def stop_all() -> None:
            self._closing_app = True
            for i in running:
                self._stop_index(i)

        def kill_all() -> None:
            self._closing_app = True
            for i in running:
                self._kill_index(i)
            self.destroy()

        CloseAppDialog(self, names, on_stop_all=stop_all, on_kill_all=kill_all)


if __name__ == "__main__":
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Sniper_TVmc.MCPocketManager.1.0")
        except Exception:
            pass
    # Main entry point for the MCPocketManager application.
    app = MCPocketManagerApp()
    app.mainloop()
