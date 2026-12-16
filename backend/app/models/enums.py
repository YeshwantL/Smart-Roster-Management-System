from enum import Enum


class EmployeeRole(str, Enum):
    ADMIN = "ADMIN"
    OPERATIONS_MANAGER = "OPERATIONS_MANAGER"
    POD_LEAD = "POD_LEAD"
    EMPLOYEE = "EMPLOYEE"


class LeaveStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class LeaveType(str, Enum):
    PLANNED = "PLANNED"
    SICK = "SICK"
    COMP_OFF = "COMP_OFF"


class HolidayPolicy(str, Enum):
    OPERATE = "OPERATE"
    CLOSED = "CLOSED"


class CompOffStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    USED = "USED"
    EXPIRED = "EXPIRED"


class RosterSolverStatus(str, Enum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"
    MODEL_INVALID = "MODEL_INVALID"


class RosterEntryStatus(str, Enum):
    SCHEDULED = "SCHEDULED"
