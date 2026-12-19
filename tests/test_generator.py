import shutil
import subprocess
import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import stl_reader
from solid2.extensions.bosl2 import cube

from jelly_mould.config import MouldConfig
from jelly_mould.generator import MouldGenerator
from jelly_mould.volumes import calculate_volumes, mesh_measurements


@unittest.skipUnless(shutil.which("openscad"), "OpenSCAD is required")
class VolumeTests(unittest.TestCase):
    def render(self, shape, path):
        scad = path.with_suffix(".scad")
        shape.save_as_scad(str(scad))
        subprocess.run(
            ["openscad", "-o", str(path), str(scad)],
            check=True, capture_output=True, text=True,
        )

    def test_floor_free_volume_surface_area_and_silicone(self):
        with tempfile.TemporaryDirectory() as directory:
            cathedral_path = Path(directory) / "cathedral.stl"
            negative_path = Path(directory) / "negative.stl"
            self.render(cube([4, 3, 4]).up(1), cathedral_path)
            self.render(cube([2, 2, 2]), negative_path)
            report = calculate_volumes(
                cathedral_path, negative_path, np.array([8, 10, 6]), 1, 2, 1.25
            )

        self.assertAlmostEqual(report.cathedral_mm3, 48)
        self.assertAlmostEqual(report.negative_mm3, 8)
        self.assertAlmostEqual(report.outer_mm3, 480)
        self.assertAlmostEqual(report.silicone_mm3, 424)
        self.assertAlmostEqual(report.coating_area_mm2, 68)
        self.assertAlmostEqual(report.chocolate_mm3, 136)
        self.assertAlmostEqual(report.chocolate_weight_g, 0.17)
        self.assertIn("Chocolate weight estimate (1.25 g/ml): 0.17 g", report.format())

    def test_surface_excludes_bottom_face(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cube.stl"
            self.render(cube([4, 3, 5]).up(1), path)
            volume, area = mesh_measurements(path, 1)
        self.assertAlmostEqual(volume, 60)
        self.assertAlmostEqual(area, 82)

    def test_invalid_chocolate_thickness_fails_before_generation(self):
        generator = MouldGenerator(MouldConfig(chocolate_thickness_mm=float("nan")))
        with self.assertRaisesRegex(ValueError, "Chocolate thickness"):
            generator.generate(Path("unused.stl"), Path("unused"))

    def test_invalid_chocolate_density_fails_before_generation(self):
        for density in (0, -1, float("nan"), float("inf")):
            with self.subTest(density=density):
                generator = MouldGenerator(MouldConfig(chocolate_density_g_per_ml=density))
                with self.assertRaisesRegex(ValueError, "Chocolate density"):
                    generator.generate(Path("unused.stl"), Path("unused"))

    @patch("jelly_mould.generator.logger")
    def test_generation_exports_and_measures_unsplit_floor_free_parts(self, _logger):
        config = MouldConfig(
            output_size_mm=12, silicone_thickness_mm=3, minimum_spine_mm=3,
            interpolate_triangles=False,
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "input.stl"
            self.render(cube([12, 8, 6]), input_path)
            output = root / "output"
            MouldGenerator(config).generate(input_path, output)
            state = json.loads((output / ".cache" / "current.json").read_text())
            cached = output / ".cache" / state["key"]
            cathedral, _ = mesh_measurements(cached / "cathedral_no_floor.stl", 1)
            assembled, _ = mesh_measurements(cached / "silicone_negative_assembled.stl")
            split, _ = mesh_measurements(output / "silicone_negative.stl")
            report = (output / "volumes.txt").read_text()

            self.assertGreater(cathedral, 0)
            self.assertGreater(assembled, 0)
            self.assertAlmostEqual(assembled, split, delta=0.1)
            self.assertIn(f"Cathedral, excluding floor: {cathedral:.2f} mm³", report)
            self.assertIn(f"Negative, assembled: {assembled:.2f} mm³", report)
            self.assertIn("Chocolate weight estimate (1.3 g/ml):", report)
            self.assertEqual(
                {p.name for p in output.iterdir()},
                {".cache", "cathedral.stl", "silicone_negative.stl", "cathedral_box.stl", "volumes.txt"},
            )
            (output / "cathedral.stl").unlink()
            config.chocolate_thickness_mm = 1
            generator = MouldGenerator(config)
            with patch.object(generator, "_render_geometry", side_effect=AssertionError("rendered again")):
                generator.generate(input_path, output)
            self.assertTrue((output / "cathedral.stl").exists())
            self.assertIn("Chocolate estimate (1 mm):", (output / "volumes.txt").read_text())
            generator.report(output, 3, 1.2)
            text = (output / "volumes.txt").read_text()
            self.assertIn("Chocolate estimate (3 mm):", text)
            self.assertIn("Chocolate weight estimate (1.2 g/ml):", text)
            (output / "cathedral.stl").write_text("modified")
            with self.assertRaisesRegex(ValueError, "differs from cached geometry"):
                generator.report(output)
            shutil.copyfile(cached / "cathedral.stl", output / "cathedral.stl")
            (cached / "cathedral_no_floor.stl").write_text("corrupt")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                generator.report(output)
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                generator.generate(input_path, output)

    @patch("jelly_mould.generator.logger")
    def test_geometry_changes_invalidate_cache(self, _logger):
        config = MouldConfig(
            output_size_mm=12, silicone_thickness_mm=3, minimum_spine_mm=3,
            interpolate_triangles=False,
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "input.stl"
            self.render(cube([12, 8, 6]), input_path)
            output = root / "output"
            generator = MouldGenerator(config)
            generator.generate(input_path, output)
            first = json.loads((output / ".cache" / "current.json").read_text())["key"]
            config.wall_thickness_mm = 3
            generator.generate(input_path, output)
            second = json.loads((output / ".cache" / "current.json").read_text())["key"]
            self.assertNotEqual(first, second)
            self.render(cube([12, 8, 7]), input_path)
            generator.generate(input_path, output)
            third = json.loads((output / ".cache" / "current.json").read_text())["key"]
            self.assertNotEqual(second, third)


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

        width = sizes[1] - 2 * config.tolerance_mm - 1
        depth = sizes[0] - 2 * config.tolerance_mm - 1
        probe = cube([width, depth, 1]).left(width / 2).back(depth / 2)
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
        np.testing.assert_allclose(np.ptp(floor_vertices, axis=0), [width, depth, 1], atol=1e-4)
        faces = floor_vertices[floor_triangles]
        volume = abs(np.einsum("ij,ij->i", faces[:, 0], np.cross(faces[:, 1], faces[:, 2])).sum()) / 6
        self.assertAlmostEqual(float(volume), width * depth, delta=0.01)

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
