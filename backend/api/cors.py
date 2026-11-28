from urllib.parse import urlsplit

from fastapi.middleware.cors import CORSMiddleware

from backend.config import setting


def configure_cors(app):
    origins = []
    for value in setting("CORS_ORIGINS", "").split(","):
        origin = value.strip()
        if not origin:
            continue
        try:
            url = urlsplit(origin)
            allowed_scheme = url.scheme == "https" or (
                url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
            )
            valid = (
                allowed_scheme and url.hostname and url.username is None
                and url.path == "" and origin == f"{url.scheme}://{url.netloc}"
                and not any(char.isspace() or char in "*\\?" for char in origin)
                and url.port != 0
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("NOVINITY_CORS_ORIGINS must contain exact origins (HTTPS outside localhost).")
        origins.append(origin)

    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )
