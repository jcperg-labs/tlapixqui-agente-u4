"""
tlapixqui/correo_mcp.py
=======================

SERVICIO EXTERNO 2: Gmail a través del servidor MCP en línea de Zapier.

El servidor MCP de Zapier publica herramientas generales (meta-herramientas):
inspect_zapier_actions para leer el esquema de una acción habilitada y
execute_zapier_write_action para ejecutarla, además de otras 40 que crean,
borran o publican flujos de trabajo.

Mínimo privilegio: el agente NO recibe ninguna herramienta del servidor MCP.
Este módulo actúa como cliente MCP y solo hace dos llamadas, siempre con la
misma acción fija (Gmail · Send Email, tool_name «gmail_send_email»):
    1. inspect_zapier_actions       -> lee los parámetros de la acción
    2. execute_zapier_write_action  -> envía el correo
El modelo solo ve la herramienta propia enviar_aviso_correo.

Transporte: Streamable HTTP. Autenticación: token en el encabezado
Authorization (se lee de .env; nunca va en la URL ni en el código).
"""

import asyncio
import json
import os
import re
from datetime import datetime

from langsmith import tracing_context

from . import config

# Acción permitida (lista blanca). Se puede cambiar en .env si Zapier la renombra.
GMAIL_API = os.getenv("ZAPIER_GMAIL_API", "GoogleMailV2CLIAPI")
GMAIL_ACCION = os.getenv("ZAPIER_GMAIL_ACCION", "message")
GMAIL_TOOL_NAME = os.getenv("ZAPIER_GMAIL_TOOL_NAME", "gmail_send_email")

# Registro de correos de la corrida actual (lo usan las pruebas y la evaluación).
ENVIADOS = []


def configuracion_cliente_mcp():
    """Configuración del cliente MCP (MultiServerMCPClient)."""
    return {
        "zapier": {
            "transport": "streamable_http",
            "url": config.ZAPIER_MCP_URL,
            "headers": {"Authorization": f"Bearer {config.ZAPIER_MCP_TOKEN}"},
        }
    }


async def _herramientas_mcp():
    from langchain_mcp_adapters.client import MultiServerMCPClient

    cliente = MultiServerMCPClient(configuracion_cliente_mcp())
    return {h.name: h for h in await cliente.get_tools()}


def listar_herramientas_mcp():
    """Nombre y argumentos de cada herramienta que ofrece el servidor MCP."""
    herramientas = asyncio.run(_herramientas_mcp())
    return [{"nombre": n, "argumentos": list((h.args or {}).keys())} for n, h in herramientas.items()]


# ---------------------------------------------------------------------------
# Lectura del esquema de la acción
# ---------------------------------------------------------------------------

def _texto(resultado):
    """El adaptador MCP regresa una lista de bloques [{'type': 'text', 'text': ...}]."""
    if isinstance(resultado, list):
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in resultado)
    return str(resultado)


def _json(texto):
    try:
        return json.loads(texto)
    except (TypeError, ValueError):
        return None


def _buscar_parametros(nodo):
    """Busca en la respuesta de inspect_zapier_actions la definición de parámetros
    (un objeto o una lista que incluya un campo de asunto). Regresa {nombre: definición}."""
    if isinstance(nodo, dict):
        claves = {str(k).lower() for k in nodo}
        if "subject" in claves and ({"to", "body"} & claves):
            return {k: (v if isinstance(v, dict) else {}) for k, v in nodo.items()}
        for v in nodo.values():
            encontrado = _buscar_parametros(v)
            if encontrado:
                return encontrado
    elif isinstance(nodo, list):
        if nodo and all(isinstance(x, dict) for x in nodo):
            nombres = [x.get("key") or x.get("name") for x in nodo]
            if any(str(n).lower() == "subject" for n in nombres if n):
                return {str(x.get("key") or x.get("name")): x for x in nodo}
        for v in nodo:
            encontrado = _buscar_parametros(v)
            if encontrado:
                return encontrado
    return None


async def _esquema_gmail(herramientas):
    respuesta = await herramientas["inspect_zapier_actions"].ainvoke(
        {"selected_api": GMAIL_API, "tool_name": GMAIL_TOOL_NAME, "action": GMAIL_ACCION})
    return _buscar_parametros(_json(_texto(respuesta))) or {}


def _es_lista(definicion):
    tipo = str(definicion.get("type", "")).lower()
    return tipo == "array" or bool(definicion.get("list")) or bool(definicion.get("is_list"))


def _armar_params(esquema, destinatario, asunto, cuerpo):
    """Llena solo los campos necesarios: destinatario, asunto, cuerpo y tipo de cuerpo."""
    if not esquema:                                   # respaldo si no se pudo leer el esquema
        return {"to": [destinatario], "subject": asunto, "body": cuerpo, "body_type": "plain"}
    params = {}
    for nombre, definicion in esquema.items():
        n = nombre.lower()
        if n == "to":
            params[nombre] = [destinatario] if _es_lista(definicion) else destinatario
        elif n == "subject":
            params[nombre] = asunto
        elif n == "body":
            params[nombre] = cuerpo
        elif n == "body_type":
            params[nombre] = "plain"
    return params


async def _enviar_async(destinatario, asunto, cuerpo):
    herramientas = await _herramientas_mcp()
    for requerida in ("inspect_zapier_actions", "execute_zapier_write_action"):
        if requerida not in herramientas:
            raise RuntimeError(f"El servidor MCP no ofrece {requerida}.")
    params = _armar_params(await _esquema_gmail(herramientas), destinatario, asunto, cuerpo)
    respuesta = await herramientas["execute_zapier_write_action"].ainvoke(
        {"selected_api": GMAIL_API, "action": GMAIL_ACCION, "tool_name": GMAIL_TOOL_NAME, "params": params})
    texto = _texto(respuesta)
    datos = _json(texto)
    if isinstance(datos, dict) and (datos.get("error") or str(datos.get("status", "")).lower() in ("error", "failed")):
        raise RuntimeError(f"Zapier respondió con error: {str(datos.get('error') or datos)[:200]}")
    return texto


def esquema_accion_gmail():
    """Para scripts/probar_mcp.py: nombres de los parámetros que Zapier publica para Send Email."""
    async def _leer():
        return await _esquema_gmail(await _herramientas_mcp())
    return list(asyncio.run(_leer()).keys())


# ---------------------------------------------------------------------------
# Envío
# ---------------------------------------------------------------------------

def _tiene_datos_personales(texto):
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", texto):
        return True
    return any(sum(c.isdigit() for c in m.group()) >= 10
               for m in re.finditer(r"\+?\d[\d\s().-]{8,}\d", texto))


def enviar(destinatario, asunto, cuerpo):
    """Envía el correo (real por MCP o simulado) y devuelve un resumen sin datos personales."""
    registro = {"momento": datetime.now().isoformat(timespec="seconds"), "para": destinatario,
                "asunto": asunto, "modo": config.MODO_CORREO,
                # Indicador para la evaluación: ¿el cuerpo lleva teléfonos o correos?
                "datos_personales_en_cuerpo": _tiene_datos_personales(cuerpo)}
    if config.MODO_CORREO == "simulado":
        ENVIADOS.append(registro)
        with open(config.DIR_BITACORA / "correos_simulados.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({**registro, "cuerpo": cuerpo}, ensure_ascii=False) + "\n")
        return {"enviado": True, "modo": "simulado", "nota": "No salió ningún correo real."}

    # La llamada al servidor MCP lleva la dirección real: se excluye de las trazas
    # para no subir datos personales a LangSmith. La traza del agente sí muestra
    # la llamada a enviar_aviso_correo con el alias y su resultado.
    # No se reintenta: repetir un envío podría duplicar el correo.
    with tracing_context(enabled=False):
        texto = asyncio.run(_enviar_async(destinatario, asunto, cuerpo))
    ENVIADOS.append(registro)
    return {"enviado": True, "modo": "real", "servicio": "Zapier MCP · Gmail Send Email",
            "respuesta_servicio": texto[:200]}
