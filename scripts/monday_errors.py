"""
monday_errors.py
─────────────────────────────────────────────────────────────────────────────
Utilidad compartida: detectar errores de ESTRUCTURA de Monday (una columna que
ya no existe, un id de columna inválido, etc.) y cortar el paso al instante con
un mensaje claro y código de salida 2, en vez de reintentar miles de veces.

Motivo: si un id de columna cambia o se borra en Monday, la API devuelve el
mismo error en cada ítem. Sin este corte, un paso puede tirarse horas fallando
ítem a ítem hasta agotar el timeout. Con esto, el paso se para enseguida, deja
un mensaje accionable en el log y los demás pasos pueden seguir.
─────────────────────────────────────────────────────────────────────────────
"""

import sys

# Señales inequívocas de "la estructura no cuadra" (no errores transitorios).
_STRUCTURAL_TOKENS = (
    "invalidcolumnid",
    "columnvalueexception",
    "invalid column",
    "column not found",
    "columnnotfound",
    "does not exist",
    "invalid_column_value",
)


def is_structural(errors) -> bool:
    """True si los errores de GraphQL son de estructura (columna inexistente...)."""
    try:
        blob = str(errors).lower()
    except Exception:
        return False
    return any(tok in blob for tok in _STRUCTURAL_TOKENS)


def abort_if_structural(errors, context: str = "") -> None:
    """Si el error es de estructura, imprime un aviso claro y corta con exit(2).
    Si no lo es (p.ej. límite de complejidad, error transitorio), no hace nada
    y deja que el llamante siga con su lógica normal de reintento."""
    if not is_structural(errors):
        return
    ctx = f" · {context}" if context else ""
    sys.stderr.write(
        "\n" + "=" * 72 +
        f"\n❌ ERROR DE ESTRUCTURA EN MONDAY{ctx}\n"
        "   Una columna o estructura ya no existe o cambió de id.\n"
        f"   Detalle: {errors}\n"
        "   Se corta este paso para no reintentar en bucle. Revisa los ids de\n"
        "   columna en la config / en el script antes de volver a lanzarlo.\n"
        + "=" * 72 + "\n"
    )
    sys.stdout.flush()
    sys.stderr.flush()
    sys.exit(2)
