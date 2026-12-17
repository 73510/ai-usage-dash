# One Python runtime; window and background agent use the same executable.
import os
from pathlib import Path

ROOT = Path(os.environ['AIUD_ROUTER_SOURCE'])
DASH = Path(os.environ['AIUD_DASH_SOURCE'])
RES = Path(os.environ['AIUD_SUITE_RESOURCES'])
datas = [(str(RES / 'web'), 'web'), (str(RES / 'pricing.json'), '.'),
         (str(RES / 'LICENSE'), '.'), (str(RES / 'build-info.json'), '.'),
         (str(RES / 'router'), 'router'), (str(RES / 'runtime/node/LICENSE'), 'runtime/node')]
# Put native binaries in PyInstaller's binary graph for relocation and signing.
binaries = [(str(RES / 'runtime/node/node'), 'runtime/node')]
a = Analysis([str(DASH / 'desktop.py')], pathex=[str(DASH), str(ROOT)], binaries=binaries,
    datas=datas, hiddenimports=['edu_router','dashboard_policy','initial_setup','router_platform',
    'windows_service','editor_jsonc','extension_ui'],
    excludes=['PyQt5','PyQt6','PySide2','PySide6','playwright','PIL'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='AIUsageDash', debug=False,
          strip=False, upx=False, console=False, icon=str(DASH / 'web/icon.icns'),
          codesign_identity=os.environ.get('AIUD_MACOS_SIGNING_IDENTITY') or None,
          entitlements_file=str(Path(SPECPATH) / 'entitlements.plist') if os.environ.get('AIUD_MACOS_SIGNING_IDENTITY') else None)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='AIUsageDashSuite')
app = BUNDLE(coll, name='AI Usage Dash.app', icon=str(DASH / 'web/icon.icns'),
    bundle_identifier='com.snuformula.aiusagedash', version=os.environ['AIUD_VERSION'],
    # LSUIElement keeps the background agent out of the Dock from launch; the window
    # process becomes a regular Dock app when pywebview starts (setActivationPolicy_(0)).
    info_plist={'CFBundleDisplayName':'AI Usage Dash','NSHighResolutionCapable':True,'LSUIElement':True,
                'NSAppTransportSecurity':{'NSAllowsLocalNetworking':True}})
