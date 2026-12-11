# T07 · Fijar community-api tras la corrección de invalid_handle (fitos-backend)

## Auditoria y base

Plan de T07 de `14-community` en `fitos-backend`, tarea que adapta (`addresses`) T01, ya implementada y no reabierta (§4.7.4). Base `3a37a51` (develop, cabeza Alembic `0020_reports`). Casos COM-001 a COM-011 y contrato `community-api` en la revisión `b7232ea` (sha256 `f5af0f94...`), que corrige el cuerpo de `422 invalid_handle` a `{error:{code:"invalid_handle", reason}}` con `reason` en `length`, `format` o `reserved` (decisión D33 c y hallazgo `fitos-backend-T01-Fc55fc8d`, decidido `adapt`). Código leído: `app/community/service.py` (líneas 32 a 36 ya lanzan `ApiError(422,'invalid_handle', reason=...)`), `contracts/community-api.md` y `contracts.lock` (ya en `b7232ea`, idénticos al contrato de `fitos-docs`), `tests/test_com.py` (COM-002 ya compara el cuerpo completo) y `tests/test_auth_contract.py`.

Hallazgo de auditoría: en la base el comportamiento y la copia del contrato ya coinciden con la revisión corregida (la fijación llegó con refrescos de tareas posteriores). T07 por tanto no introduce migración ni cambio de datos: confirma la fijación y la verificación de los once casos contra ella. Si el implementador encuentra una divergencia real entre copia, lock y contrato, la corrige copiando el contrato sin editar y actualizando solo la entrada del lock.

## Decisiones locales

1. Sin migración: no hay datos persistidos nuevos (`changes_data: false` en ambas fases); cabeza `0020_reports` intacta.
2. No se reescriben tests existentes: los nombres de D13 son los de T01 y cada caso sigue siendo un test sin parametrizar; T07 enlaza esos mismos tests.
3. Si no hay diferencia de código que hacer, el commit de implementación se limita a lo estrictamente necesario; no se amplía alcance.

## Impacto y regresion

Se leen `contracts/community-api.md`, `contracts.lock` y `tests/test_com.py`; solo cambiarían si hubiera divergencia. Suite `default` completa (SQLite); vigilar `tests/test_auth_contract.py::test_contract_copies_match_the_lock`, `tests/test_com.py` y `tests/test_migrations.py` (una sola cabeza). Sin migración no se necesita PostgreSQL efímero, y `app/seed_demo.py` no cambia (ninguna tabla nueva con `member_id`).

## Phase contract_pin

Comprobar que `contracts/community-api.md` es idéntico al de `fitos-docs` en `b7232ea4ce8cbaa01fe524c0de6c1bfadca58f94` (sha256 `f5af0f9429e409bc318c94137a99de3ec066818693aa276ed223e81909df5765`) y que `contracts.lock` lo fija con esa revisión y hash. `tests/test_auth_contract.py::test_contract_copies_match_the_lock` lo verifica de forma automática.

## Phase com_tests

Los tests de `tests/test_com.py` con classname `tests.test_com` y los nombres exactos de T01 cubren cada caso, sin cambios de nombre. COM-001 handle en minúsculas; COM-002 cuerpo exacto `{error:{code:'invalid_handle', reason}}` para `ab`, 31 caracteres (`length`), `1ana`, `ana.fit`, `_ana` (`format`) y `admin` (`reserved`) con el handle sin cambiar, que es el punto afectado por la corrección; COM-003 unicidad sin distinguir mayúsculas; COM-004 cambio cada 30 días; COM-005 todo privado por defecto; COM-006 perfil y visibilidad guardados; COM-007 perfil inválido; COM-008 flag apagado por defecto; COM-009 `public` exige el flag; COM-010 auditoría del cambio de visibilidad; COM-011 avatar de iniciales. Cada parte de verificación de COM-001 a COM-011 enlaza su test; los tests que T02 a T06 extendieron mantienen su nombre.
