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
            if sys.platform == 'darwin': return mac(root, bridge)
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


def mac(root, bridge, on_ready=None):
    import objc
    from Cocoa import (NSObject, NSApplication, NSStatusBar, NSMenu, NSMenuItem, NSTimer,
                       NSApplicationActivationPolicyAccessory, NSEvent, NSApplicationDefined)
    import suite
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    class Actions(NSObject):
        def open_(self, sender):
            subprocess.Popen(suite.command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        def stop_(self, sender):
            try:
                suite.quit_agent(root, bridge)
            except Exception:
                # Preserve running routes if restoration conflicts with newer edits.
                bridge.error = '설정을 원복하지 못했습니다. 대시보드에서 확인하세요.'
        def update_(self, sender):
            suite.quit_agent(root, bridge, restore=False)
        def tick_(self, timer):
            if (root / 'agent.stop').exists():
                app.stop_(None)
                event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                    NSApplicationDefined, (0,0), 0, 0, 0, None, 0, 0, 0)
                app.postEvent_atStart_(event, True)
    action = Actions.alloc().init()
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
