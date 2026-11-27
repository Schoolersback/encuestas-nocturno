"""
Backfill del id_enroll (ID Matrícula de EvolCampus) en el board de encuestas.

Recorre los grupos de EvolCampus, y para cada ítem "Por Encuesta" en Monday que
NO tenga la columna 'ID Matrícula' rellena, le escribe su id_enroll (matcheando
por DNI y, en su defecto, por nombre de alumno dentro del mismo grupo).

Solo escribe esa columna. No toca ítems ya rellenos. Idempotente.

Uso:
    python3 scripts/backfill_id_enroll.py --rsk --dry-run
    python3 scripts/backfill_id_enroll.py --rsk --filter-course "RSK009"
    python3 scripts/backfill_id_enroll.py --rsk           # todos los cursos RSK

Reutiliza credenciales y helpers de evolcampus_monday_sync_cursos.py.
"""
import re
import sys
import json
import time
import argparse
import threading
from concurrent.futures import ThreadPoolExecutor

import evolcampus_monday_sync_cursos as sync  # reutiliza token, monday_query, etc.

norm = lambda x: re.sub(r'\s+', ' ', (x or '').strip().lower())

BATCH = 20  # ítems por mutación (aliases)


def rsk_course_ids():
    """course_ids con código RSK en COURSE_NAME_OVERRIDES."""
    return {cid: name for cid, name in sync.COURSE_NAME_OVERRIDES.items()
            if re.search(r'RSK\d', name)}


def enroll_maps_for_group(group_id):
    """Devuelve (by_dni, by_name) → id_enroll para un grupo (solo no anónimas)."""
    raw = sync.get_surveys_by_group(group_id)
    if not raw:
        return {}, {}
    grp = raw.get("group", raw) if isinstance(raw, dict) else {}
    by_dni, by_name = {}, {}
    for sv in grp.get("surveys", []):
        if (sv.get("type") or "").lower() in ("fundae", "program"):
            continue
        for rec in sv.get("records", []):
            ide = rec.get("id_enroll")
            if ide in ("anonymous", None):
                continue
            ide = str(ide)
            if rec.get("id_card"):
                by_dni[norm(rec["id_card"])] = ide
            if rec.get("name"):
                by_name[norm(rec["name"])] = ide
    return by_dni, by_name


def monday_items_for_group(board_id, group_col, encuesta_group_title,
                           col_enroll, col_dni, col_alu, group_name):
    """Todos los ítems 'Por Encuesta' de un grupo (por columna Grupo), paginado."""
    items = []
    cursor = None
    base_cols = f'["{col_enroll}","{col_dni}","{col_alu}"]'
    while True:
        if cursor:
            q = ('query($c:String!){next_items_page(limit:400,cursor:$c){cursor '
                 f'items{{id name group{{title}} column_values(ids:{base_cols}){{id text}}}}}}}}')
            variables = {"c": cursor}
            data = sync.monday_query(q, variables)
            page = data["next_items_page"]
        else:
            q = ('query($b:ID!,$g:String!){items_page_by_column_values(board_id:$b,limit:400,'
                 f'columns:[{{column_id:"{group_col}",column_values:[$g]}}]){{cursor '
                 f'items{{id name group{{title}} column_values(ids:{base_cols}){{id text}}}}}}}}')
            variables = {"b": board_id, "g": group_name}
            data = sync.monday_query(q, variables)
            page = data["items_page_by_column_values"]
        for it in page["items"]:
            if it["group"]["title"].lower().startswith(encuesta_group_title):
                items.append(it)
        cursor = page.get("cursor")
        if not cursor:
            break
    return items


def batch_update(board_id, col_enroll, updates, dry_run):
    """updates: lista de (item_id, id_enroll). Escribe en lotes con aliases."""
    written = 0
    for i in range(0, len(updates), BATCH):
        chunk = updates[i:i + BATCH]
        if dry_run:
            written += len(chunk)
            continue
        decls, body, vars_ = [], [], {}
        for j, (item_id, ide) in enumerate(chunk):
            decls.append(f"$v{j}:JSON!")
            body.append(
                f'u{j}:change_multiple_column_values(board_id:{board_id},'
                f'item_id:{item_id},column_values:$v{j}){{id}}')
            vars_[f"v{j}"] = json.dumps({col_enroll: str(ide)})
        q = "mutation(" + ",".join(decls) + "){" + " ".join(body) + "}"
        sync.monday_query(q, vars_)
        written += len(chunk)
        time.sleep(0.15)
    return written


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rsk", action="store_true", help="Board SubvRSK")
    ap.add_argument("--filter-course", default=None, help="Substring del nombre de curso")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=6,
                    help="Grupos procesados en paralelo (por defecto 6)")
    args = ap.parse_args()

    config = sync.load_config(rsk_board=args.rsk)
    board_id = config["board_id"]
    col_ids = config["col_ids"]

    # Checkpoint: grupos ya completados (para reanudar sin re-escanear).
    ckpt_path = f"/tmp/backfill_ckpt_{board_id}.txt"
    done_gids = set()
    if not args.dry_run:
        try:
            with open(ckpt_path, encoding="utf-8") as f:
                done_gids = set(f.read().split())
        except FileNotFoundError:
            pass
    if done_gids:
        print(f"Checkpoint: {len(done_gids)} grupos ya completados se saltarán.")
    col_enroll = col_ids.get("id_enroll")
    if not col_enroll:
        print("✗ No hay col_ids['id_enroll'] en la config. Crea la columna primero.")
        sys.exit(1)
    col_dni = col_ids.get("dni")
    col_alu = col_ids.get("alumno")
    encuesta_title = "por encuesta"

    print(f"Board: {board_id} | columna ID Matrícula: {col_enroll} | dry_run={args.dry_run}")

    # Grupos de EvolCampus (con overrides aplicados en 'course')
    all_groups = sync.get_all_groups()
    rsk_ids = rsk_course_ids()

    # Filtrado
    def keep(g):
        cname = g["course"]
        if sync.is_group_excluded(g["group_name"]):
            return False
        if args.filter_course:
            return args.filter_course.lower() in cname.lower()
        # sin filtro: solo cursos RSK
        return any(cname == n for n in rsk_ids.values())

    groups = [g for g in all_groups if keep(g)]
    print(f"Grupos a revisar: {len(groups)}\n")

    per_course = {}
    C = {"items": 0, "empty": 0, "matched": 0, "written": 0, "nomatch": 0, "proc": 0, "skip": 0}
    lock = threading.Lock()
    ckpt_f = open(ckpt_path, "a", encoding="utf-8") if not args.dry_run else None
    total = len(groups)

    def process_group(g):
        try:
            _process_group(g)
        except Exception as e:
            print(f"    ⚠️  grupo {g.get('group_id')} '{g.get('group_name','')[:30]}' error: {e}",
                  flush=True)

    def _process_group(g):
        cname = g["course"]; gname = g["group_name"]; gid = g["group_id"]
        if str(gid) in done_gids:
            with lock:
                C["skip"] += 1
            return
        by_dni, by_name = enroll_maps_for_group(gid)
        if not by_dni and not by_name:
            return
        items = monday_items_for_group(board_id, col_ids["grupo"], encuesta_title,
                                       col_enroll, col_dni, col_alu, gname)
        updates = []
        empty = nomatch = 0
        for it in items:
            cv = {c["id"]: c["text"] for c in it["column_values"]}
            if cv.get(col_enroll):
                continue  # ya tiene ID
            empty += 1
            ide = by_dni.get(norm(cv.get(col_dni, ""))) or by_name.get(norm(cv.get(col_alu, "")))
            if ide:
                updates.append((it["id"], ide))
            else:
                nomatch += 1
        written = batch_update(board_id, col_enroll, updates, args.dry_run)
        with lock:
            C["items"] += len(items); C["empty"] += empty; C["matched"] += len(updates)
            C["written"] += written; C["nomatch"] += nomatch; C["proc"] += 1
            cstat = per_course.setdefault(cname, [0, 0, 0])
            cstat[0] += len(items); cstat[1] += empty; cstat[2] += written
            if not args.dry_run and nomatch == 0:
                done_gids.add(str(gid))
                ckpt_f.write(str(gid) + "\n"); ckpt_f.flush()
            n = C["proc"] + C["skip"]
            if empty:
                print(f"[{n}/{total}] {cname[:32]:32} | {gname[:26]:26} "
                      f"| vacíos {empty:3} → escritos {written:3} | sin match {nomatch}",
                      flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        list(ex.map(process_group, groups))

    if ckpt_f:
        ckpt_f.close()

    print("\n" + "=" * 70)
    print(f"TOTAL ítems Por Encuesta revisados: {C['items']}")
    print(f"  sin ID Matrícula:  {C['empty']}")
    print(f"  con match:         {C['matched']}")
    print(f"  {'(dry-run) se escribirían' if args.dry_run else 'escritos'}: {C['written']}")
    print(f"  sin match:         {C['nomatch']}")
    print("\nPor curso:")
    for c, (it, em, wr) in sorted(per_course.items(), key=lambda kv: -kv[1][1]):
        if em:
            print(f"  {wr:>5} / {em:>5}  {c[:52]}")


if __name__ == "__main__":
    main()
