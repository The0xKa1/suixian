# 运行与复查
[本机随弦](http://127.0.0.1:5173/) 与 [服务状态](http://127.0.0.1:5174/api/health) 正常时直接使用。冷启动见 [README](../../README.md)。
上传有权使用的混排谱，解析后点「查看弦品」核对起音间隔。原件保留，旧谱需重新解析。未核对前保持跟随锁定。

```sh
npm test
PATH="$PWD/.tools/score-ai/venv/bin:$PATH" SUIXIAN_OMR_INTEGRATION=1 npm run test:omr
npm run build
npm run check:docs
python3 -B specs/004-align-voices/verify.py
```

## 本机证据
- 原图、标注和逐次请求保存在 Git 忽略的 `.omr-cache/004-align-voices/`。旧数据另需 001 至 003 的本机档案与 CSV。全新克隆不能独立复算外部样本。
- `base` 对应 003 终版，`current` 是 004 第一版，`release` 是工作区的 004 终版快照。命名仅用于本机评测，没有上线。
- `bench` 存新图浏览器结果，`regression` 与 `regression-release` 存旧上传请求在两版服务中的响应。浏览器以 1440 像素桌面窗口上传并调用本机识别函数。
- `live-release/verify.py --frozen` 另经实际 5173 和 5174 验证桌面与 390 宽触屏仿真，覆盖 6 张旧例。结果见 `live-release/summary.json`。
- 默认复算检查清单哈希、图像、请求、回复、前端展示和 CSV 一致性。不要用 Python 的 -O 模式。加 `--write` 才会重写 CSV。
- 贡献者可用 `PYTHONPATH=server .tools/score-ai/venv/bin/python -B -m unittest test_tab_voices` 单独验证几何与时序，不依赖外部谱图。
