CREATE TABLE IF NOT EXISTS models (
 id text PRIMARY KEY, name text NOT NULL UNIQUE, provider text NOT NULL,
 endpoint text NOT NULL DEFAULT '', model text NOT NULL, key_cipher text,
 temperature real NOT NULL DEFAULT 0.2, max_tokens integer NOT NULL DEFAULT 256,
 fallback text REFERENCES models(id), created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sources (
 id text PRIMARY KEY, title text UNIQUE NOT NULL, revision integer NOT NULL DEFAULT 1,
 updated timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS chunks (
 source text REFERENCES sources ON DELETE CASCADE, part integer, page integer,
 body text NOT NULL, embedding vector(512) NOT NULL, PRIMARY KEY(source,part)
);
CREATE TABLE IF NOT EXISTS agents (
 id text PRIMARY KEY, name text UNIQUE NOT NULL, prompt text NOT NULL,
 model_id text NOT NULL REFERENCES models, capability text NOT NULL,
 kb boolean NOT NULL DEFAULT false, memory boolean NOT NULL DEFAULT false,
 delegates text[] NOT NULL DEFAULT '{}', enabled boolean NOT NULL DEFAULT true,
 revision integer NOT NULL DEFAULT 1, created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS courses (
 id text PRIMARY KEY, title text UNIQUE NOT NULL, created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS students (
 id text PRIMARY KEY, alias text NOT NULL, course_id text NOT NULL REFERENCES courses,
 token_hash text UNIQUE NOT NULL, created timestamptz DEFAULT now(), UNIQUE(course_id,alias)
);
CREATE TABLE IF NOT EXISTS tasks (
 task_id text PRIMARY KEY, parent_task_id text REFERENCES tasks,
 sender text NOT NULL, receiver text NOT NULL REFERENCES agents,
 task_type text NOT NULL, context jsonb NOT NULL, input text NOT NULL,
 student_id text REFERENCES students, status text NOT NULL CHECK (status IN ('running','done','failed')),
 signature text NOT NULL, revision integer NOT NULL, result text, error text,
 citations jsonb NOT NULL DEFAULT '[]', next_action text,
 created timestamptz DEFAULT now(), finished timestamptz
);
CREATE INDEX IF NOT EXISTS task_parent ON tasks(parent_task_id);
CREATE INDEX IF NOT EXISTS task_time ON tasks(created DESC);
CREATE TABLE IF NOT EXISTS interactions (
 task_id text PRIMARY KEY REFERENCES tasks, student_id text NOT NULL REFERENCES students,
 agent_id text NOT NULL REFERENCES agents, question text NOT NULL, answer text NOT NULL,
 created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS evaluations (
 task_id text PRIMARY KEY REFERENCES tasks, student_id text NOT NULL REFERENCES students,
 score numeric NOT NULL CHECK (score BETWEEN 0 AND 100), feedback text NOT NULL,
 created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS model_calls (
 id bigserial PRIMARY KEY, model_id text REFERENCES models, task_id text REFERENCES tasks,
 status text NOT NULL, duration_ms integer NOT NULL, tokens integer, created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS agent_history (
 agent_id text NOT NULL REFERENCES agents, revision integer NOT NULL, config jsonb NOT NULL,
 created timestamptz DEFAULT now(), PRIMARY KEY(agent_id,revision)
);
ALTER TABLE agents ADD COLUMN IF NOT EXISTS output_mode text NOT NULL DEFAULT 'text';
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS warning text;
ALTER TABLE models ADD COLUMN IF NOT EXISTS thinking boolean NOT NULL DEFAULT false;
ALTER TABLE models ADD COLUMN IF NOT EXISTS last_probe_id bigint REFERENCES model_calls(id) ON DELETE SET NULL;

-- Versioned course evidence shares the existing course registry. Loose uploads
-- stay in sources/chunks for debugging and are never a second authority.
CREATE TABLE IF NOT EXISTS kb_versions (
 id bigserial PRIMARY KEY, course text NOT NULL REFERENCES courses(id),
 material text NOT NULL, revision integer NOT NULL CHECK(revision>0),
 title text NOT NULL, digest text NOT NULL, manifest text NOT NULL,
 origin jsonb NOT NULL, state text NOT NULL DEFAULT 'draft'
   CHECK(state IN ('draft','live','superseded','withdrawn')),
 created timestamptz NOT NULL DEFAULT now(),
 UNIQUE(course,material,revision), UNIQUE(course,material,manifest)
);
CREATE UNIQUE INDEX IF NOT EXISTS kb_current ON kb_versions(course,material) WHERE state='live';
CREATE TABLE IF NOT EXISTS kb_pages (
 version bigint REFERENCES kb_versions, page integer CHECK(page>0), label text NOT NULL,
 raw text NOT NULL, image bytea, PRIMARY KEY(version,page)
);
CREATE TABLE IF NOT EXISTS kb_entries (
 version bigint REFERENCES kb_versions, code text, position integer NOT NULL,
 topic text NOT NULL, data jsonb NOT NULL, content_hash text NOT NULL,
 terms text[] NOT NULL, embedding vector(512) NOT NULL,
 verification text NOT NULL DEFAULT '待核验'
   CHECK(verification IN ('待核验','模型检查通过','已人工核验','已形式化验证')),
 hints_allowed boolean NOT NULL DEFAULT false, inherited_from bigint REFERENCES kb_versions,
 PRIMARY KEY(version,code), UNIQUE(version,position)
);
CREATE INDEX IF NOT EXISTS kb_topic ON kb_entries(version,topic);
CREATE INDEX IF NOT EXISTS kb_terms ON kb_entries USING gin(terms);
CREATE INDEX IF NOT EXISTS kb_vectors ON kb_entries USING hnsw(embedding vector_cosine_ops);
CREATE TABLE IF NOT EXISTS kb_events (
 id bigserial PRIMARY KEY, version bigint NOT NULL REFERENCES kb_versions,
 action text NOT NULL, actor text NOT NULL, detail jsonb NOT NULL,
 created timestamptz NOT NULL DEFAULT now()
);

-- Import files are immutable. A page attempt can be replaced without changing a saved edition.
CREATE TABLE IF NOT EXISTS material_imports (
 id bigserial PRIMARY KEY, course text NOT NULL, material text NOT NULL,
 filename text NOT NULL, digest text NOT NULL, original bytea NOT NULL, rendered bytea,
 native jsonb NOT NULL, page_count integer NOT NULL, parser text NOT NULL,
 latest_version bigint, created timestamptz NOT NULL DEFAULT now(),
 UNIQUE(course,material,digest)
);
CREATE TABLE IF NOT EXISTS material_pages (
 source bigint NOT NULL REFERENCES material_imports, number integer NOT NULL,
 raw text NOT NULL, image bytea, detail jsonb NOT NULL, hash text NOT NULL,
 status text NOT NULL CHECK(status IN ('ok','review','failed')),
 attempts integer NOT NULL DEFAULT 1, PRIMARY KEY(source,number)
);
CREATE TABLE IF NOT EXISTS material_history (
 source bigint NOT NULL REFERENCES material_imports, number integer NOT NULL,
 attempt integer NOT NULL, status text NOT NULL, detail jsonb NOT NULL,
 created timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(source,number,attempt)
);
CREATE TABLE IF NOT EXISTS kb_issues (
 id bigserial PRIMARY KEY, version bigint NOT NULL, code text NOT NULL,
 note text NOT NULL, resolution text, created timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(version,code) REFERENCES kb_entries
);
-- No submitted question, student identifier, credential or raw search log.
CREATE TABLE IF NOT EXISTS kb_snapshots (
 id bigserial PRIMARY KEY, version bigint NOT NULL REFERENCES kb_versions,
 audience text NOT NULL, stage text NOT NULL, topic text NOT NULL, node text NOT NULL,
 result jsonb NOT NULL, created timestamptz NOT NULL DEFAULT now()
);

-- proof/1. Only opaque references and projected results belong in v1 tasks.
CREATE TABLE IF NOT EXISTS proof_matters (
 id text PRIMARY KEY, scope_hash text NOT NULL, call_limit integer NOT NULL
 CHECK (call_limit BETWEEN 0 AND 2)
);
CREATE TABLE IF NOT EXISTS proof_requests (
 id text PRIMARY KEY, task_id text UNIQUE NOT NULL, matter text NOT NULL REFERENCES proof_matters,
 owner_id text NOT NULL, sender text NOT NULL, parent_id text REFERENCES tasks,
 version bigint NOT NULL REFERENCES kb_versions, edition_hash text NOT NULL,
 binding jsonb NOT NULL, work jsonb NOT NULL, signature text NOT NULL,
 expires timestamptz NOT NULL, revoked boolean NOT NULL DEFAULT false,
 created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS proof_attempts (
 matter text NOT NULL REFERENCES proof_matters, provider text NOT NULL REFERENCES models,
 request_id text NOT NULL REFERENCES proof_requests, trigger_name text NOT NULL,
 status text NOT NULL DEFAULT 'reserved', duration_ms integer, tokens integer,
 possible_charge boolean NOT NULL DEFAULT true, created timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(matter,provider)
);
CREATE TABLE IF NOT EXISTS proof_artifacts (
 id text PRIMARY KEY, request_id text UNIQUE NOT NULL REFERENCES proof_requests,
 report jsonb NOT NULL, graphs jsonb NOT NULL, source_node text, anchors jsonb NOT NULL,
 created timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE kb_entries ADD COLUMN IF NOT EXISTS released boolean NOT NULL DEFAULT true;
CREATE TABLE IF NOT EXISTS material_proofs (
 version bigint NOT NULL,code text NOT NULL,task text,artifact text,
 status text NOT NULL,graph jsonb,reason text, reused_from bigint,
 attempts integer NOT NULL DEFAULT 1, PRIMARY KEY(version,code),
 FOREIGN KEY(version,code) REFERENCES kb_entries(version,code)
);
CREATE TABLE IF NOT EXISTS material_checks (
 version bigint NOT NULL REFERENCES kb_versions, page integer NOT NULL,
 note text NOT NULL, created timestamptz DEFAULT now(), PRIMARY KEY(version,page)
);
CREATE INDEX IF NOT EXISTS kb_by_hash ON kb_entries(content_hash);
