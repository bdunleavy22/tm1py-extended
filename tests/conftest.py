"""Runs live tests once per section in the project's config.ini."""

from configparser import ConfigParser
from pathlib import Path

import pytest

CONFIG_FILE = Path(__file__).resolve().parent.parent / "config.ini"


def config_sections():
    """Section names in config.ini, or none if the file is missing."""
    parser = ConfigParser()
    parser.read(CONFIG_FILE)
    return parser.sections()


def pytest_generate_tests(metafunc):
    if "config_section" in metafunc.fixturenames:
        sections = config_sections()
        metafunc.parametrize(
            "config_section",
            sections or [pytest.param(None, marks=pytest.mark.skip(reason=f"no sections in {CONFIG_FILE}"))],
            scope="session",
        )


@pytest.fixture(scope="session")
def tm1(config_section):
    """One signed-in ExtendedTM1Service per config.ini section, shared by all live tests."""
    from tm1py_extended import ExtendedTM1Service

    with ExtendedTM1Service(config_file=str(CONFIG_FILE), config_section=config_section) as service:
        yield service
