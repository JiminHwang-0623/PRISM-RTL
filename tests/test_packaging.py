from __future__ import annotations

import tomllib
from importlib import resources
from pathlib import Path

from prism_rtl import __version__


def test_package_metadata_exposes_prism_console_script() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))

    assert pyproject["project"]["name"] == "prism-rtl"
    assert pyproject["project"]["version"] == __version__
    assert pyproject["project"]["requires-python"] == ">=3.11"
    assert pyproject["project"]["scripts"]["prism"] == "prism_rtl.cli:main"


def test_package_metadata_exposes_public_links_and_classifiers() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))

    project = pyproject["project"]
    assert project["license"] == {"text": "MIT"}
    assert project["urls"] == {
        "Homepage": "https://github.com/JiminHwang-0623/PRISM-RTL",
        "Repository": "https://github.com/JiminHwang-0623/PRISM-RTL",
        "Issues": "https://github.com/JiminHwang-0623/PRISM-RTL/issues",
    }

    classifiers = set(project["classifiers"])
    expected_classifiers = {
        "Intended Audience :: Developers",
        "Intended Audience :: Science/Research",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3 :: Only",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Scientific/Engineering :: Artificial Intelligence",
        "Topic :: Scientific/Engineering :: Electronic Design Automation (EDA)",
        "Typing :: Typed",
    }
    assert expected_classifiers.issubset(classifiers)


def test_installed_package_declares_inline_types_for_type_checkers() -> None:
    marker = resources.files("prism_rtl").joinpath("py.typed")

    assert marker.is_file()


def test_wheel_build_includes_prism_package() -> None:
    pyproject = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))

    assert pyproject["build-system"]["build-backend"] == "hatchling.build"
    assert pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["src/prism_rtl"]
