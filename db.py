import os
import pandas as pd

# Ordered column names matching manufacturing.csv and application data structures
CSV_COLUMNS = [
    "Record ID",
    "Date",
    "Machine ID",
    "Product",
    "Shift",
    "Energy interval start",
    "Energy interval end",
    "Production interval start",
    "Production interval end",
    "Energy consumed (kWh)",
    "Units produced",
    "Maintenance status",
    "Maintenance date",
    "Maintenance description",
]

# Mapping between DataFrame/CSV columns and PostgreSQL column names
PG_COLUMNS = [
    "record_id",
    "record_date",
    "machine_id",
    "product",
    "shift",
    "energy_interval_start",
    "energy_interval_end",
    "production_interval_start",
    "production_interval_end",
    "energy_consumed",
    "units_produced",
    "maintenance_status",
    "maintenance_date",
    "maintenance_description",
]

DF_TO_PG = dict(zip(CSV_COLUMNS, PG_COLUMNS))
PG_TO_DF = dict(zip(PG_COLUMNS, CSV_COLUMNS))


def _normalize_dsn(dsn):
    """Normalize postgres:// URLs to postgresql:// for psycopg2."""
    if not dsn:
        return None
    text = str(dsn).strip()
    if text.startswith("postgres://"):
        return "postgresql://" + text[len("postgres://"):]
    return text


def get_database_url():
    """Resolve PostgreSQL connection string from environment or Streamlit secrets."""
    env_url = _normalize_dsn(os.environ.get("DATABASE_URL"))
    if env_url:
        return env_url

    try:
        import streamlit as st

        if "DATABASE_URL" in st.secrets:
            return _normalize_dsn(st.secrets["DATABASE_URL"])

        for section in ("postgres", "postgresql"):
            if section in st.secrets:
                cfg = st.secrets[section]
                if "url" in cfg:
                    return _normalize_dsn(cfg["url"])
                host = cfg.get("host", "localhost")
                port = cfg.get("port", 5432)
                dbname = cfg.get("dbname") or cfg.get("database") or "postgres"
                user = cfg.get("user") or cfg.get("username") or "postgres"
                password = cfg.get("password", "")
                sslmode = cfg.get("sslmode", "require")
                return f"postgresql://{user}:{password}@{host}:{port}/{dbname}?sslmode={sslmode}"

        if "connections" in st.secrets and "postgresql" in st.secrets["connections"]:
            cfg = st.secrets["connections"]["postgresql"]
            if "url" in cfg:
                return _normalize_dsn(cfg["url"])
            host = cfg.get("host", "localhost")
            port = cfg.get("port", 5432)
            dbname = cfg.get("database") or cfg.get("dbname") or "postgres"
            user = cfg.get("username") or cfg.get("user") or "postgres"
            password = cfg.get("password", "")
            sslmode = cfg.get("sslmode", "require")
            return f"postgresql://{user}:{password}@{host}:{port}/{dbname}?sslmode={sslmode}"
    except Exception:
        pass

    return None


def _connect_pg():
    """Open a psycopg2 connection using the configured PostgreSQL DSN."""
    dsn = get_database_url()
    if not dsn:
        return None
    import psycopg2

    return psycopg2.connect(dsn, connect_timeout=8)


def _ensure_table(conn):
    """Create the manufacturing_records table and date index if they do not exist."""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS manufacturing_records (
                sort_order SERIAL,
                record_id VARCHAR(32) PRIMARY KEY,
                record_date VARCHAR(16) NOT NULL,
                machine_id VARCHAR(32) NOT NULL,
                product VARCHAR(64) NOT NULL,
                shift VARCHAR(32) NOT NULL,
                energy_interval_start VARCHAR(32) NOT NULL,
                energy_interval_end VARCHAR(32) NOT NULL,
                production_interval_start VARCHAR(32) NOT NULL,
                production_interval_end VARCHAR(32) NOT NULL,
                energy_consumed VARCHAR(32) DEFAULT '',
                units_produced VARCHAR(32) DEFAULT '',
                maintenance_status VARCHAR(64) DEFAULT 'Normal',
                maintenance_date VARCHAR(32) DEFAULT '',
                maintenance_description TEXT DEFAULT '',
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_manufacturing_records_date
            ON manufacturing_records (record_date);
            """
        )
    conn.commit()


def _row_to_pg_tuple(row_dict):
    """Convert a CSV-keyed dict into an ordered tuple matching PG_COLUMNS."""
    values = []
    for col in CSV_COLUMNS:
        val = row_dict.get(col, "")
        if val is None or (isinstance(val, float) and pd.isna(val)):
            values.append("")
        else:
            text = str(val).strip()
            values.append("" if text.lower() == "nan" else text)
    return tuple(values)


def _seed_postgres_from_df(conn, df):
    """Insert initial synthetic DataFrame rows into an empty PostgreSQL table."""
    from psycopg2.extras import execute_values

    rows = [_row_to_pg_tuple(row.to_dict()) for _, row in df.iterrows()]
    cols_sql = ", ".join(PG_COLUMNS)
    with conn.cursor() as cur:
        execute_values(
            cur,
            f"INSERT INTO manufacturing_records ({cols_sql}) VALUES %s ON CONFLICT (record_id) DO NOTHING",
            rows,
        )
    conn.commit()


def get_storage_status():
    """Return active storage backend status for UI indicators and diagnostics."""
    dsn = get_database_url()
    if not dsn:
        return {
            "backend": "CSV",
            "connected": False,
            "detail": "Local CSV storage (set DATABASE_URL or Streamlit secrets for PostgreSQL)",
        }
    try:
        conn = _connect_pg()
        try:
            _ensure_table(conn)
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM manufacturing_records;")
                count = cur.fetchone()[0]
            return {
                "backend": "PostgreSQL",
                "connected": True,
                "detail": f"PostgreSQL connected ({count} records)",
            }
        finally:
            conn.close()
    except Exception as exc:
        return {
            "backend": "CSV (Fallback)",
            "connected": False,
            "detail": f"PostgreSQL unavailable ({exc}); using local CSV fallback",
        }


def load_records_df(csv_file, seed_builder_fn):
    """Load records from PostgreSQL if configured, otherwise fall back to manufacturing.csv."""
    if get_database_url():
        try:
            conn = _connect_pg()
            try:
                _ensure_table(conn)
                cols_sql = ", ".join(PG_COLUMNS)
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT {cols_sql} FROM manufacturing_records ORDER BY sort_order ASC, record_id ASC;"
                    )
                    rows = cur.fetchall()

                if not rows:
                    seed_df = seed_builder_fn()
                    _seed_postgres_from_df(conn, seed_df)
                    return seed_df.astype(str).replace("nan", "")

                df = pd.DataFrame(rows, columns=CSV_COLUMNS)
                return df.fillna("").astype(str)
            finally:
                conn.close()
        except Exception:
            pass

    if not os.path.exists(csv_file):
        df = seed_builder_fn()
        df.to_csv(csv_file, index=False)
        return df.fillna("").astype(str)
    return pd.read_csv(csv_file, dtype=str, keep_default_na=False)


def insert_record(csv_file, row_dict, seed_builder_fn):
    """Insert a single record into PostgreSQL (or CSV fallback)."""
    if get_database_url():
        try:
            conn = _connect_pg()
            try:
                _ensure_table(conn)
                cols_sql = ", ".join(PG_COLUMNS)
                placeholders = ", ".join(["%s"] * len(PG_COLUMNS))
                with conn.cursor() as cur:
                    cur.execute(
                        f"INSERT INTO manufacturing_records ({cols_sql}) VALUES ({placeholders});",
                        _row_to_pg_tuple(row_dict),
                    )
                conn.commit()
                return
            finally:
                conn.close()
        except Exception:
            pass

    df = load_records_df(csv_file, seed_builder_fn)
    df = pd.concat([df, pd.DataFrame([row_dict], columns=CSV_COLUMNS)], ignore_index=True)
    df.to_csv(csv_file, index=False)


def update_record_in_store(csv_file, record_id, row_dict, seed_builder_fn):
    """Update an existing record in PostgreSQL (or CSV fallback)."""
    if get_database_url():
        try:
            conn = _connect_pg()
            try:
                _ensure_table(conn)
                set_clauses = ", ".join(
                    f"{pg_col} = %s" for pg_col in PG_COLUMNS if pg_col != "record_id"
                )
                vals = [
                    "" if (val is None or (isinstance(val, float) and pd.isna(val)) or str(val).strip().lower() == "nan")
                    else str(val).strip()
                    for pg_col in PG_COLUMNS
                    if pg_col != "record_id"
                    for val in [row_dict.get(PG_TO_DF[pg_col], "")]
                ]
                vals.append(record_id)
                with conn.cursor() as cur:
                    cur.execute(
                        f"UPDATE manufacturing_records SET {set_clauses} WHERE record_id = %s;",
                        tuple(vals),
                    )
                conn.commit()
                return
            finally:
                conn.close()
        except Exception:
            pass

    df = load_records_df(csv_file, seed_builder_fn)
    matches = df.index[df["Record ID"] == record_id].tolist()
    if matches:
        idx = matches[0]
        for col in CSV_COLUMNS:
            df.at[idx, col] = row_dict[col]
        df.to_csv(csv_file, index=False)


def delete_record_in_store(csv_file, record_id, seed_builder_fn):
    """Delete a record by Record ID from PostgreSQL (or CSV fallback)."""
    if get_database_url():
        try:
            conn = _connect_pg()
            try:
                _ensure_table(conn)
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM manufacturing_records WHERE record_id = %s;",
                        (record_id,),
                    )
                conn.commit()
                return
            finally:
                conn.close()
        except Exception:
            pass

    df = load_records_df(csv_file, seed_builder_fn)
    df = df[df["Record ID"] != record_id]
    df.to_csv(csv_file, index=False)


def reset_records_in_store(csv_file, seed_builder_fn):
    """Restore the synthetic dataset in PostgreSQL (if configured) and local CSV."""
    df = seed_builder_fn()
    df.to_csv(csv_file, index=False)

    if get_database_url():
        try:
            conn = _connect_pg()
            try:
                _ensure_table(conn)
                with conn.cursor() as cur:
                    cur.execute("TRUNCATE TABLE manufacturing_records RESTART IDENTITY;")
                conn.commit()
                _seed_postgres_from_df(conn, df)
            finally:
                conn.close()
        except Exception:
            pass
    return df
