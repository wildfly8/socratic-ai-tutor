-- platform 0005: the processor registry states how long a processor keeps what it is sent (specs/009-platform PLT-D13; specs/004-family FAM-D8,
-- FAM-D11, FR-FAM-8, T135).
--
-- `ProcessorEntry.retention` is the processor's retention in the words the guardian's disclosure shows. An entry that states none keeps the
-- empty text and the identity it always had (`family.contracts.entry_hash` reads the retention only when there is one), so every row that
-- exists stays valid and its hash is unchanged; an entry that states one is a different entry, and a different hash, which asks every
-- affected account holder to consent again. No row is written here: the words of a retention are the owner's, entered by a reviewed
-- migration of their own (`registry_insert_sql`).
--
-- 0001_platform.sql is not edited (its checksum, sha256 0a9195310231e758183aa4c6ee6bc02f032f2094cfb63335237c783790350d34, is the one the history records): the column is added here, and
-- the guard of 0001 is replaced by one that also holds the new column fixed, since an entry never changes and only `active` does.
ALTER TABLE public.processor_registry
    ADD COLUMN retention text NOT NULL DEFAULT '' CHECK (retention = '' OR btrim(retention) <> '');

CREATE OR REPLACE FUNCTION public.processor_registry_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'processor_registry rows are never deleted' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF ROW(NEW.entry_hash, NEW.processor, NEW.legal_entity, NEW.region, NEW.endpoints, NEW.purpose, NEW.data_categories,
           NEW.scopes, NEW.retention, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.entry_hash, OLD.processor, OLD.legal_entity, OLD.region, OLD.endpoints, OLD.purpose, OLD.data_categories,
           OLD.scopes, OLD.retention, OLD.created_at) THEN
        RAISE EXCEPTION 'processor_registry entries are immutable; only active changes' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END
$$;
