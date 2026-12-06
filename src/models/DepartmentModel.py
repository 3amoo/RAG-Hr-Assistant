# ======================================================
# Import Libs
# ======================================================

from sqlalchemy import select, text

from .BaseDataModel import BaseDataModel
from .db_schemes import Department
# ======================================================
# Func.
# ======================================================
# - DepartmentModel — data access for departments
#   - __init__ — initialize instance state and dependencies
#   - create_instance — build a DAO bound to the current DB session
#   - is_department_assignable — check whether a department exists and is active
#   - soft_delete_department — mark a department as deleted without touching assets
# ======================================================

class DepartmentModel(BaseDataModel):

    def __init__(self, db_client: object):
        super().__init__(db_client=db_client)

    @classmethod
    async def create_instance(cls, db_client: object):
        return cls(db_client)

    async def is_department_assignable(self, department_id: int) -> bool:
        """Return True when the department exists and is not soft-deleted.

        This guard is intentionally not wired into asset/project assignment paths yet.
        Callers must invoke it before assigning a department to new records once those
        assignment paths are implemented.
        """
        async with self.db_client() as session:
            result = await session.execute(
                text(
                    """
                    SELECT 1
                    FROM departments
                    WHERE department_id = :department_id
                      AND deleted_at IS NULL
                    """
                ),
                {"department_id": department_id},
            )
            return result.scalar_one_or_none() is not None

    async def soft_delete_department(self, department_id: int) -> bool:
        """Soft-delete a department by setting only deleted_at.

        This uses raw SQL so ORM onupdate hooks (such as updated_at) do not run.
        It never deletes the department row and never modifies assets.
        """
        async with self.db_client() as session:
            async with session.begin():
                result = await session.execute(
                    text(
                        """
                        UPDATE departments
                        SET deleted_at = now()
                        WHERE department_id = :department_id
                          AND deleted_at IS NULL
                        """
                    ),
                    {"department_id": department_id},
                )

        return (result.rowcount or 0) > 0


    async def get_active_departments(self):
        async with self.db_client() as session:
            result = await session.execute(
                select(Department)
                .where(Department.deleted_at.is_(None))
                .order_by(Department.name)
            )
            return result.scalars().all()