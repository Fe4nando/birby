#!/bin/bash
# Builds Birby.app (macOS). In Terminal:  cd <this folder>  then  bash build_mac.sh
# Needs Python 3.10+ (python.org installer or Homebrew).
set -e
cd "$(dirname "$0")"
echo "Installing build tools..."
python3 -m pip install --upgrade pyinstaller pyside6
echo "Building Birby.app ..."
python3 -m PyInstaller --noconfirm --clean --windowed --name Birby --icon birby.icns \
  --osx-bundle-identifier com.maryam.birby \
  --add-data "birby_texture:birby_texture" birby_pet.py
cd dist && ditto -c -k --keepParent Birby.app Birby-mac.zip && cd ..
echo
echo "Done! App: $(pwd)/dist/Birby.app   (zipped copy: dist/Birby-mac.zip)"
open dist
