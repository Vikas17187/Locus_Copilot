"""
Database initialization and management for Locus Copilot
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path

import bcrypt

try:
    import psycopg2
    PSYCOPG2_AVAILABLE = True
    INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg2.IntegrityError)
except ImportError:
    PSYCOPG2_AVAILABLE = False
    INTEGRITY_ERRORS = (sqlite3.IntegrityError,)

logger = logging.getLogger(__name__)

if os.getenv("VERCEL"):
    DB_PATH = Path("/tmp") / "locus_copilot.db"
    bundled_db = Path(__file__).parent / "locus_copilot.db"
    if not DB_PATH.exists() and bundled_db.exists():
        import shutil
        try:
            shutil.copy2(bundled_db, DB_PATH)
        except Exception as e:
            logger.warning(f"Failed to copy bundled db to /tmp: {e}")
else:
    DB_PATH = Path(__file__).parent / "locus_copilot.db"

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 72
MAX_BCRYPT_PASSWORD_BYTES = 72


def normalize_email(email: str) -> str:
    """Canonicalize email for uniqueness and authentication lookups."""
    return (email or "").strip().lower()


def password_exceeds_bcrypt_limit(password: str) -> bool:
    """Return True when password is too long for bcrypt (72-byte limit)."""
    if password is None:
        return False
    return len(password.encode("utf-8")) > MAX_BCRYPT_PASSWORD_BYTES


def password_length_is_valid(password: str) -> bool:
    """Return True when password length is within policy bounds (characters)."""
    if password is None:
        return False
    return MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH


def serialize_row(row):
    """Serialize row database columns, converting datetimes to ISO format."""
    if row is None:
        return None
    d = dict(row)
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


def translate_query(query: str) -> str:
    """Translate SQLite query syntax to PostgreSQL syntax."""
    if not query:
        return query
    
    # 1. Replace SQLite parameter placeholders (?) with Postgres (%s)
    query = query.replace("?", "%s")
    
    # 2. Convert SQLite AUTOINCREMENT to Postgres SERIAL
    query = query.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
    
    # 3. Remove SQLite unique index email collation before stripping generic COLLATE NOCASE
    query = query.replace("users(email COLLATE NOCASE)", "users(email)")

    # 4. Convert remaining COLLATE NOCASE (SQLite-specific)
    query = query.replace("COLLATE NOCASE", "")

    return query


class DatabaseConnection:
    def __init__(self, conn, is_postgres=False):
        self.conn = conn
        self.is_postgres = is_postgres

    def cursor(self):
        if self.is_postgres:
            import psycopg2.extras
            cursor = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            return PostgresCursorWrapper(cursor)
        else:
            return SQLiteCursorWrapper(self.conn.cursor())

    def commit(self):
        self.conn.commit()

    def close(self):
        self.conn.close()


class SQLiteCursorWrapper:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, params=None):
        if params is None:
            self.cursor.execute(query)
        else:
            self.cursor.execute(query, params)
        return self

    def executemany(self, query, params_list):
        self.cursor.executemany(query, params_list)
        return self

    def fetchone(self):
        res = self.cursor.fetchone()
        return serialize_row(res)

    def fetchall(self):
        return [serialize_row(r) for r in self.cursor.fetchall()]

    @property
    def lastrowid(self):
        return getattr(self.cursor, "lastrowid", None)


class PostgresCursorWrapper:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, params=None):
        translated = translate_query(query)
        if params is None:
            self.cursor.execute(translated)
        else:
            self.cursor.execute(translated, params)
        return self

    def executemany(self, query, params_list):
        translated = translate_query(query)
        self.cursor.executemany(translated, params_list)
        return self

    def fetchone(self):
        res = self.cursor.fetchone()
        return serialize_row(res)

    def fetchall(self):
        return [serialize_row(r) for r in self.cursor.fetchall()]

    @property
    def lastrowid(self):
        return getattr(self.cursor, "lastrowid", None)


def get_db_connection():
    """Get database connection (PostgreSQL if URL is set, else SQLite)"""
    db_url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or os.getenv("STORAGE_URL") or os.getenv("NEON_URL")
    if db_url:
        if not PSYCOPG2_AVAILABLE:
            raise RuntimeError("DATABASE_URL is configured but psycopg2 is not installed.")
        conn = psycopg2.connect(db_url)
        return DatabaseConnection(conn, is_postgres=True)
    else:
        if os.getenv("VERCEL"):
            logger.warning("WARNING: Vercel environment detected but PostgreSQL configuration (DATABASE_URL/POSTGRES_URL) is missing. Falling back to ephemeral SQLite at /tmp!")
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        return DatabaseConnection(conn, is_postgres=False)


def hash_password(password: str) -> str:
    """Hash password using bcrypt."""
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_pbkdf2_sha256(password: str, hashed: str) -> bool:
    """Verify legacy passlib pbkdf2-sha256 hashes using standard hashlib."""
    try:
        parts = hashed.split('$')
        if len(parts) < 5 or parts[1] != 'pbkdf2-sha256':
            return False
        rounds = int(parts[2])
        salt_str = parts[3]
        checksum_str = parts[4]
        
        # Decode custom passlib ab64
        salt = base64.b64decode(salt_str.replace('.', '+') + '=' * ((4 - len(salt_str) % 4) % 4))
        checksum = base64.b64decode(checksum_str.replace('.', '+') + '=' * ((4 - len(checksum_str) % 4) % 4))
        
        return hmac.compare_digest(
            hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds, dklen=32),
            checksum,
        )
    except Exception:
        return False


def _legacy_sha256_hash(password: str) -> str:
    """Legacy SHA256 hash for backward compatibility with older demo data."""
    return hashlib.sha256(password.encode()).hexdigest()

def init_database():
    """Initialize database with required tables"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Users table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            full_name TEXT,
            is_admin INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP
        )
    """)
    
    # Search history table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS searches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            locality_name TEXT,
            latitude REAL,
            longitude REAL,
            search_radius REAL,
            business_type TEXT,
            weights TEXT,
            result_count INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)
    
    # Saved preferences table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS saved_preferences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            preference_name TEXT,
            weights TEXT,
            business_type TEXT,
            search_radius REAL,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)
    
    # Favorite locations table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            location_id TEXT,
            location_name TEXT,
            latitude REAL,
            longitude REAL,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)
    
    # Localities table (for geospatial queries instead of massive JSON)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS localities (
            id TEXT PRIMARY KEY,
            name TEXT,
            lat REAL,
            lon REAL,
            data TEXT
        )
    """)

    # Contact messages table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS contact_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            subject TEXT,
            message TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Persistent key-value cache table (survives across serverless instances when DATABASE_URL is set)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS kv_cache (
            cache_key TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            expires_at REAL NOT NULL
        )
    """)
    
    conn.commit()

    # Indexes for query performance & canonical uniqueness
    index_sqls = [
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_nocase ON users(email COLLATE NOCASE)",
        "CREATE INDEX IF NOT EXISTS idx_searches_user_id ON searches(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_favorites_user_id ON favorites(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_preferences_user_id ON saved_preferences(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_localities_lat_lon ON localities(lat, lon)",
        "CREATE INDEX IF NOT EXISTS idx_contact_created_at ON contact_messages(created_at)",
        "CREATE INDEX IF NOT EXISTS idx_kv_cache_expires_at ON kv_cache(expires_at)",
    ]
    for idx_sql in index_sqls:
        try:
            cursor.execute(idx_sql)
            conn.commit()
        except INTEGRITY_ERRORS:
            conn.rollback() if hasattr(conn, "rollback") else None
        except Exception as e:
            logger.warning("Index creation notice (%s): %s", idx_sql, e)
    
    # Auto-seed localities table if empty
    try:
        cursor.execute("SELECT count(*) FROM localities")
        res = cursor.fetchone()
        count = list(res.values())[0] if hasattr(res, "values") else (res[0] if res else 0)
        if count == 0:
            json_path = Path(__file__).parent / "localities.json"
            if json_path.exists():
                import json
                with open(json_path, "r", encoding="utf-8") as f:
                    loc_data = json.load(f)
                records = [
                    (k, v.get("name", k), v.get("lat"), v.get("lon"), json.dumps(v))
                    for k, v in loc_data.get("localities", {}).items()
                    if v.get("lat") is not None and v.get("lon") is not None
                ]
                cursor.executemany("INSERT INTO localities (id, name, lat, lon, data) VALUES (?, ?, ?, ?, ?)", records)
                conn.commit()
                logger.info("Auto-seeded %d localities into database", len(records))
    except Exception as e:
        logger.warning(f"Locality auto-seed notice: {e}")

    # Seed demo account only in non-production or when explicitly enabled
    is_prod = bool(os.getenv("VERCEL") or os.getenv("ENV", "").lower() == "production")
    enable_demo = os.getenv("LOCUS_ENABLE_DEMO_USER", "").strip() == "1"
    if enable_demo or not is_prod:
        demo_email = normalize_email("demo@locuscopilot.com")
        cursor.execute("SELECT id FROM users WHERE lower(trim(email)) = ?", (demo_email,))
        if not cursor.fetchone():
            demo_pw = os.getenv("LOCUS_DEMO_PASSWORD", "").strip() or (
                "demo123" if not is_prod else secrets.token_urlsafe(16)
            )
            cursor.execute(
                """
                INSERT INTO users (email, password, full_name, is_admin, is_active)
                VALUES (?, ?, ?, ?, ?)
                """,
                (demo_email, hash_password(demo_pw), "Demo User", 0, 1),
            )
            conn.commit()

    # Create admin user only if not already present; never use a hardcoded weak default in production
    admin_email = normalize_email(os.getenv("LOCUS_ADMIN_EMAIL", "admin@locuscopilot.com"))
    admin_password = os.getenv("LOCUS_ADMIN_PASSWORD", "").strip()
    if admin_email:
        cursor.execute("SELECT id FROM users WHERE lower(trim(email)) = ?", (admin_email,))
        if not cursor.fetchone():
            if not admin_password:
                if os.getenv("LOCUS_STRICT_ENV", "").strip() == "1":
                    conn.close()
                    raise RuntimeError("LOCUS_ADMIN_PASSWORD must be set when LOCUS_STRICT_ENV=1.")
                admin_password = secrets.token_urlsafe(24)
                logger.critical(
                    "LOCUS_ADMIN_PASSWORD is unset; created admin %s with a random unprinted password. "
                    "Set LOCUS_ADMIN_PASSWORD in environment variables.",
                    admin_email,
                )
            cursor.execute(
                """
                INSERT INTO users (email, password, full_name, is_admin, is_active)
                VALUES (?, ?, ?, ?, ?)
                """,
                (admin_email, hash_password(admin_password), "System Administrator", 1, 1),
            )
            conn.commit()
            logger.info("Default admin created for %s", admin_email)

    conn.close()
    logger.info("Database initialized")

def get_all_localities_from_db() -> dict:
    """Fetch all localities from database for ML training or caching."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, data FROM localities")
    rows = cursor.fetchall()
    conn.close()
    
    import json
    localities = {}
    for row in rows:
        localities[row['id']] = json.loads(row['data'])
    return {"localities": localities}

# User functions
def create_user(email: str, password: str, full_name: str = "") -> dict:
    """Create a new user"""
    conn = None
    try:
        email = normalize_email(email)
        full_name = (full_name or "").strip()

        if not email:
            return {"success": False, "message": "Email is required"}

        if not password_length_is_valid(password) or password_exceeds_bcrypt_limit(password):
            return {
                "success": False,
                "message": f"Password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters (max 72 UTF-8 bytes).",
            }

        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT id FROM users WHERE lower(trim(email)) = ?", (email,))
        if cursor.fetchone():
            return {"success": False, "message": "Email already registered"}

        password_hash = hash_password(password)
        cursor.execute(
            """
            INSERT INTO users (email, password, full_name)
            VALUES (?, ?, ?)
            RETURNING id
            """,
            (email, password_hash, full_name),
        )

        row = cursor.fetchone()
        user_id = row["id"] if row else None
        conn.commit()

        return {"success": True, "user_id": user_id, "message": "User created successfully"}
    except INTEGRITY_ERRORS:
        return {"success": False, "message": "Email already registered"}
    except Exception as e:
        message = str(e)
        if "72 bytes" in message:
            return {
                "success": False,
                "message": f"Password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters (max 72 UTF-8 bytes).",
            }
        if any(term in message.lower() for term in ["unique constraint", "duplicate key", "already exists", "already registered"]):
            return {"success": False, "message": "Email already registered"}
        logger.warning("User registration error: %s", e)
        return {"success": False, "message": "Registration failed. Please try again."}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def get_user_by_id(user_id: int) -> dict:
    """Get user record by integer ID (for active/admin JWT re-verification)."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, email, full_name, is_admin, is_active, created_at, last_login FROM users WHERE id = ?", (user_id,))
        user = cursor.fetchone()
        return dict(user) if user else None
    finally:
        conn.close()


def get_user_by_email(email: str) -> dict:
    """Get user by email"""
    canonical_email = normalize_email(email)
    if not canonical_email:
        return None

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE lower(trim(email)) = ?", (canonical_email,))
        user = cursor.fetchone()
        return dict(user) if user else None
    finally:
        conn.close()


def verify_password(email: str, password: str) -> bool:
    """Verify user password with constant-time comparisons and auto-upgrade legacy hashes."""
    if not password:
        return False
    user = get_user_by_email(email)
    if not user:
        return False

    stored = user.get("password") or ""
    if not stored:
        return False

    if stored.startswith("$2"):
        if password_exceeds_bcrypt_limit(password):
            return False
        try:
            return bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8"))
        except Exception:
            return False

    if stored.startswith("$pbkdf2-sha256$"):
        if verify_pbkdf2_sha256(password, stored):
            _upgrade_password_hash(user["id"], password)
            return True
        return False

    # Backward compatibility: legacy unsalted SHA256 (constant-time compare + immediate bcrypt upgrade)
    legacy_match = hmac.compare_digest(stored, _legacy_sha256_hash(password))
    if legacy_match:
        _upgrade_password_hash(user["id"], password)
    return legacy_match


def _upgrade_password_hash(user_id: int, password: str) -> None:
    conn = None
    try:
        if password_exceeds_bcrypt_limit(password):
            return
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET password = ? WHERE id = ?", (hash_password(password), user_id))
        conn.commit()
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

def update_last_login(user_id: int):
    """Update last login timestamp"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?", (user_id,))
        conn.commit()
    finally:
        conn.close()

# Search history functions
def save_search(user_id: int, locality_name: str, lat: float, lon: float, 
                radius: float, business_type: str, weights: dict, result_count: int) -> bool:
    """Save search to history (dual-written to SQLite/Postgres and Firestore)."""
    remote_ok = False
    local_ok = False
    try:
        from .firestore_db import firestore_save_search
    except ImportError:
        try:
            from firestore_db import firestore_save_search
        except ImportError:
            firestore_save_search = None

    if firestore_save_search:
        try:
            remote_ok = bool(firestore_save_search(user_id, locality_name, lat, lon, radius, business_type, weights, result_count))
        except Exception as e:
            logger.warning("Firestore save_search notice: %s", e)

    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO searches 
            (user_id, locality_name, latitude, longitude, search_radius, business_type, weights, result_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, locality_name, lat, lon, radius, business_type, json.dumps(weights), result_count),
        )
        conn.commit()
        local_ok = True
    except Exception as e:
        logger.warning("Local DB save_search notice: %s", e)
    finally:
        if conn is not None:
            conn.close()
    return local_ok or remote_ok

def get_user_searches(user_id: int, limit: int = 50) -> list:
    """Get user search history"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM searches WHERE user_id = ? 
        ORDER BY created_at DESC 
        LIMIT ?
    """, (user_id, limit))
    
    searches = [dict(row) for row in cursor.fetchall()]
    conn.close()
    
    import json
    for search in searches:
        if isinstance(search.get('weights'), str):
            try:
                search['weights'] = json.loads(search['weights'])
            except Exception:
                pass

    if (not searches or os.getenv("VERCEL")):
        try:
            from .firestore_db import firestore_get_user_searches
        except ImportError:
            try:
                from firestore_db import firestore_get_user_searches
            except ImportError:
                firestore_get_user_searches = None
        if firestore_get_user_searches:
            f_searches = firestore_get_user_searches(user_id, limit)
            if f_searches:
                return f_searches
    
    return searches

# Saved preferences functions
def save_preference(user_id: int, preference_name: str, weights: dict, 
                   business_type: str = None, search_radius: float = 5.0, description: str = "") -> bool:
    """Save a search preference (dual-written to SQLite/Postgres and Firestore)."""
    remote_ok = False
    local_ok = False
    try:
        from .firestore_db import firestore_save_preference
    except ImportError:
        try:
            from firestore_db import firestore_save_preference
        except ImportError:
            firestore_save_preference = None

    if firestore_save_preference:
        try:
            remote_ok = bool(firestore_save_preference(user_id, preference_name, weights, business_type, search_radius, description))
        except Exception as e:
            logger.warning("Firestore save_preference notice: %s", e)

    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO saved_preferences 
            (user_id, preference_name, weights, business_type, search_radius, description)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, preference_name, json.dumps(weights), business_type, search_radius, description),
        )
        conn.commit()
        local_ok = True
    except Exception as e:
        logger.warning("Local DB save_preference notice: %s", e)
    finally:
        if conn is not None:
            conn.close()
    return local_ok or remote_ok

def get_user_preferences(user_id: int) -> list:
    """Get user saved preferences"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM saved_preferences WHERE user_id = ?
        ORDER BY created_at DESC
    """, (user_id,))
    
    prefs = [dict(row) for row in cursor.fetchall()]
    conn.close()
    
    import json
    for pref in prefs:
        if isinstance(pref.get('weights'), str):
            try:
                pref['weights'] = json.loads(pref['weights'])
            except Exception:
                pass

    if (not prefs or os.getenv("VERCEL")):
        try:
            from .firestore_db import firestore_get_user_preferences
        except ImportError:
            try:
                from firestore_db import firestore_get_user_preferences
            except ImportError:
                firestore_get_user_preferences = None
        if firestore_get_user_preferences:
            f_prefs = firestore_get_user_preferences(user_id)
            if f_prefs:
                return f_prefs
    
    return prefs

def delete_preference(pref_id, user_id: int) -> bool:
    """Delete a saved weight preset owned by user_id."""
    conn = None
    try:
        numeric_id = int(pref_id)
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM saved_preferences WHERE id = ? AND user_id = ?",
            (numeric_id, user_id),
        )
        deleted = getattr(cursor.cursor, "rowcount", 0) > 0
        conn.commit()
        return deleted
    except Exception as e:
        logger.warning("Local DB delete_preference notice: %s", e)
        return False
    finally:
        if conn is not None:
            conn.close()


# Favorites functions
def favorite_exists(user_id: int, location_id: str) -> bool:
    """Return True if location_id is already saved by user_id."""
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM favorites WHERE user_id = ? AND location_id = ? LIMIT 1",
            (user_id, str(location_id)),
        )
        return cursor.fetchone() is not None
    except Exception:
        return False
    finally:
        if conn is not None:
            conn.close()


def add_favorite(user_id: int, location_id: str, location_name: str, 
                lat: float, lon: float, notes: str = "") -> bool:
    """Add location to favorites, skipping duplicates per (user_id, location_id)."""
    if favorite_exists(user_id, location_id):
        return True
    remote_ok = False
    local_ok = False
    try:
        from .firestore_db import firestore_add_favorite
    except ImportError:
        try:
            from firestore_db import firestore_add_favorite
        except ImportError:
            firestore_add_favorite = None

    if firestore_add_favorite:
        try:
            remote_ok = bool(firestore_add_favorite(user_id, location_id, location_name, lat, lon, notes))
        except Exception as e:
            logger.warning("Firestore add_favorite notice: %s", e)

    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO favorites (user_id, location_id, location_name, latitude, longitude, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, location_id, location_name, lat, lon, notes),
        )
        conn.commit()
        local_ok = True
    except Exception as e:
        logger.warning("Local DB add_favorite notice: %s", e)
    finally:
        if conn is not None:
            conn.close()
    return local_ok or remote_ok

def get_user_favorites(user_id: int) -> list:
    """Get user favorite locations"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM favorites WHERE user_id = ?
        ORDER BY created_at DESC
    """, (user_id,))
    
    favorites = [dict(row) for row in cursor.fetchall()]
    conn.close()
    
    if (not favorites or os.getenv("VERCEL")):
        try:
            from .firestore_db import firestore_get_user_favorites
        except ImportError:
            try:
                from firestore_db import firestore_get_user_favorites
            except ImportError:
                firestore_get_user_favorites = None
        if firestore_get_user_favorites:
            f_favs = firestore_get_user_favorites(user_id)
            if f_favs:
                return f_favs
                
    return favorites

def remove_favorite(favorite_id, user_id: int = None) -> bool:
    """Remove favorite location, verifying ownership in both local DB and Firestore."""
    remote_ok = False
    local_ok = False
    try:
        from .firestore_db import firestore_remove_favorite
    except ImportError:
        try:
            from firestore_db import firestore_remove_favorite
        except ImportError:
            firestore_remove_favorite = None

    if firestore_remove_favorite and user_id is not None:
        try:
            remote_ok = bool(firestore_remove_favorite(str(favorite_id), user_id=user_id))
        except Exception as e:
            logger.warning("Firestore remove_favorite notice: %s", e)

    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            numeric_id = int(favorite_id)
            if user_id is not None:
                cursor.execute("DELETE FROM favorites WHERE id = ? AND user_id = ?", (numeric_id, user_id))
            else:
                cursor.execute("DELETE FROM favorites WHERE id = ?", (numeric_id,))
        except (ValueError, TypeError):
            if user_id is not None:
                cursor.execute("DELETE FROM favorites WHERE location_id = ? AND user_id = ?", (str(favorite_id), user_id))
            else:
                cursor.execute("DELETE FROM favorites WHERE location_id = ?", (str(favorite_id),))
        local_ok = getattr(cursor.cursor, "rowcount", 0) > 0
        conn.commit()
    except Exception as e:
        logger.warning("Local DB remove_favorite notice: %s", e)
    finally:
        if conn is not None:
            conn.close()
    return local_ok or remote_ok

# Admin functions
def get_all_users() -> list:
    """Get all users (admin only)"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, email, full_name, is_admin, is_active, created_at, last_login 
        FROM users 
        ORDER BY created_at DESC
    """)
    
    users = [dict(row) for row in cursor.fetchall()]
    conn.close()
    
    return users

def get_user_stats() -> dict:
    """Get system statistics"""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Total users
    cursor.execute("SELECT COUNT(*) as count FROM users WHERE is_active = 1")
    total_users = dict(cursor.fetchone())['count']
    
    # Total searches
    cursor.execute("SELECT COUNT(*) as count FROM searches")
    total_searches = dict(cursor.fetchone())['count']
    
    # Total favorites
    cursor.execute("SELECT COUNT(*) as count FROM favorites")
    total_favorites = dict(cursor.fetchone())['count']
    
    # Active today
    cursor.execute("""
        SELECT COUNT(DISTINCT user_id) as count FROM searches 
        WHERE DATE(created_at) = CURRENT_DATE
    """)
    active_today = dict(cursor.fetchone())['count']
    
    conn.close()
    
    return {
        "total_users": total_users,
        "total_searches": total_searches,
        "total_favorites": total_favorites,
        "active_today": active_today
    }

def deactivate_user(user_id: int) -> bool:
    """Deactivate user account; returns True if a matching user row was updated."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET is_active = 0 WHERE id = ?", (user_id,))
        updated = getattr(cursor.cursor, "rowcount", 0) > 0
        conn.commit()
        return updated
    finally:
        conn.close()


def activate_user(user_id: int) -> bool:
    """Reactivate user account; returns True if a matching user row was updated."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET is_active = 1 WHERE id = ?", (user_id,))
        updated = getattr(cursor.cursor, "rowcount", 0) > 0
        conn.commit()
        return updated
    finally:
        conn.close()

# ==================== CONTACT MESSAGES ====================

def save_contact_message(name: str, email: str, subject: str, message: str) -> dict:
    """Save contact message to local database and sync to Firestore."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO contact_messages (name, email, subject, message)
        VALUES (?, ?, ?, ?)
    """, (name, email, subject, message))
    conn.commit()
    msg_id = cursor.lastrowid
    conn.close()

    # Dual-sync to Firestore
    try:
        try:
            from .firestore_db import firestore_save_contact_message
        except ImportError:
            from firestore_db import firestore_save_contact_message
        firestore_save_contact_message(name, email, subject, message)
    except Exception as e:
        logger.warning(f"Firestore contact sync failed: {e}")

    return {
        "id": msg_id,
        "name": name,
        "email": email,
        "subject": subject,
        "message": message,
        "created_at": datetime.now().isoformat()
    }

def get_contact_messages(limit: int = 50) -> list:
    """Retrieve contact messages from Firestore (preferred) or SQLite fallback."""
    try:
        try:
            from .firestore_db import firestore_get_contact_messages
        except ImportError:
            from firestore_db import firestore_get_contact_messages
        remote = firestore_get_contact_messages(limit=limit)
        if remote:
            return remote
    except Exception as e:
        logger.warning(f"Firestore get contacts failed, falling back to SQLite: {e}")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM contact_messages ORDER BY created_at DESC LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [serialize_row(row) for row in rows]

# ==================== PERSISTENT KV CACHE ====================

def get_kv_cache(cache_key: str) -> dict:
    """Return cached JSON dict when present and unexpired, else None."""
    import time
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT payload, expires_at FROM kv_cache WHERE cache_key = ?",
            (cache_key,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        expires_at = float(row.get("expires_at") or 0)
        if expires_at <= time.time():
            try:
                cursor.execute("DELETE FROM kv_cache WHERE cache_key = ?", (cache_key,))
                conn.commit()
            except Exception:
                pass
            return None
        return json.loads(row["payload"])
    except Exception as e:
        logger.debug("kv_cache get notice (%s): %s", cache_key, e)
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def set_kv_cache(cache_key: str, payload: dict, ttl_seconds: int = 14 * 86400) -> bool:
    """Upsert a JSON dict into kv_cache and prune expired entries opportunistically."""
    import time
    now = time.time()
    expires_at = now + float(ttl_seconds)
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        raw = json.dumps(payload)
        if conn.is_postgres:
            cursor.execute(
                """
                INSERT INTO kv_cache (cache_key, payload, expires_at)
                VALUES (?, ?, ?)
                ON CONFLICT (cache_key) DO UPDATE SET payload = EXCLUDED.payload, expires_at = EXCLUDED.expires_at
                """,
                (cache_key, raw, expires_at),
            )
        else:
            cursor.execute(
                "INSERT OR REPLACE INTO kv_cache (cache_key, payload, expires_at) VALUES (?, ?, ?)",
                (cache_key, raw, expires_at),
            )
        cursor.execute("DELETE FROM kv_cache WHERE expires_at <= ?", (now,))
        conn.commit()
        return True
    except Exception as e:
        logger.debug("kv_cache set notice (%s): %s", cache_key, e)
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    init_database()
