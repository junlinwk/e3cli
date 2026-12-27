"""測驗 API（只查詢，不作答）。"""

from __future__ import annotations

from e3cli.api.client import MoodleClient


def get_quizzes(client: MoodleClient, courseids: list[int]) -> dict:
    """取得課程的所有測驗。回傳: {"quizzes": [{...}]}"""
    params = {f"courseids[{i}]": cid for i, cid in enumerate(courseids)}
    return client.call("mod_quiz_get_quizzes_by_courses", **params)


def get_quiz_attempts(client: MoodleClient, quizid: int) -> dict:
    """取得自己的作答紀錄。回傳: {"attempts": [{"state": "finished", ...}]}"""
    return client.call("mod_quiz_get_user_attempts", quizid=quizid, status="all")


def get_quiz_best_grade(client: MoodleClient, quizid: int) -> dict:
    """取得最高分。回傳: {"hasgrade": bool, "grade": float}"""
    return client.call("mod_quiz_get_user_best_grade", quizid=quizid)
