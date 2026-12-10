# T01 · Semilla demo: comando, guarda, miembro y reset (fitos-backend)

## Auditoría y base

Plan de T01 de `demo-seed` sobre `fitos-backend` `develop` en `e4e99d5df02464fce3549022839c96288047d1f1`. Casos: DEM-001, DEM-002, DEM-003, DEM-007, DEM-008 y requisitos DEM-R01, DEM-R02 y DEM-R04. Decisiones D01 a D12 de `propose/demo-seed/decisions.md`; no se reabre ninguna. No hay contratos nuevos ni migración ni cambio de esquema (D02).

Código leído: `app/models.py` (todas las tablas con `member_id` y sus hijas), `app/security/passwords.py` (`hash_password`, argon2id), `app/auth/sessions.py` (`POST /api/auth/login`), `app/auth/deps.py` (`/me` informa `onboarded` como `display_name is not None`), `app/db.py` (`SessionLocal`), `app/config.py`, `tests/conftest.py` (fixtures `engine`, `client_factory`, `seeded`, `fake_clock`) y `tests/test_auth_session.py` como estilo de pruebas de login.

## Decisiones de este plan

1. Credenciales fijas, como constantes reutilizables en `app/seed_demo.py`: `DEMO_DOMAIN = 'demo.fitos.local'`, `DEMO_EMAIL = 'demo@demo.fitos.local'`, `DEMO_PASSWORD = 'FitOS-Demo-2026!'` (16 caracteres; valor indicado por el coordinador y documentado por infra T01), `DEMO_DISPLAY_NAME = 'Álex Demo'` y `ALLOW_ENV_VAR = 'FITOS_ALLOW_DEMO_SEED'`. La contraseña se guarda con `app.security.passwords.hash_password`.
2. Guarda: solo el valor exacto `true` de `FITOS_ALLOW_DEMO_SEED` permite ejecutar (D05: "`true`"). Cualquier otro valor, vacío o ausente: mensaje a stderr que nombra la variable, retorno 2, y se sale antes de abrir la base de datos, así que no se crea, cambia ni borra nada, tampoco con `--reset`.
3. Idempotencia (D10): si existe el miembro `DEMO_EMAIL`, el comando no hace nada y devuelve 0 (mismo id, mismas filas). Una repetición otro día requiere `--reset`. Los bloques de datos solo se invocan al crear el miembro.
4. Reset: borra todos los miembros cuyo email termine en `@demo.fitos.local` y todo lo que poseen, en orden hijo a padre con sentencias explícitas (no se depende de `ON DELETE CASCADE`, que SQLite no aplica en las pruebas): `ai_actions`, `ai_messages`, `ai_conversations`, `nutrition_entries`, `nutrition_meals`, `nutrition_targets`, `nutrition_recipe_ingredients`, `nutrition_recipes`, `nutrition_foods`, `workout_session_sets`, `workout_session_exercises`, `workout_sessions`, `routine_exercises`, `routines`, `email_tokens`, `sessions`, `members`. Nunca se toca `exercises`. El filtro es por conjunto de ids de miembros demo, nunca por tabla completa. `ai_expiry_audit` no guarda `member_id`, por lo que no se puede atribuir a un miembro y no se toca (fuera de alcance). Si en el futuro se añaden tablas con `member_id`, esta lista debe ampliarse: se deja un comentario en el código.
5. Estructura extensible para T02: `main(argv=None, session_factory=None) -> int` (testable en proceso, con `if __name__ == '__main__': sys.exit(main())`), `seed(db, today)` que crea el miembro y llama en orden a `seed_routines(db, member, today)`, `seed_history(db, member, today)` y `seed_nutrition(db, member, today)`, tres funciones de T01 que no hacen nada y que T02 rellena. `today` es la fecha local de la ejecución (`clock.now().date()`), para que T02 calcule fechas relativas. `reset(db)` es una función aparte. Todo en una única transacción y `commit` al final; ante error se hace rollback.
6. Miembro: `email_verified_at = clock.now()`, `display_name = DEMO_DISPLAY_NAME` (por eso `/me` da `onboarded: true`), zona `Europe/Madrid`, unidades `kg`, tema por defecto, sin perfil de onboarding (D03).
7. Sin IA ni conversaciones (D04). Idioma español en nombre visible.

## Impacto y dependencias

Solo se crea `app/seed_demo.py` y `tests/test_dem.py` (ambos en los `paths` de las dos fases). No se cambia ningún otro módulo de producción. T02 (que depende de esta tarea) rellena los tres bloques y extiende `tests/test_dem.py`; los nombres de test de este plan siguen D12 (`classname` `tests.test_dem`, `name` `test_<título en snake case>`).

`review_depends_on`: `seed_module` es independiente; `reset` depende de `seed_module` porque comparte el módulo y usa sus constantes y la guarda.

## Regresión y verificación

Suite `default` (`python -m pytest --junitxml=artifacts/backend-tests.xml`). Vigilar toda la suite existente: no cambia código de producción, por lo que debe quedar idéntica. Los cinco enlaces de `verification_parts` deben aparecer literalmente en el JUnit. No hay datos persistidos modificados por una migración: el comando escribe solo cuando se invoca explícitamente con la guarda abierta; por eso ambas fases declaran `changes_data: false`. La escritura y el borrado sobre datos existentes se prueban con DEM-007 y DEM-008, que parten de bases que ya contienen miembros y datos ordinarios.

## Phase seed_module

`app/seed_demo.py` con las constantes de la decisión 1, `allowed(environ)`, `seed`, `seed_routines`, `seed_history`, `seed_nutrition` (vacías, con docstring que dice que las rellena T02) y `main`. `main` lee `argparse` con `--reset`; comprueba la guarda con `os.environ`; si no pasa imprime a stderr `FITOS_ALLOW_DEMO_SEED must be 'true' to run the demo seed` y devuelve 2. Si pasa, abre `session_factory or SessionLocal` (importado de forma perezosa para que la guarda no necesite base de datos), ejecuta reset si se pidió, y después `seed`.

Tests en `tests/test_dem.py`:
- `test_the_seed_refuses_to_run_unless_allowed` (DEM-001): base con un miembro ordinario y, además, un miembro demo; para cada valor de la variable (ausente, vacío, `false`, `1`, `yes`) y con y sin `--reset`, `main` devuelve distinto de 0, stderr contiene `FITOS_ALLOW_DEMO_SEED` y el volcado completo de todas las tablas es idéntico. Además, en el mismo test, un subproceso real con `sys.executable -m app.seed_demo`, `cwd` en la raíz del repo y un entorno copiado de `os.environ` del que se elimina `FITOS_ALLOW_DEMO_SEED`, que comprueba código de salida distinto de cero y el mensaje (la base por defecto no es accesible, lo que demuestra que no se abre).
- `test_the_seed_runs_when_explicitly_allowed` (DEM-002): base SQLite temporal vacía migrada con `alembic upgrade head` (como `tests/test_migrations.py`: se fija `settings.database_url` con `monkeypatch` y `command.upgrade(Config('alembic.ini'), 'head')`), variable `true`, `main` devuelve 0, existe el miembro `DEMO_EMAIL` con `email_verified_at` y `display_name`.
- `test_the_demo_member_can_sign_in` (DEM-003): tras sembrar, `POST /api/auth/login` con `DEMO_EMAIL` y `DEMO_PASSWORD` da 200; `GET /api/auth/me` informa `onboarded: true` y un `display_name`; `password_hash` almacenado es distinto de la contraseña y empieza por `$argon2`.
- `test_running_the_seed_twice_changes_nothing` (DEM-007): ejecutar dos veces con el mismo día (reloj fijo), ambos 0, mismo id de miembro y mismo recuento de filas en todas las tablas; se parte de una base que ya contiene un miembro ordinario con datos.

## Phase reset

`reset(db)`: obtiene ids de miembros con `Member.email.like('%@demo.fitos.local')` (comparación en minúsculas; `email` ya se guarda en minúsculas) y borra en el orden de la decisión 4 usando subconsultas por esos ids. Devuelve el número de miembros borrados. No toca otros miembros ni `exercises`.

Test `test_reset_removes_only_the_demo_data` (DEM-008): catálogo cargado con la fixture `seeded`; un miembro ordinario con filas en todas las tablas de dominio (rutina, ejercicio de rutina, sesión terminada con ejercicio y serie, comida, receta con ingrediente, comida del día, objetivo, entrada, conversación con mensaje y acción, sesión de login, token); el miembro demo sembrado con filas equivalentes añadidas a mano. Se registran los ids del miembro demo antes de ejecutar `main(['--reset'])` con la guarda abierta. Se comprueba: ninguno de los ids demo originales sigue existiendo en ninguna tabla; existe un miembro demo nuevo con distinto id; cada fila ordinaria registrada sigue idéntica; la tabla `exercises` es idéntica fila a fila. La comprobación es por filas ordinarias registradas, no por recuento total, para que T02 pueda añadir datos demo sin romper la prueba.
