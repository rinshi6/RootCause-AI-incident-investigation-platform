from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, StringConstraints

from rootcause.api.deps import Admin, AppSettings, Database, Viewer
from rootcause.identity.service import record_audit
from rootcause.incidents import service
from rootcause.incidents.service import DatasetInfo, ImportResult

router = APIRouter(prefix="/datasets", tags=["datasets"])


class ImportRequest(BaseModel):
    # The pattern has no dots or slashes, so the name cannot leave the data folder.
    dataset: Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,40}$")]


@router.get("")
async def list_datasets(_: Viewer, settings: AppSettings, database: Database) -> list[DatasetInfo]:
    async with database() as session:
        return await service.list_datasets(session, settings.processed_dir)


@router.post("/import")
async def import_dataset(
    body: ImportRequest, user: Admin, settings: AppSettings, database: Database
) -> ImportResult:
    """Create one incident per case. Safe to repeat."""
    async with database.begin() as session:
        result = await service.import_dataset(session, settings.processed_dir, body.dataset)
        record_audit(session, user, "dataset.import", "dataset", body.dataset)
    return result
