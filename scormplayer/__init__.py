"""A SCORM 1.2 player: parse a package, serve it, and track the run-time data."""
__version__ = "1.0.0"

from .package import load, Store, Package, PackageError   # noqa: F401
from .manifest import parse as parse_manifest, ManifestError  # noqa: F401
from .cmi import CMIModel, CMIError  # noqa: F401
from .server import Session, serve  # noqa: F401
