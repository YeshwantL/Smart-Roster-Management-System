from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_roles
from app.models import (
    Brand,
    Employee,
    EmployeeRole,
    Holiday,
    HolidayProcessOverride,
    OperatingCalendar,
    OperatingRule,
    Process,
)
from app.schemas.calendar import (
    BrandInput,
    BrandResponse,
    HolidayInput,
    HolidayProcessOverrideInput,
    HolidayProcessOverrideResponse,
    HolidayResponse,
    OperatingCalendarInput,
    OperatingCalendarResponse,
    OperatingDayResponse,
    OperatingRuleInput,
    OperatingRuleResponse,
    ProcessChoice,
    ProcessInput,
)
from app.services.scheduling import (
    ensure_operating_calendar_no_overlap,
    ensure_operating_rule_no_overlap,
    require_active_process,
    resolve_operating_day,
)
from app.services.roster_impacts import record_roster_change_impact

router = APIRouter(prefix="/api/scheduling", tags=["scheduling"])
MANAGER = require_roles(EmployeeRole.ADMIN, EmployeeRole.OPERATIONS_MANAGER)


@router.get("/brands", response_model=list[BrandResponse])
def list_brands(
    db: Session = Depends(get_db),
    _: Employee = Depends(get_current_user),
) -> list[Brand]:
    return list(
        db.scalars(
            select(Brand).where(Brand.is_active.is_(True)).order_by(Brand.code)
        ).all()
    )


@router.post("/brands", response_model=BrandResponse, status_code=status.HTTP_201_CREATED)
def create_brand(
    payload: BrandInput,
    db: Session = Depends(get_db),
    _: Employee = Depends(MANAGER),
) -> Brand:
    existing = db.scalar(
        select(Brand.id).where((Brand.code == payload.code) | (Brand.name == payload.name))
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A brand with this code or name already exists.",
        )
    brand = Brand(**payload.model_dump())
    db.add(brand)
    db.commit()
    db.refresh(brand)
    return brand


@router.get("/processes", response_model=list[ProcessChoice])
def list_processes(
    db: Session = Depends(get_db),
    _: Employee = Depends(get_current_user),
) -> list[ProcessChoice]:
    rows = db.execute(
        select(Process, Brand)
        .join(Brand, Brand.id == Process.brand_id)
        .where(Process.is_active.is_(True), Brand.is_active.is_(True))
        .order_by(Brand.code, Process.code)
    )
    return [
        ProcessChoice(
            id=process.id,
            brand_id=brand.id,
            brand_name=brand.name,
            brand_code=brand.code,
            process_name=process.name,
            process_code=process.code,
        )
        for process, brand in rows
    ]


@router.post(
    "/processes",
    response_model=ProcessChoice,
    status_code=status.HTTP_201_CREATED,
)
def create_process(
    payload: ProcessInput,
    db: Session = Depends(get_db),
    _: Employee = Depends(MANAGER),
) -> ProcessChoice:
    brand = db.get(Brand, payload.brand_id)
    if brand is None or not brand.is_active:
        raise HTTPException(status_code=404, detail="Active brand not found")
    existing = db.scalar(
        select(Process.id).where(
            Process.brand_id == brand.id,
            (Process.code == payload.code) | (Process.name == payload.name),
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This brand already has a process with that code or name.",
        )
    process = Process(**payload.model_dump())
    db.add(process)
    db.commit()
    db.refresh(process)
    return ProcessChoice(
        id=process.id,
        brand_id=brand.id,
        brand_name=brand.name,
        brand_code=brand.code,
        process_name=process.name,
        process_code=process.code,
    )


@router.get("/operating-day", response_model=OperatingDayResponse)
def get_operating_day(
    process_id: UUID,
    operating_date: date = Query(alias="date"),
    db: Session = Depends(get_db),
    _: Employee = Depends(get_current_user),
) -> OperatingDayResponse:
    holiday, policy, requires_coverage, rules = resolve_operating_day(
        db, process_id, operating_date
    )
    return OperatingDayResponse(
        process_id=process_id,
        operating_date=operating_date,
        is_public_holiday=holiday is not None,
        holiday_name=holiday.name if holiday else None,
        requires_coverage=requires_coverage,
        public_holiday_policy=policy,
        shifts=[OperatingRuleResponse.model_validate(rule) for rule in rules],
    )


@router.get("/operating-calendars", response_model=list[OperatingCalendarResponse])
def list_operating_calendars(
    process_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: Employee = Depends(get_current_user),
) -> list[OperatingCalendar]:
    query = select(OperatingCalendar).order_by(
        OperatingCalendar.process_id, OperatingCalendar.effective_from
    )
    if process_id is not None:
        query = query.where(OperatingCalendar.process_id == process_id)
    return list(db.scalars(query).all())


@router.post(
    "/operating-calendars",
    response_model=OperatingCalendarResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_operating_calendar(
    payload: OperatingCalendarInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> OperatingCalendar:
    require_active_process(db, payload.process_id)
    ensure_operating_calendar_no_overlap(
        db, payload.process_id, payload.effective_from, payload.effective_to
    )
    calendar = OperatingCalendar(**payload.model_dump())
    db.add(calendar)
    db.flush()
    record_roster_change_impact(
        db,
        change_type="OPERATING_CALENDAR_CHANGED",
        source_record_id=calendar.id,
        changed_by_employee_id=current_user.id,
        start_date=calendar.effective_from,
        end_date=calendar.effective_to,
        process_id=calendar.process_id,
    )
    db.commit()
    db.refresh(calendar)
    return calendar


@router.put(
    "/operating-calendars/{calendar_id}",
    response_model=OperatingCalendarResponse,
)
def update_operating_calendar(
    calendar_id: UUID,
    payload: OperatingCalendarInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> OperatingCalendar:
    calendar = db.get(OperatingCalendar, calendar_id)
    if calendar is None:
        raise HTTPException(status_code=404, detail="Operating calendar not found")
    record_roster_change_impact(
        db,
        change_type="OPERATING_CALENDAR_CHANGED",
        source_record_id=calendar.id,
        changed_by_employee_id=current_user.id,
        start_date=calendar.effective_from,
        end_date=calendar.effective_to,
        process_id=calendar.process_id,
    )
    require_active_process(db, payload.process_id)
    ensure_operating_calendar_no_overlap(
        db,
        payload.process_id,
        payload.effective_from,
        payload.effective_to,
        exclude_id=calendar.id,
    )
    for key, value in payload.model_dump().items():
        setattr(calendar, key, value)
    record_roster_change_impact(
        db,
        change_type="OPERATING_CALENDAR_CHANGED",
        source_record_id=calendar.id,
        changed_by_employee_id=current_user.id,
        start_date=calendar.effective_from,
        end_date=calendar.effective_to,
        process_id=calendar.process_id,
    )
    db.commit()
    db.refresh(calendar)
    return calendar


@router.get("/operating-rules", response_model=list[OperatingRuleResponse])
def list_operating_rules(
    process_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: Employee = Depends(get_current_user),
) -> list[OperatingRule]:
    query = select(OperatingRule).order_by(
        OperatingRule.process_id,
        OperatingRule.day_of_week,
        OperatingRule.start_time,
    )
    if process_id is not None:
        query = query.where(OperatingRule.process_id == process_id)
    return list(db.scalars(query).all())


@router.post(
    "/operating-rules",
    response_model=OperatingRuleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_operating_rule(
    payload: OperatingRuleInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> OperatingRule:
    require_active_process(db, payload.process_id)
    if payload.is_active:
        ensure_operating_rule_no_overlap(
            db,
            payload.process_id,
            payload.day_of_week,
            payload.shift_code,
            payload.effective_from,
            payload.effective_to,
        )
    rule = OperatingRule(**payload.model_dump())
    db.add(rule)
    db.flush()
    if rule.is_active:
        record_roster_change_impact(
            db,
            change_type="OPERATING_RULE_CHANGED",
            source_record_id=rule.id,
            changed_by_employee_id=current_user.id,
            start_date=rule.effective_from,
            end_date=rule.effective_to,
            process_id=rule.process_id,
            day_of_week=rule.day_of_week,
        )
    db.commit()
    db.refresh(rule)
    return rule


@router.put("/operating-rules/{rule_id}", response_model=OperatingRuleResponse)
def update_operating_rule(
    rule_id: UUID,
    payload: OperatingRuleInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> OperatingRule:
    rule = db.get(OperatingRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Operating rule not found")
    if rule.is_active:
        record_roster_change_impact(
            db,
            change_type="OPERATING_RULE_CHANGED",
            source_record_id=rule.id,
            changed_by_employee_id=current_user.id,
            start_date=rule.effective_from,
            end_date=rule.effective_to,
            process_id=rule.process_id,
            day_of_week=rule.day_of_week,
        )
    require_active_process(db, payload.process_id)
    if payload.is_active:
        ensure_operating_rule_no_overlap(
            db,
            payload.process_id,
            payload.day_of_week,
            payload.shift_code,
            payload.effective_from,
            payload.effective_to,
            exclude_id=rule.id,
        )
    for key, value in payload.model_dump().items():
        setattr(rule, key, value)
    if rule.is_active:
        record_roster_change_impact(
            db,
            change_type="OPERATING_RULE_CHANGED",
            source_record_id=rule.id,
            changed_by_employee_id=current_user.id,
            start_date=rule.effective_from,
            end_date=rule.effective_to,
            process_id=rule.process_id,
            day_of_week=rule.day_of_week,
        )
    db.commit()
    db.refresh(rule)
    return rule


@router.get("/holidays", response_model=list[HolidayResponse])
def list_holidays(
    db: Session = Depends(get_db),
    _: Employee = Depends(get_current_user),
) -> list[Holiday]:
    return list(db.scalars(select(Holiday).order_by(Holiday.date)).all())


@router.post(
    "/holidays", response_model=HolidayResponse, status_code=status.HTTP_201_CREATED
)
def create_holiday(
    payload: HolidayInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> Holiday:
    holiday = Holiday(**payload.model_dump())
    db.add(holiday)
    db.flush()
    record_roster_change_impact(
        db,
        change_type="PUBLIC_HOLIDAY_CHANGED",
        source_record_id=holiday.id,
        changed_by_employee_id=current_user.id,
        start_date=holiday.date,
        end_date=holiday.date,
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A public holiday is already configured for this date",
        ) from None
    db.refresh(holiday)
    return holiday


@router.put("/holidays/{holiday_id}", response_model=HolidayResponse)
def update_holiday(
    holiday_id: UUID,
    payload: HolidayInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> Holiday:
    holiday = db.get(Holiday, holiday_id)
    if holiday is None:
        raise HTTPException(status_code=404, detail="Public holiday not found")
    record_roster_change_impact(
        db,
        change_type="PUBLIC_HOLIDAY_CHANGED",
        source_record_id=holiday.id,
        changed_by_employee_id=current_user.id,
        start_date=holiday.date,
        end_date=holiday.date,
    )
    holiday.date = payload.date
    holiday.name = payload.name
    holiday.description = payload.description
    record_roster_change_impact(
        db,
        change_type="PUBLIC_HOLIDAY_CHANGED",
        source_record_id=holiday.id,
        changed_by_employee_id=current_user.id,
        start_date=holiday.date,
        end_date=holiday.date,
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A public holiday is already configured for this date",
        ) from None
    db.refresh(holiday)
    return holiday


@router.get(
    "/holiday-overrides",
    response_model=list[HolidayProcessOverrideResponse],
)
def list_holiday_overrides(
    process_id: UUID | None = None,
    holiday_id: UUID | None = None,
    db: Session = Depends(get_db),
    _: Employee = Depends(get_current_user),
) -> list[HolidayProcessOverride]:
    query = select(HolidayProcessOverride).order_by(
        HolidayProcessOverride.process_id, HolidayProcessOverride.holiday_id
    )
    if process_id is not None:
        query = query.where(HolidayProcessOverride.process_id == process_id)
    if holiday_id is not None:
        query = query.where(HolidayProcessOverride.holiday_id == holiday_id)
    return list(db.scalars(query).all())


@router.put(
    "/holiday-overrides",
    response_model=HolidayProcessOverrideResponse,
)
def set_holiday_override(
    payload: HolidayProcessOverrideInput,
    db: Session = Depends(get_db),
    current_user: Employee = Depends(MANAGER),
) -> HolidayProcessOverride:
    require_active_process(db, payload.process_id)
    holiday = db.get(Holiday, payload.holiday_id)
    if holiday is None:
        raise HTTPException(status_code=404, detail="Public holiday not found")
    override = db.scalar(
        select(HolidayProcessOverride).where(
            HolidayProcessOverride.process_id == payload.process_id,
            HolidayProcessOverride.holiday_id == payload.holiday_id,
        )
    )
    if override is None:
        override = HolidayProcessOverride(**payload.model_dump())
        db.add(override)
        db.flush()
    else:
        record_roster_change_impact(
            db,
            change_type="HOLIDAY_PROCESS_OVERRIDE_CHANGED",
            source_record_id=override.id,
            changed_by_employee_id=current_user.id,
            start_date=holiday.date,
            end_date=holiday.date,
            process_id=override.process_id,
        )
        override.requires_coverage = payload.requires_coverage
        override.notes = payload.notes
    record_roster_change_impact(
        db,
        change_type="HOLIDAY_PROCESS_OVERRIDE_CHANGED",
        source_record_id=override.id,
        changed_by_employee_id=current_user.id,
        start_date=holiday.date,
        end_date=holiday.date,
        process_id=override.process_id,
    )
    db.commit()
    db.refresh(override)
    return override
