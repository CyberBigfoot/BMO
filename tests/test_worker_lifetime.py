"""Cancelling a PDF worker also cleans up its owned subprocess tree."""
import ctypes
import os
import subprocess
import sys
import time
import pytest
from app.state.process_worker import isolated_document


def spawn_helper(doc, report, cancelled):
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    report(process.pid, 0, "helper")
    time.sleep(60)


@pytest.mark.skipif(os.name != "nt", reason="Windows process group")
def test_cancel_reaps_owned_helper_process():
    child = []
    with pytest.raises(InterruptedError):
        isolated_document(spawn_helper, report=lambda pid, *a: child.append(pid), cancelled=lambda:bool(child), timeout=20)
    assert child
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD]
    kernel.OpenProcess.restype=w.HANDLE
    kernel.GetExitCodeProcess.argtypes=[w.HANDLE,ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes=[w.HANDLE]
    process=kernel.OpenProcess(0x1000,False,child[0])
    if process:
        try:
            code=w.DWORD()
            assert kernel.GetExitCodeProcess(process,ctypes.byref(code))
            assert code.value != 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(process)
