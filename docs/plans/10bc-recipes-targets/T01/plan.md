# T01 · Recetas, ingredientes y valores (fitos-backend)

## Auditoría y base

Plan de la tarea T01 de `10bc-recipes-targets`, sobre `fitos-backend` `develop` en `66d19ed14335818b89e00d280496c16f68a99a49`. Propose revisada y congelada en `fitos-docs` `develop` `f0783edb528e0bbbe6cda6800bbcccb25a9fb115` (anterior `f29fb064ad024e87199400a39e2f9de16ead5ac6`); contrato `nutrition-api` en `337f60cb16b590fdd7a644cfbc320054ed57c01e`, SHA-256 `c7374adbd2535a92c4f352697fe9d5ca531cf21388d3f9a3c72cf295b8ce6fa2`. No hay dependencias previas de T01. La revisión de la propose resolvió el hallazgo `fitos-backend-T01-F76946f04b5514a8d952673b384ddc092` y declaró afectados T01 y T02 de backend; DSDD debe reiniciar el plan borrador de T01 desde la base fijada antes de cerrar este plan. El alcance es únicamente REC-001 a REC-006 y REC-008 a REC-012. Se consultaron esos casos, los puntos de verificación backend enlazados, el contrato, `decisions.md` D01-D15 y el código de nutrición y migraciones de la base fijada.

La base ya tiene `nutrition_foods`, `nutrition_meals`, `nutrition_entries` y snapshots de alimentos en entradas. `app/nutrition/foods.py` borra alimentos tras desvincular entradas antiguas; debe comprobar antes si alguna receta los usa. `app/nutrition/calc.py` redondea una entrada alimentaria por nutriente, por lo que el cálculo de receta necesita sumar valores `Decimal` sin redondear cada ingrediente y cuantizar solo la respuesta final. `app/main.py` registra los routers de nutrición. `app/models.py` y `alembic/versions/0007_ai_conversations.py` fijan el esquema actual.

## Decisiones de alcance

D01 y D14 mantienen NUT cerrado; este plan añade REC y toca código compartido de nutrición solo para integrar las recetas. D02 limita ingredientes a alimentos manuales del mismo miembro. D03 exige crear, leer, editar, duplicar y borrar; el nombre es único por miembro sin distinguir mayúsculas y las copias siguen `(copia)`, `(copia 2)`. D04 fija de 1 a 30 ingredientes distintos, porciones decimales en `(0,100]`, cantidades decimales positivas y unidades compatibles. D05 exige cálculo a partir de alimentos actuales sin redondeo intermedio. D06 rechaza borrar un alimento en uso con 409 `food_in_recipe` y nombres de recetas. D07 pertenece a T02 para registrar recetas y conservar snapshots. D08-D11 y D13 afectan objetivos y web, fuera de T01. D12 excluye AIA. D15 obliga a crear los once tests de casos con los `classname` y `name` exactos de la propose; los enlaces en YAML se copiaron de sus puntos backend.

Igor confirmó, y la revisión `f0783ed` formalizó, que REC-011 en T01 prueba el recálculo de la receta al editar un alimento; la parte de la entrada ya registrada y su snapshot se verifica en T02, que implementa el registro y cubre REC-014 ampliado para ediciones de alimentos ingrediente. El test exacto de REC-011 no creará un endpoint de registro anticipado. La receta se puede borrar en T01 por la ruta y la privacidad de REC-008; la prueba de que una entrada previa queda intacta corresponde a REC-007 en T02.

La API seguirá `contracts/nutrition-api.md`: `/api/nutrition/recipes` GET/POST; `/recipes/{id}` GET/PATCH/DELETE; `/recipes/{id}/duplicate` POST. Cada ruta exige sesión y devuelve 404 para un ID ajeno o inválido. El servicio devuelve `422` con `code` y `fields` para nombre ausente o repetido, porciones o ingredientes inválidos; resuelve un alimento ajeno como 404 antes de escribir. PATCH reemplaza la lista completa solo si se suministra `ingredients`, valida la nueva receta de forma atómica y conserva el nombre propio. Se reaprovecha la convención existente de `ApiError` y respuestas numéricas de hasta cuatro decimales.

## Impacto y dependencias

Se añaden dos tablas y una migración, el modelo y router de recetas, esquemas de salida, cálculo de nutrientes, la guarda en borrado de alimentos y la copia fijada del contrato. Las pruebas nuevas de REC se sitúan en `tests/test_rec_recipes.py` y `tests/test_rec_values.py`. Se amplían pruebas de migraciones, acceso y OpenAPI ya existentes. T02 puede apoyarse en el modelo, la lectura actual y la eliminación de receta; el enlace de contrato con web se acreditará por la suite de web en su tarea. No se modifica la persistencia ni las rutas de objetivos, entradas o AIA.

`review_depends_on` expresa las dependencias de revisión: `schema` es independiente de las demás porque solo crea tablas y el modelo; `recipes` depende del esquema; `food_guard` depende de ambos porque consulta ingredientes y cambia el borrado de alimentos; `contract` depende de rutas y guarda porque describe y prueba la superficie resultante. Si cambia un antecedente, se revisan de nuevo sus fases dependientes.

## Regresión y verificación

Ejecutar la suite `default` (`python -m pytest --junitxml=artifacts/backend-tests.xml`) con los requisitos de `requirements-dev.txt`. Revisar especialmente `tests/test_nut_foods.py`, `tests/test_nut_entries.py`, `tests/test_nut_day.py`, `tests/test_nut_access.py`, `tests/test_nut_openapi.py` y `tests/test_migrations.py`: el borrado de alimentos sigue permitido cuando ninguna receta los usa; las entradas previas conservan snapshot; rutas nuevas requieren sesión y se describen en OpenAPI; el contrato local coincide con el pin. Los once enlaces de caso en `verification_parts` han de aparecer literalmente en JUnit, y cada prueba debe ejecutar el comportamiento, no solo importar el símbolo.

## Phase schema

Crear `nutrition_recipes` (id, member_id, name, servings, created_at) y `nutrition_recipe_ingredients` (id, recipe_id, food_id, position, quantity, unit). Usar claves externas y un índice único `(member_id, lower(name))` para asegurar D03 incluso entre solicitudes concurrentes; índice o restricción única de `(recipe_id, food_id)` para D04 y orden estable mediante `position`. `quantity` y `servings` usan `Numeric` compatible con hasta cuatro decimales. Los ingredientes apuntan al alimento actual, no copian macros. El borrado de receta retira sus ingredientes en la misma transacción; no borra alimentos. La migración `0008_recipes` sigue a `0007_ai_conversations`.

Estado anterior: pueden existir miembros, alimentos, comidas y entradas históricas con sus snapshots; no hay recetas. La transformación solo crea tablas e índices. Ampliar el test **existente** `tests.test_migrations::test_ai_migration_preserves_existing_member_data`: preparar filas de miembro, alimento, comida y entrada antes de subir desde `0006_nutrition_entries`, comparar todos sus valores después de llegar a `head`, inspeccionar las tablas, columnas, claves e índices nuevos y confirmar que las tablas de recetas están vacías. La prueba existente de downgrade/upgrade puede comprobar que bajar a `0007_ai_conversations` y volver a subir solo quita y recupera las tablas nuevas, sin alterar filas anteriores. El test enlazado es ejecutable con datos existentes y evita crear un nombre de test de caso distinto al fijado por D15.

## Phase recipes

Implementar el router y sus esquemas. La validación exige nombre no vacío, único por miembro sin distinguir mayúsculas; porciones > 0 y <= 100; entre 1 y 30 ingredientes sin repetir alimento; cantidad > 0; `g`/`ml` según `basis`, o `serving` solo con `serving_size`. Reutilizar la validación numérica `Decimal` de nutrición y no aceptar booleanos, números no finitos ni más de cuatro decimales; los errores no dejan filas parciales. Comprobar pertenencia de todos los alimentos antes de insertar o reemplazar ingredientes. La duplicación busca el primer nombre libre con sufijo `(copia)` y luego `(copia N)` y protege la unicidad ante una carrera de inserciones. Las lecturas y cambios filtran por `member_id`; recetas ajenas o IDs mal formados dan 404. La lista se ordena por nombre de forma estable y expone `servings`, `ingredient_count` y `per_serving`; el detalle da ingredientes actuales, `batch` y `per_serving`.

Calcular en código con el alimento vigente: para `g`/`ml`, `quantity / 100`; para `serving`, `quantity * serving_size / 100`. Sumar cada macro y la fibra disponible en precisión completa; dividir el lote por `servings` antes de cuantizar a cuatro decimales. `fiber` es `null` si ningún ingrediente la aporta y `fiber_partial` indica que alguno carece de ella. Los valores de cada ingrediente en el detalle usan la misma regla. La edición de un alimento se refleja al leer sin actualizar filas de recetas ni snapshots de entradas.

Tests exactos en `tests.test_rec_recipes`: `test_a_recipe_is_created_from_the_member_s_foods` comprueba 434 kcal de lote y 217 por porción con los demás macros de REC-001; `test_an_invalid_recipe_is_rejected` cubre cada invalidez enumerada en REC-002 y persistencia sin cambios; `test_a_recipe_cannot_use_another_member_s_food` comprueba 404 y ausencia de escritura; `test_recipes_are_listed_by_name_with_their_per_serving_values` prueba orden y campos; `test_editing_a_recipe_recomputes_its_values` prueba sustitución completa y conservación de nombre; `test_a_recipe_is_duplicated_with_a_copy_name` prueba ambos sufijos y copia de ingredientes; `test_a_member_s_recipes_are_private` cubre lectura, edición, duplicación y borrado ajenos, más 401 sin sesión. Tests exactos en `tests.test_rec_values`: `test_per_serving_values_divide_the_batch_from_unrounded_values` prueba 123.3333/4.3333/20/2.3333; `test_recipe_fiber_is_partial_when_an_ingredient_lacks_it` prueba fibra parcial y `null` sin fibra; `test_editing_a_food_updates_the_recipes_that_use_it` prueba únicamente el recálculo al leer, según la aclaración de Igor.

## Phase food_guard

Antes de la desvinculación de entradas y el `DELETE` de `NutritionFood`, consultar ingredientes de recetas del mismo miembro. Si existen, devolver 409 `food_in_recipe` con `recipes` como nombres de todas las recetas afectadas, sin desvincular entradas ni borrar el alimento. Ordenar nombres para una respuesta determinista. Si no existen, mantener el comportamiento actual de borrado y snapshots de entradas. El test exacto `tests.test_rec_values::test_a_food_used_by_a_recipe_cannot_be_deleted` crea Gachas y Tortitas con Avena, comprueba los dos nombres, la conservación del alimento y la ausencia de cambios en datos anteriores.

## Phase contract

Copiar el contrato congelado `nutrition-api` del commit declarado, actualizar solo su entrada en `contracts.lock` a revisión `337f60cb16b590fdd7a644cfbc320054ed57c01e` y SHA-256 `c7374adbd2535a92c4f352697fe9d5ca531cf21388d3f9a3c72cf295b8ce6fa2`. Ampliar los tests existentes de contrato para comprobar hash, rutas de recetas, métodos y códigos de éxito en OpenAPI, y el 401 sin sesión de todas las rutas nuevas. El contrato contiene también T02/T03, pero esta fase solo acredita las rutas implementadas por T01 y la guarda `food_in_recipe`.

## Partes de verificación

| Caso | Aporte comprobado en T01 | Test exacto |
| --- | --- | --- |
| REC-001 | Creación con alimentos propios y valores de lote y porción | `tests.test_rec_recipes::test_a_recipe_is_created_from_the_member_s_foods` |
| REC-002 | Validaciones y atomicidad | `tests.test_rec_recipes::test_an_invalid_recipe_is_rejected` |
| REC-003 | Alimento ajeno responde 404 | `tests.test_rec_recipes::test_a_recipe_cannot_use_another_member_s_food` |
| REC-004 | Lista ordenada y valores | `tests.test_rec_recipes::test_recipes_are_listed_by_name_with_their_per_serving_values` |
| REC-005 | PATCH reemplaza ingredientes y recalcula | `tests.test_rec_recipes::test_editing_a_recipe_recomputes_its_values` |
| REC-006 | Duplicado con sufijos sucesivos | `tests.test_rec_recipes::test_a_recipe_is_duplicated_with_a_copy_name` |
| REC-008 | Privacidad y autenticación de rutas | `tests.test_rec_recipes::test_a_member_s_recipes_are_private` |
| REC-009 | División desde valores sin redondear | `tests.test_rec_values::test_per_serving_values_divide_the_batch_from_unrounded_values` |
| REC-010 | Fibra parcial o ausente | `tests.test_rec_values::test_recipe_fiber_is_partial_when_an_ingredient_lacks_it` |
| REC-011 | Recalcular tras editar alimento; snapshot en T02 | `tests.test_rec_values::test_editing_a_food_updates_the_recipes_that_use_it` |
| REC-012 | 409 con todas las recetas y sin borrado | `tests.test_rec_values::test_a_food_used_by_a_recipe_cannot_be_deleted` |
