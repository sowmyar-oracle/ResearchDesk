# Research Desk

Research Desk is a local Streamlit app for the Prototype B hackathon. It searches company reports in Oracle, retrieves financial figures from `FIN_FACTS`, and shows the source pages or spreadsheet rows behind each answer. The document library takes text-based PDFs, extracts page text and tables, generates embeddings, and stores the indexed chunks in `REPORT_CHUNKS`.

## Start an existing setup

From the project root, load your environment and start Streamlit. These commands use macOS or Linux with Bash or Zsh.

```sh
source .venv/bin/activate
source ./.env
python -m streamlit run day1-oracle-import/research_desk.py \
  --server.address 127.0.0.1
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501). Press **Ctrl+C** in the Terminal running Streamlit to stop it.

## First-time setup

### 1. Install Python dependencies

Use **Python 3.11 or later**. The project has been tested with Python 3.13.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r day1-oracle-import/ui-requirements.txt
```

### 2. Prepare Oracle Database

- Use an Oracle database with the `VECTOR` data type and network access from your machine. The hackathon setup uses OCI Autonomous Database with an instance wallet. Follow your team's VPN or IP allowlist settings if required. [Autonomous Database network access](https://docs.oracle.com/en-us/iaas/autonomous-database-serverless/doc/autonomous-network-access.html)
- In OCI, open the database and choose **Database connection → Instance wallet → Download wallet**. Extract it into a private directory outside the project. Use a connection alias from the extracted `tnsnames.ora`. The hackathon database uses `mbll38p6dy4o7cvj_low`. [Download an instance wallet](https://docs.oracle.com/en-us/iaas/autonomous-database-serverless/doc/connect-download-wallet.html)
- For a new schema, run [01_create_tables.sql](day1-oracle-import/01_create_tables.sql) in **Database Actions → SQL**. The app uses unqualified table names. Run it as the schema that owns the tables, or configure an equivalent Oracle schema setup and grants. Uploading, indexing, and resetting require write access.
- To load the supplied dataset, use **Database Actions → Data Studio → Data Load**. Import [FIN_FACTS.csv](day1-oracle-import/FIN_FACTS.csv) into `FIN_FACTS` and [REPORT_CHUNKS.csv](day1-oracle-import/REPORT_CHUNKS.csv) into `REPORT_CHUNKS`. Leave `CHUNK_ID` and `EMBEDDING` unmapped. The two CSVs are also in `oracle_import/` inside the synthetic training ZIP. A fresh seed load gives **384 fact rows and 521 report chunks**.

### 3. Configure OCI Generative AI

Set up an OCI API signing profile in `~/.oci/config`. The profile needs a valid private key path. Use a compartment where your OCI user can call the embedding model and, if you enable generated answers, the chat model. The configured region must offer the models you plan to use. [OCI API authentication](https://docs.oracle.com/en-us/iaas/Content/generative-ai/setup-oci-api-auth.htm) · [OCI model permissions](https://docs.oracle.com/en-us/iaas/Content/generative-ai/model-permissions.htm)

The app uses **Cohere Embed 4** with **1,024 dimensions** to match the Oracle vector column. With **Gemini** enabled, vector search retrieves up to 20 report excerpts and **Cohere Rerank 4 Fast** picks up to five before the Evidence Grader runs. The OCI profile needs permission to call the reranker in its configured compartment. Generated answers use **Gemini 2.5 Flash via OCI**, which forwards the question and retrieved evidence to Google Gemini. [Cohere Rerank 4](https://docs.oracle.com/en-us/iaas/Content/generative-ai/cohere-rerank-4-0.htm) · [Gemini request routing](https://docs.oracle.com/en-us/iaas/Content/generative-ai/google-gemini-regions.htm)

### 4. Set local environment variables

Create a `.env` in the project root if you do not already have one. Fill in the values below for your own machine. Keep the file out of version control and restrict its permissions with `chmod 600 .env`. Use your own database and OCI credentials.

```sh
export RESEARCH_DB_USER='ADMIN'
export RESEARCH_DB_DSN='mbll38p6dy4o7cvj_low'
export RESEARCH_DB_WALLET_DIR="$HOME/.oci/research-desk-wallet"
export RESEARCH_DB_PASSWORD=''
export RESEARCH_DB_WALLET_PASSWORD=''
export OCI_PROFILE='DEFAULT'
export OCI_GENAI_COMPARTMENT_OCID=''
# Optional. The SDK uses the region in the OCI profile when this is unset.
# export OCI_GENAI_REGION='us-ashburn-1'
```

`RESEARCH_DB_WALLET_DIR` points to the extracted folder containing `tnsnames.ora` and `ewallet.pem`. For the Streamlit app, fill in both passwords when using the wallet. `OCI_GENAI_COMPARTMENT_OCID` is needed for embeddings, vector search, and generated answers. The database connection test works with this field empty.

### 5. Test the connection and launch

```sh
source .venv/bin/activate
source ./.env
python day1-oracle-import/test_db_connection.py
python -m streamlit run day1-oracle-import/research_desk.py \
  --server.address 127.0.0.1
```

The connection test prints the database user and both table counts. After an untouched seed load, expect `FIN_FACTS: 384 rows` and `REPORT_CHUNKS: 521 rows`.

## Using the app

| Task | Steps |
| --- | --- |
| Index imported rows | In **Document library**, click **Index … existing chunks**. Embeddings are saved in batches, so retrying resumes with rows that are still missing vectors. |
| Upload a report | In **Document library**, choose a text-based PDF up to 25 MB. Use **Preview chunks** to inspect the extracted chunks and download their JSON. Enter the company, quarter, and document type, then click **Upload and index**. The app reuses a preview of the same PDF. Gemini via OCI groups extracted page text into chunks, with sentence-based chunking as a fallback. Oracle stores the chunks, embeddings, and page metadata. |
| Upload an Excel fact pack | In **Document library**, choose a Research Desk `.xlsx` workbook up to 10 MB and click **Import fact pack**. Use `P&L`, `Segments`, or `KPIs` sheets. Row 1 starts with the company name followed by `\|`. Row 2 contains `Metric`, `Basis`, `Unit`, and quarter columns such as `FY27Q2`. Use saved numeric values and leave missing figures blank. Oracle stores each fact with its workbook, sheet, and row. Identical facts are skipped. A different value or unit for an existing fact rejects the workbook so the library keeps the existing figure. |
| Ask a question | In **Chat**, choose an example question or use the composer at the bottom. The app infers the company, fiscal quarter, and reporting basis. It asks a follow-up when the scope is unclear and shows the resolved scope above the answer. **Gemini** is on by default for generated answers via OCI. Turn it off beside the composer to browse retrieved evidence directly. The Query Router automatically expands broad report searches. If the first evidence grade is insufficient, a targeted retry can search up to three queries for the missing evidence. Expand **View evidence**, **Search details**, or **Evidence grades** to inspect the available results. If the quarter has no vectors, the app uses keyword search. |
| Start over | In **Document library**, click **Reset all data**, type `RESET`, then click **Delete all data**. This permanently deletes all rows from both tables in one transaction, including the embeddings. Restore financial facts from `FIN_FACTS.csv` and upload PDFs or reimport the chunk CSV to rebuild the library. |

For the Day 1 check, ask “What did Deccan Cement management say about fuel costs in FY27Q2?” Check the evidence for the earnings-call transcript. For a fresh conversation, the reporting basis defaults to consolidated.

### Index from the terminal

With the virtual environment and `.env` loaded, run:

```sh
python day1-oracle-import/embed_report_chunks.py
```

This indexes missing report vectors and prints the top matches for the Deccan Cement fuel-cost question. For the unmodified seed dataset, the completed count is `521/521`.

## Golden chat tests

The [golden answer key](GOLDEN_TESTS.md) lists the blueprint questions, their expected answers and source citations, and the command to run them against the live app.

## Troubleshooting

- **The wallet files are missing.** Point `RESEARCH_DB_WALLET_DIR` to the extracted directory. Check that the TNS alias appears in its `tnsnames.ora`.
- **The database connection times out.** Check that the database is available and that your machine can reach its OCI endpoint through the required network route.
- **OCI returns an authentication or authorization error.** Verify the selected profile, signing key path, region, compartment OCID, and IAM permissions.
- **The chat cannot find a source.** Check the selected company and quarter and the **Embeddings ready** count in the app. Run the indexing action for any imported chunks that still need vectors.
- **Port 8501 is busy.** Reuse the running app or add `--server.port 8502` to the launch command and open [http://127.0.0.1:8502](http://127.0.0.1:8502).
