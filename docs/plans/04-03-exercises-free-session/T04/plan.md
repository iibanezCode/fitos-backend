# T04 · Biblioteca y ficha con resumen de historial (fitos-backend)

## Auditoría y base

Plan de T04 de `04-03-exercises-free-session` sobre `fitos-backend` `develop` con T01 a T03 integradas. Sin migración ni cambio de datos persistidos (`changes_data: false`): solo lectura. Casos: EXC-023 a EXC-026 (requisito EXC-R05). Decisiones aplicables: D08, D10, D15, D17, D22. Contrato congelado `exercises-api` (ya fijado en `contracts.lock`) como fuente de verdad. Ningún caso es punto de contrato compartido (todos Backend Automated), así que no se vendoriza ni se edita ningún contrato.

Código leído: `app/catalog/{service,router,schemas}.py` (`library` y `last_performed` ya existen; `read` devuelve `ExerciseFull` sin `used`, `routines` ni `summary`), `app/workouts/service.py::last_time`, `app/progress/records.py` (`heavier`, `local_date`, regla de empate), `app/models.py`, `tests/test_exc.py`.

## Decisiones locales de este plan

1. `GET /exercises/{id}` responde con un modelo nuevo `ExerciseDetail` (`ExerciseFull` + `used`, `routines`, `summary`). `POST`, `PUT` y `restore` siguen con `ExerciseFull`.
2. `used`: para un ejercicio propio es verdadero si alguna fila de `routine_exercises` o `workout_session_exercises` lo referencia, sin filtrar borrados ni borrador (D08, igual que `is_referenced`). Para un ejercicio de catálogo solo se cuentan las filas del propio miembro (rutinas y sesiones suyas), para no filtrar uso ajeno; el contrato no lo precisa.
3. `routines`: número de rutinas del miembro con `deleted_at` nulo (activas o archivadas) que listan el ejercicio al menos una vez (`count distinct`).
4. `summary` sobre sesiones del miembro terminadas y no borradas, con series completadas: `sessions` (sesiones distintas), `sets` (series completadas). Nunca cuentan borradores ni series pendientes.
5. `last`: la sesión más reciente por `finished_at` (desempate por id) con serie completada; `sets` son las series completadas, en orden de posición, del primer ejercicio de la sesión que tenga alguna; `performed_at` es `finished_at`. Misma forma que `last-time`.
6. `best`: serie completada con carga mayor que cero, la más pesada; empate a más repeticiones y luego a la fecha más temprana (`records.heavier` sobre filas en orden de fecha). `date` es la fecha local (zona del miembro) del inicio de la sesión, como `progress/records`; `session_id` la sesión.
7. La biblioteca (`GET /exercises/library`) ya cumple el contrato; T04 solo añade el test de EXC-023 y corrige lo que el test descubra.
8. Importación de `progress.records` dentro de la función para evitar ciclos (`records` importa `catalog.service`).
9. Un test por caso, sin parametrizar, con los nombres exactos del propose, en `tests/test_exc.py`; las sesiones de los tests se insertan directamente en base de datos para fijar fechas, series pendientes y sesiones borradas.

## Impacto y regresión

Toca `app/catalog/{service,router,schemas}.py` y `tests/test_exc.py`. El OpenAPI cambia solo por el modelo de respuesta de la ficha. Regresión: suite completa (`test_rtn*`, `test_ses*`, `test_his*`, `test_prg*`, `test_migrations`).

## Phase library

Solo test. Parte de caso:

- EXC-023 (`test_the_library_lists_the_catalog_and_the_own_exercises`): miembro con Remo Pendlay (hecho el 9 dic 2026) y Press landmine archivado; otro miembro con Zancada rusa. La biblioteca por defecto lista catálogo + Remo Pendlay, ordenada por nombre sin distinguir mayúsculas, con `last_performed_at` en Remo Pendlay y sin grupo muscular ni equipamiento en los de catálogo; `source=mine` solo Remo Pendlay; `archived=true` solo Press landmine; `source=other` da 422 `invalid_request`. Nunca aparece Zancada rusa.

## Phase detail

`summary`, `used` y `routines` en `app/catalog/service.py`, `ExerciseDetail` en schemas y la ruta. Partes de caso:

- EXC-024 (`test_the_detail_summarizes_the_history_of_an_exercise`): Remo Pendlay en una rutina activa, sesión del 7 dic (60x8, 60x6), del 9 dic (62,5x5, 62,5x5 y una pendiente de 65) y una sesión borrada con 70x5. La ficha da `used` true, `routines` 1, `sessions` 2, `sets` 4, `last` = sesión del 9 dic con 62,5x5 dos veces, `best` = 62,5x5, fecha 2026-12-09 y el id de esa sesión.
- EXC-025 (`test_the_detail_of_an_exercise_never_performed_shows_nothing_not_zero`): ejercicio propio sin uso: `used` false, `routines` 0, `sessions` 0, `sets` 0, `last` y `best` null.
- EXC-026 (`test_the_detail_of_a_catalog_exercise_hides_muscle_group_and_equipment`): Press banca tras terminar una sesión con él: `custom` false, grupo y equipamiento null y resumen solo del miembro (otro miembro con sesión propia no suma).
