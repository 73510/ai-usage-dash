# Build with: .venv\Scripts\python -m PyInstaller --noconfirm AIUsageDash.spec
# macOS:      .venv/bin/python -m PyInstaller --noconfirm AIUsageDash.spec  -> dist/AI Usage Dash.app
import os
import sys

mac = sys.platform == 'darwin'
icon = 'web/icon.icns' if mac else 'web/icon.ico'
a = Analysis(['desktop.py'], pathex=[], binaries=[],
             datas=[('web', 'web'), ('pricing.json', '.'), ('LICENSE', '.')],
             hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[],
             excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'playwright', 'PIL'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='AIUsageDash',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='AIUsageDash')
if mac:
    # The dashboard is served from 127.0.0.1 over plain HTTP inside WKWebView.
    app = BUNDLE(coll, name='AI Usage Dash.app', icon=icon,
                 bundle_identifier='com.snuformula.aiusagedash',
                 version=os.environ.get('AIUD_VERSION', '1.0.0'),
                 info_plist={'CFBundleDisplayName': 'AI Usage Dash',
                             'NSHighResolutionCapable': True,
                             'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True}})
