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

### Horario
Lo lanza **cron-job.org** todos los días a las **00:30 (Europe/Madrid)**, con un `POST` a
`https://api.github.com/repos/Schoolersback/encuestas-nocturno/actions/workflows/nocturno.yml/dispatches`,
cuerpo `{"ref":"main"}`, cabeceras `Accept: application/vnd.github+json` y
`Authorization: Bearer <token>`. El token es fine-grained, solo de este repo, con permiso
*Actions: Read and write* (renovarlo antes de que caduque). El workflow no tiene cron propio
de GitHub, para no ejecutarse dos veces.

### Orden de los pasos (nunca en paralelo)
1. `evolcampus_monday_sync_cursos.py --sync`
2. `evolcampus_monday_sync.py --sync`
3. `link_encuestas_alumnos.py --board cursos`
4. `link_marca_matriculas.py`
5. `sync_mirror_empresa.py`
6. `monday_to_dashboard.py --sync-tracking`  ← genera dashboard + comentarios

> No hay paso de aviso a Netlify: el sitio reconstruye su caché desde Monday cada 4 h
> (función programada en `netlify.toml`), el disparador manual exige sesión de
> administrador y el despliegue es por CLI (no por git), así que un build hook no serviría.

El paso 6 **duplica** si se solapa con otra ejecución, por eso van en serie y hay
`concurrency` para impedir dos ejecuciones a la vez. `timeout-minutes: 240` da margen
(hoy el paso 1 tardó ~70 min y el paso 2 >60 min). Si un paso falla, el job queda en
rojo y GitHub avisa por email.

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
