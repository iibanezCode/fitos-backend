# T06 · Email al operador y purga de datos de comunidad (fitos-backend)

## Auditoria y base

Plan de T06 de `14-community` en `fitos-backend` sobre `develop` (cabeza Alembic `0020_reports`, tras T01 a T05). Casos COM-035 (extension), COM-049 a COM-052 (COM-R07) y COM-059 a COM-061 (COM-R09). Contrato `community-api` sin cambios: no hay fase de contrato. Decisiones aplicadas: D08, D09, D13, D14 (ningun caso de contrato compartido aqui), D27, D28, D31, D33(b). Codigo leido: `app/community/{reports,router,service,profiles,friends,blocks,notifications}.py`, `app/mail.py`, `app/config.py`, `app/models.py`, `app/seed_demo.py` (`reset`), `tests/{conftest,test_com,test_dem,test_mailer}.py` y el plan de T05.

Esta tarea NO crea migracion (la cabeza sigue en `0020_reports`, una sola). T05 dejo `reports.sweep(db)` y `operator_emailed=false` listos; no se anade ninguna tabla con `member_id`, por lo que el reset del seed demo no cambia. No hay ruta nueva: la purga es una funcion (D09) que llamara la propose 15.

Fuera de alcance: ruta o pantalla de borrado de cuenta, reintentos del email, planificador de retencion, variables de compose (INFRA T01), limite por IP (T08).

## Decisiones locales (no previstas en propose, contrato ni casos)

1. Direccion del operador: `Settings.operator_email` es una propiedad que lee `FITOS_OPERATOR_EMAIL` en cada uso (por defecto `operator@fitos.local`; vacio equivale a ausente), para poder probar el valor y el defecto con `monkeypatch.setenv/delenv`.
2. Interfaz de correo: el protocolo `Mailer` gana `send_report(recipient, subject, body)`. `SmtpMailer` lo envia por el mismo host SMTP del backend con remitente `no-reply@fitos.local` y un timeout de 10 s (solo para este envio, los demas no cambian). `Outbox` lo guarda en una lista aparte `operator_messages` (destinatario, asunto, cuerpo), sin tocar `messages`, para no romper los tests que leen el ultimo token con `messages[-1][2]` y para que COM-052 pueda comprobar que ninguna lista crece.
3. Contenido: asunto `[FitOS] Nuevo reporte {id}` (contrato), cuerpo de texto plano en espanol con id, motivo, nota (o `-`), handle del reportante (o `(sin handle)` si aun no tiene), handle del reportado, la instantanea como JSON y la hora ISO de creacion. El correo no lleva direccion de ningun miembro.
4. Orden y fallo: el reporte, su auditoria y la limpieza se guardan primero (commit de T05 intacto); despues, `post_report` recibe `get_mailer` y envia; si no falla, `operator_emailed=True` y segundo commit; cualquier excepcion al enviar se captura (`Exception`), se deja `false` y la respuesta sigue siendo `201 {id}`. Sin reintentos (D27). El envio es sincrono en la peticion (no BackgroundTasks) para que `operator_emailed` quede registrado antes de responder.
5. Purga: `app/community/purge.py::purge_member_community(db, member_id)`. Misma convencion que `sweep`: no hace commit, el llamador (propose 15) confirma en su transaccion de borrado. Pasos en este orden: barrido de 12 meses de reportes (D28); borrar notificaciones donde el miembro es dueno o actor (las de otros miembros que apuntan al miembro desaparecen porque ya no tienen sentido; las no relacionadas se conservan); anonimizar reportes donde es reportante o reportado (reporter_id, reported_id, reported_handle, snapshot y note a nulo; se conservan id, reason, state, created_at y operator_emailed); borrar bloqueos hechos y recibidos, solicitudes enviadas y recibidas (cualquier estado), amistades y el perfil (libera el handle). Los eventos de auditoria no llevan identificador de miembro y no se tocan. Los demas datos de la cuenta (sesiones, entrenos, etc.) no son de comunidad y quedan para la propose 15.
6. `test_there_are_no_followers_feed_search_or_messages` (COM-035, D33(b)) ya existe y compara las rutas de OpenAPI con las del contrato; T06 lo extiende (mismo nombre) comprobando tambien que no hay ruta de purga ni de lectura de reportes y que el modulo expone `purge_member_community`.

## Phase operator_email

Configuracion, `send_report` en `SmtpMailer`/`Outbox`, envio en `reports.create` y la dependencia `get_mailer` en `POST /community/reports`. Sin cambio de datos persistidos (solo se escribe `operator_emailed` que ya existe). Depende solo de si mismo. Pruebas: COM-049 con `FITOS_OPERATOR_EMAIL=ops@example.test` y `Outbox`: un correo a esa direccion con asunto que empieza por `[FitOS] Nuevo reporte` y contiene el id, `operator_emailed` true y cuerpo con impersonation, la nota, ambos handles, la instantanea y la hora. COM-050 sin la variable: con un servidor `aiosmtpd` local (como `test_mailer`) y `SmtpMailer` apuntando a el, el mensaje llega a `operator@fitos.local`. COM-051 con `SmtpMailer` apuntando a un puerto cerrado: `201`, reporte con `operator_emailed` false y evento `report_created` existente. COM-052: envia, acepta, rechaza, cancela solicitudes, elimina un amigo y bloquea; ni `messages` (mas alla del registro) ni `operator_messages` crecen.

## Phase purge

`purge_member_community` segun la decision 5. Cambia datos persistidos al ejecutarse (borra y anonimiza filas existentes) sin migracion: estados previos y transformacion declarados en el YAML; las tres pruebas parten de filas ya existentes. COM-059: ana con perfil, 2 amigos, una solicitud en cada sentido, un bloqueo hecho y uno recibido y 3 notificaciones; tras la purga no queda nada de ana, sus amigos ya no la listan y otro miembro puede tomar su handle. COM-060: ana reporto a bea con nota y cris reporto a ana; ambos reportes siguen con solo id, reason, state y created_at (reporter, reported, reported_handle, snapshot y note nulos) y los eventos de auditoria permanecen con sus pseudonimos. COM-061: bea y cris, amigos, conservan perfil, amistad, bloqueos ajenos y notificaciones no relacionadas.

## Phase com_tests

Siete tests nuevos y una extension en `tests/test_com.py`, sin parametrizar, con los nombres exactos de los puntos (`test_the_operator_receives_the_report`, `test_the_operator_address_has_a_local_default`, `test_a_failed_email_does_not_lose_the_report`, `test_social_events_send_no_email`, `test_the_purge_removes_the_community_data`, `test_the_purge_anonymizes_the_reports`, `test_the_purge_leaves_others_untouched`) mas la extension de COM-035. Si hace falta un fixture comun, va en `tests/conftest.py`. Los tests antiguos que cuentan `outbox.messages` no cambian.

## Regresion

Suite completa SQLite. `test_reset_covers_every_table_with_a_member_id` sigue pasando (sin tablas nuevas) y el reset del seed demo no cambia. Los tests de reportes de T05 siguen pasando con `Outbox` (el envio al operador no falla) y la migracion se verifica solo con la cabeza `0020` sin cambios (no se requiere PostgreSQL efimero: no hay migracion).
