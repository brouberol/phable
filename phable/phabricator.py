from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from typing import Any, Literal, Optional, TypeVar

import requests

from .cache import cached
from .task import TaskStatus

T = TypeVar("T")


class Task(int):
    @classmethod
    def from_str(cls, value: str) -> int:
        return int(value.lstrip("T"))

    @classmethod
    def from_int(cls, value: int) -> str:
        return f"T{value}"


class PhabricatorClient:
    """Phabricator API HTTP client.

    See https://phabricator.wikimedia.org/conduit for the API capability and details.

    """

    def __init__(self, base_url, token):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.session = requests.Session()
        self.timeout = 5
        self.base_headers = {
            "User-Agent": f"Phable/{version('phable_cli')} (https://pypi.org/project/phable-cli)",
            "Content-Type": "application/x-www-form-urlencoded",
        }

    def _first(self, result_set: list[T]) -> T | None:
        if result_set:
            return result_set[0]
        return None

    def _make_request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Helper method to make API requests"""
        headers = headers or {}
        headers |= self.base_headers
        params = params or {}
        data = {}
        data["api.token"] = self.token
        data["output"] = "json"
        data |= params

        try:
            response = self.session.post(
                f"{self.base_url}/api/{path}",
                headers=headers,
                data=data,
                timeout=self.timeout,
            )

            response.raise_for_status()
            resp_json = response.json()
            if resp_json["error_code"]:
                raise Exception(f"API request failed: {resp_json}")
            return response.json()
        except requests.RequestException as e:
            raise Exception(f"API request failed: {str(e)}")

    def _search_all(
        self, path: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Return the results of all pages of a search API method.

        The *.search methods return one page of results and a cursor. Send
        the "after" value of the cursor in the next request to get the next
        page. Stop when the "after" value is empty.
        """
        page_params = dict(params or {})
        search_results = []
        while True:
            page = self._make_request(path, params=page_params)["result"]
            search_results += page["data"]
            if not (after := page["cursor"]["after"]):
                return search_results
            page_params["after"] = after

    def create_or_edit_task(
        self, params: dict[str, Any], task_id: Optional[int] = None
    ) -> dict[str, Any]:
        """Create or edit (if a task_id is provided) a Maniphest task."""
        raw_params = {}
        for i, (key, value) in enumerate(params.items()):
            raw_params[f"transactions[{i}][type]"] = key
            if isinstance(value, list):
                for j, subvalue in enumerate(value):
                    raw_params[f"transactions[{i}][value][{j}]"] = subvalue
            else:
                raw_params[f"transactions[{i}][value]"] = value
        if task_id:
            raw_params["objectIdentifier"] = str(task_id)
        return self._make_request("maniphest.edit", params=raw_params)

    def show_task(self, task_id: int) -> dict[str, Any]:
        """Show a Maniphest task"""
        return self._make_request(
            "maniphest.search",
            params={
                "constraints[ids][0]": task_id,
                "attachments[subscribers]": "true",
                "attachments[projects]": "true",
                "attachments[columns]": "true",
            },
        )["result"]["data"][0]

    def enrich_task(
        self,
        task: dict[str, Any],
        with_author_owner: bool = False,
        with_tags: bool = False,
        with_subtasks: bool = False,
        with_parent: bool = False,
        with_comments: bool = False,
    ) -> dict[str, Any]:
        """Load additional data about a task.

        The given task is enriched AND returned.

        Some of the additional info that is loaded:
        * projects
        * subtasks
        * parent tasks
        """
        task["url"] = f"{self.base_url}/{Task.from_int(task['id'])}"

        if with_author_owner:
            self.enrich_task_with_author_owner(task)
        if with_tags:
            self.enrich_task_with_tags(task)
        if with_subtasks:
            self.enrich_task_with_subtasks(task)
        if with_parent:
            self.enrich_task_with_parent(task)
        if with_comments:
            self.enrich_task_with_comments(task)
        return task

    def enrich_task_with_author_owner(self, task: dict[str, Any]) -> None:
        task["author"] = self.show_user(phid=task["fields"]["authorPHID"])
        owner_username = "Unassigned"
        if owner_id := task["fields"]["ownerPHID"]:
            if owner := self.show_user(phid=owner_id):
                owner_username = owner["fields"]["username"]
        task["owner"] = owner_username

    def enrich_task_with_tags(self, task: dict[str, Any]) -> None:
        if project_ids := task["attachments"]["projects"]["projectPHIDs"]:
            tags = [
                (
                    f"{project['fields']['parent']['name']} - {project['fields']['name']}"
                    if project["fields"]["parent"]
                    else project["fields"]["name"]
                )
                for project in self.show_projects(phids=project_ids)
            ]
        else:
            tags = []
        task["tags"] = tags

    def enrich_task_with_subtasks(self, task: dict[str, Any]) -> None:
        subtasks = self.find_subtasks(parent_id=task["id"])
        if not subtasks:
            subtasks = []
        for subtask in subtasks:
            owner_username = ""
            if subtask_owner_id := subtask["fields"]["ownerPHID"]:
                if owner := self.show_user(subtask_owner_id):
                    owner_username = owner["fields"]["username"]
            subtask["owner"] = owner_username
        task["subtasks"] = subtasks

    def enrich_task_with_parent(self, task: dict[str, Any]) -> None:
        parent = self.find_parent_task(subtask_id=task["id"])
        task["parent"] = parent

    def enrich_task_with_comments(self, task: dict[str, Any]) -> None:
        transactions = self.find_task_transactions(task_id=task["id"])
        task["comments"] = []
        for transaction in transactions:
            for comment_data in transaction.get("comments", []):
                if comment_data.get("removed") or not comment_data.get(
                    "content", {}
                ).get("raw"):
                    continue
                comment = {
                    "author": None,
                    "comment": comment_data["content"]["raw"],
                    "modified": datetime.fromtimestamp(
                        comment_data["dateModified"], UTC
                    ),
                }
                if author := self.show_user(phid=comment_data["authorPHID"]):
                    comment["author"] = author["fields"]["username"]
                task["comments"].append(comment)

    def find_task_transactions(self, task_id: int) -> list[dict[str, Any]]:
        return self._search_all(
            "transaction.search",
            params={"objectIdentifier": Task.from_int(task_id)},
        )

    def find_tasks(
        self,
        column_phids: Optional[list[str]] = None,
        owner_phid: Optional[str] = None,
        backup_owner_phid: Optional[str] = None,
        project_phid: Optional[str] = None,
        status: Optional[list[str]] = None,
        updated_since: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        params = {
            "attachments[subscribers]": "true",
            "attachments[projects]": "true",
            "attachments[columns]": "true",
        }
        column_phids = column_phids or []
        for i, column_phid in enumerate(column_phids):
            params[f"constraints[columnPHIDs][{i}]"] = column_phid
        for i, status_name in enumerate(status or []):
            params[f"constraints[statuses][{i}]"] = status_name
        if owner_phid:
            params["constraints[assigned][0]"] = owner_phid
        elif backup_owner_phid:
            params["constraints[custom.train.backup][0]"] = backup_owner_phid
        if project_phid:
            # The projects constraint also matches the tasks in subprojects
            # and milestones. Exclude each descendant project with not().
            params["constraints[projects][0]"] = project_phid
            for i, descendant_phid in enumerate(
                self.find_descendant_project_phids(project_phid), start=1
            ):
                params[f"constraints[projects][{i}]"] = f"not({descendant_phid})"
        if updated_since:
            params["constraints[modifiedStart]"] = str(updated_since)
        return self._search_all("maniphest.search", params=params)

    def find_descendant_project_phids(self, project_phid: str) -> list[str]:
        """Return the PHIDs of all subprojects and milestones of the given project"""
        descendant_projects = self._search_all(
            "project.search", params={"constraints[ancestors][0]": project_phid}
        )
        return [project["phid"] for project in descendant_projects]

    def find_subtasks(self, parent_id: int) -> list[dict[str, Any]]:
        """Return details of all Maniphest subtasks of the provided task id"""
        return self._search_all(
            "maniphest.search", params={"constraints[parentIDs][0]": parent_id}
        )

    @cached
    def find_parent_task(self, subtask_id: int) -> Optional[dict[str, Any]]:
        """Return details of the parent Maniphest task for the provided task id"""
        return self._first(
            self._make_request(
                "maniphest.search", params={"constraints[subtaskIDs][0]": subtask_id}
            )["result"]["data"]
        )

    def move_task_to_column(self, task_id: int, column_phid: str) -> dict[str, Any]:
        """Move the argument task to column of associated column id"""
        return self.create_or_edit_task(task_id=task_id, params={"column": column_phid})

    def set_task_status(self, task_id: int, status: TaskStatus) -> dict[str, Any]:
        return self.create_or_edit_task(task_id=task_id, params={"status": status})

    def mark_task_as_resolved(self, task_id: int) -> dict[str, Any]:
        """Set the status of the argument task to Resolved"""
        return self.set_task_status(task_id=task_id, status=TaskStatus.resolved)

    def mark_task_as_in_progress(self, task_id: int) -> dict[str, Any]:
        """Set the status of the argument task to in progress"""
        return self.set_task_status(task_id=task_id, status=TaskStatus.progress)

    def add_user_to_task_subscribers(
        self, task_id: int, user_phid: str
    ) -> dict[str, Any]:
        """Add the user to the list of the task subscribers"""
        return self.create_or_edit_task(
            task_id=task_id, params={"subscribers.add": [user_phid]}
        )

    @cached
    def show_user(self, phid: str) -> Optional[dict[str, Any]]:
        """Show details of a Maniphest user"""
        user = self._make_request(
            "user.search", params={"constraints[phids][0]": phid}
        )["result"]["data"]
        return self._first(user)

    @cached
    def show_projects(self, phids: list[str]) -> list[dict[str, Any]]:
        """Show details of the provided Maniphest projects"""
        params = {}
        for i, phid in enumerate(phids):
            params[f"constraints[phids][{i}]"] = phid
        return self._search_all("project.search", params=params)

    @cached
    def current_user(self) -> dict[str, Any]:
        """Return details of the user associated with the phabricator API token"""
        return self._make_request("user.whoami")["result"]

    @cached
    def find_user_by_username(self, username: str) -> Optional[dict[str, Any]]:
        """Return user details of the user with the provided username"""
        user = self._make_request(
            "user.search", params={"constraints[usernames][0]": username}
        )["result"]["data"]
        return self._first(user)

    def assign_task_to_user(
        self, task_id: int, user_phid: str, secondary: bool = False
    ) -> dict[str, Any]:
        """Set the owner of the argument task to the argument user id"""
        field = "custom.train.backup" if secondary else "owner"
        value = [user_phid] if secondary else user_phid
        return self.create_or_edit_task(task_id=task_id, params={field: value})

    def assign_tag_to_task(self, task_id: int, tag_phid: str) -> dict[str, Any]:
        """Set the owner of the argument task to the argument user id"""
        return self.create_or_edit_task(
            task_id=task_id, params={"projects.add": [tag_phid]}
        )

    def edit_parent_tasks(
        self,
        task_id: int,
        parent_task_phids: list[str],
        action: Literal["add", "remove", "set"],
    ) -> dict[str, Any]:
        """Edit the parent_id of the argument task"""
        return self.create_or_edit_task(
            task_id=task_id, params={f"parents.{action}": parent_task_phids}
        )

    def edit_description(self, task_id: int, description: str) -> dict[str, Any]:
        """Edit the desctiption of the argument task"""
        return self.create_or_edit_task(
            task_id=task_id, params={"description": description}
        )

    @cached(ttl=timedelta(days=1))
    def list_project_columns(
        self,
        project_phid: str,
    ) -> list[dict[str, Any]]:
        """Return the details of each column in a given project"""
        return self._search_all(
            "project.column.search", params={"constraints[projects][0]": project_phid}
        )

    @cached(ttl=timedelta(days=1))
    def get_project_current_milestone_phid(self, project_phid: str) -> Optional[str]:
        """Return the PHID of the current milestone associated with the given project.

        We assume that the current milestone is displayed on the project's
        board as the first non-hidden column.
        """
        columns = self.list_project_columns(project_phid)
        for column in columns:
            if column["fields"]["proxyPHID"] and not column["fields"]["isHidden"]:
                return column["fields"]["proxyPHID"]
        return None

    def get_main_project_or_milestone(self, milestone: bool, project_phid: str) -> str:
        """Returns either the given project, or the current milestone of the given project."""
        if not milestone:
            return project_phid

        target_project_phid = self.get_project_current_milestone_phid(
            project_phid=(project_phid)
        )

        if not target_project_phid:
            project = self.format_project_name(project_phid=project_phid)
            raise ValueError(f"Could not find a milestone in {project}")

        return target_project_phid

    def format_project_name(self, project_phid: str) -> str:
        if projects := self.show_projects(phids=[project_phid]):
            project = projects[0]
        else:
            raise ValueError(f"Project {project_phid} not found")
        if project["fields"].get("parent"):
            parent_project_name = project["fields"]["parent"]["name"]
            return f"{parent_project_name} ({project['fields']['name']})"
        else:
            return project["fields"]["name"]

    @cached
    def find_column_in_project(self, project_phid: str, column_name: str) -> str:
        """Finds a column in a project.

        :raises ValueError if the column isn't found"""
        potential_target_columns = self.list_project_columns(project_phid=project_phid)

        for col in potential_target_columns:
            if col["fields"]["name"].lower() == column_name.lower():
                column_phid = col["phid"]
                break
        else:
            project_name = self.format_project_name(project_phid=project_phid)
            raise ValueError(
                f"Column {column_name} not found in milestone {project_name}"
            )
        return column_phid

    def validate_and_build_column_map(
        self,
        source_phid: str,
        target_phid: str,
        ignored_columns: tuple[str, ...] = (),
    ) -> dict[str, str]:
        """Build a mapping of source column PHIDs to target column PHIDs, matched by name.

        Columns whose names match an entry in ignored_columns (case-insensitive) are excluded
        from the mapping.

        :raises ValueError listing all source columns missing from the target, so the caller
                can fail before touching any task.
        """
        ignored_lower = {c.lower() for c in ignored_columns}

        source_columns = [
            col
            for col in self.list_project_columns(source_phid)
            if col["fields"]["name"].lower() not in ignored_lower
        ]
        target_by_name = {
            col["fields"]["name"].lower(): col["phid"]
            for col in self.list_project_columns(target_phid)
        }

        missing = [
            col["fields"]["name"]
            for col in source_columns
            if col["fields"]["name"].lower() not in target_by_name
        ]
        if missing:
            raise ValueError(
                f"The following columns are present in the source but missing from the target: "
                f"{', '.join(missing)}"
            )

        return {
            col["phid"]: target_by_name[col["fields"]["name"].lower()]
            for col in source_columns
        }

    def move_tasks_to_milestone(
        self,
        source_phid: str,
        target_phid: str,
        ignored_columns: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        """Move all tasks from source project columns to the matching target project columns.

        Validates that all column names match before moving any task.
        Returns the list of moved tasks.
        Note that Phorge already enforces that a task can only be in a single milestone for a
        given project, so no need to remove the current milestone.
        """
        column_map = self.validate_and_build_column_map(
            source_phid, target_phid, ignored_columns
        )
        tasks_with_columns = self.find_tasks_in_project_columns(
            source_phid, ignored_columns
        )

        moved = []
        for task, source_column_phid in tasks_with_columns:
            target_column_phid = column_map[source_column_phid]
            self.assign_tag_to_task(task_id=task["id"], tag_phid=target_phid)
            self.move_task_to_column(task_id=task["id"], column_phid=target_column_phid)
            moved.append(task)
        return moved

    def find_tasks_in_project_columns(
        self,
        project_phid: str,
        ignored_columns: tuple[str, ...] = (),
    ) -> list[tuple[dict[str, Any], str]]:
        """Return (task, column_phid) pairs for all tasks in the project's non-ignored columns.

        Columns whose names match an entry in ignored_columns (case-insensitive) are skipped.
        """
        ignored_lower = {c.lower() for c in ignored_columns}

        columns = self.list_project_columns(project_phid)
        active_columns = [
            col for col in columns if col["fields"]["name"].lower() not in ignored_lower
        ]

        result = []
        for column in active_columns:
            column_phid = column["phid"]
            tasks = self.find_tasks(column_phids=[column_phid])
            for task in tasks:
                result.append((task, column_phid))
        return result

    def find_milestones_for_project(
        self, parent_phid: str, status: str = "all"
    ) -> list[dict[str, Any]]:
        """Return all milestones for the given parent project, ordered by milestone sequence number."""
        milestones = self._search_all(
            "project.search",
            params={
                "constraints[isMilestone]": "true",
                "constraints[parents][0]": parent_phid,
                "constraints[status]": status,
            },
        )
        return sorted(milestones, key=lambda m: m["fields"]["milestone"])

    @cached
    def find_project_by_title(
        self, title: str, parent_phid: Optional[str] = None
    ) -> Optional[dict[str, Any]]:
        params = {"constraints[query]": f'title:"{title}"'}
        if parent_phid:
            params["constraints[parents][0]"] = parent_phid
        else:
            params["constraints[maxDepth]"] = "0"  # search for top-level project
        return self._first(
            self._make_request("project.search", params=params)["result"]["data"]
        )
