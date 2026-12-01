"""Serve the market dashboard, ticker chart, and their static assets."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

directory = Path(__file__).resolve().parent
router = APIRouter()


@router.get("/", include_in_schema=False)
def weekly() -> FileResponse:
    return FileResponse(directory / "index.html")


@router.get("/chart", include_in_schema=False)
def chart() -> FileResponse:
    return FileResponse(directory / "chart.html")


@router.get("/alerts", include_in_schema=False)
def alerts() -> FileResponse:
    return FileResponse(directory / "recommendations.html")


@router.get("/recommendations/weekly", include_in_schema=False)
def legacy_recommendations() -> RedirectResponse:
    return RedirectResponse("/alerts")


@router.get("/assets/{filename}", include_in_schema=False)
def asset(filename: str) -> FileResponse:
    media_types = {
        "alert-check.js": "text/javascript",
        "chart.css": "text/css",
        "chart.js": "text/javascript",
        "weekly.css": "text/css",
        "weekly.js": "text/javascript",
        "recommendations.css": "text/css",
        "recommendations.js": "text/javascript",
    }
    if filename not in media_types:
        raise HTTPException(status_code=404)
    return FileResponse(directory / filename, media_type=media_types[filename])
