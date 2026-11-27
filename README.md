# DentalCare AI — clinic workspace

A Vercel-deployable clinic workspace with a responsive dashboard, FastAPI API, MongoDB persistence and an optional OpenAI-compatible receptionist chat endpoint.

## Deploy to Vercel

1. Import `Poisoned-hiroto/Dental-ai-agent` into Vercel and select the `main` branch.
2. Keep the project root at the repository root. Vercel detects the FastAPI entrypoint in `app.py`; the app serves `index.html` at `/` and exposes API routes under `/api`.
3. Create a MongoDB Atlas database and database user. Configure network access according to Atlas guidance; do not leave an unrestricted network rule in production.
4. Add the variables from `.env.example` in Vercel → Project → Settings → Environment Variables. Never put API keys in browser JavaScript or commit real secrets.
5. Deploy. Test `/api/health`, then open the site.

## Features in this MVP

- Dashboard counts from stored records
- Patient creation with duplicate-phone guard and generated Patient ID
- Appointment requests with basic overlap checking and status updates
- Doctor directory
- Clinic settings
- AI receptionist text test using an OpenAI-compatible chat-completions endpoint
- Call-log entries for text test interactions

## Important limitations before real clinics

This is an MVP foundation, not yet a production healthcare system. The appointment overlap check is a basic check and is not concurrency-safe; implement atomic slot reservation/transactions and doctor-specific schedules before accepting live bookings. Treatment durations are simple defaults. There is no authentication, role-based access control, OTP identity verification, telephony integration, SMS/WhatsApp messaging, calendar sync, clinical-record module, audit trail, backup/retention policy or DPDP compliance workflow yet. Do not store real patient or clinical data until those controls are implemented and reviewed.

The AI endpoint only handles text. It must not diagnose, prescribe, reveal patient records or claim that a requested slot is booked. Phone calls require a telephony provider, phone number and secure webhook integration.

## Local preview

Open `index.html` for a static UI preview. API-backed pages require a local FastAPI server with the environment variables configured or a Vercel deployment.
