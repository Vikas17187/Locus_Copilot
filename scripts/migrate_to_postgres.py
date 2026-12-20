"""
Migrate localities from api/localities.json into PostgreSQL atomically.
Usage:
  DATABASE_URL="postgres://..." python scripts/migrate_to_postgres.py --confirm
"""

import json
import math
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

sys.path.insert(0, str(Path(__file__).parent.parent))

from api.database import get_db_connection, init_database


def migrate(confirmed: bool = False):
    conn = get_db_connection()
    try:
        if not conn.is_postgres:
            print("ABORT: Not connected to PostgreSQL. Set DATABASE_URL first (SQLite was NOT modified).")
            sys.exit(1)

        if not confirmed:
            print("ABORT: Refusing destructive localities table replacement without --confirm.")
            sys.exit(1)

        print("Connected to PostgreSQL. Ensuring schema...")
        init_database()

        json_path = Path(__file__).parent.parent / "api" / "localities.json"
        if not json_path.exists():
            print(f"Error: {json_path} not found.")
            sys.exit(1)

        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        localities = data.get("localities", {})
        if not localities:
            print("No localities found in JSON.")
            sys.exit(1)

        rows = []
        for loc_id, loc_data in localities.items():
            name = loc_data.get("name", "Unknown")
            lat = loc_data.get("lat")
            lon = loc_data.get("lon")
            if lat is None or lon is None:
                continue
            try:
                flat, flon = float(lat), float(lon)
            except (ValueError, TypeError):
                continue
            if not (math.isfinite(flat) and math.isfinite(flon)):
                continue
            if not (-90.0 <= flat <= 90.0 and -180.0 <= flon <= 180.0):
                continue
            rows.append((loc_id, name, flat, flon, json.dumps(loc_data)))

        if not rows:
            print("No valid locality rows to migrate.")
            sys.exit(1)

        import psycopg2.extras

        cursor = conn.cursor()
        raw_conn = getattr(conn, "conn", None)
        raw_cursor = getattr(cursor, "cursor", cursor)

        # Single transaction: rollback leaves previous table contents intact on failure
        try:
            cursor.execute("DELETE FROM localities")
            psycopg2.extras.execute_values(
                raw_cursor,
                "INSERT INTO localities (id, name, lat, lon, data) VALUES %s",
                rows,
                page_size=2000,
            )
            raw_conn.commit() if raw_conn else conn.commit()
        except Exception:
            if raw_conn:
                raw_conn.rollback()
            raise

        print(f"Migrated {len(rows)} localities to PostgreSQL.")
    finally:
        conn.close()


if __name__ == "__main__":
    migrate(confirmed="--confirm" in sys.argv)
