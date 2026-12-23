from importlib.metadata import version

import prakta_sdk


def test_exposes_version_and_api() -> None:
    assert prakta_sdk.__version__ == version("prakta-sdk")
    assert prakta_sdk.API == 2
