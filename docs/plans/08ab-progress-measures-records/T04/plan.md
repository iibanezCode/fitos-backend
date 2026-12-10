# T04 · Seed demo con mediciones, objetivo y racha (fitos-backend)

## Auditoría y base

Plan de T04 de `08ab-progress-measures-records` sobre `fitos-backend` `develop` (`a412bf3`, con T01 mediciones y T02 objetivo/racha integrados). Casos: DEM-005 (modificado) y DEM-010 (nuevo); requisito DEM-R03 (modificado). DEM-R04 queda fuera de esta tarea. Decisión aplicable: D07 (seed con ~12 semanas de peso y cintura, objetivo 3 y sesiones alineadas a semanas lunes-domingo); D15 (classname `tests.test_dem`, nombres exactos). Fuera de alcance: `app/progress/`, `app/workouts/` y fitos-web (T03 corre en paralelo); no se depende de los endpoints de récords.

Código leído: `app/seed_demo.py` (`seed`, `seed_history`, `reset`), `tests/test_dem.py`, `app/models.py` (`BodyMeasurement`, `WeeklySessionTarget`), `app/progress/{body,measurements,target,streak,service}.py` y `contracts/progress-api.md`.

## Suposiciones del plan

1. Hoy es la fecha local del miembro (la que ya calcula `seed`). `monday = today - today.weekday()`. Las semanas sembradas son las 12 con lunes `monday - 7*(12-k)`, k = 0..11; cada una recibe 3 sesiones en lunes+1, +3 y +5 (martes, jueves, sábado: los `SESSION_DAYS` actuales), una por rutina activa. Todas caen antes del lunes actual, por lo que no hay futuras.
2. La semana actual NO recibe sesiones sembradas. Razón: DEM-005 dice "36 en total" y `test_reset_removes_only_the_demo_data` (DEM-008) cuenta 36 sesiones terminadas; añadir sesiones actuales lo rompería, y la racha no cuenta la semana actual (D10). La cláusula "la semana actual solo con sesiones antes de hoy" se cumple (vacío) y el test lo comprueba. Se informa como decisión menor.
3. Pesos: sin cambios (`base + paso * k`), crecientes por semana, así que el lift principal de la última semana completa (k=11) supera al de la primera (k=0). Determinista: solo depende de `today`.
4. Mediciones: una cada 2 días durante 84 días terminando hoy (42 filas, fechas `today-82 ... today` en pasos de 2 (-82 + 2*41 = 0), la última es hoy y nunca posterior). Peso con tendencia lineal 84.0 -> 79.5 kg más ruido determinista tomado de una tabla fija de 8 valores (±0.3 kg) cuantizada a 0.1. Cintura en las de índice par (21 filas) con tendencia 92.0 -> 87.5 cm y ruido de otra tabla fija. Notas sin usar salvo en la primera (texto en español, <=200). Sin aleatoriedad. Se crean con el modelo `BodyMeasurement` (no por HTTP), dentro de los límites D11. Con >=3 mediciones por ventana de 7 días hay tendencia y `waist_chart` es true.
5. Objetivo: una fila `WeeklySessionTarget(effective_from=lunes de la primera semana sembrada, sessions_per_week=3)`; con 12 semanas de 3 sesiones la racha actual es 12 (>= 4) y la mejor 12, calculada por los servicios reales de T02.
6. `reset` ya borra `BodyMeasurement` y `WeeklySessionTarget` (T01/T02); se verifica con `test_reset_covers_every_table_with_a_member_id` y se amplía `test_reset_removes_only_the_demo_data` para comprobar que mediciones y objetivo demo se borran. La idempotencia del mismo día no cambia (el seed no hace nada si el miembro existe; un miembro demo anterior sin estas filas requiere `--reset`, limitación ya documentada).
7. Cambios de datos persistidos: solo escribe filas demo, protegido por `FITOS_ALLOW_DEMO_SEED`; sin migración ni esquema. `changes_data: false`.

## Impacto y dependencias

Solo `app/seed_demo.py` y `tests/test_dem.py`. `review_depends_on`: `calendar_weeks` independiente; `measurements_and_target` depende de ella porque el objetivo se ancla al lunes de la primera semana sembrada (mismo cálculo de semanas).

## Regresión y verificación

Suite `default` completa. Vigilar DEM-004 (rutinas, `created_at` hoy-90), DEM-006 (nutrición 28 días), DEM-007 (idempotencia, `dump` de todas las tablas: incluye las nuevas), DEM-008 (36 sesiones terminadas, reset). El reloj fijo `late()` se mantiene (31-dic-2025 23:30 UTC = jueves 1-ene-2026 en Madrid; lunes 29-dic).

## Phase calendar_weeks

`seed_history` recorre `week` 0..11 y calcula `day = monday - 7*(HISTORY_WEEKS-week) + SESSION_DAYS[slot]` en lugar de bloques relativos a hoy; el resto (snapshot, pesos, horas, `finished_at`) igual. Docstring actualizado. Test `test_the_demo_member_has_twelve_weeks_of_finished_sessions` (DEM-005) actualizado: agrupa por semana lunes-domingo local, exige que cada una de las 12 semanas completas anteriores a la actual tenga exactamente 3, el total sea 36, ninguna fecha local >= hoy (futura) ni en la semana actual (las de la semana actual serían solo anteriores a hoy), peso del lift principal de la última semana completa > primera por rutina, y mismas sesiones tras `--reset` el mismo día. Se conserva la comprobación de `/api/progress/week` (0 sesiones esta semana) con el nombre existente.

## Phase measurements_and_target

Nueva función `seed_progress(db, member, today)` llamada desde `seed` tras el historial: inserta las 42 mediciones y el objetivo. Constantes `MEASUREMENT_DAYS = 83` (offsets -82..0), `MEASUREMENT_STEP = 2`, tablas de ruido. Nuevo test `test_the_demo_member_has_measurements_and_a_streak` (DEM-010): con `late()`, seed y login; `GET /api/progress/body` da `count >= 30`, `trend` no nulo, `waist_chart` true, `change_kg < 0`, `latest.date == hoy`; `GET /api/measurements` muestra >= 30 mediciones con cintura en >= 10, todas dentro de 90 días y no posteriores a hoy; `GET /api/training/target` da 3 (que es también el valor por defecto, así que además se comprueba por base de datos que existe exactamente una fila `WeeklySessionTarget` del miembro con `effective_from` = lunes de la primera semana sembrada y `sessions_per_week` 3, para probar que se sembró) y `GET /api/progress/training` `streak.current_weeks >= 4` y `target.sessions_per_week == 3`; tras `--reset` las mediciones son idénticas (determinismo). `populate()` de `tests/test_dem.py` gana una `BodyMeasurement` y un `WeeklySessionTarget` por miembro, incluidas en la lista `rows` de refs que devuelve (así `snapshot` del miembro ordinario y la comprobación `db.get(m, i) is None` de los miembros demo las cubren), para que `test_reset_removes_only_the_demo_data` pruebe de verdad que `reset` borra ambas tablas demo y respeta las del miembro ordinario; además añade conteos de mediciones (42) y objetivo (1) del miembro nuevo.
