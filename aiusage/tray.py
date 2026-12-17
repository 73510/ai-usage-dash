"""Native menu-bar / tray controls. No browser window is needed for routing."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def run(root, assets, bridge, logger):
    # Isolated verification never creates visible system UI.
    if bridge.is_default:
        try:
            if sys.platform == 'darwin': return mac(root, bridge, logger=logger)
            if os.name == 'nt': return windows(root, assets)
        except Exception as exc:
            logger.warning('Tray unavailable: %s', type(exc).__name__)
    while not (root / 'agent.stop').exists(): time.sleep(.25)


def windows(root, assets, on_ready=None):
    import suite
    script = Path(assets) / 'tray.ps1'
    ready=Path(root)/'tray.ready'
    ready.unlink(missing_ok=True)
    command = ['powershell.exe', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', str(script),
               '-DataRoot', str(root), '-Python', suite.command()[0], '-Entry', str(Path(assets) / 'desktop.py')]
    child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        deadline=time.monotonic()+15
        while not ready.exists() and child.poll() is None and time.monotonic()<deadline: time.sleep(.1)
        if not ready.exists():raise RuntimeError('Native tray did not initialize')
        if on_ready:on_ready()
        while not (root / 'agent.stop').exists():
            if child.poll() is not None: raise RuntimeError('Tray process exited')
            time.sleep(.25)
    finally:
        if child.poll() is None:
            child.terminate(); child.wait(timeout=5)


def window_pid(root):
    """macOS dashboard window held by another process: its pid, 0 while it is still
    writing dashboard-window.json, or None when no window is open (desktop.mac_window_lock)."""
    from aiusage import storage
    root = Path(root)
    try:
        with storage.lock(root / '.dashboard-window.lock', blocking=False): return None
    except BlockingIOError:
        try: return int(json.loads((root / 'dashboard-window.json').read_text(encoding='utf-8'))['pid'])
        except (OSError, ValueError, KeyError, TypeError): return 0


def bring_to_front(pid):
    """Hand focus to another process of this app. macOS 14+ ignores activation requests
    from inactive apps, so the caller (answering a click) activates itself and yields."""
    from AppKit import NSApplication, NSRunningApplication, NSApplicationActivateAllWindows
    target = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
    if target is None or target.isTerminated(): return False
    app = NSApplication.sharedApplication()
    if hasattr(app, 'yieldActivationToApplication_'):
        app.activate()
        app.yieldActivationToApplication_(target)
        return bool(target.activateFromApplication_options_(NSRunningApplication.currentApplication(),
                                                            NSApplicationActivateAllWindows))
    app.activateIgnoringOtherApps_(True)
    return bool(target.activateWithOptions_(NSApplicationActivateAllWindows))


def launch_window():
    """Start the dashboard as a new instance through LaunchServices so macOS brings it
    to the front; a plain child process of a menu-bar agent opens behind other apps."""
    import suite
    def spawn():
        subprocess.Popen(suite.command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    from AppKit import NSApplication, NSBundle, NSURL, NSWorkspace, NSWorkspaceOpenConfiguration
    bundle = NSBundle.mainBundle().bundlePath()
    if not (getattr(sys, 'frozen', False) and str(bundle).endswith('.app')): return spawn()
    app = NSApplication.sharedApplication()
    if hasattr(app, 'activate'): app.activate()
    else: app.activateIgnoringOtherApps_(True)
    config = NSWorkspaceOpenConfiguration.configuration()
    config.setCreatesNewApplicationInstance_(True)
    config.setActivates_(True)
    def done(launched, error):
        if error is not None: spawn()
    NSWorkspace.sharedWorkspace().openApplicationAtURL_configuration_completionHandler_(
        NSURL.fileURLWithPath_(bundle), config, done)


def mac(root, bridge, on_ready=None, logger=None):
    import objc
    from Cocoa import (NSObject, NSApplication, NSStatusBar, NSMenu, NSMenuItem, NSTimer,
                       NSApplicationActivationPolicyAccessory, NSEvent, NSApplicationDefined)
    import suite
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    state = {'launched': None, 'warned': None}
    class Actions(NSObject, protocols=[objc.protocolNamed('NSApplicationDelegate')]):
        def open_(self, sender):
            pid = window_pid(root)
            if pid is not None:
                if pid: bring_to_front(pid)
                return
            # A double click arrives before the new window takes .dashboard-window.lock.
            if state['launched'] is not None and time.monotonic() - state['launched'] < 5: return
            state['launched'] = time.monotonic()
            launch_window()
        def applicationShouldHandleReopen_hasVisibleWindows_(self, sender, visible):
            # Opening the app from Finder, Spotlight or Launchpad while the agent runs.
            self.open_(None)
            return False
        def stop_(self, sender):
            try:
                suite.quit_agent(root, bridge)
            except Exception:
                # Preserve running routes if restoration conflicts with newer edits.
                bridge.error = '설정을 원복하지 못했습니다. 대시보드에서 확인하세요.'
        def update_(self, sender):
            suite.quit_agent(root, bridge, restore=False)
        def tick_(self, timer):
            # The agent shares the bundle with the window and must never take a Dock icon.
            if app.activationPolicy() != NSApplicationActivationPolicyAccessory:
                app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
                if logger and (state['warned'] is None or time.monotonic() - state['warned'] > 60):
                    state['warned'] = time.monotonic()
                    logger.warning('Agent became a Dock app; restored menu-bar-only mode')
            if (root / 'agent.stop').exists():
                app.stop_(None)
                event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                    NSApplicationDefined, (0,0), 0, 0, 0, None, 0, 0, 0)
                app.postEvent_atStart_(event, True)
    action = Actions.alloc().init()
    app.setDelegate_(action)
    item = NSStatusBar.systemStatusBar().statusItemWithLength_(-1)
    item.button().setTitle_('AI')
    item.button().setToolTip_('AI Usage Dash · 자동 계정 전환')
    menu = NSMenu.alloc().init()
    for title, selector in [('대시보드 열기', 'open:'), ('업데이트를 위해 종료 (연결 유지)', 'update:'),
                            ('연결 원복 후 모두 종료', 'stop:')]:
        entry = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, selector, '')
        entry.setTarget_(action); menu.addItem_(entry)
    item.setMenu_(menu)
    if on_ready:on_ready()
    timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(.5, action, 'tick:', None, True)
    try: app.run()
    finally:
        timer.invalidate(); NSStatusBar.systemStatusBar().removeStatusItem_(item)
