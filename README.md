# 知模实验室

数学建模与数据分析学习平台。包含完整前后端源码、内置示例数据、语义检索模型、浏览器推理运行时和语音模型。

## 环境

- Python 3.11 或更高版本
- Node.js 22.18 及以上的 22.x，或 24.12 及以上版本

## 首次安装

在解压后的 project1 目录执行：

```powershell
python -m venv .local\.venv
.\.local\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm install
cd ..
```

不要使用系统 Python 直接执行 `pip install`，否则依赖会装到全局环境。这里直接调用包内虚拟环境的解释器，不依赖终端是否激活成功。

`requirements.txt` 和 `frontend/package.json` 是依赖清单。

如果直连 PyPI 较慢，可以直接使用国内镜像：

```powershell
.\.local\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

运行所需模型已经随包提供，无需额外下载：

- `frontend/public/models/Xenova/bge-small-zh-v1.5/`
- `frontend/public/ort/`
- `data/models/sensevoice/`

首次安装 Python/npm 依赖仍需按环境要求执行；模型本身不需要联网。

正常安装不会在包根目录留下临时目录。若 Windows 上因文件锁或安装中断出现 `pip-build-tracker-*`、`pip-ephem-wheel-cache-*`、`pip-install-*`，可以直接删除。

## 启动

终端一：

```powershell
.\.local\.venv\Scripts\python.exe backend\app.py
```

终端二：

```powershell
cd frontend
npm run dev
```

打开：

- 页面：<http://127.0.0.1:18932/>
- 后端健康检查：<http://127.0.0.1:18931/api/health>
- 前端代理检查：<http://127.0.0.1:18932/api/health>

## 目录

```text
backend/       Flask 接口、实验引擎、对话和笔记后端
frontend/      Vue 前端、锁文件和静态模型资源
data/          内置示例 CSV 和语音模型
../报告/       技术报告与作品介绍
```

运行数据、日志和本地环境会写入 `.local/`，首次启动自动创建；不要把 `.local/` 当作源码交付。

## 说明

- 语音模型已经包含，可直接使用语音输入。
- 语义检索模型和 ORT 运行时已经包含。


### 本地笔记 PDF

默认启动前后端后即可导出笔记。Windows 优先使用已安装的 Edge。没有 Edge 时，在首次安装依赖后运行 `.\.local\.venv\Scripts\python.exe -m playwright install chromium`。其他系统请用对应的虚拟环境解释器执行同一条安装命令。使用自定义前端端口时，`FOREST_FRONTEND_ORIGIN` 应指向实际的本机前端地址。
