"""Load labels from the build output into the `eval` schema."""

from pathlib import Path

import pandas as pd
from sqlalchemy import Connection
from sqlalchemy.dialects.postgresql import insert

from rootcause.evaluation.models import Label


def import_labels(connection: Connection, path: Path) -> int:
    """Insert or update every label and return how many there are."""
    table = pd.read_parquet(path).rename(columns={"case_id": "opaque_case_id"})
    columns = [column.name for column in Label.__table__.columns]
    statement = insert(Label).values(table[columns].to_dict("records"))
    changes = {name: statement.excluded[name] for name in columns if name != "opaque_case_id"}
    connection.execute(
        statement.on_conflict_do_update(index_elements=["opaque_case_id"], set_=changes)
    )
    return len(table)
