import asyncio
import json
import os
from pathlib import Path
import httpx
import typer
from rich.console import Console
from rich.progress import Progress
import engine

cli = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)
DB = Path(os.getenv("SIGNAL_DB", "signal.db"))


def show(data, machine):
    if machine:
        print(json.dumps(data))
    else:
        Console().print(data)


@cli.command()
def ingest(
    file: Path | None = typer.Option(None, exists=True, dir_okay=False, readable=True),
    simulate: bool = False,
    count: int = typer.Option(200, min=1, max=10000000),
    rate: int = typer.Option(1000, min=0),
    db: Path = DB,
    machine: bool = typer.Option(False, "--json"),
):
    """Import ordered JSON Lines or run a separate demonstration."""
    if simulate == (file is not None):
        raise typer.BadParameter("Choose exactly one of --file or --simulate.")
    source = engine.simulation(count) if simulate else engine.lines(file)
    with Progress(disable=machine) as progress:
        task = progress.add_task("Correlating", total=count if simulate else None)
        result = asyncio.run(
            engine.ingest(
                db,
                source,
                "demo" if simulate else "real",
                rate,
                lambda n: progress.advance(task, n),
            )
        )
    show(result, machine)
    if result.get("late") or result.get("invalid"):
        raise typer.Exit(2)


@cli.command()
def report(
    db: Path = DB,
    simulate: bool = False,
    machine: bool = typer.Option(False, "--json"),
    limit: int = typer.Option(5, min=1, max=50),
):
    """Show cumulative counts and recent cases."""
    engine.init(db)
    data = engine.snapshot(db, "demo" if simulate else "real")
    data["cases"] = data["cases"][:limit]
    show(data, machine)


@cli.command()
def health(url: str = "http://127.0.0.1:8000"):
    """Check the dashboard's database connection."""
    try:
        print(
            httpx.get(url.rstrip("/") + "/health", timeout=3, trust_env=False)
            .raise_for_status()
            .text
        )
    except httpx.HTTPError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1)


if __name__ == "__main__":
    cli()
