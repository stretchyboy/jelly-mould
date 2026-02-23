#!/bin/bash
# Setup script for jelly-mould

set -e

echo "🎨 Jelly Mould Generator - Setup Script"
echo "========================================"
echo

# Check Python version
PYTHON_VERSION=$(python3 --version 2>&1 | awk '{print $2}')
echo "✓ Found Python $PYTHON_VERSION"

# Create virtual environment if it doesn't exist
if [ ! -d ".venv" ]; then
    echo "📦 Creating virtual environment..."
    python3 -m venv .venv
    echo "✓ Virtual environment created"
else
    echo "✓ Virtual environment already exists"
fi

# Activate virtual environment
echo "🔌 Activating virtual environment..."
source .venv/bin/activate

# Upgrade pip
echo "⬆️  Upgrading pip..."
pip install --upgrade pip --quiet

# Install package
echo "📥 Installing jelly-mould package..."
pip install -e .

echo
echo "✨ Setup complete!"
echo
echo "Next steps:"
echo "  1. Activate the virtual environment:"
echo "     source .venv/bin/activate"
echo
echo "  2. Create a config file:"
echo "     jelly-mould init-config"
echo
echo "  3. Generate a mould:"
echo "     jelly-mould generate input/your-model.stl"
echo
echo "For help:"
echo "  jelly-mould --help"
echo
