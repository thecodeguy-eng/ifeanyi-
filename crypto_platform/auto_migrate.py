"""Apply pending database migrations when the app starts on Vercel.

There is no shell on Vercel to run `manage.py migrate` against the live
database, and setup.sh's build-time migrate cannot be relied on (it does not
stop the build on failure, and silently targets SQLite if DATABASE_URL is not
visible at build time). So each new instance checks on startup and applies
anything outstanding, then creates any missing database-cache tables.

- Cheap when there is nothing to do: one query against django_migrations and
  one table listing, then it returns.
- Safe with many instances starting at once: on PostgreSQL the work runs in
  one transaction holding an advisory lock, so only one instance migrates and
  the rest wait, then find nothing left to do. A transaction-scoped lock also
  works through Supabase's transaction-mode pooler.
- Never takes the site down: any error is logged and the app starts anyway.

Turn it off by setting AUTO_MIGRATE=0 in the Vercel environment variables.
"""
import contextlib
import logging
import os

logger = logging.getLogger(__name__)

# Arbitrary constant identifying this app's migration lock in pg_advisory locks.
_LOCK_ID = 731920441


def _should_run():
    flag = os.environ.get('AUTO_MIGRATE')
    if flag is not None:
        return flag.strip().lower() in ('1', 'true', 'yes', 'on')
    return bool(os.environ.get('VERCEL'))  # on by default only on Vercel


def _pending_migrations(connection):
    from django.db.migrations.executor import MigrationExecutor
    executor = MigrationExecutor(connection)
    return executor.migration_plan(executor.loader.graph.leaf_nodes())


def _missing_cache_tables(connection):
    from django.conf import settings
    existing = set(connection.introspection.table_names())
    return [
        cfg['LOCATION'] for cfg in settings.CACHES.values()
        if cfg.get('BACKEND', '').endswith('DatabaseCache') and cfg.get('LOCATION') not in existing
    ]


def run_pending_migrations():
    """Apply outstanding migrations and create cache tables. Never raises."""
    if not _should_run():
        return

    from django.core.management import call_command
    from django.db import connection, transaction

    try:
        if not _pending_migrations(connection) and not _missing_cache_tables(connection):
            return

        is_postgres = connection.vendor == 'postgresql'
        # SQLite's schema editor refuses to run inside an outer transaction.
        outer = transaction.atomic() if is_postgres else contextlib.nullcontext()
        with outer:
            if is_postgres:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT pg_advisory_xact_lock(%s)', [_LOCK_ID])

            # Re-check under the lock: another instance may have just finished.
            pending = _pending_migrations(connection)
            if pending:
                names = ', '.join(f'{m.app_label}.{m.name}' for m, _ in pending)
                logger.warning('Auto-migrate: applying %s', names)
                call_command('migrate', interactive=False, verbosity=1)
                logger.warning('Auto-migrate: done')

            if _missing_cache_tables(connection):
                call_command('createcachetable')
    except Exception:
        logger.exception('Auto-migrate failed; the app will start without it')
    finally:
        # Don't keep this startup connection open into request handling.
        connection.close()
