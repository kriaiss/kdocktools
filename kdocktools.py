import os
import json
import time
import ctypes
import subprocess
import Quartz
from AppKit import NSScreen
from Foundation import CFPreferencesAppSynchronize, CFPreferencesCopyAppValue
from PyQt6.QtWidgets import QMenu
from PyQt6.QtGui import QAction
from PyQt6.QtCore import QTimer, QThread, pyqtSignal


class DockActionWorker(QThread):
    notify_signal = pyqtSignal(str)

    def __init__(self, mode, status_reader=None):
        super().__init__()
        self.mode = mode
        self.status_reader = status_reader

    def run(self):
        try:
            if self.mode == "toggle_autohide":
                subprocess.run(
                    ["osascript", "-e", 'tell application "System Events" to set autohide of dock preferences to not (autohide of dock preferences)'],
                    timeout=2
                )
                time.sleep(0.1)
                status = self.status_reader() if self.status_reader else False
                self.notify_signal.emit(f"dock auto-hide {'enabled' if status else 'disabled'}")
            elif self.mode == "restart_dock":
                subprocess.run(["killall", "Dock"], timeout=3)
                self.notify_signal.emit("dock restarted")
        except Exception as e:
            print(f"kdocktools {self.mode} error: {e}")

class Plugin:
    def __init__(self, ktools):
        self.ktools = ktools
        self.name = "kdocktools"
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.config_path = os.path.join(base_dir, "config.json")
        self.dylib_path = os.path.join(base_dir, "libdocklock.dylib")
        self.c_lib = None
        self._load_c_lib()

        self.is_locked = True
        self.locked_display_id = None
        self.locked_display_name = ""
        self.pending_target_id = None
        self.pending_target_name = ""
        self.pending_timer = None
        self.pending_attempts = 0
        self._workers = []

        self.load_config()

        self.dock_menu = QMenu("dock tools", self.ktools.menu)
        self.dock_menu.aboutToShow.connect(self.populate_menu)

        if self.is_locked and self.locked_display_id:
            self.start_lock(self.locked_display_id, self.locked_display_name)
        else:
            current_id = self.get_dock_display_id()
            if current_id:
                displays = self.get_active_displays()
                target = next((d for d in displays if d["id"] == current_id), None)
                target_name = target["name"] if target else f"display {current_id}"
                self.start_lock(current_id, target_name)

    def _load_c_lib(self):
        try:
            if os.path.exists(self.dylib_path):
                self.c_lib = ctypes.CDLL(self.dylib_path)
                self.c_lib.docklock_set_displays.argtypes = [
                    ctypes.POINTER(ctypes.c_uint32),
                    ctypes.POINTER(ctypes.c_double),
                    ctypes.c_int
                ]
                self.c_lib.docklock_set_displays.restype = None
                self.c_lib.docklock_start.argtypes = [ctypes.c_uint32]
                self.c_lib.docklock_start.restype = ctypes.c_bool
                self.c_lib.docklock_stop.argtypes = []
                self.c_lib.docklock_stop.restype = None
                self.c_lib.docklock_cleanup.argtypes = []
                self.c_lib.docklock_cleanup.restype = None
        except Exception:
            self.c_lib = None

    def _sync_c_displays(self, displays):
        if not self.c_lib or not displays:
            return
        count = min(len(displays), 16)
        ids_arr = (ctypes.c_uint32 * count)()
        bounds_arr = (ctypes.c_double * (count * 4))()
        for i in range(count):
            d = displays[i]
            ids_arr[i] = ctypes.c_uint32(d["id"])
            bx, by, bw, bh = d["bounds"]
            bounds_arr[i * 4] = ctypes.c_double(bx)
            bounds_arr[i * 4 + 1] = ctypes.c_double(by)
            bounds_arr[i * 4 + 2] = ctypes.c_double(bw)
            bounds_arr[i * 4 + 3] = ctypes.c_double(bh)
        self.c_lib.docklock_set_displays(ids_arr, bounds_arr, count)

    def get_actions(self):
        return [self.dock_menu.menuAction()]

    def on_screen_changed(self):
        displays = self.get_active_displays()
        if not displays:
            return
        if self.is_locked:
            target = next((d for d in displays if d["id"] == self.locked_display_id), None)
            if target:
                if self.c_lib:
                    self.c_lib.docklock_start(ctypes.c_uint32(self.locked_display_id))
            else:
                current_id = self.get_dock_display_id() or displays[0]["id"]
                target = next((d for d in displays if d["id"] == current_id), None)
                target_name = target["name"] if target else f"display {current_id}"
                self.start_lock(current_id, target_name)

    def update_theme(self):
        pass

    def unload(self):
        self._stop_pending_timer()
        for w in list(getattr(self, "_workers", [])):
            try:
                if w.isRunning():
                    w.wait(500)
            except Exception:
                pass
        self._workers = []
        self.stop_lock()
        if self.c_lib:
            try:
                self.c_lib.docklock_cleanup()
            except Exception:
                pass

    def load_config(self):
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.is_locked = data.get("is_locked", True)
                    self.locked_display_id = data.get("locked_display_id", None)
                    self.locked_display_name = data.get("locked_display_name", "")
            except Exception:
                self.is_locked = True
                self.locked_display_id = None
                self.locked_display_name = ""
        else:
            self.is_locked = True
            self.locked_display_id = None
            self.locked_display_name = ""

    def save_config(self):
        data = {
            "is_locked": self.is_locked,
            "locked_display_id": self.locked_display_id,
            "locked_display_name": self.locked_display_name
        }
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    def get_active_displays(self):
        display_ids = Quartz.CGGetActiveDisplayList(16, None, None)[1]
        screens = NSScreen.screens()
        result = []
        for i, did in enumerate(display_ids):
            b = Quartz.CGDisplayBounds(did)
            name = f"display {i}"
            for s in screens:
                desc = s.deviceDescription()
                if desc.get("NSScreenNumber", 0) == did:
                    name = str(s.localizedName())
                    break
            result.append({
                "id": did,
                "name": name,
                "bounds": (b.origin.x, b.origin.y, b.size.width, b.size.height)
            })
        self._sync_c_displays(result)
        return result

    def get_dock_display_id(self):
        screens = NSScreen.screens()
        for s in screens:
            f = s.frame()
            vf = s.visibleFrame()
            if vf.origin.y > f.origin.y or vf.size.height < (f.size.height - 35.0):
                desc = s.deviceDescription()
                return desc.get("NSScreenNumber", None)
        return None

    def start_lock(self, display_id, display_name):
        self._stop_pending_timer()
        self.is_locked = True
        self.locked_display_id = display_id
        self.locked_display_name = display_name
        self.save_config()
        self.get_active_displays()
        if self.c_lib:
            self.c_lib.docklock_start(ctypes.c_uint32(display_id))

    def stop_lock(self):
        self._stop_pending_timer()
        if self.c_lib:
            try:
                self.c_lib.docklock_stop()
            except Exception:
                pass
        self.is_locked = False
        self.locked_display_id = None
        self.locked_display_name = ""
        self.save_config()

    def _stop_pending_timer(self):
        if self.pending_timer:
            try:
                self.pending_timer.stop()
                self.pending_timer.deleteLater()
            except Exception:
                pass
            self.pending_timer = None
        self.pending_target_id = None
        self.pending_target_name = ""
        self.pending_attempts = 0

    def _check_pending_dock(self):
        self.pending_attempts += 1
        current_did = self.get_dock_display_id()
        if current_did == self.pending_target_id:
            target_id = self.pending_target_id
            target_name = self.pending_target_name
            self._stop_pending_timer()
            self.start_lock(target_id, target_name)
            self.ktools.notify(f"dock locked to {target_name}")
            self.ktools.refresh_menu()
            return

        if self.pending_attempts >= 30:
            self._stop_pending_timer()

    def switch_and_lock(self, display_id, display_name):
        current_did = self.get_dock_display_id()
        if current_did == display_id:
            self.start_lock(display_id, display_name)
            self.ktools.notify(f"dock locked to {display_name}")
            self.ktools.refresh_menu()
            return

        self.stop_lock()
        self.pending_target_id = display_id
        self.pending_target_name = display_name
        self.pending_attempts = 0
        self.pending_timer = QTimer()
        self.pending_timer.setInterval(500)
        self.pending_timer.timeout.connect(self._check_pending_dock)
        self.pending_timer.start()

        self.ktools.notify(f"move cursor to bottom edge of {display_name}")
        self.ktools.refresh_menu()

    def toggle_lock(self, checked=None):
        if self.is_locked:
            self.stop_lock()
            self.ktools.notify("dock unlocked")
        else:
            current_id = self.get_dock_display_id()
            displays = self.get_active_displays()
            target = next((d for d in displays if d["id"] == current_id), None)
            target_name = target["name"] if target else f"display {current_id}"
            self.start_lock(current_id, target_name)
            self.ktools.notify(f"dock locked to {target_name}")
        self.ktools.refresh_menu()

    def get_autohide_status(self):
        try:
            CFPreferencesAppSynchronize("com.apple.dock")
            val = CFPreferencesCopyAppValue("autohide", "com.apple.dock")
            return bool(val) if val is not None else False
        except Exception:
            return False

    def _on_worker_finished(self, worker):
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()

    def _run_dock_worker(self, mode):
        worker = DockActionWorker(mode, self.get_autohide_status if mode == "toggle_autohide" else None)
        self._workers.append(worker)
        worker.notify_signal.connect(self.ktools.notify)
        worker.finished.connect(lambda w=worker: self._on_worker_finished(w))
        worker.start()

    def toggle_autohide(self):
        self._run_dock_worker("toggle_autohide")

    def restart_dock(self):
        self._run_dock_worker("restart_dock")

    def populate_menu(self):
        self.dock_menu.clear()
        displays = self.get_active_displays()
        current_dock_did = self.get_dock_display_id()

        for d in displays:
            did = d["id"]
            dname = d["name"]
            is_current = (did == current_dock_did)
            is_target_locked = (self.is_locked and did == self.locked_display_id)

            prefix = "● " if is_current else "○ "
            suffix = " (locked)" if is_target_locked else (" (current)" if is_current else "")
            title = f"{prefix}{dname}{suffix}"

            action = QAction(title, self.dock_menu)
            action.triggered.connect(lambda checked, target_id=did, target_name=dname: self.switch_and_lock(target_id, target_name))
            self.dock_menu.addAction(action)

        self.dock_menu.addSeparator()

        lock_action = QAction("lock dock to current display", self.dock_menu)
        lock_action.setCheckable(True)
        lock_action.setChecked(self.is_locked)
        lock_action.triggered.connect(self.toggle_lock)
        self.dock_menu.addAction(lock_action)

        self.dock_menu.addSeparator()

        autohide_status = self.get_autohide_status()
        autohide_action = QAction("auto-hide dock", self.dock_menu)
        autohide_action.setCheckable(True)
        autohide_action.setChecked(autohide_status)
        autohide_action.triggered.connect(self.toggle_autohide)
        self.dock_menu.addAction(autohide_action)

        restart_action = QAction("restart dock", self.dock_menu)
        restart_action.triggered.connect(self.restart_dock)
        self.dock_menu.addAction(restart_action)
