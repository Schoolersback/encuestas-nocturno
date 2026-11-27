# CLAUDE.md — Contexto para nuevas sesiones

Este fichero da contexto inmediato a Claude Code cuando abre este proyecto.

---

## Qué es este proyecto

Sistema que sincroniza encuestas de satisfacción desde **EvolCampus** (LMS) a **Monday.com** y genera un dashboard HTML estático. Los scripts se ejecutan manualmente desde terminal.

**Ruta:** `/Users/schoolers/Desktop/Proyectos Claude/Encuestas/`  
**Dashboard:** `index/dashboard.html` (datos incrustados inline)  
**Documentación técnica completa:** `SKILL.md`, `ARQUITECTURA_TECNICA.md`, `README.md`

---

## Boards Monday.com

| Board | ID | Propósito |
|---|---|---|
| Encuestas: EGH | `5093144633` | Respuestas EGH/CSUL |
| Encuestas: Cursos | `5094417029` | Resto de cursos |
| Tracking comentarios | `5094293806` | Gestión centralizada de comentarios |

---

## Comandos habituales

```bash
# Actualización diaria (paralelo)
python3 -u scripts/evolcampus_monday_sync.py --sync > /tmp/sync_egh.log 2>&1 &
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync > /tmp/sync_cursos.log 2>&1 &

# Resync de un curso concreto
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --filter-course "LGTBI"

# Solo regenerar dashboard
python3 -u scripts/monday_to_dashboard.py

# Sincronizar comentarios al tracking board (NUNCA en paralelo con otro sync)
python3 -u scripts/monday_to_dashboard.py --sync-tracking

# Limpiar duplicados en tracking
python3 scripts/fix_tracking_duplicates.py           # dry-run
python3 scripts/fix_tracking_duplicates.py --delete  # real
```

> ⚠️ Siempre usar `python3 -u` al redirigir a fichero (stdout unbuffered).

---

## Credenciales

Las credenciales están hardcodeadas en todos los scripts. Si el proyecto está en GitHub con secrets, hay que moverlas a variables de entorno.

Variables a externalizar:
- `MONDAY_TOKEN` — token de la API de Monday.com
- `EVOLCAMPUS_CLIENT_ID` — `"21675"`
- `EVOLCAMPUS_KEY` — `"<EVOLCAMPUS_KEY>"`

Patrón de sustitución en cada script (líneas ~32-36):
```python
# Antes (hardcoded):
MONDAY_TOKEN = "eyJ..."
EVOLCAMPUS_CLIENT_ID = "21675"
EVOLCAMPUS_KEY = "<EVOLCAMPUS_KEY>"

# Después (env vars):
import os
MONDAY_TOKEN         = os.environ["MONDAY_TOKEN"]
EVOLCAMPUS_CLIENT_ID = os.environ.get("EVOLCAMPUS_CLIENT_ID", "21675")
EVOLCAMPUS_KEY       = os.environ.get("EVOLCAMPUS_KEY", "<EVOLCAMPUS_KEY>")
```

Scripts afectados: `evolcampus_monday_sync.py`, `evolcampus_monday_sync_cursos.py`, `monday_to_dashboard.py`, `fix_tracking_duplicates.py`, `link_encuestas_alumnos.py`.

---

## Tareas pendientes

1. **Mover credenciales a variables de entorno** en todos los scripts (ver patrón arriba)
2. **Crear `requirements.txt`** con `requests` y `openpyxl`
3. **Crear `.env.example`** documentando las variables necesarias
4. **Lockfile para `--sync-tracking`** — si dos procesos corren `--sync-tracking` simultáneamente se crean duplicados en el tracking board. Añadir un lockfile en `/tmp/sync_tracking.lock` al inicio de `sync_comments_to_tracking_board()` para que solo pueda haber una instancia a la vez.

---

## Decisiones de arquitectura importantes

### Identity hash (tracking board)
Cada comentario se identifica por `SHA-256[:16](curso || grupo || módulo || alumno)` — sin el texto. Este hash es la clave de upsert. Está implementado tanto en Python (`monday_to_dashboard.py`) como en JavaScript (`index/index.html` → `_commentHash`).

### Sig-based change detection
Antes de actualizar un ítem del tracking board, se compara `sig = texto||sentimiento||requiere_acción`. Si no cambió, se salta la llamada a la API (evita actualizaciones innecesarias).

### `--sync-tracking` no está en el subprocess automático
Se desactivó porque dos syncs en paralelo causaban race condition → duplicados. Ejecutar siempre manualmente y solo cuando no haya otro sync en curso.

### `fix_tracking_duplicates.py`
Agrupa por identity_hash, conserva el ítem con estado más avanzado, borra el resto. Incluye retry para HTTP 4xx/5xx y timeouts. Usar cuando haya duplicados acumulados.

---

## Estado tras la sesión del 19/06/2026

- Sync EGH + Cursos completado (355 grupos, 4.350 actividades)
- Dashboard regenerado: `22/06/2026 10:11`
- Tracking board limpio: 12.188 ítems (sin duplicados)
- LGTBI Promo 67 sincronizado (quedan 2 grupos con errores 503/timeout: Adela Grupo 5 y Verónica Grupo 28 — un `--filter-course "LGTBI"` los recupera)
- Documentación actualizada: README, ARQUITECTURA_TECNICA, SKILL, SKILL_encuestas_schoolers
