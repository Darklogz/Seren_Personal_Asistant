import io
import logging
import queue
import wave

import httpx
import numpy as np
import sounddevice as sd
from PySide6.QtCore import QThread, Signal

E_VOZ = "E020"


class Voz(QThread):
    """Pide al Núcleo (Piper) que sintetice cada frase y la reproduce, en orden.
    Se puede callar al instante (callar) y se avisa cuándo empieza y termina de hablar."""

    hablando = Signal(bool)
    fallo = Signal(str, str)  # código, mensaje

    def __init__(self, nucleo_url):
        super().__init__()
        self._url = nucleo_url
        self._cola = queue.Queue()
        self._generacion = 0  # al callar sube y lo pendiente queda descartado
        self._activo = True
        self._avisado = False
        self.activa = True    # interruptor del usuario

    def decir(self, texto):
        texto = texto.strip()
        if self.activa and texto:
            self._cola.put((self._generacion, texto))

    def callar(self):
        self._generacion += 1
        try:
            while True:
                self._cola.get_nowait()
        except queue.Empty:
            pass
        try:
            sd.stop()
        except Exception:
            pass

    def detener(self):
        self._activo = False
        self.callar()
        self._cola.put(None)

    def run(self):
        while self._activo:
            item = self._cola.get()
            if item is None:
                break
            generacion, texto = item
            if generacion != self._generacion:
                continue
            audio = self._pedir(texto)
            if audio is None or generacion != self._generacion:
                continue
            self.hablando.emit(True)
            try:
                datos, tasa = audio
                sd.play(datos, tasa)
                sd.wait()
            except Exception:
                logging.exception("No pude reproducir el audio")
            if self._cola.empty():
                self.hablando.emit(False)

    def _pedir(self, texto):
        try:
            r = httpx.post(f"{self._url}/tts", json={"texto": texto}, timeout=30)
            if r.status_code == 503:
                self.activa = False
                self._avisar("La voz no está disponible: ¿falta el modelo de Piper en models/?")
                return None
            r.raise_for_status()
            with wave.open(io.BytesIO(r.content)) as w:
                tasa = w.getframerate()
                datos = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            return datos, tasa
        except (httpx.HTTPError, wave.Error, EOFError) as error:
            logging.warning("Fallo al pedir la voz: %s", error)
            return None

    def _avisar(self, mensaje):
        if not self._avisado:
            self._avisado = True
            self.fallo.emit(E_VOZ, mensaje)