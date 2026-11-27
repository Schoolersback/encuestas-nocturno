# Encuestas Schôolers — Guía de uso

Sistema de sincronización de encuestas EvolCampus → Monday.com + Dashboard HTML + Gestión de comentarios.

---

## Requisitos

- Python 3.9+
- `pip install requests openpyxl`
- Conexión a internet (acceso a EvolCampus y Monday.com)

---

## Estructura de carpetas

```
Encuestas/
├── scripts/
│   ├── evolcampus_monday_sync.py          # Sync EGH → Monday
│   ├── evolcampus_monday_sync_cursos.py   # Sync Cursos → Monday + genera dashboard
│   ├── monday_to_dashboard.py             # Genera dashboard desde Monday
│   ├── link_encuestas_alumnos.py          # Vincula alumnos y empresa
│   ├── fix_tracking_duplicates.py         # Limpieza duplicados board tracking
│   ├── monday_config.json                 # Config board EGH (auto-generado)
│   └── monday_config_cursos.json          # Config board Cursos (auto-generado)
├── index/
│   └── dashboard.html                     # Dashboard final (abrir en navegador)
└── datos_dashboard.json                   # Datos del dashboard (auto-generado)
```

---

## Actualización diaria

Ejecutar en paralelo desde la raíz del proyecto:

```bash
# EGH y Cursos en paralelo (logs en /tmp/)
python3 -u scripts/evolcampus_monday_sync.py --sync > /tmp/sync_egh.log 2>&1 &
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync > /tmp/sync_cursos.log 2>&1 &

# Seguir progreso
tail -f /tmp/sync_cursos.log
```

El script de Cursos regenera automáticamente el dashboard al final (`index/dashboard.html`).

### Sincronizar solo un curso concreto (más rápido)

```bash
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --filter-course "LGTBI"
```

### Regenerar solo el dashboard (sin sync)

```bash
python3 -u scripts/monday_to_dashboard.py
```

### Sincronizar comentarios al board de tracking (gestión)

```bash
python3 -u scripts/monday_to_dashboard.py --sync-tracking
```

> ⚠️ `--sync-tracking` puede tardar varios minutos la primera vez. En ejecuciones posteriores solo actualiza comentarios que hayan cambiado.

---

## Qué sincroniza cada script

| Script | Board Monday | Cursos |
|---|---|---|
| `evolcampus_monday_sync.py` | Encuestas: EGH (`5093144633`) | EGH, Executive Global Hospitality, Gestión Responsable |
| `evolcampus_monday_sync_cursos.py` | Encuestas: Cursos (`5094417029`) | Todos los demás |

---

## Gestión de comentarios (tracking board)

El board de tracking (`5094293806`) centraliza todos los comentarios para su seguimiento:

- **Carga automática:** cada sync de Cursos puede sincronizar comentarios al tracking con `--sync-tracking`
- **UPSERT inteligente:** identifica cada comentario por `SHA-256[:16](curso||grupo||módulo||alumno)`. Solo actualiza si el texto, sentimiento o requiere_acción han cambiado
- **Campos manuales protegidos:** estado, responsable y acción nunca se sobreescriben automáticamente
- **Limpieza de duplicados:** `python3 scripts/fix_tracking_duplicates.py --delete`

---

## Filtros importantes

### Grupos excluidos automáticamente
- Grupos con "matrícula abierta" en el nombre
- Grupos cuya fecha de fin ya pasó (más de 365 días)

### Comentarios filtrados en el dashboard
- Vacíos, de 1-2 caracteres
- Respuestas triviales: "no", "nada", "gracias", "ninguno/a", etc.

---

## Solución de problemas

**Timeout / error de red**
El script tiene retry automático (hasta 5 intentos con espera incremental). Si se corta, relanzar — el upsert es idempotente.

**Un alumno no aparece en encuestas de actividad**
Usar `--filter-course` para forzar resync del curso:
```bash
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --filter-course "NOMBRE"
```

**Duplicados en el board de tracking**
```bash
python3 scripts/fix_tracking_duplicates.py          # dry-run (muestra qué borraría)
python3 scripts/fix_tracking_duplicates.py --delete  # ejecutar de verdad
```

**El dashboard no se actualiza**
Ejecutar `monday_to_dashboard.py` directamente. El script de Cursos solo lo lanza si `--sync` termina sin errores.

---

## Credenciales

Las credenciales de EvolCampus y Monday.com están hardcodeadas en los scripts.

> ⚠️ No subir a repositorios públicos. Si el token de Monday caduca, actualizar `MONDAY_TOKEN` en todos los scripts.
