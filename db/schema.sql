-- Homing schema. Frozen contract for all lanes. No foreign keys on purpose:
-- lanes and tests insert rows in any order; integrity rules live in the gate and executor.

create table leads (
    lead_id        text primary key,
    region         text not null default '',
    persona        jsonb not null default '{}',
    channels       jsonb not null default '[]',
    status         text not null default 'new'
                   check (status in ('new','engaged','offered','maybe','won','refused','opted_out','frozen')),
    owner          text not null default 'agent' check (owner in ('agent','human')),
    touches        int not null default 0,
    close_asked    boolean not null default false,
    last_touch_day int,
    handoff        boolean not null default false,
    handoff_at     timestamptz,
    priority       real,
    why_now        text,
    created_at     timestamptz not null default now(),
    updated_at     timestamptz not null default now()
);

create table consents (
    lead_id         text not null,
    channel         text not null check (channel in ('voice','whatsapp','email')),
    state           text not null default 'unknown' check (state in ('ok','opted_out','unknown')),
    source_event_id text,
    updated_at      timestamptz not null default now(),
    primary key (lead_id, channel)
);

create table events (
    event_id     text primary key,
    lead_id      text,
    type         text not null,
    channel      text,
    text         text,
    sim_day      int not null,
    payload      jsonb not null default '{}',
    processed_at timestamptz,
    created_at   timestamptz not null default now()
);
create index events_lead_idx on events (lead_id);

create table messages (
    id          bigserial primary key,
    lead_id     text not null,
    channel     text not null,
    direction   text not null check (direction in ('in','out')),
    text        text,
    sim_day     int not null,
    decision_id bigint,
    event_id    text,
    created_at  timestamptz not null default now()
);
create index messages_lead_idx on messages (lead_id, id);

-- append-only
create table twin_snapshots (
    id             bigserial primary key,
    lead_id        text not null,
    sim_day        int not null,
    beliefs        jsonb not null,
    entropy        real,
    p_yes          real,
    cause_event_id text,
    created_at     timestamptz not null default now()
);
create index twin_snapshots_lead_idx on twin_snapshots (lead_id, id desc);

-- "values" is a reserved word in Postgres: always quote it in SQL.
create table decisions (
    id              bigserial primary key,
    lead_id         text not null,
    sim_day         int not null,
    action_type     text not null
                    check (action_type in ('ask','offer','follow_up','confirm_order','call','human_message','wait')),
    channel         text,
    goal            text,
    ticket_type     text,
    source          text not null default 'agent' check (source in ('agent','human')),
    "values"        jsonb not null default '{}',
    predicted       jsonb not null default '{}',
    actual          text,
    brier           real,
    request         jsonb,
    body_hash       text,
    idem_key        text unique,
    -- null until the gate runs; only record_pending sets 'pending', and only with a request body
    status          text check (status in ('pending','dispatched','done','denied','dead')),
    deny_reason     text,
    attempts        int not null default 0,
    next_attempt_at timestamptz,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    check (status is distinct from 'pending' or request is not null)
);
create index decisions_lead_idx on decisions (lead_id, id desc);
create index decisions_pending_idx on decisions (status, next_attempt_at) where status = 'pending';

create table quotes (
    quote_id    text primary key,
    lead_id     text not null,
    ticket_type text not null,
    price       numeric(12,2) not null,
    currency    text not null,
    expires_day int,
    raw         jsonb not null default '{}',
    decision_id bigint,
    created_at  timestamptz not null default now()
);
create index quotes_lead_idx on quotes (lead_id, created_at desc);

create table orders (
    id           bigserial primary key,
    lead_id      text not null unique,
    quote_id     text not null,
    yes_event_id text not null,
    decision_id  bigint,
    order_id     text,
    status       text not null default 'confirmed',
    raw          jsonb not null default '{}',
    created_at   timestamptz not null default now()
);

create table crm_notes (
    id         bigserial primary key,
    lead_id    text not null,
    kind       text not null check (kind in ('auto','handoff_brief')),
    body       text not null,
    synced_at  timestamptz,
    created_at timestamptz not null default now()
);
create index crm_notes_lead_idx on crm_notes (lead_id, id desc);

-- latest row is the current policy set
create table policies (
    id         bigserial primary key,
    body       jsonb not null,
    fetched_at timestamptz not null default now()
);

create table llm_calls (
    id            bigserial primary key,
    role          text not null,
    model         text not null,
    tokens_in     int not null default 0,
    tokens_out    int not null default 0,
    tokens_cached int not null default 0,
    duration_ms   int,
    cost_usd      numeric(12,6) not null default 0,
    lead_id       text,
    error         text,
    created_at    timestamptz not null default now()
);

create table panel_queries (
    id          bigserial primary key,
    idea        text not null,
    status      text not null default 'new' check (status in ('new','running','done','failed')),
    report      jsonb,
    error       text,
    created_at  timestamptz not null default now(),
    answered_at timestamptz
);

create table panel_answers (
    id         bigserial primary key,
    query_id   bigint not null,
    lead_id    text not null,
    p_buy      real,
    p_maybe    real,
    p_no       real,
    detail     jsonb not null default '{}',
    created_at timestamptz not null default now()
);
create index panel_answers_query_idx on panel_answers (query_id);

-- cursor, flags (paused), response model weights
create table kv (
    key        text primary key,
    value      jsonb not null,
    updated_at timestamptz not null default now()
);

-- hash-chained gate verdicts
create table gate_log (
    id          bigserial primary key,
    decision_id bigint,
    lead_id     text,
    verdict     text not null check (verdict in ('approved','denied')),
    rule        text,
    reason      text,
    prev_hash   text,
    hash        text not null,
    created_at  timestamptz not null default now(),
    -- a concurrent double-append fails instead of forking the chain (also for the null-prev_hash genesis row)
    unique nulls not distinct (prev_hash)
);

create table human_commands (
    id         bigserial primary key,
    lead_id    text not null,
    kind       text not null check (kind in ('take','release','message')),
    channel    text,
    text       text,
    status     text not null default 'new' check (status in ('new','done','denied')),
    result     text,
    created_at timestamptz not null default now()
);
create index human_commands_new_idx on human_commands (id) where status = 'new';

create table incidents (
    id         bigserial primary key,
    lead_id    text,
    kind       text not null,
    detail     jsonb not null default '{}',
    created_at timestamptz not null default now()
);
