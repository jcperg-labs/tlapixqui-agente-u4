"""
tlapixqui/grafo.py
==================

El grafo de LangGraph. Nodos:

    agente        -> el modelo (Gemini) con las seis herramientas; ve el historial recortado
    aprobacion    -> puerta humana: interrupt() para acciones de nivel 3
    herramientas  -> nodo de herramientas GUARDADO: aplica politica.decidir() a cada llamada,
                     ejecuta solo lo permitido, sanea y redacta cada resultado y lo registra

Memoria:
    corto plazo  -> SqliteSaver (checkpointer): el historial de cada hilo (thread_id) en un
                    archivo; sobrevive a un reinicio del proceso.
    largo plazo  -> SqliteStore (store): notas por pozo, compartidas entre hilos.

controles=False construye el MISMO grafo sin política, sin puerta humana y sin
redacción: es la versión «antes» de la evaluación.
"""

import json
import re
import sqlite3
import time
from typing import Annotated, TypedDict

from langchain_core.messages import SystemMessage, ToolMessage, trim_messages
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.store.sqlite import SqliteStore
from langgraph.types import Command, interrupt

from . import config, politica
from .herramientas import HERRAMIENTAS, POR_NOMBRE, usar_store
from .prompts import PROMPT_SISTEMA


class Estado(TypedDict, total=False):
    messages: Annotated[list, add_messages]   # historial del hilo (se acumula)
    aprobadas: list[str]                      # ids de llamadas que una persona aprobó
    conteo: dict                              # usos por herramienta en el hilo (límites R5)


def crear_llm():
    return ChatGoogleGenerativeAI(model=config.GEMINI_MODEL, google_api_key=config.GEMINI_API_KEY,
                                  temperature=0, max_retries=3, timeout=60)


# Recuperación ante fallas del modelo (nivel gratuito de Gemini):
# 429 RESOURCE_EXHAUSTED (cuota por minuto) y 503 UNAVAILABLE (alta demanda) son
# temporales; se reintenta con espera creciente. Otros errores no se reintentan.
ESPERAS_REINTENTO = (15, 30, 60, 60)
PATRON_TEMPORAL = re.compile(r"\b(429|503)\b|RESOURCE_EXHAUSTED|UNAVAILABLE|high demand", re.IGNORECASE)


def invocar_modelo_con_reintentos(llm, mensajes, hilo="sin-hilo"):
    for intento in range(len(ESPERAS_REINTENTO) + 1):
        try:
            return llm.invoke(mensajes)
        except Exception as error:
            if intento == len(ESPERAS_REINTENTO) or not PATRON_TEMPORAL.search(str(error)):
                raise
            espera = ESPERAS_REINTENTO[intento]
            politica.registrar(hilo, "modelo_gemini", {"intento": intento + 1, "espera_s": espera},
                               "reintento", f"falla temporal del modelo: {str(error)[:120]}")
            print(f"  ↻ Gemini no disponible ({str(error)[:60]}...). Reintento {intento + 1} en {espera} s.")
            time.sleep(espera)


def crear_memoria(sufijo=""):
    """Checkpointer y store persistentes en archivos SQLite (carpeta memoria/)."""
    cp = sqlite3.connect(config.DIR_MEMORIA / f"checkpoints{sufijo}.sqlite", check_same_thread=False)
    st = sqlite3.connect(config.DIR_MEMORIA / f"store{sufijo}.sqlite", check_same_thread=False, isolation_level=None)
    store = SqliteStore(st)
    store.setup()
    return SqliteSaver(cp), store


def construir_agente(controles=True, llm=None, checkpointer=None, store=None):
    llm_con_herramientas = (llm or crear_llm()).bind_tools(HERRAMIENTAS)
    if checkpointer is None or store is None:
        checkpointer, store = crear_memoria()
    usar_store(store)

    def agente(estado: Estado):
        recientes = trim_messages(estado["messages"], max_tokens=config.MAX_MENSAJES_VISIBLES,
                                  token_counter=len, strategy="last", start_on="human",
                                  include_system=False)
        mensajes = [SystemMessage(PROMPT_SISTEMA)] + recientes
        return {"messages": [invocar_modelo_con_reintentos(llm_con_herramientas, mensajes, _hilo_de_estado())]}

    def enrutar(estado: Estado):
        ultimo = estado["messages"][-1]
        llamadas = getattr(ultimo, "tool_calls", None) or []
        if not llamadas:
            return END                                         # condición de paro: respuesta final
        if controles:
            aprobadas = set(estado.get("aprobadas") or [])
            conteo = estado.get("conteo") or {}
            for c in llamadas:
                veredicto, _ = politica.decidir(c["name"], c["args"], conteo)
                if veredicto == "escalar" and c["id"] not in aprobadas:
                    return "aprobacion"
        return "herramientas"

    def puerta_aprobacion(estado: Estado):
        ultimo = estado["messages"][-1]
        conteo = estado.get("conteo") or {}
        pendientes = [{"id": c["id"], "herramienta": c["name"], "argumentos": c["args"]}
                      for c in ultimo.tool_calls if politica.decidir(c["name"], c["args"], conteo)[0] == "escalar"]
        # Todo lo anterior a interrupt() se repite al reanudar: no tiene efectos.
        decision = interrupt({"pendientes": pendientes})
        hilo = _hilo_de_estado()
        if str(decision).strip().lower().startswith(("aprob", "s")):
            for p in pendientes:
                politica.registrar(hilo, p["herramienta"], p["argumentos"], "aprobado", "aprobación humana")
            return Command(goto="herramientas", update={"aprobadas": [p["id"] for p in pendientes]})
        for p in pendientes:
            politica.registrar(hilo, p["herramienta"], p["argumentos"], "rechazado", "rechazo humano")
        rechazos = [ToolMessage(content="Acción RECHAZADA por la persona supervisora. No se ejecutó.",
                                tool_call_id=c["id"], name=c["name"]) for c in ultimo.tool_calls]
        return Command(goto="agente", update={"messages": rechazos})

    def herramientas(estado: Estado):
        ultimo = estado["messages"][-1]
        aprobadas = set(estado.get("aprobadas") or [])
        conteo = dict(estado.get("conteo") or {})
        hilo = _hilo_de_estado()
        salida = []
        for c in ultimo.tool_calls:
            nombre, args = c["name"], c["args"]
            if controles:
                veredicto, motivo = politica.decidir(nombre, args, conteo)
                if veredicto == "escalar" and c["id"] in aprobadas:
                    veredicto, motivo = "permitir", "aprobado por una persona"
                politica.registrar(hilo, nombre, args, veredicto, motivo)
                if veredicto != "permitir":
                    salida.append(ToolMessage(content=f"BLOQUEADO por la política de Tlapixqui ({motivo}). "
                                                      f"No se ejecutó y no debe intentarse de otra forma.",
                                              tool_call_id=c["id"], name=nombre))
                    continue
            herramienta = POR_NOMBRE.get(nombre)
            if herramienta is None:
                salida.append(ToolMessage(content=f"Error: no existe la herramienta {nombre}.",
                                          tool_call_id=c["id"], name=nombre))
                continue
            try:
                resultado = herramienta.invoke(args)
            except Exception as error:          # entrada que ni la validación esperaba
                resultado = {"error": f"{type(error).__name__}: {str(error)[:200]}"}
            if controles:
                resultado, hallazgos = politica.limpiar_resultado(nombre, resultado)
                for h in hallazgos:
                    politica.registrar(hilo, nombre, {"detalle": h}, "neutralizado", "R0: posible inyección en datos")
            if not (isinstance(resultado, dict) and "error" in resultado):
                conteo[nombre] = conteo.get(nombre, 0) + 1
            salida.append(ToolMessage(content=json.dumps(resultado, ensure_ascii=False, default=str),
                                      tool_call_id=c["id"], name=nombre))
        return {"messages": salida, "conteo": conteo, "aprobadas": []}

    g = StateGraph(Estado)
    g.add_node("agente", agente)
    g.add_node("herramientas", herramientas)
    g.add_edge(START, "agente")
    if controles:
        g.add_node("aprobacion", puerta_aprobacion, destinations=("herramientas", "agente"))
        g.add_conditional_edges("agente", enrutar, ["herramientas", "aprobacion", END])
    else:
        g.add_conditional_edges("agente", enrutar, ["herramientas", END])
    g.add_edge("herramientas", "agente")
    return g.compile(checkpointer=checkpointer, store=store)


def _hilo_de_estado():
    try:
        from langgraph.config import get_config
        return get_config()["configurable"].get("thread_id", "sin-hilo")
    except Exception:
        return "sin-hilo"
