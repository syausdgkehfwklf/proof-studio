-- Explicit installation in an isolated database only. Never run by platform startup.
CREATE SCHEMA IF NOT EXISTS pretest_sim;
CREATE TABLE IF NOT EXISTS pretest_sim.runs (
    scope_id text PRIMARY KEY,
    scope jsonb NOT NULL CHECK (scope->>'mode'='simulation' AND scope->>'scope_id'=scope_id),
    plan jsonb NOT NULL,
    teacher_id text NOT NULL,
    guide_id text NOT NULL,
    expires_at timestamptz NOT NULL,
    state jsonb NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_attempt ON pretest_sim.runs
    ((scope->>'course_id'), (scope->>'lesson_id'), (scope->>'learner_ref'),
     (scope->>'topic_id'), (scope->>'attempt_id'));

-- The service only inserts into this journal. The mutable cursor lives in runs.
CREATE TABLE IF NOT EXISTS pretest_sim.records (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scope_id text NOT NULL REFERENCES pretest_sim.runs(scope_id),
    record_id text NOT NULL,
    category text NOT NULL,
    actor text NOT NULL,
    body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (scope_id, record_id)
);
CREATE INDEX IF NOT EXISTS history ON pretest_sim.records(scope_id, seq);
CREATE TABLE IF NOT EXISTS pretest_sim.operations (
    scope_id text NOT NULL REFERENCES pretest_sim.runs(scope_id),
    op_id text NOT NULL,
    signature text NOT NULL,
    result jsonb NOT NULL,
    PRIMARY KEY(scope_id, op_id)
);
