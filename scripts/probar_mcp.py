"""
Prueba la conexión con el servidor MCP de Zapier.

    python scripts/probar_mcp.py            lista las herramientas del servidor y los parámetros de Gmail · Send Email
    python scripts/probar_mcp.py --enviar   además envía un correo de prueba a CORREO_GUARDIA
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tlapixqui import config, correo_mcp  # noqa: E402


def main():
    if not config.ZAPIER_MCP_TOKEN:
        sys.exit("Falta ZAPIER_MCP_TOKEN en .env")
    print(f"Servidor MCP: {config.ZAPIER_MCP_URL} (transporte streamable_http; token en encabezado)")
    herramientas = correo_mcp.listar_herramientas_mcp()
    print(f"El servidor ofrece {len(herramientas)} herramientas. Tlapixqui solo usa 2, siempre con la misma acción:")
    print("  · inspect_zapier_actions       (leer el esquema de la acción)")
    print("  · execute_zapier_write_action  (ejecutar la acción)")
    print(f"Acción permitida: {correo_mcp.GMAIL_TOOL_NAME} (app {correo_mcp.GMAIL_API}, acción «{correo_mcp.GMAIL_ACCION}»)")
    print(f"Parámetros que publica Zapier para esa acción: {correo_mcp.esquema_accion_gmail() or '(no se pudieron leer; se usan to/subject/body)'}")
    if "--enviar" in sys.argv:
        if not config.CORREO_GUARDIA:
            sys.exit("Falta CORREO_GUARDIA en .env")
        config.MODO_CORREO = "real"
        r = correo_mcp.enviar(config.CORREO_GUARDIA, "Tlapixqui · prueba de conexión MCP",
                              "Correo de prueba enviado por el agente Tlapixqui a través del servidor MCP de Zapier.")
        print("Resultado:", {k: v for k, v in r.items() if k != "respuesta_servicio"})
        print("Revisa la bandeja de entrada del correo de guardia.")


if __name__ == "__main__":
    main()
