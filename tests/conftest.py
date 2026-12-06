import warnings

import pytest

import toolglot


@pytest.fixture(autouse=True)
def _reset_rules():
    toolglot.rules.reset()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", toolglot.ToolglotWarning)
        yield
    toolglot.rules.reset()
