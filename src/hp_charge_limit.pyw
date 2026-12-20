# -*- coding: utf-8 -*-
r"""HP Charge Limit — лимит заряда батареи для HP 255 G8.

Управляет зарядом через фирменный ACPI-интерфейс HP (root\WMI hpqBIntM,
команда 0x2B -> GBCC/SBCC). Трей, фоновая работа, настраиваемые пороги.
"""

import ctypes
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import messagebox

from PIL import Image, ImageDraw, ImageFont, ImageTk

APP_NAME = "HP Charge Limit"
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
FOOTER_DEFAULT = "Выход через меню в трее отключает лимит и включает обычный заряд"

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
TAB_LABELS = ("Заряд", "Детали", "Калибровка")
REPORT_BTN = (190, 650, 430, 684)
DETAILS_FOOTER = "Данные контроллера батареи · обновляются автоматически"
CAL_SWITCH_PCT = 10
CAL_BTN = (40, 528, 580, 576)
CAL_STEPS = (
    ("charge", "Полный заряд", "Зарядите батарею до 100%"),
    ("discharge", "Полная разрядка", "Отключите зарядку и разряжайте до 5–10%"),
    ("recharge", "Заряд до 100%", "Подключите зарядку и зарядите без прерываний"),
)
CAL_STAGES = ("charge", "discharge", "recharge")
CAL_JUMP_PCT = 4
CAL_JUMP_WINDOW = 15.0
CALIB_DUE_DAYS = 90
DETAILS_FG_SEC = 2.0
DETAILS_BG_SEC = 15.0
DETAIL_ROWS = (
    ("name", "Название"),
    ("design", "Заявленная ёмкость"),
    ("full", "Максимальный заряд"),
    ("remain", "Текущий заряд"),
    ("wear", "Износ батареи"),
    ("voltage", "Напряжение"),
    ("power", "Мощность заряда/разряда"),
    ("cycles", "Всего циклов разряда"),
    ("serial", "Серийный номер"),
    ("cal_date", "Дата последней калибровки"),
    ("cal_count", "Калибровок выполнено"),
)

ROWS = [
    ("Полный заряд", "Без ограничения · зарядка до 100%"),
    ("Сбалансированный", "Остановка на 79% · возобновление ниже 75%"),
    ("Максимум здоровья", "Остановка на 60% · возобновление ниже 55%"),
    ("Свои настройки", ""),
]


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
        self.pct = -1
        self.ac = False
        self.life = None
        self.fw = None
        self.error = None
        self.details = None
        self._want_details = False
        self._last_details = 0.0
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
        return {"limit": limit, "preset": preset, "stop": stop, "resume": resume,
                "minimize_to_tray": bool(data.get("minimize_to_tray", True)),
                "calib": calib, "calib_last": calib_last, "calib_count": calib_count,
                "calib_jump": calib_jump, "first_run": first_run}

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
                           "first_run": self.first_run}, f)
        except Exception:
            pass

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
                    "first_run": self.first_run,
                    "fw": self.fw, "error": self.error,
                    "details": (dict(self.details) if self.details is not None else None)}

    def set_want_details(self, on):
        with self._lock:
            self._want_details = bool(on)
            if on:
                self._last_details = 0.0
        self._wake.set()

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
                tr = '"%s" --minimized' % sys.executable
            else:
                exe = sys.executable
                pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
                if os.path.exists(pyw):
                    exe = pyw
                script = os.path.join(APP_DIR, "hp_charge_limit.pyw")
                tr = '"%s" "%s" --minimized' % (exe, script)
            r = subprocess.run(["schtasks", "/Create", "/F", "/TN", TASK_NAME,
                                "/SC", "ONLOGON", "/RL", "HIGHEST", "/TR", tr],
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
            main = "Калибровка: заряд до 100%"
            sub = ("Заряжается · сейчас %d%%" % p) if ac else "Подключите зарядное устройство · %d%%" % p
            color = WARN
        elif stage == "discharge":
            if ac:
                main = "Калибровка: отключите зарядку"
                sub = "Разряжайте батарею до 5–10%"
            else:
                main = "Калибровка: разрядка · %d%%" % p
                sub = "Дождитесь 5–10% (можно до выключения)"
            color = WARN
        else:
            main = "Калибровка: заряд до 100%"
            sub = ("Заряжается · сейчас %d%% · не отключайте" % p) if ac else "Подключите зарядное устройство"
            color = WARN if ac else DANGER
        sub_color = TEXT2
        if error:
            sub = error
            sub_color = DANGER
        return main, sub, color, sub_color
    if limit:
        if ac:
            if fw_is_inhibit(fw):
                main = "Заряд остановлен на %d%%" % max(pct, 0)
                sub = "Лимит %d%% активен · возобновление ниже %d%%" % (stop, resume)
                color = GOOD
            else:
                main = "Зарядка до %d%%…" % stop
                sub = "Остановится на %d%%, возобновится ниже %d%%" % (stop, resume)
                color = WARN
        else:
            main = "Работа от батареи"
            sub = "Лимит %d%% сработает при подключении к сети" % stop
            color = TEXT3
    else:
        if ac:
            if pct >= 100:
                main = "Батарея заряжена на 100%"
                sub = "Ограничение выключено · полный заряд"
                color = FULL
            else:
                main = "Зарядка до 100%…"
                sub = "Ограничение выключено · полный заряд"
                color = WARN
        else:
            main = "Работа от батареи"
            sub = "Ограничение выключено · полный заряд"
            color = TEXT3
    sub_color = TEXT2
    if error:
        sub = error
        sub_color = DANGER
    return main, sub, color, sub_color


def _fmt_spaces(n):
    return format(int(n), ",").replace(",", " ")


def format_details(d, calib_last="", calib_count=0):
    if not isinstance(d, dict):
        d = {}
    out = {}
    name = " ".join(x for x in (str(d.get("vendor") or "").strip(),
                                str(d.get("name") or "").strip()) if x)
    out["name"] = name or "Нет данных"
    design, full, remain = d.get("design"), d.get("full"), d.get("remain")
    out["design"] = ("%s мВт·ч" % _fmt_spaces(design)) if design and design > 0 else "Нет данных"
    out["full"] = ("%s мВт·ч" % _fmt_spaces(full)) if full and full > 0 else "Нет данных"
    out["remain"] = ("%s мВт·ч" % _fmt_spaces(remain)) if remain and remain > 0 else "Нет данных"
    if design and full and design > 0 and full > 0:
        wear = max(0.0, (1.0 - float(full) / float(design)) * 100.0)
        out["wear"] = ("%.1f" % wear).replace(".", ",") + " %"
    else:
        out["wear"] = "Нет данных"
    voltage = d.get("voltage")
    out["voltage"] = ("%s мВ" % _fmt_spaces(voltage)) if voltage and voltage > 0 else "Нет данных"
    cr = d.get("charge_rate") or 0
    dr = d.get("discharge_rate") or 0
    if d.get("charging") and cr > 0:
        out["power"] = ("%.1f" % (cr / 1000.0)).replace(".", ",") + " Вт (заряд)"
    elif dr > 0:
        out["power"] = ("%.1f" % (dr / 1000.0)).replace(".", ",") + " Вт (разряд)"
    elif d.get("charging") or d.get("discharging"):
        out["power"] = "Нет данных"
    else:
        out["power"] = "0 Вт"
    cyc = d.get("cycles")
    out["cycles"] = str(int(cyc)) if isinstance(cyc, (int, float)) else "Нет данных"
    serial = str(d.get("serial") or "").strip()
    out["serial"] = serial if serial and "*" not in serial else "Нет данных"
    out["cal_date"] = calib_last if calib_last else "Нет данных"
    out["cal_count"] = str(int(calib_count)) if calib_count else "Нет данных"
    return out


def calib_recommend(snap):
    if snap.get("calib") is not None:
        return None
    jump = snap.get("calib_jump")
    if isinstance(jump, dict) and jump.get("at"):
        try:
            return ("Рекомендуется калибровка: скачок заряда %d→%d%% (%s)"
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
            return ("Рекомендуется калибровка: прошло %d дн. с последней" % days, "days")
    elif int(snap.get("calib_count") or 0) == 0:
        first = parse(snap.get("first_run") or "")
        if first is not None:
            days = (today - first).days
            if days >= CALIB_DUE_DAYS:
                return ("Рекомендуется калибровка: прошло %d дн. без калибровки" % days, "never")
    return None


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
        self._last_tray_title = None
        self._calib_stage = "__init__"
        self._pages = {}
        self._bar = (156, 144, 428, 10)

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

        self._make_page(0, self.canvas, self._base_charge)
        self._make_page(1, self.canvas_d, self._base_details)
        self._make_page(2, self.canvas_c, self._base_calib)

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
        self.root.bind("<Unmap>", self._on_unmap)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close_window)

        self._init_tray()
        snap = self.engine.snapshot()
        self._calib_stage = (snap.get("calib") or {}).get("stage")
        self._jump_seen = (snap.get("calib_jump") or {}).get("at")
        self._update_ui(snap)
        self._query_autostart()
        self.root.after(200, self._tick)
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
        inner_w = (TAB_X2 - TAB_X1 - 6) / float(len(TAB_LABELS))
        cy = (TAB_Y1 + TAB_Y2) / 2.0
        for i, label in enumerate(TAB_LABELS):
            x0 = TAB_X1 + 3 + i * inner_w
            x1 = x0 + inner_w
            if i == active:
                L.rrect(x0, TAB_Y1 + 3, x1, TAB_Y2 - 3, 14, fill=ACCENT)
            L.text((x0 + x1) / 2.0, cy, label, 10,
                   ("#ffffff" if i == active else TEXT2), bold=(i == active), anchor="mm")

    def _base_charge(self, L):
        self._draw_tabs(L, 0)

        L.rrect(CX1, DA_Y1, CX2, DA_Y2, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.ring_bg(RING_CX, RING_CY, RING_R, RING_W, TRACK_BG)
        bx, by, bw, bh = self._bar
        L.rrect(bx, by, bx + bw, by + bh, 5, fill=TRACK_BG)

        L.rrect(CX1, DB_Y1, CX2, DB_Y2, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 223, "Защита батареи", 12, TEXT, bold=True, anchor="lm")

        L.rrect(CX1, DC_Y1, CX2, DC_Y2, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 486, "Свои пороги", 12, TEXT, bold=True, anchor="lm")
        L.text(584, 487, "изменение включает «Свои настройки»", 8, TEXT3, anchor="rm")
        for key, cy, label in (("stop", SL_STOP_CY, "Останавливать заряд при"),
                               ("resume", SL_RESUME_CY, "Возобновлять заряд ниже")):
            L.text(40, cy - 27, label, 9, TEXT2, anchor="lm")
            L.rrect(SX0, cy - 3, SX1, cy + 3, 3, fill=TRACK_BG)
        for v in SL_AXIS:
            x = SX0 + (v - SL_MIN) / float(SL_MAX - SL_MIN) * (SX1 - SX0)
            anchor = "lm" if v == SL_MIN else ("rm" if v == SL_MAX else "mm")
            L.text(x, SL_AXIS_Y, "%d%%" % v, 8, TEXT3, anchor=anchor)

        L.text(52, 662, "Запускать при входе в Windows (служба)", 10, TEXT2, anchor="lm")
        L.text(52, 694, "Уходить в трей при закрытии и сворачивании", 10, TEXT2, anchor="lm")

    def _base_details(self, L):
        self._draw_tabs(L, 1)
        L.rrect(CX1, 58, CX2, 176, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.ring_bg(86, 117, 40, 9, TRACK_BG)
        L.rrect(CX1, 186, CX2, 636, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 214, "Подробная информация о батарее", 12, TEXT, bold=True, anchor="lm")
        L.line(40, 232, 580, 232, CARD_BORDER, 1)
        for i, (key, label) in enumerate(DETAIL_ROWS):
            L.text(40, 260 + 34 * i, label, 9, TEXT2, anchor="lm")
        x1, y1, x2, y2 = REPORT_BTN
        L.rrect(x1, y1, x2, y2, 17, fill=CARD, outline=CARD_BORDER, width=1)
        L.text((x1 + x2) / 2.0, (y1 + y2) / 2.0, "Отчёт батареи Windows", 10, ACCENT,
               bold=True, anchor="mm")

    def _base_calib(self, L):
        self._draw_tabs(L, 2)
        L.rrect(CX1, 58, CX2, 178, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(40, 86, "Калибровка батареи", 12, TEXT, bold=True, anchor="lm")
        L.text(40, 118, "Калибровка уточняет показания контроллера заряда.", 9, TEXT2, anchor="lm")
        L.text(40, 140, "Полный цикл: 100% → низкий заряд → 100% без прерываний.", 9, TEXT2, anchor="lm")

        L.rrect(CX1, 188, CX2, 500, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)

        L.rrect(CX1, 510, CX2, 636, CARD_R, fill=CARD, outline=CARD_BORDER, width=1)
        L.text(310, 714, "Калибровка не восстанавливает износ — она уточняет показания заряда",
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
        return FOOTER_DEFAULT, TEXT3

    def _charge_key(self, snap):
        main, sub, color, sub_color = status_view(snap)
        calib = snap.get("calib")
        return (snap["pct"], snap["ac"], snap["limit"], snap["preset"], snap["stop"],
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

        L.text(584, 78, ("Питание от сети" if ac else "От батареи"), 8, TEXT3, anchor="rm")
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
        for j, (title, sub) in enumerate(ROWS):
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
                L.text(72, y0 + 34, "Остановка на %d%% · возобновление ниже %d%%" % (stop, resume),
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
            vtuple = tuple(vals[k] for k, _ in DETAIL_ROWS)
        rec = calib_recommend(snap)
        return (pct, snap["limit"], (calib or {}).get("stage"), main, sub, sub_color, color,
                tstr, vtuple, self._d_footer_msg, rec[0] if rec else "")

    @staticmethod
    def _life_text(life):
        if life:
            h = life // 3600
            m = (life % 3600) // 60
            if h and m:
                return "Остаточное время: %d ч %02d мин" % (h, m)
            if h:
                return "Остаточное время: %d ч" % h
            return "Остаточное время: %d мин" % max(1, m)
        return "Остаточное время: —"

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
            vals = {k: "…" for k, _ in DETAIL_ROWS}
        else:
            vals = format_details(det, snap.get("calib_last") or "", snap.get("calib_count") or 0)
        for i, (key, label) in enumerate(DETAIL_ROWS):
            L.text(580, 260 + 34 * i, vals[key], 10, TEXT, bold=True, anchor="rm")
        rec = calib_recommend(snap)
        if self._d_footer_msg:
            ftxt, fcol = self._d_footer_msg, DANGER
        elif rec:
            ftxt, fcol = "Рекомендуется калибровка · подробнее во вкладке «Калибровка»", WARN
        else:
            ftxt, fcol = DETAILS_FOOTER, TEXT3
        L.text(310, 714, ftxt, 8, fcol, anchor="mm")

    def _update_details(self, snap):
        if self.closing:
            return
        self._render_page(1, self._details_key(snap), self._dyn_details, snap)

    # ---------- динамика: вкладка «Калибровка» ----------

    def _calib_key(self, snap):
        calib = snap.get("calib")
        rec = calib_recommend(snap)
        return ((calib or {}).get("stage"), snap["pct"], snap["ac"],
                snap.get("calib_last") or "", int(snap.get("calib_count") or 0),
                rec[0] if rec else "")

    def _dyn_calib(self, L, snap):
        calib = snap.get("calib")
        stage = calib.get("stage") if calib else None
        pct = snap["pct"]
        ac = snap["ac"]
        idx = {"charge": 0, "discharge": 1, "recharge": 2}.get(stage, -1)
        for i, (st, title, desc) in enumerate(CAL_STEPS):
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
            prompt = "Нажмите «Начать калибровку» — потребуется несколько часов."
            pcol = TEXT2
        elif stage == "charge":
            prompt = ("Шаг 1: заряжайте до 100%% · сейчас %d%%" % p) if ac else \
                     ("Шаг 1: подключите зарядное устройство · сейчас %d%%" % p)
            pcol = ACCENT
        elif stage == "discharge":
            prompt = "Шаг 2: отключите зарядное устройство" if ac else \
                     ("Шаг 2: разряжайте батарею до 5–10%% · сейчас %d%%" % p)
            pcol = WARN
        else:
            prompt = ("Шаг 3: заряжайте без прерываний до 100%% · сейчас %d%%" % p) if ac else \
                     ("Шаг 3: подключите зарядное устройство · сейчас %d%%" % p)
            pcol = ACCENT if ac else DANGER
        L.text(40, 474, prompt, 9, pcol, bold=True, anchor="lm")

        x1, y1, x2, y2 = CAL_BTN
        if calib is None:
            L.rrect(x1, y1, x2, y2, 24, fill=ACCENT)
            L.text((x1 + x2) / 2.0, (y1 + y2) / 2.0, "Начать калибровку", 11, "#ffffff",
                   bold=True, anchor="mm")
        else:
            L.rrect(x1, y1, x2, y2, 24, fill=CARD, outline=DANGER, width=1.5)
            L.text((x1 + x2) / 2.0, (y1 + y2) / 2.0, "Отменить калибровку", 11, DANGER,
                   bold=True, anchor="mm")

        last = snap.get("calib_last") or ""
        cnt = int(snap.get("calib_count") or 0)
        if cnt > 0 and last:
            last_txt = "Последняя калибровка: %s · выполнено: %d" % (last, cnt)
        else:
            last_txt = "Калибровка ещё не выполнялась"
        L.text(40, 596, last_txt, 9, TEXT2, anchor="lm")
        if calib is None:
            hint = "Лимит не изменится. На время калибровки он временно отключается."
        else:
            hint = "Лимит заряда временно отключён и вернётся после калибровки."
        L.text(40, 620, hint, 8, TEXT3, anchor="lm")

    def _update_calib(self, snap):
        if self.closing:
            return
        self._render_page(2, self._calib_key(snap), self._dyn_calib, snap)

    # ---------- трей ----------

    @staticmethod
    def _tray_image():
        im = Image.open(ICON_PATH)
        im.load()
        return im.convert("RGBA").resize((64, 64), Image.LANCZOS)

    def _init_tray(self):
        try:
            import pystray
            image = self._tray_image()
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
                pystray.MenuItem("Открыть", on_open, default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Полный заряд (100%)", on_row(0), checked=chk_full),
                pystray.MenuItem("Сбалансированный (79%)", on_row(1), checked=chk_bal),
                pystray.MenuItem("Максимум здоровья (60%)", on_row(2), checked=chk_max),
                pystray.MenuItem("Калибровка батареи…", on_calib),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Выход", on_quit),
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
                self.tray_icon.notify("Приложение продолжает работать в трее — лимит заряда действует", APP_NAME)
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

    def quit_app(self):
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
        if pct >= 0:
            tt = "HP Charge Limit — %d%%" % pct
            if tt != self._last_tray_title:
                self._last_tray_title = tt
                if self.tray_icon is not None:
                    try:
                        self.tray_icon.title = tt
                    except Exception:
                        pass
        target_t = 1.0 if (snap["limit"] and snap.get("calib") is None) else 0.0
        if self._anim_job is None and abs(self.t - target_t) > 1e-6:
            self._animate_to(target_t)
        self._redraw_charge()

    def _notify_calib(self, prev, stage):
        if prev == "charge" and stage == "discharge":
            msg = "Батарея заряжена на 100%. Отключите зарядное устройство и разряжайте до 5–10%."
        elif prev == "discharge" and stage == "recharge":
            msg = "Заряд низкий. Подключите зарядное устройство и зарядите до 100% без прерываний."
        elif prev == "recharge" and stage is None:
            msg = "Калибровка завершена. Лимит заряда снова действует."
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
                            "Скачок заряда %d→%d%% — рекомендуется калибровка батареи"
                            % (int(jump.get("from", 0)), int(jump.get("to", 0))), APP_NAME)
                    except Exception:
                        pass
            self._update_ui(snap)
            if self.page == 1:
                self._update_details(snap)
            elif self.page == 2:
                self._update_calib(snap)
        finally:
            if not self.closing:
                self.root.after(200, self._tick)

    # ---------- вкладки ----------

    def _hit_tab(self, x, y):
        if TAB_Y1 <= y <= TAB_Y2 and TAB_X1 <= x <= TAB_X2:
            w = (TAB_X2 - TAB_X1) / float(len(TAB_LABELS))
            return min(len(TAB_LABELS) - 1, max(0, int((x - TAB_X1) / w)))
        return -1

    def switch_page(self, idx):
        if idx == self.page or idx not in (0, 1, 2):
            return
        self.page = idx
        for attr, canvas in (("_cursor", self.canvas), ("_d_cursor", self.canvas_d),
                             ("_c_cursor", self.canvas_c)):
            setattr(self, attr, "")
            try:
                canvas.configure(cursor="")
            except Exception:
                pass
        for i, cv in ((0, self.canvas), (1, self.canvas_d), (2, self.canvas_c)):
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

    def on_motion_d(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        cur = "hand2" if (self._hit_tab(x, y) >= 0 or self._hit_report(x, y)) else ""
        self._set_cursor("_d_cursor", self.canvas_d, cur)

    def on_click_d(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        tab = self._hit_tab(x, y)
        if tab >= 0:
            self.switch_page(tab)
            return
        if self._hit_report(x, y):
            self._open_report()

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
        self._d_footer_msg = "Не удалось создать отчёт"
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

    def on_motion_c(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        cur = "hand2" if (self._hit_tab(x, y) >= 0 or self._hit_cal_btn(x, y)) else ""
        self._set_cursor("_c_cursor", self.canvas_c, cur)

    def on_click_c(self, ev):
        x = ev.x / self.scale
        y = ev.y / self.scale
        tab = self._hit_tab(x, y)
        if tab >= 0:
            self.switch_page(tab)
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
              or self._hit_tab(x, y) >= 0):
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
                    self._flash_footer("Не удалось изменить автозапуск")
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
    if not acquire_single_instance():
        focus_existing()
        return
    if not is_admin():
        if relaunch_elevated():
            release_single_instance()
            return
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(APP_NAME, "Для управления зарядом нужны права администратора.")
        return
    start_hidden = "--minimized" in sys.argv[1:]
    try:
        bridge = WmiBridge(WORKER_PATH)
    except Exception as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(APP_NAME, "Не удалось подключиться к HP WMI (hpqBIntM).\n%s" % e)
        return
    engine = Engine(bridge)
    engine.start()
    app = App(engine, start_hidden=start_hidden)
    app.root.mainloop()


if __name__ == "__main__":
    main()
