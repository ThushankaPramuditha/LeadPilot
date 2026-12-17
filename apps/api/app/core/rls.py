"""Row-level security SQL for tenant tables (ARCHITECTURE.md §11, second layer).

Used by Alembic migrations. Keep these functions stable: past migrations call them.
A new behaviour needs a new function, not an edit.

Policy: a row is visible/writable when ``app.rls_bypass = 'on'`` (system work) or its
tenant column equals ``app.client_id``. Unset settings match nothing (fail closed).
FORCE makes the policy apply to the table owner too, which is the app's DB role.
"""

_PREDICATE = (
    "current_setting('app.rls_bypass', true) = 'on' "
    "OR {column} = NULLIF(current_setting('app.client_id', true), '')::uuid"
)


def enable_tenant_rls_sql(table: str, column: str = "client_id") -> list[str]:
    predicate = _PREDICATE.format(column=column)
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"CREATE POLICY tenant_isolation ON {table} USING ({predicate}) WITH CHECK ({predicate})",
    ]


def disable_tenant_rls_sql(table: str) -> list[str]:
    return [
        f"DROP POLICY IF EXISTS tenant_isolation ON {table}",
        f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
    ]


def enable_tenant_rls_with_global_sql(table: str, column: str = "client_id") -> list[str]:
    """Like enable_tenant_rls_sql, but rows with a NULL tenant column are global:
    every tenant can read them, only system sessions can write them."""
    write = _PREDICATE.format(column=column)
    read = f"{write} OR {column} IS NULL"
    return [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
        f"CREATE POLICY tenant_isolation ON {table} USING ({read}) WITH CHECK ({write})",
    ]
