#!/usr/bin/env python3
"""
Limpia ítems duplicados del board de gestión de comentarios (tracking board).

Para cada combinación (curso, grupo, módulo, alumno) que aparezca más de una vez:
  - Conserva el ítem con el estado más avanzado (o el más completo si empatan)
  - Borra los demás
  - Actualiza el hash_id del superviviente al identity_hash estándar

Uso:
  python3 fix_tracking_duplicates.py          # dry-run (solo muestra)
  python3 fix_tracking_duplicates.py --delete # borrado real
"""

import os, sys, json, requests, time, hashlib

MONDAY_API    = "https://api.monday.com/v2"
from secrets_env import require

MONDAY_TOKEN  = require("MONDAY_TOKEN")
TRACKING_BOARD = "5094293806"

TCOL = {
    "curso":           "text_mm27jjry",
    "grupo":           "text_mm27k5q4",
    "modulo":          "text_mm27xwta",
    "alumno":          "text_mm27zzhx",
    "comentario":      "long_text_mm27g5mj",
    "estado":          "color_mm2739ch",
    "sentimiento":     "color_mm278p6e",
    "requiere_accion": "boolean_mm27brc9",
    "fecha_deteccion": "date_mm27y3f8",
    "hash_id":         "text_mm27be5f",
    "accion":          "text_mm2797ee",
    "responsable":     "text_mm27hvwa",
}

# Orden de preferencia de estados (más alto = mejor, se conserva)
ESTADO_PRIORITY = {
    "Problema solucionado": 6,
    "Comunicación final":   5,
    "Comunicación inicial": 4,
    "En proceso":           3,
    "Leído":                2,
    "Nuevo":                1,
    "":                     0,
}


def headers():
    return {"Authorization": MONDAY_TOKEN, "API-Version": "2024-01", "Content-Type": "application/json"}


def gql(query, variables=None, retries=20):
    payload = {"query": query}
    if variables:
        payload["variables"] = variables
    for attempt in range(1, retries + 1):
        try:
            r = requests.post(MONDAY_API, headers=headers(), json=payload, timeout=60)
            if r.status_code in (429, 500, 502, 503, 504):
                if attempt == retries:
                    r.raise_for_status()
                wait = min(attempt * 10, 60)
                print(f"  ⚠ HTTP {r.status_code} (intento {attempt}/{retries}), reintentando en {wait}s...")
                time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            if "errors" in data:
                raise ValueError(f"Monday API error: {data['errors']}")
            return data.get("data", {})
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            if attempt == retries:
                raise
            wait = min(attempt * 30, 120)
            print(f"  ⚠ Timeout/conexión (intento {attempt}/{retries}), reintentando en {wait}s...")
            time.sleep(wait)


def identity_hash(curso, grupo, modulo, alumno):
    raw = f"{curso}||{grupo}||{modulo}||{alumno}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def load_all_items(board_id):
    items = []
    cursor = None
    page = 0
    q = """
    query($board_id: ID!, $cursor: String, $limit: Int!) {
      boards(ids: [$board_id]) {
        items_page(limit: $limit, cursor: $cursor) {
          cursor
          items {
            id name
            column_values { id text value }
          }
        }
      }
    }
    """
    while True:
        page += 1
        data = gql(q, {"board_id": str(board_id), "limit": 500, "cursor": cursor})
        page_data = data["boards"][0]["items_page"]
        batch = page_data["items"]
        items.extend(batch)
        print(f"  Página {page}: {len(batch)} ítems (total: {len(items)})")
        cursor = page_data.get("cursor")
        if not cursor or len(batch) < 500:
            break
        time.sleep(0.2)
    return items


def cv_map(item):
    return {cv["id"]: cv for cv in item.get("column_values", [])}


def txt(cvm, col_id):
    cv = cvm.get(col_id, {})
    return (cv.get("text") or "").strip()


def estado_priority(estado_text):
    return ESTADO_PRIORITY.get(estado_text, 0)


def score_item(item, cvm):
    """Puntuación para decidir qué ítem conservar. Mayor = mejor."""
    estado = txt(cvm, TCOL["estado"])
    prio = estado_priority(estado)
    # Bonus por tener responsable o accion rellenos
    has_responsable = 1 if txt(cvm, TCOL.get("responsable", "")) else 0
    has_accion      = 1 if txt(cvm, TCOL["accion"]) else 0
    return prio * 10 + has_responsable * 2 + has_accion


def delete_item(item_id, dry_run=True):
    if dry_run:
        return
    q = """mutation($id: ID!) { delete_item(item_id: $id) { id } }"""
    gql(q, {"id": str(item_id)})
    time.sleep(0.15)


def update_hash(item_id, new_hash, dry_run=True):
    if dry_run:
        return
    q = """
    mutation($b: ID!, $i: ID!, $v: JSON!) {
      change_multiple_column_values(board_id: $b, item_id: $i, column_values: $v) { id }
    }
    """
    gql(q, {"b": TRACKING_BOARD, "i": str(item_id),
            "v": json.dumps({TCOL["hash_id"]: new_hash})})
    time.sleep(0.15)


def main():
    dry_run = "--delete" not in sys.argv

    print(f"\n{'[DRY-RUN] ' if dry_run else ''}Limpieza de duplicados — Tracking board {TRACKING_BOARD}")
    if dry_run:
        print("  (pasa --delete para ejecutar de verdad)\n")

    print("[1] Cargando ítems del tracking board...")
    items = load_all_items(TRACKING_BOARD)
    print(f"  ✓ {len(items)} ítems cargados\n")

    # Agrupar por identity_hash (curso+grupo+modulo+alumno)
    groups = {}   # identity_hash → list of (item, cvm, score)
    no_key = []   # ítems sin curso+alumno (no podemos clasificar)

    for item in items:
        cvm    = cv_map(item)
        curso  = txt(cvm, TCOL["curso"])
        grupo  = txt(cvm, TCOL["grupo"])
        modulo = txt(cvm, TCOL["modulo"])
        alumno = txt(cvm, TCOL["alumno"])
        if not curso or not alumno:
            no_key.append(item)
            continue
        ih = identity_hash(curso, grupo, modulo, alumno)
        score = score_item(item, cvm)
        groups.setdefault(ih, []).append((item, cvm, score))

    duplicates = {k: v for k, v in groups.items() if len(v) > 1}
    unique     = {k: v for k, v in groups.items() if len(v) == 1}

    print(f"[2] Análisis:")
    print(f"  - {len(unique):5d}  combinaciones únicas (sin duplicados)")
    print(f"  - {len(duplicates):5d}  combinaciones con duplicados")
    total_extra = sum(len(v) - 1 for v in duplicates.values())
    print(f"  - {total_extra:5d}  ítems a borrar (los extras)")
    print(f"  - {len(no_key):5d}  ítems sin clave (no se tocan)\n")

    if not duplicates:
        print("  ✓ No hay duplicados. Nada que hacer.")
        return

    # Mostrar distribución de duplicados
    from collections import Counter
    dist = Counter(len(v) for v in duplicates.values())
    print(f"[3] Distribución:")
    for n, count in sorted(dist.items()):
        print(f"  - {count} grupos con {n} copias")
    print()

    # Procesar cada grupo con duplicados
    to_delete = []
    to_update_hash = []  # (item_id, new_hash) — actualizar hash del superviviente

    for ih, candidates in duplicates.items():
        # Ordenar: mayor score primero; en empate, mayor item_id (más reciente) primero
        candidates.sort(key=lambda x: (x[2], int(x[0]["id"])), reverse=True)
        winner = candidates[0]
        losers = candidates[1:]

        winner_item, winner_cvm, _ = winner
        stored_hash = txt(winner_cvm, TCOL["hash_id"])

        if stored_hash != ih:
            to_update_hash.append((winner_item["id"], ih, winner_item["name"]))

        for (loser_item, loser_cvm, _) in losers:
            estado = txt(loser_cvm, TCOL["estado"])
            to_delete.append((loser_item["id"], loser_item["name"][:60], estado))

    print(f"[4] {'[DRY-RUN] Mostraría' if dry_run else 'Ejecutando'}: {len(to_delete)} borrados + {len(to_update_hash)} actualizaciones de hash\n")

    if dry_run and len(to_delete) <= 20:
        print("  Primeros duplicados a borrar:")
        for iid, name, estado in to_delete[:20]:
            print(f"    [{estado or 'sin estado'}] {name}")
        print()

    print(f"[5] {'[DRY-RUN] Borrando' if dry_run else 'Borrando'} {len(to_delete)} ítems duplicados...")
    for i, (iid, name, estado) in enumerate(to_delete, 1):
        if not dry_run:
            delete_item(iid, dry_run=False)
        if i % 50 == 0:
            print(f"  ... {i}/{len(to_delete)}")

    print(f"\n[6] {'[DRY-RUN] Actualizando' if dry_run else 'Actualizando'} {len(to_update_hash)} hashes...")
    for iid, new_hash, name in to_update_hash:
        if not dry_run:
            update_hash(iid, new_hash, dry_run=False)

    print(f"\n{'[DRY-RUN] ' if dry_run else ''}✓ Completado")
    print(f"  Borrados: {0 if dry_run else len(to_delete)} | Hash actualizados: {0 if dry_run else len(to_update_hash)}")
    if dry_run:
        print("  Ejecuta con --delete para hacerlo de verdad.")


if __name__ == "__main__":
    main()
