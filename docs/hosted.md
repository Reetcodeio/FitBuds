# Hosted integration and account boundaries

Local development is the default. No external project was created for this delivery. Use a separate private integration environment for provider tests.

1. In the intended Supabase project, enable the vector extension and check the private Storage schema is available. The migration expects the extension in `extensions`. Use a server-only migration connection to apply `supabase/migrations/0001_tracker.sql` with `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f supabase/migrations/0001_tracker.sql`. The migration uses one transaction and can be reapplied.
2. Set `DATABASE_URL` to a TLS-protected PostgreSQL server connection, `SUPABASE_URL` to the project's HTTPS URL, `SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SERVICE_ROLE_KEY` server-side. Generate `FEEDBACK_SECRET` with `python -c "import secrets; print(secrets.token_urlsafe(48))"` and store it in the host secret manager. Configure `WEB_ORIGINS` for the intended preview origin. The backend reads the process environment. To use a reviewed local environment file in a POSIX shell, run `set -a; . ./.env; set +a` before starting it.
3. Use `RECOGNIZER=off` during hosted integration. `APP_ENV=development` with a database URL uses real Supabase identity and shows labelled recipe fixtures. `APP_ENV=production` hides unreviewed dishes, rejects local identities and rejects the fixture recognizer. A fresh production database therefore offers no reviewed recipes. Run `python -m scripts.seed` with a catalog-maintenance connection. Migrations and seeding are operator actions.
4. User requests validate the bearer access token with the project's Auth user endpoint. The API sets the restricted `tracker_api` role and a transaction-local owner derived from the validated token. The schema is private. RLS applies even if a handler omits an owner filter. Provision a dedicated, non-superuser server login that can assume `tracker_api`, separate from the migration/seed login. Keep the tracker schema out of exposed Data API schemas. Private Storage objects have no client policies.
5. Add the email, Google, and Apple providers in Supabase Auth. Enable email confirmation and configure the confirmation website. Google needs its client ID and client secret. Apple needs its Services ID, team/key configuration and a managed client-secret renewal. Register each provider's Supabase HTTPS callback and allow `aicalorietracker://auth/callback` in Auth redirect URLs. The native app uses the system browser and PKCE. The two public mobile settings are `EXPO_PUBLIC_SUPABASE_URL` and `EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. Test native cancellation, cold-open callback, email confirmation, provider token revocation and account deletion before inviting users. Apple token revocation needs an end-to-end provider implementation and verification for a store release.
6. Restrict traffic to HTTPS at the proxy. The API enforces upload size/type, strips metadata, caps image dimensions, and limits expensive actions per process. Run one worker for the local beta configuration. Before scaling out, add a shared rate limiter, upstream body limits, sensible timeouts, private error reporting and a restore-tested backup policy. Disable request/response body and query-string logging throughout the stack.

Later migrations are applied the same way, in order: `0002_water_additions.sql`, `0003_addons.sql`, `0004_cook_video.sql` and `0005_voice_ai.sql`. Apply 0004 and 0005 before deploying the server that uses them. `python -m scripts.test_postgres_cook` tests it on another empty database: privacy between accounts, and a dozen simultaneous requests against each limit.

The PostgreSQL test uses real PostgreSQL and pgvector with minimal local Auth-role and Storage-bucket fixtures. It executes the migration and seed twice, then validates cross-account reads, writes, deletes and cascades through the restricted role. For a disposable local PostgreSQL server with pgvector installed and an empty database, run:

```sh
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/tracker_test python -m scripts.test_postgres
```

Official setup references

- https://expo.dev/sdk/55
- https://expo.dev/changelog/sdk-55
- https://supabase.com/docs/guides/auth/quickstarts/react-native
- https://supabase.com/docs/guides/auth/native-mobile-deep-linking
- https://supabase.com/docs/guides/auth/social-sign-in/auth-google
- https://supabase.com/docs/guides/auth/social-sign-in/auth-apple
- https://supabase.com/docs/guides/database/postgres/row-level-security
- https://fastapi.tiangolo.com/release-notes/
- https://onnxruntime.ai/docs/get-started/with-python.html
