"""The `ea` command line, always run as `uv run ea <cmd>`."""

import typer

app = typer.Typer(no_args_is_help=True, rich_markup_mode="rich")


@app.callback()
def main() -> None:
    """Ea, the executive assistant."""
