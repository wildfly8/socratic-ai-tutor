-- platform 0002: what the application's role may do with the platform's own tables (specs/009-platform PLT-D24).
--
-- The outbox relay runs inside the API process (PLT-D1), so its database identity is the application's role; so are the operator's command
-- for the dead letters and the loader of the processor registry. 0001 made the tables and granted nothing, which works for the schema owner
-- (the migrator, the tests) and for nobody else: the first relay pass of a deployment would have failed with `permission denied`.
-- Each grant is the least that the code in `platform/adapters` needs; no other role is granted anything here.

-- The relay writes the state of each (outbox row, handler) pair and changes it as the attempts go (`pg_outbox.py`); the dead-letter
-- command reads it and puts a delivery back (`pg_deadletters.py`). Nothing deletes a delivery.
GRANT SELECT, INSERT, UPDATE ON public.outbox_deliveries TO socratic_ai_tutor_app;

-- A burial is written once and read; history is never edited or removed. The bigserial's sequence is what an insert uses.
GRANT SELECT, INSERT ON public.outbox_dead_letters TO socratic_ai_tutor_app;
GRANT USAGE ON SEQUENCE public.outbox_dead_letters_id_seq TO socratic_ai_tutor_app;

-- The loader reads the registry at startup and checks every row's hash. An entry is added, and `active` changed, only by a reviewed
-- migration, run as the owner: the application can neither insert nor update a row (PLT-D13, PLT-Q5).
GRANT SELECT ON public.processor_registry TO socratic_ai_tutor_app;
