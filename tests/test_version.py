import importlib.metadata

import use_logger


def test_version_matches_installed_metadata():
    assert use_logger.__version__ == importlib.metadata.version("use-logger")
