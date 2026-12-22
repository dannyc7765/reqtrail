"""The S3 store against an emulated S3."""

from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
from conftest import FakeBoards, company, no_sleep
from moto import mock_aws

from reqtrail.ingest import ingest
from reqtrail.storage import LocalStore, S3Store, download, open_store


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[S3Store]:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-2")
    with mock_aws():
        boto3.client("s3").create_bucket(
            Bucket="bucket", CreateBucketConfiguration={"LocationConstraint": "us-east-2"}
        )
        opened = open_store("s3://bucket")
        assert isinstance(opened, S3Store)
        yield opened


def test_round_trip(store: S3Store) -> None:
    assert store.read("data/missing") is None
    store.write("c/acme/index.html", b"<p>", "max-age=1")
    head = store.client.head_object(Bucket="bucket", Key="c/acme/index.html")
    assert (head["ContentType"], head["CacheControl"]) == ("text/html", "max-age=1")
    assert store.keys("c/") == ["c/acme/index.html"]
    store.delete("c/acme/index.html")
    assert store.keys("") == []


async def test_ingest_and_download(store: S3Store, tmp_path: Path) -> None:
    boards = FakeBoards({"a": {"jobs": [{"id": 1, "title": "Engineer"}]}, "b": 500})
    for expected in ("ok", "skipped"):
        summary = await ingest(
            [company("a"), company("b")], store, client=boards.client(), sleep=no_sleep
        )
        assert summary.as_dict()[expected] == 1
    assert download(store, "raw/", tmp_path) == 2
    assert len(LocalStore(tmp_path).keys("raw")) == 2
