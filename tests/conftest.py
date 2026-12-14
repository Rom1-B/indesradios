"""Enable the custom integration in the pytest-homeassistant-custom-component harness."""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
