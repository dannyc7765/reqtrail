"""Estimate the monthly AWS bill from live public prices and measured sizes.

    uv run python scripts/estimate_cost.py --image-bytes N

Deliberately high: both daily functions are billed as if they ran until their timeout, and the
free tier is ignored. Raw size and file count per day are measured from ./data.
"""

import argparse
from pathlib import Path
from typing import Any

import httpx

PRICES = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{}/current/{}index.json"
REGION, PREFIX = "us-east-2", "USE2-"  # usage types carry a region prefix, except in us-east-1
DAYS = 30
TIMEOUT_S = 900
API_REQUESTS = 100_000  # assumption
SITE_GB = 10  # assumption


def price(offer: dict[str, Any], usage: str) -> float:
    """First-tier on-demand price in USD per unit for a usage type."""
    for sku, product in offer["products"].items():
        if product["attributes"].get("usagetype") != usage:
            continue
        for term in offer["terms"]["OnDemand"].get(sku, {}).values():
            for d in term["priceDimensions"].values():
                if d["beginRange"] == "0" and float(d["pricePerUnit"]["USD"]) > 0:
                    return float(d["pricePerUnit"]["USD"])
    raise LookupError(usage)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image-bytes", type=int, required=True, help="compressed, from CI")
    args = parser.parse_args()

    names = ("AWSLambda", "AmazonS3", "AmazonECR", "AmazonCloudWatch", "AmazonApiGateway")
    offers = {n: httpx.get(PRICES.format(n, f"{REGION}/"), timeout=60).json() for n in names}
    offers["AmazonCloudFront"] = httpx.get(PRICES.format("AmazonCloudFront", ""), timeout=60).json()
    gb_s = price(offers["AWSLambda"], PREFIX + "Lambda-GB-Second")
    disk = price(offers["AWSLambda"], PREFIX + "Lambda-Storage-GB-Second")
    put = price(offers["AmazonS3"], PREFIX + "Requests-Tier1")
    get = price(offers["AmazonS3"], PREFIX + "Requests-Tier2")
    stored = price(offers["AmazonS3"], PREFIX + "TimedStorage-ByteHrs")

    raw = [p.stat().st_size for p in Path("data/raw").rglob("*.json.gz")]
    snapshots = len(list(Path("data/raw").glob("date=*")))
    files, size = len(raw) / snapshots, sum(raw) / snapshots
    public = [p for p in Path("data/public").rglob("*") if p.is_file()]
    print(f"measured per day: {files:.0f} raw files, {size / 1e6:.2f} MB; {len(public)} site files")

    fixed = {
        "Lambda ingest (512 MB, full timeout)": DAYS * TIMEOUT_S * 0.5 * gb_s,
        "Lambda transform (3008 MB, full timeout)": DAYS
        * TIMEOUT_S
        * (3008 / 1024 * gb_s + 9.5 * disk),
        f"Lambda API ({API_REQUESTS:,} requests, 1 GB, 0.2 s)": API_REQUESTS
        * (0.2 * gb_s + price(offers["AWSLambda"], PREFIX + "Request")),
        "API Gateway": API_REQUESTS
        * price(offers["AmazonApiGateway"], PREFIX + "ApiGatewayHttpRequest"),
        f"CloudFront ({SITE_GB} GB, {API_REQUESTS:,} requests)": SITE_GB
        * price(offers["AmazonCloudFront"], "US-DataTransfer-Out-Bytes")
        + API_REQUESTS * price(offers["AmazonCloudFront"], "US-Requests-Tier2-HTTPS"),
        "ECR (2 images)": 2
        * args.image_bytes
        / 1e9
        * price(offers["AmazonECR"], PREFIX + "TimedStorage-ByteHrs"),
        "CloudWatch (3 alarms)": 3
        * price(offers["AmazonCloudWatch"], PREFIX + "CW:AlarmMonitorUsage"),
        "S3 writes": DAYS * (files + len(public)) * put,
    }
    for name, usd in fixed.items():
        print(f"{name:<48} ${usd:6.2f}")
    for month in (1, 12):
        days_stored = month * DAYS
        # The transform reads every stored snapshot once a day.
        s3 = DAYS * days_stored * files * get + days_stored * size / 1e9 * stored
        print(f"{f'S3 reads and storage, month {month}':<48} ${s3:6.2f}")
        print(f"{f'TOTAL, month {month}':<48} ${sum(fixed.values()) + s3:6.2f}")


if __name__ == "__main__":
    main()
