import logging

import click
import pytest
from click.testing import CliRunner

from phable.logging import ClickEchoHandler, init_logging


def test_info_message_is_sent_to_stderr_without_formatting(capsys):
    init_logging()
    logging.getLogger("phable.test").info("some message")

    captured = capsys.readouterr()
    assert captured.err == "some message\n"
    assert captured.out == ""


def test_debug_message_is_hidden_at_default_level(capsys):
    init_logging()
    logging.getLogger("phable.test").debug("debug message")

    assert capsys.readouterr().err == ""


def test_debug_message_is_shown_at_debug_level(capsys):
    init_logging(logging.DEBUG)
    logging.getLogger("phable.test").debug("debug message")

    assert capsys.readouterr().err == "debug message\n"


def test_non_phable_warning_is_hidden(capsys):
    init_logging()
    logging.getLogger("urllib3").warning("library warning")

    assert capsys.readouterr().err == ""


def test_non_phable_error_is_shown(capsys):
    init_logging()
    logging.getLogger("urllib3").error("library error")

    assert capsys.readouterr().err == "library error\n"


def test_non_phable_level_does_not_change_at_debug_level(capsys):
    init_logging(logging.DEBUG)
    logging.getLogger("urllib3").warning("library warning")

    assert capsys.readouterr().err == ""


def test_init_logging_twice_adds_one_handler(capsys):
    init_logging()
    init_logging()

    echo_handlers = [
        handler
        for handler in logging.getLogger().handlers
        if isinstance(handler, ClickEchoHandler)
    ]
    assert len(echo_handlers) == 1

    logging.getLogger("phable.test").info("some message")
    assert capsys.readouterr().err == "some message\n"


def test_init_logging_twice_updates_level(capsys):
    init_logging()
    init_logging(logging.WARNING)

    logging.getLogger("phable.test").info("info message")

    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "log_level, expected_output",
    [
        (logging.DEBUG, "\x1b[2msome message\x1b[0m\n"),
        (logging.INFO, "some message\n"),
        (logging.WARNING, "\x1b[33msome message\x1b[0m\n"),
        (logging.ERROR, "\x1b[31msome message\x1b[0m\n"),
        (logging.CRITICAL, "\x1b[31m\x1b[1msome message\x1b[0m\n"),
    ],
)
def test_message_has_colour_of_its_level(log_level, expected_output):
    def log_message():
        init_logging(logging.DEBUG)
        logging.getLogger("phable.test").log(log_level, "some message")

    # Use a click command, because click.echo() keeps the colours only when
    # the CliRunner enables them.
    result = CliRunner().invoke(click.command()(log_message), color=True)

    assert result.stderr == expected_output


def test_colours_are_removed_without_terminal(capsys):
    init_logging()
    logging.getLogger("phable.test").error("some message")

    assert capsys.readouterr().err == "some message\n"
