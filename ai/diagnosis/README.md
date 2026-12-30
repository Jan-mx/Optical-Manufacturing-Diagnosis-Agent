# AI Diagnosis Service

Python 3.11 FastAPI 服务骨架。当前仅提供 `/health`，契约测试校验根目录 `contracts/` 中的共享事件样例。

```powershell
uv sync
uv run pytest
uv run uvicorn diagnosis_service.main:app --host 127.0.0.1 --port 8080
```
