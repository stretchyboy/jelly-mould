"""Volume and coating estimates for the rendered mould components."""

from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

import numpy as np
import stl_reader


@dataclass(frozen=True)
class VolumeReport:
    cathedral_mm3: float
    negative_mm3: float
    outer_mm3: float
    silicone_mm3: float
    coating_area_mm2: float
    chocolate_mm3: float
    chocolate_thickness_mm: float
    chocolate_density_g_per_ml: float

    @property
    def chocolate_weight_g(self) -> float:
        return self.chocolate_mm3 / 1000 * self.chocolate_density_g_per_ml

    def format(self) -> str:
        def volume(value: float) -> str:
            return f"{value:.2f} mm³ ({value / 1000:.2f} ml)"

        return (
            f"Cathedral, excluding floor: {volume(self.cathedral_mm3)}\n"
            f"Negative, assembled: {volume(self.negative_mm3)}\n"
            f"Negative outer box: {volume(self.outer_mm3)}\n"
            f"Silicone estimate: {volume(self.silicone_mm3)}\n"
            f"Coated cathedral surface, excluding floor: {self.coating_area_mm2:.2f} mm²\n"
            f"Chocolate estimate ({self.chocolate_thickness_mm:g} mm): "
            f"{volume(self.chocolate_mm3)}\n"
            f"Chocolate weight estimate ({self.chocolate_density_g_per_ml:g} g/ml): "
            f"{self.chocolate_weight_g:.2f} g\n"
            "Silicone assumes the cathedral and assembled negative do not overlap.\n"
            "Chocolate is surface area × thickness; corners and thin features are approximate.\n"
            "Chocolate weight excludes losses and extra chocolate needed for handling.\n"
        )


def mesh_measurements(path: Path, floor_height: float = 0.0) -> Tuple[float, float]:
    """Return volume and surface area excluding faces on the floor plane."""
    vertices, triangles = stl_reader.read(str(path))
    faces = np.asarray(vertices, dtype=np.float64)[triangles]
    cross = np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0])
    volume = abs(np.einsum("ij,ij->i", faces[:, 0], cross).sum()) / 6

    on_floor = np.all(np.abs(faces[:, :, 2] - floor_height) < 1e-6, axis=1)
    area = np.linalg.norm(cross[~on_floor], axis=1).sum() / 2
    return float(volume), float(area)


def calculate_volumes(
    cathedral_path: Path,
    negative_path: Path,
    sizes_mm: np.ndarray,
    floor_thickness_mm: float,
    chocolate_thickness_mm: float,
    chocolate_density_g_per_ml: float,
) -> VolumeReport:
    """Measure the floor-free cathedral and unsplit negative."""
    cathedral, area = mesh_measurements(cathedral_path, floor_thickness_mm)
    negative, _ = mesh_measurements(negative_path)
    outer = float(np.prod(sizes_mm))
    silicone = outer - negative - cathedral
    if cathedral < -1e-4 or silicone < -1e-4:
        raise ValueError("Calculated volume is negative; check the rendered mould geometry")
    return VolumeReport(
        cathedral_mm3=max(0.0, cathedral),
        negative_mm3=negative,
        outer_mm3=outer,
        silicone_mm3=max(0.0, silicone),
        coating_area_mm2=area,
        chocolate_mm3=area * chocolate_thickness_mm,
        chocolate_thickness_mm=chocolate_thickness_mm,
        chocolate_density_g_per_ml=chocolate_density_g_per_ml,
    )
