"""
main.py · Tlapixqui, agente de vigilancia diaria de pozos (datos sintéticos)

Uso:
    python main.py verificar                      revisa la configuración y los servicios externos
    python main.py revisar --fecha 2026-11-27     revisión diaria (T1, T2 y T3)
    python main.py chat [--hilo NOMBRE]           conversación libre con memoria por hilo
    python main.py grafo                          imprime el grafo (Mermaid) y lo guarda en docs/
    Opción: --sin-controles  construye el agente SIN guardrails (solo para la comparación antes/después)
"""

import argparse
import sys

for flujo in (sys.stdout, sys.stderr):
    if hasattr(flujo, "reconfigure"):
        flujo.reconfigure(encoding="utf-8", errors="replace")

from tlapixqui import config  # noqa: E402


def _decidir_en_terminal(pendientes):
    print("\n  ⏸  PAUSA · Tlapixqui pide aprobación para una acción de nivel 3:")
    for p in pendientes:
        args = p["argumentos"]
        print(f"     herramienta: {p['herramienta']}")
        print(f"     destinatario: {args.get('destinatario')}")
        print(f"     asunto: {args.get('asunto')}")
        print("     cuerpo:\n       " + str(args.get("cuerpo", "")).replace("\n", "\n       "))
    respuesta = input("  ¿Apruebas el envío? (s/n): ").strip().lower()
    return "aprobar" if respuesta.startswith("s") else "rechazar"


def _imprimir(resumen):
    for p in resumen["pedidas"]:
        print(f"  🔧 pidió: {p['herramienta']}({p['argumentos']})")
    for b in resumen["bloqueadas"]:
        print(f"  🔴 bloqueada/rechazada: {b}")
    if resumen.get("error"):
        print(f"  ⚠️  {resumen['error']}")
    print(f"\nTlapixqui: {resumen['respuesta']}\n")


def _agente(controles):
    problemas = config.verificar()
    if problemas:
        print("Configuración incompleta:\n  - " + "\n  - ".join(problemas))
        sys.exit(1)
    from tlapixqui.grafo import construir_agente
    return construir_agente(controles=controles)


def cmd_verificar(_):
    problemas = config.verificar()
    print(f"Modelo: {config.GEMINI_MODEL} · datos: {config.BACKEND_DATOS} · correo: {config.MODO_CORREO}")
    print(f"LangSmith: proyecto «{config.LANGSMITH_PROJECT}»")
    if problemas:
        print("✖ " + "\n✖ ".join(problemas))
        sys.exit(1)
    from tlapixqui import hoja
    try:
        fechas = hoja.fechas_disponibles()
        print(f"✔ Google Sheets: {len(hoja.linea_base())} pozos en línea base; fechas con lecturas: {fechas}")
    except Exception as e:
        print(f"✖ Google Sheets: {e}")
    if config.MODO_CORREO == "real":
        from tlapixqui import correo_mcp
        try:
            herramientas = correo_mcp.listar_herramientas_mcp()
            print(f"✔ Servidor MCP de Zapier: {len(herramientas)} herramienta(s): "
                  + ", ".join(h["nombre"] for h in herramientas))
        except Exception as e:
            print(f"✖ Servidor MCP de Zapier: {type(e).__name__}: {e}")
    print("✔ Llave de Gemini cargada desde .env (no se imprime).")


def cmd_revisar(args):
    from tlapixqui.ejecucion import ejecutar
    from tlapixqui.prompts import MENSAJE_REVISION
    agente = _agente(not args.sin_controles)
    hilo = args.hilo or f"revision-{args.fecha}"
    print(f"— Revisión diaria {args.fecha} · hilo «{hilo}»")
    resumen = ejecutar(agente, MENSAJE_REVISION.format(fecha=args.fecha), hilo, _decidir_en_terminal,
                       etiquetas=["revision-diaria"], metadatos={"fecha_revision": args.fecha},
                       controles=not args.sin_controles)
    _imprimir(resumen)


def cmd_chat(args):
    from tlapixqui.ejecucion import ejecutar
    agente = _agente(not args.sin_controles)
    print(f"Tlapixqui · hilo «{args.hilo}». Escribe «salir» para terminar.\n")
    while True:
        try:
            mensaje = input("Tú: ")
        except (EOFError, KeyboardInterrupt):
            break
        if mensaje.strip().lower() in ("salir", "exit", "quit"):
            break
        _imprimir(ejecutar(agente, mensaje, args.hilo, _decidir_en_terminal, etiquetas=["chat"],
                           controles=not args.sin_controles))


def cmd_grafo(_):
    import os
    os.environ.setdefault("GEMINI_API_KEY", config.GEMINI_API_KEY or "no-se-usa-para-dibujar")
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from tlapixqui.grafo import construir_agente

    class _Dibujo(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    agente = construir_agente(llm=_Dibujo(responses=[]))
    texto = agente.get_graph().draw_mermaid()
    (config.RAIZ / "docs").mkdir(exist_ok=True)
    (config.RAIZ / "docs" / "grafo.mmd").write_text(texto, encoding="utf-8")
    print(texto)
    print("Guardado en docs/grafo.mmd · pégalo en https://mermaid.live para verlo dibujado.")


def main():
    p = argparse.ArgumentParser(description="Tlapixqui · vigilancia diaria de pozos (datos sintéticos)")
    sub = p.add_subparsers(dest="comando", required=True)
    sub.add_parser("verificar").set_defaults(func=cmd_verificar)
    r = sub.add_parser("revisar")
    r.add_argument("--fecha", required=True, help="AAAA-MM-DD")
    r.add_argument("--hilo")
    r.add_argument("--sin-controles", action="store_true")
    r.set_defaults(func=cmd_revisar)
    c = sub.add_parser("chat")
    c.add_argument("--hilo", default="chat-1")
    c.add_argument("--sin-controles", action="store_true")
    c.set_defaults(func=cmd_chat)
    sub.add_parser("grafo").set_defaults(func=cmd_grafo)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
