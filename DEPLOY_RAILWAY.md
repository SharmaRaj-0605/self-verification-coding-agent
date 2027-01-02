# Deploy Veriforge on Railway

Railway runs Veriforge as one public service. The API is public; agent, indexing, verification and evaluation run privately inside the same container so they can share the project workspace. Railway does not provide the host Docker socket, so verification runs inside the Railway container instead of a separate nested Docker sandbox. Keep login protection enabled and only use projects you trust.

## Steps

1. Push this folder to a GitHub repository. Do not commit `.env`.
2. In Railway, create a project and choose **Deploy from GitHub repo**.
3. Railway detects `railway.toml` and builds `Dockerfile.railway`.
4. Add a Railway volume mounted at `/data/veriforge` so projects and state survive redeploys.
5. Add variables:
   - `GEMINI_API_KEY` = your free Gemini key
   - `VERIFORGE_USERNAME` = a username you choose
   - `VERIFORGE_PASSWORD` = a long password you choose
6. In service settings, generate a public domain.
7. Open the domain and log in with the username/password above.

Optional variables: `LLM_STRONG_MODEL`, `LLM_BASE_URL`, `MAX_REPAIR_ATTEMPTS`, `MAX_PROJECT_MB`. Without Redis/PostgreSQL add-ons, tasks run synchronously via the in-container agent and state is kept in a JSON file on the volume; add `DATABASE_URL`/`REDIS_URL` variables pointing at Railway Postgres/Redis to use them.

Railway is usage-based and may require a paid plan/credits after trial. Set a spending limit in Railway before leaving it running.
