#!/usr/bin/env python
"""
启动开发服务器
使用方法: python run.py
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        timeout_keep_alive=600  # 10分钟，支持大文件上传
    )
