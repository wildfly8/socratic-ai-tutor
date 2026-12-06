-- platform 0001: the outbox relay's delivery state and dead letters, and the processor registry
-- (specs/009-platform FR-PLT-10, FR-PLT-12; PLT-D8, PLT-D13).
--
-- Run by the migrator, as the schema owner, before every other context's migrations. The migrator's own history is
-- public.schema_migrations, which it creates before it reads it. None of these tables names a learner: the relay moves rows of every
-- learner and keeps only their keys, handler names and failure codes, never a payload; the registry names processors, never people.

-- Where each (outbox row, handler) pair stands. A row of a context's outbox is delivered when every handler of its topic is
-- `delivered` or `dead` (the relay then sets the row's own done column). `pending` rows wait for `next_attempt_at`.
CREATE TABLE public.outbox_deliveries (
    source          text        NOT NULL CHECK (source ~ '^[a-z_][a-z0-9_]*[.][a-z_][a-z0-9_]*$'),
    row_id          text        NOT NULL CHECK (row_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    handler         text        NOT NULL CHECK (handler ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)+$'),
    status          text        NOT NULL CHECK (status IN ('pending', 'delivered', 'dead')),
    attempts        integer     NOT NULL CHECK (attempts >= 1),
    next_attempt_at timestamptz,
    last_code       text        CHECK (last_code ~ '^[a-z][a-z0-9_.:-]{0,63}$'),
    updated_at      timestamptz NOT NULL,
    PRIMARY KEY (source, row_id, handler),
    CHECK ((status = 'pending') = (next_attempt_at IS NOT NULL))
);
CREATE INDEX outbox_deliveries_due ON public.outbox_deliveries (source, next_attempt_at) WHERE status = 'pending';

-- A delivery that was given up on (after the policy's attempts, or at the handler's word). Counts and codes only: the payload stays
-- in the context's own outbox row, which is where an operator looks and where a redelivery starts from.
CREATE TABLE public.outbox_dead_letters (
    id       bigserial   PRIMARY KEY,
    source   text        NOT NULL CHECK (source ~ '^[a-z_][a-z0-9_]*[.][a-z_][a-z0-9_]*$'),
    row_id   text        NOT NULL CHECK (row_id ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    handler  text        NOT NULL CHECK (handler ~ '^[a-z][a-z0-9]*([._-][a-z0-9]+)+$'),
    topic    text        NOT NULL,
    attempts integer     NOT NULL CHECK (attempts >= 1),
    code     text        NOT NULL CHECK (code ~ '^[a-z][a-z0-9_.:-]{0,63}$'),
    dead_at  timestamptz NOT NULL
);
CREATE INDEX outbox_dead_letters_by_row ON public.outbox_dead_letters (source, row_id);

-- The processor registry (PLT-D13, 004 FAM-D11, FAM-P2): immutable, content-addressed entries. `entry_hash` is the SHA-256 that
-- `family.contracts.entry_hash` computes over the entry's content; a reviewed migration inserts a row, and the loader recomputes the
-- hash of every row, so a row whose content does not match its hash is refused at startup. An entry never changes: only `active`
-- does (a retired entry is still named by the disclosures guardians accepted), and no row is ever deleted.
CREATE TABLE public.processor_registry (
    entry_hash      text        PRIMARY KEY CHECK (entry_hash ~ '^[0-9a-f]{64}$'),
    processor       text        NOT NULL CHECK (btrim(processor) <> ''),
    legal_entity    text        NOT NULL CHECK (btrim(legal_entity) <> ''),
    region          text        NOT NULL CHECK (btrim(region) <> ''),
    endpoints       text[]      NOT NULL CHECK (cardinality(endpoints) >= 1),
    purpose         text        NOT NULL CHECK (btrim(purpose) <> ''),
    data_categories text[]      NOT NULL CHECK (cardinality(data_categories) >= 1),
    scopes          text[]      NOT NULL CHECK (cardinality(scopes) >= 1 AND scopes <@ ARRAY['core', 'audio', 'research', 'vision']),
    active          boolean     NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION public.processor_registry_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'processor_registry rows are never deleted' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF ROW(NEW.entry_hash, NEW.processor, NEW.legal_entity, NEW.region, NEW.endpoints, NEW.purpose, NEW.data_categories,
           NEW.scopes, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.entry_hash, OLD.processor, OLD.legal_entity, OLD.region, OLD.endpoints, OLD.purpose, OLD.data_categories,
           OLD.scopes, OLD.created_at) THEN
        RAISE EXCEPTION 'processor_registry entries are immutable; only active changes' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER processor_registry_guard BEFORE UPDATE OR DELETE ON public.processor_registry
    FOR EACH ROW EXECUTE FUNCTION public.processor_registry_guard();
