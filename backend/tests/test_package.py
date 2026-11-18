"""Smoke tests for the package itself."""

import re

import clei_frame


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", clei_frame.__version__)


def test_version_is_not_the_placeholder() -> None:
    assert clei_frame.__version__ != "0.0.0"
