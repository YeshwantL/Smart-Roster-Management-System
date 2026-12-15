from pydantic import BaseModel


class PodResponse(BaseModel):
    id: str
    code: str
    name: str
    lead_employee_id: str
    member_count: int
