# 本机复核
- 先检查 5173、5174。首次按 README 安装引擎，正常使用 npm run dev。健康接口 /api/health 的 ready、aiReady 均应为 true。
- 运行 npm test、npm run build、npm run check:docs。macOS 在项目根目录执行以下命令可启用 OpenCV 全套和实际识谱引擎。
```sh
PATH="$PWD/.tools/score-ai/venv/bin:$PATH" SUIXIAN_OMR_INTEGRATION=1 npm run test:omr
python3 specs/002-guitar-tab/verify.py
```
- verify.py 使用本机 Git 忽略的 .omr-cache/002-guitar-tab/，按文件和请求摘要复算列与技法，校验已交付 CSV。不触发识别。加 --export 可重新导出 CSV。
- browser/verify.py 使用 Playwright 跑桌面及窄屏，要求本机服务已启动。记录保存在同目录。
- 清单、三轮独立结果、开发输入回归和局限详见[测试报告](results.md)。
