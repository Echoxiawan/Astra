#!/bin/bash

# 重启后端服务脚本
# 自动检测并杀死占用端口的进程，然后重新启动服务

PORT=8000
PYTHON_PATH="./.venv/bin/python"
RUN_SCRIPT="./run.py"

echo "检查端口 $PORT 是否被占用..."

# 检查端口是否被占用
lsof -i :$PORT > /dev/null
if [ $? -eq 0 ]; then
    echo "端口 $PORT 已被占用，正在查找占用进程..."
    
    # 查找占用端口的进程PID
    PID=$(lsof -t -i :$PORT)
    echo "找到占用端口的进程 PID: $PID"
    
    # 杀掉占用端口的进程
    echo "正在终止进程 $PID ..."
    kill -9 $PID
    
    # 等待进程完全终止
    sleep 2
    echo "进程已终止"
else
    echo "端口 $PORT 未被占用"
fi

# 启动服务
echo "正在启动后端服务..."
$PYTHON_PATH $RUN_SCRIPT