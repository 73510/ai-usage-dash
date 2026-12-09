"""Trusted release gates. Preview builds never masquerade as signed releases."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def preflight(platform, release):
    if not release: return 'preview'
    if platform=='windows':
        if sys.platform!='win32': raise RuntimeError('Sign Windows releases on a Windows signing runner.')
        thumbprint=os.environ.get('AIUD_WINDOWS_CERT_SHA1','')
        if not re.fullmatch(r'[0-9A-Fa-f]{40}',thumbprint):
            raise RuntimeError('A trusted Windows signing certificate is required (AIUD_WINDOWS_CERT_SHA1).')
    elif platform=='macos':
        identity=os.environ.get('AIUD_MACOS_SIGNING_IDENTITY','')
        if not identity or identity=='-': raise RuntimeError('A Developer ID Application certificate is required (AIUD_MACOS_SIGNING_IDENTITY).')
        if not os.environ.get('AIUD_NOTARY_KEYCHAIN_PROFILE'):
            raise RuntimeError('Apple notarization credentials are required (AIUD_NOTARY_KEYCHAIN_PROFILE).')
    return 'signed-release'


def _run(command, **kwargs):
    # Keep certificate/notary-tool diagnostics out of build logs; never echo secrets.
    result=subprocess.run(command,capture_output=True,text=True,encoding='utf-8',**kwargs)
    if result.returncode: raise RuntimeError('Release signing/verification failed: '+Path(command[0]).name)
    return result.stdout


def sign_windows(path):
    preflight('windows',True)
    executable=shutil.which('signtool')
    if not executable:
        root=Path(os.environ.get('PROGRAMFILES(X86)','C:/Program Files (x86)')) / 'Windows Kits/10/bin'
        candidates=sorted(root.glob('*/x64/signtool.exe'),reverse=True)
        if candidates: executable=str(candidates[0])
    if not executable: raise RuntimeError('Windows SDK signtool.exe is required for release signing.')
    thumbprint=os.environ['AIUD_WINDOWS_CERT_SHA1']
    _run([executable,'sign','/sha1',thumbprint,'/s','My','/fd','SHA256','/tr','https://timestamp.digicert.com','/td','SHA256',str(path)])
    script=("$ErrorActionPreference='Stop'; $env:PSModulePath=Join-Path $PSHOME 'Modules'; "
            "$d=[Console]::In.ReadToEnd()|ConvertFrom-Json; "
            "$s=Get-AuthenticodeSignature -LiteralPath $d.path; "
            "@{status=[string]$s.Status; thumbprint=$s.SignerCertificate.Thumbprint}|ConvertTo-Json -Compress")
    result=json.loads(_run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
                           input=json.dumps({'path':str(Path(path).resolve())})))
    if result.get('status')!='Valid' or result.get('thumbprint','').upper()!=thumbprint.upper():
        raise RuntimeError('Windows release signature is not trusted or does not match the configured certificate.')


def _notarize(path):
    result=json.loads(_run(['xcrun','notarytool','submit',str(path),'--keychain-profile',
        os.environ['AIUD_NOTARY_KEYCHAIN_PROFILE'],'--wait','--output-format','json']))
    if result.get('status')!='Accepted': raise RuntimeError('Apple rejected this notarization submission.')


def notarize_app(app):
    preflight('macos',True)
    # codesign writes the certificate description on stderr; verification itself
    # uses Apple's designated Developer ID requirement and the hardened runtime.
    _run(['codesign','--verify','--deep','--strict','-R','anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.13] exists',str(app)])
    with tempfile.TemporaryDirectory(prefix='aiusage-notary-') as directory:
        archive=Path(directory)/'app.zip'
        _run(['ditto','-c','-k','--keepParent',str(app),str(archive)])
        _notarize(archive)
    _run(['xcrun','stapler','staple',str(app)])
    _run(['xcrun','stapler','validate',str(app)])
    _run(['spctl','--assess','--type','execute',str(app)])


def notarize_dmg(path):
    preflight('macos',True)
    _run(['codesign','--force','--sign',os.environ['AIUD_MACOS_SIGNING_IDENTITY'],'--timestamp',str(path)])
    _notarize(path)
    _run(['xcrun','stapler','staple',str(path)])
    _run(['xcrun','stapler','validate',str(path)])
    _run(['spctl','--assess','--type','open','--context','context:primary-signature',str(path)])
