"""Clear HiveFlow development records only. Preview by default."""
import argparse
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import _resolve_config, models, tracker_models  # noqa: E402,F401
from app.extensions import db  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    cfg = _resolve_config(None)
    if cfg.ENV_NAME != "development" or getattr(cfg, "HOSTED", False):
        raise SystemExit("Refusing non-development configuration.")
    engine = create_engine(cfg.SQLALCHEMY_DATABASE_URI, connect_args={"connect_timeout": 5})
    if engine.dialect.name != "postgresql":
        raise SystemExit("Only development PostgreSQL is supported.")
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        tables = set(inspect(conn).get_table_names(schema="public"))
        required = {"user", "task", "organization", "project", "org_member", "alembic_version"}
        if not required <= tables:
            raise SystemExit("Missing HiveFlow tables. No changes.")
        names = sorted(set(db.metadata.tables) & tables)
        quoted = ['public.' + engine.dialect.identifier_preparer.quote_identifier(t) for t in names]
        def counts():
            return {t: conn.exec_driver_sql(f"SELECT count(*) FROM {q}").scalar_one()
                    for t, q in zip(names, quoted)}

        print("Development target:", engine.url.host, engine.url.database)
        before = counts()
        print("Rows:", before)
        if not args.apply or not sum(before.values()):
            print("No changes.")
            return
        if input("Verify the database above. Type RESET to erase those rows: ") != "RESET":
            raise SystemExit("Cancelled.")
        conn.exec_driver_sql("TRUNCATE TABLE " + ", ".join(quoted) + " CONTINUE IDENTITY RESTRICT")
        if any(counts().values()):
            raise SystemExit("Verification failed. Rolling back.")
    print(f"Committed. Verified {len(names)} empty app tables. Migration history preserved.")


if __name__ == "__main__":
    try:
        main()
    except SQLAlchemyError as error:
        raise SystemExit(f"Database error ({type(error).__name__}). Reset not confirmed.") from None
