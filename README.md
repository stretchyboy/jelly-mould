# Jelly Mould Generator

Generate 3D printable jelly moulds from STL files using Python.

## Features

- 🎨 Convert any STL model into a jelly mould
- ⚙️ Configurable parameters via TOML config files
- 🖥️ Modern CLI using Typer with Rich output
- 📊 Progress tracking and detailed logging with Loguru
- 📦 Generates three components: positive model, silicone negative, and container box

## Installation

### From source

```bash
cd jelly-mould

# Create and activate a virtual environment (recommended)
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install the package in development mode
pip install -e .
```

## Usage

### Basic usage

```bash
# Generate mould from an STL file
jelly-mould generate input/model.stl

# Or run as a module
python -m jelly_mould generate input/model.stl
```

### With custom output directory

```bash
jelly-mould generate input/model.stl --output output/my-mould
```

### Using a config file

```bash
# First, create a default config file
jelly-mould init-config

# Edit config.toml, including paths.input_file
# config.toml in the current directory is loaded automatically
jelly-mould generate

# Or select a different config file
jelly-mould generate --config path/to/config.toml
```

Paths in the config are relative to the current working directory. An input
argument or `--output` overrides the corresponding configured path.

For separate models or products, keep a config for each one:

```bash
mkdir -p configs
cp config.toml configs/ripon.toml
# Edit the input_file, output_dir and mould settings for this model
jelly-mould generate --config configs/ripon.toml
```

Give each model a separate output directory to avoid overwriting files. Model
configs in `configs/` are ignored by Git, like the default `config.toml`.
Each config uses the application's defaults for any settings it omits; it
does not inherit settings from `config.toml`.

### Command-line overrides

```bash
jelly-mould generate input/model.stl \
    --size 150 \
    --silicone-thickness 6 \
    --wall-thickness 3 \
    --chocolate-thickness 2 \
    --chocolate-density 1.3 \
    --no-interpolate \
    --verbose
```

### Available commands

```bash
# Generate moulds
jelly-mould generate [INPUT_FILE] [OPTIONS]

# Create default config file
jelly-mould init-config [OPTIONS]

# Show version
jelly-mould --version

# Get help
jelly-mould --help
jelly-mould generate --help
```

### Recalculate a report

```bash
jelly-mould report --output output/my-mould --chocolate-thickness 1.5 --chocolate-density 1.3
# Or select the output directory from a config
jelly-mould report --config configs/ripon.toml
```

`report` uses the last generated geometry for that output directory; it does
not regenerate geometry or apply changed geometry settings. Without `--config`,
omitted chocolate settings use those from the last generation. With `--config`,
they come from that config; command-line overrides take precedence. Rerun
`generate` after changing the input or geometry settings. A report requires
a cache created by the current generator; existing older outputs need to be
generated again first.

## Configuration

The configuration file (`config.toml`) allows you to set default parameters:

```toml
[mould]
output_size_mm = 125
slices_per_mm = 1
silicone_thickness_mm = 5
wall_thickness_mm = 2
sample_height_ratio = 0.2
interpolate_triangles = true
minimum_spine_mm = 20
tolerance_mm = 0.2
chocolate_thickness_mm = 2
chocolate_density_g_per_ml = 1.3

[paths]
input_file = "input/model.stl"
output_dir = "output"
```

### Parameters

- **output_size_mm**: Target size of the model's longest dimension in millimeters,
  before adding silicone and container walls (subject to grid resolution)
- **slices_per_mm**: Resolution (slices per millimeter)
- **silicone_thickness_mm**: Thickness of silicone around the mould
- **wall_thickness_mm**: Thickness of the container walls
- **sample_height_ratio**: Portion of the model to use (0.0-1.0)
- **interpolate_triangles**: Whether to interpolate for smoother surfaces
- **minimum_spine_mm**: Minimum thickness for support structures
- **tolerance_mm**: Tolerance for fitting parts together
- **chocolate_thickness_mm**: Thickness used for the chocolate volume estimate
  (default 2 mm, must be non-negative)
- **chocolate_density_g_per_ml**: Assumed solid chocolate density used for the
  weight estimate (default 1.3 g/ml, must be positive)

Silicone, wall and spine thicknesses are fixed in millimeters; they do not
shrink with the model. The printed negative also includes a 2 mm gap between
its halves. Fractional silicone margins are rounded up to the nearest grid
spacing.

## Output Files

The generator creates these files in the output directory:

- `cathedral.stl` - The positive model, attached to a
  box-fitting 1 mm floor with `tolerance_mm` clearance on each side.
- `silicone_negative.stl` - The mould cavity, split
  parallel to its longest horizontal edge with a 2 mm gap for printing. Move
  the halves back together to fit the box.
- `cathedral_box.stl` - The container/frame
- `volumes.txt` - Volume and chocolate estimates, also shown during generation

The report measures the rendered meshes in cubic millimetres and millilitres
(1 ml = 1,000 mm³). Cathedral volume excludes the floor. Silicone is the
unshrunk outer negative box volume minus the assembled negative and the
floor-free cathedral volumes; the 2 mm print gap does not add volume. This
subtraction assumes the cathedral and negative do not overlap and both fit
inside the box: check the assembly before using it as a pour quantity.
Chocolate is estimated as the floor-free cathedral's exposed surface area
multiplied by the requested thickness. It excludes the floor and the
cathedral's bottom face. It is not
an exact offset shell, particularly at corners and narrow details. The estimated
weight is the chocolate volume in ml multiplied by density in g/ml. The default
1.3 g/ml is a rule of thumb for solid chocolate, not a measurement of a
specific 35% milk chocolate; recipes, temperature and trapped air affect it.
The estimated weight is chocolate in the finished coating, not the amount
needed for melting, pouring and losses.

The hidden `.cache/` inside each output directory contains the SCAD files,
printable meshes and floor-free/unsplit measurement meshes. A cache entry is
keyed by input contents, effective geometry settings, generator source and
version, geometry dependency versions and OpenSCAD version. Repeated
generation reuses verified cached meshes; changing only chocolate settings
does not rerender. Deleting the cache means the next generation must render
again, and `report` needs a new generation first. Existing older files in the
output directory are not deleted or moved automatically.

## Development

### Project structure

```
jelly-mould/
├── src/
│   └── jelly_mould/
│       ├── __init__.py
│       ├── __main__.py
│       ├── cli.py          # Typer CLI interface
│       ├── config.py       # Configuration management
│       └── generator.py    # Core mould generation logic
├── config.toml             # Default configuration
├── pyproject.toml          # Package metadata
└── README.md
```

### Running tests

```bash
# Install development dependencies
pip install -e ".[dev]"

# Run tests
pytest tests/
```

## Requirements

- Python >=3.9
- numpy
- matplotlib
- stl-reader
- solidpython2
- typer
- rich
- loguru
- tomli (Python <3.11)

## License

MIT License - see LICENSE file for details.

## Author

Martyn Eggleton <martyn.eggleton@gmail.com>

## Contributing

Contributions welcome! Please feel free to submit a Pull Request.
