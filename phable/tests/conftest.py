import json
import logging
from pathlib import Path

import pytest

from phable.logging import ClickEchoHandler


@pytest.fixture
def simple_task_response():
    return json.load(open(Path(__file__).parent / Path("fixtures/simple_task.json")))


@pytest.fixture
def milestones_response():
    return json.load(open(Path(__file__).parent / Path("fixtures/milestones.json")))


@pytest.fixture
def project_columns_response():
    return json.load(
        open(Path(__file__).parent / Path("fixtures/project_columns.json"))
    )


@pytest.fixture
def tasks_in_column_response():
    return json.load(
        open(Path(__file__).parent / Path("fixtures/tasks_in_column.json"))
    )


@pytest.fixture
def target_project_columns_response():
    return json.load(
        open(Path(__file__).parent / Path("fixtures/target_project_columns.json"))
    )


@pytest.fixture
def edit_task_response():
    return json.load(
        open(Path(__file__).parent / Path("fixtures/edit_task_response.json"))
    )


@pytest.fixture(autouse=True)
def reset_loggers():
    # Restore the root and phable loggers after each test, because the loggers are global.
    root_logger = logging.getLogger()
    phable_logger = logging.getLogger("phable")
    saved_root_handlers = root_logger.handlers[:]
    saved_root_level = root_logger.level
    saved_phable_level = phable_logger.level
    saved_phable_propagate = phable_logger.propagate
    # Remove only the console handlers. Keep the pytest capture handlers.
    root_logger.handlers[:] = [
        handler
        for handler in saved_root_handlers
        if not isinstance(handler, ClickEchoHandler)
    ]
    yield
    root_logger.handlers[:] = saved_root_handlers
    root_logger.setLevel(saved_root_level)
    phable_logger.setLevel(saved_phable_level)
    phable_logger.propagate = saved_phable_propagate
