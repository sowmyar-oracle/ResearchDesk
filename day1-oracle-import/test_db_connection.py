"""Test a local Oracle connection and count rows in the Research Desk tables."""

import argparse
from getpass import getpass
from os import environ
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default=environ.get("RESEARCH_DB_USER", "ADMIN"))
    parser.add_argument("--dsn", default=environ.get("RESEARCH_DB_DSN"),
                        help="TNS alias with a wallet, or the OCI TLS connection string")
    parser.add_argument("--wallet-dir", default=environ.get("RESEARCH_DB_WALLET_DIR"),
                        type=Path, help="directory containing the extracted instance wallet")
    args = parser.parse_args()

    if not args.dsn:
        parser.error("provide --dsn or set RESEARCH_DB_DSN")

    options = {}
    if args.wallet_dir:
        wallet_dir = args.wallet_dir.expanduser()
        for filename in ("tnsnames.ora", "ewallet.pem"):
            if not (wallet_dir / filename).is_file():
                parser.error(f"missing {filename} in {wallet_dir}")
        options = {"config_dir": str(wallet_dir), "wallet_location": str(wallet_dir)}

    try:
        import oracledb
    except ModuleNotFoundError:
        parser.exit(1, "Install the driver with: python -m pip install oracledb\n")

    password = environ.get("RESEARCH_DB_PASSWORD") or getpass("Database password: ")
    if args.wallet_dir:
        options["wallet_password"] = environ.get("RESEARCH_DB_WALLET_PASSWORD") or getpass(
            "Wallet password: "
        )

    try:
        with oracledb.connect(
            user=args.user, password=password, dsn=args.dsn, **options
        ) as connection, connection.cursor() as cursor:
            cursor.execute("SELECT USER, SYS_CONTEXT('USERENV', 'DB_NAME') FROM dual")
            user, database = cursor.fetchone()
            print(f"Connected as {user} to {database}", flush=True)

            cursor.execute("""
                SELECT 'FIN_FACTS', COUNT(*) FROM fin_facts
                UNION ALL
                SELECT 'REPORT_CHUNKS', COUNT(*) FROM report_chunks
            """)
            for table_name, row_count in cursor:
                print(f"{table_name}: {row_count} rows")
    except oracledb.Error as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
