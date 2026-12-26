from bson import ObjectId
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from chem_lab import (
    attempts_col,
    save_lab_attempt,
    update_calculated_results,
    update_test_results,
    users_col,
)

app = FastAPI(title="Virtual Chem Lab API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AttemptCreate(BaseModel):
    userId: str
    experimentCode: str
    constants: dict
    observations: dict
    attemptNumber: int | None = None


class CalculatedResultsSchema(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    # Accepts your DB name OR your friend's variable names, saves as your DB name
    totalHardnessPpm: float = Field(
        validation_alias=AliasChoices("totalHardnessPpm", "total_hardness", "hardness")
    )
    ca2GPerL: float = Field(
        validation_alias=AliasChoices("ca2GPerL", "ca_conc", "calcium")
    )
    mg2GPerL: float = Field(
        validation_alias=AliasChoices("mg2GPerL", "mg_conc", "magnesium")
    )


class ResultsUpdate(BaseModel):
    calculatedResults: CalculatedResultsSchema


class TestQuestionResult(BaseModel):
    questionId: str
    questionText: str
    studentAnswer: str
    correctAnswer: str
    isCorrect: bool
    marksAwarded: float
    maxMarks: float
    explanation: str | None = None


class TestSubmissionUpdate(BaseModel):
    questions: list[TestQuestionResult]
    totalMarks: float
    maxTotalMarks: float
    correctCount: int
    incorrectCount: int
    percentage: float | None = None
    mistakesSummary: str | None = None


def serialize_attempt(doc: dict) -> dict:
    doc["_id"] = str(doc["_id"])
    for key in ("createdAt", "updatedAt"):
        if key in doc and hasattr(doc[key], "isoformat"):
            doc[key] = doc[key].isoformat()
    if isinstance(doc.get("testResults"), dict):
        graded_at = doc["testResults"].get("gradedAt")
        if hasattr(graded_at, "isoformat"):
            doc["testResults"]["gradedAt"] = graded_at.isoformat()
    return doc


@app.get("/")
def health_check():
    return {"status": "ok", "service": "Virtual Chem Lab API"}


@app.post("/api/attempts")
def create_attempt(payload: AttemptCreate):
    users_col.update_one(
        {"userId": payload.userId},
        {"$setOnInsert": {"userId": payload.userId}},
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
        raise HTTPException(status_code=400, detail="Invalid attemptId format")
    doc = attempts_col.find_one({"_id": ObjectId(attempt_id)})
    if not doc:
        raise HTTPException(status_code=404, detail="Attempt not found")
    return serialize_attempt(doc)


@app.patch("/api/attempts/{attempt_id}/results")
def save_results(attempt_id: str, payload: ResultsUpdate):
    if not ObjectId.is_valid(attempt_id):
        raise HTTPException(status_code=400, detail="Invalid attemptId format")
    oid = ObjectId(attempt_id)
    if not attempts_col.find_one({"_id": oid}):
        raise HTTPException(status_code=404, detail="Attempt not found")

    cleaned_results = payload.calculatedResults.model_dump()
    update_calculated_results(oid, cleaned_results)
    return {
        "attemptId": attempt_id,
        "status": "completed",
        "calculatedResults": cleaned_results,
    }


@app.patch("/api/attempts/{attempt_id}/test")
def save_test_results(attempt_id: str, payload: TestSubmissionUpdate):
    if not ObjectId.is_valid(attempt_id):
        raise HTTPException(status_code=400, detail="Invalid attemptId format")
    oid = ObjectId(attempt_id)
    if not attempts_col.find_one({"_id": oid}):
        raise HTTPException(status_code=404, detail="Attempt not found")

    saved_test = update_test_results(oid, payload.model_dump())
    return {
        "attemptId": attempt_id,
        "status": "graded",
        "testResults": saved_test,
    }