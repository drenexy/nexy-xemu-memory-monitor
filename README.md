# Nexy Xemu Memory Monitor

Nexy Xemu Memory Monitor is a Windows desktop app for watching live Halo CE memory values while the game is running in Xemu.

The first version focuses on:

- Live camera position for local players.
- Live camera aim vector, yaw, pitch, and look rates.
- Live XYZ position for every player in the current game.
- Map name, game state, tick count, and player count.
- CSV export of the current player-position table.

This app is read-only. It reads Xemu memory and does not write to the game.

## Requirements

- Windows 10 or Windows 11.
- Xemu running Halo: Combat Evolved for Xbox.
- Python 3.10+ if running from source.

No controller driver is required for this app.

## Fast Setup

1. Download this repo as a ZIP from GitHub.
2. Extract it somewhere normal, like Desktop or Documents.
3. Open the extracted folder.
4. Double-click `run.bat`.

`run.bat` creates a local `.venv` folder and starts the app. It does not install Python packages globally.

If Python is missing, install Python from <https://www.python.org/downloads/windows/>. During install, check **Add python.exe to PATH**.

## Recommended Xemu Setup

The recommended mode is QMP. Start Xemu with QMP enabled on port `4444`, then connect the monitor.

The app has a **Launch Xemu + QMP** button. Point it at `xemu.exe`, then click the button and it will launch Xemu with the right QMP argument.

The app also shows the manual command in the UI so you can copy it into PowerShell.

Example:

```powershell
xemu.exe -qmp tcp:127.0.0.1:4444,server,nowait
```

RAM scanning is available only through the **Experimental RAM scan fallback if QMP fails** checkbox. It is off by default because it is slower and less predictable than QMP-based address translation.

## How To Use

1. Open **Nexy Xemu Memory Monitor**.
2. Choose your `xemu.exe` path if needed.
3. Click **Launch Xemu + QMP**.
4. In Xemu, load Halo CE and get into a map or active game.
5. Click **Detect Xemu**.
6. Click **Connect**.
7. Click **Start Monitor**.

The app will update live at the selected poll rate.

## Main Controls

### Detect Xemu

Finds the `xemu.exe` process ID automatically.

### Connect

Connects to Xemu through QMP and identifies Halo CE's guest RAM mapping.

If **Experimental RAM scan fallback if QMP fails** is enabled, the app will scan readable Xemu process memory if QMP is unavailable.

### Start Monitor

Starts live polling. While polling, this same button changes to **Stop Monitor**. Click it again to stop live polling.

### Export CSV

Exports the current player-position table.

## Live Camera Readouts

The top camera panel shows up to four local camera slots.

Each local camera row includes:

- Camera position: `X`, `Y`, `Z`.
- Aim vector.
- Desired yaw and pitch, displayed in degrees.
- Look yaw and pitch rate.
- Player control address.

For split-screen or local multiplayer tests, increase **Local cameras** up to `4`.

## Player Table

The player table shows every player Halo currently reports:

- Player index.
- Player name.
- XYZ position.
- Dynamic object address.
- Static player address.
- Object handle.

If a player is dead, not spawned, or has no object, the dynamic object address may be blank and XYZ may be zero.

## Troubleshooting

### Xemu Is Not Found

Start Xemu first, then click **Detect Xemu** again.

### Connect Fails

Make sure Xemu was launched with QMP enabled:

```powershell
xemu.exe -qmp tcp:127.0.0.1:4444,server,nowait
```

Also make sure Halo CE is loaded. The app expects Halo CE memory structures, so it will not work correctly from the Xemu dashboard or another game.

If QMP is blocked or unavailable, you can try **Experimental RAM scan fallback if QMP fails**. Treat that as a troubleshooting mode, not the normal path.

### Values Are Blank Or Zero

Get into an active map. Player objects often do not exist while loading, in menus, or before players spawn.

### Xemu Was Already Running Before The App

That is fine. Click **Detect Xemu**, then **Connect**.

### Permission Errors

Run the app as the same Windows user that launched Xemu. If Windows blocks process memory reads, try running both Xemu and the monitor normally, or both as administrator.

## Build A Shareable EXE

From PowerShell:

```powershell
.\build-windows.ps1
```

The output is:

```text
dist\Nexy Xemu Memory Monitor.exe
```

Send that EXE to friends who do not want to install Python.

## Developer Notes

Run from source:

```powershell
.\run.bat
```

Manual Python run:

```powershell
python -m nexy_xemu_memory_monitor
```

Build EXE:

```powershell
.\build-windows.ps1
```

## Credits

Primary credit to **CYRiXplaysHalo/XboxHaloGameLogger** for earlier Halo 1 original Xbox memory/stat logging work that helped point this project toward useful Halo player and game structures:

<https://github.com/CYRiXplaysHalo/XboxHaloGameLogger>

Additional credit to **Stewball32/xemuscraper** for Xemu memory scraping/reference work:

<https://github.com/Stewball32/xemuscraper>
