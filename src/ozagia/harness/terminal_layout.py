"""Size-only layout policy for the coordinator workspace."""
from dataclasses import dataclass

MIN_ROWS = 13
MIN_COLUMNS = 34


@dataclass(frozen=True)
class WorkspaceLayout:
    status: int
    worklog: int
    worklog_bottom: int
    composer: int

    @classmethod
    def fit(cls, height: int, editor_rows: int, *, status_rows: int):
        # The header takes two rows. Always keep three Worklog content rows;
        # extra Status space must come back when the plan is folded.
        composer = height - editor_rows - 2
        bottom = composer - 1
        worklog = min(3 + status_rows, bottom - 4)
        return cls(2, worklog, bottom, composer)
