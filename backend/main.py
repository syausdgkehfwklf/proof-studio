import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import errors
from pydantic import Field, SecretStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import course_api, db, library, models, official
from .collaboration import ID, AgentSpec, Name, Strict, Task, Text, run
from .materials import api as materials_api
from .proof import registry as proof_registry
from .pretest import registry as pretest_registry
from .proof.contracts import AGENT as PROOF_AGENT


def uid():
    return uuid.uuid4().hex


def provision():
    db.init()
    db.secret("console.key")
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO models (id,name,provider,model,temperature,max_tokens)
                     VALUES('qwen','通义千问 · 本地','local',%s,0,128) ON CONFLICT(id) DO NOTHING""",
            (models.LOCAL,),
        )
        official.provision(conn)
        for key, name, desc, prompt, kb, delegates in [
            (
                "lookup",
                "检索测试员",
                "查找课程出处",
                "你是检索测试员。引用给出的课程资料，用一句中文回答问题。",
                True,
                [],
            ),
            (
                "relay",
                "请求测试员",
                "发起与汇总请求",
                "你是通信测试员。提取协作结果中的关键信息，简短回复用户。",
                False,
                ["lookup"],
            ),
        ]:
            mode = "quote" if kb else "forward"
            conn.execute(
                """INSERT INTO agents(id,name,capability,prompt,kb,delegates,model_id,output_mode)
                         VALUES (%s,%s,%s,%s,%s,%s,'qwen',%s) ON CONFLICT(id) DO NOTHING""",
                (key, name, desc, prompt, kb, delegates, mode),
            )
        conn.execute("""INSERT INTO agent_history(agent_id,revision,config)
                       SELECT a.id,a.revision,to_jsonb(a) FROM agents a ON CONFLICT DO NOTHING""")
        proof_registry.register(conn)
        conn.execute("""UPDATE tasks SET status='failed',error='服务重启时任务尚未完成',finished=now(),
                        next_action='review' WHERE status='running'""")


@asynccontextmanager
async def lifespan(app):
    provision()
    yield


app = FastAPI(
    title="知序 · 智能体平台",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def guard(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).hostname not in ("localhost", "127.0.0.1"):
        return JSONResponse({"detail": "不允许跨站调用"}, 403)
    limit = 64 if request.url.path == "/api/materials" else 16
    if int(request.headers.get("content-length") or 0) > (limit + 1) * 1024 * 1024:
        return JSONResponse(
            {"detail": f"请求过大，请选择不超过 {limit} MB 的资料"}, 413
        )
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {
            "detail": "参数格式错误，请检查 "
            + "、".join(
                str(e["loc"][-1])
                if e["loc"] and e["type"] != "extra_forbidden"
                else "字段"
                for e in exc.errors()[:3]
            )
        },
        422,
    )


@app.exception_handler(errors.UniqueViolation)
async def duplicate(request, exc):
    return JSONResponse({"detail": "名称重复，请更换名称或选择更新原资料"}, 409)


@app.exception_handler(errors.ForeignKeyViolation)
async def missing(request, exc):
    return JSONResponse({"detail": "关联记录不存在或仍被使用"}, 409)


def admin(request: Request):
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer ") or not db.authorized(header[7:]):
        raise HTTPException(401, "请使用本机开发者凭据进入工作台")


api = APIRouter(prefix="/api", dependencies=[Depends(admin)])
api.include_router(course_api.router)
api.include_router(materials_api.router)


@app.get("/api/health")
def health():
    return db.one("""SELECT 'teaching-agents' AS service, 'ok' AS status,current_setting('server_version') AS postgres,
                   extversion AS vector FROM pg_extension WHERE extname='vector'""")


class ModelSpec(Strict):
    name: Name
    provider: Literal["local", "compatible"]
    endpoint: str = Field(default="", max_length=360)
    model: Name
    key: str = Field(default="", max_length=4096, repr=False)
    clear_key: bool = False
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=256, ge=1, le=4096)
    fallback: ID | None = None


class Question(Strict):
    input: Text


class OfficialSettings(Strict):
    key: SecretStr = Field(default=SecretStr(""), max_length=4096)
    clear_key: bool = False
    thinking: bool
    temperature: float = Field(ge=0, le=2)
    max_tokens: int = Field(ge=256, le=16384)


@api.put("/models/{key}/official")
def configure_official(key: ID, spec: OfficialSettings):
    if key not in official.PROFILES:
        raise HTTPException(404, "官方配置不存在")
    raw = spec.key.get_secret_value().strip()
    if spec.clear_key and raw:
        raise HTTPException(422, "更换和清除密钥请分开操作")
    encrypted = None
    if raw:
        official.check_key(raw, key)
        encrypted = models.cipher().encrypt(raw.encode()).decode()
    replace = bool(raw) or spec.clear_key
    row = db.one(
        """UPDATE models SET temperature=%s,max_tokens=%s,thinking=%s,
                 key_cipher=CASE WHEN %s THEN %s ELSE key_cipher END,
                 last_probe_id=CASE WHEN %s THEN NULL ELSE last_probe_id END
            WHERE id=%s RETURNING id,key_cipher IS NOT NULL AS has_key""",
        (
            spec.temperature,
            spec.max_tokens,
            spec.thinking,
            replace,
            encrypted,
            replace,
            key,
        ),
    )
    if not row:
        raise HTTPException(404, "官方配置不存在")
    return row


@api.post("/models")
def create_model(spec: ModelSpec):
    return save_model(spec, "")


@api.put("/models/{key}")
def save_model(spec: ModelSpec, key: ID):
    if key == pretest_registry.STUB or spec.fallback == pretest_registry.STUB:
        raise HTTPException(403, "前测模拟配置不提供模型服务")
    if key in official.PROFILES:
        raise HTTPException(422, "官方配置的接入平台、服务地址和模型标识不可更改")
    if spec.provider == "compatible":
        models.validate_endpoint(spec.endpoint, spec.model)
        official.check_key(spec.key)
    elif spec.model != models.LOCAL or spec.endpoint or spec.key:
        raise HTTPException(422, "本机只配置了 Qwen2.5-0.5B-Instruct")
    original = db.one("SELECT * FROM models WHERE id=%s", (key,)) if key else None
    if key and not original:
        raise HTTPException(404, "配置不存在")
    if key and key == spec.fallback:
        raise HTTPException(422, "备用模型不能指向自身")
    encrypted = None
    if spec.key:
        encrypted = models.cipher().encrypt(spec.key.encode()).decode()
    elif original and not spec.clear_key and original["endpoint"] == spec.endpoint:
        encrypted = original["key_cipher"]
    key = key or uid()
    db.one(
        """INSERT INTO models(id,name,provider,endpoint,model,key_cipher,temperature,max_tokens,fallback)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET
               name=excluded.name,provider=excluded.provider,endpoint=excluded.endpoint,model=excluded.model,
               key_cipher=excluded.key_cipher,temperature=excluded.temperature,max_tokens=excluded.max_tokens,
               fallback=excluded.fallback RETURNING id""",
        (
            key,
            spec.name,
            spec.provider,
            spec.endpoint,
            spec.model,
            encrypted,
            spec.temperature,
            spec.max_tokens,
            spec.fallback,
        ),
    )
    return {"id": key}


@api.post("/models/{key}/test")
def test_connection(key: ID, q: Question):
    return {"answer": models.invoke(key, "你是简明的中文助手。", q.input, probe=True)}


@api.post("/agents")
def create_agent(spec: AgentSpec):
    return save_agent(spec, "")


@api.put("/agents/{key}")
def save_agent(spec: AgentSpec, key: ID):
    pretest_registry.guard_update(key, spec)
    if spec.output_mode == "quote" and not spec.kb:
        raise HTTPException(422, "原文摘录模式需要关联课程知识库")
    with db.connect() as conn:
        previous = (
            conn.execute(
                "SELECT delegates FROM agents WHERE id=%s FOR UPDATE", (key,)
            ).fetchone()
            if key
            else None
        )
        if key and not previous:
            raise HTTPException(404, "角色不存在")
        proof_registry.guard_update(key, previous, spec)
        if key in spec.delegates or len(set(spec.delegates)) != len(spec.delegates):
            raise HTTPException(422, "协作对象不能重复或为自身")
        if spec.delegates and len(
            conn.execute(
                "SELECT id FROM agents WHERE id=ANY(%s)", (spec.delegates,)
            ).fetchall()
        ) != len(spec.delegates):
            raise HTTPException(422, "协作对象不存在")
        key = key or uid()
        conn.execute(
            """INSERT INTO agents(id,name,prompt,model_id,capability,kb,memory,delegates,enabled,output_mode)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                     ON CONFLICT(id) DO UPDATE SET name=excluded.name,prompt=excluded.prompt,
                     model_id=excluded.model_id,capability=excluded.capability,kb=excluded.kb,
                     memory=excluded.memory,delegates=excluded.delegates,enabled=excluded.enabled,
                     output_mode=excluded.output_mode,revision=agents.revision+1""",
            (
                key,
                spec.name,
                spec.prompt,
                spec.model_id,
                spec.capability,
                spec.kb,
                spec.memory,
                spec.delegates,
                spec.enabled,
                spec.output_mode,
            ),
        )
        proof_registry.record_version(conn, key)
    return {"id": key}


@api.get("/agents/{key}/versions")
def versions(key: ID):
    return db.all_rows(
        "SELECT * FROM agent_history WHERE agent_id=%s ORDER BY revision DESC", (key,)
    )


@api.post("/tasks")
def execute(task: Task):
    return run(task)


@api.get("/tasks/{key}")
def trace(key: ID):
    return db.all_rows(
        """WITH RECURSIVE chain AS (SELECT * FROM tasks WHERE task_id=%s
                       UNION ALL SELECT c.* FROM tasks c JOIN chain p ON c.parent_task_id=p.task_id)
                       SELECT * FROM chain WHERE receiver<>%s ORDER BY created""",
        (key, PROOF_AGENT),
    )


@api.post("/search")
def search(q: Question):
    hits = library.search(q.input)
    return {"hits": hits, "message": "" if hits else "未找到可靠的课程依据"}


@api.post("/sources")
def ingest(
    file: UploadFile,
    title: str = Form(""),
    first: int = Form(1, ge=1, le=9999),
    replace: str = Form(""),
):
    data = file.file.read(16 * 1024 * 1024 + 1)
    if len(data) > 16 * 1024 * 1024:
        raise HTTPException(413, "文件不能超过 16 MB")
    try:
        pages = library.pages(file.filename or "", data)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - file parsers must not leak internal errors to the client
        raise HTTPException(
            422, "无法读取资料，请检查文件格式、大小或加密状态"
        ) from None
    return library.ingest(
        title or Path(file.filename or "").stem, pages, first, replace
    )


@api.get("/sources/{key}")
def inspect_source(key: ID):
    return db.all_rows(
        "SELECT page,part,body FROM chunks WHERE source=%s ORDER BY part", (key,)
    )


@api.delete("/sources/{key}")
def remove_source(key: ID):
    if not db.one("DELETE FROM sources WHERE id=%s RETURNING id", (key,)):
        raise HTTPException(404, "资料不存在")
    return {"id": key}


class Course(Strict):
    title: Name


class Learner(Strict):
    alias: Name
    course_id: ID


class Evaluation(Strict):
    task_id: ID
    score: float = Field(ge=0, le=100)
    feedback: Text


@api.post("/courses")
def course(item: Course):
    return db.one(
        "INSERT INTO courses(id,title) VALUES(%s,%s) RETURNING *", (uid(), item.title)
    )


@api.post("/students")
def student(item: Learner):
    token = secrets.token_urlsafe(32)
    row = db.one(
        """INSERT INTO students(id,alias,course_id,token_hash) VALUES (%s,%s,%s,%s)
                  RETURNING id,alias,course_id""",
        (uid(), item.alias, item.course_id, db.fingerprint(token)),
    )
    return dict(row, access_token=token)


def records(student_id):
    return {
        "interactions": db.all_rows(
            """SELECT task_id,question,answer,created FROM interactions
                    WHERE student_id=%s ORDER BY created DESC""",
            (student_id,),
        ),
        "evaluations": db.all_rows(
            """SELECT task_id,score,feedback,created FROM evaluations
                    WHERE student_id=%s ORDER BY created DESC""",
            (student_id,),
        ),
    }


@app.get("/api/student/{student_id}/records")
def learner_records(request: Request, student_id: ID):
    token = request.headers.get("authorization", "")
    if not token.startswith("Bearer ") or not db.one(
        "SELECT id FROM students WHERE id=%s AND token_hash=%s",
        (student_id, db.fingerprint(token[7:])),
    ):
        raise HTTPException(403, "无权访问该记录")
    return records(student_id)


@api.get("/students/{student_id}/records")
def admin_records(student_id: ID):
    return records(student_id)


@api.post("/evaluations")
def evaluate(item: Evaluation):
    task = db.one(
        """SELECT student_id FROM tasks WHERE task_id=%s AND parent_task_id IS NULL
                   AND status='done' AND student_id IS NOT NULL""",
        (item.task_id,),
    )
    if not task:
        raise HTTPException(422, "评价需关联已完成且指定学生的主任务")
    result = db.one(
        """INSERT INTO evaluations(task_id,student_id,score,feedback)
                    VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *""",
        (item.task_id, task["student_id"], item.score, item.feedback),
    )
    if result:
        return result
    prior = db.one("SELECT * FROM evaluations WHERE task_id=%s", (item.task_id,))
    if float(prior["score"]) != item.score or prior["feedback"] != item.feedback:
        raise HTTPException(409, "此任务已有不同评价，不会覆盖")
    return prior


@api.get("/state")
def state():
    queries = {
        "models": """SELECT m.id,m.name,m.provider,m.endpoint,m.model,m.temperature,m.max_tokens,
                    m.fallback,m.thinking,m.key_cipher IS NOT NULL AS has_key,
                    c.status AS probe_status,c.created AS probed_at,c.duration_ms AS probe_ms,
                    c.tokens AS probe_tokens
                    FROM models m LEFT JOIN model_calls c ON c.id=m.last_probe_id
                    ORDER BY m.created,m.id DESC""",
        "agents": "SELECT * FROM agents ORDER BY created,id",
        "sources": """SELECT s.*,count(c.part) AS chunks,count(DISTINCT c.page) AS pages
                     FROM sources s JOIN chunks c ON c.source=s.id GROUP BY s.id ORDER BY s.updated DESC""",
        "tasks": """SELECT t.*,e.score FROM tasks t LEFT JOIN evaluations e USING(task_id)
                   WHERE parent_task_id IS NULL AND receiver<>'Math_Proof_Agent'
                   ORDER BY t.created DESC LIMIT 80""",
        "calls": """SELECT c.*, m.name FROM model_calls c JOIN models m ON m.id=c.model_id
                   ORDER BY c.id DESC LIMIT 60""",
        "courses": "SELECT * FROM courses ORDER BY created",
        "students": "SELECT id,alias,course_id FROM students ORDER BY created",
    }
    with db.connect() as c:
        result = {k: c.execute(q).fetchall() for k, q in queries.items()}
        result["stats"] = c.execute("""SELECT (SELECT count(*) FROM tasks) tasks,
              (SELECT count(*) FROM interactions) interactions,(SELECT count(*) FROM evaluations) evaluations,
              (SELECT count(*) FROM model_calls) calls,(SELECT count(*) FROM chunks) chunks,
              (SELECT count(*) FROM kb_entries WHERE version IN (
               SELECT max(id) FROM kb_versions WHERE state <> 'withdrawn' GROUP BY course,material
              )) AS knowledge""").fetchone()
    return result


app.include_router(api)
app.mount(
    "/",
    StaticFiles(directory=db.ROOT / "frontend" / "dist", html=True, check_dir=False),
)
