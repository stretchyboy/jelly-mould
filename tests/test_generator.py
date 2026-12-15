import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import stl_reader

from jelly_mould.config import MouldConfig
from jelly_mould.generator import MouldGenerator


@unittest.skipUnless(shutil.which("openscad"), "OpenSCAD is required")
class SiliconeNegativeTests(unittest.TestCase):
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
