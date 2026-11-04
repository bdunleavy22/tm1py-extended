from collections.abc import MutableMapping
from configparser import ConfigParser
from pathlib import Path


def read_config_file_section(config_file: Path | str = 'config.ini', section: str | None = None) -> MutableMapping:
    """ Reads a config file, creates a ConfigParser object

    :param config_file: string or Path. file name to read.
    If no file name is specified, default value is 'config'
    If no file extension is included, default value is '.ini'
    If no path is included, absolute path will be inferred

    :return: configparser.ConfigParser
    """
    # Convert string config_file argument to Path
    if isinstance(config_file, str):
        config_file = Path(config_file)
        if not config_file.suffix:
            config_file = config_file.with_suffix('.ini')

    # Convert Path to full path
    config_file = config_file.resolve()

    # Read and return config file
    new_config = ConfigParser()
    new_config.read(config_file)

    section = section or new_config.default_section
    return new_config[section]
