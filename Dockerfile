# Claude GUI 的 Docker 映像檔 (Linux 容器)
#   docker compose up -d --build        # 建置並啟動，開 http://127.0.0.1:4041/
# 注意：容器裡是 Linux —— Shell 模式用 bash、指令在容器裡執行，看不到 Windows 主機的程式 (ipconfig、Word…)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    LANG=C.UTF-8 \
    TZ=Asia/Taipei

# claude 與 agents 常用的工具：curl/git/bash、ps/kill (停止指令用)、時區資料
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git bash procps tzdata \
 && rm -rf /var/lib/apt/lists/*

# 用一般使用者執行：Claude Code 不允許 root 使用 bypassPermissions 權限模式
RUN useradd -m -u 1000 -s /bin/bash app
USER app
ENV HOME=/home/app \
    PATH=/home/app/.local/bin:$PATH

# 安裝 Claude Code (官方原生安裝程式，裝到 ~/.local/bin/claude)
RUN curl -fsSL https://claude.ai/install.sh | bash \
 && claude --version

WORKDIR /app
COPY --chown=app:app server.py providers.py openai_codex.py runs.py remote.py qr.py agents.json ./
COPY --chown=app:app static ./static
COPY --chown=app:app tools ./tools
# history/、uploads/、~/.claude 會由 docker-compose 掛載成 volume，這裡先建立好 (權限屬於 app)
RUN mkdir -p /app/history /app/uploads /home/app/.claude /workspace

EXPOSE 4041
# 容器內必須綁 0.0.0.0 才連得到；對外只開放到主機的 127.0.0.1 (見 docker-compose.yml)
CMD ["python", "server.py", "--host", "0.0.0.0", "--port", "4041", "--cwd", "/workspace"]
