import os
import psycopg
from pgvector.psycopg import register_vector


def get_dsn() -> str:
    return os.getenv(
        "PG_DSN",
        "postgresql://meridian:meridian_password@localhost:5433/meridian_rag_c5",
    )


def _connect(dsn: str | None = None, autocommit: bool = False) -> psycopg.Connection:
    conn = psycopg.connect(dsn or get_dsn(), autocommit=autocommit)
    register_vector(conn)
    return conn


def ensure_schema(dsn: str | None = None, dim: int = 384) -> None:
    conn_str = dsn or get_dsn()
    with psycopg.connect(conn_str, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    with _connect(dsn=conn_str, autocommit=True) as conn:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS c5_chunks (
                chunk_id TEXT PRIMARY KEY,
                source_file TEXT NOT NULL,
                chunk_index INT NOT NULL,
                citation TEXT NOT NULL,
                section TEXT NOT NULL,
                effective_date TEXT NOT NULL,
                content TEXT NOT NULL,
                embedding vector({dim}) NOT NULL,
                fts tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_c5_chunks_vec
            ON c5_chunks USING hnsw (embedding vector_cosine_ops);
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_c5_chunks_fts
            ON c5_chunks USING gin (fts);
            """
        )


def upsert_chunks(rows: list[tuple[str, str, int, str, str, str, str, list[float]]], dsn: str | None = None) -> tuple[int, int]:
    if not rows:
        return 0, 0
    inserted = 0
    updated = 0
    sql = """
        INSERT INTO c5_chunks
            (chunk_id, source_file, chunk_index, citation, section, effective_date, content, embedding)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)
        ON CONFLICT (chunk_id) DO UPDATE SET
            source_file = EXCLUDED.source_file,
            chunk_index = EXCLUDED.chunk_index,
            citation = EXCLUDED.citation,
            section = EXCLUDED.section,
            effective_date = EXCLUDED.effective_date,
            content = EXCLUDED.content,
            embedding = EXCLUDED.embedding
        RETURNING (xmax = 0) AS is_insert;
    """
    with _connect(dsn=dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            for chunk_id, source_file, chunk_index, citation, section, eff_date, content, vec in rows:
                vec_str = "[" + ",".join(f"{x:.8f}" for x in vec) + "]"
                cur.execute(sql, (chunk_id, source_file, chunk_index, citation, section, eff_date, content, vec_str))
                res = cur.fetchone()
                if res and res[0]:
                    inserted += 1
                else:
                    updated += 1
        conn.commit()
    return inserted, updated


def fetch_all_chunks(dsn: str | None = None) -> list[dict]:
    sql = """
        SELECT chunk_id, source_file, chunk_index, citation, section, effective_date, content
        FROM c5_chunks
        ORDER BY source_file, chunk_index;
    """
    with _connect(dsn=dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def search_dense(query_embedding: list[float], limit: int = 20, dsn: str | None = None) -> list[dict]:
    vec_str = "[" + ",".join(f"{x:.8f}" for x in query_embedding) + "]"
    sql = """
        SELECT
            chunk_id, source_file, chunk_index, citation, section, effective_date, content,
            1 - (embedding <=> %s::vector) AS score
        FROM c5_chunks
        ORDER BY embedding <=> %s::vector
        LIMIT %s;
    """
    with _connect(dsn=dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (vec_str, vec_str, limit))
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def search_lex_fts(query_text: str, limit: int = 20, dsn: str | None = None) -> list[dict]:
    """Postgres FTS lexical search (boosts exact SKUs like MS-VLV-0200 and policy terms)."""
    cleaned = " | ".join(tok for tok in "".join(ch if ch.isalnum() or ch in "-_" else " " for ch in query_text).split() if len(tok) >= 2)
    if not cleaned:
        return []
    sql = """
        SELECT
            chunk_id, source_file, chunk_index, citation, section, effective_date, content,
            ts_rank_cd(fts, websearch_to_tsquery('english', %s)) AS ts_rank
        FROM c5_chunks
        WHERE fts @@ websearch_to_tsquery('english', %s)
           OR content ILIKE %s
        ORDER BY ts_rank DESC
        LIMIT %s;
    """
    # Extract exact uppercase code tokens like MS-VLV-0200 if present
    like_pat = f"%{query_text.strip()}%"
    with _connect(dsn=dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (query_text, query_text, like_pat, limit))
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
