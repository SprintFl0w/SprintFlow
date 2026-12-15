# SprintFlow Backend

Litestar (Python 3.12) + Advanced Alchemy + PostgreSQL (pgvector) + Valkey.

## Setup

```bash
cp .env.example .env        # adjust DATABASE_URL, REDIS_URL, SECRET_KEY
uv sync
uv run app database upgrade # create/migrate schema
uv run app run --host 0.0.0.0 --port 8000
```

The full stack (postgres, valkey, mailpit, storage) ships in the root
`docker-compose.yml`. See the repository README for the complete guide.
