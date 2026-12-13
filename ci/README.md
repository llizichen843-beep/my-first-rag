# CI 工作流

`ci.yml` 是 GitHub Actions 工作流：push / PR 时在 Python 3.10 与 3.12
上运行 `python scripts/check.py`（教程代码语法检查 + 知索测试 + 知索评估，
零第三方依赖，不需要 Ollama）。

由于当前 GitHub App 集成没有 `workflows` 权限，直接写入
`.github/workflows/` 会被 GitHub 以 403 拒绝（2026-12-13 在
NEURAL-LAB 实测）。因此文件暂放在这里。启用方法（二选一）：

1. 仓库所有者在 GitHub 网页上把本文件复制到
   `.github/workflows/ci.yml`；或
2. 给 Muse 的 GitHub App 授予 workflows 权限后，由 Muse 补推。

在启用之前，本地运行 `python scripts/check.py` 效果相同。
