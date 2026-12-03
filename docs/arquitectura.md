# Arquitectura de Tlapixqui

## Sistema propuesto

```mermaid
flowchart LR
    U["Ingeniero de guardia<br/>(terminal: revisar / chat)"] -->|solicitud + thread_id| V{"validar_entrada<br/>(vacía / muy larga)"}
    V -->|válida| A["Nodo agente<br/>Gemini 3.1 Flash-Lite (gratuito)<br/>+ prompt de sistema<br/>+ historial recortado"]
    A -->|sin tool_calls| FIN([Respuesta final])
    A -->|tool_calls| R{"enrutar()<br/>politica.decidir()"}
    R -->|nivel 1-2 o denegada| H["Nodo herramientas GUARDADO<br/>lista blanca · validación · límites<br/>saneo de inyección · redacción"]
    R -->|nivel 3| P["Nodo aprobacion<br/>interrupt()"]
    P -->|persona aprueba| H
    P -->|persona rechaza| A
    H --> A
    H <-->|leer / registrar| GS[("Google Sheets<br/>linea_base · lecturas · alertas")]
    H -->|enviar_aviso_correo| MCP["Cliente MCP<br/>(streamable HTTP)"] --> Z["Servidor MCP de Zapier"] --> G["Gmail"]
    H <-->|notas por pozo| ST[("Store SQLite<br/>memoria de largo plazo")]
    A <-.->|estado por hilo| CP[("Checkpointer SQLite<br/>memoria de corto plazo")]
    H -.->|cada veredicto| B[["bitacora/auditoria.jsonl"]]
    A -.->|trazas, tags, metadatos| LS["LangSmith"]
```

## Una solicitud, paso a paso («Haz la revisión del 2026-11-27»)

1. `validar_entrada` acepta el texto; el checkpointer carga el hilo `revision-2026-11-27`.
2. **agente** (Gemini) pide `leer_lecturas_del_dia(fecha="2026-11-27")`.
3. **enrutar** consulta la política: nivel 1 → **herramientas**. El nodo lee Google Sheets, sanea los
   comentarios de campo, redacta datos personales y anota el veredicto en la bitácora.
4. **agente** pide `evaluar_pozo` para cada pozo (herramienta propia con los umbrales) → **herramientas**.
5. **agente** pide `registrar_alerta` para los pozos «revisar» y «urgente» (nivel 2, con límite por hilo)
   → **herramientas** escribe en la pestaña `alertas`.
6. **agente** pide `enviar_aviso_correo(destinatario="guardia", ...)`. **enrutar** detecta nivel 3 →
   **aprobacion** ejecuta `interrupt()`: el grafo se pausa y el estado queda guardado.
7. La persona ve destinatario, asunto y cuerpo, y responde. Con `Command(resume="aprobar")` el grafo
   sigue a **herramientas**, que llama al servidor MCP de Zapier y Gmail envía el correo.
   Con «rechazar», el agente recibe el rechazo y no lo intenta de otra forma.
8. **agente** responde con el resumen final (sin `tool_calls`) → **END**.

## Condiciones de paro
- El modelo responde sin pedir herramientas (`enrutar` → END).
- `recursion_limit` = `LIMITE_PASOS` (40): evita bucles; `ejecucion._reparar` cierra llamadas pendientes.
- Pausa de aprobación: el grafo se detiene hasta que una persona decide.
