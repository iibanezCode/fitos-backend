# T05 · Seed en lunes, miercoles y viernes y en la semana actual (fitos-backend)

## Auditoria y base

Plan de T05 de `08ab-progress-measures-records` sobre `fitos-backend` (adapta T04, ya integrado; `addresses: T04`). Origen: revision de proposal 4620cbc, decision D16. Casos: DEM-005 (modificado por la review) y DEM-010; requisito DEM-R03. Codigo leido: `app/seed_demo.py` (`SESSION_DAYS`, `seed_history`, `seed_progress`, `reset`), `tests/test_dem.py`, plan de T04 y `app/progress/{streak,service}.py`. Fuera de alcance: fitos-web y cualquier otro modulo.

## Suposiciones

1. `SESSION_DAYS` pasa de (1,3,5) a (0,2,4): lunes, miercoles y viernes, un dia por rutina activa en el orden de siempre (Empuje, Tiron, Pierna).
2. `seed_history` recorre semanas k = 0..12. Las k=0..11 son las 12 completas (lunes `monday - 7*(12-k)`) con 3 sesiones cada una (36). La k=12 es la semana actual (lunes `monday`): solo se crean las sesiones cuyo dia local es estrictamente anterior a `today`. Un jueves hay 2 (lunes y miercoles); un lunes, 0. Ninguna sesion futura ni del propio dia.
3. Los pesos siguen `base + paso*k` con k=12 para la semana actual: continua la progresion de su rutina. El test del lift principal compara k=11 con k=0, que no cambia. Las horas (18:30+) y `finished_at` usan la misma formula; al ser dias anteriores a hoy, terminan antes del reloj.
4. Con el reloj fijo de los tests (jueves 2026-01-01 Madrid, lunes 2025-12-29) la semana actual tiene 2 sesiones (29 y 31 dic) y el total terminado pasa de 36 a 38. `test_reset_removes_only_the_demo_data` (DEM-008) cuenta 38; `/api/progress/week` debe dar sessions == 2 y volumen igual a la suma de las series completadas de esas sesiones.
5. Objetivo y mediciones sin cambios; con objetivo 3 la racha sigue en 12 semanas (la semana actual no cuenta, D10). El objetivo sigue anclado al lunes de la primera semana sembrada.
6. Persistencia: solo filas demo bajo `FITOS_ALLOW_DEMO_SEED`; sin esquema ni migracion (`changes_data: false`). Limitacion declarada y sin cambios: un miembro demo ya sembrado necesita `--reset` para tener las sesiones nuevas.

## Impacto y regresion

Solo `app/seed_demo.py` y `tests/test_dem.py`. Suite `default` completa; vigilar DEM-004, 006, 007 (idempotencia/dump), 008 (conteo 38) y 009. Un caso = un test sin parametrizar; se mantienen los nombres existentes.

## Phase weekday_schedule

Cambia `SESSION_DAYS`, extiende el bucle de `seed_history` a la semana actual con el filtro `day < today` y actualiza el docstring. Test DEM-005 `test_the_demo_member_has_twelve_weeks_of_finished_sessions`: agrupa por semana lunes-domingo local; las 12 completas tienen exactamente 3 en lunes, miercoles y viernes (weekday 0,2,4); la semana actual contiene exactamente las sesiones de esos dias anteriores a hoy (2 con el reloj fijo, 29 y 31 dic); ninguna con fecha local >= hoy; total 38 (36+2); peso del lift principal ultima completa > primera por rutina; `/api/progress/week` coincide con las sesiones de la semana actual; mismas sesiones tras `--reset`. Se actualiza el conteo de DEM-008 a 38.

## Phase streak_stays

Test DEM-010 `test_the_demo_member_has_measurements_and_a_streak`: se endurece la racha a `current_weeks == 12` (en lugar de >= 4) para probar que la semana actual no cuenta con objetivo 3, manteniendo el resto de aserciones.
