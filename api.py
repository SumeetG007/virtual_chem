from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from chem_lab import (
    attempts_col,
    save_lab_attempt,
    update_calculated_results,
    update_test_results,
    users_col,
)

app = FastAPI(title="Virtual Chem Lab API")

# Allow frontend apps (localhost / deployed domains) to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -------------------- Pydantic Schemas --------------------

class AttemptCreate(BaseModel):
    userId: str
    name: Optional[str] = None
    experimentCode: str
    constants: Dict[str, Any]
    observations: Dict[str, Any]
    attemptNumber: Optional[int] = None


class CalculatedResultSchema(BaseModel):
    totalHardnessPpm: float
    ca2GPerL: float
    mg2GPerL: float


class ResultsUpdate(BaseModel):
    calculatedResults: CalculatedResultSchema


class QuestionResult(BaseModel):
    questionId: str
    questionText: str
    studentAnswer: str
    correctAnswer: str
    isCorrect: bool
    marksAwarded: float
    maxMarks: float
    explanation: Optional[str] = None


class TestResultsUpdate(BaseModel):
    questions: List[QuestionResult]
    totalMarks: float
    maxTotalMarks: float
    correctCount: int
    incorrectCount: int
    mistakesSummary: Optional[str] = None


# -------------------- Helpers --------------------

def serialize_attempt(doc: dict) -> dict:
    if not doc:
        return doc
    doc["_id"] = str(doc["_id"])
    for key in ("createdAt", "updatedAt"):
        if key in doc and hasattr(doc[key], "isoformat"):
            doc[key] = doc[key].isoformat()
    if isinstance(doc.get("testResults"), dict):
        graded_at = doc["testResults"].get("gradedAt")
        if hasattr(graded_at, "isoformat"):
            doc["testResults"]["gradedAt"] = graded_at.isoformat()
    return doc


# -------------------- Endpoints --------------------

@app.get("/")
def health_check():
    return {"status": "ok", "service": "Virtual Chem Lab API"}


@app.post("/api/attempts")
def create_attempt(payload: AttemptCreate):
    update_doc: Dict[str, Any] = {"$setOnInsert": {"userId": payload.userId}}
    if payload.name:
        update_doc["$set"] = {"name": payload.name}

    users_col.update_one(
        {"userId": payload.userId},
        update_doc,
        upsert=True,
    )

    attempt_id, saved_obs = save_lab_attempt(
        user_id=payload.userId,
        experiment_code=payload.experimentCode,
        constants=payload.constants,
        observations=payload.observations,
        attempt_number=payload.attemptNumber,
    )

    return {
        "attemptId": str(attempt_id),
        "status": "readings_saved",
        "observations": saved_obs,
    }


@app.get("/api/attempts/{attempt_id}")
def get_attempt(attempt_id: str):
    if not ObjectId.is_valid(attempt_id):
        raise HTTPException(status_code=400, detail="Invalid attempt_id format")

    doc = attempts_col.find_one({"_id": ObjectId(attempt_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Attempt not found")

    user = users_col.find_one({"userId": doc.get("userId")})
    user_name = user.get("name") if user else None

    ordered_doc = {
        "_id": doc.pop("_id"),
        "userId": doc.pop("userId", None),
        "userName": user_name,
        **doc,
    }
    return serialize_attempt(ordered_doc)
    


@app.patch("/api/attempts/{attempt_id}/results")
def save_results(attempt_id: str, payload: ResultsUpdate):
    if not ObjectId.is_valid(attempt_id):
        raise HTTPException(status_code=400, detail="Invalid attempt_id format")

    if not attempts_col.find_one({"_id": ObjectId(attempt_id)}):
        raise HTTPException(status_code=404, detail="Attempt not found")

    calculated_dict = payload.calculatedResults.model_dump()
    update_calculated_results(
        attempt_id=ObjectId(attempt_id),
        calculated_results=calculated_dict,
    )

    return {
        "attemptId": attempt_id,
        "status": "completed",
        "calculatedResults": calculated_dict,
    }


@app.patch("/api/attempts/{attempt_id}/test")
def save_test_results_endpoint(attempt_id: str, payload: TestResultsUpdate):
    if not ObjectId.is_valid(attempt_id):
        raise HTTPException(status_code=400, detail="Invalid attempt_id format")

    if not attempts_col.find_one({"_id": ObjectId(attempt_id)}):
        raise HTTPException(status_code=404, detail="Attempt not found")

    percentage = (
        round((payload.totalMarks / payload.maxTotalMarks) * 100, 2)
        if payload.maxTotalMarks > 0
        else 0.0
    )

    test_results_doc = {
        "questions": [q.model_dump() for q in payload.questions],
        "totalMarks": payload.totalMarks,
        "maxTotalMarks": payload.maxTotalMarks,
        "correctCount": payload.correctCount,
        "incorrectCount": payload.incorrectCount,
        "percentage": percentage,
        "mistakesSummary": payload.mistakesSummary,
        "gradedAt": datetime.now(timezone.utc),
    }

    update_test_results(
        attempt_id=ObjectId(attempt_id),
        test_data=test_results_doc,
    )

    test_results_doc["gradedAt"] = test_results_doc["gradedAt"].isoformat()
    return {
        "attemptId": attempt_id,
        "status": "graded",
        "testResults": test_results_doc,
    }