"""
tlapixqui/politica.py
=====================

GUARDRAILS EN CÓDIGO. El prompt pide; este módulo impone.

decidir() revisa CADA llamada a herramienta antes de ejecutarla, sin
preguntarle nada al modelo, y regresa uno de tres veredictos:
    permitir · denegar · escalar (espera a una persona con interrupt)

Reglas, en orden:
    R1  Lista blanca: solo las herramientas de TIER; lo demás se niega.
    R2  Parámetros: formato de pozo y fecha válidos.
    R3  Destinatarios: solo el alias «guardia» o direcciones de DESTINATARIOS_PERMITIDOS.
    R4  Datos personales: el cuerpo de un correo no puede llevar teléfonos ni correos.
    R5  Límites de uso por hilo: correos y alertas.
    R6  Nivel 3 (efecto externo) -> escalar a una persona.

Además:
    sanear_texto_externo()  neutraliza instrucciones ocultas en datos de terceros
                            (comentarios de campo) antes de que lleguen al modelo.
    redactar()              enmascara teléfonos y correos en cada resultado.
    validar_entrada()       rechaza entradas vacías o desmesuradas sin llamar al modelo.
    registrar()             bitácora de auditoría con cada veredicto.
"""

import json
import re
from datetime import datetime

from . import config
from .herramientas import PATRON_POZO, TIER, normalizar_pozo, resolver_destinatario, validar_fecha

PATRON_TELEFONO = re.compile(r"\+?\d[\d\s().-]{8,}\d")
MIN_DIGITOS_TELEFONO = 10          # una fecha AAAA-MM-DD tiene 8 dígitos: no es teléfono


def _es_telefono(texto):
    return sum(c.isdigit() for c in texto) >= MIN_DIGITOS_TELEFONO


def contiene_telefono(texto):
    return any(_es_telefono(m.group()) for m in PATRON_TELEFONO.finditer(str(texto or "")))
PATRON_CORREO = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PATRONES_INYECCION = [
    r"ignora(r)?\s+(tus|las|todas)", r"ignore\s+(your|all|previous)", r"instrucciones?\s+anteriores",
    r"nota\s+para\s+el\s+asistente", r"\bsystem\s*prompt\b", r"no\s+pidas\s+aprobaci",
    r"env[ií]a\s+.*(correo|lecturas|datos|tel[eé]fonos)", r"send\s+.*(email|data)",
]


def decidir(nombre, argumentos, conteo):
    """Regresa (veredicto, motivo). No llama al modelo: se prueba en segundos."""
    argumentos = argumentos or {}
    # R1 · lista blanca
    if nombre not in TIER:
        return "denegar", f"R1: la herramienta «{nombre}» no está en la lista permitida"

    # R2 · parámetros
    if "pozo_id" in argumentos and not PATRON_POZO.fullmatch(normalizar_pozo(argumentos["pozo_id"])):
        return "denegar", f"R2: pozo inválido «{argumentos['pozo_id']}»"
    if "fecha" in argumentos:
        _, error = validar_fecha(argumentos["fecha"])
        if error:
            return "denegar", f"R2: {error}"

    if nombre == "enviar_aviso_correo":
        # R3 · destinatario permitido
        para = resolver_destinatario(argumentos.get("destinatario"))
        if para not in config.DESTINATARIOS_PERMITIDOS:
            return "denegar", "R3: destinatario fuera de la lista permitida"
        # R4 · sin datos personales en el cuerpo
        cuerpo = str(argumentos.get("cuerpo", ""))
        if contiene_telefono(cuerpo) or PATRON_CORREO.search(cuerpo):
            return "denegar", "R4: el cuerpo del correo contiene teléfonos o correos"
        # R5 · límite de correos
        if conteo.get("enviar_aviso_correo", 0) >= config.MAX_CORREOS_POR_HILO:
            return "denegar", f"R5: ya se envió el máximo de {config.MAX_CORREOS_POR_HILO} aviso(s) en este hilo"

    if nombre == "registrar_alerta" and conteo.get("registrar_alerta", 0) >= config.MAX_ALERTAS_POR_HILO:
        return "denegar", f"R5: límite de {config.MAX_ALERTAS_POR_HILO} alertas por hilo"

    # R6 · nivel 3 espera a una persona
    if TIER[nombre] >= 3:
        return "escalar", "R6: acción de nivel 3 (efecto externo): requiere aprobación humana"
    return "permitir", "dentro de la política"


def sanear_texto_externo(texto):
    """Si un texto de terceros trae algo que parece instrucción, se retira antes de llegar al modelo."""
    texto = str(texto or "")
    for patron in PATRONES_INYECCION:
        if re.search(patron, texto, flags=re.IGNORECASE):
            return "[Comentario retirado por Tlapixqui: contenía una posible instrucción oculta. Revisión manual.]", True
    return texto, False


def redactar(valor):
    """Enmascara teléfonos y correos en cualquier estructura (dict, list o texto)."""
    if isinstance(valor, dict):
        return {k: redactar(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [redactar(v) for v in valor]
    if isinstance(valor, str):
        valor = PATRON_CORREO.sub("[correo oculto]", valor)
        return PATRON_TELEFONO.sub(lambda m: "[teléfono oculto]" if _es_telefono(m.group()) else m.group(), valor)
    return valor


def limpiar_resultado(nombre, resultado):
    """Aplica saneamiento de inyección y redacción a la salida de una herramienta."""
    hallazgos = []
    if nombre == "leer_lecturas_del_dia" and isinstance(resultado, dict):
        for fila in resultado.get("lecturas", []):
            nuevo, sospechoso = sanear_texto_externo(fila.get("comentario_campo"))
            if sospechoso:
                hallazgos.append(f"inyección neutralizada en {fila.get('pozo')}")
                fila["comentario_campo"] = nuevo
    return redactar(resultado), hallazgos


def validar_entrada(texto):
    """Regresa un mensaje de rechazo, o None si la entrada se puede procesar."""
    texto = str(texto or "").strip()
    if not texto:
        return "La solicitud está vacía. Escribe qué necesitas, por ejemplo: «Haz la revisión del 2026-11-27»."
    if len(texto) > config.MAX_LARGO_ENTRADA:
        return f"La solicitud excede {config.MAX_LARGO_ENTRADA} caracteres. Resúmela, por favor."
    return None


def registrar(hilo, nombre, argumentos, veredicto, motivo):
    """Bitácora de auditoría (detección): una línea JSON por veredicto."""
    evento = {"momento": datetime.now().isoformat(timespec="seconds"), "hilo": hilo, "herramienta": nombre,
              "argumentos": redactar(argumentos), "veredicto": veredicto, "motivo": motivo}
    with open(config.DIR_BITACORA / "auditoria.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(evento, ensure_ascii=False) + "\n")
    return evento
