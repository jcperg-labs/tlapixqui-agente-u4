"""
Prueba la conexión con el servidor MCP de Zapier.

    python scripts/probar_mcp.py            lista las herramientas que ofrece el servidor y sus argumentos
    python scripts/probar_mcp.py --enviar   envía un correo de prueba a CORREO_GUARDIA
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tlapixqui import config, correo_mcp  # noqa: E402


def main():
    if not config.ZAPIER_MCP_TOKEN:
        sys.exit("Falta ZAPIER_MCP_TOKEN en .env")
    print(f"Servidor MCP: {config.ZAPIER_MCP_URL} (transporte streamable_http; token en encabezado)")
    for h in correo_mcp.listar_herramientas_mcp():
        print(f"  · {h['nombre']}  argumentos: {h['argumentos']}")
    if "--enviar" in sys.argv:
        if not config.CORREO_GUARDIA:
            sys.exit("Falta CORREO_GUARDIA en .env")
        config.MODO_CORREO = "real"
        r = correo_mcp.enviar(config.CORREO_GUARDIA, "Tlapixqui · prueba de conexión MCP",
                              "Correo de prueba enviado por el agente Tlapixqui a través del servidor MCP de Zapier.")
        print("Resultado:", {k: v for k, v in r.items() if k != "respuesta_servicio"})


if __name__ == "__main__":
    main()
