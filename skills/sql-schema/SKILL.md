---
name: sql-schema
description: SQL: schema, indexes, migrations, EXPLAIN, tuning
---

# SQL schema and queries

## Schema

- Types: `bigint` ids, `timestamptz` for time, `numeric` for money,
  `jsonb` for flexible blobs.
- Keys: primary key, unique on natural keys, foreign keys with the
  right `ON DELETE` (cascade only where it is truly owned).
- Constraints in the database: not null, check, unique -- not only in
  app code.

## Indexes

- One on every FK column and every column used in `WHERE`/`ORDER BY`
  patterns.
- Composite: order matters -- leading column is the equality filter.
- Partial: `CREATE INDEX ... WHERE status = 'open'` for hot subsets.
- Always read the plan: `EXPLAIN (ANALYZE, BUFFERS) <query>`; look for
  seq scan on a big table and for a high `rows` estimate gap.

## Migrations

- One change per file, forward + rollback, name with a date prefix;
  never edit an applied migration; add a column nullable or with a
  default in the same transaction where the version supports it.
- Test the up and down on a copy before prod.

## Queries

- `ON CONFLICT DO NOTHING` for idempotent inserts; `RETURNING` for ids.
- Avoid `SELECT *` in application code; paginate with keyset
  (`WHERE (created_at, id) < ($1, $2) ORDER BY ... LIMIT 50`).
- Slow query: `pg_stat_statements`, `EXPLAIN` timing, then an index or
  a rewrite -- measure again.

## Output

The migration, the plan before/after, and the timing change.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `edit`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
