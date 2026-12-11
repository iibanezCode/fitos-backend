# T01 · Handle, perfil de comunidad y visibilidad con el flag público (fitos-backend)

## Auditoria y base

Plan de T01 de `14-community` en `fitos-backend`, sobre `develop` (cabeza Alembic `0013_weekly_session_target`). Casos COM-001 a COM-011 (requisitos COM-R01 y COM-R02) y contrato `community-api` (revision 28c6796, solo las rutas de handle y perfil propio). Decisiones aplicadas: D02, D06, D12, D13, D17, D19, D20, D29. Código leído: `app/models.py`, `app/config.py`, `app/errors.py`, `app/main.py`, `app/auth/deps.py`, `app/progress/{router,target}.py`, `app/seed_demo.py` (`reset`), `alembic/versions/0013_weekly_session_target.py`, `tests/{conftest,test_migrations,test_dem,test_bdy,test_acc_profile}.py`.

Fuera de alcance (otras tareas): amistades, bloqueos, reportes, notificaciones, `GET /community/profiles/{handle}`, `GET /community/profile/preview`, el límite de 60 por minuto por IP (`429 rate_limited`, T03), la purga (T06) y el resto de eventos de auditoría (`block_*`, `report_created`, T04/T05).

## Decisiones locales (no previstas en propose, contrato ni casos)

1. Orden de comprobaciones de `PUT /community/handle`: normalizar a minúsculas (sin recortar espacios), validar (`length`, luego `format`, luego `reserved`), mismo handle que el actual (200 sin cambios), `handle_change_too_soon`, `handle_taken`. Un cuerpo sin `handle` string da `422 invalid_request` (manejador global).
2. Un cambio es poner un handle distinto del actual cuando ya había uno; solo entonces se escribe `handle_changed_at`. `handle_available_from` es `handle_changed_at + 30 días` mientras sea posterior a ahora y `null` en otro caso; la comprobación permite el cambio cuando ahora >= ese instante (COM-004, mismo instante del día). Los instantes se devuelven en ISO 8601 UTC con `Z`.
3. El contrato no dice el nombre de campo de un valor de visibilidad inválido: se usa `visibility.<clave>` en `fields` (p. ej. `{field: 'visibility.streak', code: 'invalid_value'}`) y `bio` para la nota. Una clave de visibilidad desconocida, `visibility` no objeto o `bio` no string/null dan `422 invalid_request`.
4. Auditoría: un evento `visibility_changed` por petición que cambie al menos un valor (no uno por campo); guardar el mismo valor no escribe nada. Campos: `id`, `event`, `at` y `actor` (seudónimo aleatorio hex de la fila de perfil, generado al crearla). Sin handle, email ni nota; sin `member_id` en la tabla de eventos para que no sean trazables tras la purga.
5. `initials` es `null` si no hay nombre ni handle.
6. El flag es `settings.public_profile_enabled`, leído en cada petición (`FITOS_PUBLIC_PROFILE_ENABLED`, `false` salvo `true`/`1`/`yes`); los tests lo cambian con `monkeypatch`. Un `public` ya guardado no se rechaza al omitirlo; solo se comprueba en los valores recibidos.
7. El bio se recorta antes de contar los 160 caracteres y uno vacío o de solo espacios se guarda como `null` (contrato). Las aserciones van en COM-006 y COM-007.
8. `GET /community/profile` devuelve el valor de visibilidad almacenado sin cambios, también un `public` guardado cuando el flag pasa a apagado; que actúe como `friends` es de la proyección de otras personas (T03).
9. La fila de perfil se crea en la primera escritura (handle o `PUT /community/profile`, aunque el cuerpo esté vacío); las lecturas no la crean.

## Impacto y regresion

Cambian `app/models.py`, `app/config.py`, `app/main.py` (una línea de registro del router), `app/seed_demo.py` (solo el `delete` en `reset`, sin datos de seed) y `tests/test_dem.py` (`populate()` crea además una fila de perfil), nueva `app/community/`, nueva migración, `contracts/` y `contracts.lock`, `tests/test_migrations.py` (las dos aserciones de cabeza pasan a `0014`) y `tests/test_com.py`. Suite `default` completa; vigilar `tests/test_dem.py` (tabla con `member_id`), `tests/test_migrations.py` y `tests/test_auth_contract.py` (copia y lock de contratos). Un caso = un test sin parametrizar, con los nombres exactos de los puntos.

## Phase schema

`alembic/versions/0014_community_profile.py`, `revision = '0014_community_profile'`, `down_revision = '0013_weekly_session_target'`. Crea `community_profiles` (`id` Uuid PK, `member_id` Uuid FK `members.id` NOT NULL con índice único `uq_community_profiles_member`, `pseudonym` String(32) NOT NULL, `handle` String(30) nullable con índice único `uq_community_profiles_handle`, `handle_changed_at` DateTime tz nullable, `bio` String(160) nullable, `vis_display_name`, `vis_bio`, `vis_streak`, `vis_weekly_sessions` String(8) NOT NULL con default `private`, `created_at`, `updated_at`) y `community_audit_events` (`id`, `event` String(32), `at` DateTime tz, `actor` String(32)). Modelos `CommunityProfile` y `CommunityAuditEvent` en `app/models.py`.

Estado anterior y transformación: no existen las tablas; se crean vacías sin leer ni reescribir filas, de modo que cada miembro existente queda sin perfil (sin handle, todo privado). El downgrade borra ambas tablas (solo desarrollo).

Test con datos existentes `tests.test_migrations::test_community_profile_migration_keeps_existing_data`: base SQLite temporal, subir a `0013_weekly_session_target`, insertar con SQL un miembro, sesión y rutina, subir a `head`, comprobar una sola cabeza `0014_community_profile` con `down_revision` `0013_weekly_session_target`, que las filas previas son idénticas, que las tablas nuevas existen y están vacías, que el índice del handle es único, y que bajar a `0013` y volver a subir conserva las filas. Las dos aserciones previas de cabeza `0013` se actualizan a `0014`.

## Phase seed_reset

`app/seed_demo.py::reset` añade `delete(CommunityProfile).where(CommunityProfile.member_id.in_(ids))` antes de borrar los miembros (cambio mínimo; no se amplía el seed con datos). Cubre `tests/test_dem.py::test_reset_covers_every_table_with_a_member_id` (existente, busca el texto) y se amplía `populate()` en `tests/test_dem.py` con una fila `CommunityProfile` para que los tests de reset existentes (`test_reset_removes_only_the_demo_data`) ejecuten el borrado real frente a la FK.

## Phase community_api

`app/community/service.py`: `normalize/validate_handle`, `get_profile` (sin crear fila), `ensure_profile`, `set_handle`, `save_profile`, `initials`, `serialize` (forma `{handle, display_name, initials, bio, visibility, handle_changed_at, handle_available_from, public_profile_enabled}`). `app/community/schemas.py`: modelos de respuesta. `app/community/router.py`: `APIRouter(prefix='/api/community', tags=['community'], dependencies=[Depends(csrf_dependency)])` con `GET /profile`, `PUT /profile`, `PUT /handle`, todas con `current_member` (401 sin sesión). `app/config.py` añade `flag_from_env` y `public_profile_enabled`. `app/main.py` registra el router al final, un bloque mínimo. La unicidad concurrente se protege con el índice único (`IntegrityError` -> `409 handle_taken`). Todos los errores usan `ApiError`.

## Phase contract

Copiar `contracts/community-api.md` desde `fitos-docs` en `28c6796ee135c001aa48accce7aa4f9d0f0a5f2a` sin editar (sha256 `bb8153f43643424313b72f8183c371684d568ab0875ef1530efa5a1894d719f0`) y añadir la entrada a `contracts.lock`; `tests/test_auth_contract.py::test_contract_copies_match_the_lock` lo verifica sin cambios. Punto de contrato COM-006: solo se crea el test de backend (el consumidor web llega en otra tarea). Una aserción en `tests/test_com.py` comprueba que OpenAPI describe `/api/community/profile` y `/api/community/handle`.

## Phase com_tests

`tests/test_com.py`, classname `tests.test_com`, un test sin parametrizar por caso con el nombre exacto de cada punto. COM-001 `Ana_Fit-9` da 200 `ana_fit-9`, `handle_changed_at` null y lectura posterior igual. COM-002 recorre `ab`, 31 caracteres, `1ana`, `ana.fit`, `_ana`, `admin` y comprueba código y handle sin cambios. COM-003 con dos miembros: `ANA` da 409 y el primero conserva `ana`. COM-004 con `fake_clock` (01-01, 01-05, 01-20, 02-04; se vuelve a iniciar sesión porque la sesión dura 30 días): 429 con `available_from` 2026-02-04 y luego 200. COM-005 valores por defecto, `bio` null, `public_profile_enabled` false, `handle_available_from` null. COM-006 guarda bio y visibilidad y relee; además un bio con espacios se guarda recortado y uno de solo espacios queda `null`. COM-007 bio de 161 y `everyone` inválido para `streak`: 422 con los dos campos y nada guardado; bio de 160 se guarda y uno de 160 más espacios laterales también. COM-008 con `monkeypatch` de `settings.public_profile_enabled` falso y verdadero, y además comprueba el parseo del entorno con la función `flag_from_env(value)` de `app/config.py` (None y `false` dan falso; `true`, `1`, `yes` dan verdadero). COM-009 flag off 422 `public_profile_disabled` sin cambios; flag on 200 con `public`. COM-010 cambio a `friends` y guardado repetido: exactamente un evento `visibility_changed` con `at` y `actor`, sin handle, email ni nota. COM-011 cuatro miembros (MJ, A, Z, Á) y comprobación de que no hay rutas de foto (no existe ninguna ruta `/api/community` con `avatar`/`photo`).
