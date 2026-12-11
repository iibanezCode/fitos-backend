# T03 · Borrar o archivar, restaurar y ejercicios archivados en rutinas y borradores (fitos-backend)

## Auditoría y base

Plan de T03 de `04-03-exercises-free-session` sobre `fitos-backend` `develop` con T01 y T02 integradas. Sin migración: el esquema (`exercises.member_id`, `archived_at`, `name_key`, índices parciales) ya existe. Casos: EXC-015 a EXC-021 (requisitos EXC-R04 y EXC-R02 para EXC-020). Decisiones aplicables: D04, D08, D09, D15, D22. Contrato congelado `exercises-api` (ya fijado en `contracts.lock` por T02) como fuente de verdad; `routines-api` y `session-api` solo se leen para las reglas de ejercicio archivado (`422 exercise_archived {exercise_ids}`). Ningún caso de esta tarea es punto de contrato compartido (todos son Backend Automated), así que no se vendoriza ni se edita ningún contrato.

Código leído: `app/catalog/{service,router,schemas}.py` (en `service.py`, `guard_only` devuelve 501 al dueño), `app/routines/service.py` (`save`, `delete_routine` es borrado lógico con `deleted_at`), `app/workouts/service.py` (`save` del borrador), `app/models.py` (únicas claves foráneas a `exercises.id`: `routine_exercises.exercise_id` y `workout_session_exercises.exercise_id`), `app/ai/action_proposals.py` (ya excluye archivados), `tests/test_exc.py`, `tests/conftest.py`.

## Decisiones locales de este plan

1. «Referenciado» (D08): existe alguna fila de `routine_exercises` o de `workout_session_exercises` con ese `exercise_id`, sin filtrar por rutina o sesión borrada ni por borrador. Como el borrado de rutinas y sesiones es lógico, las filas siguen ahí y cuentan.
2. `DELETE` sobre un ejercicio propio activo y sin referencias hace `DELETE` de la fila y devuelve `200 {outcome: "deleted", exercise: null}`. Si hay referencias, pone `archived_at` y `updated_at` y devuelve `200 {outcome: "archived", exercise}` con la serialización habitual (incluido `last_performed_at`). Sobre un ejercicio ya archivado devuelve `archived` sin tocar nada (nunca se borra de verdad un archivado, según contrato). Si el borrado choca con una clave foránea por una escritura concurrente (`IntegrityError`), se hace rollback y se archiva.
3. `POST /exercises/{id}/restore`: pone `archived_at` a `null` y devuelve `200 exercise`; repetirlo no es error. No hay conflicto de nombre posible porque la unicidad ya cuenta los archivados. Las guardas (404 ajeno o malformado, 409 `catalog_exercise`) se mantienen con el orden actual y `guard_only` desaparece.
4. Rutas: respuesta de `DELETE` con modelo `ExerciseDeleteResponse {outcome, exercise: ExerciseFull | null}`; el OpenAPI deja de declarar 501.
5. Ejercicio archivado en rutinas (`routines.service.save`): tras `unknown_exercise`, si algún id enviado es un ejercicio archivado que la rutina no lista ya (en `POST` es toda la lista), responde `422 exercise_archived {exercise_ids: [...]}` con los ids en orden de petición, sin duplicados. Un `PUT` que conserva un archivado que la rutina ya lista se acepta y lo conserva. Duplicar rutina e iniciar sesión desde rutina no cambian (el contrato los permite).
6. Ejercicio archivado en el borrador (`workouts.service.save`): misma regla, comparando con los ejercicios que el borrador guarda en ese momento; se comprueba antes del control de versión, como `unknown_exercise`.
7. Orden de errores en rutinas y borrador: `unknown_exercise` antes que `exercise_archived`.
8. Los tests de T02 que aserten `501` (`test_another_member_cannot_reach_a_custom_exercise`) se ajustan: se elimina la expectativa de 501 del dueño y queda solo lo ajeno (404). El comportamiento del dueño lo prueban los casos de T03.
9. Un test por caso, sin parametrizar, con los nombres exactos del propose, en `tests/test_exc.py`.

## Impacto y regresión

Toca `app/catalog/{service,router,schemas}.py`, `app/routines/service.py`, `app/workouts/service.py` y `tests/test_exc.py`. Regresión: suite completa (`test_rtn*.py`, `test_ses*.py`, `test_his*.py`, `test_ai_actions.py`, `test_migrations.py`). Sin cambios de datos persistidos más allá de las filas que escribe la API en el esquema ya migrado: `changes_data: false`; el borrado definitivo solo elimina filas sin ninguna referencia y su nombre queda libre.

## Phase delete_restore

Servicio `delete_exercise` y `restore_exercise` en `app/catalog/service.py` más `ExerciseDeleteResponse` y rutas. Partes de caso:

- EXC-015 (`test_an_unused_exercise_is_deleted_for_good`): ejercicio propio sin referencias; `DELETE` da 200 `deleted` con `exercise: null`, `GET` da 404, no sale en la biblioteca y el mismo nombre se puede volver a crear (201).
- EXC-016 (`test_a_used_exercise_is_archived_and_kept_where_it_is_used`): Remo Pendlay en una rutina activa y en una sesión terminada; `DELETE` da `archived` con `archived: true`, ni el selector ni la biblioteca por defecto lo listan, `archived=true` sí, y la rutina y el detalle de sesión lo conservan con su nombre y `archived: true`.
- EXC-017 (`test_a_deleted_routine_or_a_draft_also_makes_an_exercise_archive`): un ejercicio solo referenciado por una rutina borrada y otro solo por el borrador actual; ambos `DELETE` dan `archived` y el borrador sigue con su ejercicio.
- EXC-019 (`test_restoring_brings_the_exercise_back`): ejercicio archivado; dos `restore` seguidos dan 200 con `archived: false`, el selector lo lista, se edita y se añade a una rutina.
- EXC-020 (`test_an_archived_name_stays_reserved`): con Remo Pendlay archivado, crear de nuevo Remo Pendlay da 409 `duplicate_name` con `existing.archived: true`.
- EXC-021 (`test_a_custom_exercise_survives_deleting_its_routine`): ejercicio usado solo en una rutina; borrar la rutina lo deja en biblioteca y selector y sin archivar.

## Phase archived_rules

Comprobación en `app/routines/service.py::save` y `app/workouts/service.py::save`. Parte de caso:

- EXC-018 (`test_an_archived_exercise_cannot_be_added_but_is_kept_where_it_is`): ejercicio archivado que una rutina existente y el borrador actual ya tienen (se archiva tras usarlo); crear una rutina con él, añadirlo a otra rutina y añadirlo al borrador dan 422 `exercise_archived` con el id; guardar la rutina y el borrador que ya lo tienen, sin cambios, da 200 y lo conserva.
