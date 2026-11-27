from pathlib import Path
from fastapi.responses import FileResponse
from api.index import app

@app.get("/", include_in_schema=False)
def serve_frontend():
    return FileResponse(Path(__file__).parent / "index.html")
