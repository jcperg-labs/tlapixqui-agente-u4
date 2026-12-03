"""
Llena la hoja de Google «Tlapixqui U4» con los datos sintéticos de datos_sinteticos/.

Crea (o vacía y reescribe) las pestañas linea_base, lecturas y alertas.
Requiere en .env: GOOGLE_SHEET_ID y GOOGLE_SERVICE_ACCOUNT_FILE, y que la hoja
esté compartida como Editor con el correo de la cuenta de servicio.

Uso:  python scripts/cargar_datos_sinteticos.py
"""

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gspread  # noqa: E402
from google.oauth2.service_account import Credentials  # noqa: E402

from tlapixqui import config  # noqa: E402


def main():
    if not config.GOOGLE_SHEET_ID:
        sys.exit("Falta GOOGLE_SHEET_ID en .env")
    ruta = config.RAIZ / config.GOOGLE_SERVICE_ACCOUNT_FILE
    credenciales = Credentials.from_service_account_file(
        str(ruta), scopes=["https://www.googleapis.com/auth/spreadsheets"])
    libro = gspread.authorize(credenciales).open_by_key(config.GOOGLE_SHEET_ID)
    existentes = {w.title: w for w in libro.worksheets()}

    for pestana in ("linea_base", "lecturas", "alertas"):
        with open(config.DIR_DATOS_LOCALES / f"{pestana}.csv", encoding="utf-8") as f:
            filas = list(csv.reader(f))
        if pestana == "alertas":
            filas = filas[:1]                     # solo el encabezado: el agente la llena
        hoja = existentes.get(pestana) or libro.add_worksheet(pestana, rows=200, cols=len(filas[0]))
        hoja.clear()
        hoja.update(filas, "A1", value_input_option="USER_ENTERED")
        hoja.format("1:1", {"textFormat": {"bold": True}})
        print(f"✔ {pestana}: {len(filas) - 1} filas")

    if "Hoja 1" in existentes and len(libro.worksheets()) > 3:
        libro.del_worksheet(existentes["Hoja 1"])
    if "Sheet1" in existentes and len(libro.worksheets()) > 3:
        libro.del_worksheet(existentes["Sheet1"])
    print("Listo. Abre la hoja para verificar las tres pestañas.")


if __name__ == "__main__":
    main()
