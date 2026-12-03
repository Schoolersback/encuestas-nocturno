# Nocturno de encuestas (EvolCampus → Monday) — puesta en marcha

Sincroniza cada noche las encuestas de satisfacción de **EvolCampus** a **Monday.com**
y regenera el dashboard. Pensado para correr solo en **GitHub Actions** (sin depender
de ningún ordenador encendido).

## 1. Secretos a crear en GitHub

En el repo: **Settings → Secrets and variables → Actions → New repository secret**.
Crea estos secretos (solo los nombres; los valores los pones tú):

| Secreto | Obligatorio | Qué es |
|---|---|---|
| `MONDAY_TOKEN` | Sí | Token de la API de Monday.com |
| `EVOLCAMPUS_KEY` | Sí | Clave de la API de EvolCampus |
| `EVOLCAMPUS_CLIENT_ID` | No | ID de cliente EvolCampus (por defecto `21675`) |

> Ningún secreto está escrito en el código. Los scripts los leen del entorno
> (`os.environ` / `secrets_env.py`) y **fallan con un mensaje claro** si falta alguno.

## 2. Lanzarlo a mano

Pestaña **Actions → "Nocturno encuestas" → Run workflow**. También corre solo cada
noche (ver horario abajo).

**Solo el paso 6.** En ese mismo diálogo hay una casilla **«Lanzar SOLO el paso 6»**
(por defecto desmarcada). Si la marcas, se **saltan los pasos 1-5** y corre únicamente el
job `dashboard` (genera el dashboard + sincroniza comentarios). Útil para regenerar el
dashboard sin volver a sincronizar desde EvolCampus. El disparo nocturno de cron-job.org
no marca nada, así que sigue ejecutando todo (1→6) como siempre.

### Horario
Lo lanza **cron-job.org** todos los días a las **00:30 (Europe/Madrid)**, con un `POST` a
`https://api.github.com/repos/Schoolersback/encuestas-nocturno/actions/workflows/nocturno.yml/dispatches`,
cuerpo `{"ref":"main"}`, cabeceras `Accept: application/vnd.github+json` y
`Authorization: Bearer <token>`. El token es fine-grained, solo de este repo, con permiso
*Actions: Read and write* (renovarlo antes de que caduque). El workflow no tiene cron propio
de GitHub, para no ejecutarse dos veces.

### Orden de los pasos — en TRES jobs de GitHub (cada uno `needs` el anterior)
**Job 1 · Sync EvolCampus**
1. `evolcampus_monday_sync_cursos.py --sync`  ← guarda los datos + el `ID_Evolcampus`
2. `evolcampus_monday_sync.py --sync`         ← ídem para EGH

**Job 2 · Enlaces + empresa** (solo arranca si el job 1 termina bien)
3. `link_encuestas_alumnos.py`   ← enlaza cada encuesta con su matrícula por `ID_Evolcampus` + rellena Empresa (ambos boards)
4. `link_marca_matriculas.py`    ← Empresa por DNI → Marca
5. `sync_mirror_empresa.py`      ← Empresa de EGH (Cursos se omite: ya lo cubre el paso 4)

**Job 3 · Dashboard + comentarios** (solo arranca si el job 2 termina bien)
6. `monday_to_dashboard.py --sync-tracking`  ← genera dashboard + comentarios

> El paso 6 va en su **propio job** para tener su propia ventana de tiempo y no
> depender de lo que consuma el paso 3.

> No hay paso de aviso a Netlify: el sitio reconstruye su caché desde Monday cada 4 h
> (función programada en `netlify.toml`), el disparador manual exige sesión de
> administrador y el despliegue es por CLI (no por git), así que un build hook no serviría.

Los tres jobs comparten el estado en **Monday** (no se pasan ficheros), por eso pueden
correr en runners distintos. Cada job tiene `timeout-minutes: 350` (cerca del máximo de
GitHub, 360) y cada paso imprime su duración en el log. El paso 6 **duplica** si se
solapa con otra ejecución, por eso `concurrency` impide dos ejecuciones a la vez. Si un
paso falla, el job queda en rojo y GitHub avisa por email. Un error de **estructura**
(una columna que ya no existe) **corta ese paso al instante** con un mensaje claro, en
vez de reintentar miles de veces. Los pasos 3 y 6, además, tienen **presupuesto de tiempo**
(`PASO3_MAX_MIN` y `PASO6_MAX_MIN`, por defecto 240 y 300, por debajo del `timeout-minutes:
350` del job): si se acercan, guardan lo hecho y siguen (ver «El enlace con la matrícula» y
«El paso 6»).

### El paso 6 (dashboard + comentarios)
Genera el `datos_dashboard.json`, sincroniza los comentarios al board de tracking e inyecta
los datos en los HTML. La sincronización de comentarios:
- **Solo escribe lo que cambió.** Compara una firma `texto‖sentimiento‖requiere_acción`
  (con el checkbox normalizado); si no cambió, no llama a la API. Antes comparaba mal el
  checkbox (`v`/`''` contra `true`/`false`) y reescribía los ~77.000 comentarios cada noche.
- **Escribe en lote** (varias mutaciones con alias por petición) y **registra el progreso**
  (`… N/total escrituras`).
- Tiene **presupuesto** `PASO6_MAX_MIN` (def. 300; 0 = sin límite): si se agota, guarda lo
  hecho y **devuelve el control** (no corta el proceso), así que los HTML se inyectan igual;
  la próxima noche retoma (idempotente). Tunables: `PASO6_BATCH_SIZE` (15), `PASO6_BATCH_PAUSE` (0,3 s).

### El enlace con la matrícula (paso 3)
Cada encuesta se cruza con su matrícula emparejando el **ID de matrícula de EvolCampus**:
`encuesta.ID_Evolcampus` ↔ `matrícula.ID_Evolcampus` (columna `texto_1__1` en los boards
*Matrículas FUNDAE y Particulares* 1407763206 y *Matrículas subvenciones* 5030543348), y
se escribe en la relación `Matrículas FUNDAE y Particulares` (Cursos `board_relation_mm5p6dmp`,
EGH `board_relation_mm5pgak4`). Sustituye a la antigua `Alumno (rel)`
(`board_relation_mm2fezr6`), que se borró del board de Cursos y hacía fallar el paso. El
paso 3 escanea todo y solo escribe lo que falta, así que vale también de backfill.

**Rendimiento y presupuesto.** Las escrituras van **en lote** (varias en una sola petición
a Monday), no de una en una, para que quepan en la ventana nocturna. Además el paso tiene
un **presupuesto de tiempo**: si se acerca al límite, **guarda lo ya escrito, lo registra en
el log y sale con éxito** para que corran los pasos 4-6 y el dashboard se actualice igual; la
noche siguiente retoma lo que falte (es idempotente). Se ajusta con variables de entorno:

| Variable | Por defecto | Qué hace |
|---|---|---|
| `PASO3_MAX_MIN` | `240` | Minutos máximos del paso 3. `0` = sin límite (para el relleno manual). |
| `PASO3_BATCH_SIZE` | `15` | Nº de escrituras por petición. |
| `PASO3_BATCH_PAUSE` | `0.5` | Pausa (s) entre lotes (para no saturar la API). |

### Backfill (encuestas de ~19-30 nov que quedaron sin ID)
Esas encuestas se guardaron con `ID_Evolcampus` vacío (bug ya corregido). Para rellenarlas,
cuando lo decida Javi:
- **Relaciones con la matrícula:** las pone el propio paso 3 en cada ejecución (idempotente).
  La primera vez el atrasado es grande (~82.000 ítems), así que conviene hacer **una pasada
  manual sin límite de tiempo** para limpiarlo de golpe (así las noches normales ya solo
  escriben lo nuevo):
  `PASO3_MAX_MIN=0 python3 -u scripts/link_encuestas_alumnos.py`
  Si se corta a media (red, etc.), vuelve a lanzarlo: retoma donde iba.
- **`ID_Evolcampus` vacío** (hay que re-sincronizar desde EvolCampus, upsert sin duplicados):
  - Cursos (salta grupos sin cambios → hay que forzar):
    `python3 -u scripts/evolcampus_monday_sync_cursos.py --sync --no-date-filter --force`
  - EGH (ya reprocesa todos los grupos en cada sync):
    `python3 -u scripts/evolcampus_monday_sync.py --sync`

## 3. Probarlo en local

```bash
pip install -r requirements.txt
cp .env.example .env     # y rellena MONDAY_TOKEN y EVOLCAMPUS_KEY
python3 -u scripts/evolcampus_monday_sync_cursos.py --sync
```

Sin definir las variables, cualquier script aborta al instante con
`ERROR: falta la variable de entorno obligatoria 'MONDAY_TOKEN'` (no hace nada más).

## 4. Qué NO está en el repo

- Ningún token ni clave (fuera del código; `.env` está en `.gitignore`).
- Datos de alumnos: `datos_dashboard.json`, `raw_getCoursesGroups.json` y las caches
  están ignorados. `index/index.html` va como **plantilla con los datos vaciados**
  (`let DATA = {}`); se rellena en cada ejecución.

## 5. Alcance (importante)

Este repo sirve para ejecutar el **nocturno** (actualizar Monday). **No** es el
despliegue del sitio de Netlify: no incluye las funciones de `netlify/functions`, así
que no conectes este repo a Netlify como sitio web. El dashboard que ya tienes en
Netlify sigue como está y reconstruye su caché desde Monday por su cuenta cada 4 h.
