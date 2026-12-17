"""Populate missing report embeddings and run the Day 1 retrieval check."""

from array import array
from getpass import getpass
from os import environ
from pathlib import Path

import oci
import oracledb
from oci.generative_ai_inference.models import EmbedTextDetails, OnDemandServingMode


EMBEDDING_MODEL = "cohere.embed-v4.0"
EMBEDDING_DIMENSIONS = 1024


def embed(client, compartment_id, texts, input_type):
    details = EmbedTextDetails(
        compartment_id=compartment_id,
        serving_mode=OnDemandServingMode(model_id=EMBEDDING_MODEL),
        inputs=texts,
        input_type=input_type,
        output_dimensions=EMBEDDING_DIMENSIONS,
    )
    vectors = client.embed_text(details).data.embeddings
    if len(vectors) != len(texts) or any(len(vector) != EMBEDDING_DIMENSIONS for vector in vectors):
        raise RuntimeError("OCI returned an unexpected number or size of embeddings.")
    return [array("f", vector) for vector in vectors]


def inference_client(region=None):
    config = oci.config.from_file(profile_name=environ.get("OCI_PROFILE", "DEFAULT"))
    config["region"] = region or environ.get("OCI_GENAI_REGION") or config["region"]
    return oci.generative_ai_inference.GenerativeAiInferenceClient(config, timeout=(10, 60))


def database_options(prompt=getpass):
    username = environ.get("RESEARCH_DB_USER", "ADMIN")
    dsn = environ["RESEARCH_DB_DSN"]
    wallet = {}
    if wallet_dir := environ.get("RESEARCH_DB_WALLET_DIR"):
        folder = str(Path(wallet_dir).expanduser())
        wallet = {
            "config_dir": folder,
            "wallet_location": folder,
            "wallet_password": environ.get("RESEARCH_DB_WALLET_PASSWORD") or prompt(
                "Database wallet password: "
            ),
        }

    password = environ.get("RESEARCH_DB_PASSWORD") or prompt("Database password: ")
    return {"user": username, "password": password, "dsn": dsn, **wallet}


def connect_database(prompt=getpass):
    return oracledb.connect(**database_options(prompt))


def embed_missing_chunks(connection, client, compartment_id, on_batch=None):
    with connection.cursor() as cursor:
        while True:
            cursor.execute("""
                SELECT chunk_id, chunk_text
                FROM report_chunks
                WHERE embedding IS NULL
                  AND chunk_text IS NOT NULL
                ORDER BY chunk_id
                FETCH FIRST 16 ROWS ONLY
            """)
            rows = cursor.fetchall()
            if not rows:
                break
            texts = [content.read() for _, content in rows]
            vectors = embed(client, compartment_id, texts, "SEARCH_DOCUMENT")
            cursor.executemany("""
                UPDATE report_chunks
                SET embedding = :1
                WHERE chunk_id = :2 AND embedding IS NULL
            """, [(vector, chunk_id) for (chunk_id, _), vector in zip(rows, vectors)])
            connection.commit()
            if on_batch:
                on_batch(cursor.rowcount)


def main():
    client = inference_client()
    compartment_id = environ["OCI_GENAI_COMPARTMENT_OCID"]
    with connect_database() as connection:
        embed_missing_chunks(connection, client, compartment_id,
                             lambda count: print(f"Saved {count} embeddings.", flush=True))
        print_retrieval_check(connection, client, compartment_id)


def print_retrieval_check(connection, client, compartment_id):
    with connection.cursor() as cursor:

        cursor.execute("""
            SELECT (SELECT COUNT(*) FROM report_chunks),
                   (SELECT COUNT(*) FROM report_chunks WHERE embedding IS NOT NULL)
            FROM dual
        """)
        total, embedded = cursor.fetchone()
        print(f"Embedded chunks: {embedded}/{total}")

        question = "What did management say about fuel costs?"
        query_vector, = embed(client, compartment_id, [question], "SEARCH_QUERY")
        cursor.execute("""
            SELECT source_file, page_num, DBMS_LOB.SUBSTR(chunk_text, 350, 1)
            FROM report_chunks
            WHERE company = 'Deccan Cement'
              AND period = 'FY27Q2'
              AND doc_type = 'transcript'
              AND embedding IS NOT NULL
            ORDER BY VECTOR_DISTANCE(embedding, :query_vector, COSINE), chunk_id
            FETCH FIRST 5 ROWS ONLY
        """, query_vector=query_vector)
        for source, page, excerpt in cursor:
            print(f"\n{source}, page {page}\n{excerpt}")


if __name__ == "__main__":
    main()
