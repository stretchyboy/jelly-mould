"""Command-line interface for jelly-mould."""

from pathlib import Path
from typing import Optional
import sys

import click
import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from loguru import logger

from jelly_mould.config import load_config, save_default_config, MouldConfig
from jelly_mould.generator import MouldGenerator
from jelly_mould import __version__

app = typer.Typer(
    name="jelly-mould",
    help="Generate 3D printable jelly moulds from STL files",
    add_completion=False,
)

console = Console()


def setup_logging(verbose: bool = False) -> None:
    """Configure loguru logger."""
    logger.remove()  # Remove default handler
    
    # Add custom handler with formatting
    log_format = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<level>{message}</level>"
    )
    
    if verbose:
        logger.add(sys.stderr, format=log_format, level="DEBUG")
    else:
        logger.add(sys.stderr, format=log_format, level="INFO")


@app.command()
def generate(
    input_file: Optional[Path] = typer.Argument(
        None,
        help="Path to input STL file (overrides the config file)",
        exists=True,
        dir_okay=False,
        readable=True,
    ),
    output_dir: Optional[Path] = typer.Option(
        None,
        "--output", "-o",
        help="Output directory for generated files (overrides the config file)",
    ),
    config_file: Optional[Path] = typer.Option(
        None,
        "--config", "-c",
        help="Path to configuration file (TOML)",
        exists=True,
        dir_okay=False,
    ),
    output_size: Optional[float] = typer.Option(
        None,
        "--size",
        help="Override output size in millimeters",
    ),
    silicone_thickness: Optional[float] = typer.Option(
        None,
        "--silicone-thickness",
        help="Override silicone thickness in millimeters",
    ),
    wall_thickness: Optional[float] = typer.Option(
        None,
        "--wall-thickness",
        help="Override wall thickness in millimeters",
    ),
    chocolate_thickness: Optional[float] = typer.Option(
        None,
        "--chocolate-thickness",
        help="Chocolate coating thickness in millimeters",
    ),
    chocolate_density: Optional[float] = typer.Option(
        None,
        "--chocolate-density",
        help="Chocolate density in grams per milliliter",
    ),
    no_interpolate: bool = typer.Option(
        False,
        "--no-interpolate",
        help="Disable triangle interpolation",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose", "-v",
        help="Enable verbose logging",
    ),
) -> None:
    """
    Generate jelly mould components from an STL file.
    
    This command processes an STL file and generates three components:
    - Cathedral: The positive model
    - Silicone negative: The mould cavity
    - Cathedral box: The container/frame
    """
    setup_logging(verbose)
    
    console.print(Panel.fit(
        f"[bold cyan]Jelly Mould Generator[/bold cyan] v{__version__}",
        border_style="cyan"
    ))
    
    try:
        # Load configuration
        config = load_config(config_file)

        if input_file is None:
            if not config.input_file:
                raise typer.BadParameter(
                    "Provide an input file as an argument or set paths.input_file in the config.",
                    param_hint="INPUT_FILE",
                )
            try:
                input_file = click.Path(
                    exists=True, dir_okay=False, readable=True, path_type=Path
                ).convert(config.input_file, None, None)
            except click.BadParameter as e:
                raise typer.BadParameter(str(e), param_hint="INPUT_FILE") from e
        if output_dir is None:
            output_dir = Path(config.output_dir)
        
        # Apply command-line overrides
        if output_size is not None:
            config.output_size_mm = output_size
            logger.info(f"Override: output_size_mm = {output_size}")
            
        if silicone_thickness is not None:
            config.silicone_thickness_mm = silicone_thickness
            logger.info(f"Override: silicone_thickness_mm = {silicone_thickness}")
            
        if wall_thickness is not None:
            config.wall_thickness_mm = wall_thickness
            logger.info(f"Override: wall_thickness_mm = {wall_thickness}")

        if chocolate_thickness is not None:
            config.chocolate_thickness_mm = chocolate_thickness
            logger.info(f"Override: chocolate_thickness_mm = {chocolate_thickness}")

        if chocolate_density is not None:
            config.chocolate_density_g_per_ml = chocolate_density
            logger.info(f"Override: chocolate_density_g_per_ml = {chocolate_density}")
            
        if no_interpolate:
            config.interpolate_triangles = False
            logger.info("Override: interpolate_triangles = False")
        
        # Display configuration
        if verbose:
            config_table = Table(title="Configuration", show_header=True)
            config_table.add_column("Parameter", style="cyan")
            config_table.add_column("Value", style="green")
            
            config_table.add_row("Output size", f"{config.output_size_mm} mm")
            config_table.add_row("Slices per mm", str(config.slices_per_mm))
            config_table.add_row("Silicone thickness", f"{config.silicone_thickness_mm} mm")
            config_table.add_row("Wall thickness", f"{config.wall_thickness_mm} mm")
            config_table.add_row("Chocolate thickness", f"{config.chocolate_thickness_mm} mm")
            config_table.add_row("Chocolate density", f"{config.chocolate_density_g_per_ml} g/ml")
            config_table.add_row("Sample height ratio", str(config.sample_height_ratio))
            config_table.add_row("Interpolate triangles", str(config.interpolate_triangles))
            config_table.add_row("Minimum spine", f"{config.minimum_spine_mm} mm")
            config_table.add_row("Tolerance", f"{config.tolerance_mm} mm")
            
            console.print(config_table)
        
        # Generate moulds
        generator = MouldGenerator(config)
        generator.generate(input_file, output_dir)
        
        console.print(
            f"\n[bold green]✨ Success![/bold green] Generated files in [cyan]{output_dir}[/cyan]"
        )
        
    except typer.BadParameter:
        raise
    except Exception as e:
        logger.exception(f"Error during generation: {e}")
        console.print(f"[bold red]Error:[/bold red] {e}", style="red")
        raise typer.Exit(code=1)


@app.command()
def report(
    output_dir: Optional[Path] = typer.Option(
        None, "--output", "-o", help="Output directory of a previous generation",
    ),
    config_file: Optional[Path] = typer.Option(
        None, "--config", "-c", help="Configuration file used to select the output directory",
        exists=True, dir_okay=False,
    ),
    chocolate_thickness: Optional[float] = typer.Option(
        None, "--chocolate-thickness", help="Chocolate coating thickness in millimeters",
    ),
    chocolate_density: Optional[float] = typer.Option(
        None, "--chocolate-density", help="Chocolate density in grams per milliliter",
    ),
) -> None:
    """Recalculate a report for the last generated geometry without rerendering."""
    setup_logging()
    try:
        config = load_config(config_file)
        if output_dir is None:
            output_dir = Path(config.output_dir)
        if config_file is not None:
            if chocolate_thickness is None:
                chocolate_thickness = config.chocolate_thickness_mm
            if chocolate_density is None:
                chocolate_density = config.chocolate_density_g_per_ml
        MouldGenerator(config).report(output_dir, chocolate_thickness, chocolate_density)
        console.print(f"[green]Report saved:[/green] {output_dir / 'volumes.txt'}")
    except Exception as e:
        logger.error(f"Cannot generate report: {e}")
        raise typer.Exit(code=1)


@app.command()
def init_config(
    output_path: Path = typer.Option(
        "config.toml",
        "--output", "-o",
        help="Where to save the default config file",
    ),
    force: bool = typer.Option(
        False,
        "--force", "-f",
        help="Overwrite existing config file",
    ),
) -> None:
    """
    Generate a default configuration file.
    
    This creates a config.toml file with all default settings
    that you can customize for your needs.
    """
    setup_logging(False)
    
    if output_path.exists() and not force:
        console.print(
            f"[yellow]Warning:[/yellow] File {output_path} already exists. "
            "Use --force to overwrite.",
            style="yellow"
        )
        raise typer.Exit(code=1)
    
    try:
        save_default_config(output_path)
        console.print(
            f"[green]✓[/green] Created default config file: [cyan]{output_path}[/cyan]"
        )
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {e}", style="red")
        raise typer.Exit(code=1)


@app.command()
def version() -> None:
    """Show version information."""
    console.print(f"jelly-mould version [cyan]{__version__}[/cyan]")


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version_flag: bool = typer.Option(
        False,
        "--version",
        help="Show version and exit",
    ),
) -> None:
    """
    Jelly Mould Generator - Create 3D printable jelly moulds from STL files.
    """
    if version_flag:
        console.print(f"jelly-mould version [cyan]{__version__}[/cyan]")
        raise typer.Exit()
    
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())


if __name__ == "__main__":
    app()
