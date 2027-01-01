"""Owned process trees stop when their parent's control pipe closes, even on a crash."""
import json
import os
import signal
import subprocess
import sys
import threading
import time


class WindowsJob:
    """Kill every descendant when the watcher exits, including exited-parent trees."""
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        class Basic(ctypes.Structure):
            _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),('flags',wintypes.DWORD),
                ('min_working',ctypes.c_size_t),('max_working',ctypes.c_size_t),('active',wintypes.DWORD),
                ('affinity',ctypes.c_size_t),('priority',wintypes.DWORD),('scheduling',wintypes.DWORD)]
        class IO(ctypes.Structure):
            _fields_=[(name,ctypes.c_uint64) for name in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]
        class Extended(ctypes.Structure):
            _fields_=[('basic',Basic),('io',IO),('process_memory',ctypes.c_size_t),('job_memory',ctypes.c_size_t),
                      ('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
        self.api=ctypes.WinDLL('kernel32',use_last_error=True)
        self.api.CreateJobObjectW.argtypes=[ctypes.c_void_p,wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype=wintypes.HANDLE
        self.api.SetInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
        self.api.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE]
        self.api.CloseHandle.argtypes=[wintypes.HANDLE]
        self.handle=self.api.CreateJobObjectW(None,None)
        if not self.handle: raise ctypes.WinError(ctypes.get_last_error())
        limits=Extended();limits.basic.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle,9,ctypes.byref(limits),ctypes.sizeof(limits)):
            error=ctypes.WinError(ctypes.get_last_error());self.close();raise error

    def attach_and_resume(self,child):
        import ctypes
        if not self.api.AssignProcessToJobObject(self.handle,int(child._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        native=ctypes.WinDLL('ntdll')
        native.NtResumeProcess.argtypes=[ctypes.c_void_p];native.NtResumeProcess.restype=ctypes.c_long
        if native.NtResumeProcess(int(child._handle))!=0: raise RuntimeError('Could not resume owned child process')

    def close(self):
        if self.handle:self.api.CloseHandle(self.handle);self.handle=None


def _terminate(child):
    if os.name == 'nt':
        if child.poll() is None:
            subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        # We created this process group. Its descendants may outlive its leader.
        try: os.killpg(child.pid,signal.SIGTERM)
        except ProcessLookupError: pass
    try: child.wait(timeout=4)
    except subprocess.TimeoutExpired:
        if os.name != 'nt':
            try: os.killpg(child.pid,signal.SIGKILL)
            except ProcessLookupError: pass
        else: child.kill()
        child.wait(timeout=4)
    if os.name != 'nt':
        try: os.killpg(child.pid,signal.SIGKILL)
        except ProcessLookupError: pass


def watch():
    """Run in a tiny independent process, with no GUI or account initialization."""
    specification=json.loads(sys.stdin.buffer.readline())
    job=WindowsJob() if os.name=='nt' else None
    options={'creationflags':subprocess.CREATE_NO_WINDOW | 0x00000004} if os.name=='nt' else {'start_new_session':True}  # CREATE_SUSPENDED is not exported by subprocess.
    child=None
    try:
        child=subprocess.Popen(specification['command'],cwd=specification['cwd'],env=specification['env'],stdin=subprocess.DEVNULL,**options)
        if job:job.attach_and_resume(child)
    except BaseException:
        if job:job.close()
        if child is not None and child.poll() is None:child.kill();child.wait()
        raise
    disconnected=threading.Event()
    control=sys.stdin.fileno()
    def reader():
        # Read the raw descriptor, not sys.stdin.buffer: a daemon thread parked in the buffered
        # reader holds its lock, and interpreter shutdown then aborts (SIGABRT) closing stdin.
        try:
            while os.read(control,65536): pass
        except OSError: pass
        finally: disconnected.set()
    threading.Thread(target=reader,daemon=True).start()
    try:
        while child.poll() is None and not disconnected.wait(.1): pass
        return child.returncode or 0
    finally:
        if job:job.close();child.wait(timeout=5)
        else:_terminate(child)


# The same job as watch() for macOS, where a second copy of the bundled Python costs 23 MB for
# as long as the gateway runs. Job control (set -m) gives the command its own process group.
SHELL_WATCH='''
exec 3<&0 </dev/null
set -m
"$@" 3<&- &
child=$!
{
    while read -r -u 3 _; do :; done
    kill -TERM -- "-$child"
    for _ in {1..40}; do kill -0 "$child" || exit; sleep .1; done
    kill -KILL -- "-$child"
} >/dev/null 2>&1 &
reader=$!
exec 3<&-
wait "$child" 2>/dev/null
code=$?
{ kill -KILL -- "-$reader"; kill -TERM -- "-$child"; kill -KILL -- "-$child"; } 2>/dev/null
exit "$code"
'''


class OwnedProcess:
    def __init__(self,command,*,cwd,output,env=None):
        if sys.platform=='darwin':
            # -p: ignore BASH_ENV and functions exported by the user's shell.
            self.process=subprocess.Popen(['/bin/bash','-p','-c',SHELL_WATCH,'aiusage-watch',*map(str,command)],
                cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
            return
        import suite
        options={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
        self.process=subprocess.Popen(suite.command('--child-watch'),cwd=cwd,
            stdin=subprocess.PIPE,stdout=output,stderr=subprocess.STDOUT,**options)
        payload=json.dumps({'command':list(map(str,command)),'cwd':str(cwd),'env':dict(os.environ) if env is None else env})
        try:
            self.process.stdin.write(payload.encode('utf-8')+b'\n'); self.process.stdin.flush()
        except BaseException:
            self.close(); raise

    def poll(self): return self.process.poll()

    def close(self):
        if self.process.stdin and not self.process.stdin.closed:
            try: self.process.stdin.close()
            except OSError: pass
        try: self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.terminate(); self.process.wait(timeout=5)
