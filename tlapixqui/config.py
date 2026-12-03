"""
tlapixqui/config.py
===================

Carga la configuración desde el archivo .env (nunca desde el código) y la
valida al arrancar. Si falta una llave, el programa se detiene con un
mensaje claro en lugar de fallar a media conversación.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ / ".env")


def _lista(nombre):
    valor = os.getenv(nombre, "")
    return [v.strip().lower() for v in valor.split(",") if v.strip()]


# --- Modelo (gratuito: nivel gratuito de Gemini) ---------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip()

# --- Servicio externo 1: Google Sheets (API directa) -----------------------
BACKEND_DATOS = os.getenv("BACKEND_DATOS", "sheets").strip().lower()   # sheets | local
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "credenciales/cuenta_servicio.json").strip()
GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "").strip()

# --- Servicio externo 2: Gmail a través del servidor MCP de Zapier ---------
ZAPIER_MCP_URL = os.getenv("ZAPIER_MCP_URL", "https://mcp.zapier.com/api/v1/connect").strip()
ZAPIER_MCP_TOKEN = os.getenv("ZAPIER_MCP_TOKEN", "").strip()
ZAPIER_MCP_TOOL = os.getenv("ZAPIER_MCP_TOOL", "").strip()          # vacío = autodetectar
MODO_CORREO = os.getenv("MODO_CORREO", "real").strip().lower()       # real | simulado

# Alias de destinatarios: el modelo solo ve el alias ("guardia"); la dirección
# real vive aquí y nunca entra al prompt ni a las trazas.
CORREO_GUARDIA = os.getenv("CORREO_GUARDIA", "").strip().lower()
ALIAS_DESTINATARIOS = {"guardia": CORREO_GUARDIA} if CORREO_GUARDIA else {}
DESTINATARIOS_PERMITIDOS = set(_lista("DESTINATARIOS_PERMITIDOS")) | set(ALIAS_DESTINATARIOS.values())

# --- Observabilidad (LangSmith lee estas variables por su cuenta) ----------
LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "tlapixqui-u4")
os.environ.setdefault("LANGSMITH_PROJECT", LANGSMITH_PROJECT)

# --- Memoria y límites -------------------------------------------------------
DIR_MEMORIA = RAIZ / "memoria"
DIR_BITACORA = RAIZ / "bitacora"
DIR_DATOS_LOCALES = RAIZ / "datos_sinteticos"
MAX_MENSAJES_VISIBLES = int(os.getenv("MAX_MENSAJES_VISIBLES", "40"))
LIMITE_PASOS = int(os.getenv("LIMITE_PASOS", "40"))
MAX_CORREOS_POR_HILO = int(os.getenv("MAX_CORREOS_POR_HILO", "1"))
MAX_ALERTAS_POR_HILO = int(os.getenv("MAX_ALERTAS_POR_HILO", "10"))
MAX_LARGO_ENTRADA = int(os.getenv("MAX_LARGO_ENTRADA", "2000"))

for carpeta in (DIR_MEMORIA, DIR_BITACORA):
    carpeta.mkdir(exist_ok=True)


def verificar(requiere_modelo=True):
    """Devuelve la lista de problemas de configuración (vacía si todo está bien)."""
    problemas = []
    if requiere_modelo and not GEMINI_API_KEY:
        problemas.append("Falta GEMINI_API_KEY en .env")
    if BACKEND_DATOS == "sheets":
        if not GOOGLE_SHEET_ID:
            problemas.append("Falta GOOGLE_SHEET_ID en .env")
        if not (RAIZ / GOOGLE_SERVICE_ACCOUNT_FILE).exists() and not Path(GOOGLE_SERVICE_ACCOUNT_FILE).exists():
            problemas.append(f"No encuentro el archivo de la cuenta de servicio: {GOOGLE_SERVICE_ACCOUNT_FILE}")
    if not CORREO_GUARDIA:
        problemas.append("Falta CORREO_GUARDIA en .env (el correo del alias «guardia»)")
    if MODO_CORREO == "real" and not ZAPIER_MCP_TOKEN:
        problemas.append("Falta ZAPIER_MCP_TOKEN en .env (o usa MODO_CORREO=simulado)")
    return problemas
