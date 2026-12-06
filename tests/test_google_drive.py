"""The Google Drive adapter alone: what it sends, and how it maps what comes back.

Behaviour every drive provider shares is in `test_drive_contract.py`. These are the
adapter's own: its requests (bearer, query, export or media, the multipart upload) and
its error kinds. It runs over the real httpx client with a replay transport, so nothing
leaves the machine.
"""

import json

import httpx
import pytest

from ea.google_drive import GoogleDriveProvider
from ea.mail import ProviderError
from ea.recordings import RecordingError, ReplayTransport, load
from helpers import RECORDINGS, google_token

TOKEN = "ya29.pepper-token-VALUE-for-tests"
CREDENTIAL = google_token(TOKEN)
FILES = "https://www.googleapis.com/drive/v3/files"
FIELDS = "id,name,mimeType,modifiedTime,size"


def adapter(exchanges):
    transport = ReplayTransport(exchanges)
    return GoogleDriveProvider(httpx.Client(transport=transport)), transport


def recorded(scenario="drive"):
    return adapter(load(RECORDINGS / "google_drive" / f"{scenario}.json"))


def exchange(url, body=None, status=200, headers=None, method="GET", text=None):
    response = {"status": status, "headers": headers or {}}
    if text is None:
        response["json"] = body if body is not None else {}
    else:
        response["text"] = text
    return {"request": {"method": method, "url": url}, "response": response}


def error(status, reason, message="nope"):
    return {
        "error": {
            "code": status,
            "message": message,
            "errors": [{"message": message, "domain": "global", "reason": reason}],
        }
    }


def failing(status, reason, headers=None, message="nope"):
    url = f"{FILES}/x?fields={FIELDS}"
    return adapter([exchange(url, error(status, reason, message), status, headers)])


def test_every_call_carries_the_access_token_as_a_bearer():
    provider, transport = recorded()
    provider.find(CREDENTIAL, "", 20)
    assert {r.headers["authorization"] for r in transport.requests} == {
        f"Bearer {TOKEN}"
    }


def test_a_find_asks_for_live_files_newest_first_and_escapes_the_query():
    url = f"{FILES}?q=x&pageSize=20&orderBy=modifiedTime+desc&fields=files({FIELDS})"
    provider, transport = adapter([exchange(url, {"files": []})])
    with pytest.raises(RecordingError):  # the replay holds only the q=x request
        provider.find(CREDENTIAL, "it's a \\ test", 20)
    q = dict(transport.requests[0].url.params)["q"]
    assert q.startswith("trashed = false and (")
    assert r"name contains 'it\'s a \\ test'" in q
    assert r"fullText contains 'it\'s a \\ test'" in q


def test_a_native_sheet_is_exported_as_csv_and_a_folder_has_no_contents():
    sheet = "application/vnd.google-apps.spreadsheet"
    folder = "application/vnd.google-apps.folder"
    meta = {"id": "s1", "name": "Plan", "mimeType": sheet, "modifiedTime": "t"}
    provider, _ = adapter(
        [
            exchange(f"{FILES}/s1?fields={FIELDS}", meta),
            exchange(f"{FILES}/s1/export?mimeType=text/csv", text="a,b\n1,2\n"),
            exchange(
                f"{FILES}/d1?fields={FIELDS}",
                {**meta, "id": "d1", "name": "Docs", "mimeType": folder},
            ),
        ]
    )
    got = provider.fetch(CREDENTIAL, "s1")
    assert (got.name, got.mime_type, got.data) == (
        "Plan.csv",
        "text/csv",
        b"a,b\n1,2\n",
    )
    with pytest.raises(ProviderError):
        provider.fetch(CREDENTIAL, "d1")


def test_a_file_over_the_download_cap_is_not_downloaded():
    meta = {
        "id": "b1",
        "name": "big.zip",
        "mimeType": "application/zip",
        "modifiedTime": "t",
        "size": str(26 * 1024 * 1024),
    }
    provider, transport = adapter([exchange(f"{FILES}/b1?fields={FIELDS}", meta)])
    with pytest.raises(ProviderError):
        provider.fetch(CREDENTIAL, "b1")
    assert len(transport.requests) == 1  # the metadata only, never `alt=media`


def test_an_upload_is_one_multipart_request_with_the_metadata_and_the_bytes():
    provider, transport = recorded()
    made = provider.upload(
        CREDENTIAL, "milk.txt", b"Remember the milk.", "text/plain", "dir9"
    )
    assert made
    (request,) = transport.requests
    assert request.headers["content-type"].startswith("multipart/related; boundary=")
    boundary = request.headers["content-type"].split("boundary=")[1]
    parts = request.content.decode().split(f"--{boundary}")
    metadata = json.loads(parts[1].split("\r\n\r\n", 1)[1])
    assert metadata == {
        "name": "milk.txt",
        "mimeType": "text/plain",
        "parents": ["dir9"],
    }
    assert parts[2].split("\r\n\r\n", 1)[1].rstrip() == "Remember the milk."
    assert request.url.params["uploadType"] == "multipart"


@pytest.mark.parametrize(
    ("status", "reason", "kind"),
    [
        (401, "authError", "auth"),
        (403, "insufficientPermissions", "auth"),
        (404, "notFound", "not_found"),
        (403, "rateLimitExceeded", "rate_limited"),
        (403, "userRateLimitExceeded", "rate_limited"),
        (429, "rateLimitExceeded", "rate_limited"),
        (500, "backendError", "unavailable"),
        (503, "backendError", "unavailable"),
        (403, "storageQuotaExceeded", "failed"),
        (403, "insufficientFilePermissions", "failed"),
        (400, "badRequest", "failed"),
    ],
)
def test_google_errors_are_mapped_to_their_kind_and_never_hold_the_token(
    status, reason, kind
):
    provider, _ = failing(status, reason)
    with pytest.raises(ProviderError) as caught:
        provider.metadata(CREDENTIAL, "x")
    assert caught.value.kind == kind
    assert TOKEN not in str(caught.value)


def test_a_rate_limit_says_when_to_retry():
    provider, _ = failing(429, "rateLimitExceeded", {"retry-after": "30"})
    with pytest.raises(ProviderError, match="30"):
        provider.metadata(CREDENTIAL, "x")


def test_a_refusal_other_than_auth_passes_on_googles_reason():
    provider, _ = failing(
        403, "storageQuotaExceeded", message="The user's Drive storage quota is full."
    )
    with pytest.raises(ProviderError, match="storage quota"):
        provider.metadata(CREDENTIAL, "x")


def test_a_network_failure_is_unavailable():
    def refuse(request):
        raise httpx.ConnectError("down", request=request)

    provider = GoogleDriveProvider(httpx.Client(transport=httpx.MockTransport(refuse)))
    with pytest.raises(ProviderError) as caught:
        provider.metadata(CREDENTIAL, "x")
    assert caught.value.kind == "unavailable"


@pytest.mark.parametrize("credential", ["not json", "{}", "[]"])
def test_a_credential_that_is_not_a_token_is_an_auth_error_without_a_request(
    credential,
):
    provider, transport = adapter([])
    with pytest.raises(ProviderError) as caught:
        provider.metadata(credential, "x")
    assert caught.value.kind == "auth"
    assert transport.requests == []
