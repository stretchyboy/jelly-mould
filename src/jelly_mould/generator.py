"""Core mould generation logic."""

from pathlib import Path
import json
import math
import shutil
import tempfile
from typing import Tuple
import numpy as np
import stl_reader
from solid2 import debug
from solid2.extensions.bosl2 import heightfield, cube
from loguru import logger
from rich.progress import Progress, SpinnerColumn, TextColumn

from jelly_mould.config import MouldConfig
from jelly_mould.cache import PRINT_FILES, file_hash, geometry_key, read_manifest, write_manifest
from jelly_mould.volumes import calculate_volumes


FLOOR_THICKNESS_MM = 1


class MouldGenerator:
    """Generator for creating jelly moulds from STL files."""
    
    def __init__(self, config: MouldConfig):
        """
        Initialize the mould generator.
        
        Args:
            config: Configuration for mould generation
        """
        self.config = config
        self.vertices = None
        self.indices = None
        self.grid = None
        self.outer_grid = None
        self.sizes_mm = None
        
    def load_stl(self, stl_path: Path) -> None:
        """
        Load STL file and prepare vertices.
        
        Args:
            stl_path: Path to the STL file
        """
        logger.info(f"Loading STL file: {stl_path}")
        self.vertices, self.indices = stl_reader.read(str(stl_path))
        logger.debug(f"Loaded {len(self.vertices)} vertices and {len(self.indices)} triangles")
        
    def process_vertices(self) -> np.ndarray:
        """
        Process and filter vertices based on configuration.
        
        Returns:
            Processed and scaled vertices
        """
        logger.info("Processing vertices...")
        
        # Zero the vertices
        zeroed = self.vertices - self.vertices.min(axis=0)
        maxes = zeroed.max(axis=0)
        
        # Filter by height
        filter_height = self.config.sample_height_ratio * maxes[2]
        logger.debug(f"Filter height: {filter_height:.2f}")
        
        idx = np.where(zeroed[:, 2] > filter_height)
        samples = zeroed[idx]
        logger.debug(f"Filtered to {len(samples)} samples")
        
        # Zero samples
        minimums = samples.min(axis=0)
        zeroed_samples_translation = [minimums[0], minimums[1], 0]
        zeroed_samples = samples - zeroed_samples_translation
        
        maxes = zeroed_samples.max(axis=0)
        
        # Scale to slices
        slice_length = max(maxes) / (self.config.slices - 1)
        logger.info(f"Slices: {self.config.slices}, Slice length: {slice_length:.4f}")
        
        slice_scaled = (zeroed - zeroed_samples_translation) / slice_length
        
        return slice_scaled, slice_length, maxes, filter_height
        
    def interpolate_triangles(self, slice_scaled: np.ndarray) -> np.ndarray:
        """
        Interpolate triangles for smoother surface.
        
        Args:
            slice_scaled: Scaled vertex data
            
        Returns:
            Scaled vertices with interpolated points
        """
        if not self.config.interpolate_triangles:
            logger.info("Skipping triangle interpolation")
            return slice_scaled
            
        logger.info("Interpolating triangles...")
        new_points = []
        
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            transient=True,
        ) as progress:
            task = progress.add_task(
                f"Processing {len(self.indices)} triangles...",
                total=len(self.indices)
            )
            
            for triangle in self.indices:
                xs = []
                ys = []
                zs = []
                for i in triangle:
                    xs.append(slice_scaled[i][0])
                    ys.append(slice_scaled[i][1])
                    zs.append(slice_scaled[i][2])
                mean_height = sum(zs) / 3
                
                for x in range(int(min(xs)), int(max(xs))):
                    for y in range(int(min(ys)), int(max(ys))):
                        denominator = ((ys[1] - ys[2]) * (xs[0] - xs[2]) +
                                     (xs[2] - xs[1]) * (ys[0] - ys[2]))
                        if denominator != 0:
                            a = ((ys[1] - ys[2]) * (x - xs[2]) +
                                (xs[2] - xs[1]) * (y - ys[2])) / denominator
                            b = ((ys[2] - ys[0]) * (x - xs[2]) +
                                (xs[0] - xs[2]) * (y - ys[2])) / denominator
                            c = 1 - a - b
                            if a >= 0 and b >= 0 and c >= 0:
                                # Calculate height (using mean for now)
                                z = mean_height
                                new_points.append([x, y, z])
                
                progress.update(task, advance=1)
        
        logger.info(f"Added {len(new_points)} interpolated points")
        if not new_points:
            return slice_scaled
        return np.concatenate((slice_scaled, new_points), axis=0)
        
    def build_grids(self, slice_scaled: np.ndarray, slice_length: float, 
                   filter_height: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """
        Build height grids for mould generation.
        
        Args:
            slice_scaled: Scaled vertex data
            slice_length: Length of each slice
            filter_height: Height filter threshold
            
        Returns:
            Tuple of (grid, outer_grid, sizes_mm)
        """
        logger.info("Building height grids...")
        
        # Filter by height again
        idx2 = np.where(slice_scaled[:, 2] > (filter_height / slice_length))
        slice_scaled = slice_scaled[idx2]
        slice_scaled = slice_scaled.astype(int)
        
        resolution = self.config.slices_per_mm
        silicone_thickness = int(np.ceil(self.config.silicone_thickness_mm * resolution))
        maxes = slice_scaled.max(axis=0)
        slice_scaled = slice_scaled + [silicone_thickness, silicone_thickness, 0]

        grid_shape = (
            int(maxes[0]) + 2 * silicone_thickness + 1,
            int(maxes[1]) + 2 * silicone_thickness + 1,
        )
        sizes_mm = np.array([
            (grid_shape[0] - 1) / resolution,
            (grid_shape[1] - 1) / resolution,
            maxes[2] / resolution + 2 * self.config.silicone_thickness_mm,
        ])
        logger.debug(f"Grid sizes (mm): {sizes_mm}")
        
        grid = np.zeros(grid_shape)
        outer_grid = np.zeros(grid_shape)
        
        logger.info("Filling grids...")
        # Include points just outside the grid if their silicone margin reaches it.
        for x, y, z in slice_scaled:
            if 0 <= x < grid_shape[0] and 0 <= y < grid_shape[1]:
                grid[x, y] = max(grid[x, y], z)
            x_start, x_end = max(0, x - silicone_thickness), min(grid_shape[0], x + silicone_thickness + 1)
            y_start, y_end = max(0, y - silicone_thickness), min(grid_shape[1], y + silicone_thickness + 1)
            if x_start < x_end and y_start < y_end:
                region = outer_grid[x_start:x_end, y_start:y_end]
                np.maximum(region, z, out=region)
        
        logger.info("Grids built successfully")
        return grid, outer_grid, sizes_mm
        
    def generate_cathedral(self, grid: np.ndarray, sizes_mm: np.ndarray):
        """
        Generate the cathedral (positive) model.
        
        Args:
            grid: Height grid data
            sizes_mm: Dimensions in millimeters
            
        Returns:
            OpenSCAD object for the cathedral
        """
        logger.info("Generating cathedral model...")
        floor_thickness_mm = FLOOR_THICKNESS_MM

        floor = cube([
            sizes_mm[1] - (2 * self.config.tolerance_mm),
            sizes_mm[0] - (2 * self.config.tolerance_mm),
            floor_thickness_mm
        ]).back((sizes_mm[0] - (2 * self.config.tolerance_mm)) / 2
               ).left((sizes_mm[1] - (2 * self.config.tolerance_mm)) / 2)
        cathedral = floor + self.generate_cathedral_without_floor(grid, sizes_mm)
        
        logger.info("Cathedral model generated")
        return cathedral

    def generate_cathedral_without_floor(self, grid: np.ndarray, sizes_mm: np.ndarray):
        """Generate the cathedral above its floor, in its printed position."""
        tolerance_box = cube([
            sizes_mm[1] - (2 * self.config.tolerance_mm),
            sizes_mm[0] - (2 * self.config.tolerance_mm),
            sizes_mm[2]
        ]).back((sizes_mm[0] - (2 * self.config.tolerance_mm)) / 2
               ).left((sizes_mm[1] - (2 * self.config.tolerance_mm)) / 2)
        return (heightfield(
            size=[sizes_mm[1], sizes_mm[0]],
            bottom=-FLOOR_THICKNESS_MM,
            data=grid / self.config.slices_per_mm
        ) & tolerance_box).up(FLOOR_THICKNESS_MM)
        
    def generate_silicone_negative(self, outer_grid: np.ndarray, sizes_mm: np.ndarray):
        """
        Generate the silicone negative mould.
        
        Args:
            outer_grid: Outer height grid data
            sizes_mm: Dimensions in millimeters
            
        Returns:
            OpenSCAD object for the silicone negative
        """
        logger.info("Generating silicone negative...")
        silicone_negative = self.generate_assembled_negative(outer_grid, sizes_mm)

        # Split parallel to the longer horizontal edge, retaining both cut faces.
        split_axis = 1 if sizes_mm[1] >= sizes_mm[0] else 0
        half_size = [sizes_mm[1], sizes_mm[0], sizes_mm[2]]
        half_size[split_axis] /= 2
        half_box = cube(half_size).back(half_size[1] / 2).left(half_size[0] / 2)
        cut_offset = [0.0, 0.0, 0.0]
        cut_offset[split_axis] = half_size[split_axis] / 2
        gap_offset = [0.0, 0.0, 0.0]
        gap_offset[split_axis] = 1

        negative_half = (
            silicone_negative - half_box.translate(cut_offset)
        ).translate([-value for value in gap_offset])
        positive_half = (
            silicone_negative - half_box.translate([-value for value in cut_offset])
        ).translate(gap_offset)

        logger.info("Silicone negative generated")
        return negative_half + positive_half

    def generate_assembled_negative(self, outer_grid: np.ndarray, sizes_mm: np.ndarray):
        """Generate the negative before splitting it for printing."""
        inner_box = cube([
            sizes_mm[1], sizes_mm[0], sizes_mm[2]
        ]).back(sizes_mm[0] / 2).left(sizes_mm[1] / 2)
        
        outer_fat = debug()(heightfield(
            size=[sizes_mm[1], sizes_mm[0]],
            bottom=-1,
            data=(outer_grid / self.config.slices_per_mm + self.config.silicone_thickness_mm)
        ).rotateY(180))
        
        silicone_negative = inner_box - outer_fat.up(sizes_mm[2] + 1)
        
        # Add cross supports
        cross_support = cube([
            self.config.minimum_spine_mm,
            sizes_mm[0] - self.config.minimum_spine_mm,
            sizes_mm[2] + self.config.minimum_spine_mm
        ]).back((sizes_mm[0] - self.config.minimum_spine_mm) / 2
               ).down(self.config.minimum_spine_mm / 2)
        
        silicone_negative = silicone_negative - cross_support
        silicone_negative = silicone_negative - cross_support.left(
            (sizes_mm[1] + self.config.minimum_spine_mm) / 2
        )
        silicone_negative = silicone_negative - cross_support.right(
            (sizes_mm[1] - self.config.minimum_spine_mm) / 2
        )
        
        # Apply tolerance box
        tolerance_box = cube([
            sizes_mm[1] - (2 * self.config.tolerance_mm),
            sizes_mm[0] - (2 * self.config.tolerance_mm),
            sizes_mm[2]
        ]).back((sizes_mm[0] - (2 * self.config.tolerance_mm)) / 2
               ).left((sizes_mm[1] - (2 * self.config.tolerance_mm)) / 2)
        
        return silicone_negative & tolerance_box
        
    def generate_cathedral_box(self, sizes_mm: np.ndarray):
        """
        Generate the cathedral box (container).
        
        Args:
            sizes_mm: Dimensions in millimeters
            
        Returns:
            OpenSCAD object for the cathedral box
        """
        logger.info("Generating cathedral box...")
        
        inner_box = cube([
            sizes_mm[1], sizes_mm[0], sizes_mm[2]
        ]).back(sizes_mm[0] / 2).left(sizes_mm[1] / 2)
        
        outer_box = cube([
            sizes_mm[1] + self.config.wall_thickness_mm,
            sizes_mm[0] + self.config.wall_thickness_mm,
            sizes_mm[2]
        ]).back((sizes_mm[0] + self.config.wall_thickness_mm) / 2
               ).left((sizes_mm[1] + self.config.wall_thickness_mm) / 2)
        
        # Cutout in bottom of box so you can push the cathedral out easily
        cutout = cube([
            sizes_mm[1]*0.8,
            sizes_mm[0]*0.8,
            self.config.wall_thickness_mm
        ]).back(sizes_mm[0]*0.8 / 2).left(sizes_mm[1]*0.8 / 2)
        outer_box = outer_box - cutout

        cathedral_box = outer_box - inner_box.up(self.config.wall_thickness_mm)
        
        logger.info("Cathedral box generated")
        return cathedral_box
        
    def generate(self, input_path: Path, output_dir: Path) -> None:
        """
        Generate all mould components.
        
        Args:
            input_path: Path to input STL file
            output_dir: Directory for output files
        """
        self._validate_chocolate(self.config.chocolate_thickness_mm, self.config.chocolate_density_g_per_ml)
        key = geometry_key(input_path, self.config)
        cache_root = output_dir / ".cache"
        cache_root.mkdir(parents=True, exist_ok=True)
        entry = cache_root / key
        if entry.exists():
            read_manifest(entry)
            logger.info(f"Reusing cached geometry: {key}")
        else:
            with tempfile.TemporaryDirectory(prefix=".building-", dir=cache_root) as temporary:
                staging = Path(temporary)
                self._render_geometry(input_path, staging)
                if geometry_key(input_path, self.config) != key:
                    raise ValueError("Input or geometry environment changed during generation; retry")
                try:
                    staging.rename(entry)
                except FileExistsError:
                    read_manifest(entry)
            logger.info(f"Cached geometry: {key}")

        for name in PRINT_FILES:
            shutil.copyfile(entry / name, output_dir / name)
        state = {
            "key": key,
            "chocolate_thickness_mm": self.config.chocolate_thickness_mm,
            "chocolate_density_g_per_ml": self.config.chocolate_density_g_per_ml,
        }
        self._write_state(cache_root, state)
        self.report(output_dir)
        logger.success("✨ Mould generation complete!")

    @staticmethod
    def _validate_chocolate(thickness: float, density: float) -> None:
        if not math.isfinite(thickness) or thickness < 0:
            raise ValueError("Chocolate thickness must be a finite, non-negative number")
        if not math.isfinite(density) or density <= 0:
            raise ValueError("Chocolate density must be a finite, positive number")

    @staticmethod
    def _write_state(cache_root: Path, state: dict) -> None:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache_root, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                json.dump(state, stream)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(cache_root / "current.json")
        finally:
            temporary.unlink(missing_ok=True)

    def report(self, output_dir: Path, thickness=None, density=None) -> None:
        """Report on the last successfully generated geometry in output_dir."""
        cache_root = output_dir / ".cache"
        try:
            state = json.loads((cache_root / "current.json").read_text(encoding="utf-8"))
            key = state["key"]
            if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
                raise ValueError("invalid cache key")
            thickness = state["chocolate_thickness_mm"] if thickness is None else thickness
            density = state["chocolate_density_g_per_ml"] if density is None else density
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"No valid cached generation in {output_dir}; run generate first: {exc}") from exc
        self._validate_chocolate(thickness, density)
        entry = cache_root / key
        manifest = read_manifest(entry)
        for name in PRINT_FILES:
            if not (output_dir / name).is_file() or file_hash(output_dir / name) != manifest["files"][name]:
                raise ValueError(f"Printable file {output_dir / name} is missing or differs from cached geometry; run generate again")
        report = calculate_volumes(
            entry / "cathedral_no_floor.stl",
            entry / "silicone_negative_assembled.stl",
            np.asarray(manifest["sizes_mm"]),
            manifest["floor_thickness_mm"],
            thickness,
            density,
        )
        report_text = report.format()
        (output_dir / "volumes.txt").write_text(report_text, encoding="utf-8")
        logger.info("\n" + report_text)

    def _render_geometry(self, input_path: Path, output_dir: Path) -> None:
        # Load STL
        self.load_stl(input_path)
        
        # Process vertices
        slice_scaled, slice_length, maxes, filter_height = self.process_vertices()
        
        # Interpolate triangles if needed
        slice_scaled = self.interpolate_triangles(slice_scaled)
        
        # Build grids
        grid, outer_grid, sizes_mm = self.build_grids(slice_scaled, slice_length, filter_height)
        
        # Generate models
        cathedral = self.generate_cathedral(grid, sizes_mm)
        silicone_negative = self.generate_silicone_negative(outer_grid, sizes_mm)
        cathedral_box = self.generate_cathedral_box(sizes_mm)
        
        # Save outputs
        output_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"Saving files to {output_dir}")
        
        cathedral.save_as_stl(str(output_dir / "cathedral.stl"))
        
        silicone_negative.save_as_stl(str(output_dir / "silicone_negative.stl"))
        
        cathedral_box.save_as_stl(str(output_dir / "cathedral_box.stl"))

        cathedral_without_floor = self.generate_cathedral_without_floor(grid, sizes_mm)
        assembled_negative = self.generate_assembled_negative(outer_grid, sizes_mm)
        cathedral_without_floor.save_as_stl(str(output_dir / "cathedral_no_floor.stl"))
        assembled_negative.save_as_stl(str(output_dir / "silicone_negative_assembled.stl"))

        write_manifest(output_dir, sizes_mm, FLOOR_THICKNESS_MM)
