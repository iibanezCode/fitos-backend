# T01 · Ciclo de vida de rutinas (fitos-backend)

## Auditoría y base

Plan de T01 de `05-routine-lifecycle` sobre `fitos-backend` `develop` en `42ccc7c889feb60cb0bea369f731f02d8ba3489b`, con la propose congelada en `fitos-docs` `58d57a5fdea20feeed01cc1b65e01b4d7a5cb3b2`. Contratos fijados en `9835081ab548561fa87078dcec6f3a7a4dd115ea`: `routines-api` (sha256 `a85c1340d6694a7626ae08b19b527c3d950cd5f3534b6f3c33e8f0bbcaddc973`) y `session-api` (`2d395362478965cacdd460994574f1def121b78cafb93834e49b3b0bee93cbde`). La tarea no tiene dependencias; la web T01 consume la API pero no bloquea este plan. Casos: RTN-008 (modificado) y RTN-011 a RTN-016.

Código leído en la base: `app/models.py` (`Routine` sin columnas de ciclo de vida; `WorkoutSession.routine_id` NOT NULL con FK y `routine_name` copiado), `app/routines/{router,service,schemas,snapshot}.py`, `app/workouts/{router,service}.py`, `app/errors.py` (`ApiError(status, code, **extra)` produce `{error: {code}}`), `alembic/versions/0010_targets.py` (cabeza actual) y `0002_profile.py` (estilo `op.add_column`/`drop_column`), `tests/test_rtn.py`, `tests/test_ses.py`, `tests/test_rtn_openapi.py`, `tests/test_migrations.py`, `tests/test_auth_contract.py`, `tests/conftest.py`. `history` y `progress` leen solo `routine_name` del `WorkoutSession` y no hacen join con `Routine`; la IA no lista rutinas (solo propone `create_routine` y extrae nombres de sesiones), de modo que el requisito «no se ofrecen al asistente» ya se cumple y no requiere cambios.

## Decisiones de alcance (acordadas con Igor; no se reabren)

Eliminar es borrado lógico con `routines.deleted_at`; las sesiones conservan `routine_id` y `routine_name`. Se puede eliminar una rutina activa o archivada y no hay restauración de lo eliminado. Archivada es solo lectura: `PUT /routines/{id}` y `POST /sessions/draft` dan 409 `routine_archived`, y `GET` da 200 con `archived: true`. Duplicar crea «Nombre (copia)» recortado a 255 caracteres, activa, sin unicidad de nombres, también desde una archivada. Archivar y restaurar son idempotentes (200). Archivar o eliminar con borrador activo está permitido y el borrador se puede guardar y terminar. El listado devuelve solo activas, y `?archived=true` las archivadas; las eliminadas dan 404 en todo, igual que las de otro miembro.

## Suposiciones de este plan (a confirmar en la revisión)

1. Recorte del nombre duplicado: se recorta el nombre original a `255 - len(' (copia)')` caracteres para que el sufijo se conserve y el resultado nunca pase de 255. El contrato dice «the name is cut to 255 characters» sin precisar si el sufijo sobrevive.
2. Precedencia en `POST /sessions/draft`: 404 (ajena o eliminada), luego 409 `routine_archived`, luego 409 `draft_exists`. Los contratos no fijan el orden cuando coinciden archivada y borrador existente.
3. `?archived=` se tipa como `bool` de FastAPI; un valor no booleano da 422 `invalid_request`. Ausente equivale a `false`.
4. `archived_at` se fija solo si estaba vacío (archivar de nuevo no mueve la fecha) y se pone a `NULL` al restaurar.
5. Un `PUT` con cuerpo inválido sobre una rutina archivada o ajena sigue dando 422 antes que 409 o 404, porque FastAPI valida el cuerpo antes de entrar en el manejador (comportamiento actual).
6. No se indexa `deleted_at` ni `archived_at`: el listado ya filtra por `member_id` indexado y los volúmenes por miembro son pequeños.

## Impacto y dependencias

Migración `0011_routine_lifecycle` (sigue a `0010_targets`), modelo `Routine`, servicio y router de rutinas, esquema de respuesta (`archived`), guarda en `workouts.service.start`, copias de los dos contratos y `contracts.lock`, y pruebas. No cambian `history`, `progress`, `ai`, `snapshot.start_from_routine` ni los modelos de sesión. El `snapshot.start_from_routine` no comprueba el estado a propósito: la guarda vive en `workouts.service.start`, y las pruebas lo siguen usando para fabricar sesiones.

`review_depends_on`: `schema` es independiente. `routines_api` depende de `schema` (usa las columnas). `session_guard` depende de `schema` y `routines_api` (reutiliza `owned` filtrado y el estado archivado). `contract` depende de `routines_api` y `session_guard` porque describe su superficie. `lifecycle_tests` depende de `routines_api` y `session_guard`; una prueba nueva no altera código de producción, por eso no depende de `contract`.

## Regresión y verificación

Ejecutar la suite `default` (`python -m pytest --junitxml=artifacts/backend-tests.xml`). Vigilar `tests/test_rtn.py`, `tests/test_ses.py`, `tests/test_his.py`, `tests/test_progress.py`, `tests/test_migrations.py`, `tests/test_rtn_openapi.py`, `tests/test_auth_contract.py` y `tests/test_ai_*` (la IA no debe cambiar). Los siete enlaces de `verification_parts` deben aparecer literalmente en el JUnit con ese classname y name. La respuesta de `GET/POST/PUT /routines` gana el campo `archived`; el test existente que compara `GET` con la respuesta de creación sigue válido.

## Phase schema

Crear `alembic/versions/0011_routine_lifecycle.py` con `revision = '0011_routine_lifecycle'`, `down_revision = '0010_targets'`. `upgrade` hace `op.add_column('routines', sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True))` y lo mismo con `deleted_at`; `downgrade` las elimina con `op.drop_column`, como `0002_profile.py`. En `app/models.py`, `Routine` añade `archived_at` y `deleted_at` como `Mapped[object | None]` con `DateTime(timezone=True)`, igual que `WorkoutSession.deleted_at`.

Estado anterior y transformación: pueden existir rutinas con ejercicios y sesiones terminadas o borrador; no se reescribe ninguna fila, todas quedan activas (columnas `NULL`). El downgrade pierde el estado archivada/eliminada y es solo para desarrollo.

Test con datos existentes, `tests.test_migrations::test_routine_lifecycle_migration_keeps_existing_routines`: con una base SQLite temporal, subir a `0010_targets`, insertar con SQL un miembro, ejercicio, rutina, `routine_exercises`, una sesión terminada con su `routine_name` y un borrador; subir a `head`; comprobar que todas las filas son idénticas, que `archived_at` y `deleted_at` existen y son `NULL`, que las sesiones siguen apuntando a la rutina, y que bajar a `0010_targets` y volver a subir conserva las filas y devuelve las columnas.

## Phase routines_api

`app/routines/service.py`:
- `owned(db, member, routine_id)` añade `Routine.deleted_at.is_(None)`; se mantiene el 404 `not_found` para ajena o eliminada. Es la única puerta de acceso, de modo que GET, PUT, duplicar, archivar, restaurar, eliminar y el arranque de sesión heredan el 404.
- `editable(db, member, routine_id)`: llama a `owned` y lanza `ApiError(409, 'routine_archived')` si `archived_at` no es nulo. `PUT` pasa a usar `editable` en lugar de `owned`; `read` sigue usando `owned`.
- `detail` añade `archived=routine.archived_at is not None`.
- `duplicate(db, member, routine)`: nombre `routine.name[:255 - len(' (copia)')] + ' (copia)'`, mismas `notes`, una `Routine` nueva (activa), y copia de `routine_exercises` en orden con las mismas `position`, `exercise_id`, `target_sets`, `target_reps` y `notes`; `commit` y devuelve `detail`.
- `archive` fija `archived_at = clock.now()` si estaba vacío; `restore` lo pone a `None`; ambos hacen `commit` y devuelven `detail`, sin error si ya estaba en ese estado.
- `delete(db, member, routine)` fija `deleted_at = clock.now()` y hace `commit`. No toca ejercicios, sesiones ni borrador.
- `list_routines(db, member, archived=False)` filtra `member_id`, `deleted_at IS NULL` y `archived_at IS NOT NULL` o `IS NULL` según el parámetro; el orden, `last_performed` y los recuentos no cambian, de modo que restaurar recupera la fecha de última vez.

`app/routines/schemas.py`: `RoutineResponse` añade `archived: bool`. `app/routines/router.py`: `GET /routines` recibe `archived: bool = False`; `POST /routines/{routine_id}/duplicate` (201, `RoutineResponse`), `POST /routines/{routine_id}/archive` (200), `POST /routines/{routine_id}/restore` (200) y `DELETE /routines/{routine_id}` (204, `Response(status_code=204)`), todos con `current_member`; `PUT` documenta el 409. El `csrf_dependency` del router cubre las nuevas rutas.

`tests/test_rtn.py` (RTN-008): ampliar `test_routines_are_ordered_by_last_performed_then_name` creando además una rutina archivada con una sesión más reciente y otra eliminada, para comprobar que el listado por defecto solo devuelve las cinco activas en el orden esperado. Añadir las rutas nuevas a la prueba de 401 sin sesión y mantener el resto sin cambios.

## Phase session_guard

En `app/workouts/service.py::start`: tras `owned` (que ya da 404 para eliminada o ajena) y antes de leer el borrador, `if routine.archived_at is not None: raise ApiError(409, 'routine_archived')`. Se lanza antes de cualquier escritura, así no se crea borrador ni sesión. `save` (`PUT /sessions/draft`), `finish`, `discard` y la lectura no consultan la rutina, por lo que un borrador previo sigue legible, guardable y terminable aunque la rutina se archive o elimine. En `app/workouts/router.py` se documenta el 409 `routine_archived` en `responses`. `tests/test_ses.py` se ejecuta como regresión, sin cambios.

## Phase contract

Copiar a `contracts/` los dos ficheros desde `fitos-docs` en `9835081ab548561fa87078dcec6f3a7a4dd115ea` sin editarlos, y actualizar en `contracts.lock` las entradas `routines-api.md` y `session-api.md` a esa revisión con sha256 `a85c1340d6694a7626ae08b19b527c3d950cd5f3534b6f3c33e8f0bbcaddc973` y `2d395362478965cacdd460994574f1def121b78cafb93834e49b3b0bee93cbde`. `tests/test_auth_contract.py::test_contract_copies_match_the_lock` lo verifica sin cambios. En `tests/test_rtn_openapi.py`, `test_openapi_describes_every_catalog_and_routine_route` hoy afirma que no existen delete/archive/duplicate; se sustituye por la aserción de las rutas nuevas: `delete` en `/api/routines/{routine_id}`, `post` en `/duplicate`, `/archive` y `/restore`, el parámetro `archived` del listado y los códigos 201/200/204/409. Es el único cambio de prueba existente que contradice el contrato nuevo.

## Phase lifecycle_tests

`tests/test_rtn_lifecycle.py` reutiliza `member_client`, `headers`, `body`, `create` de `tests/test_rtn.py`, `start`, `payload`, `save`, `completed_draft` y `other_member` de `tests/test_ses.py` y `snapshot` para fabricar sesiones terminadas. Todas las pruebas están en el módulo `tests.test_rtn_lifecycle`:

- `test_duplicating_copies_the_routine` (RTN-011): 201, nombre `<original> (copia)`, activa, mismas notas y ejercicios en orden; editar la copia no cambia la original; un nombre de 255 caracteres da una copia de 255; duplicar una archivada da una activa.
- `test_archiving_hides_a_routine_and_restoring_brings_it_back` (RTN-012): tras archivar aparece solo en `?archived=true`; archivar otra vez da 200; tras restaurar vuelve al listado con su `last_performed_at`; restaurar una activa da 200.
- `test_an_archived_routine_is_read_only` (RTN-013): `PUT` y `POST /sessions/draft` dan 409 `routine_archived` con la rutina intacta y sin borrador; `GET` da 200 con `archived: true`.
- `test_deleting_a_routine_keeps_the_finished_sessions` (RTN-014): 204; `GET`, `PUT`, duplicar, archivar, restaurar, eliminar y arrancar sesión dan 404; no está en ninguna lista; `GET /api/sessions` (history) y `/api/progress/week` conservan la sesión con su nombre.
- `test_a_draft_outlives_its_routine` (RTN-015): con borrador activo, archivar y eliminar están permitidos; el borrador se lee, guarda y termina creando la sesión con `routine_name`.
- `test_another_member_s_routine_cannot_be_changed` (RTN-016): duplicar, archivar, restaurar y eliminar una rutina ajena dan 404 y la rutina sigue sin cambios.

## Partes de verificación

| Caso | Aporte en T01 | Test |
| --- | --- | --- |
| RTN-008 | El listado por defecto excluye archivadas y eliminadas y conserva el orden | `tests.test_rtn::test_routines_are_ordered_by_last_performed_then_name` |
| RTN-011 | Duplicar | `tests.test_rtn_lifecycle::test_duplicating_copies_the_routine` |
| RTN-012 | Archivar y restaurar | `tests.test_rtn_lifecycle::test_archiving_hides_a_routine_and_restoring_brings_it_back` |
| RTN-013 | Solo lectura al archivar | `tests.test_rtn_lifecycle::test_an_archived_routine_is_read_only` |
| RTN-014 | Eliminar conserva sesiones | `tests.test_rtn_lifecycle::test_deleting_a_routine_keeps_the_finished_sessions` |
| RTN-015 | El borrador sobrevive | `tests.test_rtn_lifecycle::test_a_draft_outlives_its_routine` |
| RTN-016 | Aislamiento entre miembros | `tests.test_rtn_lifecycle::test_another_member_s_routine_cannot_be_changed` |
