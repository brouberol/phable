import logging

import click

# The click.style() arguments for each log level. INFO uses the default style.
LEVEL_STYLES = {
    logging.DEBUG: {"dim": True},
    logging.WARNING: {"fg": "yellow"},
    logging.ERROR: {"fg": "red"},
    logging.CRITICAL: {"fg": "red", "bold": True},
}


class LevelColourFormatter(logging.Formatter):
    """Show the log message in the colour of its level."""

    def format(self, record: logging.LogRecord) -> str:
        formatted_message = super().format(record)
        level_style = LEVEL_STYLES.get(record.levelno)
        if level_style is None:
            return formatted_message
        return click.style(formatted_message, **level_style)


class ClickEchoHandler(logging.Handler):
    """Send log records to the console with click.echo()."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            click.echo(self.format(record), err=True)
        except Exception:
            self.handleError(record)


def init_logging(level: int = logging.INFO) -> None:
    """Send log records to the console.

    The phable loggers show records of the given level and above. The other
    loggers show only records of level ERROR and above. The output contains
    only the log message, in the colour of its level.
    """
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.ERROR)

    # The phable records propagate to the root handler. The root level does not
    # apply to them, because Python checks only the level of the first logger.
    phable_logger = logging.getLogger("phable")
    phable_logger.setLevel(level)
    phable_logger.propagate = True

    # Add the console handler only one time, to prevent duplicate output.
    if any(isinstance(handler, ClickEchoHandler) for handler in root_logger.handlers):
        return

    console_handler = ClickEchoHandler()
    console_handler.setFormatter(LevelColourFormatter("%(message)s"))
    root_logger.addHandler(console_handler)
