"""Backend for a battery-powered e-ink photo frame.

The package is installed as part of a Debian package and is never published to
PyPI. Hardware and system access sits behind the interfaces in
``clei_frame.hw`` and ``clei_frame.net`` so that everything above them runs
without a Raspberry Pi.
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
