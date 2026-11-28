from contextlib import contextmanager
from datetime import date
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator

from backend.auth.supabase import require_application_user
from backend.db.database import connect_db, get_applications as db_get_applications
from backend.db.database import create_application, update_application, delete_application
from backend.api.cors import configure_cors
from backend.api.job_discovery_workflow import router as discovery_router
from backend.api.resume import router as resume_router
from backend.api.resume_workflow import router as resume_workflow_router

_ROADMAP_SCHEMA_NAMES = {
    "backend__ai__career_roadmap__RoadmapStep": "career_roadmap__RoadmapStep",
    "backend__jobs__job_comparison__RoadmapStep": "job_comparison__RoadmapStep",
}


def _update_schema_references(value, references):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "$ref" and isinstance(child, str) and child in references:
                value[key] = references[child]
            else:
                _update_schema_references(child, references)
    elif isinstance(value, list):
        for child in value:
            _update_schema_references(child, references)


class NovinityAPI(FastAPI):
    def openapi(self):
        schema = super().openapi()
        components = schema.get("components", {}).get("schemas", {})
        # Pydantic qualifies the two RoadmapStep models using their module names.
        aliases = {current: legacy for current, legacy in _ROADMAP_SCHEMA_NAMES.items()
                   if current in components}
        if aliases:
            if any(legacy in components for legacy in aliases.values()):
                raise RuntimeError("Legacy RoadmapStep OpenAPI component name collision.")
            references = {f"#/components/schemas/{current}": f"#/components/schemas/{legacy}"
                          for current, legacy in aliases.items()}
            _update_schema_references(schema, references)
            schema["components"]["schemas"] = {aliases.get(name, name): model
                                               for name, model in components.items()}
        return schema


app = NovinityAPI()
configure_cors(app)
app.include_router(resume_router)
app.include_router(resume_workflow_router)
app.include_router(discovery_router)

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ApplicationId = Annotated[int, Path(gt=0)]
ApplicationUser = Annotated[UUID, Depends(require_application_user)]


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: NonEmptyText
    position: NonEmptyText
    status: NonEmptyText
    date_applied: date | None = None
    expected_response: date | None = None


class ApplicationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: NonEmptyText | None = None
    position: NonEmptyText | None = None
    status: NonEmptyText | None = None
    date_applied: date | None = None
    expected_response: date | None = None

    @field_validator("company", "position", "status")
    @classmethod
    def required_text_cannot_be_null(cls, value):
        if value is None:
            raise ValueError("This field cannot be null")
        return value

    @model_validator(mode="after")
    def require_at_least_one_field(self):
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        return self


@contextmanager
def write_connection():
    try:
        # Psycopg commits on success, rolls back on failure, and closes either way.
        with connect_db() as connection:
            yield connection
    except psycopg.IntegrityError:
        raise HTTPException(status_code=409, detail="Application conflicts with database constraints.") from None
    except (psycopg.OperationalError, psycopg.InterfaceError, KeyError):
        raise HTTPException(status_code=503, detail="Database is unavailable.") from None
    except psycopg.Error:
        raise HTTPException(status_code=500, detail="Database operation failed.") from None

@app.get("/hello")
def say_hello():
    return {"message": "Hello from Novinity!"}

@app.get("/applications")
def get_applications(user_id: ApplicationUser):
    connection = connect_db()
    try:
        applications = db_get_applications(connection, user_id)
        return applications
    finally:
        connection.close()


@app.post("/applications", status_code=201)
def post_application(application: ApplicationCreate, user_id: ApplicationUser):
    with write_connection() as connection:
        created = create_application(connection, user_id, application.model_dump())
    return created


@app.patch("/applications/{id}")
def patch_application(id: ApplicationId, application: ApplicationUpdate, user_id: ApplicationUser):
    with write_connection() as connection:
        updated = update_application(
            connection, id, user_id, application.model_dump(exclude_unset=True)
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Application not found.")
    return updated


@app.delete("/applications/{id}", status_code=204)
def remove_application(id: ApplicationId, user_id: ApplicationUser):
    with write_connection() as connection:
        deleted = delete_application(connection, id, user_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="Application not found.")
    return Response(status_code=204)
