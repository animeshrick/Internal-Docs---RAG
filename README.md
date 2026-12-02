# Internal Docs RAG

A question-answering assistant over internal HR documents, plus the HR services
(leave, payroll, people) that the assistant calls as tools.

Word documents in `data/raw/` are parsed into labelled blocks, chunked along their
own headings, embedded, and stored in Supabase with pgvector. A question is embedded
the same way and answered from a hybrid keyword + vector search over those chunks.

## Layout

```
app/
  main.py                FastAPI app: routes, dependencies, error handlers
  api/
    requests.py          the shape of what a client sends (one model per body)
    responses.py         the shape of what the API sends back (every response_model)
    limits.py            input size caps shared by the models and the handlers
  core/
    paths.py             PROJECT_ROOT and the data paths, in one place
    config.py            .env loading and get_required_setting()
    logs.py              write_log(): the log files in data/logs
    supabase.py          the generic PostgREST client every store shares
  rag/
    ingest/
      parsing.py         .docx -> ordered, labelled blocks + document metadata
      chunking.py        blocks -> chunks, split along headings, tables kept whole
      embeddings.py      chunk text -> 384-dim vectors (Supabase gte-small)
      index.py           upsert vectors into Supabase, skipping unchanged chunks
    answer/
      retriever.py       question -> the chunks most likely to answer it
      llm.py             chunks + question -> written answer
      assistant.py       chat entry point: picks between RAG and the HR tools
    eval/
      evaluation.py      scores retrieval against eval/questions.json
  hr/
    leave/               service.py (rules) + store.py (database)
    payroll/             service.py (who may see what) + store.py
    people/              service.py (visibility, profile text) + store.py
    employees/           store.py for the employee and employee_auth tables
  identity/auth.py       logins, passwords, JWTs, roles
  chat/store.py          chat history
  files/storage.py       private files in Supabase Storage

data/raw        the source .docx files
data/parsed     chunks.jsonl, the output of the chunking step
sql/            schema and the hybrid_search function, run in order
scripts/        one-off admin commands
tests/          306 tests, no network calls
```

Each layer only talks downwards: `main.py` -> services -> stores -> `core/supabase.py`.
A `store.py` never contains a rule; a `service.py` never builds a URL.

## Running it

Everything runs as a module from the project root, so `app` is importable:

```bash
# 1. parse and chunk (writes data/parsed/chunks.jsonl)
python -m app.rag.ingest.parsing          # parse only, prints block counts and warnings
python -m app.rag.ingest.chunking         # parse + chunk + validate

# 2. embed and store (needs SUPABASE_URL and SUPABASE_SECRET_KEY in .env)
python -m app.rag.ingest.embeddings --dry-run    # shows the plan, changes nothing
python -m app.rag.ingest.embeddings

# 3. ask
python -m app.rag.answer.retriever "How many casual leaves do I get?"
python -m app.rag.answer.llm "Can I use ChatGPT for work?"

# 4. score retrieval
python -m app.rag.eval.evaluation
python -m app.rag.eval.evaluation --sweep

# the API
uvicorn app.main:app --reload

# tests
pytest tests/ -q
```

The suite includes `tests/test_static_checks.py`, which runs pyflakes over the
source. Most tests replace the store functions with fakes, so a name that is used
but never imported would otherwise stay invisible until the first real call in
production. Install it with `pip install pyflakes`; the test skips if it is missing.

Before the first embed: run the files in `sql/` in order in the Supabase SQL editor,
then deploy the embedding function with `supabase functions deploy embed --no-verify-jwt`.

## Logging

Two separate things, on purpose:

* **What the server did and what went wrong goes to files in `data/logs/`.** Every module calls
  `write_log(file_name, message, data=None, log_level=logging.INFO, exc_info=False)` from
  `app/core/logs.py`, with one of the file-name constants so a typo cannot create a stray file:

  | File | What is in it |
  | --- | --- |
  | `app.log` | What people did: employees and logins created, passwords reset, leave and corrections decided, uploads, holiday, report-number and network changes |
  | `errors.log` | Everything that went wrong, with the traceback: failed uploads and chat requests, Claude and embedding retries, WhatsApp report failures, and any unexpected error the API answered with a 500 |
  | `scheduler.log` | The WhatsApp HR report and the checkout reminder: started, sent, skipped |
  | `ingest.log` | The offline tools: parsing, embeddings, the index, the evaluation |

  Inside an `except` block, `write_log(ERROR_LOG, "what failed", log_level=logging.ERROR, exc_info=True)`
  also writes the traceback. An error nothing else catches is written by the catch-all handler in
  `app/main.py`; the website still gets the same plain `500 Internal Server Error` as before.
* **What a command-line tool prints for the person who ran it stays on `print`**: the answer, the score
  table, the chunk counts, a temporary password. So `python -m app.rag.eval.evaluation > scores.txt`
  captures the scores.

Rules for the log files:

* Never put a password, a token, an ID number or a whole request in a message.
* A file rotates at 5 MB and keeps 5 old copies (`errors.log.1` to `errors.log.5`), so it cannot fill the
  disk. This is safe for one server process, which is how the systemd service runs uvicorn.
* Writing a log never breaks the request that wrote it. If the file cannot be written (folder permissions,
  a full disk), one line goes to stderr instead, which the service shows in `journalctl -u hrms`.
* `LOG_LEVEL` in `.env` is the lowest level written (DEBUG, INFO by default, WARNING, ERROR).
* `data/logs/` is in `.gitignore`. The tests write to a temporary folder, never to `data/logs/`.

On the server the files are in `/opt/hrms/app/data/logs/`. To follow the errors as they happen:

```bash
sudo tail -f /opt/hrms/app/data/logs/errors.log
```

uvicorn's own lines (each request, a crash while starting) still go to `journalctl -u hrms`.

## Dependencies

Only what the code imports. Supabase is reached over its REST API with `requests`,
so there is no Supabase client package, and no LangChain or vector-store SDK.

| Package | Used for |
| --- | --- |
| python-docx | reading the .docx files: paragraphs, headings, tables |
| requests | every call to Supabase, the embedding function, Groq |
| fastapi + uvicorn | the API |
| pydantic | request and response models |
| python-dotenv | loading .env |
| bcrypt | password hashing |
| PyJWT | login tokens |
| pytest | the test suite |

## Deploying

`Dockerfile` builds a two-stage image: compilers in the build stage, a slim
runtime with only `app/` and a virtualenv. It runs as a non-root user and takes
its port from `PORT` (default 8080), which is what App Runner sets.

```bash
docker build -t internal-docs-rag .
docker run --rm -p 8080:8080 --env-file .env internal-docs-rag
curl localhost:8080/health
```

Dependencies come from `requirements-prod.txt`, not `requirements.txt`. The
latter is a `pip freeze` of the dev machine: it is saved as UTF-16 (pip cannot
read it), pins `starlette==1.10.0` which does not exist on PyPI, carries jupyter,
ipython, debugpy, numpy, nltk, pinecone and langchain which nothing imports, and
is missing `bcrypt` and `PyJWT`, which `app/identity/auth.py` imports at startup.

### Settings

No `.env` goes into the image; `.dockerignore` blocks it. `load_dotenv` is a
no-op when the file is absent, so the platform's environment variables are used
as they are. Required: `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `JWT_SECRET_KEY`,
`ANTHROPIC_API_KEY`. Optional: `LOG_LEVEL`, `CORS_ALLOWED_ORIGINS`, `CLAUDE_MODEL`
(defaults to `claude-haiku-5-5`, the one model this app uses for everything). Put the four secrets in AWS Secrets Manager or SSM
Parameter Store and reference them from the task definition rather than pasting
them as plain environment variables.

### On AWS

Build for the architecture the task runs on. Building on an ARM machine and
deploying to an x86 task is the most common "works locally, fails on AWS":

```bash
docker build --platform linux/amd64 -t internal-docs-rag .
```

Push to ECR, then:

- **App Runner**: port 8080, health check path `/health`. Nothing else to set.
- **ECS Fargate behind an ALB**: target group health check `/health`, container
  port 8080. The image already starts uvicorn with `--proxy-headers`, so client
  IPs and scheme survive the load balancer.

Run one container per task and scale out rather than adding uvicorn workers. The
routes are sync functions, so FastAPI already runs them in a thread pool.

Ingestion is not part of the image: `data/` is excluded. Parse, chunk and embed
from a workstation against the same Supabase project, or mount the folder and run
`python -m app.rag.ingest.embeddings` as a one-off task.
