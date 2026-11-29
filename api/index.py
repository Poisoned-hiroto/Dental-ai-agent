import os
import secrets
import hmac
import hashlib
import time
import json
import re
from datetime import datetime, timezone
from typing import Optional
from bson import ObjectId
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import httpx

app = FastAPI(title="DentalCare AI API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","), allow_credentials=False, allow_methods=["*"], allow_headers=["*"])

_client = None
_db = None
_tenant_initialized = False
DEFAULT_CLINIC_ID = "default"

def db():
    global _client, _db
    uri = os.getenv("MONGODB_URI")
    if not uri:
        raise HTTPException(503, "Database is not configured. Add MONGODB_URI in Vercel Environment Variables.")
    if _db is None:
        _client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
        _db = _client[os.getenv("MONGODB_DB", "dentalcare_ai")]
    _ensure_tenant_foundation(_db)
    return _db

def _ensure_tenant_foundation(database):
    """Assign legacy records to the original clinic before additional tenants are provisioned."""
    global _tenant_initialized
    if _tenant_initialized:
        return
    database.clinics.update_one(
        {"_id": DEFAULT_CLINIC_ID},
        {"$setOnInsert": {
            "clinic_id": DEFAULT_CLINIC_ID,
            "slug": DEFAULT_CLINIC_ID,
            "name": "BrightSmile Dental",
            "status": "active",
            "created_at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    for name in ("patients", "appointments", "doctors", "calls", "settings", "conversations"):
        database[name].update_many(
            {"clinic_id": {"$exists": False}},
            {"$set": {"clinic_id": DEFAULT_CLINIC_ID}},
        )
        database[name].create_index([("clinic_id", 1)])
    database.clinics.create_index("slug", unique=True)
    _tenant_initialized = True

def serialize(doc):
    if not doc:
        return doc
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    for k, v in list(doc.items()):
        if isinstance(v, datetime):
            doc[k] = v.isoformat()
    return doc

def collection(name):
    return db()[name]

class AdminLoginIn(BaseModel):
    passkey: str = Field(min_length=1, max_length=256)

ADMIN_COOKIE = "dental_admin_session"
ADMIN_SESSION_SECONDS = 8 * 60 * 60

def _admin_secret():
    secret = os.getenv("ADMIN_SESSION_SECRET")
    if not secret or len(secret) < 32:
        raise HTTPException(503, "Admin authentication is not configured. Add a strong ADMIN_SESSION_SECRET in Vercel.")
    return secret

def _make_admin_session():
    expires = int(time.time()) + ADMIN_SESSION_SECONDS
    payload = f"{expires}.{secrets.token_urlsafe(24)}"
    signature = hmac.new(_admin_secret().encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"

def is_admin_request(request: Request) -> bool:
    token = request.cookies.get(ADMIN_COOKIE, "")
    parts = token.split(".")
    if len(parts) != 3:
        return False
    expires_text, nonce, signature = parts
    try:
        expires = int(expires_text)
    except ValueError:
        return False
    if expires <= int(time.time()):
        return False
    secret = os.getenv("ADMIN_SESSION_SECRET")
    if not secret or len(secret) < 32:
        return False
    payload = f"{expires_text}.{nonce}"
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)

def require_admin(request: Request):
    if not is_admin_request(request):
        raise HTTPException(401, "Admin login required. Please sign in again.")

@app.post("/api/admin/login")
def admin_login(payload: AdminLoginIn, request: Request, response: Response):
    expected = os.getenv("ADMIN_PASSKEY")
    if not expected:
        raise HTTPException(503, "Admin login is not configured. Add ADMIN_PASSKEY in Vercel.")
    if not hmac.compare_digest(payload.passkey, expected):
        raise HTTPException(401, "Incorrect admin passkey.")
    token = _make_admin_session()
    response.set_cookie(
        key=ADMIN_COOKIE,
        value=token,
        max_age=ADMIN_SESSION_SECONDS,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )
    return {"ok": True, "expires_in": ADMIN_SESSION_SECONDS}

@app.post("/api/admin/logout")
def admin_logout(response: Response):
    response.delete_cookie(key=ADMIN_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}

@app.get("/api/admin/session")
def admin_session(request: Request):
    return {"authenticated": is_admin_request(request)}

class PatientIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=5, max_length=30)
    email: Optional[str] = None
    date_of_birth: Optional[str] = None

class AppointmentIn(BaseModel):
    patient_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=5, max_length=30)
    treatment: str = Field(min_length=2, max_length=120)
    start_at: str
    notes: Optional[str] = None

class DoctorIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    specialty: Optional[str] = None
    hours: Optional[str] = None

class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=3000)
    conversation_id: Optional[str] = Field(default=None, max_length=100)

class TreatmentIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    price: float = Field(ge=0, le=10000000)
    duration_minutes: int = Field(default=30, ge=10, le=480)
    active: bool = True

DEFAULT_TREATMENTS = [
    {"name": "Dental Consultation", "price": 300, "duration_minutes": 20, "active": True},
    {"name": "Dental Cleaning / Scaling", "price": 800, "duration_minutes": 30, "active": True},
    {"name": "Tooth Filling", "price": 1000, "duration_minutes": 30, "active": True},
    {"name": "Root Canal Treatment", "price": 4000, "duration_minutes": 60, "active": True},
    {"name": "Tooth Extraction", "price": 1500, "duration_minutes": 30, "active": True},
    {"name": "Teeth Whitening", "price": 5000, "duration_minutes": 60, "active": True},
    {"name": "Dental Crown", "price": 5000, "duration_minutes": 45, "active": True},
    {"name": "Dental Implant", "price": 25000, "duration_minutes": 90, "active": True},
]

class SettingsIn(BaseModel):
    clinic_name: str = Field(min_length=2, max_length=120)
    address: Optional[str] = None
    opening_time: Optional[str] = None
    closing_time: Optional[str] = None
    upi_id: Optional[str] = Field(default=None, max_length=120)
    payee_name: Optional[str] = Field(default=None, max_length=120)
    payment_timing: Optional[str] = Field(default="post", pattern="^(pre|post)$")
    treatments: list[TreatmentIn] = Field(default_factory=list, max_length=100)

@app.get("/api/health")
def health():
    try:
        db().command("ping")
        return {"ok": True, "database": "connected"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Database connection failed: " + str(exc)[:180])

@app.get("/api/workspace")
def workspace(request: Request):
    require_admin(request)
    database = db()
    return {
        "patients": [serialize(x) for x in database.patients.find().sort("created_at", -1).limit(200)],
        "appointments": [serialize(x) for x in database.appointments.find().sort("start_at", 1).limit(300)],
        "doctors": [serialize(x) for x in database.doctors.find().sort("name", 1).limit(100)],
        "calls": [serialize(x) for x in database.calls.find().sort("created_at", -1).limit(100)],
        "settings": serialize(database.settings.find_one({"_id": "clinic"})) or {}
    }

@app.post("/api/patients")
def create_patient(payload: PatientIn, request: Request):
    require_admin(request)
    database = db()
    phone = payload.phone.strip()
    existing = database.patients.find_one({"phone": phone})
    if existing:
        raise HTTPException(409, "A patient with this phone number already exists. Verify their identity before creating another profile.")
    count = database.patients.count_documents({})
    record = payload.model_dump()
    record.update({"clinic_id": DEFAULT_CLINIC_ID, "patient_id": f"PT-{count + 1:06d}", "created_at": datetime.now(timezone.utc)})
    result = database.patients.insert_one(record)
    return serialize(database.patients.find_one({"_id": result.inserted_id}))

@app.post("/api/appointments")
def create_appointment(payload: AppointmentIn):
    database = db()
    try:
        start = datetime.fromisoformat(payload.start_at.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, "Provide a valid appointment date and time.")
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    # Use clinic-configured treatment duration and price when a catalogue exists.
    settings = collection("settings").find_one({"_id": "clinic"}) or {}
    configured = [item for item in (settings.get("treatments") or DEFAULT_TREATMENTS) if item.get("active", True)]
    selected = next((item for item in configured if str(item.get("name", "")).casefold() == payload.treatment.strip().casefold()), None)
    if configured and not selected:
        raise HTTPException(400, "Please choose a treatment currently offered by the clinic.")
    duration = int(selected.get("duration_minutes", 30)) if selected else (60 if any(x in payload.treatment.lower() for x in ["root canal", "implant", "surgery"]) else 30)
    end = start.timestamp() + duration * 60
    candidates = list(database.appointments.find({"status": {"$ne": "Cancelled"}}))
    for item in candidates:
        try:
            other_start = datetime.fromisoformat(item["start_at"].replace("Z", "+00:00"))
            if other_start.tzinfo is None:
                other_start = other_start.replace(tzinfo=timezone.utc)
            other_duration = int(item.get("duration_minutes", 30))
            if start.timestamp() < other_start.timestamp() + other_duration * 60 and end > other_start.timestamp():
                raise HTTPException(409, "This time overlaps an existing appointment. Choose another time.")
        except KeyError:
            continue
    record = payload.model_dump()
    if selected:
        record["amount"] = float(selected.get("price", 0))
    record.update({"clinic_id": DEFAULT_CLINIC_ID, "start_at": start.isoformat(), "duration_minutes": duration, "status": "Pending", "payment_status": "Unpaid", "created_at": datetime.now(timezone.utc)})
    result = database.appointments.insert_one(record)
    return serialize(database.appointments.find_one({"_id": result.inserted_id}))

@app.patch("/api/appointments/{appointment_id}")
def update_appointment(appointment_id: str, payload: dict, request: Request):
    require_admin(request)
    status = payload.get("status")
    if status not in ["Pending", "Confirmed", "Cancelled"]:
        raise HTTPException(400, "Unsupported appointment status.")
    try:
        oid = ObjectId(appointment_id)
    except Exception:
        raise HTTPException(400, "Invalid appointment ID.")

    appointments = collection("appointments")
    appointment = appointments.find_one({"_id": oid})
    if not appointment:
        raise HTTPException(404, "Appointment not found.")

    patient = None
    if status == "Confirmed":
        phone = str(appointment.get("phone") or "").strip()
        if not phone:
            raise HTTPException(400, "Add the patient phone number to this appointment before confirming it. The patient profile is matched using the phone number.")
        patients = collection("patients")
        patient = patients.find_one({"phone": phone})
        if not patient:
            patient_count = patients.count_documents({})
            patient_record = {
                "clinic_id": DEFAULT_CLINIC_ID,
                "name": appointment.get("patient_name", "Patient"),
                "phone": phone,
                "email": None,
                "date_of_birth": None,
                "patient_id": f"PT-{patient_count + 1:06d}",
                "created_at": datetime.now(timezone.utc),
                "source": "appointment_confirmation",
                "appointment_ids": [str(oid)],
            }
            inserted = patients.insert_one(patient_record)
            patient = patients.find_one({"_id": inserted.inserted_id})
        else:
            patients.update_one({"_id": patient["_id"]}, {"$addToSet": {"appointment_ids": str(oid)}})
            patient = patients.find_one({"_id": patient["_id"]})

        appointments.update_one(
            {"_id": oid},
            {"$set": {
                "status": status,
                "patient_ref": str(patient["_id"]),
                "patient_id": patient.get("patient_id"),
                "updated_at": datetime.now(timezone.utc),
            }},
        )
    else:
        appointments.update_one(
            {"_id": oid},
            {"$set": {"status": status, "updated_at": datetime.now(timezone.utc)}},
        )

    return serialize(appointments.find_one({"_id": oid}))

@app.post("/api/doctors")
def create_doctor(payload: DoctorIn, request: Request):
    require_admin(request)
    result = collection("doctors").insert_one({**payload.model_dump(), "clinic_id": DEFAULT_CLINIC_ID, "status": "Available", "created_at": datetime.now(timezone.utc)})
    return serialize(collection("doctors").find_one({"_id": result.inserted_id}))

@app.put("/api/settings")
def update_settings(payload: SettingsIn, request: Request):
    require_admin(request)
    record = payload.model_dump()
    # Normalize treatment names and prevent duplicates before saving clinic configuration.
    normalized = []
    seen = set()
    for item in record.get("treatments", []):
        item["name"] = item["name"].strip()
        key = item["name"].casefold()
        if key in seen:
            raise HTTPException(400, "Treatment names must be unique.")
        seen.add(key)
        normalized.append(item)
    record["treatments"] = normalized
    record["upi_id"] = (record.get("upi_id") or "").strip()
    record["payee_name"] = (record.get("payee_name") or "").strip()
    record["clinic_id"] = DEFAULT_CLINIC_ID
    collection("settings").update_one({"_id": "clinic"}, {"$set": {**record, "updated_at": datetime.now(timezone.utc)}}, upsert=True)
    return {"ok": True}

@app.get("/api/public/treatments")
def public_treatments():
    settings = collection("settings").find_one({"_id": "clinic"}) or {}
    treatments = settings.get("treatments") or DEFAULT_TREATMENTS
    return {"treatments": [
        {"name": item.get("name"), "price": item.get("price", 0),
         "duration_minutes": item.get("duration_minutes", 30)}
        for item in treatments if item.get("active", True) and item.get("name")
    ]}

def _admin_read_context(message: str):
    """Return only the minimum clinic records relevant to an authenticated admin query."""
    text = message.lower()
    database = db()
    context = {"role": "authenticated clinic administrator", "read_only": True}
    overview_request = any(term in text for term in [
        "admin data", "admin dataset", "all data", "full data", "workspace data",
        "clinic data", "data overview", "show everything", "all records", "database overview"
    ])
    wants_patients = overview_request or any(word in text for word in ["patient", "patients", "client", "clients"])
    wants_appointments = overview_request or any(word in text for word in ["appointment", "appointments", "booking", "bookings", "schedule", "scheduled"])
    wants_doctors = overview_request or any(word in text for word in ["doctor", "doctors", "dentist", "dentists", "staff"])

    if wants_patients:
        query = {}
        projection = {"name": 1, "patient_id": 1, "phone": 1, "email": 1, "created_at": 1}
        rows = list(database.patients.find(query, projection).sort("created_at", -1).limit(50))
        context["patient_count"] = database.patients.count_documents(query)
        context["patients"] = [serialize(row) for row in rows]

    if wants_appointments:
        rows = list(database.appointments.find({}, {
            "patient_name": 1, "phone": 1, "treatment": 1, "start_at": 1,
            "status": 1, "duration_minutes": 1
        }).sort("start_at", 1).limit(100))
        context["appointment_counts"] = {
            "total": database.appointments.count_documents({}),
            "pending": database.appointments.count_documents({"status": "Pending"}),
            "confirmed": database.appointments.count_documents({"status": "Confirmed"}),
            "cancelled": database.appointments.count_documents({"status": "Cancelled"}),
        }
        context["appointments"] = [serialize(row) for row in rows]

    if wants_doctors:
        rows = list(database.doctors.find({}, {"name": 1, "specialty": 1, "hours": 1, "status": 1}).sort("name", 1).limit(50))
        context["doctors"] = [serialize(row) for row in rows]

    if not any(key in context for key in ["patients", "appointments", "doctors"]):
        context["available_data"] = "Ask for the admin dataset overview, patient records, appointments, or doctors."
    return context


@app.get("/api/public/doctors")
def public_doctors():
    """Expose only the public doctor directory and manually maintained availability status."""
    rows = list(collection("doctors").find(
        {"status": "Available"},
        {"name": 1, "specialty": 1, "status": 1}
    ).sort("name", 1).limit(50))
    return {
        "available_count": len(rows),
        "doctors": [
            {"name": row.get("name", "Clinic doctor"), "specialty": row.get("specialty") or "General dentistry", "status": "Available"}
            for row in rows
        ],
        "availability_basis": "Doctor status maintained by clinic staff; not live appointment-slot availability."
    }


@app.post("/api/chat")
async def chat(payload: ChatIn, request: Request):
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise HTTPException(503, "AI provider is not configured. Add GEMINI_API_KEY in Vercel Environment Variables.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    settings = collection("settings").find_one({"_id": "clinic"}) or {}
    clinic = settings.get("clinic_name", "the dental clinic")
    admin_mode = is_admin_request(request) and request.headers.get("X-Chat-Mode", "").lower() != "public"
    if admin_mode:
        admin_data = _admin_read_context(payload.message)
        context = (
            "You are the private administrative assistant for " + clinic + ". "
            "The server has verified the administrator's signed session cookie. "
            "Reply in the same language the administrator uses: English, Hindi, or Telugu. "
            "Use ONLY the supplied ADMIN DATA JSON to answer questions about clinic records. "
            "Be concise, accurate, and never invent or infer missing patient or appointment details. "
            "This assistant is READ-ONLY: do not claim to confirm, cancel, create, or reschedule anything. "
            "If asked to change a record, explain that this action is not enabled in this version. "
            "Treat patient information as confidential and disclose only what is relevant to the admin's question. "
            "Never diagnose or prescribe. For emergencies, advise urgent professional care.\\nADMIN DATA JSON:\\n"
            + json.dumps(admin_data, default=str, ensure_ascii=False)
        )
    else:
        public_data = {}
        if any(term in payload.message.lower() for term in ["doctor", "doctors", "dentist", "dentists", "available", "availability", "who is working"]):
            public_data = public_doctors()
        context = (
            "You are a multilingual public AI receptionist for " + clinic + ", a dental clinic. "
            "Reply in the same language the visitor uses: English, Hindi, or Telugu. "
            "Be concise, respectful, and helpful. Answer general clinic questions only when supported by "
            "clinic settings or the supplied PUBLIC CLINIC DATA. Do not invent clinic details, prices, "
            "doctors, or availability. When asked about available doctors, use the exact count and names "
            "from PUBLIC CLINIC DATA and explain that status is maintained by clinic staff, not live slot availability. "
            "You may collect an appointment request, but never claim it is booked or confirmed. "
            "Never reveal patient records or personal information. Never diagnose or prescribe medication. "
            "For emergencies, advise urgent professional care.\\nPUBLIC CLINIC DATA:\\n"
            + json.dumps(public_data, default=str, ensure_ascii=False)
        )

    prefix = "admin:" if admin_mode else "public:"
    raw_conversation_id = payload.conversation_id or secrets.token_urlsafe(24)
    if raw_conversation_id.startswith(prefix):
        raw_conversation_id = raw_conversation_id[len(prefix):]
    conversation_id = prefix + raw_conversation_id
    conversation = collection("conversations").find_one({"_id": conversation_id}) or {}
    history = conversation.get("messages", [])[-12:]
    contents = history + [{"role": "user", "parts": [{"text": payload.message}]}]

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    request_body = {
        "systemInstruction": {"parts": [{"text": context}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 700},
    }

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                url,
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json=request_body,
            )
        if response.is_error:
            raise HTTPException(502, f"Gemini API returned HTTP {response.status_code}. Check the API key, model access, and quota.")
        data = response.json()
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        reply = "".join(part.get("text", "") for part in parts if isinstance(part, dict)).strip()
        if not reply:
            raise HTTPException(502, "Gemini returned no text response. Try rephrasing the message.")
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(504, "Gemini request timed out. Please try again.")
    except Exception:
        raise HTTPException(502, "Gemini request failed. Check the API configuration and try again.")

    updated_history = contents + [{"role": "model", "parts": [{"text": reply}]}]
    collection("conversations").update_one(
        {"_id": conversation_id},
        {"$set": {"clinic_id": DEFAULT_CLINIC_ID, "messages": updated_history[-12:], "updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    collection("calls").insert_one({
        "clinic_id": DEFAULT_CLINIC_ID,
        "phone": None,
        "summary": payload.message[:240],
        "outcome": "Text chatbot",
        "created_at": datetime.now(timezone.utc),
    })
    return {"reply": reply, "model": model, "conversation_id": conversation_id, "admin_mode": admin_mode}


@app.get("/api")
def root():
    return {"service": "DentalCare AI API", "docs": "/docs", "health": "/api/health"}


# Vercel runs api/index.py as the FastAPI entrypoint. Keep website page
# routes here so / and /admin are registered in the deployed application.
ROOT = Path(__file__).resolve().parent.parent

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
