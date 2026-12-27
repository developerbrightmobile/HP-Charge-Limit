<p align="right"><a href="README.md">RU</a> | <b>EN</b></p>

# HP Charge Limit

A Windows utility that limits laptop battery charge on HP laptops through the native HP BIOS WMI interface (`root\WMI` → `hpqBIntM`): it stops charging at a chosen percentage and resumes when the charge drops below a second threshold. Helps extend battery life when the laptop mostly runs on AC power. Project page: [developerbrightmobile.github.io/HP-Charge-Limit/en](https://developerbrightmobile.github.io/HP-Charge-Limit/en/).

## Features

- **Charge limit with hysteresis** — charging stops when the upper threshold is reached (BIOS Inhibit mode) and resumes when the charge drops below the lower one.
- **Presets** — "Full charge" (100 %), "Balanced" (79/75 %), "Maximum health" (60/55 %), "Custom" (sliders: stop 50–95 %, resume 40 %…stop−2 %).
- **Tray icon with live charge** — a rounded badge in the status color with large dark digits: green — limit active, yellow — charging, blue — full charge, red — attention needed, light gray — on battery or limit off. The badge reads well on gray, dark and light taskbars. Tooltip like "79% · limit active". Closing the window minimizes the app to the tray and the limit keeps working; the "Quit" menu item releases the lock and restores normal charging.
- **Russian and English UI** — RU | EN switcher in the bottom-right corner; the choice is saved in `settings.json`.
- **Run at Windows startup** — a Task Scheduler task with administrator rights, starts minimized to the tray.
- **Details tab** — battery name and serial number, design and full charge capacity, current charge, wear, voltage, power, cycle count; 24-hour charge chart; "Windows battery report" (`powercfg /batteryreport`) and "Check for updates" buttons.
- **History and graphs** — every 5 minutes the app appends charge, AC state, remaining and full charge capacity (FCC), power and voltage to `history.csv`. The History tab shows equivalent cycles and discharged energy, a 24-hour charge chart, a weekly wear chart and CSV export.
- **Update check** — via GitHub Releases (API): a silent check on startup and a manual one from the Details tab or the tray menu; when a new version is available, offers to download the installer and run it, while small fixes (e.g. 5.3 → 5.3.1) are installed without downloading the exe — only the updated source (~120 KB) is fetched and applied on restart.
- **Calibration** — a step-by-step full-cycle wizard 100 % → 5–10 % → 100 % that tracks the date and number of calibrations; the app suggests calibration after a charge jump (≥ 4 p.p.) or when 90+ days have passed since the last calibration. A "?" button opens a plain-language explanation of how it works.
- Dark theme; Pillow rendering with 2× supersampling.

## Screenshots

| Charge | Details |
| --- | --- |
| ![HP Charge Limit main tab: charge limit presets 79/75% and 60/55%](docs/screenshots/en/main.png) | ![Details tab: battery capacity, wear, voltage, power and cycle count](docs/screenshots/en/details.png) |
| **Calibration** | **History** |
| ![Battery calibration wizard: 100% → 5–10% → 100%](docs/screenshots/en/calibration.png) | ![History tab: equivalent cycles, charge and wear charts](docs/screenshots/en/history.png) |

## Installation

1. Download `HP Charge Limit Setup 5.3.1.exe` from the [Releases](../../releases) page.
2. Run the installer (administrator rights required) and optionally choose the install folder — the default is `C:\Program Files\HP Charge Limit`. The setup wizard is available in English and Russian.
3. Done: the app appears in the Start menu (the "HP Charge Limit" group) and in Programs and Features. On the "Additional tasks" page you can tick "Create a desktop icon".

**Uninstall** — via Programs and Features or the "Uninstall HP Charge Limit" shortcut. Before removal the app is stopped, the autostart task is deleted, and the charge lock is released (BIOS returns to normal charging). The `settings.json` and `history.csv` files are removed as well.

### Requirements

- An HP laptop with the HP WMI interface `root\WMI` → `hpqBIntM` (tested on HP 255 G8, Insyde F.27 BIOS).
- Windows 10/11 x64, administrator rights (needed for the WMI call that changes the charge mode).

## How it works

HP laptops control the charge mode with command `0x2B` (SECU) through the WMI class `hpqBIntM`:

- `hpqBIOSInt0`, command 2, data `00 05 00 00` — **Inhibit**: charging stops while the laptop is on;
- `hpqBIOSInt0`, command 2, data `00 00 00 00` — **Auto**: normal charging;
- `hpqBIOSInt4`, command 1 — read the current mode.

Inhibit does not survive a full power-off, so the app re-applies it on every start.

The background `Engine` thread reads the charge percentage every 0.6 s (`root\WMI` → `BatteryStatus`, `BatteryFullChargedCapacity`) and applies hysteresis: stops charging at `charge ≥ stop`, resumes at `charge ≤ resume`. Detailed battery data is polled every 2 s while the Details tab is open and every 15 s in the background. Settings are stored in `settings.json` next to the exe (including the selected UI language `lang`).

**History.** Every 5 minutes `Engine` writes a row to `history.csv` (next to the exe): time, percentage, AC power, remaining capacity, FCC, design capacity, power (positive — charging, negative — discharging) and voltage. Equivalent cycles are the total discharged energy (the integral of power over the intervals between samples) divided by the average FCC. Weekly wear is `(1 − FCC of the week / design capacity)`, grouped by ISO Mondays. Data accumulates only while the app is running.

**Updates.** A request to `https://api.github.com/repos/developerbrightmobile/HP-Charge-Limit/releases/latest`; versions are compared as numeric tuples. If the release is a patch for the current version (same major.minor, e.g. 5.3 → 5.3.1) and provides a `.pyw` source asset, the app offers to download just that file (~120 KB): it is validated (size, syntax, version match) and saved to `%LOCALAPPDATA%\HP Charge Limit\hotfix\hp_charge_limit.pyw`, and on restart (or the next launch) the exe runs this updated source instead of the built-in one. If the fix fails to start, it is removed, the error is written to `hotfix-error.log` next to it, and the app starts on the built-in code. For new features and major versions the installer is downloaded: it is looked up among the release assets by "Setup" in the name and the `.exe` extension, downloaded to a temporary folder with progress shown in the tray tooltip, after which the app closes and launches it.

WMI calls are performed by the PowerShell script `src/wmi_worker.ps1`, launched by the app.

## FAQ

**How do I limit battery charge on an HP 255 G8 on Windows?**
Download HP Charge Limit Setup 5.3.1.exe from the [Releases](../../releases) page (administrator rights required), run it and pick a preset: Balanced (79/75%) or Maximum health (60/55%). The app stays in the tray and keeps the charge within the thresholds: it stops charging at the upper one and resumes below the lower one.

**Which HP laptops are supported?**
Any HP laptop that exposes the `hpqBIntM` WMI class with command `0x2B` (`root\WMI`). Tested on HP 255 G8 with Insyde F.27 BIOS; other models depend on their firmware.

**Why does the battery charge to 100% again after a full power-off?**
The BIOS Inhibit mode does not survive a full power-off, so the app re-applies the limit on every Windows startup.

**Is it free? Do I need HP Power Manager or HP Battery Health Manager?**
No. The app is free and open source (Apache 2.0) and talks to the native HP WMI interface directly — no extra HP tools required.

**How do I update the app?**
The app checks GitHub Releases on startup and via the Check for updates button. Small fixes (5.3.x patches) are installed without downloading the installer — only the ~120 KB source is fetched.

## Building from source

The sources live in `src/`:

- `hp_charge_limit.pyw` — the app (Python 3.12; Pillow, pystray, tkinter);
- `wmi_worker.ps1` — bridge to HP WMI;
- `uninstall_cleanup.ps1` — uninstall cleanup (stops the app, removes the autostart task, resets the BIOS mode to Auto);
- `installer.iss` — Inno Setup 6.3+ installer script (languages: English, Russian);
- `version_info.txt` — exe version metadata.

Running from source (requires `Pillow` and `pystray`, administrator rights):

```
python src\hp_charge_limit.pyw
```

Building the exe (PyInstaller):

```
pyinstaller --noconfirm --onefile --windowed --name "HP Charge Limit" --icon src\app.ico --version-file src\version_info.txt --add-data "src\wmi_worker.ps1;." --add-data "src\app.ico;." --hidden-import pystray._win32 --hidden-import six --hidden-import PIL._tkinter_finder src\hp_charge_limit.pyw
copy "dist\HP Charge Limit.exe" .
```

Building the installer (Inno Setup 6):

```
iscc src\installer.iss
```

The installer will appear in the repository root: `HP Charge Limit Setup 5.3.1.exe`.

## Limitations

- Charge control is possible only on HP laptops that expose the `hpqBIntM` WMI class with command `0x2B`. On other devices the app cannot change the charge mode.
- The cycle count and other data come from the battery controller; calibration dates and count are tracked by the app itself, since HP WMI does not provide them.
- Charge history accumulates only while the app is running (in the background or with the window open); uninstalling the app removes `history.csv` together with `settings.json`.
- The update check talks to the GitHub API and needs internet access; when offline, the silent startup check is simply skipped.
- Inhibit is reset by a full power-off and is re-applied on the next app start.

## License

Licensed under the [Apache License 2.0](LICENSE).
