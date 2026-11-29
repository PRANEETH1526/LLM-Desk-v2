# LLM Desk

An open-source, non-commercial mobile AI coding agent. You chat with it like any
AI chat app ("add a login screen", "fix this bug"). It clones a real GitHub repo
into an isolated sandbox, edits and runs the code, streams every step back, and
shows a diff that is committed and pushed only after you approve it. A separate
chat tab handles plain, repo-free conversation.

BYOK: you bring your own model provider key and GitHub PAT. Nothing is bundled,
and the service never meters or bills inference.

## Layout

| Path | What it is |
|---|---|
| `backend/` | Python 3.12+ / FastAPI service: auth, encrypted BYOK credentials, model routing (LiteLLM), sandboxes (E2B, Docker, or local), the agent loop, SSE streaming, approval-gated commits. Start with [`backend/README.md`](backend/README.md). |
| `lib/`, `android/`, `ios/`, `web/`, … | Flutter mobile client. The backend is the source of truth for behavior. |
| `tool/agent_smoke.dart` | Drives the real client code against a live backend, headless. |
| `plans/` | Phase plans. |

## Quick start

Backend, fully offline (no keys, no Docker): follow
[`backend/README.md`](backend/README.md#quick-start-offline-demo-5-min).

Flutter client, from the repo root:

```bash
flutter pub get
flutter run       # debug: http://127.0.0.1:8000 by default (Android emulator: http://10.0.2.2:8000)
flutter test
flutter analyze
```

Release builds have no localhost fallback, so set the backend URL at build time:

```bash
flutter build apk --dart-define=BACKEND_URL=https://your-backend.example.com
```

Attaching files from the Code tab uses the photo library, the camera, or the
system file picker. iOS declares the two usage descriptions this needs in
`ios/Runner/Info.plist`; Android needs no permission entries, because
`image_picker` goes through system intents there.
