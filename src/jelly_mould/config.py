"""Configuration management for jelly-mould."""

from pathlib import Path
from typing import Optional
try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:
    import tomli as tomllib  # Python <3.11
from dataclasses import dataclass
from loguru import logger


@dataclass
class MouldConfig:
    """Configuration for mould generation."""
    
    # Mould parameters
    output_size_mm: float = 125
    slices_per_mm: int = 1
    silicone_thickness_mm: float = 5
    wall_thickness_mm: float = 2
    sample_height_ratio: float = 0.2
    interpolate_triangles: bool = True
    minimum_spine_mm: float = 20
    tolerance_mm: float = 0.2
    chocolate_thickness_mm: float = 2
    chocolate_density_g_per_ml: float = 1.3
    
    # Paths
    input_file: Optional[str] = None
    output_dir: str = "output"
    
    @property
    def slices(self) -> int:
        """Calculate total number of slices."""
        return int(self.output_size_mm * self.slices_per_mm)


def load_config(config_path: Optional[Path] = None) -> MouldConfig:
    """
    Load configuration from TOML file.
    
    Args:
        config_path: Path to config file. If None, uses default config.toml
        
    Returns:
        MouldConfig instance with loaded configuration
    """
    if config_path is None:
        config_path = Path("config.toml")
    
    config = MouldConfig()
    
    if config_path.exists():
        logger.info(f"Loading configuration from {config_path}")
        with open(config_path, "rb") as f:
            data = tomllib.load(f)
            
        # Update mould settings
        if "mould" in data:
            for key, value in data["mould"].items():
                if hasattr(config, key):
                    setattr(config, key, value)
                    logger.debug(f"Config: {key} = {value}")
        
        # Update paths
        if "paths" in data:
            for key, value in data["paths"].items():
                if hasattr(config, key):
                    setattr(config, key, value)
                    logger.debug(f"Config: {key} = {value}")
    else:
        logger.warning(f"Config file {config_path} not found, using defaults")
    
    return config


def save_default_config(config_path: Path) -> None:
    """
    Save a default configuration file.
    
    Args:
        config_path: Path where to save the config file
    """
    default_config = """# Jelly Mould Configuration

[mould]
# Output size in millimeters
output_size_mm = 125

# Number of slices per millimeter
slices_per_mm = 1

# Silicone thickness in millimeters
silicone_thickness_mm = 5

# Wall thickness in millimeters
wall_thickness_mm = 2

# Sample height ratio (what portion of the model to use)
sample_height_ratio = 0.2

# Whether to interpolate triangles for smoother surface
interpolate_triangles = true

# Minimum spine thickness in millimeters
minimum_spine_mm = 20

# Tolerance in millimeters
tolerance_mm = 0.2

# Approximate chocolate coating thickness in millimeters
chocolate_thickness_mm = 2

# Estimated density of solid chocolate in grams per millilitre
chocolate_density_g_per_ml = 1.3

[paths]
# Input STL file path
input_file = "input/model.stl"

# Output directory for generated files
output_dir = "output"
"""
    
    config_path.write_text(default_config)
    logger.info(f"Saved default configuration to {config_path}")
