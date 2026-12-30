"""Kleines Popup unten rechts am Bildschirmrand: neue Antwort bei geschlossenem Fenster und abgelaufene Timer.

Ein eigenes Fenster statt einer Windows-Benachrichtigung. Es nimmt anderen Programmen nie den Cursor weg. Alles hier läuft im
Fenster-Thread (fenster.py).
"""
from __future__ import annotations

import ctypes
import logging
import re
import time
import winreg
from ctypes import wintypes

log = logging.getLogger(__name__)

BREITE, RAND, INNEN, BILD, LUECKE, ZEILEN = 320, 12, 13, 24, 11, 3
ANTWORT_S = 6                                      # so lange bleibt der Hinweis auf eine Antwort stehen
MAX_ZEICHEN = 400                                  # mehr passt nie in drei Zeilen
# Hintergrund und Schrift wie in seite.html: (dunkel, hell); warm ist der Timer
FARBEN = {False: (("#1f211e", "#ecebe7"), ("#ffffff", "#1d1c1a")), True: (("#5a3d18", "#fbe9d2"), ("#fbeed6", "#5e3d06"))}
_user32 = ctypes.windll.user32
_STIL, _NIE_AKTIV, _WERKZEUG = -20, 0x08000000, 0x80                # GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW
_GANZ_VORN, _ZEIGEN = -1, 0x10 | 0x40                               # HWND_TOPMOST, SWP_NOACTIVATE | SWP_SHOWWINDOW


def platz(bereich: tuple[int, int, int, int], skala: float, hoehe: int, darunter: int = 0) -> tuple[int, int, int, int]:
    """(x, y, Breite, Höhe) unten rechts im freien Bereich (links, oben, Breite, Höhe); darunter: Höhe eines Popups, das dort schon steht."""
    x, y, b, h = bereich
    rand, breite = round(RAND * skala), round(BREITE * skala)
    return x + b - breite - rand, y + h - hoehe - rand - (darunter + round(8 * skala) if darunter else 0), breite, hoehe


def kurz(text: str) -> str:
    """Aufzählungen und Absätze hintereinander, sonst stünde bei drei Zeilen kaum etwas da."""
    aus, war_punkt = "", False
    for zeile in str(text or "").splitlines():
        zeile = " ".join(zeile.split())
        punkt = re.match(r"[-•*] ", zeile)
        zeile = zeile[2:] if punkt else zeile
        if zeile:
            aus += (("" if not aus else ", " if punkt and war_punkt else " ") + zeile)
            war_punkt = bool(punkt)
    text = aus
    return text if len(text) <= MAX_ZEICHEN else text[:MAX_ZEICHEN].rsplit(" ", 1)[0] + " …"


def helles_windows() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except OSError:
        return True


class Popup:
    """dauer_s=None: bleibt, bis es weggeräumt wird (Timer)."""

    def __init__(self, icon: str, klick, warm: bool = False, dauer_s: float | None = None):
        from System.Drawing import Font, FontStyle, GraphicsUnit, Icon
        from System.Windows.Forms import Cursors, Form, FormBorderStyle, FormStartPosition, MouseButtons, TextFormatFlags, Timer

        self._warm, self._dauer_s, self._text, self._bis, self.hoehe = warm, dauer_s, "", 0.0, 0
        f = self._form = Form()
        f.FormBorderStyle, f.StartPosition, f.ShowInTaskbar = getattr(FormBorderStyle, "None"), FormStartPosition.Manual, False
        f.Text, f.Cursor = "Local Smarthome Hinweis", Cursors.Hand
        self._griff = f.Handle.ToInt32()
        _user32.SetWindowLongW(self._griff, _STIL, _user32.GetWindowLongW(self._griff, _STIL) | _NIE_AKTIV | _WERKZEUG)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(self._griff, 33, ctypes.byref(ctypes.c_int(2)), 4)      # runde Ecken
        self._skala = _user32.GetDpiForWindow(self._griff) / 96
        self._schrift = Font("Segoe UI", 14 * self._skala, FontStyle.Bold if warm else FontStyle.Regular, GraphicsUnit.Pixel)
        self._bild = Icon(icon, self._px(BILD), self._px(BILD))
        self._satz = (TextFormatFlags.WordBreak | TextFormatFlags.TextBoxControl | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix
                      | TextFormatFlags.NoPadding)
        f.Paint += lambda _, e: self._malen(e.Graphics)
        f.MouseUp += lambda _, e: klick() if e.Button == MouseButtons.Left else None
        self._uhr = Timer()
        self._uhr.Interval = 200
        self._uhr.Tick += lambda *_: self._ablauf()

    def _px(self, wert: float) -> int:
        return round(wert * self._skala)

    @property
    def offen(self) -> bool:
        return bool(_user32.IsWindowVisible(wintypes.HWND(self._griff)))

    def zeigen(self, text: str, darunter: int = 0):
        from System.Drawing import ColorTranslator, Size
        from System.Windows.Forms import TextRenderer

        self._text = kurz(text)
        grund, self._farbe = (ColorTranslator.FromHtml(c) for c in FARBEN[self._warm][helles_windows()])
        self._form.BackColor = grund
        self._textbreite = self._px(BREITE - 2 * INNEN - BILD - LUECKE)
        g = self._form.CreateGraphics()
        zeile = TextRenderer.MeasureText(g, "Ag", self._schrift, Size(self._textbreite, 999), self._satz).Height
        noetig = TextRenderer.MeasureText(g, self._text, self._schrift, Size(self._textbreite, 9999), self._satz).Height
        g.Dispose()
        self._texthoehe = min(noetig, ZEILEN * zeile)
        self.hoehe = max(self._texthoehe, self._px(BILD)) + 2 * self._px(INNEN)
        self._bis = time.monotonic() + self._dauer_s if self._dauer_s else 0.0
        self.setzen(darunter)
        self._form.Invalidate()
        if self._dauer_s:
            self._uhr.Start()

    def setzen(self, darunter: int = 0):
        """An seinen Platz und nach vorn, ohne den Vordergrund zu nehmen."""
        from System.Windows.Forms import Screen

        b = Screen.PrimaryScreen.WorkingArea
        _user32.SetWindowPos(wintypes.HWND(self._griff), wintypes.HWND(_GANZ_VORN),
                             *platz((b.X, b.Y, b.Width, b.Height), self._skala, self.hoehe, darunter), _ZEIGEN)

    def _malen(self, g):
        from System.Drawing import Rectangle
        from System.Windows.Forms import TextRenderer

        innen, bild = self._px(INNEN), self._px(BILD)
        g.DrawIcon(self._bild, Rectangle(innen, innen, bild, bild))
        oben = (self.hoehe - self._texthoehe) // 2
        TextRenderer.DrawText(g, self._text, self._schrift, Rectangle(innen + bild + self._px(LUECKE), oben, self._textbreite, self._texthoehe),
                              self._farbe, self._satz)

    def _ablauf(self):
        """Solange die Maus darüber ist, bleibt es stehen."""
        maus, r = wintypes.POINT(), wintypes.RECT()
        _user32.GetCursorPos(ctypes.byref(maus))
        _user32.GetWindowRect(wintypes.HWND(self._griff), ctypes.byref(r))
        if r.left <= maus.x < r.right and r.top <= maus.y < r.bottom:
            self._bis = max(self._bis, time.monotonic() + 1.5)
        elif time.monotonic() > self._bis:
            self.weg()

    def weg(self):
        self._uhr.Stop()
        _user32.ShowWindow(wintypes.HWND(self._griff), 0)
