import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from jelly_mould.cli import app


class GeneratePathsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.input_file = self.root / "model.stl"
        self.input_file.touch()
        self.config_file = self.root / "config.toml"
        self.runner = CliRunner()

    def write_config(self, input_file, output_dir="configured-output"):
        self.config_file.write_text(
            f'[paths]\ninput_file = "{input_file}"\noutput_dir = "{output_dir}"\n'
        )

    @patch("jelly_mould.cli.MouldGenerator")
    def test_configured_paths_are_used(self, generator):
        self.write_config(self.input_file)

        result = self.runner.invoke(app, ["generate", "--config", str(self.config_file)])

        self.assertEqual(result.exit_code, 0, result.output)
        generator.return_value.generate.assert_called_once_with(
            self.input_file, Path("configured-output")
        )

    @patch("jelly_mould.cli.MouldGenerator")
    def test_default_config_is_loaded_without_arguments(self, generator):
        with self.runner.isolated_filesystem():
            Path("config.toml").write_text(
                f'[paths]\ninput_file = "{self.input_file}"\n'
            )
            result = self.runner.invoke(app, ["generate"])

        self.assertEqual(result.exit_code, 0, result.output)
        generator.return_value.generate.assert_called_once_with(
            self.input_file, Path("output")
        )

    @patch("jelly_mould.cli.MouldGenerator")
    def test_command_line_paths_override_config(self, generator):
        self.write_config(self.root / "missing.stl")
        output = self.root / "override-output"

        result = self.runner.invoke(
            app, ["generate", str(self.input_file), "--config", str(self.config_file),
                  "--output", str(output)]
        )

        self.assertEqual(result.exit_code, 0, result.output)
        generator.return_value.generate.assert_called_once_with(self.input_file, output)

    @patch("jelly_mould.cli.MouldGenerator")
    def test_invalid_or_missing_configured_input_is_reported(self, generator):
        for configured in ("", str(self.root / "missing.stl"), str(self.root)):
            with self.subTest(configured=configured):
                self.write_config(configured)
                result = self.runner.invoke(
                    app, ["generate", "--config", str(self.config_file)]
                )
                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn("INPUT_FILE", result.output)
        generator.assert_not_called()


if __name__ == "__main__":
    unittest.main()
