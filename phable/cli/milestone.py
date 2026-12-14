import json

import click

from phable.config import config
from phable.phabricator import PhabricatorClient


@click.group()
def milestone():
    """Manage task parents"""


@milestone.command()
@click.option(
    "--project", help="The PHID of the project. Defaults to the one defined in config"
)
@click.pass_obj
def current(client: PhabricatorClient, project: str | None):
    """Display details of the current project milestone"""
    milestone = client.find_milestones_for_project(
        parent_phid=project or config.phabricator_default_project_phid
    )[0]
    print(json.dumps(milestone))
