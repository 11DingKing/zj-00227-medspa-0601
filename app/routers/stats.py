from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import List, Optional

from ..database import get_db
from ..models import (
    Institution, Practitioner, PractitionerQualification, QualificationType,
    ActualProcedureRecord, Procedure, ProcedureCategory,
    ViolationClue, ClueStatus
)
from .. import schemas

router = APIRouter()


@router.get("/by-institution", response_model=List[schemas.StatsByInstitution])
def stats_by_institution(
    min_risk_score: Optional[float] = Query(None, ge=0, le=100),
    db: Session = Depends(get_db)
):
    results = []
    institutions = db.query(Institution).all()

    for inst in institutions:
        total_clues = db.query(ViolationClue).filter(
            ViolationClue.institution_id == inst.id
        ).count()

        verified_violations = db.query(ViolationClue).filter(
            ViolationClue.institution_id == inst.id,
            ViolationClue.status == ClueStatus.VERIFIED
        ).count()

        pending_clues = db.query(ViolationClue).filter(
            ViolationClue.institution_id == inst.id,
            ViolationClue.status.in_([ClueStatus.PENDING, ClueStatus.ASSIGNED])
        ).count()

        over_range_count = db.query(ActualProcedureRecord).filter(
            ActualProcedureRecord.institution_id == inst.id,
            ActualProcedureRecord.is_over_range == True
        ).count()

        total_practitioners = db.query(Practitioner).filter(
            Practitioner.institution_id == inst.id
        ).count()

        unlicensed_count = 0
        if total_practitioners > 0:
            for p in db.query(Practitioner).filter(Practitioner.institution_id == inst.id).all():
                has_practice = db.query(PractitionerQualification).filter(
                    PractitionerQualification.practitioner_id == p.id,
                    PractitionerQualification.qualification_type == QualificationType.PRACTICE,
                    PractitionerQualification.is_valid == True
                ).first()
                if not has_practice:
                    unlicensed_count += 1

        unlicensed_ratio = round(unlicensed_count / total_practitioners, 4) if total_practitioners > 0 else 0.0

        risk_score = round(
            (verified_violations * 25) +
            (over_range_count * 15) +
            (unlicensed_ratio * 30) +
            (pending_clues * 10),
            2
        )
        risk_score = min(risk_score, 100)

        if min_risk_score is not None and risk_score < min_risk_score:
            continue

        results.append(schemas.StatsByInstitution(
            institution_id=inst.id,
            institution_name=inst.name,
            total_clues=total_clues,
            verified_violations=verified_violations,
            pending_clues=pending_clues,
            over_range_count=over_range_count,
            unlicensed_ratio=unlicensed_ratio,
            risk_score=risk_score
        ))

    results.sort(key=lambda x: x.risk_score, reverse=True)
    return results


@router.get("/by-category", response_model=List[schemas.StatsByCategory])
def stats_by_category(db: Session = Depends(get_db)):
    results = []

    for category in ProcedureCategory:
        procs = db.query(Procedure).filter(Procedure.category == category).all()
        proc_ids = [p.id for p in procs]

        if not proc_ids:
            results.append(schemas.StatsByCategory(
                category=category,
                total_actual=0,
                over_range_count=0,
                over_range_ratio=0.0,
                clue_count=0
            ))
            continue

        total_actual = db.query(ActualProcedureRecord).filter(
            ActualProcedureRecord.procedure_id.in_(proc_ids)
        ).count()

        over_range_count = db.query(ActualProcedureRecord).filter(
            ActualProcedureRecord.procedure_id.in_(proc_ids),
            ActualProcedureRecord.is_over_range == True
        ).count()

        over_range_ratio = round(over_range_count / total_actual, 4) if total_actual > 0 else 0.0

        clue_count = db.query(ViolationClue).join(
            Procedure, ViolationClue.procedure_id == Procedure.id
        ).filter(
            Procedure.category == category,
            ViolationClue.status == ClueStatus.VERIFIED
        ).count()

        results.append(schemas.StatsByCategory(
            category=category,
            total_actual=total_actual,
            over_range_count=over_range_count,
            over_range_ratio=over_range_ratio,
            clue_count=clue_count
        ))

    return results


@router.get("/problem-institutions", response_model=List[schemas.ProblemInstitution])
def list_problem_institutions(
    threshold: float = Query(10.0, ge=0, le=100, description="风险分数阈值"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    results = []
    institutions = db.query(Institution).all()

    for inst in institutions:
        verified_violations = db.query(ViolationClue).filter(
            ViolationClue.institution_id == inst.id,
            ViolationClue.status == ClueStatus.VERIFIED
        ).count()

        over_range_count = db.query(ActualProcedureRecord).filter(
            ActualProcedureRecord.institution_id == inst.id,
            ActualProcedureRecord.is_over_range == True
        ).count()

        total_practitioners = db.query(Practitioner).filter(
            Practitioner.institution_id == inst.id
        ).count()

        unlicensed_count = 0
        if total_practitioners > 0:
            for p in db.query(Practitioner).filter(Practitioner.institution_id == inst.id).all():
                has_practice = db.query(PractitionerQualification).filter(
                    PractitionerQualification.practitioner_id == p.id,
                    PractitionerQualification.qualification_type == QualificationType.PRACTICE,
                    PractitionerQualification.is_valid == True
                ).first()
                if not has_practice:
                    unlicensed_count += 1

        unlicensed_ratio = round(unlicensed_count / total_practitioners, 4) if total_practitioners > 0 else 0.0

        risk_score = (
            (verified_violations * 25) +
            (over_range_count * 15) +
            (unlicensed_ratio * 30)
        )

        if risk_score >= threshold or verified_violations > 0 or over_range_count > 0:
            if risk_score >= 50:
                risk_level = "高风险"
            elif risk_score >= 25:
                risk_level = "中风险"
            else:
                risk_level = "低风险"

            results.append(schemas.ProblemInstitution(
                institution_id=inst.id,
                institution_name=inst.name,
                verified_violations=verified_violations,
                over_range_count=over_range_count,
                unlicensed_ratio=unlicensed_ratio,
                risk_level=risk_level
            ))

    results.sort(key=lambda x: (
        0 if x.risk_level == "高风险" else 1 if x.risk_level == "中风险" else 2,
        -x.verified_violations,
        -x.over_range_count
    ))
    return results[:limit]


@router.get("/summary")
def get_overall_summary(db: Session = Depends(get_db)):
    total_institutions = db.query(Institution).count()
    total_practitioners = db.query(Practitioner).count()
    total_procedures = db.query(Procedure).count()

    total_clues = db.query(ViolationClue).count()
    pending_clues = db.query(ViolationClue).filter(
        ViolationClue.status == ClueStatus.PENDING
    ).count()
    assigned_clues = db.query(ViolationClue).filter(
        ViolationClue.status == ClueStatus.ASSIGNED
    ).count()
    verified_violations = db.query(ViolationClue).filter(
        ViolationClue.status == ClueStatus.VERIFIED
    ).count()
    dismissed_clues = db.query(ViolationClue).filter(
        ViolationClue.status == ClueStatus.DISMISSED
    ).count()

    total_actual = db.query(ActualProcedureRecord).count()
    over_range_count = db.query(ActualProcedureRecord).filter(
        ActualProcedureRecord.is_over_range == True
    ).count()

    unlicensed_practitioners = 0
    for p in db.query(Practitioner).all():
        has_practice = db.query(PractitionerQualification).filter(
            PractitionerQualification.practitioner_id == p.id,
            PractitionerQualification.qualification_type == QualificationType.PRACTICE,
            PractitionerQualification.is_valid == True
        ).first()
        if not has_practice:
            unlicensed_practitioners += 1

    return {
        "institutions": {
            "total": total_institutions
        },
        "practitioners": {
            "total": total_practitioners,
            "unlicensed": unlicensed_practitioners,
            "unlicensed_ratio": round(unlicensed_practitioners / total_practitioners, 4) if total_practitioners > 0 else 0
        },
        "procedures": {
            "total_catalog": total_procedures,
            "total_actual_records": total_actual,
            "over_range_count": over_range_count,
            "over_range_ratio": round(over_range_count / total_actual, 4) if total_actual > 0 else 0
        },
        "clues": {
            "total": total_clues,
            "pending": pending_clues,
            "assigned": assigned_clues,
            "verified_violations": verified_violations,
            "dismissed": dismissed_clues
        }
    }
