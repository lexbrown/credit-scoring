"""Populate the temporary Redis database with actual model input features."""

import argparse
import json
from pathlib import Path
import time

from feature_store import StoreUnavailable, connect


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", choices=["before", "after"], default="before")
    parser.add_argument("--wait-seconds", type=int, default=90)
    args = parser.parse_args()
    fixture = json.loads((Path(__file__).parent / "examples" / "feature-rows.json").read_text())
    values = [str(value) for pair in zip(fixture["feature_order"], fixture[args.state]) for value in pair]
    deadline = time.monotonic() + args.wait_seconds
    while True:
        try:
            with connect() as client:
                client.command("HSET", "credit:" + fixture["customer_id"], *values)
            print("Stored", args.state, "features for customer", fixture["customer_id"])
            return
        except StoreUnavailable:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


if __name__ == "__main__":
    main()
