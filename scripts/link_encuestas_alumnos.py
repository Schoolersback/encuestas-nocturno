"""
link_encuestas_alumnos.py  ·  PASO 3 del nocturno
─────────────────────────────────────────────────────────────────────────────
Dos trabajos sobre los boards de Encuestas (Cursos y EGH):

  1. ENLACE con la matrícula  (lo nuevo)
     Vincula cada encuesta con su matrícula en "Matrículas FUNDAE y Particulares"
     emparejando por el ID de matrícula de EvolCampus:
        encuesta.ID_Evolcampus  ==  matrícula.ID_Evolcampus (texto_1__1)
     Sustituye a la antigua "Alumno (rel)" (board_relation_mm2fezr6), que se
     borró del board de Cursos y hacía fallar el paso entero.

  2. EMPRESA - dashboard  (texto, como antes)
     Rellena el texto de empresa buscando el alumno en el board Alumnos por DNI.

Es idempotente y de escaneo completo: por defecto solo escribe lo que falta
(relación vacía / empresa vacía), así que sirve también de BACKFILL de la
relación para todo el histórico. Con --force reescribe aunque ya tengan valor.

Uso:
  python3 link_encuestas_alumnos.py                 # ambos boards
  python3 link_encuestas_alumnos.py --board cursos  # solo Cursos
  python3 link_encuestas_alumnos.py --board egh     # solo EGH
  python3 link_encuestas_alumnos.py --dry-run       # solo mostrar, no escribe
  python3 link_encuestas_alumnos.py --force         # reescribe valores existentes
─────────────────────────────────────────────────────────────────────────────
"""

import requests
import json
import sys
import time
import argparse

# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════════════════════

import os
from secrets_env import require
from monday_errors import abort_if_structural

MONDAY_TOKEN = require("MONDAY_TOKEN")
MONDAY_API   = "https://api.monday.com/v2"

# ── Board Alumnos (para la empresa por DNI) ──
ALUMNOS_BOARD        = 1388079440
ALUMNOS_DNI_COL      = "texto24"            # "Número documento"
ALUMNOS_EMPRESA_COL  = "text_mm0xmv5p"      # "Empresa actualizada" (texto directo)

# ── Boards de Matrículas (destino de la relación) ──
# La encuesta se empareja con la matrícula por el ID de matrícula de EvolCampus,
# guardado en la columna de texto "ID_Evolcampus" (texto_1__1) de ambos boards.
MATRICULA_BOARDS      = [1407763206, 5030543348]   # FUNDAE y Particulares · Subvenciones
MATRICULA_IDEVOL_COL  = "texto_1__1"               # "ID_Evolcampus" (texto)

# ── Encuestas: Cursos (5094417029) ──
CURSOS_BOARD          = 5094417029
CURSOS_DNI_COL        = "text_mm2fhjgw"
CURSOS_EMPRESA_COL    = "text_mm2fc06a"             # "Empresa - dashboard" (texto)
CURSOS_IDEVOL_COL     = "text_mm5zhsjr"             # "ID_Evolcampus" (texto)
CURSOS_MATRICULA_REL  = "board_relation_mm5p6dmp"   # "Matrículas FUNDAE y Particulares"

# ── Encuestas: EGH (5093144633) ──
EGH_BOARD             = 5093144633
EGH_DNI_COL           = "text_mm2fq73j"
EGH_EMPRESA_COL       = "text_mm2fka7y"             # "Cuenta empresa" (texto)
EGH_IDEVOL_COL        = "text_mm5zpvyz"             # "ID_Evolcampus" (texto)
EGH_MATRICULA_REL     = "board_relation_mm5pgak4"   # "Matrículas FUNDAE y Particulares"


# ══════════════════════════════════════════════════════════════════════════════
# MONDAY API HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def monday_query(query, variables=None, retries=3):
    """Ejecuta una query GraphQL contra Monday.com con retry logic.
    Ante un error de ESTRUCTURA (columna inexistente...) corta el paso al momento."""
    headers = {
        "Authorization": MONDAY_TOKEN,
        "Content-Type": "application/json",
        "API-Version": "2024-10"
    }
    payload = {"query": query}
    if variables:
        payload["variables"] = variables

    for attempt in range(retries):
        try:
            resp = requests.post(MONDAY_API, json=payload, headers=headers, timeout=60)
            resp.raise_for_status()
            data = resp.json()

            if "errors" in data:
                abort_if_structural(data["errors"], "paso 3 · enlace matrículas")
                print(f"  ⚠️  GraphQL errors: {data['errors']}")
                return None
            return data.get("data")
        except requests.exceptions.HTTPError as e:
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                wait = (attempt + 1) * 15
                print(f"  ⚠️  HTTP {resp.status_code}, reintentando en {wait}s... ({attempt+1}/{retries})")
                time.sleep(wait)
            else:
                print(f"  ❌ HTTP error: {e}")
                raise
        except (requests.exceptions.SSLError, requests.exceptions.ConnectionError,
                requests.exceptions.ReadTimeout, requests.exceptions.Timeout) as e:
            if attempt < retries - 1:
                wait = (attempt + 1) * 8
                print(f"  ⚠️  Error de conexión, reintentando en {wait}s... ({attempt+1}/{retries})")
                time.sleep(wait)
            else:
                print(f"  ❌ Error de conexión tras {retries} intentos: {e}")
                raise


def fetch_all_items(board_id, columns_ids):
    """Obtiene todos los items de un board con paginación por cursor."""
    all_items = []
    cursor = None
    page = 0

    while True:
        page += 1
        if cursor:
            query = """
            query ($cursor: String!) {
                next_items_page(cursor: $cursor, limit: 500) {
                    cursor
                    items {
                        id
                        name
                        column_values(ids: %s) { id text value }
                    }
                }
            }
            """ % json.dumps(columns_ids)
            variables = {"cursor": cursor}
        else:
            query = """
            query ($boardId: [ID!]!) {
                boards(ids: $boardId) {
                    items_page(limit: 500) {
                        cursor
                        items {
                            id
                            name
                            column_values(ids: %s) { id text value }
                        }
                    }
                }
            }
            """ % json.dumps(columns_ids)
            variables = {"boardId": [str(board_id)]}

        data = monday_query(query, variables)
        if not data:
            break

        if cursor:
            page_data = data.get("next_items_page", {})
        else:
            boards = data.get("boards", [])
            if not boards:
                break
            page_data = boards[0].get("items_page", {})

        items = page_data.get("items", [])
        new_cursor = page_data.get("cursor")

        all_items.extend(items)
        print(f"  Página {page}: {len(items)} items (total: {len(all_items)})")

        if not new_cursor or not items:
            break
        cursor = new_cursor
        time.sleep(0.3)

    return all_items


def get_column_value(item, col_id):
    """Extrae el valor de texto de una columna de un item."""
    for cv in item.get("column_values", []):
        if cv["id"] == col_id:
            return (cv.get("text") or "").strip()
    return ""


def set_columns(board_id, item_id, col_values_dict):
    """Establece múltiples columnas en un item."""
    col_values = json.dumps(col_values_dict)
    query = """
    mutation ($boardId: ID!, $itemId: ID!, $colValues: JSON!) {
        change_multiple_column_values(
            board_id: $boardId, item_id: $itemId, column_values: $colValues
        ) { id }
    }
    """
    variables = {"boardId": str(board_id), "itemId": str(item_id), "colValues": col_values}
    return monday_query(query, variables)


def is_relation_set(item, col_id):
    """True si la columna board_relation ya tiene un item vinculado."""
    for cv in item.get("column_values", []):
        if cv["id"] == col_id:
            val = cv.get("value")
            if not val:
                return False
            try:
                parsed = json.loads(val)
                return len(parsed.get("linkedPulseIds", [])) > 0
            except Exception:
                return False
    return False


def normalize_dni(dni_str):
    if not dni_str:
        return ""
    return dni_str.strip().upper().replace(" ", "").replace("-", "").replace(".", "")


# ══════════════════════════════════════════════════════════════════════════════
# MAPAS DE REFERENCIA
# ══════════════════════════════════════════════════════════════════════════════

def build_dni_to_empresa():
    """Mapa DNI_norm → empresa, desde el board Alumnos."""
    print(f"\n📥 Cargando Alumnos ({ALUMNOS_BOARD}) para la empresa por DNI...")
    alumnos = fetch_all_items(ALUMNOS_BOARD, [ALUMNOS_DNI_COL, ALUMNOS_EMPRESA_COL])
    dni_to_empresa = {}
    for item in alumnos:
        dni = normalize_dni(get_column_value(item, ALUMNOS_DNI_COL))
        if not dni:
            continue
        empresa = get_column_value(item, ALUMNOS_EMPRESA_COL)
        if empresa:
            dni_to_empresa[dni] = empresa
    print(f"   DNIs con empresa: {len(dni_to_empresa)}")
    return dni_to_empresa


def build_idevol_to_matricula():
    """Mapa ID_Evolcampus → id de ítem de matrícula, recorriendo los boards de
    Matrículas. Si un ID aparece repetido, se queda con el primero y avisa."""
    idevol_to_matricula = {}
    collisions = 0
    for board_id in MATRICULA_BOARDS:
        print(f"\n📥 Cargando Matrículas ({board_id}) para el ID de matrícula...")
        matriculas = fetch_all_items(board_id, [MATRICULA_IDEVOL_COL])
        for item in matriculas:
            idevol = get_column_value(item, MATRICULA_IDEVOL_COL)
            if not idevol:
                continue
            if idevol in idevol_to_matricula:
                collisions += 1
                continue
            idevol_to_matricula[idevol] = item["id"]
    print(f"\n   ID_Evolcampus únicos mapeados a matrícula: {len(idevol_to_matricula)}")
    if collisions:
        print(f"   ⚠️  {collisions} ID_Evolcampus repetidos (me quedo con el primero)")
    return idevol_to_matricula


# ══════════════════════════════════════════════════════════════════════════════
# PROCESAR UN BOARD DE ENCUESTAS
# ══════════════════════════════════════════════════════════════════════════════

def process_board(board_name, board_id, dni_col, empresa_col, idevol_col, rel_col,
                  dni_to_empresa, idevol_to_matricula, dry_run=False, force=False):
    print(f"\n{'─' * 70}")
    print(f"📋 {board_name} ({board_id})")
    print(f"   Relación matrícula [{rel_col}] por ID_Evolcampus + Empresa [{empresa_col}]")

    items = fetch_all_items(board_id, [dni_col, empresa_col, idevol_col, rel_col])
    print(f"   Total items: {len(items)}")

    matched_rel = 0     # relaciones escritas
    matched_emp = 0     # empresas escritas
    no_idevol   = 0     # sin ID_Evolcampus (prog/módulo o anónima)
    idevol_nomatch = 0  # con ID pero sin matrícula encontrada
    skip_rel    = 0     # relación ya puesta
    skip_emp    = 0     # empresa ya puesta / sin empresa
    errors      = 0

    for item in items:
        col_values = {}

        # ── 1. Relación con la matrícula por ID_Evolcampus ──
        idevol = get_column_value(item, idevol_col)
        if idevol:
            if is_relation_set(item, rel_col) and not force:
                skip_rel += 1
            else:
                matricula_id = idevol_to_matricula.get(idevol)
                if matricula_id:
                    col_values[rel_col] = {"item_ids": [int(matricula_id)]}
                    matched_rel += 1
                else:
                    idevol_nomatch += 1
        else:
            no_idevol += 1

        # ── 2. Empresa (texto) por DNI ──
        dni = normalize_dni(get_column_value(item, dni_col))
        empresa = dni_to_empresa.get(dni, "") if dni else ""
        empresa_set = bool(get_column_value(item, empresa_col))
        if empresa and (not empresa_set or force):
            col_values[empresa_col] = empresa
            matched_emp += 1
        else:
            skip_emp += 1

        if not col_values:
            continue

        if dry_run:
            total = matched_rel + matched_emp
            if total <= 20:
                parts = []
                if rel_col in col_values: parts.append("🔗matrícula")
                if empresa_col in col_values: parts.append(f"🏢{empresa}")
                print(f"   ✅ {item['name'][:60]} | {' | '.join(parts)}")
            elif total == 21:
                print("   ...")
        else:
            result = set_columns(board_id, item["id"], col_values)
            if result:
                total = matched_rel + matched_emp
                if total <= 20 or total % 500 == 0:
                    print(f"   ✅ [{total}] {item['name'][:55]}")
            else:
                errors += 1
                print(f"   ⚠️  Error: {item['name'][:60]}")
            time.sleep(0.35)

    print(f"\n   📊 RESUMEN {board_name} {'(DRY RUN)' if dry_run else ''}:")
    print(f"      Items totales:            {len(items)}")
    print(f"      Sin ID_Evolcampus:        {no_idevol}")
    print(f"      ID sin matrícula:         {idevol_nomatch}")
    print(f"      Relación ya puesta:       {skip_rel}")
    print(f"      Relaciones escritas:      {matched_rel}")
    print(f"      Empresas escritas:        {matched_emp}")
    if not dry_run:
        print(f"      Errores:                  {errors}")


# ══════════════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Enlaza cada encuesta con su matrícula (por ID_Evolcampus) y rellena Empresa")
    parser.add_argument("--dry-run", action="store_true", help="Solo mostrar, no escribe")
    parser.add_argument("--board", choices=["cursos", "egh", "ambos"], default="ambos",
                        help="Board(s) a procesar (default: ambos)")
    parser.add_argument("--force", action="store_true",
                        help="Reescribir aunque ya tenga relación/empresa")
    args = parser.parse_args()

    print(f"{'🔍 DRY RUN — ' if args.dry_run else ''}Enlace matrícula (por ID_Evolcampus) + Empresa")
    if args.force:
        print("⚠️  FORCE: se reescribirán valores existentes")
    print("=" * 70)

    # Mapas compartidos
    idevol_to_matricula = build_idevol_to_matricula()
    dni_to_empresa      = build_dni_to_empresa()

    if args.board in ("cursos", "ambos"):
        process_board("Encuestas: Cursos", CURSOS_BOARD,
                      CURSOS_DNI_COL, CURSOS_EMPRESA_COL, CURSOS_IDEVOL_COL, CURSOS_MATRICULA_REL,
                      dni_to_empresa, idevol_to_matricula, dry_run=args.dry_run, force=args.force)

    if args.board in ("egh", "ambos"):
        process_board("Encuestas: EGH", EGH_BOARD,
                      EGH_DNI_COL, EGH_EMPRESA_COL, EGH_IDEVOL_COL, EGH_MATRICULA_REL,
                      dni_to_empresa, idevol_to_matricula, dry_run=args.dry_run, force=args.force)

    print(f"\n{'=' * 70}")
    print("✅ Paso 3 completado")


if __name__ == "__main__":
    main()
