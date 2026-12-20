# -*- coding: utf-8 -*-
r"""HP Charge Limit — лимит заряда батареи для HP 255 G8.

Управляет зарядом через фирменный ACPI-интерфейс HP (root\WMI hpqBIntM,
команда 0x2B -> GBCC/SBCC). Трей, фоновая работа, настраиваемые пороги.
"""

import csv
import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw, ImageFont, ImageTk

APP_NAME = "HP Charge Limit"
APP_VERSION = "5.3.1"
WINDOW_TITLE = APP_NAME + " — HP 255 G8"
STOP_PCT = 79
RESUME_PCT = 75
STOP_MIN, STOP_MAX = 50, 95
RESUME_MIN = 40
RESUME_GAP = 2
PRESETS = {"balanced": (79, 75), "max": (60, 55)}
CREATE_NO_WINDOW = 0x08000000
TASK_NAME = "HP Charge Limit"
MUTEX_NAME = "Local\\HP_ChargeLimit_SingleInstance"
UPDATE_API = "https://api.github.com/repos/developerbrightmobile/HP-Charge-Limit/releases/latest"
UPDATE_PAGE = "https://github.com/developerbrightmobile/HP-Charge-Limit/releases/latest"
HISTORY_COLS = ("time", "pct", "ac", "remain_mwh", "fcc_mwh", "design_mwh", "power_mw", "voltage_mv")
HIST_INTERVAL = 300.0
HIST_GAP_MAX = 3600.0

_LANG = "ru"


def set_lang(lang):
    global _LANG
    _LANG = "en" if lang == "en" else "ru"


def tr(ru, en):
    return en if _LANG == "en" else ru


def dec(v, fmt="%.1f"):
    s = fmt % v
    return s.replace(".", ",") if _LANG != "en" else s

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RES_DIR = getattr(sys, "_MEIPASS", APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = APP_DIR
WORKER_PATH = os.path.join(RES_DIR, "wmi_worker.ps1")
ICON_PATH = os.path.join(RES_DIR, "app.ico")
CONFIG_PATH = os.path.join(APP_DIR, "settings.json")
HISTORY_PATH = os.path.join(APP_DIR, "history.csv")

BG = "#0a0b0e"
CARD = "#16181d"
CARD_BORDER = "#23262e"
ROW_SEL = "#17263f"
TEXT = "#f2f4f8"
TEXT2 = "#9aa1ae"
TEXT3 = "#6b7280"
ACCENT = "#3d8bff"
GOOD = "#34d399"
WARN = "#fbbf24"
FULL = "#38bdf8"
DANGER = "#f87171"
TRACK_OFF = "#3a3f4b"
KNOB = "#ffffff"
TRACK_BG = "#262b36"
RADIO_OFF = "#5a6170"

# логическая раскладка (px при 96 dpi)
W_L, H_L = 620, 738
CX1, CX2 = 20, 600
CARD_R = 22
DA_Y1, DA_Y2 = 58, 186
RING_CX, RING_CY, RING_R, RING_W = 84, 122, 48, 10
DB_Y1, DB_Y2 = 196, 450
TOG_X1, TOG_X2, TOG_CY, TOG_H, TOG_KR, TOG_M = 530, 584, 223, 34, 14, 3
ROWS_Y0, ROW_H, N_ROWS = 250, 50, 4
DC_Y1, DC_Y2 = 462, 630
SX0, SX1 = 48, 576
SL_STOP_CY, SL_RESUME_CY = 540, 592
SL_AXIS_Y = 618
SL_KR = 10
SL_MIN, SL_MAX = 40, 95
SL_AXIS = (40, 50, 60, 70, 80, 90, 95)

TAB_X1, TAB_Y1, TAB_X2, TAB_Y2 = 246, 13, 596, 47
TAB_LABELS = (
    ("Заряд", "Charge"),
    ("Детали", "Details"),
    ("Калибровка", "Calibration"),
    ("История", "History"),
)
REPORT_BTN = (40, 650, 300, 684)
UPDATE_BTN = (310, 650, 580, 684)
DET_ROWS_Y0, DET_ROWS_STEP = 256, 24
DET_CHART = (66, 536, 580, 618)
HIST_EXPORT_BTN = (444, 98, 580, 136)
HIST_CHART1 = (76, 240, 580, 378)
HIST_CHART2 = (76, 470, 580, 604)
CAL_SWITCH_PCT = 10
CAL_BTN = (40, 528, 580, 576)
CAL_HELP = (556, 86, 15)  # cx, cy, r — кнопка «?» с описанием калибровки
CAL_STEPS = (
    ("charge", "Полный заряд", "Full charge",
     "Зарядите батарею до 100%", "Charge the battery to 100%"),
    ("discharge", "Полная разрядка", "Full discharge",
     "Отключите зарядку и разряжайте до 5–10%", "Unplug the charger and discharge to 5–10%"),
    ("recharge", "Заряд до 100%", "Charge to 100%",
     "Подключите зарядку и зарядите без прерываний", "Plug in the charger and charge without interruptions"),
)
CAL_STAGES = ("charge", "discharge", "recharge")
CAL_JUMP_PCT = 4
CAL_JUMP_WINDOW = 15.0
CALIB_DUE_DAYS = 90
DETAILS_FG_SEC = 2.0
DETAILS_BG_SEC = 15.0
DETAIL_ROWS = (
    ("name", "Название", "Name"),
    ("design", "Заявленная ёмкость", "Design capacity"),
    ("full", "Максимальный заряд", "Full charge capacity"),
    ("remain", "Текущий заряд", "Current charge"),
    ("wear", "Износ батареи", "Battery wear"),
    ("voltage", "Напряжение", "Voltage"),
    ("power", "Мощность заряда/разряда", "Charge/discharge power"),
    ("cycles", "Всего циклов разряда", "Battery cycle count"),
    ("serial", "Серийный номер", "Serial number"),
    ("cal_date", "Дата последней калибровки", "Last calibration date"),
    ("cal_count", "Калибровок выполнено", "Calibrations done"),
)

ROWS = (
    ("Полный заряд", "Full charge", "Без ограничения · зарядка до 100%", "No limit · charges to 100%"),
    ("Сбалансированный", "Balanced", "Остановка на 79% · возобновление ниже 75%", "Stops at 79% · resumes below 75%"),
    ("Максимум здоровья", "Maximum health", "Остановка на 60% · возобновление ниже 55%", "Stops at 60% · resumes below 55%"),
    ("Свои настройки", "Custom", "", ""),
)


def tab_labels():
    return [tr(ru, en) for ru, en in TAB_LABELS]


def detail_rows():
    return [(k, tr(ru, en)) for k, ru, en in DETAIL_ROWS]


def footer_default():
    return tr("Выход через меню в трее отключает лимит и включает обычный заряд",
              "Quit from the tray menu turns the limit off and restores normal charging")


def details_footer():
    return tr("Данные контроллера батареи · обновляются автоматически",
              "Battery controller data · updates automatically")


def calib_help_title():
    return tr("Как работает калибровка батареи", "How battery calibration works")


def calib_help_sections():
    return [
        ("h", tr("Что такое калибровка", "What calibration is")),
        ("p", tr(
            "Внутри батареи есть маленький счётчик — контроллер. Он следит, сколько энергии осталось, "
            "и показывает проценты. Иногда счётчик сбивается: например, пишет 40%, хотя на самом деле там 35%. "
            "Тогда и лимит заряда может сработать не вовремя. Калибровка — это тренировка для счётчика: "
            "он заново запоминает, где у батареи «полно», а где «пусто».",
            "Inside the battery there is a tiny meter — the controller. It tracks how much energy is left and "
            "shows the percentage. Sometimes the meter gets confused: it may say 40% when the real charge is 35%. "
            "Then the charge limit can kick in at the wrong moment. Calibration is a workout for the meter: it "
            "relearns where the battery is “full” and where it is “empty”.")),
        ("h", tr("Как это работает", "How it works")),
        ("p", tr(
            "Нужно сделать один полный круг: зарядить до 100% → разрядить почти до нуля → снова зарядить "
            "до 100%. В начале и в конце круга контроллер видит настоящие края батареи и заново понимает, "
            "сколько энергии в неё помещается.",
            "It takes one full round: charge to 100% → drain almost to zero → charge to 100% again. At the "
            "start and at the end of the round the controller sees the real edges of the battery and relearns "
            "how much energy actually fits inside.")),
        ("h", tr("Три шага", "Three steps")),
        ("p", tr("1. Полный заряд — подключите зарядку и дождитесь 100%.",
                 "1. Full charge — plug in the charger and wait for 100%.")),
        ("p", tr("2. Полная разрядка — отключите зарядку и дайте ноутбуку разрядиться до 5–10%.",
                 "2. Full discharge — unplug the charger and let the laptop drain to 5–10%.")),
        ("p", tr("3. Заряд до 100% — подключите зарядку и зарядите без перерывов.",
                 "3. Charge to 100% — plug in the charger and charge without interruptions.")),
        ("p", tr("Приложение само следит за зарядом и подсказывает, когда переходить к следующему шагу.",
                 "The app watches the charge and tells you when to move on to the next step.")),
        ("h", tr("Что важно знать", "Good to know")),
        ("p", tr("• Калибровка занимает несколько часов, иногда почти целый день. На шаге разрядки ноутбук "
                 "не должен засыпать.",
                 "• Calibration takes several hours, sometimes almost a whole day. During the discharge step "
                 "the laptop must not fall asleep.")),
        ("p", tr("• На время калибровки лимит заряда отключается, а после неё снова включается.",
                 "• The charge limit is turned off during calibration and comes back on afterwards.")),
        ("p", tr("• Калибровка не лечит батарею: износ она не уменьшает, а только уточняет проценты.",
                 "• Calibration does not heal the battery: it does not reduce wear, it only refines the percentages.")),
        ("p", tr("• Запускайте её, когда приложение само предложило: после резкого скачка процента (например, "
                 "78% → 82%) или если прошло больше 90 дней с прошлой калибровки.",
                 "• Run it when the app suggests: after a sudden jump in percentage (for example 78% → 82%) or "
                 "when more than 90 days have passed since the last calibration.")),
        ("p", tr("• Не начинайте, если ноутбук срочно нужен: на шаге 2 его нельзя заряжать, а посередине лучше "
                 "не выключать.",
                 "• Don't start it when you need the laptop soon: it cannot be charged during step 2, and it's "
                 "best not to switch it off halfway.")),
    ]


def wrap_text(ui, text, pt, bold, max_w):
    font = ui.font(pt, bold)
    limit = max_w * ui.k
    lines = []
    cur = ""
    for word in text.split(" "):
        cand = word if not cur else cur + " " + word
        if cur and font.getlength(cand) > limit:
            lines.append(cur)
            cur = word
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


_MUTEX_HANDLE = None


def acquire_single_instance():
    global _MUTEX_HANDLE
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.CreateMutexW(None, False, MUTEX_NAME)
        if not h:
            return True
        if k32.GetLastError() == 183:
            k32.CloseHandle(h)
            return False
        _MUTEX_HANDLE = h
        return True
    except Exception:
        return True


def release_single_instance():
    global _MUTEX_HANDLE
    if _MUTEX_HANDLE:
        try:
            ctypes.windll.kernel32.CloseHandle(_MUTEX_HANDLE)
        except Exception:
            pass
        _MUTEX_HANDLE = None


def focus_existing():
    try:
        u32 = ctypes.windll.user32
        u32.FindWindowW.restype = ctypes.c_void_p
        u32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        hwnd = u32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            u32.ShowWindow(hwnd, 5)
            u32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def relaunch_elevated():
    exe = sys.executable
    if FROZEN:
        params = ""
    else:
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pyw):
            exe = pyw
        params = '"%s"' % os.path.abspath(__file__)
    try:
        fn = ctypes.windll.shell32.ShellExecuteW
        fn.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                       ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int]
        fn.restype = ctypes.c_void_p
        res = fn(None, "runas", exe, params, APP_DIR, 1)
        return bool(res) and int(res) > 32
    except Exception:
        return False


class _PowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte),
                ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong)]


def read_power():
    st = _PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return False, -1, None
    ac = st.ACLineStatus == 1
    pct = int(st.BatteryLifePercent) if st.BatteryLifePercent != 255 else -1
    life = int(st.BatteryLifeTime)
    if life <= 0 or life >= 0xFFFFFFFF:
        life = None
    return ac, pct, life


def fw_is_inhibit(m):
    return m in (4, 5, 6)


def fw_is_auto(m):
    return m in (0, 1, 2)


class WmiBridgeError(RuntimeError):
    pass


class WmiBridge:
    def __init__(self, worker_path):
        self._lock = threading.Lock()
        self._lines = queue.Queue()
        self._proc = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", worker_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW, text=True, encoding="utf-8",
            errors="replace", bufsize=1)
        threading.Thread(target=self._reader, daemon=True).start()
        if not self._wait_ready(40.0):
            self.close()
            raise WmiBridgeError("WMI-мост не запустился")

    def _reader(self):
        try:
            for line in self._proc.stdout:
                self._lines.put(line.rstrip("\r\n"))
        except Exception:
            pass
        finally:
            self._lines.put(None)

    def _wait_ready(self, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                line = self._lines.get(timeout=max(0.05, deadline - time.time()))
            except queue.Empty:
                break
            if line is None:
                return False
            if line.strip() == "READY":
                return True
        return False

    def _request(self, cmd, tag, timeout=20.0):
        with self._lock:
            if self._proc.poll() is not None:
                raise WmiBridgeError("WMI-мост завершился")
            try:
                self._proc.stdin.write(cmd + "\n")
                self._proc.stdin.flush()
            except OSError as e:
                raise WmiBridgeError("WMI-мост недоступен: %s" % e)
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    line = self._lines.get(timeout=max(0.05, deadline - time.time()))
                except queue.Empty:
                    break
                if line is None:
                    raise WmiBridgeError("WMI-мост завершился")
                s = line.strip()
                if s.startswith("ERR "):
                    raise WmiBridgeError(s[4:])
                if s.startswith("OK " + tag):
                    return s
            raise WmiBridgeError("нет ответа от WMI-моста")

    def get_mode(self):
        parts = self._request("GET", "GET").split()
        return int(parts[2]), int(parts[3])

    def set_mode(self, name, timeout=20.0):
        parts = self._request(name, "SET", timeout).split()
        return int(parts[2])

    def get_details(self):
        line = self._request("DETAILS", "DETAILS", timeout=15.0)
        try:
            d = json.loads(line[len("OK DETAILS "):].strip())
            if isinstance(d, dict):
                return d
        except Exception:
            pass
        raise WmiBridgeError("некорректный ответ DETAILS")

    def close(self):
        try:
            if self._proc.poll() is None:
                try:
                    self._proc.stdin.close()
                except Exception:
                    pass
                try:
                    self._proc.wait(timeout=1.5)
                except Exception:
                    self._proc.kill()
        except Exception:
            pass


class Engine(threading.Thread):
    def __init__(self, bridge):
        super().__init__(daemon=True)
        self.bridge = bridge
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._running = True
        cfg = self._load_cfg()
        self.limit = cfg["limit"]
        self.preset = cfg["preset"]
        self.stop = cfg["stop"]
        self.resume = cfg["resume"]
        self.minimize_to_tray = cfg["minimize_to_tray"]
        self.calib = cfg["calib"]
        self.calib_last = cfg["calib_last"]
        self.calib_count = cfg["calib_count"]
        self.calib_jump = cfg["calib_jump"]
        self.first_run = cfg["first_run"]
        self.lang = cfg["lang"]
        self.pct = -1
        self.ac = False
        self.life = None
        self.fw = None
        self.error = None
        self.details = None
        self._want_details = False
        self._last_details = 0.0
        self._last_hist = 0.0
        self._force_auto = True
        self._cfg_gen = 0
        self._last_get = 0.0
        self._pct_t = 0.0
        if not self.first_run:
            self.first_run = datetime.now().strftime("%d.%m.%Y")
            self._save()

    @staticmethod
    def _load_cfg():
        data = {}
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                data = d
        except Exception:
            pass
        limit = bool(data.get("limit", False))
        preset = data.get("preset", "balanced")
        if preset not in ("balanced", "max", "custom"):
            preset = "balanced"
        try:
            stop = int(data.get("stop", STOP_PCT))
        except Exception:
            stop = STOP_PCT
        try:
            resume = int(data.get("resume", RESUME_PCT))
        except Exception:
            resume = RESUME_PCT
        stop = _clamp(stop, STOP_MIN, STOP_MAX)
        resume = _clamp(resume, RESUME_MIN, stop - RESUME_GAP)
        if preset in PRESETS and (stop, resume) != PRESETS[preset]:
            preset = "custom"
        calib = None
        raw_calib = data.get("calib")
        if isinstance(raw_calib, dict) and raw_calib.get("stage") in CAL_STAGES:
            calib = {"stage": raw_calib["stage"]}
        try:
            calib_count = max(0, int(data.get("calib_count", 0)))
        except Exception:
            calib_count = 0
        calib_last = data.get("calib_last")
        if not isinstance(calib_last, str):
            calib_last = ""
        calib_jump = None
        raw_jump = data.get("calib_jump")
        if isinstance(raw_jump, dict):
            try:
                at = str(raw_jump.get("at") or "")[:20]
                if at:
                    calib_jump = {"from": int(raw_jump.get("from")),
                                  "to": int(raw_jump.get("to")), "at": at}
            except Exception:
                calib_jump = None
        first_run = data.get("first_run")
        if not isinstance(first_run, str):
            first_run = ""
        if first_run:
            try:
                datetime.strptime(first_run, "%d.%m.%Y")
            except Exception:
                first_run = ""
        lang = data.get("lang", "ru")
        if lang not in ("ru", "en"):
            lang = "ru"
        return {"limit": limit, "preset": preset, "stop": stop, "resume": resume,
                "minimize_to_tray": bool(data.get("minimize_to_tray", True)),
                "calib": calib, "calib_last": calib_last, "calib_count": calib_count,
                "calib_jump": calib_jump, "first_run": first_run, "lang": lang}

    def _save(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump({"limit": bool(self.limit), "preset": self.preset,
                           "stop": int(self.stop), "resume": int(self.resume),
                           "minimize_to_tray": bool(self.minimize_to_tray),
                           "calib": (dict(self.calib) if self.calib is not None else None),
                           "calib_last": self.calib_last,
                           "calib_count": int(self.calib_count),
                           "calib_jump": (dict(self.calib_jump) if self.calib_jump is not None else None),
                           "first_run": self.first_run,
                           "lang": self.lang}, f)
        except Exception:
            pass

    def set_lang_cfg(self, lang):
        with self._lock:
            if lang in ("ru", "en") and lang != self.lang:
                self.lang = lang
                self._save()

    def apply(self, limit=None, preset=None, stop=None, resume=None, minimize_to_tray=None):
        with self._lock:
            if minimize_to_tray is not None:
                self.minimize_to_tray = bool(minimize_to_tray)
            if limit is not None:
                self.limit = bool(limit)
            if preset in ("balanced", "max", "custom"):
                self.preset = preset
                if preset in PRESETS and stop is None and resume is None:
                    self.stop, self.resume = PRESETS[preset]
            if stop is not None:
                self.stop = _clamp(int(stop), STOP_MIN, STOP_MAX)
            if self.resume > self.stop - RESUME_GAP:
                self.resume = max(RESUME_MIN, self.stop - RESUME_GAP)
            if resume is not None:
                self.resume = _clamp(int(resume), RESUME_MIN, max(RESUME_MIN, self.stop - RESUME_GAP))
            if self.preset in PRESETS and (self.stop, self.resume) != PRESETS[self.preset]:
                self.preset = "custom"
            self._save()
            self._force_auto = True
            self._cfg_gen += 1
        self._wake.set()

    def start_calibration(self):
        with self._lock:
            if self.calib is None:
                self.calib = {"stage": "charge"}
                self._save()
                self._force_auto = True
                self._cfg_gen += 1
        self._wake.set()

    def cancel_calibration(self):
        with self._lock:
            if self.calib is not None:
                self.calib = None
                self._save()
                self._force_auto = True
                self._cfg_gen += 1
        self._wake.set()

    def snapshot(self):
        with self._lock:
            return {"pct": self.pct, "ac": self.ac, "life": self.life,
                    "limit": self.limit, "preset": self.preset,
                    "stop": self.stop, "resume": self.resume,
                    "minimize_to_tray": self.minimize_to_tray,
                    "calib": (dict(self.calib) if self.calib is not None else None),
                    "calib_last": self.calib_last, "calib_count": self.calib_count,
                    "calib_jump": (dict(self.calib_jump) if self.calib_jump is not None else None),
                    "first_run": self.first_run, "lang": self.lang,
                    "fw": self.fw, "error": self.error,
                    "details": (dict(self.details) if self.details is not None else None)}

    def set_want_details(self, on):
        with self._lock:
            self._want_details = bool(on)
            if on:
                self._last_details = 0.0
        self._wake.set()

    def _log_history(self, pct, ac, d):
        try:
            full = d.get("full")
            design = d.get("design")
            if not full or int(full) <= 0 or pct < 0:
                return
            cr = d.get("charge_rate") or 0
            dr = d.get("discharge_rate") or 0
            if d.get("charging") and cr > 0:
                power = int(cr)
            elif dr > 0:
                power = -int(dr)
            elif d.get("charging") or d.get("discharging"):
                power = ""
            else:
                power = 0
            remain = d.get("remain")
            voltage = d.get("voltage")
            row = [datetime.now().strftime("%Y-%m-%d %H:%M:%S"), int(pct), 1 if ac else 0,
                   int(remain) if remain and remain > 0 else "",
                   int(full), int(design) if design and design > 0 else "",
                   power, int(voltage) if voltage and voltage > 0 else ""]
            need_header = (not os.path.exists(HISTORY_PATH)) or os.path.getsize(HISTORY_PATH) == 0
            with open(HISTORY_PATH, "a", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                if need_header:
                    w.writerow(HISTORY_COLS)
                w.writerow(row)
        except Exception:
            pass

    def stop(self):
        self._running = False
        self._wake.set()

    def run(self):
        while self._running:
            try:
                self._step()
            except Exception as e:
                with self._lock:
                    self.error = str(e)
            self._wake.wait(0.6)
            self._wake.clear()

    def _step(self):
        ac, pct, life = read_power()
        now = time.time()
        jump_from = jump_to = None
        with self._lock:
            prev_pct = self.pct
            prev_t = self._pct_t
            if (self.calib is None and prev_pct >= 0 and pct >= 0
                    and 0 <= now - prev_t <= CAL_JUMP_WINDOW
                    and abs(pct - prev_pct) >= CAL_JUMP_PCT):
                jump_from, jump_to = prev_pct, pct
            self.ac = ac
            self.pct = pct
            self.life = life
            self._pct_t = now
            if jump_from is not None:
                self.calib_jump = {"from": int(jump_from), "to": int(jump_to),
                                   "at": datetime.now().strftime("%d.%m.%Y %H:%M")}
                self._save()
            limit = self.limit
            stop = self.stop
            resume = self.resume
            force_auto = self._force_auto
            want_details = self._want_details
            gen = self._cfg_gen
            calib = dict(self.calib) if self.calib is not None else None
        if self.fw is None or now - self._last_get >= 4.0:
            try:
                rc, mode = self.bridge.get_mode()
                self._last_get = now
                with self._lock:
                    if rc == 0:
                        self.fw = mode
                        self.error = None
                    else:
                        self.error = "BIOS вернул код %d" % rc
            except WmiBridgeError as e:
                with self._lock:
                    self.error = str(e)
        details_iv = DETAILS_FG_SEC if want_details else DETAILS_BG_SEC
        if now - self._last_details >= details_iv:
            self._last_details = now
            try:
                d = self.bridge.get_details()
                with self._lock:
                    self.details = d
                if now - self._last_hist >= HIST_INTERVAL:
                    self._last_hist = now
                    self._log_history(pct, ac, d)
            except WmiBridgeError:
                with self._lock:
                    if self.details is None:
                        self.details = {}
        if calib is not None:
            stage = calib.get("stage")
            new_stage = stage
            done = False
            if stage == "charge":
                if ac and pct >= 100:
                    new_stage = "discharge"
            elif stage == "discharge":
                if 0 <= pct <= CAL_SWITCH_PCT:
                    new_stage = "recharge"
            elif stage == "recharge":
                if ac and pct >= 100:
                    done = True
            if done:
                with self._lock:
                    self.calib = None
                    self.calib_jump = None
                    self.calib_last = datetime.now().strftime("%d.%m.%Y")
                    self.calib_count = int(self.calib_count) + 1
                    self._save()
                calib = None
            elif new_stage != stage:
                with self._lock:
                    if self.calib is not None:
                        self.calib = {"stage": new_stage}
                        self._save()
                    calib = dict(self.calib) if self.calib is not None else None
        target = None
        if calib is not None:
            target = "AUTO"
            clear_force = True
        elif not limit:
            target = "AUTO"
            clear_force = True
        elif pct >= stop:
            target = "INHIBIT"
            clear_force = True
        elif 0 <= pct <= resume:
            target = "AUTO"
            clear_force = True
        elif force_auto:
            # порог подняли выше текущего заряда — даём дозарядиться до нового порога
            target = "AUTO"
            clear_force = True
        else:
            clear_force = False
        if clear_force:
            with self._lock:
                if self._cfg_gen == gen:
                    self._force_auto = False
        if target is None:
            return
        fw = self.fw
        need = (not fw_is_inhibit(fw)) if target == "INHIBIT" else (not fw_is_auto(fw))
        if not need:
            return
        try:
            rc = self.bridge.set_mode(target)
            if rc == 0:
                rc2, mode = self.bridge.get_mode()
                self._last_get = time.time()
                with self._lock:
                    if rc2 == 0:
                        self.fw = mode
                    self.error = None
            else:
                with self._lock:
                    self.error = "BIOS отклонил команду (код %d)" % rc
        except WmiBridgeError as e:
            with self._lock:
                self.error = str(e)


def autostart_enabled():
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME],
                           capture_output=True, creationflags=CREATE_NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return False


def set_autostart(enable):
    try:
        if enable:
            if FROZEN:
                tr_cmd = '"%s" --minimized' % sys.executable
            else:
                exe = sys.executable
                pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
                if os.path.exists(pyw):
                    exe = pyw
                script = os.path.join(APP_DIR, "hp_charge_limit.pyw")
                tr_cmd = '"%s" "%s" --minimized' % (exe, script)
            r = subprocess.run(["schtasks", "/Create", "/F", "/TN", TASK_NAME,
                                "/SC", "ONLOGON", "/RL", "HIGHEST", "/TR", tr_cmd],
                               capture_output=True, creationflags=CREATE_NO_WINDOW)
        else:
            r = subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME],
                               capture_output=True, creationflags=CREATE_NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return False


def status_view(snap):
    pct = snap["pct"]
    ac = snap["ac"]
    limit = snap["limit"]
    fw = snap["fw"]
    error = snap["error"]
    stop = snap["stop"]
    resume = snap["resume"]
    calib = snap.get("calib")
    if calib:
        stage = calib.get("stage")
        p = max(pct, 0)
        if stage == "charge":
            main = tr("Калибровка: заряд до 100%", "Calibration: charge to 100%")
            sub = (tr("Заряжается · сейчас %d%%", "Charging · now %d%%") % p) if ac else \
                  (tr("Подключите зарядное устройство · %d%%", "Connect the charger · %d%%") % p)
            color = WARN
        elif stage == "discharge":
            if ac:
                main = tr("Калибровка: отключите зарядку", "Calibration: unplug the charger")
                sub = tr("Разряжайте батарею до 5–10%", "Discharge the battery to 5–10%")
            else:
                main = tr("Калибровка: разрядка · %d%%", "Calibration: discharging · %d%%") % p
                sub = tr("Дождитесь 5–10% (можно до выключения)", "Wait for 5–10% (can let it shut down)")
            color = WARN
        else:
            main = tr("Калибровка: заряд до 100%", "Calibration: charge to 100%")
            sub = (tr("Заряжается · сейчас %d%% · не отключайте", "Charging · now %d%% · do not unplug") % p) if ac else \
                  tr("Подключите зарядное устройство", "Connect the charger")
            color = WARN if ac else DANGER
        sub_color = TEXT2
        if error:
            sub = error
            sub_color = DANGER
        return main, sub, color, sub_color
    if limit:
        if ac:
            if fw_is_inhibit(fw):
                main = tr("Заряд остановлен на %d%%", "Charging stopped at %d%%") % max(pct, 0)
                sub = tr("Лимит %d%% активен · возобновление ниже %d%%",
                         "Limit %d%% active · resumes below %d%%") % (stop, resume)
                color = GOOD
            else:
                main = tr("Зарядка до %d%%…", "Charging to %d%%…") % stop
                sub = tr("Остановится на %d%%, возобновится ниже %d%%",
                         "Stops at %d%%, resumes below %d%%") % (stop, resume)
                color = WARN
        else:
            main = tr("Работа от батареи", "Running on battery")
            sub = tr("Лимит %d%% сработает при подключении к сети",
                     "Limit %d%% will apply when connected to AC") % stop
            color = TEXT3
    else:
        if ac:
            if pct >= 100:
                main = tr("Батарея заряжена на 100%", "Battery charged to 100%")
                sub = tr("Ограничение выключено · полный заряд", "Limit off · full charge")
                color = FULL
            else:
                main = tr("Зарядка до 100%…", "Charging to 100%…")
                sub = tr("Ограничение выключено · полный заряд", "Limit off · full charge")
                color = WARN
        else:
            main = tr("Работа от батареи", "Running on battery")
            sub = tr("Ограничение выключено · полный заряд", "Limit off · full charge")
            color = TEXT3
    sub_color = TEXT2
    if error:
        sub = error
        sub_color = DANGER
    return main, sub, color, sub_color


def tray_status_text(snap):
    pct = snap.get("pct", -1)
    if snap.get("calib") is not None:
        return tr("калибровка", "calibration")
    if not snap.get("limit"):
        if snap.get("ac") and pct >= 100:
            return tr("полный заряд", "full charge")
        return tr("лимит выключен", "limit off")
    if snap.get("ac"):
        if fw_is_inhibit(snap.get("fw")):
            return tr("лимит активен", "limit active")
        return tr("зарядка до %d%%", "charging to %d%%") % snap.get("stop", 0)
    return tr("от батареи", "on battery")


def _fmt_spaces(n):
    return format(int(n), ",").replace(",", " ")


def format_details(d, calib_last="", calib_count=0):
    if not isinstance(d, dict):
        d = {}
    nd = tr("Нет данных", "No data")
    unit = tr("мВт·ч", "mWh")
    out = {}
    name = " ".join(x for x in (str(d.get("vendor") or "").strip(),
                                str(d.get("name") or "").strip()) if x)
    out["name"] = name or nd
    design, full, remain = d.get("design"), d.get("full"), d.get("remain")
    out["design"] = ("%s %s" % (_fmt_spaces(design), unit)) if design and design > 0 else nd
    out["full"] = ("%s %s" % (_fmt_spaces(full), unit)) if full and full > 0 else nd
    out["remain"] = ("%s %s" % (_fmt_spaces(remain), unit)) if remain and remain > 0 else nd
    if design and full and design > 0 and full > 0:
        wear = max(0.0, (1.0 - float(full) / float(design)) * 100.0)
        out["wear"] = dec(wear) + " %"
    else:
        out["wear"] = nd
    voltage = d.get("voltage")
    out["voltage"] = ("%s %s" % (_fmt_spaces(voltage), tr("мВ", "mV"))) if voltage and voltage > 0 else nd
    cr = d.get("charge_rate") or 0
    dr = d.get("discharge_rate") or 0
    if d.get("charging") and cr > 0:
        out["power"] = tr("%s Вт (заряд)", "%s W (charging)") % dec(cr / 1000.0)
    elif dr > 0:
        out["power"] = tr("%s Вт (разряд)", "%s W (discharging)") % dec(dr / 1000.0)
    elif d.get("charging") or d.get("discharging"):
        out["power"] = nd
    else:
        out["power"] = tr("0 Вт", "0 W")
    cyc = d.get("cycles")
    out["cycles"] = str(int(cyc)) if isinstance(cyc, (int, float)) else nd
    serial = str(d.get("serial") or "").strip()
    out["serial"] = serial if serial and "*" not in serial else nd
    out["cal_date"] = calib_last if calib_last else nd
    out["cal_count"] = str(int(calib_count)) if calib_count else nd
    return out


def calib_recommend(snap):
    if snap.get("calib") is not None:
        return None
    jump = snap.get("calib_jump")
    if isinstance(jump, dict) and jump.get("at"):
        try:
            return (tr("Рекомендуется калибровка: скачок заряда %d→%d%% (%s)",
                       "Calibration recommended: charge jump %d→%d%% (%s)")
                    % (int(jump.get("from")), int(jump.get("to")), jump["at"]), "jump")
        except Exception:
            pass

    def parse(s):
        try:
            return datetime.strptime(str(s), "%d.%m.%Y").date()
        except Exception:
            return None

    today = datetime.now().date()
    last = parse(snap.get("calib_last") or "")
    if last is not None:
        days = (today - last).days
        if days >= CALIB_DUE_DAYS:
            return (tr("Рекомендуется калибровка: прошло %d дн. с последней",
                       "Calibration recommended: %d days since the last one") % days, "days")
    elif int(snap.get("calib_count") or 0) == 0:
        first = parse(snap.get("first_run") or "")
        if first is not None:
            days = (today - first).days
            if days >= CALIB_DUE_DAYS:
                return (tr("Рекомендуется калибровка: прошло %d дн. без калибровки",
                           "Calibration recommended: %d days without calibration") % days, "never")
    return None


# ---------- обновления через GitHub Releases ----------

def parse_version(s):
    nums = []
    for part in re.findall(r"\d+", str(s or ""))[:3]:
        try:
            nums.append(int(part))
        except Exception:
            break
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def update_status(info):
    if not isinstance(info, dict):
        return False, ""
    tag = str(info.get("tag") or "").strip()
    ver = tag.lstrip("vV") or tag
    return parse_version(tag) > parse_version(APP_VERSION), ver


def fetch_latest_release(timeout=8.0):
    import urllib.request
    req = urllib.request.Request(
        UPDATE_API, headers={"User-Agent": "HP-Charge-Limit/%s" % APP_VERSION,
                             "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(262144)
    data = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(data, dict):
        raise RuntimeError("unexpected GitHub response")
    assets = []
    for a in data.get("assets") or []:
        if not isinstance(a, dict):
            continue
        url = a.get("browser_download_url")
        name = str(a.get("name") or "")
        if url:
            assets.append({"name": name, "url": str(url), "size": int(a.get("size") or 0)})
    return {"tag": str(data.get("tag_name") or ""), "assets": assets,
            "html_url": str(data.get("html_url") or UPDATE_PAGE),
            "notes": str(data.get("body") or "")}


def find_setup_asset(info):
    for a in (info or {}).get("assets") or []:
        n = str(a.get("name") or "").lower()
        if n.endswith(".exe") and "setup" in n:
            return a
    return None


# ---------- быстрые исправления (hotfix) без скачивания exe ----------
# Патч-релиз (та же major.minor, напр. 5.3 → 5.3.1) может выложить исходник
# hp_charge_limit.pyw вместо установки: он кладётся в %LOCALAPPDATA%\HP Charge Limit\hotfix
# и при запуске выполняется вместо кода, встроенного в exe.

def hotfix_paths():
    base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_NAME, "hotfix")
    return base, os.path.join(base, "hp_charge_limit.pyw"), os.path.join(base, "hotfix-error.log")


def source_version(src):
    m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', src or "", re.M)
    return m.group(1) if m else ""


def find_hotfix_asset(info):
    for a in (info or {}).get("assets") or []:
        if str(a.get("name") or "").lower().endswith((".pyw", ".py")):
            return a
    return None


def is_patch_update(base, ver):
    a, b = parse_version(base), parse_version(ver)
    return b > a and b[:2] == a[:2]


def drop_hotfix(py_path, log_path, err_text=""):
    try:
        if err_text:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(err_text)
    except Exception:
        pass
    try:
        os.remove(py_path)
    except Exception:
        pass


def run_hotfix():
    if not FROZEN:
        return
    _base, py_path, log_path = hotfix_paths()
    try:
        with open(py_path, "r", encoding="utf-8") as f:
            src = f.read(1048576)
    except Exception:
        return
    hver = source_version(src)
    if not hver:
        return
    cur, hv = parse_version(APP_VERSION), parse_version(hver)
    if hv <= cur:
        try:
            from_hotfix = os.path.abspath(__file__) == os.path.abspath(py_path)
        except Exception:
            from_hotfix = False
        if hv < cur or (hv == cur and not from_hotfix):
            drop_hotfix(py_path, log_path)
        return
    if hv[:2] != cur[:2]:
        return
    try:
        code = compile(src, py_path, "exec")
    except Exception:
        import traceback
        drop_hotfix(py_path, log_path, traceback.format_exc())
        return
    ns = {"__name__": "__main__", "__file__": py_path, "__package__": None, "__spec__": None, "__doc__": None}
    try:
        exec(code, ns)
    except SystemExit:
        raise
    except BaseException:
        import traceback
        drop_hotfix(py_path, log_path, traceback.format_exc())
        return
    sys.exit(0)


# ---------- история и статистика ----------

def _num(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except Exception:
        return None


def load_history(path=None):
    path = path or HISTORY_PATH
    rows = []
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            rd = csv.DictReader(f)
            for r in rd:
                try:
                    t = datetime.strptime(str(r.get("time") or "").strip(), "%Y-%m-%d %H:%M:%S")
                except Exception:
                    continue
                pct = _num(r.get("pct"))
                ac = _num(r.get("ac"))
                rows.append({
                    "t": t,
                    "pct": int(pct) if pct is not None else None,
                    "ac": bool(ac) if ac is not None else False,
                    "remain": _num(r.get("remain_mwh")),
                    "fcc": _num(r.get("fcc_mwh")),
                    "design": _num(r.get("design_mwh")),
                    "power": _num(r.get("power_mw")),
                    "voltage": _num(r.get("voltage_mv")),
                })
    except Exception:
        pass
    rows.sort(key=lambda s: s["t"])
    return rows


def analyze_history(samples):
    res = {"count": len(samples), "first": None, "last": None, "eq_cycles": 0.0,
           "discharged_mwh": 0.0, "avg_fcc": 0.0, "design": None, "weeks": []}
    if not samples:
        return res
    res["first"] = samples[0]["t"]
    res["last"] = samples[-1]["t"]
    design = None
    fcc_vals = []
    for s in samples:
        if s["design"] and s["design"] > 0:
            design = s["design"]
        if s["fcc"] and s["fcc"] > 0:
            fcc_vals.append(s["fcc"])
    res["design"] = design
    res["avg_fcc"] = (sum(fcc_vals) / len(fcc_vals)) if fcc_vals else 0.0
    discharged = 0.0
    for a, b in zip(samples, samples[1:]):
        dt = (b["t"] - a["t"]).total_seconds()
        if dt <= 0 or dt > HIST_GAP_MAX:
            continue
        e = 0.0
        if b["power"] is not None and b["power"] < 0:
            e = (-b["power"]) * dt / 3600.0
        elif b["ac"] is False and a["remain"] and b["remain"] and a["remain"] > b["remain"]:
            e = a["remain"] - b["remain"]
        if e > 0:
            discharged += e
    res["discharged_mwh"] = discharged
    if res["avg_fcc"] > 0:
        res["eq_cycles"] = discharged / res["avg_fcc"]
    weeks = {}
    for s in samples:
        if not s["fcc"] or s["fcc"] <= 0:
            continue
        d0 = s["t"].date()
        monday = d0 - timedelta(days=d0.weekday())
        weeks.setdefault(monday, []).append(s["fcc"])
    wlist = []
    for mon in sorted(weeks):
        vals = weeks[mon]
        fcc_w = sum(vals) / float(len(vals))
        wear = max(0.0, (1.0 - fcc_w / design) * 100.0) if design and design > 0 else 0.0
        wlist.append({"week": mon, "wear": wear, "fcc": fcc_w})
    res["weeks"] = wlist
    return res


# ---------- графики ----------

def _dash_hline(L, x0, x1, y, color, dash=4.0, gap=4.0):
    x = x0
    while x < x1:
        L.line(x, y, min(x + dash, x1), y, color, 1)
        x += dash + gap


def draw_chart_24h(L, box, samples, stop=None, labels_y=None):
    x0, y0, x1, y1 = box
    now = datetime.now()
    t0 = now - timedelta(hours=24)
    inner_h = y1 - y0
    for frac, lab in ((0.0, "100%"), (0.5, "50%"), (1.0, "0%")):
        y = y0 + frac * inner_h
        L.line(x0, y, x1, y, CARD_BORDER, 1)
        L.text(x0 - 8, y, lab, 7, TEXT3, anchor="rm")
    if stop is not None:
        ys = y1 - _clamp(stop, 0, 100) / 100.0 * inner_h
        _dash_hline(L, x0, x1, ys, TEXT3)
        L.text(x1 - 2, ys - 6, "%d%%" % int(stop), 7, TEXT3, anchor="rm")
    pts = []
    for s in samples:
        if s["pct"] is None or s["t"] < t0 or s["t"] > now:
            continue
        fx = (s["t"] - t0).total_seconds() / 86400.0
        px = x0 + _clamp(fx, 0.0, 1.0) * (x1 - x0)
        py = y1 - _clamp(s["pct"], 0, 100) / 100.0 * inner_h
        pts.append((px, py))
    if not pts:
        L.text((x0 + x1) / 2.0, (y0 + y1) / 2.0,
               tr("Данных пока нет — история заполняется", "No data yet — history is filling up"),
               8, TEXT3, anchor="mm")
    elif len(pts) == 1:
        L.circle(pts[0][0], pts[0][1], 3, fill=ACCENT)
    else:
        k = L.k
        L.d.line([(px * k, py * k) for px, py in pts], fill=ACCENT,
                 width=max(2, int(round(1.6 * k))), joint="curve")
        L.circle(pts[-1][0], pts[-1][1], 3.2, fill=ACCENT)
    ly = labels_y if labels_y is not None else y1 + 13
    L.text(x0, ly, tr("−24 ч", "-24h"), 7, TEXT3, anchor="mm")
    L.text((x0 + x1) / 2.0, ly, tr("−12 ч", "-12h"), 7, TEXT3, anchor="mm")
    L.text(x1, ly, tr("сейчас", "now"), 7, TEXT3, anchor="mm")


def draw_chart_wear(L, box, weeks, labels_y=None):
    x0, y0, x1, y1 = box
    inner_w, inner_h = x1 - x0, y1 - y0
    data = list(weeks)[-12:]
    if not data:
        for frac, v in ((0.0, 1.0), (0.5, 0.5), (1.0, 0.0)):
            y = y0 + frac * inner_h
            L.line(x0, y, x1, y, CARD_BORDER, 1)
            L.text(x0 - 8, y, ("%s%%" % dec(v)) if v > 0 else "0%", 7, TEXT3, anchor="rm")
        L.text((x0 + x1) / 2.0, (y0 + y1) / 2.0,
               tr("Данных пока нет — история заполняется", "No data yet — history is filling up"),
               8, TEXT3, anchor="mm")
        return
    vmax = max(w["wear"] for w in data)
    top = max(1.0, vmax * 1.2)
    for frac, v in ((0.0, top), (0.5, top / 2.0), (1.0, 0.0)):
        y = y0 + frac * inner_h
        L.line(x0, y, x1, y, CARD_BORDER, 1)
        lab = ("%s%%" % dec(v)) if v > 0.001 else "0%"
        L.text(x0 - 8, y, lab, 7, TEXT3, anchor="rm")
    n = len(data)
    pts = []
    for i, w in enumerate(data):
        px = (x0 + x1) / 2.0 if n == 1 else x0 + inner_w * i / float(n - 1)
        py = y1 - (w["wear"] / top) * inner_h
        pts.append((px, py))
    if len(pts) >= 2:
        k = L.k
        L.d.line([(px * k, py * k) for px, py in pts], fill=GOOD,
                 width=max(2, int(round(1.6 * k))), joint="curve")
    for px, py in pts:
        L.circle(px, py, 2.6, fill=GOOD)
    ly = labels_y if labels_y is not None else y1 + 13
    L.text(x0, ly, data[0]["week"].strftime("%d.%m"), 7, TEXT3, anchor="mm")
    if n >= 2:
        L.text(x1, ly, data[-1]["week"].strftime("%d.%m"), 7, TEXT3, anchor="mm")
    if n >= 4:
        L.text((x0 + x1) / 2.0, ly, data[n // 2]["week"].strftime("%d.%m"), 7, TEXT3, anchor="mm")


class Layer:
    def __init__(self, img, k, ui):
        self.img = img
        self.d = ImageDraw.Draw(img)
        self.k = k
        self.ui = ui

    def rrect(self, x1, y1, x2, y2, r, fill=None, outline=None, width=0):
        k = self.k
        w = max(1, int(round(width * k))) if outline else 0
        self.d.rounded_rectangle([x1 * k, y1 * k, x2 * k, y2 * k], radius=max(0.0, r * k),
                                 fill=fill, outline=outline, width=w)

    def circle(self, cx, cy, r, fill=None, outline=None, width=0):
        k = self.k
        w = max(1, int(round(width * k))) if outline else 0
        self.d.ellipse([(cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k],
                       fill=fill, outline=outline, width=w)

    def line(self, x1, y1, x2, y2, fill, width=1.0):
        k = self.k
        self.d.line([(x1 * k, y1 * k), (x2 * k, y2 * k)], fill=fill,
                    width=max(1, int(round(width * k))))

    def text(self, x, y, s, pt, fill, bold=False, anchor="lm"):
        if not s:
            return
        self.d.text((x * self.k, y * self.k), s, font=self.ui.font(pt, bold), fill=fill, anchor=anchor)

    def ring_bg(self, cx, cy, r, w, color):
        rc = r - w / 2.0
        k = self.k
        self.d.ellipse([(cx - rc) * k, (cy - rc) * k, (cx + rc) * k, (cy + rc) * k],
                       outline=color, width=max(1, int(round(w * k))))

    def ring_fg(self, cx, cy, r, w, frac, color):
        if frac is None or frac <= 0:
            return
        rc = r - w / 2.0
        k = self.k
        wpx = max(1, int(round(w * k)))
        if frac >= 0.999:
            self.d.ellipse([(cx - rc) * k, (cy - rc) * k, (cx + rc) * k, (cy + rc) * k],
                           outline=color, width=wpx)
            return
        a0 = -90.0
        a1 = -90.0 + 360.0 * frac
        self.d.arc([(cx - rc) * k, (cy - rc) * k, (cx + rc) * k, (cy + rc) * k],
                   start=a0, end=a1, fill=color, width=wpx)

    def check(self, cx, cy, size, color, width):
        k = self.k
        pts = [((cx - 0.42 * size) * k, (cy + 0.02 * size) * k),
               ((cx - 0.10 * size) * k, (cy + 0.34 * size) * k),
               ((cx + 0.46 * size) * k, (cy - 0.34 * size) * k)]
        w = max(1, int(round(width * k)))
        self.d.line(pts, fill=color, width=w, joint="curve")
        rr = width * k / 2.0
        for px, py in (pts[0], pts[-1]):
            self.d.ellipse([px - rr, py - rr, px + rr, py + rr], fill=color)


class PillowUI:
    def __init__(self, width, height):
        self.out = (width, height)
        self.ss = 2
        self.bw = width * self.ss
        self.bh = int(round(H_L * (self.bw / float(W_L))))
        self.k = self.bw / float(W_L)
        self._fonts = {}
        fdir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        self._reg = None
        self._bold = None
        for name in ("segoeui.ttf", "arial.ttf"):
            p = os.path.join(fdir, name)
            if os.path.exists(p):
                self._reg = p
                break
        for name in ("segoeuib.ttf", "arialbd.ttf"):
            p = os.path.join(fdir, name)
            if os.path.exists(p):
                self._bold = p
                break

    def font(self, pt, bold=False):
        key = (pt, bold)
        f = self._fonts.get(key)
        if f is None:
            px = max(6, int(round(pt * 4.0 / 3.0 * self.k)))
            path = self._bold if bold else self._reg
            try:
                f = ImageFont.truetype(path, px) if path else ImageFont.load_default()
            except Exception:
                f = ImageFont.load_default()
            self._fonts[key] = f
        return f


class App:
    def __init__(self, engine, start_hidden=False):
        self.engine = engine
        self.closing = False
        self.t = 0.0
        self._anim_job = None
        self._cursor = ""
        self._d_cursor = ""
        self._c_cursor = ""
        self._h_cursor = ""
        self._drag = None
        self.auto_state = False
        self.auto_busy = False
        self.tray_icon = None
        self._tray_notified = False
        self.page = 0
        self._snap = None
        self._footer_msg = None
        self._footer_job = None
        self._d_footer_msg = None
        self._d_footer_job = None
        self._tray_key = None
        self._hist_cache = None
        self._upd_busy = False
        self._calib_stage = "__init__"
        self._pages = {}
        self._bar = (156, 144, 428, 10)
        try:
            set_lang(engine.snapshot().get("lang") or "ru")
        except Exception:
            pass

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        self.root = tk.Tk()
        self.root.title(WINDOW_TITLE)
        self.root.configure(bg=BG)
        if start_hidden:
            self.root.withdraw()
        try:
            self.root.iconbitmap(ICON_PATH)
        except Exception:
            pass
        self.root.resizable(False, False)
        dpi = 96
        try:
            d = ctypes.windll.user32.GetDpiForSystem()
            if d and d > 0:
                dpi = d
        except Exception:
            pass
        self.scale = dpi / 96.0
        self.W = self.s(W_L)
        self.H = self.s(H_L)
        self.ui = PillowUI(self.W, self.H)

        self.canvas = tk.Canvas(self.root, width=self.W, height=self.H, bg=BG,
                                highlightthickness=0, bd=0, cursor="")
        self.canvas.place(x=0, y=0, width=self.W, height=self.H)
        self.canvas_d = tk.Canvas(self.root, width=self.W, height=self.H, bg=BG,
                                  highlightthickness=0, bd=0, cursor="")
        self.canvas_c = tk.Canvas(self.root, width=self.W, height=self.H, bg=BG,
                                  highlightthickness=0, bd=0, cursor="")
        self.canvas_h = tk.Canvas(self.root, width=self.W, height=self.H, bg=BG,
                                  highlightthickness=0, bd=0, cursor="")

        self._make_page(0, self.canvas, self._base_charge)
        self._make_page(1, self.canvas_d, self._base_details)
        self._make_page(2, self.canvas_c, self._base_calib)
        self._make_page(3, self.canvas_h, self._base_hist)

        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - self.W) // 2)
        y = max(0, (sh - self.H) // 2 - self.s(20))
        self.root.geometry("%dx%d+%d+%d" % (self.W, self.H, x, y))

        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas_d.bind("<Button-1>", self.on_click_d)
        self.canvas_d.bind("<Motion>", self.on_motion_d)
        self.canvas_c.bind("<Button-1>", self.on_click_c)
        self.canvas_c.bind("<Motion>", self.on_motion_c)
        self.canvas_h.bind("<Button-1>", self.on_click_h)
        self.canvas_h.bind("<Motion>", self.on_motion_h)
        self.root.bind("<Unmap>", self._on_unmap)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close_window)

        self._init_tray()
        snap = self.engine.snapshot()
        self._calib_stage = (snap.get("calib") or {}).get("stage")
        self._jump_seen = (snap.get("calib_jump") or {}).get("at")
        self._update_ui(snap)
        self._query_autostart()
        self.root.after(200, self._tick)
        self.root.after(6000, lambda: self._check_updates(False))
        if start_hidden and self.tray_icon is None:
            self.show_window()

    def s(self, v):
        return int(round(v * getattr(self, "scale", 1.0)))

    # ---------- рендер (Pillow, 2x суперсэмплинг) ----------

    def _make_page(self, idx, canvas, draw_fn):
        img = Image.new("RGB", (self.ui.bw, self.ui.bh), BG)
        draw_fn(Layer(img, self.ui.k, self.ui))
        photo = ImageTk.PhotoImage(img.resize(self.ui.out, Image.BOX))
        item = canvas.create_image(0, 0, anchor="nw", image=photo)
        self._pages[idx] = {"canvas": canvas, "base": img, "photo": photo, "item": item, "key": None}

    def _render_page(self, idx, key, dyn_fn, snap):
        page = self._pages[idx]
        if page["key"] == key:
            return
        page["key"] = key
        img = page["base"].copy()
        dyn_fn(Layer(img, self.ui.k, self.ui), snap)
        page["photo"].paste(img.resize(self.ui.out, Image.BOX))

    # ---------- построение интерфейса ----------

    def _draw_tabs(self, L, active):
        L.text(24, 31, APP_NAME, 20, TEXT, bold=True, anchor="lm")
        L.rrect(TAB_X1, TAB_Y1, TAB_X2, TAB_Y2, 17, fill=CARD, outline=CARD_BORDER, width=1)
        labels = tab_labels()
        inner_w = (TAB_X2 - TAB_X1 - 6) / float(len(labels))
        cy = (TAB_Y1 + TAB_Y2) / 2.0
        for i, label in enumerate(labels):
            x0 = TAB_X1 + 3 + i * inner_w
            x1 = x0 + inner_w
            if i == active:
                L.rrect(x0, TAB_Y1 + 3, x1, TAB_Y2 - 3, 14, fill=ACCENT)
            L.text((x0 + x1) / 2.0, cy, label, 10,
                   ("#ffffff" if i == active else TEXT2), bold=(i == active), anchor="mm")

    def _draw_lang(self, L):
        y = 720
        en = _LANG == "en"
        L.text(596, y, "EN", 8, (TEXT if en else TEXT3), bold=en, anchor="rm")
        L.text(571, y, "|", 8, TEXT3, anchor="rm")
        L.text(563, y, "RU", 8, (TEXT if not en else TEXT3), bold=(not en), anchor="rm")

    def _base_charge(self, L):
        self._draw_tabs(L, 0)
        self._draw_lang(L)

        L.rrect(CX1, DA_Y1, CX2, DA_Y2, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.ring_bg(RING_CX, RING_CY, RING_R, RING_W, TRACK_BG)
        bx, by, bw, bh = self._bar
        L.rrect(bx, by, bx + bw, by + bh, 5, fill=TRACK_BG)

        L.rrect(CX1, DB_Y1, CX2, DB_Y2, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 223, tr("Защита батареи", "Battery protection"), 12, TEXT, bold=True, anchor="lm")

        L.rrect(CX1, DC_Y1, CX2, DC_Y2, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 486, tr("Свои пороги", "Custom thresholds"), 12, TEXT, bold=True, anchor="lm")
        L.text(584, 487, tr("изменение включает «Свои настройки»", "changing switches to Custom"),
               8, TEXT3, anchor="rm")
        for key, cy, label in (("stop", SL_STOP_CY, tr("Останавливать заряд при", "Stop charging at")),
                               ("resume", SL_RESUME_CY, tr("Возобновлять заряд ниже", "Resume charging below"))):
            L.text(40, cy - 27, label, 9, TEXT2, anchor="lm")
            L.rrect(SX0, cy - 3, SX1, cy + 3, 3, fill=TRACK_BG)
        for v in SL_AXIS:
            x = SX0 + (v - SL_MIN) / float(SL_MAX - SL_MIN) * (SX1 - SX0)
            anchor = "lm" if v == SL_MIN else ("rm" if v == SL_MAX else "mm")
            L.text(x, SL_AXIS_Y, "%d%%" % v, 8, TEXT3, anchor=anchor)

        L.text(52, 662, tr("Запускать при входе в Windows (служба)", "Run at Windows startup (service)"),
               10, TEXT2, anchor="lm")
        L.text(52, 694, tr("Уходить в трей при закрытии и сворачивании", "Minimize to tray on close"),
               10, TEXT2, anchor="lm")

    def _base_details(self, L):
        self._draw_tabs(L, 1)
        self._draw_lang(L)
        L.rrect(CX1, 58, CX2, 176, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.ring_bg(86, 117, 40, 9, TRACK_BG)
        L.rrect(CX1, 186, CX2, 636, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 214, tr("Подробная информация о батарее", "Battery details"), 12, TEXT, bold=True, anchor="lm")
        L.line(40, 232, 580, 232, CARD_BORDER, 1)
        for i, (key, label) in enumerate(detail_rows()):
            L.text(40, DET_ROWS_Y0 + DET_ROWS_STEP * i, label, 9, TEXT2, anchor="lm")
        L.line(40, 510, 580, 510, CARD_BORDER, 1)
        L.text(40, 524, tr("Заряд за сутки", "Charge · last 24 hours"), 8, TEXT2, bold=True, anchor="lm")
        for x1, y1, x2, y2, label in (
                REPORT_BTN + (tr("Отчёт батареи Windows", "Windows battery report"),),
                UPDATE_BTN + (tr("Проверить обновления", "Check for updates"),)):
            L.rrect(x1, y1, x2, y2, 17, fill=CARD, outline=CARD_BORDER, width=1)
            L.text((x1 + x2) / 2.0, (y1 + y2) / 2.0, label, 10, ACCENT, bold=True, anchor="mm")

    def _base_calib(self, L):
        self._draw_tabs(L, 2)
        self._draw_lang(L)
        L.rrect(CX1, 58, CX2, 178, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 86, tr("Калибровка батареи", "Battery calibration"), 12, TEXT, bold=True, anchor="lm")
        L.text(40, 118, tr("Калибровка уточняет показания контроллера заряда.",
                           "Calibration refines the charge controller readings."), 9, TEXT2, anchor="lm")
        L.text(40, 140, tr("Полный цикл: 100% → низкий заряд → 100% без прерываний.",
                           "Full cycle: 100% → low charge → 100% without interruptions."), 9, TEXT2, anchor="lm")
        hx, hy, hr = CAL_HELP
        L.circle(hx, hy, hr, fill="#1b2638", outline=ACCENT, width=1.5)
        L.text(hx, hy, "?", 12, ACCENT, bold=True, anchor="mm")

        L.rrect(CX1, 188, CX2, 500, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)

        L.rrect(CX1, 510, CX2, 636, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(310, 714, tr("Калибровка не восстанавливает износ — она уточняет показания заряда",
                            "Calibration does not restore wear — it refines the charge readings"),
               8, TEXT3, anchor="mm")

    def _base_hist(self, L):
        self._draw_tabs(L, 3)
        self._draw_lang(L)
        L.rrect(CX1, 58, CX2, 176, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 86, tr("История и статистика", "History & statistics"), 12, TEXT, bold=True, anchor="lm")
        x1, y1, x2, y2 = HIST_EXPORT_BTN
        L.rrect(x1, y1, x2, y2, 19, fill=CARD, outline=CARD_BORDER, width=1)
        L.text((x1 + x2) / 2.0, (y1 + y2) / 2.0, tr("Экспорт CSV", "Export CSV"), 10, ACCENT,
               bold=True, anchor="mm")
        L.rrect(CX1, 186, CX2, 410, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 214, tr("Заряд за сутки", "Charge · last 24 hours"), 10, TEXT, bold=True, anchor="lm")
        L.rrect(CX1, 420, CX2, 636, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 446, tr("Износ по неделям", "Wear by weeks"), 10, TEXT, bold=True, anchor="lm")
        L.text(310, 714, tr("Данные копятся автоматически, пока приложение запущено",
                            "Data is collected automatically while the app is running"),
               8, TEXT3, anchor="mm")

    # ---------- динамика: вкладка «Заряд» ----------

    def _draw_checkbox(self, L, x, y, on):
        L.rrect(x, y, x + 16, y + 16, 4, fill=(ACCENT if on else BG),
                outline=(ACCENT if on else RADIO_OFF), width=1.5)
        if on:
            L.check(x + 8, y + 8, 11, "#ffffff", 2.0)

    def _footer_state(self):
        if self._footer_msg:
            return self._footer_msg, DANGER
        return footer_default(), TEXT3

    def _charge_key(self, snap):
        main, sub, color, sub_color = status_view(snap)
        calib = snap.get("calib")
        return (_LANG, snap["pct"], snap["ac"], snap["limit"], snap["preset"], snap["stop"],
                snap["resume"], snap["minimize_to_tray"], main, sub, color, sub_color,
                (calib or {}).get("stage"), round(self.t, 3),
                bool(self.auto_state), bool(self.auto_busy), self._footer_msg)

    def _dyn_charge(self, L, snap):
        pct = snap["pct"]
        ac = snap["ac"]
        limit = snap["limit"]
        preset = snap["preset"]
        stop = snap["stop"]
        resume = snap["resume"]
        calib_active = snap.get("calib") is not None
        eff_limit = limit and not calib_active
        main, sub, color, sub_color = status_view(snap)
        ring_col = GOOD if eff_limit else FULL

        frac = min(100, pct) / 100.0 if pct > 0 else 0.0
        L.ring_fg(RING_CX, RING_CY, RING_R, RING_W, frac, ring_col)
        if pct >= 0:
            L.text(RING_CX, RING_CY, "%d%%" % pct, 16 if pct >= 100 else 21, TEXT,
                   bold=True, anchor="mm")
        else:
            L.text(RING_CX, RING_CY, "—", 21, TEXT, bold=True, anchor="mm")

        L.text(584, 78, (tr("Питание от сети", "Plugged in") if ac else tr("От батареи", "On battery")),
               8, TEXT3, anchor="rm")
        L.circle(162, 100, 4.5, fill=color)
        L.text(176, 100, main, 13, TEXT, bold=True, anchor="lm")
        L.text(156, 124, sub, 9, sub_color, anchor="lm")

        bx, by, bw, bh = self._bar
        if pct > 0:
            wpx = max(10.0, bw * min(pct, 100) / 100.0)
            L.rrect(bx, by, bx + wpx, by + bh, 5, fill=ring_col)

        on = self.t >= 0.5
        L.rrect(TOG_X1, TOG_CY - TOG_H / 2.0, TOG_X2, TOG_CY + TOG_H / 2.0, TOG_H / 2.0,
                fill=(ACCENT if on else TRACK_OFF))
        kx = (TOG_X1 + TOG_M + TOG_KR) + ((TOG_X2 - TOG_M - TOG_KR) - (TOG_X1 + TOG_M + TOG_KR)) * self.t
        L.circle(kx, TOG_CY, TOG_KR, fill=KNOB)

        sel = None
        if not calib_active:
            if limit:
                sel = {"balanced": 1, "max": 2}.get(preset, 3)
            else:
                sel = 0
        for j, (t_ru, t_en, s_ru, s_en) in enumerate(ROWS):
            title = tr(t_ru, t_en)
            sub = tr(s_ru, s_en)
            y0 = ROWS_Y0 + ROW_H * j
            onr = (sel == j)
            if onr:
                L.rrect(32, y0 + 2, 588, y0 + 48, 14, fill=ROW_SEL)
            L.circle(52, y0 + 25, 8.5, fill=(ACCENT if onr else CARD),
                     outline=(ACCENT if onr else RADIO_OFF), width=2)
            if onr:
                L.circle(52, y0 + 25, 3.2, fill="#ffffff")
            L.text(72, y0 + 16, title, 11, TEXT, bold=True, anchor="lm")
            if j == 3:
                L.text(72, y0 + 34,
                       tr("Остановка на %d%% · возобновление ниже %d%%",
                          "Stops at %d%% · resumes below %d%%") % (stop, resume),
                       8, TEXT2, anchor="lm")
            elif sub:
                L.text(72, y0 + 34, sub, 8, TEXT2, anchor="lm")

        for key, val, cy in (("stop", stop, SL_STOP_CY), ("resume", resume, SL_RESUME_CY)):
            fr = _clamp((val - SL_MIN) / float(SL_MAX - SL_MIN), 0.0, 1.0)
            x = SX0 + fr * (SX1 - SX0)
            L.text(584, cy - 28, "%d%%" % val, 11, TEXT, bold=True, anchor="rm")
            if x - SX0 >= 1.0:
                L.rrect(SX0, cy - 3, x, cy + 3, 3, fill=ACCENT)
            L.circle(x, cy, SL_KR, fill=KNOB)

        self._draw_checkbox(L, 26, 654, bool(self.auto_state) and not self.auto_busy)
        self._draw_checkbox(L, 26, 686, bool(snap["minimize_to_tray"]))

        msg, mcol = self._footer_state()
        L.text(26, 720, msg, 8, mcol, anchor="lm")

    def _redraw_charge(self):
        if self._snap is None or self.page != 0 or self.closing:
            return
        snap = self._snap
        self._render_page(0, self._charge_key(snap), self._dyn_charge, snap)

    # ---------- динамика: вкладка «Детали» ----------

    def _history(self):
        now = time.time()
        try:
            st = os.stat(HISTORY_PATH)
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        c = self._hist_cache
        if c is not None and c["sig"] == sig and now - c["t"] < 15.0:
            return c
        samples = load_history(HISTORY_PATH) if sig is not None else []
        c = {"sig": sig, "t": now, "samples": samples, "stats": analyze_history(samples),
             "rev": (sig, int(now // 30))}
        self._hist_cache = c
        return c

    def _details_key(self, snap):
        main, sub, color, sub_color = status_view(snap)
        calib = snap.get("calib")
        pct = snap["pct"]
        tstr = self._life_text(snap.get("life"))
        det = snap.get("details")
        if det is None:
            vtuple = None
        else:
            vals = format_details(det, snap.get("calib_last") or "", snap.get("calib_count") or 0)
            vtuple = tuple(vals[k] for k, _, _ in DETAIL_ROWS)
        rec = calib_recommend(snap)
        return (_LANG, pct, snap["limit"], (calib or {}).get("stage"), main, sub, sub_color, color,
                tstr, vtuple, self._d_footer_msg, rec[0] if rec else "", self._history()["rev"])

    @staticmethod
    def _life_text(life):
        if life:
            h = life // 3600
            m = (life % 3600) // 60
            if h and m:
                return tr("Остаточное время: %d ч %02d мин", "Remaining time: %d h %02d min") % (h, m)
            if h:
                return tr("Остаточное время: %d ч", "Remaining time: %d h") % h
            return tr("Остаточное время: %d мин", "Remaining time: %d min") % max(1, m)
        return tr("Остаточное время: —", "Remaining time: —")

    def _dyn_details(self, L, snap):
        pct = snap["pct"]
        calib_active = snap.get("calib") is not None
        ring_col = GOOD if (snap["limit"] and not calib_active) else FULL
        main, sub, color, sub_color = status_view(snap)
        frac = min(100, pct) / 100.0 if pct > 0 else 0.0
        L.ring_fg(86, 117, 40, 9, frac, ring_col)
        L.text(86, 117, ("%d%%" % pct) if pct >= 0 else "—", 16, TEXT, bold=True, anchor="mm")
        L.circle(160, 97, 4.5, fill=color)
        L.text(178, 97, main, 13, TEXT, bold=True, anchor="lm")
        L.text(158, 121, sub, 9, sub_color, anchor="lm")
        L.text(158, 143, self._life_text(snap.get("life")), 9, TEXT3, anchor="lm")
        det = snap.get("details")
        if det is None:
            vals = {k: "…" for k, _, _ in DETAIL_ROWS}
        else:
            vals = format_details(det, snap.get("calib_last") or "", snap.get("calib_count") or 0)
        for i, (key, label) in enumerate(detail_rows()):
            L.text(580, DET_ROWS_Y0 + DET_ROWS_STEP * i, vals[key], 10, TEXT, bold=True, anchor="rm")
        draw_chart_24h(L, DET_CHART, self._history()["samples"], labels_y=DET_CHART[3] + 12)
        rec = calib_recommend(snap)
        if self._d_footer_msg:
            ftxt, fcol = self._d_footer_msg, DANGER
        elif rec:
            ftxt = tr("Рекомендуется калибровка · подробнее во вкладке «Калибровка»",
                      "Calibration recommended · see the Calibration tab")
            fcol = WARN
        else:
            ftxt, fcol = details_footer(), TEXT3
        L.text(310, 714, ftxt, 8, fcol, anchor="mm")

    def _update_details(self, snap):
        if self.closing:
            return
        self._render_page(1, self._details_key(snap), self._dyn_details, snap)

    # ---------- динамика: вкладка «Калибровка» ----------

    def _calib_key(self, snap):
        calib = snap.get("calib")
        rec = calib_recommend(snap)
        return (_LANG, (calib or {}).get("stage"), snap["pct"], snap["ac"],
                snap.get("calib_last") or "", int(snap.get("calib_count") or 0),
                rec[0] if rec else "")

    def _dyn_calib(self, L, snap):
        calib = snap.get("calib")
        stage = calib.get("stage") if calib else None
        pct = snap["pct"]
        ac = snap["ac"]
        idx = {"charge": 0, "discharge": 1, "recharge": 2}.get(stage, -1)
        for i, (st, t_ru, t_en, d_ru, d_en) in enumerate(CAL_STEPS):
            title = tr(t_ru, t_en)
            desc = tr(d_ru, d_en)
            y0 = 204 + i * 86
            cy = y0 + 37
            if i == idx:
                L.rrect(32, y0, 588, y0 + 74, 14, fill=ROW_SEL)
            if idx >= 0 and i < idx:
                L.circle(64, cy, 16, fill=GOOD)
                L.check(64, cy, 14, "#ffffff", 2.2)
            else:
                L.circle(64, cy, 16, fill=(ACCENT if i == idx else "#2c313c"))
                L.text(64, cy, str(i + 1), 11, ("#ffffff" if i == idx else TEXT2),
                       bold=True, anchor="mm")
            L.text(92, y0 + 25, title, 11, TEXT, bold=True, anchor="lm")
            L.text(92, y0 + 48, desc, 8, (TEXT2 if idx < 0 or i >= idx else TEXT3), anchor="lm")

        rec = calib_recommend(snap)
        if rec:
            L.text(40, 160, rec[0], 9, WARN, bold=True, anchor="lm")

        p = max(pct, 0)
        if stage is None:
            prompt = tr("Нажмите «Начать калибровку» — потребуется несколько часов.",
                        "Press “Start calibration” — it takes several hours.")
            pcol = TEXT2
        elif stage == "charge":
            prompt = (tr("Шаг 1: заряжайте до 100%% · сейчас %d%%", "Step 1: charge to 100%% · now %d%%") % p) if ac else \
                     (tr("Шаг 1: подключите зарядное устройство · сейчас %d%%",
                         "Step 1: connect the charger · now %d%%") % p)
            pcol = ACCENT
        elif stage == "discharge":
            prompt = tr("Шаг 2: отключите зарядное устройство", "Step 2: unplug the charger") if ac else \
                     (tr("Шаг 2: разряжайте батарею до 5–10%% · сейчас %d%%",
                         "Step 2: discharge the battery to 5–10%% · now %d%%") % p)
            pcol = WARN
        else:
            prompt = (tr("Шаг 3: заряжайте без прерываний до 100%% · сейчас %d%%",
                         "Step 3: charge without interruptions to 100%% · now %d%%") % p) if ac else \
                     (tr("Шаг 3: подключите зарядное устройство · сейчас %d%%",
                         "Step 3: connect the charger · now %d%%") % p)
            pcol = ACCENT if ac else DANGER
        L.text(40, 474, prompt, 9, pcol, bold=True, anchor="lm")

        x1, y1, x2, y2 = CAL_BTN
        if calib is None:
            L.rrect(x1, y1, x2, y2, 24, fill=ACCENT)
            L.text((x1 + x2) / 2.0, (y1 + y2) / 2.0, tr("Начать калибровку", "Start calibration"),
                   11, "#ffffff", bold=True, anchor="mm")
        else:
            L.rrect(x1, y1, x2, y2, 24, fill=CARD, outline=DANGER, width=1.5)
            L.text((x1 + x2) / 2.0, (y1 + y2) / 2.0, tr("Отменить калибровку", "Cancel calibration"),
                   11, DANGER, bold=True, anchor="mm")

        last = snap.get("calib_last") or ""
        cnt = int(snap.get("calib_count") or 0)
        if cnt > 0 and last:
            last_txt = tr("Последняя калибровка: %s · выполнено: %d",
                          "Last calibration: %s · completed: %d") % (last, cnt)
        else:
            last_txt = tr("Калибровка ещё не выполнялась", "No calibration performed yet")
        L.text(40, 596, last_txt, 9, TEXT2, anchor="lm")
        if calib is None:
            hint = tr("Лимит не изменится. На время калибровки он временно отключается.",
                      "The limit stays as is; it is temporarily disabled during calibration.")
        else:
            hint = tr("Лимит заряда временно отключён и вернётся после калибровки.",
                      "The charge limit is temporarily off and will return after calibration.")
        L.text(40, 620, hint, 8, TEXT3, anchor="lm")

    def _update_calib(self, snap):
        if self.closing:
            return
        self._render_page(2, self._calib_key(snap), self._dyn_calib, snap)

    # ---------- динамика: вкладка «История» ----------

    def _hist_key(self, snap):
        h = self._history()
        return (_LANG, h["rev"], snap.get("stop"), snap.get("limit"))

    def _dyn_hist(self, L, snap):
        h = self._history()
        st = h["stats"]
        eq_txt = tr("Эквивалентные циклы: %s", "Equivalent cycles: %s") % dec(st["eq_cycles"])
        wh_txt = tr("Разряжено: %s Вт·ч", "Discharged: %s Wh") % dec(st["discharged_mwh"] / 1000.0, "%.2f")
        L.text(40, 112, eq_txt + " · " + wh_txt, 9, TEXT2, anchor="lm")
        if st["count"]:
            rng = tr("Точек: %d · с %s по %s", "%d samples · %s — %s") % (
                st["count"], st["first"].strftime("%d.%m.%Y"), st["last"].strftime("%d.%m.%Y"))
        else:
            rng = tr("Записей пока нет", "No samples yet")
        L.text(40, 148, rng, 8, TEXT3, anchor="lm")
        stop = snap.get("stop")
        draw_chart_24h(L, HIST_CHART1, h["samples"], stop=stop if snap.get("limit") else None)
        weeks = st["weeks"]
        if weeks:
            L.text(580, 446, dec(weeks[-1]["wear"]) + " %", 10, TEXT, bold=True, anchor="rm")
        draw_chart_wear(L, HIST_CHART2, weeks)

    def _update_hist(self, snap):
        if self.closing:
            return
        self._render_page(3, self._hist_key(snap), self._dyn_hist, snap)

    # ---------- трей ----------

    @staticmethod
    def _make_tray_icon(pct, color):
        # Слот трея 16–24 px: скруглённая плашка цвета статуса с тёмными цифрами.
        # В отличие от чёрного диска, плашка не проваливается в серую/тёмную панель,
        # а тёмные цифры дают контраст ≥ 6.8:1 на всех статусных цветах.
        S = 256
        tint = "#cbd5e1" if color == TEXT3 else color
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        pad = int(round(S * 0.025))
        box = [pad, pad, S - pad, S - pad]
        rad = int(round(S * 0.24))
        d.rounded_rectangle(box, radius=rad, fill=tint)
        try:
            r, g, b = (int(tint[i:i + 2], 16) for i in (1, 3, 5))
            edge = (int(r * 0.72), int(g * 0.72), int(b * 0.72), 255)
            d.rounded_rectangle(box, radius=rad, outline=edge, width=max(2, int(round(S * 0.03))))
        except Exception:
            pass
        if pct >= 0:
            txt = str(int(pct))
            max_h = S * 0.60
        else:
            txt = "–"
            max_h = S * 0.42
        fdir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        font = None
        for fname, variation in (("bahnschrift.ttf", "Bold Condensed"), ("ARIALNB.TTF", None),
                                 ("impact.ttf", None), ("segoeuib.ttf", None), ("arialbd.ttf", None)):
            p = os.path.join(fdir, fname)
            if not os.path.exists(p):
                continue
            try:
                size = S
                while size > 8:
                    f = ImageFont.truetype(p, size)
                    if variation:
                        f.set_variation_by_name(variation)
                    bb = d.textbbox((0, 0), txt, font=f)
                    if bb[2] - bb[0] <= S * 0.80 and bb[3] - bb[1] <= max_h:
                        font = f
                        break
                    size -= 2
            except Exception:
                font = None
            if font is not None:
                break
        if font is None:
            font = ImageFont.load_default()
        bb = d.textbbox((0, 0), txt, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        d.text(((S - tw) / 2.0 - bb[0], (S - th) / 2.0 - bb[1]), txt, font=font, fill="#0b1220")
        return im.resize((64, 64), Image.LANCZOS)

    def _init_tray(self):
        try:
            import pystray
            image = self._make_tray_icon(-1, TEXT3)
        except Exception:
            self.tray_icon = None
            return
        app = self

        def on_open(icon, item):
            app.root.after(0, app.show_window)

        def on_row(idx):
            def handler(icon, item):
                app.root.after(0, app.select_row, idx)
            return handler

        def on_calib(icon, item):
            app.root.after(0, app.show_calibration)

        def on_upd(icon, item):
            def go():
                app.show_window()
                app._check_updates(True)
            app.root.after(0, go)

        def on_quit(icon, item):
            app.root.after(0, app.quit_app)

        def chk_full(item):
            return not app.engine.snapshot()["limit"]

        def chk_bal(item):
            sn = app.engine.snapshot()
            return sn["limit"] and sn["preset"] == "balanced"

        def chk_max(item):
            sn = app.engine.snapshot()
            return sn["limit"] and sn["preset"] == "max"

        try:
            menu = pystray.Menu(
                pystray.MenuItem(lambda item: tr("Открыть", "Open"), on_open, default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda item: tr("Полный заряд (100%)", "Full charge (100%)"),
                                 on_row(0), checked=chk_full),
                pystray.MenuItem(lambda item: tr("Сбалансированный (79%)", "Balanced (79%)"),
                                 on_row(1), checked=chk_bal),
                pystray.MenuItem(lambda item: tr("Максимум здоровья (60%)", "Maximum health (60%)"),
                                 on_row(2), checked=chk_max),
                pystray.MenuItem(lambda item: tr("Калибровка батареи…", "Battery calibration…"), on_calib),
                pystray.MenuItem(lambda item: tr("Проверить обновления…", "Check for updates…"), on_upd),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda item: tr("Выход", "Exit"), on_quit),
            )
            icon = pystray.Icon("hp_charge_limit", image, APP_NAME, menu)
            threading.Thread(target=icon.run, daemon=True).start()
            self.tray_icon = icon
        except Exception:
            self.tray_icon = None

    def show_window(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def show_calibration(self):
        self.show_window()
        self.switch_page(2)

    def hide_to_tray(self):
        if self.tray_icon is None:
            return
        try:
            self.root.withdraw()
        except Exception:
            pass
        if not self._tray_notified:
            self._tray_notified = True
            try:
                self.tray_icon.notify(tr("Приложение продолжает работать в трее — лимит заряда действует",
                                         "The app keeps running in the tray — the charge limit is active"),
                                      APP_NAME)
            except Exception:
                pass

    def _on_unmap(self, event=None):
        if self.closing:
            return
        if event is not None and event.widget is not self.root:
            return
        self.root.after(25, self._maybe_hide)

    def _maybe_hide(self):
        if self.closing:
            return
        try:
            if self.root.state() != "iconic":
                return
        except Exception:
            return
        if self.engine.snapshot()["minimize_to_tray"] and self.tray_icon is not None:
            self.hide_to_tray()

    def on_close_window(self):
        snap = self.engine.snapshot()
        if snap["minimize_to_tray"] and self.tray_icon is not None:
            self.hide_to_tray()
        else:
            self.quit_app()

    def quit_app(self, launch=None, restart=False):
        if self.closing:
            return
        self.closing = True
        try:
            self.root.withdraw()
        except Exception:
            pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        try:
            self.engine.stop()
            self.engine.join(timeout=2.0)
        except Exception:
            pass
        try:
            self.engine.bridge.set_mode("AUTO", timeout=3.0)
        except Exception:
            pass
        try:
            self.engine.bridge.close()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        if launch:
            # Убрать переменные PyInstaller (_PYI_*): иначе новый exe, запущенный
            # установщиком, примет себя за дочерний процесс уже закрытого и не стартует.
            for k in [k for k in os.environ if k.upper().startswith("_PYI_")]:
                os.environ.pop(k, None)
            if restart:
                # Освободить мьютекс до старта нового экземпляра, иначе он решит, что приложение уже запущено.
                release_single_instance()
            try:
                subprocess.Popen([launch], cwd=os.path.dirname(launch) or None)
            except Exception:
                try:
                    os.startfile(launch)
                except Exception:
                    pass

    # ---------- обновление и анимация ----------

    def _animate_to(self, target):
        if self._anim_job is not None:
            try:
                self.root.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None
        start_t = self.t
        start_time = time.time()
        dur = 0.16

        def step():
            k = min(1.0, (time.time() - start_time) / dur)
            e = 1.0 - (1.0 - k) ** 3
            self.t = start_t + (target - start_t) * e
            if k < 1.0:
                self._redraw_charge()
                self._anim_job = self.root.after(16, step)
            else:
                self.t = target
                self._anim_job = None
                self._redraw_charge()

        step()

    def _update_ui(self, snap):
        self._snap = snap
        pct = snap["pct"]
        _main, _sub, color, _sub_color = status_view(snap)
        st_text = tray_status_text(snap)
        tt = "%s — %s" % (APP_NAME, ("%d%% · %s" % (pct, st_text)) if pct >= 0 else st_text)
        key = (pct, color, st_text, _LANG)
        if key != self._tray_key:
            self._tray_key = key
            if self.tray_icon is not None:
                try:
                    self.tray_icon.icon = self._make_tray_icon(pct, color)
                except Exception:
                    pass
                try:
                    self.tray_icon.title = tt
                except Exception:
                    pass
        target_t = 1.0 if (snap["limit"] and snap.get("calib") is None) else 0.0
        if self._anim_job is None and abs(self.t - target_t) > 1e-6:
            self._animate_to(target_t)
        self._redraw_charge()

    # ---------- обновления ----------

    def _check_updates(self, manual=False):
        if self.closing:
            return
        if self._upd_busy:
            if manual:
                messagebox.showinfo(APP_NAME, tr("Проверка обновлений уже выполняется…",
                                                 "An update check is already running…"),
                                    parent=self.root)
            return
        self._upd_busy = True

        def work():
            info, err = None, None
            try:
                info = fetch_latest_release()
            except Exception as e:
                err = str(e) or e.__class__.__name__
            try:
                self.root.after(0, lambda: self._update_checked(info, err, manual))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _update_checked(self, info, err, manual):
        self._upd_busy = False
        if self.closing:
            return
        if err is not None or info is None:
            if manual:
                messagebox.showerror(APP_NAME,
                                     tr("Не удалось проверить обновления.\n%s",
                                        "Could not check for updates.\n%s") % (err or ""),
                                     parent=self.root)
            return
        newer, ver = update_status(info)
        if not newer:
            if manual:
                messagebox.showinfo(APP_NAME,
                                    tr("Установлена последняя версия — %s.",
                                       "You are running the latest version — %s.") % APP_VERSION,
                                    parent=self.root)
            return
        hot = find_hotfix_asset(info)
        if hot is not None and is_patch_update(APP_VERSION, ver):
            if messagebox.askyesno(APP_NAME,
                                   tr("Доступно исправление %s (установлена %s).\n\n"
                                      "Скачать без установки? Исправление маленькое (~120 КБ) и применяется сразу.",
                                      "Fix %s is available (current: %s).\n\n"
                                      "Download without installing? The fix is small (~120 KB) and is applied right away.")
                                   % (ver, APP_VERSION), parent=self.root):
                self._download_hotfix(hot, ver)
            return
        asset = find_setup_asset(info)
        if asset is None:
            if messagebox.askyesno(APP_NAME,
                                   tr("Доступна новая версия %s (установлена %s).\n\nОткрыть страницу загрузки?",
                                      "Version %s is available (current: %s).\n\nOpen the download page?")
                                   % (ver, APP_VERSION), parent=self.root):
                webbrowser.open(info.get("html_url") or UPDATE_PAGE)
            return
        if not messagebox.askyesno(APP_NAME,
                                   tr("Доступна новая версия %s (установлена %s).\n\nСкачать и установить?",
                                      "Version %s is available (current: %s).\n\nDownload and install?")
                                   % (ver, APP_VERSION), parent=self.root):
            return
        self._download_update(asset, ver)

    def _download_update(self, asset, ver):
        url = asset["url"]
        name = asset.get("name") or ("HP-Charge-Limit-Setup-%s.exe" % ver)
        safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in name)
        dest = os.path.join(tempfile.gettempdir(), safe)
        total = int(asset.get("size") or 0)

        def work():
            import urllib.request
            ok, msg = False, ""
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "HP-Charge-Limit/%s" % APP_VERSION})
                got = 0
                last_u = 0.0
                with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        now = time.time()
                        if now - last_u >= 0.4 and total > 0:
                            last_u = now
                            try:
                                if self.tray_icon is not None:
                                    self.tray_icon.title = "%s — %s %d%%" % (
                                        APP_NAME, tr("загрузка обновления", "downloading update"),
                                        min(100, int(got * 100 / total)))
                            except Exception:
                                pass
                if got < 100000 or (total > 0 and got < total):
                    raise RuntimeError(tr("файл загружен не полностью", "incomplete download"))
                ok = True
            except Exception as e:
                msg = str(e) or e.__class__.__name__
            try:
                self.root.after(0, lambda: self._update_downloaded(ok, dest, msg, ver))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _update_downloaded(self, ok, dest, err, ver):
        self._tray_key = None
        try:
            self._update_ui(self.engine.snapshot())
        except Exception:
            pass
        if self.closing:
            return
        if not ok:
            messagebox.showerror(APP_NAME, tr("Не удалось скачать обновление.\n%s",
                                              "Could not download the update.\n%s") % err,
                                 parent=self.root)
            return
        if messagebox.askyesno(APP_NAME,
                               tr("Обновление %s загружено.\n\nЗакрыть приложение и запустить установщик?",
                                  "Update %s has been downloaded.\n\nClose the app and start the installer?")
                               % ver, parent=self.root):
            self.quit_app(launch=dest)

    def _download_hotfix(self, asset, ver):
        url = asset["url"]
        total = int(asset.get("size") or 0)

        def work():
            import urllib.request
            ok, msg = False, ""
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "HP-Charge-Limit/%s" % APP_VERSION})
                with urllib.request.urlopen(req, timeout=20) as r:
                    raw = r.read(1048577)
                if len(raw) > 1048576:
                    raise RuntimeError(tr("файл исправления слишком большой", "the fix file is too large"))
                if total > 0 and len(raw) < total:
                    raise RuntimeError(tr("файл загружен не полностью", "incomplete download"))
                text = raw.decode("utf-8")
                if len(text) < 20000 or "def main(" not in text:
                    raise RuntimeError(tr("файл исправления повреждён", "the fix file is corrupted"))
                if parse_version(source_version(text)) != parse_version(ver):
                    raise RuntimeError(tr("версия исправления не совпадает с релизом",
                                          "the fix version does not match the release"))
                compile(text, "hp_charge_limit.pyw", "exec")
                base, py_path, _log = hotfix_paths()
                os.makedirs(base, exist_ok=True)
                tmp = py_path + ".tmp"
                with open(tmp, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                os.replace(tmp, py_path)
                ok = True
            except Exception as e:
                msg = str(e) or e.__class__.__name__
            try:
                self.root.after(0, lambda: self._hotfix_downloaded(ok, msg, ver))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _hotfix_downloaded(self, ok, err, ver):
        if self.closing:
            return
        if not ok:
            messagebox.showerror(APP_NAME, tr("Не удалось загрузить исправление.\n%s",
                                              "Could not download the fix.\n%s") % err,
                                 parent=self.root)
            return
        if messagebox.askyesno(APP_NAME,
                               tr("Исправление %s загружено.\n\nПерезапустить приложение, чтобы применить его сейчас?\n"
                                  "При ответе «Нет» оно применится при следующем запуске.",
                                  "Fix %s has been downloaded.\n\nRestart the app to apply it now?\n"
                                  "If you choose No, it will be applied on the next start.") % ver,
                               parent=self.root):
            self.quit_app(launch=sys.executable, restart=True)

    def _notify_calib(self, prev, stage):
        if prev == "charge" and stage == "discharge":
            msg = tr("Батарея заряжена на 100%. Отключите зарядное устройство и разряжайте до 5–10%.",
                     "Battery is charged to 100%. Unplug the charger and discharge to 5–10%.")
        elif prev == "discharge" and stage == "recharge":
            msg = tr("Заряд низкий. Подключите зарядное устройство и зарядите до 100% без прерываний.",
                     "Charge is low. Plug in the charger and charge to 100% without interruptions.")
        elif prev == "recharge" and stage is None:
            msg = tr("Калибровка завершена. Лимит заряда снова действует.",
                     "Calibration complete. The charge limit is active again.")
        else:
            return
        if self.tray_icon is not None:
            try:
                self.tray_icon.notify(msg, APP_NAME)
            except Exception:
                pass

    def _tick(self):
        if self.closing:
            return
        try:
            snap = self.engine.snapshot()
            stage = (snap.get("calib") or {}).get("stage")
            if self._calib_stage != "__init__" and stage != self._calib_stage:
                self._notify_calib(self._calib_stage, stage)
            self._calib_stage = stage
            jump = snap.get("calib_jump") or {}
            jump_at = jump.get("at")
            if jump_at != self._jump_seen:
                self._jump_seen = jump_at
                if jump_at and self.tray_icon is not None:
                    try:
                        self.tray_icon.notify(
                            tr("Скачок заряда %d→%d%% — рекомендуется калибровка батареи",
                               "Charge jump %d→%d%% — battery calibration recommended")
                            % (int(jump.get("from", 0)), int(jump.get("to", 0))), APP_NAME)
                    except Exception:
                        pass
            self._update_ui(snap)
            if self.page == 1:
                self._update_details(snap)
            elif self.page == 2:
                self._update_calib(snap)
            elif self.page == 3:
                self._update_hist(snap)
        finally:
            if not self.closing:
                self.root.after(200, self._tick)

    # ---------- вкладки ----------

    def _hit_tab(self, x, y):
        if TAB_Y1 <= y <= TAB_Y2 and TAB_X1 <= x <= TAB_X2:
            w = (TAB_X2 - TAB_X1) / float(len(TAB_LABELS))
            return min(len(TAB_LABELS) - 1, max(0, int((x - TAB_X1) / w)))
        return -1

    def _hit_lang(self, x, y):
        if 710 <= y <= 732 and 540 <= x <= 602:
            return "en" if x >= 574 else "ru"
        return None

    def _switch_lang(self, lang):
        if lang not in ("ru", "en") or lang == _LANG:
            return
        try:
            self.engine.set_lang_cfg(lang)
        except Exception:
            pass
        set_lang(lang)
        for idx, cv, fn in ((0, self.canvas, self._base_charge),
                            (1, self.canvas_d, self._base_details),
                            (2, self.canvas_c, self._base_calib),
                            (3, self.canvas_h, self._base_hist)):
            try:
                cv.delete("all")
            except Exception:
                pass
            self._make_page(idx, cv, fn)
        if self.tray_icon is not None:
            try:
                self.tray_icon.update_menu()
            except Exception:
                pass
        self._tray_key = None
        snap = self.engine.snapshot()
        self._update_ui(snap)
        if self.page == 1:
            self._update_details(snap)
        elif self.page == 2:
            self._update_calib(snap)
        elif self.page == 3:
            self._update_hist(snap)

    def switch_page(self, idx):
        if idx == self.page or idx not in (0, 1, 2, 3):
            return
        self.page = idx
        for attr, canvas in (("_cursor", self.canvas), ("_d_cursor", self.canvas_d),
                             ("_c_cursor", self.canvas_c), ("_h_cursor", self.canvas_h)):
            setattr(self, attr, "")
            try:
                canvas.configure(cursor="")
            except Exception:
                pass
        for i, cv in ((0, self.canvas), (1, self.canvas_d), (2, self.canvas_c), (3, self.canvas_h)):
            if i == idx:
                cv.place(x=0, y=0, width=self.W, height=self.H)
            else:
                cv.place_forget()
        self.engine.set_want_details(idx == 1)
        snap = self.engine.snapshot()
        self._snap = snap
        if idx == 1:
            self._update_details(snap)
        elif idx == 2:
            self._update_calib(snap)
        elif idx == 3:
            self._update_hist(snap)
        else:
            self._update_ui(snap)

    def _set_cursor(self, attr, canvas, cur):
        if getattr(self, attr) != cur:
            setattr(self, attr, cur)
            try:
                canvas.configure(cursor=cur)
            except Exception:
                pass

    def _hit_report(self, x, y):
        x1, y1, x2, y2 = REPORT_BTN
        return x1 <= x <= x2 and y1 <= y <= y2

    def _hit_update_btn(self, x, y):
        x1, y1, x2, y2 = UPDATE_BTN
        return x1 <= x <= x2 and y1 <= y <= y2

    def on_motion_d(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        cur = "hand2" if (self._hit_tab(x, y) >= 0 or self._hit_report(x, y)
                          or self._hit_update_btn(x, y) or self._hit_lang(x, y)) else ""
        self._set_cursor("_d_cursor", self.canvas_d, cur)

    def on_click_d(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        tab = self._hit_tab(x, y)
        if tab >= 0:
            self.switch_page(tab)
            return
        lg = self._hit_lang(x, y)
        if lg:
            self._switch_lang(lg)
            return
        if self._hit_report(x, y):
            self._open_report()
        elif self._hit_update_btn(x, y):
            self._check_updates(True)

    def _open_report(self):
        def work():
            ok = False
            try:
                path = os.path.join(tempfile.gettempdir(), "HP-Charge-Limit-battery-report.html")
                subprocess.run(["powercfg", "/batteryreport", "/output", path],
                               capture_output=True, creationflags=CREATE_NO_WINDOW)
                if os.path.exists(path):
                    os.startfile(path)
                    ok = True
            except Exception:
                ok = False
            if not ok:
                try:
                    self.root.after(0, self._report_failed)
                except Exception:
                    pass
        threading.Thread(target=work, daemon=True).start()

    def _report_failed(self):
        if self.closing:
            return
        if self._d_footer_job is not None:
            try:
                self.root.after_cancel(self._d_footer_job)
            except Exception:
                pass
        self._d_footer_msg = tr("Не удалось создать отчёт", "Failed to create the report")
        self._update_details(self.engine.snapshot())

        def restore():
            self._d_footer_job = None
            self._d_footer_msg = None
            if not self.closing and self.page == 1:
                self._update_details(self.engine.snapshot())
        self._d_footer_job = self.root.after(4000, restore)

    def _hit_cal_btn(self, x, y):
        x1, y1, x2, y2 = CAL_BTN
        return x1 <= x <= x2 and y1 <= y <= y2

    def _hit_cal_help(self, x, y):
        cx, cy, r = CAL_HELP
        return (x - cx) ** 2 + (y - cy) ** 2 <= (r + 4) ** 2

    def _render_calib_help(self):
        ui = self.ui
        MW = W_L
        pad = 34
        inner_w = MW - 2 * pad
        items = []
        title_y = 30.0
        y = title_y + 26.0 + 10.0
        body_pt, head_pt = 9, 10
        lh = body_pt * 4.0 / 3.0 * 1.45
        for kind, text in calib_help_sections():
            if kind == "h":
                y += 7.0
                items.append(("h", text, y))
                y += 22.0
            else:
                lines = wrap_text(ui, text, body_pt, False, inner_w)
                items.append(("p", lines, y))
                y += len(lines) * lh + 4.0
        bx1, bx2 = (MW - 180) / 2.0, (MW + 180) / 2.0
        by1 = y + 12.0
        by2 = by1 + 42.0
        H = int(round(by2 + 26.0))
        img = Image.new("RGB", (ui.bw, int(round(H * ui.k))), BG)
        L = Layer(img, ui.k, ui)
        L.rrect(12, 12, MW - 12, H - 12, 20, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(pad, title_y, calib_help_title(), 13, TEXT, bold=True, anchor="la")
        for kind, content, iy in items:
            if kind == "h":
                L.text(pad, iy, content, head_pt, TEXT, bold=True, anchor="la")
            else:
                for j, ln in enumerate(content):
                    L.text(pad, iy + j * lh, ln, body_pt, TEXT2, anchor="la")
        L.rrect(bx1, by1, bx2, by2, 21, fill=ACCENT)
        L.text(MW / 2.0, (by1 + by2) / 2.0, tr("Понятно", "Got it"), 10.5, "#ffffff", bold=True, anchor="mm")
        out = img.resize((self.s(MW), self.s(H)), Image.BOX)
        return out, H, (bx1, by1, bx2, by2)

    def _open_calib_help(self):
        try:
            w = getattr(self, "_help_win", None)
            if w is not None and w.winfo_exists():
                w.lift()
                w.focus_set()
                return
        except Exception:
            self._help_win = None
        out, H, (bx1, by1, bx2, by2) = self._render_calib_help()
        width = self.s(W_L)
        height = self.s(H)
        top = tk.Toplevel(self.root)
        top.withdraw()
        top.title(calib_help_title())
        top.configure(bg=BG)
        top.resizable(False, False)
        try:
            top.iconbitmap(ICON_PATH)
        except Exception:
            pass
        cv = tk.Canvas(top, width=width, height=height, bg=BG, highlightthickness=0, bd=0, cursor="")
        cv.pack()
        photo = ImageTk.PhotoImage(out)
        cv.create_image(0, 0, anchor="nw", image=photo)
        cv.photo = photo

        def close(event=None):
            try:
                top.grab_release()
            except Exception:
                pass
            self._help_win = None
            try:
                top.destroy()
            except Exception:
                pass

        def on_move(ev):
            x, y = ev.x / self.scale, ev.y / self.scale
            inside = bx1 <= x <= bx2 and by1 <= y <= by2
            cv.configure(cursor="hand2" if inside else "")

        def on_click(ev):
            x, y = ev.x / self.scale, ev.y / self.scale
            if bx1 <= x <= bx2 and by1 <= y <= by2:
                close()

        cv.bind("<Button-1>", on_click)
        cv.bind("<Motion>", on_move)
        top.bind("<Escape>", close)
        top.bind("<Return>", close)
        top.protocol("WM_DELETE_WINDOW", close)
        self.root.update_idletasks()
        rx = self.root.winfo_rootx()
        ry = self.root.winfo_rooty()
        rw = self.root.winfo_width()
        rh = self.root.winfo_height()
        px = rx + max(0, (rw - width) // 2)
        py = ry + max(0, (rh - height) // 2)
        top.geometry("%dx%d+%d+%d" % (width, height, px, py))
        top.transient(self.root)
        top.deiconify()
        top.lift()
        try:
            top.grab_set()
        except Exception:
            pass
        top.focus_force()
        self._help_win = top

    def on_motion_c(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        cur = "hand2" if (self._hit_tab(x, y) >= 0 or self._hit_cal_btn(x, y)
                          or self._hit_cal_help(x, y) or self._hit_lang(x, y)) else ""
        self._set_cursor("_c_cursor", self.canvas_c, cur)

    def on_click_c(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        tab = self._hit_tab(x, y)
        if tab >= 0:
            self.switch_page(tab)
            return
        lg = self._hit_lang(x, y)
        if lg:
            self._switch_lang(lg)
            return
        if self._hit_cal_help(x, y):
            self._open_calib_help()
            return
        if self._hit_cal_btn(x, y):
            snap = self.engine.snapshot()
            if snap.get("calib") is None:
                self.engine.start_calibration()
            else:
                self.engine.cancel_calibration()
            snap = self.engine.snapshot()
            self._calib_stage = (snap.get("calib") or {}).get("stage")
            self._update_calib(snap)

    # ---------- вкладка «История» ----------

    def _hit_export(self, x, y):
        x1, y1, x2, y2 = HIST_EXPORT_BTN
        return x1 <= x <= x2 and y1 <= y <= y2

    def on_motion_h(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        cur = "hand2" if (self._hit_tab(x, y) >= 0 or self._hit_export(x, y)
                          or self._hit_lang(x, y)) else ""
        self._set_cursor("_h_cursor", self.canvas_h, cur)

    def on_click_h(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        tab = self._hit_tab(x, y)
        if tab >= 0:
            self.switch_page(tab)
            return
        lg = self._hit_lang(x, y)
        if lg:
            self._switch_lang(lg)
            return
        if self._hit_export(x, y):
            self._export_csv()

    def _export_csv(self):
        src = HISTORY_PATH
        try:
            has_data = os.path.exists(src) and os.path.getsize(src) > 0
        except OSError:
            has_data = False
        if not has_data:
            messagebox.showinfo(APP_NAME, tr("История пока пуста — записей нет.",
                                             "History is empty — nothing to export."),
                                parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title=tr("Экспорт истории", "Export history"),
            defaultextension=".csv", initialfile="hp-charge-limit-history.csv",
            filetypes=[("CSV", "*.csv"), ("*.*", "*.*")])
        if not path:
            return
        try:
            shutil.copyfile(src, path)
            messagebox.showinfo(APP_NAME, tr("История экспортирована:\n%s", "History exported:\n%s") % path,
                                parent=self.root)
        except Exception as e:
            messagebox.showerror(APP_NAME, tr("Не удалось сохранить файл.\n%s",
                                              "Could not save the file.\n%s") % e,
                                 parent=self.root)

    # ---------- ввод ----------

    def _hit_toggle(self, x, y):
        return 520 <= x <= 592 and 200 <= y <= 246

    def _hit_row(self, x, y):
        if 30 <= x <= 590 and ROWS_Y0 <= y < ROWS_Y0 + ROW_H * N_ROWS:
            return int((y - ROWS_Y0) // ROW_H)
        return -1

    def _hit_slider(self, x, y):
        if SX0 - 16 <= x <= SX1 + 16:
            if abs(y - SL_STOP_CY) <= 18:
                return "stop"
            if abs(y - SL_RESUME_CY) <= 18:
                return "resume"
        return None

    def _hit_auto(self, x, y):
        return 16 <= x <= 340 and 646 <= y <= 678

    def _hit_traychk(self, x, y):
        return 16 <= x <= 430 and 678 <= y <= 710

    def on_motion(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        calib_active = self.engine.snapshot().get("calib") is not None
        cur = ""
        if self._drag is not None or (not calib_active and self._hit_slider(x, y)):
            cur = "hand2"
        elif (self._hit_auto(x, y) or self._hit_traychk(x, y)
              or self._hit_tab(x, y) >= 0 or self._hit_lang(x, y)):
            cur = "hand2"
        elif not calib_active and (self._hit_toggle(x, y) or self._hit_row(x, y) >= 0):
            cur = "hand2"
        self._set_cursor("_cursor", self.canvas, cur)

    def on_click(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        tab = self._hit_tab(x, y)
        if tab >= 0:
            self.switch_page(tab)
            return
        lg = self._hit_lang(x, y)
        if lg:
            self._switch_lang(lg)
            return
        snap = self.engine.snapshot()
        calib_active = snap.get("calib") is not None
        if self._hit_auto(x, y):
            self._toggle_autostart()
        elif self._hit_traychk(x, y):
            self.engine.apply(minimize_to_tray=not snap["minimize_to_tray"])
            self._update_ui(self.engine.snapshot())
        elif calib_active:
            return
        elif self._hit_toggle(x, y):
            self.engine.apply(limit=not snap["limit"])
            self._update_ui(self.engine.snapshot())
        elif self._hit_row(x, y) >= 0:
            self.select_row(self._hit_row(x, y))
        elif self._hit_slider(x, y):
            self._drag = self._hit_slider(x, y)
            self._apply_slider(x)

    def select_row(self, j):
        if self.engine.snapshot().get("calib") is not None:
            self.show_window()
            self.switch_page(2)
            return
        if j == 0:
            self.engine.apply(limit=False)
        elif j == 1:
            self.engine.apply(limit=True, preset="balanced",
                              stop=PRESETS["balanced"][0], resume=PRESETS["balanced"][1])
        elif j == 2:
            self.engine.apply(limit=True, preset="max",
                              stop=PRESETS["max"][0], resume=PRESETS["max"][1])
        elif j == 3:
            self.engine.apply(limit=True, preset="custom")
        self._update_ui(self.engine.snapshot())

    def on_drag(self, ev):
        if self._drag is None:
            return
        self._apply_slider(ev.x / self.scale)

    def on_release(self, ev):
        self._drag = None

    def _apply_slider(self, x):
        key = self._drag
        if key is None:
            return
        snap = self.engine.snapshot()
        if snap.get("calib") is not None:
            self._drag = None
            return
        stop, resume = snap["stop"], snap["resume"]
        x = _clamp(x, SX0, SX1)
        v = int(round(SL_MIN + (x - SX0) * (SL_MAX - SL_MIN) / float(SX1 - SX0)))
        if key == "stop":
            v = _clamp(v, STOP_MIN, STOP_MAX)
            if v == stop and snap["preset"] == "custom" and snap["limit"]:
                return
            nr = resume if resume <= v - RESUME_GAP else max(RESUME_MIN, v - RESUME_GAP)
            self.engine.apply(limit=True, preset="custom", stop=v, resume=nr)
        else:
            hi = max(RESUME_MIN, stop - RESUME_GAP)
            v = _clamp(v, RESUME_MIN, hi)
            if v == resume and snap["preset"] == "custom" and snap["limit"]:
                return
            self.engine.apply(limit=True, preset="custom", stop=stop, resume=v)
        self._update_ui(self.engine.snapshot())

    # ---------- автозапуск ----------

    def _query_autostart(self):
        def work():
            val = autostart_enabled()
            try:
                self.root.after(0, lambda: self._set_auto_state(val))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _set_auto_state(self, val):
        self.auto_state = bool(val)
        if not self.closing:
            self._redraw_charge()

    def _toggle_autostart(self):
        if self.auto_busy:
            return
        self.auto_busy = True
        self._redraw_charge()
        target = not bool(self.auto_state)

        def work():
            set_autostart(target)
            val = autostart_enabled()
            ok = (val == target)

            def done():
                self.auto_busy = False
                self.auto_state = val
                if self.closing:
                    return
                self._redraw_charge()
                if not ok:
                    self._flash_footer(tr("Не удалось изменить автозапуск", "Failed to change autostart"))
            try:
                self.root.after(0, done)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _flash_footer(self, text):
        if self._footer_job is not None:
            try:
                self.root.after_cancel(self._footer_job)
            except Exception:
                pass
        self._footer_msg = text
        self._redraw_charge()

        def restore():
            self._footer_job = None
            self._footer_msg = None
            self._redraw_charge()
        self._footer_job = self.root.after(4000, restore)


def main():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            set_lang(json.load(f).get("lang", "ru"))
    except Exception:
        pass
    if not acquire_single_instance():
        focus_existing()
        return
    if not is_admin():
        if relaunch_elevated():
            release_single_instance()
            return
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(APP_NAME, tr("Для управления зарядом нужны права администратора.",
                                          "Administrator rights are required to control charging."))
        return
    start_hidden = "--minimized" in sys.argv[1:]
    try:
        bridge = WmiBridge(WORKER_PATH)
    except Exception as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(APP_NAME, tr("Не удалось подключиться к HP WMI (hpqBIntM).\n%s",
                                          "Failed to connect to HP WMI (hpqBIntM).\n%s") % e)
        return
    engine = Engine(bridge)
    engine.start()
    app = App(engine, start_hidden=start_hidden)
    app.root.mainloop()


if __name__ == "__main__":
    run_hotfix()
    main()
