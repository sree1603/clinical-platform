"""One command to run the pipeline: python run.py --data <folder>"""
import argparse
import sys
import tempfile
from pathlib import Path

import duckdb

from src.clean import clean
from src.ingest import IngestError, ingest
from src.privacy import build_private, load_key, private_research, share_private
from src.quality import write_quality_report
from src.report import write_report
from src.research import report_lines, research


def run_pipeline(con, data_dir, out_dir, work_dir):
    """Everything that needs identifiers happens here, in the temporary database."""
    ingested = ingest(data_dir, con, work_dir)
    cleaned = clean(con)
    for name in ("rejected_rows", "fixed_rows"):
        log_path = (out_dir / f"{name}.csv").as_posix().replace("'", "''")
        con.execute(f"COPY (SELECT * FROM clean.{name} ORDER BY file, line_no) "
                    f"TO '{log_path}' (HEADER)")
    write_report(con, out_dir / "inspect.txt")
    build_private(con, load_key(Path(__file__).parent / "pseudonym.key"))
    counts = private_research(con)
    if counts != research(con):
        raise IngestError("private and clean tables give different answers")
    write_quality_report(con, ingested, cleaned, out_dir)
    share_private(con, out_dir / "clinical.duckdb")
    return ingested, cleaned, report_lines(counts)


def main():
    parser = argparse.ArgumentParser(description="Mini Clinical Data Platform")
    parser.add_argument("--data", required=True, help="folder with the four CSV files")
    parser.add_argument("--out", default="output", help="folder for the database and logs")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        # Delete the old file: dropped tables can leave their bytes behind.
        (out_dir / "clinical.duckdb").unlink(missing_ok=True)
    except PermissionError:
        sys.exit("ERROR: the database is in use. Stop the API server and run again.")

    # Raw and clean tables hold identifiers, so they live in a folder that deletes itself.
    with tempfile.TemporaryDirectory() as work_dir:
        con = duckdb.connect(str(Path(work_dir) / "work.duckdb"))
        try:
            ingested, cleaned, answer = run_pipeline(con, args.data, out_dir, work_dir)
        except IngestError as error:
            sys.exit(f"ERROR: {error}")
        except duckdb.Error as error:  # its message can quote data, so only the type is shown
            sys.exit(f"ERROR: database error ({type(error).__name__})")
        finally:
            con.close()
    (out_dir / "research_answer.txt").write_text("\n".join(answer) + "\n", encoding="utf-8")

    print(f"{'table':<14}{'lines':>12}{'loaded':>12}{'rejected':>10}")
    for table, (total, loaded, rejected) in ingested.items():
        print(f"{table:<14}{total:>12,}{loaded:>12,}{rejected:>10,}")
    print(f"\n{'cleaning':<14}{'loaded':>12}{'kept':>12}{'removed':>10}")
    for table, (loaded, kept, removed) in cleaned.items():
        print(f"{table:<14}{loaded:>12,}{kept:>12,}{removed:>10,}")
    print(f"\nRule counts and checks: {out_dir / 'quality_report.md'}")
    print("\n" + "\n".join(answer))


if __name__ == "__main__":
    main()
