"""Примеры ответов для Swagger UI. Время и идентификаторы зафиксированы для демонстрации."""

from typing import Any

RECEIPT = {
    "submission_id": "47659a2e-6a20-4c13-bde9-2e7400ab3f11",
    "student_id": "Иван Петров",
    "assignment_id": "lab-1",
    "filename": "main.py",
    "size": 9,
    "submitted_at": "2026-12-22T10:00:00Z",
}
PASSED = {
    "submission_id": RECEIPT["submission_id"],
    "assignment_id": RECEIPT["assignment_id"],
    "checked_at": "2026-12-22T10:00:01Z",
    "status": "PASSED",
    "success": True,
    "details": "Найден непустой исходный файл",
}
FAILED = {
    **PASSED,
    "submission_id": "63e98141-e00e-4763-b96e-c6472a655125",
    "checked_at": "2026-12-22T10:10:01Z",
    "status": "FAILED",
    "success": False,
    "details": "В ZIP нет непустых исходников поддерживаемых языков",
}
GREEN = {**RECEIPT, "status": "PASSED", "success": True, "report": PASSED}
RED = {
    **RECEIPT,
    "submission_id": FAILED["submission_id"],
    "filename": "readme.zip",
    "size": 142,
    "submitted_at": "2026-12-22T10:10:00Z",
    "status": "FAILED",
    "success": False,
    "report": FAILED,
}
SUMMARY = {
    "assignment_id": "lab-1",
    "total": 2,
    "passed": 1,
    "failed": 1,
    "pending": 0,
    "submissions": [GREEN, RED],
}


def example(value: object) -> dict[str, Any]:
    return {"content": {"application/json": {"example": value}}}


def outcomes(passed: object, failed: object) -> dict[str, Any]:
    return {
        "content": {
            "application/json": {
                "examples": {
                    "PASSED": {"summary": "Непустой исходник", "value": passed},
                    "FAILED": {"summary": "ZIP только с README", "value": failed},
                }
            }
        }
    }
