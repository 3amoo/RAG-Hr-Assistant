# ======================================================
# Import Libs
# ======================================================

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.future import select

from .BaseDataModel import BaseDataModel
from .db_schemes import Asset

# ======================================================
# Func.
# ======================================================
# - AssetModel — data access for uploaded assets
#   - __init__ — initialize instance state and dependencies
#   - create_instance — build a DAO bound to the current DB session
#   - create_asset — persist a new asset record
#   - get_all_project_assets — list assets belonging to a project
#   - get_asset_record — fetch one asset by id and project
# ======================================================

class AssetModel(BaseDataModel):

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)

    @classmethod
    async def create_instance(cls, db_client: object):
        return cls(db_client)

    async def create_asset(self, asset: Asset):
        async with self.db_client() as session:
            session.add(asset)
            await session.commit()
            await session.refresh(asset)

        return asset

    async def get_all_project_assets(self, asset_project_id: int, asset_type: str):
        async with self.db_client() as session:
            stmt = select(Asset).where(
                Asset.asset_project_id == asset_project_id,
                Asset.asset_type == asset_type,
            )
            result = await session.execute(stmt)
            records = result.scalars().all()

        return records

    async def get_asset_record(self, asset_project_id: int, asset_name: str):
        async with self.db_client() as session:
            stmt = select(Asset).where(
                Asset.asset_project_id == asset_project_id,
                Asset.asset_name == asset_name,
            )
            result = await session.execute(stmt)
            record = result.scalar_one_or_none()

        return record

    async def get_asset_by_name_key(
        self,
        asset_project_id: int,
        asset_name_key: str,
    ):
        async with self.db_client() as session:
            stmt = select(Asset).where(
                Asset.asset_project_id == asset_project_id,
                Asset.asset_name_key == asset_name_key,
            )
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

    async def get_asset_by_content_sha256(
        self,
        asset_project_id: int,
        content_sha256: str,
    ):
        async with self.db_client() as session:
            stmt = select(Asset).where(
                Asset.asset_project_id == asset_project_id,
                Asset.asset_content_sha256 == content_sha256,
            )
            result = await session.execute(stmt)
            return result.scalar_one_or_none()

    async def set_asset_content_sha256(
        self,
        asset_id: int,
        content_sha256: str,
    ) -> bool:
        try:
            async with self.db_client() as session:
                async with session.begin():
                    await session.execute(
                        update(Asset)
                        .where(
                            Asset.asset_id == asset_id,
                            Asset.asset_content_sha256.is_(None),
                        )
                        .values(asset_content_sha256=content_sha256)
                    )
        except IntegrityError as exc:
            constraint_name = (
                getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
                or getattr(exc.orig, "constraint_name", None)
            )
            if constraint_name == "uq_assets_project_content_sha256":
                # Another existing asset already has this content.
                return False
            raise

        return True