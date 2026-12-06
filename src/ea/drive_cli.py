"""`ea drive`: work an account's files from inside a session.

A thin client over the daemon's `/agent/drive` API: the credentialed call runs in the
daemon, which checks the grant, so the session never holds the account's token.
Metadata comes first; contents only with `read --body`, wrapped as untrusted; a file
saved with `read --download` lands in the task's folder, marked untrusted.
"""

import base64
import json
import mimetypes
from pathlib import Path

import typer

from ea import exitcodes
from ea.agent_cli import call, refuse_exit

drive_app = typer.Typer(help="Work an account's files.", no_args_is_help=True)

ACCOUNT = typer.Option(..., "--account", help="The drive's account, like `pepper`.")
JSON = typer.Option(False, "--json", help="Print JSON.")
UPLOAD_CAP = 5 * 1024 * 1024  # bytes, what the daemon accepts


def _line(m: dict[str, object]) -> str:
    return f"{m['id']} {m['modified']} {m['mime_type']} {m['size']}b {m['name']}"


@drive_app.command("find")
def find(
    account: str = ACCOUNT,
    query: str = typer.Argument("", help="Words in a file's name or text."),
    limit: int = typer.Option(20, "--limit", help="At most this many files."),
    as_json: bool = JSON,
) -> None:
    """Find files; shows id, modified time, type, size and name, never contents."""
    found = call(
        "GET",
        "/agent/drive/find",
        params={"account": account, "query": query, "limit": str(limit)},
    )
    if as_json:
        typer.echo(json.dumps(found))
        return
    for m in found:
        typer.echo(_line(m))


@drive_app.command("read")
def read(  # noqa: PLR0913, PLR0917 -- one option per flag
    file_id: str = typer.Argument(..., help="The file id, from `ea drive find`."),
    account: str = ACCOUNT,
    body: bool = typer.Option(
        False, "--body", help="Add the contents as text, wrapped as untrusted."
    ),
    offset: int = typer.Option(
        0, "--offset", help="Start the contents here (see its cut)."
    ),
    download: bool = typer.Option(
        False, "--download", help="Save the file to this task's folder."
    ),
    as_json: bool = JSON,
) -> None:
    """Read one file: metadata, plus contents with --body. Outside text is untrusted."""
    file = call(
        "GET",
        "/agent/drive/read",
        params={
            "account": account,
            "file_id": file_id,
            "body": str(body).lower(),
            "offset": str(offset),
            "download": str(download).lower(),
        },
    )
    if as_json:
        typer.echo(json.dumps(file))
        return
    typer.echo(_line(file["meta"]))
    saved = file["download"]
    if saved is not None:
        typer.echo(
            f"saved {saved['name']} {saved['size']}b (untrusted, {saved['source']}): "
            f"{saved['path']}"
        )
    if file["body"] is not None:
        typer.echo(file["body"])


@drive_app.command("upload")
def upload(
    file: str = typer.Argument(..., help="The file to upload, under 5 MB."),
    account: str = ACCOUNT,
    name: str = typer.Option(None, "--name", help="The name in Drive (the file's)."),
    folder: str = typer.Option(None, "--folder", help="The folder id to put it in."),
    as_json: bool = JSON,
) -> None:
    """Upload a file to the account's drive; prints its id."""
    path = Path(file)
    try:
        data = path.read_bytes()
    except OSError:
        refuse_exit(f"cannot read {path}", exitcodes.FAILED)
    if len(data) > UPLOAD_CAP:
        refuse_exit(f"{path} is over 5 MB: too large to upload", exitcodes.USAGE)
    made = call(
        "POST",
        "/agent/drive/upload",
        {
            "account": account,
            "name": name or path.name,
            "content": base64.b64encode(data).decode(),
            "mime_type": mimetypes.guess_type(path.name)[0]
            or "application/octet-stream",
            "folder": folder,
        },
    )
    typer.echo(json.dumps(made) if as_json else made["id"])


FEATURE = "drive"
MAY = ["drive find", "drive read", "drive upload"]


def register(app: typer.Typer) -> None:
    """Add `drive` to the `ea` app."""
    app.add_typer(drive_app, name="drive")
