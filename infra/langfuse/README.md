# 本地评测追踪

Windows Docker Desktop 环境中，先从项目根目录运行主服务，再执行以下命令。

```powershell
./scripts/start-tracing.ps1
./scripts/eval.ps1 -Only A04 -Trace
```

首次运行在本目录生成独立的 `.env`。登录 [Langfuse](http://127.0.0.1:3000) 使用其中的 LANGFUSE_INIT_USER_EMAIL 和 LANGFUSE_INIT_USER_PASSWORD。请和数据库卷一起妥善保存，禁止公开。运行端通过 host.docker.internal 访问本机，未启用时评测独立运行。

Compose 项目 omda-langfuse 使用独立 PostgreSQL 和 Langfuse 2。记录评测、诊断及工具跨度，不发送原始报告或工位数据。可用工作台 Trace ID 在项目内核对。连接失败时追踪降级，评测继续。

从根目录停止追踪并保留数据。

```powershell
docker compose --project-directory infra/langfuse --env-file infra/langfuse/.env -f infra/langfuse/compose.yaml down
```
