import os
import sys
from pathlib import Path
from databricks.sdk import WorkspaceClient

DEFAULT_LOCAL_CSV = Path("/Users/riteshdassanijain/trendlyne_top_losers.csv")
DEFAULT_VOLUME_PATH = "/Volumes/main/default/raw_market_data/trendlyne_top_losers.csv"


def main() -> int:
    local_csv = Path(os.environ.get("LOCAL_CSV_PATH", DEFAULT_LOCAL_CSV))
    volume_path = os.environ.get("DATABRICKS_VOLUME_PATH", DEFAULT_VOLUME_PATH)
    job_id_raw = os.environ.get("DATABRICKS_JOB_ID", "").strip()

    if not local_csv.exists():
        print(f"ERROR: CSV not found at {local_csv}", file=sys.stderr)
        return 1

    if local_csv.stat().st_size == 0:
        print(f"ERROR: CSV is empty at {local_csv}", file=sys.stderr)
        return 1

    client = WorkspaceClient()  # Uses DATABRICKS_HOST and DATABRICKS_TOKEN from env

    with local_csv.open("rb") as f:
        client.files.upload(volume_path, f, overwrite=True)
    print(f"Uploaded {local_csv} -> {volume_path}")

    if job_id_raw:
        run = client.jobs.run_now(job_id=int(job_id_raw))
        print(f"Triggered job {job_id_raw} (run_id={run.run_id})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())