# DentalCare AI

A Vercel-deployable dental clinic website with a public appointment-request page, a passkey-protected admin workspace, FastAPI and MongoDB.

## Current features

- Public clinic homepage and appointment request form
- Admin sign-in at `/admin`
- Signed, HTTP-only admin session cookie with an 8-hour expiry
- Existing clinic dashboard served at `/admin/dashboard`
- Admin-only access to workspace records, patient creation, doctor creation, appointment status changes and clinic settings
- Public appointment requests are saved as **Pending** and are not represented as confirmed bookings
- Gemini-powered public text receptionist (requires `GEMINI_API_KEY`)

## Vercel environment variables

Set these in Vercel Project → Settings → Environment Variables:

| Variable | Required | Value |
|---|---|---|
| `MONGODB_URI` | Yes | Your MongoDB Atlas connection string |
| `MONGODB_DB` | Yes | `dentalcare_ai` |
| `GEMINI_API_KEY` | For AI chat | Your Google AI Studio API key |
| `GEMINI_MODEL` | Optional | Model ID supported by your Gemini API account |
| `ADMIN_PASSKEY` | Yes | A new, strong, private admin passkey. Do not reuse a passkey shared in chat. |
| `ADMIN_SESSION_SECRET` | Yes | A random secret of at least 32 characters; use 48+ random bytes |

For Vercel preview deployments, configure the variables in the **Preview** environment as well as Production. New environment values apply to subsequent deployments, not already-built deployments.

## Routes

- `/` — public patient-facing website
- `/admin` — admin sign-in
- `/admin/dashboard` — protected clinic dashboard
- `/api/appointments` — public appointment-request creation
- `/api/admin/login`, `/api/admin/logout`, `/api/admin/session` — admin session endpoints
- `/api/workspace` and clinic management endpoints — admin session required

## Important limitations

This is an early MVP, not a production-ready healthcare system. Do not store real patient or clinical data until the security and operational controls have been independently reviewed.

Still required before use with a real clinic:
- Persistent login rate limiting, stronger admin account management and audit logging
- OTP or another robust patient identity verification flow before exposing any existing patient record
- Doctor-specific availability, treatment durations, working hours, leave and holidays
- Concurrency-safe slot reservation and a dedicated reschedule workflow
- Admin AI tools with strict server-side authorization, validated actions and explicit confirmation before changes
- Voice/telephony, SMS/WhatsApp, backups, retention controls and DPDP compliance review

The AI receptionist currently supports text only. It cannot access patient records or confirm appointments. The admin AI assistant and rescheduling workflow are not implemented in this release.

## Local preview

Run the FastAPI application with the dependencies in `requirements.txt` and the environment variables above. The Vercel deployment uses `app.py` as the FastAPI entrypoint.
