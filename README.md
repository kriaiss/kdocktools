<div align="center">
    <pre>
     __       .___             __      __                .__          
    |  | __ __| _/____   ____ |  | ___/  |_  ____   ____ |  |   ______
    |  |/ // __ |/  _ \_/ ___\|  |/ /\   __\/  _ \ /  _ \|  |  /  ___/
    |    </ /_/ (  <_> )  \___|    <  |  | (  <_> |  <_> )  |__\___ \ 
    |__|_ \____ |\____/ \___  >__|_ \ |__|  \____/ \____/|____/____  >
         \/    \/           \/     \/                              \/ 
    </pre>
</div>
<p align="center">
    Dock display lock and monitor switcher for macOS.
</p>
<p align="center">
    <img src="https://img.shields.io/badge/python-3.9+-blue?style=flat-square" alt="Python">
    <img src="https://img.shields.io/badge/platform-macOS-lightgrey?style=flat-square" alt="Platform">
    <img src="https://img.shields.io/badge/ktools-2.0.0+-brightgreen?style=flat-square" alt="ktools">
</p>

⠀

## What is kdocktools?

`kdocktools` is a multi-monitor macOS Dock controller for `ktools`. It locks the macOS Dock to a chosen monitor so accidental cursor touches on other displays do not move it, and provides quick display switching and Dock controls from the tray menu.

> **Note:** `kdocktools` may work unstably due to macOS limitations.

## Screenshots section

<div align="center">
<table>
  <tr>
    <td align="center"><b>Light Mode</b><br><img src="kdocktools_light.png" alt="Light Mode" width="420"></td>
    <td align="center"><b>Dark Mode</b><br><img src="kdocktools_dark.png" alt="Dark Mode" width="420"></td>
  </tr>
</table>
</div>

## Features
* **Bottom-Edge Dock Lock**: Keeps the Dock on your selected display while allowing normal cursor movement across screens.
* **Guided Dock Switcher**: Pick any connected monitor in **dock tools**, move the cursor to its bottom edge, and lock the Dock there automatically.
* **Dock Controls**: Toggle macOS **auto-hide dock** or run **restart dock** from the tray submenu.
* **Hot-Plug & Shortcut Support**: Re-applies locking when displays connect or disconnect, and includes a customizable **toggle dock lock** hotkey slot.

⠀

## How to Use (For Users)

1. Open **ktools Plugin Manager → repository manager**, find **kdocktools**, and click **install** (or import `kdocktools.zip` via **import plugins**).
2. Grant **Accessibility** and **Input Monitoring** permissions to your terminal / Python runtime in **System Settings → Privacy & Security**.
3. Open the `ktools` tray icon in your menu bar and expand **dock tools**:
   * **Display list** (`●` current / `○` other, `(locked)` when locked): Click a monitor to move and lock the Dock there.
   * **lock dock to current display**: Enable or disable bottom-edge locking.
   * **auto-hide dock**: Toggle macOS Dock auto-hiding.
   * **restart dock**: Restart the macOS Dock process.
4. Optionally bind **toggle dock lock** in **ktools settings → hotkeys**.

⠀

---

## For Developers

### 1. Architecture & Implementation
* **Window / Layer**: Headless tray submenu (`self.dock_menu = QMenu("dock tools", self.ktools.menu)`, populated lazily on `aboutToShow` via `populate_menu()`); `get_actions()` returns `[self.dock_menu.menuAction()]`.
* **Native Event Tap (`docklock.c` → `libdocklock.dylib`)**: Loaded via `ctypes.CDLL`, exporting `docklock_set_displays`, `docklock_start`, `docklock_stop`, and `docklock_cleanup`.
  * Attaches an active `CGEventTapCreate` (`kCGSessionEventTap`, `kCGHeadInsertEventTap`, `kCGEventTapOptionDefault`) monitoring `kCGEventMouseMoved` and `kCGEventLeftMouseDragged`.
  * Swallows pointer events (`return NULL`) only along the outer bottom 4 pt strip (`pt.y >= bottom - 4.0`) of unlocked displays when no other display sits directly below (`is_outer_bottom_edge`).
  * Auto re-enables on `kCGEventTapDisabledByTimeout` and `kCGEventTapDisabledByUserInput`.
* **Display Tracking & Switcher**: `get_active_displays()` queries up to 16 displays via `Quartz.CGGetActiveDisplayList` + `NSScreen.localizedName()`, syncing bounds to `libdocklock.dylib`. `get_dock_display_id()` identifies the monitor hosting the Dock via `visibleFrame()` inset vs `frame()`. `switch_and_lock()` stops the lock and polls every `500 ms` up to `30` times (`15 s`) until the Dock moves to the target display.
* **Async Dock Actions**: `DockActionWorker(QThread)` executes `osascript` (`System Events` `autohide` toggle, verifying state via `CFPreferencesCopyAppValue("autohide", "com.apple.dock")`) and `killall Dock` off the main thread.

### 2. Configuration, Dependencies & Hooks
* **Config (`config.json`, listed in `preserve`)**: Sets `self.config_path`, enabling **open config.json** once written. Missing/corrupt files default in code to `{"is_locked": true, "locked_display_id": null, "locked_display_name": ""}`:
  ```json
  {
      "is_locked": true,
      "locked_display_id": 1,
      "locked_display_name": "Built-in Retina Display"
  }
  ```
* **Dependencies**: None (`dependencies: []`; bundles `libdocklock.dylib` and `docklock.c`).
* **Settings & Hotkeys**: `settings: []` (`inf.json` omits `settings`); `hotkeys.toggle_lock` (`label: "toggle dock lock"`, default `hotkey: ""`, `callback: "toggle_lock"` -> calls `Plugin.toggle_lock()`).
* **Lifecycle Hooks**:
  * `on_screen_changed()` refreshes displays and re-locks the active or fallback display if the previous monitor disconnected.
  * `update_theme()` is a no-op (`KToolsMenuFilter` styles `dock_menu` automatically).
  * `unload()` stops `pending_timer`, waits up to `500 ms` per running `DockActionWorker`, calls `stop_lock()`, and invokes `docklock_cleanup()` to tear down the `CFRunLoopSource` and `CGEventTap`.
