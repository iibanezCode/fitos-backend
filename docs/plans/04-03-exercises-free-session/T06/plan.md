# T06 · Guardar una sesión terminada como rutina (fitos-backend)

## Auditoría y base

Plan de T06 de `04-03-exercises-free-session` sobre `fitos-backend` `develop` con T01 a T05 integradas. Casos RTN-020 a RTN-024 (requisito RTN-R04). Decisiones aplicables: D09, D15, D18, D19. Contrato fuente de verdad: `routines-api` (ruta `POST /sessions/{id}/routine`, sección «Routine from a session»). RTN-025 es de web y no entra aquí.

No hay migración ni cambio de datos persistidos (`changes_data: false`): solo se insertan filas en `routines` y `routine_exercises`, tablas existentes; no se modifica ningún dato previo ni esquema. Ninguna sesión se toca (el contrato exige sesión sin cambios).

RTN-020 es punto de contrato (Backend + Web) sobre `routines-api`: el helper sincroniza `contracts/routines-api.md` y `contracts.lock` al empezar la implementación; no se editan a mano. Se revisarán los tests que fijen la revisión antigua de `routines-api` (los que leen `contracts.lock`: `test_auth_contract` compara copia y lock, y los `test_rtn_openapi`).

Código leído: `app/routines/{router,service,schemas}.py`, `app/workouts/service.py` (`finish`, `ordered_exercises`, `ordered_sets`), `app/catalog/service.py` (`flags`), `app/models.py`, `tests/test_rtn.py`.

## Decisiones locales

1. La ruta se declara en el router de rutinas (`app/routines/router.py`, prefijo `/api`) como `POST /sessions/{session_id}/routine`; no toca `app/main.py` (el router ya está incluido) ni choca con `/sessions/draft...` (segmentos distintos, y `session_id` es UUID).
2. Cuerpo opcional `{name?}`: se acepta cuerpo ausente o `{}`. `name` ausente, null o en blanco tras recortar usa `routine_name` de la sesión, cortado a 255 si lo supera (el contrato lo admite solo cuando viene de la sesión). Un `name` enviado de más de 255 caracteres tras recortar responde `422 invalid_name` (RTN-021: 256 caracteres). Un `name` que no es cadena responde 422 de validación, como los demás cuerpos.
3. Sesión elegible: `member_id` igual al del miembro, `finished_at` no nulo y `deleted_at` nulo; cualquier otra (ajena, borrada, borrador, inexistente) responde `404 not_found` y no crea nada (RTN-023). La comprobación va antes de validar el nombre.
4. Ítems: un ítem por ejercicio de la sesión en orden de `position` (repetidos incluidos). `target_sets` = número de series completadas del ejercicio, mínimo 1 y máximo 20; `target_reps` = `reps` de la primera serie completada, acotado a 1..100 (si faltase, `target_reps` de la serie o 1; no ocurre con sesiones terminadas por `finish`, que exige reps >= 1); `notes` = nota del ejercicio de sesión cortada a 500; `notes` de la rutina `null`. Los límites inferiores y el relleno solo protegen filas históricas o sembradas anómalas.
5. Ejercicios archivados (después de la sesión) se aceptan: no se llama a `archived_ids`; la rutina creada conserva el ejercicio con la marca `archived` (regla D09 y contrato, sin hueco que registrar). Los ejercicios son los de la propia sesión del miembro, así que no se revalida el ámbito.
6. La rutina se crea activa (`archived_at` nulo, sin fecha de última realización porque ninguna sesión la enlaza); la sesión no cambia (`routine_id` queda como estaba). Repetir la petición crea otra rutina (D19). Respuesta `201` con el mismo `RoutineResponse` (`detail`).
7. Una sola transacción: la rutina y sus ítems se confirman juntos.
8. Un caso = un test sin parametrizar, nombres exactos de D15 en `tests/test_rtn.py` (classname `tests.test_rtn`). `tests/test_rtn_openapi.py` gana comprobación de la ruta nueva en OpenAPI (test extra no ligado a caso).

## Impacto y regresión

Toca `app/routines/{schemas,service,router}.py`, `tests/test_rtn.py`, `tests/test_rtn_openapi.py`, y `contracts.lock` y `contracts/routines-api.md` por el helper. El OpenAPI cambia solo por la ruta nueva. Regresión: suite completa, en particular `test_rtn*`, `test_auth_contract`, `test_ses*`, `test_his*`, `test_exc*`, `test_dem`, `test_migrations`; casos RTN-001 a RTN-019.

## Phase routine_from_session

Servicio `routine_from_session(db, member, session_id, name)` y ruta. Partes de caso:

- RTN-020 (`test_a_free_session_is_saved_as_a_routine`): sesión libre terminada «Pecho y espalda» con Press banca 80x5 dos veces, Remo con barra 60x8 y Remo Pendlay 50x10; `POST` sin nombre → 201, rutina activa «Pecho y espalda» con Press banca 2x5, Remo con barra 1x8 y Remo Pendlay 1x10 en orden; aparece en `GET /routines` con `last_performed_at` null; la sesión conserva `routine_id` null. Parte backend del punto de contrato.
- RTN-021 (`test_the_routine_name_can_be_chosen`): «Torso libre» → ese nombre; nombre en blanco → nombre de la sesión; 256 caracteres → 422 `invalid_name` sin rutina creada.
- RTN-022 (`test_a_repeated_exercise_keeps_its_items`): Press banca 80x5, Remo con barra 60x8, Press banca 70x8 dos veces → tres ítems: Press banca 1x5, Remo con barra 1x8, Press banca 2x8.
- RTN-023 (`test_only_the_own_finished_sessions_can_become_routines`): sesión de otro miembro, sesión borrada y borrador → 404 cada una, sin rutinas nuevas.
- RTN-024 (`test_an_archived_exercise_does_not_block_the_routine`): sesión con ejercicio propio archivado después → 201 y la rutina lo contiene con `archived: true`.
