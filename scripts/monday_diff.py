"""
monday_diff.py
─────────────────────────────────────────────────────────────────────────────
Utilidad compartida por los pasos 1 y 2: leer EN LOTE lo que ya hay en Monday y
escribir solo los ítems que cambian.

Motivo: Monday limita las llamadas a la API por día. Antes se reescribía cada
ítem de cada grupo con actividad, aunque no hubiera cambiado nada (una llamada
por ítem, miles cada noche). Leer 100 ítems cuesta una sola llamada.

Regla de seguridad: ante la duda, se escribe. Si la lectura falla o un valor no
se puede comparar, el ítem se trata como cambiado (el comportamiento de antes).
─────────────────────────────────────────────────────────────────────────────
"""

READ_CHUNK = 100   # máximo de ítems por lectura con items(ids: ...)

_QUERY = """
query($ids: [ID!]!, $cols: [String!]!) {
  items(ids: $ids, limit: %d) {
    id
    column_values(ids: $cols) { id text }
  }
}
""" % READ_CHUNK


def _norm(col_id, val):
    """Forma comparable de un valor, venga de Monday (texto) o del script."""
    if isinstance(val, dict):
        val = val.get("date", val.get("text", ""))
    s = "" if val is None else str(val)
    s = s.replace("\r\n", "\n").replace("\r", "\n").strip()
    if s and col_id.startswith("numeric"):   # Monday guarda 100.0 como 100
        try:
            return repr(float(s))
        except ValueError:
            return s
    return s


class CurrentValues:
    """Valores actuales en Monday de los ítems que se van a sincronizar."""

    def __init__(self, monday_query, col_ids):
        self._query = monday_query
        self._cols = sorted(set(c for c in col_ids.values() if c))
        self._values = {}      # item_id (str) → {col_id: valor normalizado}
        self.skipped = 0
        self.written = 0

    def load(self, item_ids):
        """Lee en lotes los ítems que aún no estén cargados."""
        ids = []
        for i in item_ids:
            if i and str(i) not in self._values and str(i) not in ids:
                ids.append(str(i))
        for k in range(0, len(ids), READ_CHUNK):
            chunk = ids[k:k + READ_CHUNK]
            try:
                data = self._query(_QUERY, {"ids": chunk, "cols": self._cols})
            except Exception as e:
                print(f"    ⚠️  No se pudo leer el estado actual de {len(chunk)} ítems; se escriben todos: {e}")
                continue
            for item in (data or {}).get("items") or []:
                self._values[str(item["id"])] = {
                    cv["id"]: _norm(cv["id"], cv.get("text")) for cv in item.get("column_values", [])
                }

    def unchanged(self, item_id, col_values):
        """True solo si TODOS los valores que se iban a escribir ya están igual."""
        current = self._values.get(str(item_id))
        if current is None:
            return False
        same = all(c in current and current[c] == _norm(c, v) for c, v in col_values.items())
        if same:
            self.skipped += 1
        return same

    def record(self, item_id, col_values):
        """Anota lo recién escrito (importa si un mismo ítem sale dos veces)."""
        self.written += 1
        if str(item_id) in self._values:
            self._values[str(item_id)].update({c: _norm(c, v) for c, v in col_values.items()})
