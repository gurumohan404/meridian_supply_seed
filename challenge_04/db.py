import os
import psycopg
from pgvector.psycopg import register_vector


def get_dsn() -> str:
    return os.getenv(
        "PG_DSN",
        "postgresql://meridian:meridian_password@localhost:5432/meridian_rag",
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
            CREATE TABLE IF NOT EXISTS policy_chunks (
                chunk_id TEXT PRIMARY KEY,
                source_file TEXT NOT NULL,
                chunk_index INT NOT NULL,
                citation TEXT NOT NULL,
                content TEXT NOT NULL,
                embedding vector({dim}) NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_policy_chunks_embedding
            ON policy_chunks USING hnsw (embedding vector_cosine_ops);
            """
        )


def upsert_chunks(
    rows: list[tuple[str, str, int, str, str, list[float]]],
    dsn: str | None = None,
) -> tuple[int, int]:
    """
    Idempotent upsert: inserts new chunk_ids and updates existing ones without duplicating rows.
    Returns (inserted_count, updated_count).
    """
    if not rows:
        return 0, 0
    inserted = 0
    updated = 0
    sql = """
        INSERT INTO policy_chunks (chunk_id, source_file, chunk_index, citation, content, embedding)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (chunk_id) DO UPDATE SET
            source_file = EXCLUDED.source_file,
            chunk_index = EXCLUDED.chunk_index,
            citation = EXCLUDED.citation,
            content = EXCLUDED.content,
            embedding = EXCLUDED.embedding
        RETURNING (xmax = 0) AS is_insert;
    """
    with _connect(dsn=dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            for chunk_id, source_file, chunk_index, citation, content, vec in rows:
                cur.execute(sql, (chunk_id, source_file, chunk_index, citation, content, vec))
                res = cur.fetchone()
                if res and res[0]:
                    inserted += 1
                else:
                    updated += 1
        conn.commit()
    return inserted, updated

def search_top_k(query_embedding: list[float], top_k: int = 4, dsn: str | None = None) -> list[dict]:
    vec_str = "[" + ",".join(f"{x:.8f}" for x in query_embedding) + "]"
    sql = """
        SELECT
            chunk_id,
            source_file,
            chunk_index,
            citation,
            content,
            1 - (embedding <=> %s::vector) AS similarity
        FROM policy_chunks
        ORDER BY embedding <=> %s::vector
        LIMIT %s;
    """
    with _connect(dsn=dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (vec_str, vec_str, top_k))
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]

def search_top_k(query_embedding: list[float], top_k: int = 4, dsn: str | None = None) -> list[dict]:
    vec_str = "[" + ",".join(f"{x:.8f}" for x in query_embedding) + "]"
    sql = """
        SELECT
            chunk_id,
            source_file,
            chunk_index,
            citation,
            content,
            1 - (embedding <=> %s::vector) AS similarity
        FROM policy_chunks
        ORDER BY embedding <=> %s::vector
        LIMIT %s;
    """
    with _connect(dsn=dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (vec_str, vec_str, top_k))
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]