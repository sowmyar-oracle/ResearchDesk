-- Run in Database Actions > SQL after the database is Available.
CREATE TABLE FIN_FACTS (
  company VARCHAR2(60) NOT NULL, period VARCHAR2(10) NOT NULL,
  basis VARCHAR2(15) NOT NULL, metric VARCHAR2(40) NOT NULL,
  value NUMBER, unit VARCHAR2(30), source_file VARCHAR2(120),
  source_sheet VARCHAR2(30), source_row NUMBER,
  CONSTRAINT fin_facts_pk PRIMARY KEY (company, period, basis, metric)
);

CREATE TABLE REPORT_CHUNKS (
  chunk_id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company VARCHAR2(60), period VARCHAR2(10), doc_type VARCHAR2(30),
  page_num NUMBER, chunk_type VARCHAR2(10), speaker VARCHAR2(60),
  source_file VARCHAR2(120), object_name VARCHAR2(500), chunk_text CLOB,
  embedding VECTOR(1024, FLOAT32)
);
