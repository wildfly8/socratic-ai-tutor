-- platform 0003: the model gateway's usage by hour, and the cost figures an operator enters from invoices
-- (specs/009-platform FR-PLT-13, T090; PLT-D14, PLT-D25).
--
-- Neither table names a learner: they hold route names, model names, processor names, categories, counts and micro-dollars, so no policy
-- is needed or possible, and no word of a prompt or a reply is ever written here.

-- What the gateway's ledger counted, by hour at UTC, route, model and processor. A row is added to, never replaced: several processes
-- write the same table, and a flush that is repeated after a failure is the ledger's to avoid (it hands each count over once). `model` is
-- empty for a failed call, which names none. The day a cost belongs to is read at query time in the zone the caller names (there is no
-- default), so these rows answer for any zone.
CREATE TABLE public.model_usage (
    bucket             timestamptz NOT NULL CHECK (bucket = date_trunc('hour', bucket, 'UTC')),
    route              text        NOT NULL CHECK (route ~ '^[a-z][a-z0-9_.:-]{0,63}$'),
    model              text        NOT NULL CHECK (model = '' OR model ~ '^[a-z][a-z0-9_.:-]{0,63}$'),
    processor          text        NOT NULL CHECK (btrim(processor) <> '' AND length(processor) <= 80 AND processor !~ '[[:cntrl:]]'),
    calls              bigint      NOT NULL CHECK (calls >= 0),
    failures           bigint      NOT NULL CHECK (failures >= 0),
    input_tokens       bigint      NOT NULL CHECK (input_tokens >= 0),
    output_tokens      bigint      NOT NULL CHECK (output_tokens >= 0),
    cache_read_tokens  bigint      NOT NULL CHECK (cache_read_tokens >= 0),
    cache_write_tokens bigint      NOT NULL CHECK (cache_write_tokens >= 0),
    cost_micro_usd     bigint      NOT NULL CHECK (cost_micro_usd >= 0),
    unpriced_calls     bigint      NOT NULL CHECK (unpriced_calls >= 0),
    PRIMARY KEY (bucket, route, model, processor)
);

-- A figure from an invoice, for what the gateway cannot measure (speech, notifications, infrastructure): one per local day, route,
-- processor and category, replaced by a corrected invoice. The model's own category is never entered: the gateway measures it.
CREATE TABLE public.cost_entries (
    local_day        date        NOT NULL,
    route            text        NOT NULL CHECK (route ~ '^[a-z][a-z0-9_.:-]{0,63}$'),
    processor        text        NOT NULL CHECK (btrim(processor) <> '' AND length(processor) <= 80 AND processor !~ '[[:cntrl:]]'),
    category         text        NOT NULL CHECK (category ~ '^[a-z][a-z0-9_.:-]{0,63}$' AND category <> 'model'),
    amount_micro_usd bigint      NOT NULL CHECK (amount_micro_usd >= 0),
    entered_at       timestamptz NOT NULL,
    PRIMARY KEY (local_day, route, processor, category)
);

-- The recorder runs in the API process and adds to the usage (an upsert needs both INSERT and UPDATE); the export reads both tables there.
-- The entries are made by an operator's command, connected as the owner (PLT-D24 says the same of the registry).
GRANT SELECT, INSERT, UPDATE ON public.model_usage TO socratic_ai_tutor_app;
GRANT SELECT ON public.cost_entries TO socratic_ai_tutor_app;
