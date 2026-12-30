"""Das Fenster über der Taskleiste und das Symbol im Infobereich (pywebview und Windows Forms, beides ist mit pywebview da)."""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes
from pathlib import Path

from .popup import ANTWORT_S, Popup

log = logging.getLogger(__name__)

NAME = "Local Smarthome"
BREITE, HOEHE, ABSTAND = 440, 800, 12
_user32 = ctypes.windll.user32
_ERWEITERT, _OHNE_TASKLEISTE, _IN_TASKLEISTE = -20, 0x80, 0x40000     # GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW
_user32.WindowFromPoint.argtypes = [wintypes.POINT]
_WURZEL, _BESITZER = 2, 3                            # GA_ROOT, GA_ROOTOWNER
_ECKEN, _RUND = 33, 2                               # DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND


def platz(bereich: tuple[int, int, int, int], skala: float) -> tuple[int, int, int, int]:
    """(x, y, Breite, Höhe) unten rechts im freien Bereich eines Bildschirms (links, oben, Breite, Höhe; ohne Taskleiste)."""
    x, y, b, h = bereich
    rand = round(ABSTAND * skala)
    breite, hoehe = min(round(BREITE * skala), b - 2 * rand), min(round(HOEHE * skala), h - 2 * rand)
    return x + b - breite - rand, y + h - hoehe - rand, breite, hoehe


def ohne_taskleiste(griff: int):
    """Kein Eintrag in der Taskleiste. Windows Forms setzt WS_EX_APPWINDOW, und das ginge vor – also muss es weg (30.12.2026)."""
    stil = _user32.GetWindowLongW(griff, _ERWEITERT)
    neu = (stil | _OHNE_TASKLEISTE) & ~_IN_TASKLEISTE
    if neu != stil:
        _user32.SetWindowLongW(griff, _ERWEITERT, neu)


def klick_ausserhalb(griff: int) -> bool | None:
    """Hat ein anderes Programm den Vordergrund? None: noch offen, gleich wieder fragen.

    Solange eine Maustaste gedrückt ist, bleibt es offen: So lassen sich Dateien aus dem Explorer hineinziehen. Liegt die Maus beim
    Loslassen über dem Fenster, war das kein Klick außerhalb. Eigene Dialoge (Datei auswählen) gehören dem Fenster und zählen auch nicht.
    """
    vorn = _user32.GetForegroundWindow()
    if vorn and (vorn == griff or _user32.GetAncestor(wintypes.HWND(vorn), _BESITZER) == griff):
        return False
    if not vorn or any(_user32.GetAsyncKeyState(taste) & 0x8000 for taste in (1, 2)):
        return None
    maus, r = wintypes.POINT(), wintypes.RECT()
    _user32.GetCursorPos(ctypes.byref(maus))
    _user32.GetWindowRect(wintypes.HWND(griff), ctypes.byref(r))
    unter_maus = _user32.GetAncestor(wintypes.HWND(_user32.WindowFromPoint(maus)), _WURZEL)
    return not (unter_maus == griff and r.left <= maus.x < r.right and r.top <= maus.y < r.bottom)


class Fenster:
    """menue: Funktionen fürs Kontextmenü; melden: Ereignis an die Oberfläche; beenden: läuft einmal am Schluss.

    icon_neu: Symbol mit rotem Punkt; timertext: was abgelaufen ist (leer = nichts); timer_aus: Klick auf das Timer-Popup.
    """

    def __init__(self, bruecke, seite: str, icon: Path, menue: dict, melden, beenden, icon_neu: Path, timertext, timer_aus):
        import webview

        self._webview, self._icon, self._menue, self._melden, self._beenden = webview, icon, menue, melden, beenden
        self._icon_neu, self._timertext, self._timer_aus = icon_neu, timertext, timer_aus
        self._schluss = False
        self._verloren = 0.0                       # wann das Fenster zuletzt den Vordergrund verlor
        self._abgelegt = 0                         # Fenster, aus dem gerade eine Datei hierher gezogen wurde
        self._f = webview.create_window(NAME, html=seite, js_api=bruecke, width=BREITE, height=HOEHE, frameless=True, easy_drag=False,
                                        resizable=False, hidden=True, background_color="#151614")
        self._f.events.closing += self._soll_zugehen

    def starten(self, sichtbar: bool):
        """Läuft, bis die App beendet wird."""
        self._webview.start(self._eingerichtet, (sichtbar,), icon=str(self._icon))

    # ------------------------------------------------------------ Aufbau (im Fenster-Thread)

    def _im_fenster(self, was):
        from System import Func, Type

        self._f.native.Invoke(Func[Type](was))

    def _eingerichtet(self, sichtbar: bool):
        try:
            self._f.events.loaded.wait(15)
            self._im_fenster(self._bauen)
            if sichtbar:
                self.zeigen()
            else:
                self._melden("zu")
                self.timer_zeigen()                # während die App aus war, ist einer abgelaufen
        except Exception:  # noqa: BLE001
            log.exception("Fenster ließ sich nicht einrichten")
            self.schliessen()

    def _bauen(self):
        from System.Drawing import Icon
        from System.Windows.Forms import ContextMenuStrip, MouseButtons, NotifyIcon, SystemInformation, Timer, ToolStripMenuItem

        griff = self._griff()
        ctypes.windll.dwmapi.DwmSetWindowAttribute(griff, _ECKEN, ctypes.byref(ctypes.c_int(_RUND)), 4)
        self._uhr = Timer()                        # erst kurz danach steht fest, wer den Vordergrund bekommen hat
        self._uhr.Interval = 100
        self._uhr.Tick += lambda *_: self._pruefen()
        self._f.native.Deactivate += lambda *_: self._verlassen()

        menue = ContextMenuStrip()
        for text, was in self._menue.items():
            eintrag = ToolStripMenuItem(text)
            eintrag.Click += lambda *_, was=was: threading.Thread(target=was, daemon=True).start()
            menue.Items.Add(eintrag)
        self._symbol = NotifyIcon()
        self._ruhig, self._neu = (Icon(str(i), SystemInformation.SmallIconSize) for i in (self._icon, self._icon_neu))
        self._symbol.Icon = self._ruhig
        self._symbol.Text, self._symbol.ContextMenuStrip, self._symbol.Visible = NAME, menue, True
        self._symbol.MouseUp += lambda _, e: self._umschalten(True) if e.Button == MouseButtons.Left else None
        self._hinweis = Popup(str(self._icon), self._antwort_oeffnen, dauer_s=ANTWORT_S)
        self._alarm = Popup(str(self._icon), lambda: threading.Thread(target=self._timer_aus, daemon=True).start(), warm=True)

    def _griff(self) -> int:
        return self._f.native.Handle.ToInt32()

    # ------------------------------------------------------------ Zeigen und verstecken

    def _zeigen(self):
        from System.Windows.Forms import Cursor, Screen

        form = self._f.native
        b = Screen.FromPoint(Cursor.Position).WorkingArea
        x, y, breite, hoehe = platz((b.X, b.Y, b.Width, b.Height), _user32.GetDpiForWindow(self._griff()) / 96)
        form.SetBounds(x, y, breite, hoehe)
        ohne_taskleiste(self._griff())             # vor jedem Zeigen: Windows Forms kann den Stil neu setzen
        form.Show()
        form.TopMost = True                        # nach vorn holen, danach darf anderes wieder darüber
        form.TopMost = False
        form.Activate()
        form.browser.webview.Focus()
        self._punkt(False)
        self._hinweis.weg()
        self._alarm.weg()                          # im Fenster steht der Timer selbst
        self._melden("offen")

    def _verlassen(self):
        self._verloren = time.monotonic()
        if self._f.native.Visible:
            self._uhr.Start()

    def _pruefen(self):
        """Nach einem Klick außerhalb blendet sich das Fenster aus (Bens Wunsch, 30.12.2026)."""
        if self._abgelegt:
            if _user32.GetForegroundWindow() == self._abgelegt and not any(_user32.GetAsyncKeyState(t) & 0x8001 for t in (1, 2)):
                return
            self._abgelegt = 0
        draussen, vorn = klick_ausserhalb(self._griff()), _user32.GetForegroundWindow()
        if draussen is None:
            return
        if not draussen and vorn != self._griff() and _user32.GetAncestor(wintypes.HWND(vorn), _BESITZER) != self._griff():
            self._abgelegt = vorn                  # Datei hineingezogen: Windows lässt den Vordergrund beim anderen Programm, also
            return                                 # meldet es den nächsten Klick nicht. Darum selbst darauf warten.
        self._uhr.Stop()
        if draussen and self._f.native.Visible:
            self._verloren = time.monotonic()
            self._verstecken()

    def _verstecken(self):
        self._uhr.Stop()
        self._abgelegt = 0
        self._f.native.Hide()
        self._melden("zu")                         # dann fragt die Oberfläche nichts mehr ab
        self._timer_zeigen()                       # klingelt es noch, geht es als Popup weiter

    def _umschalten(self, per_klick: bool = False):
        """Liegt es vorn, geht es zu, sonst kommt es nach vorn. Der Klick aufs Symbol nimmt ihm selbst schon den Vordergrund."""
        eben = per_klick and (self._uhr.Enabled or time.monotonic() - self._verloren < 0.4)
        if self._f.native.Visible and (eben or _user32.GetForegroundWindow() == self._griff()):
            self._verstecken()
        elif not eben:                             # sonst hat dieser Klick es gerade schon ausgeblendet
            self._zeigen()

    def zeigen(self):
        self._im_fenster(self._zeigen)

    def umschalten(self):
        self._im_fenster(self._umschalten)

    def verstecken(self):
        self._im_fenster(self._verstecken)

    # ------------------------------------------------------------ Hinweise bei geschlossenem Fenster

    def antwort(self, text: str):
        """Eine Antwort ist fertig: roter Punkt am Symbol und Popup, falls das Fenster zu ist."""
        self._im_fenster(lambda: self._antwort(text))

    def _antwort(self, text: str):
        if self._f.native.Visible:
            return
        self._punkt(True)
        self._hinweis.zeigen(text, self._alarm.hoehe if self._alarm.offen else 0)
        if self._alarm.offen:
            self._alarm.setzen()                   # wieder nach vorn, sonst liegt der Schatten der Antwort darauf

    def _punkt(self, an: bool):
        self._symbol.Icon = self._neu if an else self._ruhig
        self._symbol.Text = f"{NAME}: neue Antwort" if an else NAME

    def _antwort_oeffnen(self):
        self._zeigen()
        self._melden("start")                      # auch wenn zuletzt die Einstellungen offen waren

    def timer_zeigen(self):
        """Nach jeder Änderung an den abgelaufenen Timern aufrufen."""
        self._im_fenster(self._timer_zeigen)

    def _timer_zeigen(self):
        text = self._timertext()
        text = "" if self._f.native.Visible else text
        if not text:
            self._alarm.weg()
        else:
            self._alarm.zeigen(text)
        if self._hinweis.offen:
            self._hinweis.setzen(self._alarm.hoehe if text else 0)
            if text:
                self._alarm.setzen()

    # ------------------------------------------------------------ Ende

    def _soll_zugehen(self):
        """Alt+F4 versteckt nur, die Musik läuft weiter. Beendet wird über das Menü. False hält das Fenster offen."""
        if self._schluss:
            return True
        self._verstecken()
        return False

    def schliessen(self):
        if self._schluss:
            return
        self._schluss = True
        try:
            self._beenden()
        finally:
            if hasattr(self, "_symbol"):
                self._im_fenster(self._symbol.Dispose)        # sonst bleibt es stehen, bis die Maus darüberfährt
            self._f.destroy()
