"""Gehirn: Claude über die Anthropic-API (inkl. Websuche)."""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import TYPE_CHECKING, Callable

from .gehirn_aufrufe import _json_objekt
from .gehirn_basis import MAX_SCHRITTE, GehirnBasis, _abwechselnd, _sagen
from .gehirn_texte import BILD_ZUM_ANSEHEN
from .werkzeuge import Werkzeuge

if TYPE_CHECKING:
    import anthropic   # sonst erst in Gehirn.__init__: das Laden dauert Sekunden und kostet RAM

log = logging.getLogger("assistent.gehirn")   # derselbe Name in allen gehirn_*.py


class Gehirn(GehirnBasis):
    """Claude über die Anthropic-API."""

    def __init__(self, cfg: dict, werkzeuge: Werkzeuge, client: anthropic.Anthropic | None = None):
        super().__init__(cfg, werkzeuge, cfg["claude"],
                         bool(cfg["claude"].get("websuche")) or getattr(werkzeuge, "web_aktiv", False))
        if client is None:
            import anthropic   # lazy: nur laden, wenn Claude auch das Gehirn ist

            client = anthropic.Anthropic(max_retries=2, timeout=60)
        self.client = client
        from .protokoll import ziel

        self.beschreibung = f"Claude (Anthropic Cloud) → {ziel('https://api.anthropic.com')}, Modell {self.c['modell']}"

    def _ki_json(self, system: str, *verlauf: str) -> dict | None:
        self._ki_fehler = ""
        try:
            antwort = self.client.messages.create(model=self.c["modell"], max_tokens=700, system=system,
                                                  messages=_abwechselnd(verlauf))
            return _json_objekt("".join(b.text for b in antwort.content if b.type == "text"))
        except Exception as e:  # noqa: BLE001
            self._ki_fehler_merken(e)
            return None

    def _system(self) -> list[dict]:
        fest, kontext = self._system_texte()
        return [{"type": "text", "text": fest}, {"type": "text", "text": kontext}]

    def _tools(self) -> list[dict]:
        tools = self._definitionen()
        if self.c.get("websuche"):
            a = self.cfg["assistent"]
            suche = {
                "type": self.c.get("websuche_version", "web_search_20250305"),
                "name": "web_search",
                "max_uses": int(self.c.get("websuche_max", 3)),
            }
            ort = {k: v for k, v in {
                "type": "approximate", "city": a.get("ort"), "region": a.get("region"),
                "country": a.get("land"), "timezone": a.get("zeitzone"),
            }.items() if v}
            if len(ort) > 1:
                suche["user_location"] = ort
            tools.append(suche)
        return tools

    # ------------------------------------------------------------ Fragen

    def fragen(self, text: str, bei_text: Callable[[str], None],
               abbruch: threading.Event | None = None, bei_bildern: Callable[[list[dict]], None] | None = None,
               handy_timer=None, anhang=None, bei_videos: Callable[[list[dict]], None] | None = None,
               pc_musik=None) -> str:
        """Schickt die Frage an Claude, streamt Text an bei_text, führt Werkzeuge aus.

        Gibt den gesamten gesprochenen Antworttext zurück.
        """
        abbruch = abbruch or threading.Event()
        with self._lock:
            antwort = self._frage_beginnen(text, bei_text, bei_bildern, bei_videos, handy_timer, pc_musik)
            if antwort is not None:
                return antwort
            self._quittung_beginnen(text, bool(anhang))
            bei_text = puffer = self._ton_puffer(bei_text)
            runde: list[dict] = [{"role": "user", "content": anhang.anthropic(text) if anhang else text}]
            self._adressen.merken_frage(runde[0]["content"])     # auch die Anhänge
            gesamt = []
            mit_bild: list[tuple[dict, str]] = []   # Ergebnisse, an denen ein Bild hängt: im Verlauf bleibt nur der Text

            for _ in range(MAX_SCHRITTE):
                if abbruch.is_set():
                    return "".join(gesamt)
                t = time.monotonic()
                with self.client.messages.stream(
                    model=self.c["modell"],
                    max_tokens=int(self.c["max_tokens"]),
                    system=self._system(),
                    tools=self._tools(),
                    messages=self._verlauf() + runde,
                ) as stream:
                    for ereignis in stream:
                        if abbruch.is_set():
                            log.info("Antwort abgebrochen")
                            return "".join(gesamt)
                        if ereignis.type == "content_block_delta" and ereignis.delta.type == "text_delta":
                            _sagen(ereignis.delta.text, gesamt, bei_text)
                        elif ereignis.type == "content_block_start" and \
                                ereignis.content_block.type in ("server_tool_use", "tool_use"):
                            # Bisherigen Text sofort sprechen ("Moment, ich schau nach."),
                            # während das Werkzeug läuft.
                            bei_text("\n")
                            if ereignis.content_block.name == "web_search":   # sucht bei Anthropic
                                puffer.freigeben()
                                getattr(self.werkzeuge, "fuellen", lambda: None)()
                            log.info("Werkzeug: %s", ereignis.content_block.name)
                    nachricht = stream.get_final_message()

                log.info("Gehirn %s: %.1fs, %s, in=%d out=%d", self.beschreibung, time.monotonic() - t,
                         nachricht.stop_reason, nachricht.usage.input_tokens, nachricht.usage.output_tokens)
                runde.append({"role": "assistant", "content": nachricht.content})
                if any(b.type == "server_tool_use" for b in nachricht.content):   # Websuche → Antwort sprechen
                    self._ton_moeglich = False
                for b in nachricht.content:         # Treffer der Websuche von Anthropic
                    if b.type == "web_search_tool_result" and isinstance(b.content, list):
                        self._adressen.merken_ergebnis(json.dumps({"treffer": [{"url": t.url} for t in b.content if getattr(t, "url", None)]}))

                if nachricht.stop_reason == "tool_use":
                    ergebnisse, aufrufe = [], []
                    spaeter = self._zurueckstellen([b.name for b in nachricht.content if b.type == "tool_use"])
                    nr = -1
                    for block in nachricht.content:
                        if block.type == "tool_use":
                            nr += 1
                            if abbruch.is_set():   # "Stopp": nichts mehr ausführen
                                return "".join(gesamt)
                            eingabe, fehler = dict(block.input or {}), ""
                            if nr in spaeter:
                                fehler = self._zurueckgestellt(block.name)
                            else:
                                eingabe, fehler = self._aufruf_pruefen(block.name, eingabe, text, self._verlauf() + runde)
                            ausgabe = fehler or self._ausfuehren(block.name, eingabe)
                            log.info("  %s(%s) -> %s", block.name, eingabe, ausgabe[:200])
                            ergebnisse.append({"type": "tool_result", "tool_use_id": block.id, "content": ausgabe})
                            if self._bild:
                                ergebnisse[-1]["content"] = [
                                    {"type": "text", "text": f"{ausgabe}\n{BILD_ZUM_ANSEHEN.format(rest=self._nach_dem_bild())}"},
                                    {"type": "image", "source": {"type": "base64", "media_type": self._bild["typ"],
                                                                 "data": self._bild["b64"]}}]
                                mit_bild.append((ergebnisse[-1], ausgabe))
                                self._bild = None
                            aufrufe.append((block.name, ausgabe))
                    runde.append({"role": "user", "content": ergebnisse})
                    if self._quittung_pruefen(aufrufe):
                        gesamt.clear()
                        puffer.verwerfen()
                        runde.append({"role": "assistant", "content": "Erledigt."})   # Verlauf vollständig halten
                        break
                    if not self._ton_moeglich:      # auch anderes gefragt: jetzt darf gesprochen werden
                        puffer.freigeben()
                    fester_satz = self._schalt_antwort(aufrufe) or self._radio_antwort(aufrufe)
                    if fester_satz:
                        _sagen(fester_satz, gesamt, bei_text)
                        runde.append({"role": "assistant", "content": fester_satz})
                        break
                    self._trocken_ansagen(aufrufe, gesamt, bei_text)
                    if self._nur_bilder(aufrufe):
                        runde.append({"role": "assistant", "content": self._bilder_satz()})
                        break
                    continue
                if nachricht.stop_reason == "pause_turn":
                    continue
                break

            self._nichts_geschaltet_ansagen(runde, gesamt, bei_text)
            self._stummes_ende(runde, gesamt, bei_text, [])
            self._seite_nennen(runde, gesamt, bei_text)
            self._nur_noch_bestaetigt(runde, gesamt, puffer)
            puffer.freigeben()
            for m, ausgabe in mit_bild:
                m["content"] = ausgabe
            # Nur vollständige Runden in den Verlauf übernehmen
            if runde[-1]["role"] == "assistant":
                if anhang:   # Bilder und Dateitext nicht im Verlauf mitschleppen
                    runde[0] = {"role": "user", "content": anhang.verlauf(text)}
                self.runden.append(runde)
            self.letzte_aktivitaet = time.monotonic()
            return "".join(gesamt)
