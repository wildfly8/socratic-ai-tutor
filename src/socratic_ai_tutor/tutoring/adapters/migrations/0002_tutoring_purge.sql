-- specs/001-tutoring T097, 004-family T110: the deletion manifest's entry of this schema (FR-FAM-7, FAM-D10, TUT-D14).
-- Applied by the platform's migrator after 0001. Idempotent.
--
-- `0001_tutoring.sql` already lets the purge role read and delete the events, the session index and the checkpoints of every learner. The
-- outbox names no learner column (its payloads carry the pseudonymous id of the learner inside the JSON), so a deleted learner's rows are found
-- by the id in the payload: the purge role gets SELECT and DELETE on the outbox, and nothing else. The application role's grants are
-- unchanged (it still only inserts and marks `done_at`), and no other role may delete a row of this schema.

GRANT SELECT, DELETE ON tutoring.outbox TO socratic_ai_tutor_purge;
