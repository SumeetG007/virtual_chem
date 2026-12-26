import os
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient

# Load .env from the parent folder (virtual-chem-lab/.env)
env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=env_path)

MONGODB_URI = os.getenv("MONGODB_URI")
if not MONGODB_URI:
    raise ValueError(f"MONGODB_URI is missing. Checked: {env_path}")

# Connect to MongoDB Atlas
client = MongoClient(MONGODB_URI)
db = client["virtual_chem_lab"]

users_col = db["users"]
experiments_col = db["experiments"]
attempts_col = db["lab_attempts"]


def compute_mean_difference(rows: list[dict]) -> float | None:
    """Auto-calculate average of differenceMl rounded to 2 decimal places."""
    if not rows:
        return None
    total = sum(float(row.get("differenceMl", 0)) for row in rows)
    return round(total / len(rows), 2)


def attach_mean_volumes(observations: dict) -> dict:
    """Attach auto-calculated mean volume to each populated observation table."""
    table_mean_map = {
        "standardizationExp1": "meanVolumeKMnO4StdMl",
        "sampleTitrationExp1": "meanVolumeKMnO4SampleMl",
        "caMgTitrationExp2": "meanVolumeV1Ml",
        "caOnlyTitrationExp2": "meanVolumeV2Ml",
        "standardizationExp3": "meanVolumeNa2S2O3StdMl",
        "sampleTitrationExp3": "meanVolumeNa2S2O3SampleMl",
    }
    for table_key, mean_key in table_mean_map.items():
        table = observations.get(table_key)
        if table and table.get("rows"):
            table[mean_key] = compute_mean_difference(table["rows"])
    return observations


def save_lab_attempt(
    user_id: str,
    experiment_code: str,
    constants: dict,
    observations: dict,
    attempt_number: int | None = None,
):
    """Save a user's raw readings with auto-computed mean volumes."""
    if attempt_number is None:
        prev_count = attempts_col.count_documents(
            {"userId": user_id, "experimentCode": experiment_code}
        )
        attempt_number = prev_count + 1
    observations = attach_mean_volumes(observations)
    now = datetime.now(timezone.utc)
    doc = {
        "userId": user_id,
        "experimentCode": experiment_code,
        "attemptNumber": attempt_number,
        "status": "readings_saved",
        "constants": constants,
        "observations": observations,
        "calculatedResults": {},
        "testResults": {},
        "createdAt": now,
        "updatedAt": now,
    }
    result = attempts_col.insert_one(doc)
    return result.inserted_id, observations


def update_calculated_results(attempt_id, calculated_results: dict):
    """Store calculated results sent back by your teammate's calculation service."""
    attempts_col.update_one(
        {"_id": attempt_id},
        {
            "$set": {
                "calculatedResults": calculated_results,
                "status": "completed",
                "updatedAt": datetime.now(timezone.utc),
            }
        },
    )


def update_test_results(attempt_id, test_data: dict) -> dict:
    """Store viva/test QnA, marks, correct/incorrect counts, and mistakes summary."""
    total_marks = float(test_data.get("totalMarks", 0.0))
    max_total_marks = float(test_data.get("maxTotalMarks", 0.0))

    percentage = test_data.get("percentage")
    if percentage is None:
        percentage = round((total_marks / max_total_marks) * 100, 2) if max_total_marks > 0 else 0.0

    now = datetime.now(timezone.utc)
    cleaned_test_data = {
        **test_data,
        "percentage": percentage,
        "gradedAt": now,
    }

    attempts_col.update_one(
        {"_id": attempt_id},
        {
            "$set": {
                "testResults": cleaned_test_data,
                "status": "graded",
                "updatedAt": now,
            }
        },
    )
    # Return JSON-safe copy for the API response
    return {
        **cleaned_test_data,
        "gradedAt": now.isoformat(),
    }


def seed_experiments():
    """Seed the 3 titration experiment templates (safe to re-run)."""
    experiments = [
        {
            "experimentCode": "CHM1051_EXP1_KMNO4_FE2",
            "title": "Estimation of Fe2+ in Mohr's Salt Solution (KMnO4 Titration)",
            "courseCode": "CHM1051",
            "defaultConstants": {"oxalicAcidStrengthN": 0.1},
        },
        {
            "experimentCode": "CHM1051_EXP2_EDTA_HARDNESS",
            "title": "Determination of Total Hardness, Ca2+, and Mg2+ in Hard Water (EDTA)",
            "courseCode": "CHM1051",
            "defaultConstants": {"edtaStrength": 0.01},
        },
        {
            "experimentCode": "CHM1051_EXP3_IODOMETRIC_CU2",
            "title": "Estimation of Cu2+ Ion (Iodometric Titration with Na2S2O3)",
            "courseCode": "CHM1051",
            "defaultConstants": {"k2Cr2O7StrengthN": 0.1},
        },
    ]
    for exp in experiments:
        experiments_col.update_one(
            {"experimentCode": exp["experimentCode"]},
            {"$set": exp},
            upsert=True,
        )


if __name__ == "__main__":
    # Verify connection
    client.admin.command("ping")
    print("Connected to MongoDB Atlas (PyMongo)")

    seed_experiments()
    print("Seeded 3 titration experiments.")

    # Example User 1 Attempt for Experiment 2 (EDTA Hard Water)
    users_col.update_one(
        {"userId": "USER_001"},
        {"$set": {"userId": "USER_001", "name": "Student One"}},
        upsert=True,
    )

    exp2_observations = {
        "caMgTitrationExp2": {
            "rows": [
                {"observationNo": 1, "volumeHardWaterMl": 10, "initialBuretteMl": 1.4, "finalBuretteMl": 14.4, "differenceMl": 13.0},
                {"observationNo": 2, "volumeHardWaterMl": 10, "initialBuretteMl": 14.4, "finalBuretteMl": 27.3, "differenceMl": 12.9},
                {"observationNo": 3, "volumeHardWaterMl": 10, "initialBuretteMl": 4.6, "finalBuretteMl": 17.7, "differenceMl": 13.1},
            ]
        },
        "caOnlyTitrationExp2": {
            "rows": [
                {"observationNo": 1, "volumeHardWaterMl": 10, "initialBuretteMl": 17.9, "finalBuretteMl": 26.9, "differenceMl": 9.0},
                {"observationNo": 2, "volumeHardWaterMl": 10, "initialBuretteMl": 26.9, "finalBuretteMl": 35.8, "differenceMl": 8.9},
                {"observationNo": 3, "volumeHardWaterMl": 10, "initialBuretteMl": 23.9, "finalBuretteMl": 30.0, "differenceMl": 9.1},
            ]
        },
    }

    attempt_id, saved_obs = save_lab_attempt(
        user_id="USER_001",
        experiment_code="CHM1051_EXP2_EDTA_HARDNESS",
        constants={"edtaStrength": 0.01},
        observations=exp2_observations,
    )
    print(
        "Saved Exp 2 attempt with auto-computed means:",
        {
            "meanV1": saved_obs["caMgTitrationExp2"]["meanVolumeV1Ml"],
            "meanV2": saved_obs["caOnlyTitrationExp2"]["meanVolumeV2Ml"],
        },
    )

    # Example: store teammate's calculated results
    update_calculated_results(
        attempt_id,
        {
            "totalHardnessPpm": 1300,
            "ca2GPerL": 0.36,
            "mg2GPerL": 0.096,
        },
    )
    print("Updated calculatedResults for attempt:", str(attempt_id))

    # Example: store viva/test results
    saved_test = update_test_results(
        attempt_id,
        {
            "questions": [
                {
                    "questionId": "Q1",
                    "questionText": "Which indicator is used in EDTA titration at pH 10?",
                    "studentAnswer": "Eriochrome Black T",
                    "correctAnswer": "Eriochrome Black T",
                    "isCorrect": True,
                    "marksAwarded": 2.0,
                    "maxMarks": 2.0,
                    "explanation": "EBT gives a wine-red to steel-blue endpoint at pH 10.",
                }
            ],
            "totalMarks": 2.0,
            "maxTotalMarks": 2.0,
            "correctCount": 1,
            "incorrectCount": 0,
            "mistakesSummary": "No mistakes.",
        },
    )
    print("Updated testResults for attempt:", saved_test)

    client.close()