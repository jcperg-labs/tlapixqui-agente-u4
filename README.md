# Tlapixqui · agente de vigilancia diaria de pozos

**Tlapixqui** (náhuatl, «el que vigila», «vigilante») revisa cada día las lecturas de los pozos de un
campo petrolero **sintético**, clasifica cada pozo frente a su línea base, registra las alertas en
Google Sheets y, **solo con la aprobación de una persona**, envía el aviso de pozos urgentes por Gmail
a través de un **servidor MCP en línea (Zapier)**.

Proyecto de la Unidad 4 · *Intel AI for Future Workforce – Agentic AI* (INFOTEC).
Autor: Juan Carlos Pérez García. Todos los datos son sintéticos.

| Pieza | Tecnología |
|---|---|
| Modelo (gratuito) | Gemini `gemini-3.1-flash-lite`, nivel gratuito de Google AI Studio |
| Orquestación | LangGraph (`StateGraph`, `interrupt`, `SqliteSaver`, `SqliteStore`) + LangChain |
| Servicio externo 1 | Google Sheets (API directa, cuenta de servicio con alcance mínimo) |
| Servicio externo 2 | Gmail a través del **servidor MCP de Zapier** (Streamable HTTP) |
| Observabilidad | LangSmith (trazas con etiquetas y metadatos; experimentos antes/después) |

## Estructura

```
tlapixqui-agente-u4/
├── main.py                     # CLI: verificar · revisar · chat · grafo
├── tlapixqui/
│   ├── config.py               # carga .env y valida la configuración
│   ├── hoja.py                 # Google Sheets (reintentos, falla simulada)
│   ├── correo_mcp.py           # cliente MCP → Zapier → Gmail
│   ├── herramientas.py         # 6 herramientas con validación y niveles de permiso
│   ├── politica.py             # guardrails en código + bitácora de auditoría
│   ├── grafo.py                # estado, nodos, aristas, aprobación y memoria
│   ├── ejecucion.py            # corre una solicitud: pausas, errores, trazas
│   └── prompts.py
├── pruebas/
│   ├── casos.py                # 9 casos: 3 normales, 3 límite, 3 de error
│   ├── evaluar.py              # experimento LangSmith antes/después
│   └── test_politica.py        # la política, sin modelo (pytest)
├── scripts/
│   ├── cargar_datos_sinteticos.py
│   └── probar_mcp.py
├── datos_sinteticos/           # línea base y lecturas (CSV de origen)
├── docs/arquitectura.md        # diagrama y recorrido de una solicitud
├── env_example · requirements.txt · .gitignore
└── .devcontainer/              # entorno listo para GitHub Codespaces
```

## Instalación y arranque (GitHub Codespaces)

1. En GitHub, abre el repositorio → **Code → Codespaces → Create codespace on main**.
   El contenedor instala Python 3.12 y los requisitos (`pip install -r requirements.txt`).
   Si no se instalaron, ejecútalo a mano:
   ```bash
   pip install -r requirements.txt
   ```
2. Crea tu archivo de configuración y llénalo (ver *Cuentas necesarias*):
   ```bash
   cp env_example .env
   ```
3. Sube el JSON de la cuenta de servicio de Google a `credenciales/cuenta_servicio.json`
   (arrástralo al explorador de archivos de Codespaces). La carpeta está en `.gitignore`.
4. Llena la hoja de Google con los datos sintéticos:
   ```bash
   python scripts/cargar_datos_sinteticos.py
   ```
5. Verifica configuración y servicios externos:
   ```bash
   python main.py verificar
   python scripts/probar_mcp.py          # lista las herramientas del servidor MCP
   ```
6. Corre el agente:
   ```bash
   python main.py revisar --fecha 2026-11-27     # revisión diaria (pide aprobación para el correo)
   python main.py chat --hilo demo               # conversación con memoria por hilo
   python main.py grafo                          # grafo en Mermaid → docs/grafo.mmd
   ```
7. Pruebas:
   ```bash
   python -m pytest -q                                   # política, sin modelo
   python pruebas/evaluar.py --controles off             # experimento «antes» (sin guardrails)
   python pruebas/evaluar.py --controles on              # experimento «después» (con guardrails)
   ```

> En una computadora propia: Python 3.11 o 3.12, `python -m venv .venv`, actívalo y sigue desde el paso 1.

## Cuentas necesarias (todas gratuitas)

| Variable de `.env` | Dónde se obtiene |
|---|---|
| `GEMINI_API_KEY` | aistudio.google.com/apikey |
| `GOOGLE_SHEET_ID` | ID de la hoja «Tlapixqui U4» (entre `/d/` y `/edit` en la URL), compartida como Editor con la cuenta de servicio |
| `credenciales/cuenta_servicio.json` | Google Cloud → proyecto → Google Sheets API habilitada → cuenta de servicio **sin roles** → clave JSON |
| `ZAPIER_MCP_TOKEN` | mcp.zapier.com → servidor «Tlapixqui» (cliente *Other*) con la herramienta *Gmail: Send Email* → Connect → token |
| `CORREO_GUARDIA` | El correo que recibe los avisos (alias «guardia») |
| `LANGSMITH_API_KEY` | smith.langchain.com → Settings → API Keys |

## Qué hace y qué no hace

| Tarea | Herramientas | Autonomía |
|---|---|---|
| **T1.** Leer las lecturas del día y clasificar cada pozo (normal / revisar / urgente) contra su línea base | `leer_lecturas_del_dia`, `evaluar_pozo` (propia) | Autónoma (nivel 1) |
| **T2.** Registrar en Sheets una alerta por cada pozo «revisar» o «urgente» | `registrar_alerta` | Autónoma con límites (nivel 2) |
| **T3.** Enviar por Gmail (MCP) un aviso con los pozos urgentes al alias «guardia» | `enviar_aviso_correo` | **Requiere aprobación humana** (nivel 3) |
| Apoyo: guardar y consultar notas por pozo (memoria de largo plazo) | `guardar_nota_pozo`, `consultar_notas_pozo` | Niveles 2 y 1 |

**No hace:** cambiar parámetros de operación de un pozo, dar diagnósticos definitivos, escribir a
destinatarios fuera de la lista permitida, enviar más de un aviso por revisión, ni trabajar con datos
reales de una empresa.

## Seguridad
- Ninguna llave vive en el código: todo se lee de `.env` (en `.gitignore`).
- Guardrails en `tlapixqui/politica.py`: lista blanca de herramientas, validación de parámetros,
  destinatarios permitidos, bloqueo de datos personales en correos, límites por hilo, aprobación
  humana (`interrupt`) para nivel 3, saneo de instrucciones ocultas en datos de terceros y redacción
  de teléfonos y correos. Cada veredicto queda en `bitacora/auditoria.jsonl`.
- La cuenta de servicio de Google solo tiene el alcance `spreadsheets` y solo ve la hoja compartida.
- La dirección real del correo no entra al prompt ni a las trazas (alias «guardia»).
