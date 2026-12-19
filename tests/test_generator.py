import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import stl_reader
from solid2.extensions.bosl2 import cube

from jelly_mould.config import MouldConfig
from jelly_mould.generator import MouldGenerator


class InterpolationTests(unittest.TestCase):
    def test_triangle_smaller_than_grid_adds_no_points(self):
        generator = MouldGenerator(MouldConfig())
        generator.indices = np.array([[0, 1, 2]])
        vertices = np.array([[0.1, 0.1, 1], [0.2, 0.1, 1], [0.1, 0.2, 1]])

        with patch("jelly_mould.generator.logger"):
            result = generator.interpolate_triangles(vertices)

        np.testing.assert_array_equal(result, vertices)


class GridSizingTests(unittest.TestCase):
    @patch("jelly_mould.generator.logger")
    def test_grid_dimensions_and_points_use_millimetres_at_each_resolution(self, _logger):
        for resolution in (1, 2, 4):
            with self.subTest(resolution=resolution):
                generator = MouldGenerator(MouldConfig(
                    output_size_mm=30, slices_per_mm=resolution,
                    silicone_thickness_mm=5,
                ))
                points = np.array([[0, 0, 6], [28, 14, 6]]) * resolution
                grid, outer, sizes = generator.build_grids(points, 1, 0)

                np.testing.assert_allclose(sizes, [38, 24, 16])
                self.assertEqual(grid.shape, (38 * resolution + 1, 24 * resolution + 1))
                self.assertEqual(np.count_nonzero(grid), 2)
                self.assertEqual(grid[33 * resolution, 19 * resolution], 6 * resolution)
                self.assertEqual(outer[38 * resolution, 19 * resolution], 6 * resolution)

    @patch("jelly_mould.generator.logger")
    def test_fractional_silicone_thickness_is_supported(self, _logger):
        generator = MouldGenerator(MouldConfig(
            slices_per_mm=2, silicone_thickness_mm=2.25,
        ))
        grid, _, sizes = generator.build_grids(
            np.array([[0, 0, 2], [20, 10, 4]]), 1, 0
        )
        self.assertEqual(grid.shape, (31, 21))
        np.testing.assert_allclose(sizes, [15, 10, 6.5])


@unittest.skipUnless(shutil.which("openscad"), "OpenSCAD is required")
class CathedralFloorTests(unittest.TestCase):
    @patch("jelly_mould.generator.logger")
    def test_floor_is_solid_attached_and_fits_inside_box(self, _logger):
        config = MouldConfig(wall_thickness_mm=2, tolerance_mm=0.2)
        generator = MouldGenerator(config)
        sizes = np.array([20, 30, 20])
        grid = np.zeros((5, 5))
        grid[1:4, 1:4] = 8
        cathedral = generator.generate_cathedral(grid, sizes)
        box = generator.generate_cathedral_box(sizes)

        self.assertIn("// Raft/floor: 0.5 mm thick", cathedral.as_scad())
        width = sizes[1] - 2 * config.tolerance_mm - 1
        depth = sizes[0] - 2 * config.tolerance_mm - 1
        probe = cube([width, depth, 0.5]).left(width / 2).back(depth / 2)
        sentinel = cube([1, 1, 1]).right(100)
        collision = (cathedral.up(config.wall_thickness_mm) & box) + sentinel

        with tempfile.TemporaryDirectory() as directory:
            meshes = []
            for name, shape in (("cathedral", cathedral), ("floor", cathedral & probe),
                                ("collision", collision)):
                scad = Path(directory) / f"{name}.scad"
                stl = Path(directory) / f"{name}.stl"
                shape.save_as_scad(str(scad))
                subprocess.run(
                    ["openscad", "-o", str(stl), str(scad)],
                    check=True, capture_output=True, text=True,
                )
                meshes.append(stl_reader.read(str(stl)))

        vertices, triangles = meshes[0]
        neighbors = [set() for _ in vertices]
        for a, b, c in triangles:
            neighbors[a].update((b, c))
            neighbors[b].update((a, c))
            neighbors[c].update((a, b))
        visited, pending = {0}, [0]
        while pending:
            for neighbor in neighbors[pending.pop()] - visited:
                visited.add(neighbor)
                pending.append(neighbor)
        self.assertEqual(len(visited), len(vertices))
        self.assertGreater(float(vertices[:, 2].max()), config.wall_thickness_mm)

        floor_vertices, floor_triangles = meshes[1]
        np.testing.assert_allclose(np.ptp(floor_vertices, axis=0), [width, depth, 0.5], atol=1e-4)
        faces = floor_vertices[floor_triangles]
        volume = abs(np.einsum("ij,ij->i", faces[:, 0], np.cross(faces[:, 1], faces[:, 2])).sum()) / 6
        self.assertAlmostEqual(float(volume), width * depth * 0.5, delta=0.01)

        collision_vertices, _ = meshes[2]
        np.testing.assert_allclose(np.ptp(collision_vertices, axis=0), [1, 1, 1], atol=1e-4)


@unittest.skipUnless(shutil.which("openscad"), "OpenSCAD is required")
class SiliconeNegativeTests(unittest.TestCase):
    @patch("jelly_mould.generator.logger")
    def test_silicone_height_is_independent_of_resolution(self, _logger):
        heights = []
        with tempfile.TemporaryDirectory() as directory:
            for resolution in (1, 2):
                generator = MouldGenerator(MouldConfig(
                    slices_per_mm=resolution, silicone_thickness_mm=4,
                    minimum_spine_mm=3,
                ))
                outer = np.full((9, 13), 6 * resolution)
                negative = generator.generate_silicone_negative(outer, np.array([24, 36, 16]))
                scad = Path(directory) / f"negative{resolution}.scad"
                stl = Path(directory) / f"negative{resolution}.stl"
                negative.save_as_scad(str(scad))
                subprocess.run(
                    ["openscad", "-o", str(stl), str(scad)],
                    check=True, capture_output=True, text=True,
                )
                vertices, _ = stl_reader.read(str(stl))
                heights.append(np.ptp(vertices[:, 2]))
        self.assertAlmostEqual(float(heights[0]), float(heights[1]), places=5)

    @patch("jelly_mould.generator.logger")
    def test_rendered_parts_shrink_with_model(self, _logger):
        rendered_sizes = []
        for model_size in (12, 24):
            with self.subTest(model_size=model_size):
                config = MouldConfig(
                    output_size_mm=model_size, slices_per_mm=2,
                    silicone_thickness_mm=3, wall_thickness_mm=2,
                    minimum_spine_mm=3, tolerance_mm=0.1,
                )
                generator = MouldGenerator(config)
                generator.vertices = np.array([
                    [0, 0, 0], [0, 0, 6], [24, 0, 6],
                    [0, 12, 6], [24, 12, 6],
                ], dtype=float)
                points, slice_length, _, filter_height = generator.process_vertices()
                grid, outer, sizes = generator.build_grids(points, slice_length, filter_height)
                parts = (
                    generator.generate_cathedral(grid, sizes),
                    generator.generate_silicone_negative(outer, sizes),
                    generator.generate_cathedral_box(sizes),
                )
                dimensions = []
                with tempfile.TemporaryDirectory() as directory:
                    for index, part in enumerate(parts):
                        scad = Path(directory) / f"part{index}.scad"
                        stl = Path(directory) / f"part{index}.stl"
                        part.save_as_scad(str(scad))
                        subprocess.run(
                            ["openscad", "-o", str(stl), str(scad)],
                            check=True, capture_output=True, text=True,
                        )
                        vertices, _ = stl_reader.read(str(stl))
                        dimensions.append(np.ptp(vertices, axis=0))
                np.testing.assert_allclose(
                    dimensions[0][:2], sizes[[1, 0]] - 2 * config.tolerance_mm, atol=1e-4
                )
                np.testing.assert_allclose(
                    dimensions[1][:2],
                    sizes[[1, 0]] - 2 * config.tolerance_mm + [2, 0], atol=1e-4,
                )
                np.testing.assert_allclose(
                    dimensions[2][:2], sizes[[1, 0]] + config.wall_thickness_mm, atol=1e-4
                )
                rendered_sizes.append(np.array(dimensions))
        self.assertTrue(np.all(rendered_sizes[0][:, :2] < rendered_sizes[1][:, :2]))

    def test_split_runs_parallel_to_longest_edge(self):
        for sizes, split_axis in (([40, 60, 25], 1), ([60, 40, 25], 0)):
            with self.subTest(sizes=sizes):
                self.assert_split(sizes, split_axis)

    def assert_split(self, dimensions, split_axis):
        config = MouldConfig(minimum_spine_mm=8)
        generator = MouldGenerator(config)
        sizes = np.array(dimensions)
        with patch("jelly_mould.generator.logger"):
            negative = generator.generate_silicone_negative(np.ones((8, 12)) * 3, sizes)

        with tempfile.TemporaryDirectory() as directory:
            scad = Path(directory) / "negative.scad"
            stl = Path(directory) / "negative.stl"
            negative.save_as_scad(str(scad))
            subprocess.run(
                ["openscad", "-o", str(stl), str(scad)],
                check=True, capture_output=True, text=True,
            )
            vertices, triangles = stl_reader.read(str(stl))

        coordinates = vertices[:, split_axis]
        split_size = sizes[1 - split_axis]
        self.assertAlmostEqual(float(coordinates.min()), -split_size / 2 + config.tolerance_mm - 1, places=5)
        self.assertAlmostEqual(float(coordinates.max()), split_size / 2 - config.tolerance_mm + 1, places=5)
        self.assertAlmostEqual(float(coordinates[coordinates < 0].max()), -1)
        self.assertAlmostEqual(float(coordinates[coordinates > 0].min()), 1)
        self.assertTrue(np.all((coordinates <= -1) | (coordinates >= 1)))

        neighbors = [set() for _ in vertices]
        for triangle in triangles:
            a, b, c = map(int, triangle)
            neighbors[a].update((b, c))
            neighbors[b].update((a, c))
            neighbors[c].update((a, b))
        remaining = set(range(len(vertices)))
        components = []
        while remaining:
            pending = [remaining.pop()]
            component = set(pending)
            while pending:
                for neighbor in neighbors[pending.pop()] & remaining:
                    remaining.remove(neighbor)
                    component.add(neighbor)
                    pending.append(neighbor)
            components.append(component)

        self.assertEqual(len(components), 2)
        self.assertEqual(
            sorted(np.sign(coordinates[list(component)]).tolist()[0] for component in components),
            [-1, 1],
        )


if __name__ == "__main__":
    unittest.main()
