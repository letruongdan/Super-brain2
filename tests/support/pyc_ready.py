"""Import for its effect: precompile tracked sources, so a test module importing the probe needs no conftest."""

from tests.support.pyc_precompile import precompile_tracked_sources

precompile_tracked_sources()
