from pathlib import Path
from fastapi import Request
from fastapi.responses import FileResponse, RedirectResponse
from api.index import app, is_admin_request

ROOT = Path(__file__).parent

@app.get("/", include_in_schema=False)
def serve_public_site():
    return FileResponse(ROOT / "index.html")

@app.get("/admin", include_in_schema=False)
def admin_login_page():
    return FileResponse(ROOT / "admin-login.html")

@app.get("/admin/dashboard", include_in_schema=False)
def admin_dashboard(request: Request):
    if not is_admin_request(request):
        return RedirectResponse(url="/admin", status_code=303)
    return FileResponse(ROOT / "admin-dashboard.html")
