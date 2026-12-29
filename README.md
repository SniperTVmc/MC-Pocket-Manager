# 🎮 MC Pocket Manager

A lightweight desktop manager to launch, monitor, and configure multiple local Minecraft server instances (Paper, Purpur, Spigot, Fabric, Forge, NeoForge, Vanilla, and more).

## ✨ Features

MC Pocket Manager centralizes your servers in a dark, clean interface with:

* **Multi-instance management**: create, edit, clone, delete, search, and filter servers by type, status, and version.
* **Full lifecycle control**: `Start`, `Restart`, graceful `Stop` (`stop`), force `Kill`, and automatic port conflict detection.
* **Live console**: `INFO` / `WARN` / `ERROR` syntax highlighting, alert counters, log search (`Ctrl+F`), consecutive duplicate collapsing, auto-scroll, and `.log` export.
* **Instant configuration**: automatically updates `eula.txt`, `server.properties`, `bukkit.yml`, and `paper-global.yml` on save, with per-server Java version and RAM (`-Xms` / `-Xmx`) settings.
* **Adaptive layout**: collapsible sidebar (`◀` / `▶`) to give more space to the console, plus real-time CPU/RAM tracking (when `psutil` is installed).

## 📦 Requirements & Installation

* **OS**: Windows (recommended, native `taskkill` support and optional `winsound` notifications), macOS, or Linux.
* **Python**: 3.10+ recommended.
* **Java**: a JDK/JRE compatible with your target Minecraft versions (auto-detection from a Java folder is supported).

Install Python dependencies:

```bash
pip install customtkinter
```

Optional (for real-time CPU/RAM metrics in the instance list):

```bash
pip install psutil
```

## 🚀 Usage

1. Place `mc-pocket-manager-app-.py` in your working folder (along with `icon.ico` if you have one).
2. Run the application:

```bash
python mc-pocket-manager-app-.py
```

*(You can also use a `.bat` launcher or build a standalone `.exe` with PyInstaller for a direct launch without a console window.)*

3. Click **+ New** to add an instance (JAR, type, version, folder, Java, RAM, and Minecraft options).
4. Select a server on the left sidebar to start it, copy its IP (`127.0.0.1:<port>`), send commands (`↑`/`↓` history and quick chips), or collapse the sidebar.
5. `servers.json` and `settings.json` are automatically created next to the script.

### Windows example `.bat` launcher

```bat
@echo off
cd /d "%~dp0"
where pyw >nul 2>&1 && (start "" pyw "mc-pocket-manager-app.py" & exit /b)
where pythonw >nul 2>&1 && (start "" pythonw "mc-pocket-manager-app.py" & exit /b)
start "" python "mc-pocket-manager-app.py"
```

Then double-click the `.bat` to launch the app without a console window.
Otherwise, you can create a shortcut to the `.bat`, use `Win + R` and type `shell:programs` to open your Start Menu folder and place the shortcut there. Now you can launch the app from the Start Menu.

## 🛠️ Troubleshooting

* **Server won't start (`JAR file not found` / `Folder not found`)**: double-check the instance folder path and `.jar` filename in **Edit**.
* **Port conflict**: two instances cannot bind to the same port at the same time; change `server_port` in the instance settings.
* **No CPU/RAM metrics shown**: make sure `psutil` is installed in the same Python environment used to run the app.
* **Java not found**: open **Settings**, set your Java folder, then click **Scan** / **Test** inside the instance editor.
* **Windows Start Menu / shortcut issue**: use a `.bat` calling `pyw` / `pythonw`, or package the app as an `.exe` with PyInstaller (`--onefile --noconsole`).

## 🤖 AI Disclaimer

This project (code, UI, and documentation) was designed and iterated with the assistance of AI, then manually adjusted. It is provided "as is": it may contain bugs, regressions, or unexpected behavior, and can be freely modified, tested, or extended to fit your needs. Always back up your worlds and configurations before using it for anything important.