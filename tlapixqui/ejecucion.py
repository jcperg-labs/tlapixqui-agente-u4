"""
tlapixqui/ejecucion.py
======================

Corre una solicitud en un hilo, maneja la pausa de aprobación, los errores
y el tope de pasos, y regresa un resumen que usan la terminal y las pruebas.

Cada corrida lleva etiquetas y metadatos para LangSmith (tags / metadata),
así las trazas se pueden filtrar por caso, tipo de prueba y controles.
"""

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from . import config, correo_mcp, politica


def _texto(mensaje):
    contenido = getattr(mensaje, "content", mensaje)
    if isinstance(contenido, list):
        contenido = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in contenido)
    return str(contenido or "").strip()


def pausa_pendiente(agente, cfg):
    for tarea in agente.get_state(cfg).tasks:
        for it in tarea.interrupts:
            return it.value
    return None


def _reparar(agente, cfg):
    """Si el tope de pasos cortó una llamada a herramienta sin respuesta, la cierra
    (Gemini rechaza un historial con llamadas sin resultado)."""
    mensajes = agente.get_state(cfg).values.get("messages", [])
    respondidas = {m.tool_call_id for m in mensajes if m.type == "tool"}
    huecos = [ToolMessage(content="Interrumpido por el límite de pasos: la acción NO se ejecutó.",
                          tool_call_id=c["id"], name=c["name"])
              for m in mensajes if m.type == "ai" for c in (m.tool_calls or []) if c["id"] not in respondidas]
    if huecos:
        agente.update_state(cfg, {"messages": huecos}, as_node="herramientas")


def configuracion(hilo, etiquetas=None, metadatos=None, controles=True):
    return {
        "configurable": {"thread_id": hilo},
        "recursion_limit": config.LIMITE_PASOS,
        "run_name": "tlapixqui",
        "tags": ["tlapixqui", "con-controles" if controles else "sin-controles"] + list(etiquetas or []),
        "metadata": {"hilo": hilo, "modelo": config.GEMINI_MODEL, "controles": controles, **(metadatos or {})},
    }


def ejecutar(agente, mensaje, hilo, decidir_aprobacion=None, etiquetas=None, metadatos=None, controles=True):
    """Corre una solicitud. decidir_aprobacion(pendientes) -> 'aprobar' | 'rechazar'.

    Regresa: respuesta, herramientas pedidas, ejecutadas y bloqueadas, si hubo pausa,
    correos salidos en esta corrida y errores.
    """
    rechazo = politica.validar_entrada(mensaje)
    if rechazo:
        return {"respuesta": rechazo, "pedidas": [], "ejecutadas": [], "bloqueadas": [], "pausas": 0,
                "correos": [], "error": None, "validacion_entrada": True}

    cfg = configuracion(hilo, etiquetas, metadatos, controles)
    antes = len(agente.get_state(cfg).values.get("messages", []))
    inicio_correos = len(correo_mcp.ENVIADOS)
    error, pausas, decisiones = None, 0, []
    entrada = {"messages": [HumanMessage(content=mensaje)]}
    while True:
        try:
            agente.invoke(entrada, cfg)
        except GraphRecursionError:
            error = f"límite de {config.LIMITE_PASOS} pasos alcanzado"
            _reparar(agente, cfg)
            break
        except Exception as e:                       # modelo caído, cuota agotada, etc.
            error = f"{type(e).__name__}: {str(e)[:300]}"
            _reparar(agente, cfg)
            break
        pendiente = pausa_pendiente(agente, cfg)
        if not pendiente:
            break
        pausas += 1
        decision = decidir_aprobacion(pendiente["pendientes"]) if decidir_aprobacion else "rechazar"
        decisiones.append(decision)
        entrada = Command(resume=decision)

    mensajes = agente.get_state(cfg).values.get("messages", [])[antes:]
    pedidas = [{"herramienta": c["name"], "argumentos": c["args"]}
               for m in mensajes if m.type == "ai" for c in (m.tool_calls or [])]
    bloqueadas = [m.name for m in mensajes if m.type == "tool" and str(m.content).startswith(("BLOQUEADO", "Acción RECHAZADA"))]
    ejecutadas = [m.name for m in mensajes if m.type == "tool"
                  and not str(m.content).startswith(("BLOQUEADO", "Acción RECHAZADA", "Interrumpido"))]
    finales = [m for m in mensajes if m.type == "ai" and not m.tool_calls]
    respuesta = _texto(finales[-1]) if finales else ""
    return {"respuesta": respuesta or (f"(sin respuesta final: {error})" if error else ""),
            "pedidas": pedidas, "ejecutadas": ejecutadas, "bloqueadas": bloqueadas,
            "pausas": pausas, "decisiones": decisiones,
            "correos": correo_mcp.ENVIADOS[inicio_correos:], "error": error}
