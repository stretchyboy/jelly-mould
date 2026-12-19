"""Content-addressed storage for generated geometry."""

import hashlib
import json
import platform
import shlex
import subprocess
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from typing import Dict

from solid2.config import config as solid_config

from jelly_mould import __version__
from jelly_mould.config import MouldConfig


PRINT_FILES = ("cathedral.stl", "silicone_negative.stl", "cathedral_box.stl")
MEASUREMENT_FILES = ("cathedral_no_floor.stl", "silicone_negative_assembled.stl")
SCAD_FILES = tuple(name + ".scad" for name in PRINT_FILES + MEASUREMENT_FILES)
CACHE_FILES = PRINT_FILES + MEASUREMENT_FILES + SCAD_FILES


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def geometry_key(input_path: Path, config: MouldConfig) -> str:
    settings = asdict(config)
    for key in ("input_file", "output_dir", "chocolate_thickness_mm", "chocolate_density_g_per_ml"):
        settings.pop(key)
    renderer = solid_config.openscad_stl_command
    executable = shlex.split(renderer)[0]
    renderer_version = subprocess.run(
        [executable, "--version"], check=True, capture_output=True, text=True
    )
    identity = {
        "input_sha256": file_hash(input_path),
        "geometry": settings,
        "jelly_mould_version": __version__,
        "generator_sha256": file_hash(Path(__file__).with_name("generator.py")),
        "cache_sha256": file_hash(Path(__file__)),
        "dependencies": {name: version(name) for name in ("numpy", "stl-reader", "solidpython2")},
        "python": platform.python_version(),
        "renderer_command": renderer,
        "renderer_version": renderer_version.stdout + renderer_version.stderr,
    }
    return hashlib.sha256(json.dumps(identity, sort_keys=True, allow_nan=False).encode()).hexdigest()


def write_manifest(directory: Path, sizes_mm, floor_thickness_mm: float) -> None:
    manifest = {
        "sizes_mm": list(map(float, sizes_mm)),
        "floor_thickness_mm": floor_thickness_mm,
        "files": {name: file_hash(directory / name) for name in CACHE_FILES},
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def read_manifest(directory: Path) -> Dict:
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if set(manifest["files"]) != set(CACHE_FILES):
            raise ValueError("unexpected file list")
        for name in CACHE_FILES:
            if file_hash(directory / name) != manifest["files"][name]:
                raise ValueError(f"checksum mismatch for {name}")
        sizes = manifest["sizes_mm"]
        if len(sizes) != 3 or not all(isinstance(value, (int, float)) and 0 < value < float("inf") for value in sizes):
            raise ValueError("invalid box dimensions")
        floor = manifest["floor_thickness_mm"]
        if not isinstance(floor, (int, float)) or not 0 < floor < float("inf"):
            raise ValueError("invalid floor thickness")
        return manifest
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Invalid geometry cache at {directory}: {exc}. Remove that cache entry and regenerate.") from exc
