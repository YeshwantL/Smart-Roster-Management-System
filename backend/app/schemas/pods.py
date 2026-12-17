from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class PodCreateInput(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=120)
    lead_employee_id: UUID

    @model_validator(mode="after")
    def normalize_fields(self) -> "PodCreateInput":
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        if not self.code or not self.name:
            raise ValueError("Pod code and name are required")
        return self


class PodResponse(BaseModel):
    id: str
    code: str
    name: str
    lead_employee_id: str
    member_count: int
