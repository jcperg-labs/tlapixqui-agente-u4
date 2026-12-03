"""
tlapixqui/correo_mcp.py
=======================

SERVICIO EXTERNO 2: Gmail a través del servidor MCP en línea de Zapier.

El agente no recibe las herramientas del servidor MCP directamente: este
módulo se conecta como cliente MCP, toma SOLO la acción «Gmail: Send Email»
(lista blanca) y la envuelve en una herramienta propia, enviar_aviso_correo.
Así el modelo no puede usar otras acciones que se agreguen al servidor.

Transporte: Streamable HTTP. Autenticación: token en el encabezado
Authorization (se lee de .env; nunca va en la URL ni en el código).
"""

import asyncio
import json
import re
from datetime import datetime

from langsmith import tracing_context

from . import config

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
    return await cliente.get_tools()


def listar_herramientas_mcp():
    """Nombre y argumentos de cada herramienta que ofrece el servidor MCP."""
    herramientas = asyncio.run(_herramientas_mcp())
    return [{"nombre": h.name, "argumentos": list((h.args or {}).keys())} for h in herramientas]


def _elegir_herramienta(herramientas):
    if config.ZAPIER_MCP_TOOL:
        for h in herramientas:
            if h.name == config.ZAPIER_MCP_TOOL:
                return h
        raise RuntimeError(f"El servidor MCP no ofrece la herramienta {config.ZAPIER_MCP_TOOL}")
    candidatas = [h for h in herramientas if "gmail" in h.name.lower() and "send" in h.name.lower()]
    if not candidatas:
        nombres = ", ".join(h.name for h in herramientas) or "(ninguna)"
        raise RuntimeError(f"No encontré «Gmail: Send Email» en el servidor MCP. Herramientas: {nombres}")
    return candidatas[0]


def _argumentos_para(herramienta, destinatario, asunto, cuerpo):
    """Arma los argumentos según el esquema que publica el servidor MCP.

    Zapier puede publicar campos explícitos (to, subject, body) y/o un campo
    de instrucciones en lenguaje natural; se llenan los que existan.
    """
    propiedades = herramienta.args or {}
    args = {}
    for nombre in propiedades:
        n = nombre.lower()
        if "instruction" in n:
            args[nombre] = (f"Send an email to {destinatario} with subject '{asunto}'. "
                            f"Use exactly this body text, without changes:\n{cuerpo}")
        elif n in ("to", "to_email", "recipient", "recipients", "email") or n.startswith("to"):
            args[nombre] = destinatario
        elif "subject" in n:
            args[nombre] = asunto
        elif n in ("body", "body_text", "message", "text") or "body" in n:
            args[nombre] = cuerpo
        elif "output_hint" in n:
            args[nombre] = "confirmation that the email was sent and its message id"
    return args


async def _enviar_async(destinatario, asunto, cuerpo):
    herramienta = _elegir_herramienta(await _herramientas_mcp())
    resultado = await herramienta.ainvoke(_argumentos_para(herramienta, destinatario, asunto, cuerpo))
    return herramienta.name, resultado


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
        nombre, resultado = asyncio.run(_enviar_async(destinatario, asunto, cuerpo))
    ENVIADOS.append(registro)
    texto = str(resultado)
    return {"enviado": True, "modo": "real", "servicio": f"Zapier MCP · {nombre}",
            "respuesta_servicio": texto[:200]}
