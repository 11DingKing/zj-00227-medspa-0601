from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from datetime import date

from ..database import get_db
from ..models import (
    Institution, InstitutionLicense, Practitioner, PractitionerQualification,
    QualificationType, InstitutionAuthorizedProcedure,
    PractitionerAuthorizedProcedure, Procedure, ActualProcedureRecord,
    ViolationClue, ClueStatus
)
from .. import schemas

router = APIRouter()


@router.get("/institution/{institution_id}", response_model=schemas.InstitutionComplianceCheck)
def check_institution_compliance(institution_id: int, db: Session = Depends(get_db)):
    institution = db.query(Institution).filter(Institution.id == institution_id).first()
    if not institution:
        raise HTTPException(status_code=404, detail="机构不存在")

    valid_license = db.query(InstitutionLicense).filter(
        InstitutionLicense.institution_id == institution_id,
        InstitutionLicense.is_valid == True
    ).first()

    license_detail = None
    if valid_license:
        license_detail = f"许可证号: {valid_license.license_number}, 有效期至: {valid_license.valid_until}"
        if valid_license.valid_until and valid_license.valid_until < date.today():
            valid_license = None
            license_detail = "许可证已过期"

    authorized_count = db.query(InstitutionAuthorizedProcedure).filter(
        InstitutionAuthorizedProcedure.institution_id == institution_id
    ).count()

    actual_records = db.query(ActualProcedureRecord).filter(
        ActualProcedureRecord.institution_id == institution_id
    ).all()

    over_range_count = sum(1 for r in actual_records if r.is_over_range)

    total_practitioners = db.query(Practitioner).filter(
        Practitioner.institution_id == institution_id
    ).count()

    unlicensed_count = 0
    for p in db.query(Practitioner).filter(Practitioner.institution_id == institution_id).all():
        has_practice = db.query(PractitionerQualification).filter(
            PractitionerQualification.practitioner_id == p.id,
            PractitionerQualification.qualification_type == QualificationType.PRACTICE,
            PractitionerQualification.is_valid == True
        ).first()
        if not has_practice:
            unlicensed_count += 1

    clues_count = db.query(ViolationClue).filter(
        ViolationClue.institution_id == institution_id
    ).count()

    verified_count = db.query(ViolationClue).filter(
        ViolationClue.institution_id == institution_id,
        ViolationClue.status == ClueStatus.VERIFIED
    ).count()

    return schemas.InstitutionComplianceCheck(
        institution_id=institution.id,
        institution_name=institution.name,
        has_valid_license=valid_license is not None,
        license_detail=license_detail,
        authorized_procedure_count=authorized_count,
        actual_procedure_count=len(actual_records),
        over_range_count=over_range_count,
        unlicensed_practitioners=unlicensed_count,
        total_practitioners=total_practitioners,
        clues_count=clues_count,
        verified_violations=verified_count
    )


@router.get("/practitioner/{practitioner_id}", response_model=schemas.PractitionerComplianceCheck)
def check_practitioner_compliance(practitioner_id: int, db: Session = Depends(get_db)):
    practitioner = db.query(Practitioner).filter(Practitioner.id == practitioner_id).first()
    if not practitioner:
        raise HTTPException(status_code=404, detail="人员不存在")

    has_doctor = db.query(PractitionerQualification).filter(
        PractitionerQualification.practitioner_id == practitioner_id,
        PractitionerQualification.qualification_type == QualificationType.DOCTOR,
        PractitionerQualification.is_valid == True
    ).first() is not None

    has_practice = db.query(PractitionerQualification).filter(
        PractitionerQualification.practitioner_id == practitioner_id,
        PractitionerQualification.qualification_type == QualificationType.PRACTICE,
        PractitionerQualification.is_valid == True
    ).first() is not None

    has_cosmetology = db.query(PractitionerQualification).filter(
        PractitionerQualification.practitioner_id == practitioner_id,
        PractitionerQualification.qualification_type == QualificationType.COSMETOLOGY,
        PractitionerQualification.is_valid == True
    ).first() is not None

    authorized_procs = db.query(PractitionerAuthorizedProcedure).filter(
        PractitionerAuthorizedProcedure.practitioner_id == practitioner_id
    ).all()
    authorized_names = [ap.procedure.name for ap in authorized_procs if ap.procedure]

    actual_records = db.query(ActualProcedureRecord).filter(
        ActualProcedureRecord.practitioner_id == practitioner_id
    ).all()
    actual_names = list(set([r.procedure.name for r in actual_records if r.procedure]))

    over_range_names = list(set([
        r.procedure.name for r in actual_records
        if r.is_over_range and r.procedure
    ]))

    is_unlicensed = not (has_doctor and has_practice)

    return schemas.PractitionerComplianceCheck(
        practitioner_id=practitioner.id,
        name=practitioner.name,
        has_valid_doctor_license=has_doctor,
        has_valid_practice_license=has_practice,
        has_cosmetology_license=has_cosmetology,
        authorized_procedures=authorized_names,
        actual_procedures=actual_names,
        over_range_procedures=over_range_names,
        is_unlicensed=is_unlicensed
    )


@router.post("/actual-procedure", response_model=schemas.ActualProcedureRecord)
def record_actual_procedure(
    record_data: schemas.ActualProcedureRecordCreate,
    db: Session = Depends(get_db)
):
    institution = db.query(Institution).filter(
        Institution.id == record_data.institution_id
    ).first()
    if not institution:
        raise HTTPException(status_code=404, detail="机构不存在")

    practitioner = db.query(Practitioner).filter(
        Practitioner.id == record_data.practitioner_id
    ).first()
    if not practitioner:
        raise HTTPException(status_code=404, detail="人员不存在")

    procedure = db.query(Procedure).filter(
        Procedure.id == record_data.procedure_id
    ).first()
    if not procedure:
        raise HTTPException(status_code=404, detail="项目不存在")

    is_over_range = False
    over_range_details = []

    inst_authorized = db.query(InstitutionAuthorizedProcedure).filter(
        InstitutionAuthorizedProcedure.institution_id == record_data.institution_id,
        InstitutionAuthorizedProcedure.procedure_id == record_data.procedure_id
    ).first()
    if not inst_authorized:
        is_over_range = True
        over_range_details.append("机构未获得该项目授权")

    prac_authorized = db.query(PractitionerAuthorizedProcedure).filter(
        PractitionerAuthorizedProcedure.practitioner_id == record_data.practitioner_id,
        PractitionerAuthorizedProcedure.procedure_id == record_data.procedure_id
    ).first()
    if not prac_authorized:
        is_over_range = True
        over_range_details.append("人员未获得该项目授权")

    db_record = ActualProcedureRecord(
        **record_data.model_dump(),
        is_over_range=is_over_range,
        over_range_detail="; ".join(over_range_details) if over_range_details else None
    )
    db.add(db_record)
    db.commit()
    db.refresh(db_record)
    return db_record


@router.get("/actual-procedures", response_model=List[schemas.ActualProcedureRecord])
def list_actual_procedures(
    institution_id: int = None,
    only_over_range: bool = False,
    db: Session = Depends(get_db)
):
    query = db.query(ActualProcedureRecord)
    if institution_id:
        query = query.filter(ActualProcedureRecord.institution_id == institution_id)
    if only_over_range:
        query = query.filter(ActualProcedureRecord.is_over_range == True)
    return query.all()


@router.get("/institution/{institution_id}/over-range", response_model=List[schemas.ActualProcedureRecord])
def list_institution_over_range(institution_id: int, db: Session = Depends(get_db)):
    institution = db.query(Institution).filter(Institution.id == institution_id).first()
    if not institution:
        raise HTTPException(status_code=404, detail="机构不存在")
    return db.query(ActualProcedureRecord).filter(
        ActualProcedureRecord.institution_id == institution_id,
        ActualProcedureRecord.is_over_range == True
    ).all()
