"""Alles, was direkt mit Windows spricht: Named Pipe zu mpv, Prozesse an die App binden, Schlüssel verschlüsseln.

Nur Standardbibliothek (ctypes, _winapi), damit das Paket klein bleibt.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

import _winapi

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)


class Leitung:
    """Named Pipe mit den Methoden eines Sockets, die musik.Mpv braucht (sendall, recv, close).

    recv schaut erst nach, ob etwas da ist: Ein blockierendes Lesen ließe sich nicht abbrechen, und ein hängendes mpv
    würde die ganze App mitreißen.
    """

    def __init__(self, pfad: str, timeout: float):
        self._timeout = timeout
        self._griff = _winapi.CreateFile(pfad, _winapi.GENERIC_READ | _winapi.GENERIC_WRITE, 0, _winapi.NULL,
                                         _winapi.OPEN_EXISTING, 0, _winapi.NULL)

    def _offen(self) -> int:
        if self._griff is None:
            raise OSError("Verbindung ist geschlossen")
        return self._griff

    def sendall(self, daten: bytes):
        while daten:
            geschrieben, _ = _winapi.WriteFile(self._offen(), daten)
            daten = daten[geschrieben:]

    def recv(self, hoechstens: int) -> bytes:
        ende = time.monotonic() + self._timeout
        while True:
            try:
                da = _winapi.PeekNamedPipe(self._offen(), 0)[0]
                if da:
                    return _winapi.ReadFile(self._offen(), min(da, hoechstens))[0]
            except BrokenPipeError:
                return b""                      # wie ein Socket: Gegenseite hat aufgelegt
            if time.monotonic() > ende:
                raise TimeoutError("keine Antwort")
            time.sleep(0.002)

    def close(self):
        griff, self._griff = self._griff, None
        if griff is not None:
            _winapi.CloseHandle(griff)


# ------------------------------------------------------------ Prozesse

class _Grenzen(ctypes.Structure):          # JOBOBJECT_BASIC_LIMIT_INFORMATION
    _fields_ = [("zeit_prozess", ctypes.c_int64), ("zeit_job", ctypes.c_int64), ("flags", wintypes.DWORD),
                ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t), ("prozesse", wintypes.DWORD),
                ("affinitaet", ctypes.c_size_t), ("prioritaet", wintypes.DWORD), ("planung", wintypes.DWORD)]


class _GrenzenErweitert(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("basis", _Grenzen), ("io", ctypes.c_uint64 * 6), ("speicher_prozess", ctypes.c_size_t),
                ("speicher_job", ctypes.c_size_t), ("spitze_prozess", ctypes.c_size_t), ("spitze_job", ctypes.c_size_t)]


_kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
_kernel32.CreateJobObjectW.restype = wintypes.HANDLE
_kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
_kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_JOB_GRENZEN_ERWEITERT, _ENDET_MIT_JOB = 9, 0x2000
_job = None


def _job_holen():
    global _job
    if _job is None:
        job = _kernel32.CreateJobObjectW(None, None)
        grenzen = _GrenzenErweitert()
        grenzen.basis.flags = _ENDET_MIT_JOB
        if not job or not _kernel32.SetInformationJobObject(job, _JOB_GRENZEN_ERWEITERT, ctypes.byref(grenzen),
                                                            ctypes.sizeof(grenzen)):
            raise ctypes.WinError(ctypes.get_last_error())
        _job = job                          # bleibt offen, bis die App endet – dann beendet Windows alles darin
    return _job


def starten(befehl: list[str], **kw) -> subprocess.Popen:
    """Ohne Konsolenfenster starten und an die App binden: Stürzt sie ab, spielt mpv nicht unbedienbar weiter."""
    p = subprocess.Popen(befehl, creationflags=subprocess.CREATE_NO_WINDOW, **kw)
    if not _kernel32.AssignProcessToJobObject(_job_holen(), int(p._handle)):
        fehler = ctypes.WinError(ctypes.get_last_error())
        p.kill()
        raise fehler
    return p


def eigene_taskleistengruppe(kennung: str):
    """Sonst zeigt die Taskleiste das Symbol von Python statt unseres."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(kennung))


# ------------------------------------------------------------ Start mit Windows, nur einmal laufen

_AUTOSTART, _AUTOSTART_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "LocalSmarthome"


def startbefehl() -> str:
    """So startet Windows die App bei der Anmeldung: ohne das Fenster zu öffnen."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --still'
    return f'"{Path(sys.executable).with_name("pythonw.exe")}" "{Path(__file__).resolve().parents[1] / "start.pyw"}" --still'


def autostart(schluessel: str = _AUTOSTART) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, schluessel) as k:
            return winreg.QueryValueEx(k, _AUTOSTART_NAME)[0] == startbefehl()
    except OSError:
        return False


def autostart_setzen(an: bool, schluessel: str = _AUTOSTART):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, schluessel) as k:
        if an:
            winreg.SetValueEx(k, _AUTOSTART_NAME, 0, winreg.REG_SZ, startbefehl())
        else:
            try:
                winreg.DeleteValue(k, _AUTOSTART_NAME)
            except FileNotFoundError:
                pass


_kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateEventW.restype = wintypes.HANDLE
_kernel32.SetEvent.argtypes = _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_GIBT_ES = 183


class Einmal:
    """Zweimal starten heißt: das Fenster der laufenden App zeigen. Sonst spielten zwei gleichzeitig."""

    def __init__(self, name: str):
        self._griff = _kernel32.CreateEventW(None, False, False, "Local\\" + name)
        self.erste = ctypes.get_last_error() != _GIBT_ES

    def rufen(self):
        """Der laufenden App Bescheid geben und sie in den Vordergrund lassen."""
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
        _kernel32.SetEvent(self._griff)

    def warten(self, gerufen):
        def lauf():
            while _kernel32.WaitForSingleObject(self._griff, 0xFFFFFFFF) == 0:
                gerufen()
        threading.Thread(target=lauf, daemon=True).start()

    def schliessen(self):
        _kernel32.CloseHandle(self._griff)


# ------------------------------------------------------------ Schlüssel (DPAPI: nur dieser Windows-Nutzer kann ihn lesen)

class _Daten(ctypes.Structure):
    _fields_ = [("laenge", wintypes.DWORD), ("zeiger", ctypes.POINTER(ctypes.c_char))]


_kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
_OHNE_FENSTER = 1


def _dpapi(funktion, daten: bytes) -> bytes:
    puffer = ctypes.create_string_buffer(daten, len(daten))
    ein, aus = _Daten(len(daten), ctypes.cast(puffer, ctypes.POINTER(ctypes.c_char))), _Daten()
    if not funktion(ctypes.byref(ein), None, None, None, None, _OHNE_FENSTER, ctypes.byref(aus)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(aus.zeiger, aus.laenge)
    finally:
        _kernel32.LocalFree(ctypes.cast(aus.zeiger, wintypes.HLOCAL))


def verschluesseln(text: str) -> str:
    return _dpapi(_crypt32.CryptProtectData, text.encode()).hex()


def entschluesseln(hexa: str) -> str:
    """OSError oder ValueError, wenn der Schlüssel von einem anderen Nutzer oder PC stammt."""
    return _dpapi(_crypt32.CryptUnprotectData, bytes.fromhex(hexa)).decode()
