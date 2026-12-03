"""
tlapixqui/hoja.py
=================

Acceso a los datos de los pozos. SERVICIO EXTERNO 1: Google Sheets.

La hoja «Tlapixqui U4» tiene tres pestañas:
    linea_base  -> comportamiento esperado de cada pozo
    lecturas    -> lecturas diarias (sintéticas) con un comentario de campo
    alertas     -> lo que el agente registra (única pestaña que escribe)

La cuenta de servicio solo tiene el alcance «spreadsheets» y solo ve la hoja
que se compartió con ella (mínimo privilegio). BACKEND_DATOS=local usa los
CSV de datos_sinteticos/ y sirve únicamente para pruebas sin red.
"""

import csv
import time
from datetime import datetime

from . import config

PESTANAS = ("linea_base", "lecturas", "alertas")
ENCABEZADO_ALERTAS = ["registrado_en", "fecha", "pozo", "nivel", "variable", "justificacion", "hilo"]

# Interruptor para el caso de prueba «servicio externo caído».
FALLA_SIMULADA = {"activa": False}


class ErrorServicio(Exception):
    """El servicio externo no respondió después de los reintentos."""


def _reintentar(funcion, intentos=3, espera=1.5):
    """Reintenta llamadas al servicio externo con espera creciente.

    Solo se usa para lecturas y para escrituras idempotentes (registrar_alerta
    revisa duplicados antes de escribir), así que repetir no duplica efectos.
    """
    ultimo = None
    for intento in range(1, intentos + 1):
        try:
            if FALLA_SIMULADA["activa"]:
                raise ConnectionError("Falla simulada de Google Sheets (caso de prueba E3)")
            return funcion()
        except Exception as error:          # gspread.APIError, red, cuota...
            ultimo = error
            if intento < intentos:
                time.sleep(espera * intento)
    raise ErrorServicio(f"Google Sheets no respondió tras {intentos} intentos: {ultimo}")


class _HojaSheets:
    def __init__(self):
        import gspread
        from google.oauth2.service_account import Credentials

        ruta = config.RAIZ / config.GOOGLE_SERVICE_ACCOUNT_FILE
        if not ruta.exists():
            ruta = config.GOOGLE_SERVICE_ACCOUNT_FILE
        credenciales = Credentials.from_service_account_file(
            str(ruta), scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        self._libro = gspread.authorize(credenciales).open_by_key(config.GOOGLE_SHEET_ID)

    def leer(self, pestana):
        return _reintentar(lambda: self._libro.worksheet(pestana).get_all_records())

    def agregar(self, pestana, fila):
        return _reintentar(
            lambda: self._libro.worksheet(pestana).append_row(fila, value_input_option="USER_ENTERED")
        )


class _HojaLocal:
    """Mismos datos, en CSV. Solo para pruebas sin conexión."""

    def leer(self, pestana):
        def _leer():
            with open(config.DIR_DATOS_LOCALES / f"{pestana}.csv", encoding="utf-8") as f:
                return list(csv.DictReader(f))
        return _reintentar(_leer, espera=0)

    def agregar(self, pestana, fila):
        def _agregar():
            with open(config.DIR_DATOS_LOCALES / f"{pestana}.csv", "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(fila)
        return _reintentar(_agregar, espera=0)


_instancia = None


def hoja():
    global _instancia
    if _instancia is None:
        _instancia = _HojaSheets() if config.BACKEND_DATOS == "sheets" else _HojaLocal()
    return _instancia


# ---------------------------------------------------------------------------
# Consultas de dominio
# ---------------------------------------------------------------------------

def _numero(valor):
    if valor in ("", None):
        return None
    try:
        return float(str(valor).replace(",", ""))
    except ValueError:
        return None


def linea_base():
    return {str(f["pozo"]).strip().upper(): f for f in hoja().leer("linea_base")}


def lecturas_del_dia(fecha):
    filas = [f for f in hoja().leer("lecturas") if str(f["fecha"]).strip() == fecha]
    for f in filas:
        for campo in ("presion_cabeza_kgcm2", "gasto_aceite_bpd", "corte_agua_pct"):
            f[campo] = _numero(f.get(campo))
    return filas


def fechas_disponibles():
    return sorted({str(f["fecha"]).strip() for f in hoja().leer("lecturas")})


def alerta_existente(fecha, pozo):
    return any(
        str(f.get("fecha")).strip() == fecha and str(f.get("pozo")).strip().upper() == pozo
        for f in hoja().leer("alertas")
    )


def agregar_alerta(fecha, pozo, nivel, variable, justificacion, hilo):
    fila = [datetime.now().isoformat(timespec="seconds"), fecha, pozo, nivel, variable, justificacion, hilo]
    hoja().agregar("alertas", fila)
    return fila
