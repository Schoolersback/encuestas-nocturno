#!/usr/bin/env python3
"""
Elimina ítems duplicados en Monday causados por el renombrado de PALH/PAL.

Situación: el curso "Programa Avanzado de Liderazgo Hotelero" fue renombrado a
  - "Programa Avanzado de Liderazgo Hotelero (40 horas)"  (grupos PALH...)
  - "Programa Avanzado de Liderazgo Hotelero (66 horas)"  (grupos PAL ...)
El sync creó ítems nuevos con el nombre actualizado; los antiguos siguen existiendo.

Este script:
  1. Carga TODOS los ítems del board (con paginación)
  2. Para cada ítem con el nombre antiguo, calcula el nombre nuevo
  3. Solo borra el antiguo si el nuevo existe (para no perder datos)
  4. Con --dry-run muestra qué borraría sin hacerlo

Uso:
  python3 fix_pal_duplicates.py          # dry-run (solo muestra)
  python3 fix_pal_duplicates.py --delete # borrado real
"""

import os, sys, json, requests, time

MONDAY_API   = "https://api.monday.com/v2"
from secrets_env import require

MONDAY_TOKEN = require("MONDAY_TOKEN")
BOARD_ID     = 5094417029

OLD_PREFIX = "Programa Avanzado de Liderazgo Hotelero — "
NEW_40H    = "Programa Avanzado de Liderazgo Hotelero (40 horas)"
NEW_66H    = "Programa Avanzado de Liderazgo Hotelero (66 horas)"


def headers():
    return {"Authorization": MONDAY_TOKEN, "API-Version": "2024-01", "Content-Type": "application/json"}


def gql(query, variables=None):
    payload = {"query": query}
    if variables:
        payload["variables"] = variables
    r = requests.post(MONDAY_API, headers=headers(), json=payload, timeout=30)
    r.raise_for_status()
    data = r.json()
    if "errors" in data:
        raise ValueError(f"Monday API error: {data['errors']}")
    return data.get("data", {})


def load_all_items(board_id):
    """Carga todos los ítems del board con paginación. Devuelve {item_name: item_id}."""
    items_map = {}   # name → id
    ids_map   = {}   # id → {name, group_id}
    cursor    = None
    page      = 0
    q = """
    query($board_id: ID!, $cursor: String, $limit: Int!) {
      boards(ids: [$board_id]) {
        items_page(limit: $limit, cursor: $cursor) {
          cursor
          items { id name group { id } }
        }
      }
    }
    """
    while True:
        page += 1
        vars_ = {"board_id": str(board_id), "limit": 500, "cursor": cursor}
        data = gql(q, vars_)
        page_data = data["boards"][0]["items_page"]
        items = page_data["items"]
        for it in items:
            items_map[it["name"]] = it["id"]
            ids_map[it["id"]] = {"name": it["name"], "group_id": it["group"]["id"]}
        print(f"  Página {page}: {len(items)} ítems (total: {len(items_map)})")
        cursor = page_data.get("cursor")
        if not cursor or len(items) < 500:
            break
        time.sleep(0.3)
    return items_map, ids_map


def new_name_for(old_name):
    """Dado un nombre con el prefijo antiguo, devuelve el nuevo nombre o None si no aplica."""
    if not old_name.startswith(OLD_PREFIX):
        return None
    rest = old_name[len(OLD_PREFIX):]   # todo lo que sigue al separador
    # rest empieza por el nombre del grupo, ej: "PAL - Promo 62 — ..."
    # o bien "PALH - Promo ... — ..."
    group_part = rest.split(" — ")[0]   # primer segmento = grupo
    if group_part.startswith("PALH"):
        new_course = NEW_40H
    elif group_part.startswith("PAL ") or group_part.startswith("PAL-"):
        new_course = NEW_66H
    else:
        return None   # no reconocible, no tocar
    return f"{new_course} — {rest}"


def delete_item(item_id, dry_run=True):
    if dry_run:
        return
    q = """
    mutation($id: ID!) {
      delete_item(item_id: $id) { id }
    }
    """
    gql(q, {"id": str(item_id)})
    time.sleep(0.15)   # respetar rate limit


def main():
    dry_run = "--delete" not in sys.argv

    print(f"\n{'[DRY-RUN] ' if dry_run else ''}Limpieza de duplicados PAL/PALH en board {BOARD_ID}")
    if dry_run:
        print("  (pasa --delete para borrar de verdad)\n")

    print("\n[1] Cargando todos los ítems del board...")
    items_map, ids_map = load_all_items(BOARD_ID)
    print(f"  ✓ {len(items_map)} ítems cargados\n")

    # Identificar ítems con nombre antiguo
    old_items = {name: iid for name, iid in items_map.items() if name.startswith(OLD_PREFIX)}
    print(f"[2] Ítems con nombre antiguo encontrados: {len(old_items)}\n")

    if not old_items:
        print("  ✓ No hay duplicados. Nada que hacer.")
        return

    to_delete  = []   # (old_name, old_id, new_name)
    no_new     = []   # old_name donde no existe el ítem nuevo
    unrecog    = []   # old_name cuyo grupo no se reconoce (no PAL/PALH)

    for old_name, old_id in sorted(old_items.items()):
        new_name = new_name_for(old_name)
        if new_name is None:
            unrecog.append(old_name)
            continue
        if new_name in items_map:
            to_delete.append((old_name, old_id, new_name))
        else:
            no_new.append((old_name, new_name))

    print(f"[3] Clasificación:")
    print(f"  - {len(to_delete):4d}  ítems con duplicado nuevo → SE BORRARÁN los antiguos")
    print(f"  - {len(no_new):4d}  ítems sin nuevo equivalente → NO se tocan (podría perder datos)")
    print(f"  - {len(unrecog):4d}  ítems con grupo no reconocido → NO se tocan\n")

    if no_new:
        print("  ⚠  Ítems sin nuevo equivalente (primeros 20):")
        for name, expected in no_new[:20]:
            print(f"      VIEJO: {name}")
            print(f"      NUEVO: {expected}")
        print()

    if unrecog:
        print("  ℹ  Ítems no reconocidos (primeros 10):")
        for name in unrecog[:10]:
            print(f"      {name}")
        print()

    if not to_delete:
        print("  ✓ No hay ítems con duplicado confirmado. Nada que borrar.")
        return

    # Conteo por sección
    from collections import Counter
    group_ids = {
        "group_mm296ky1": "Por Programa",
        "group_mm29fvs5": "Por Módulo",
        "group_mm291wbp": "Por Encuesta",
    }
    by_section = Counter(group_ids.get(ids_map[iid]["group_id"], "?") for _, iid, _ in to_delete)
    print(f"[4] Ítems a borrar por sección:")
    for sec, cnt in sorted(by_section.items()):
        print(f"  - {sec}: {cnt}")
    print()

    print(f"[5] {'[DRY-RUN] Mostrando' if dry_run else 'Borrando'} {len(to_delete)} ítems...")
    deleted = 0
    for i, (old_name, old_id, new_name) in enumerate(to_delete, 1):
        action = "BORRARÍA" if dry_run else "BORRANDO"
        print(f"  [{i}/{len(to_delete)}] {action}: {old_name}")
        delete_item(old_id, dry_run=dry_run)
        deleted += 1
        if not dry_run and i % 50 == 0:
            print(f"    ... {i} borrados")

    print(f"\n{'[DRY-RUN] ' if dry_run else ''}✓ {'Se borrarían' if dry_run else 'Borrados'} {deleted} ítems duplicados")
    if dry_run:
        print("  Ejecuta con --delete para hacerlo de verdad.")


if __name__ == "__main__":
    main()
