# 本机复核

复用健康的 [随弦](http://127.0.0.1:5173/) 和 [识谱服务](http://127.0.0.1:5174/api/health)。首次安装见 [README](../../README.md)，未运行时执行 `npm run dev`。
上传带符干和连梁的清晰练习图，点「解析并打开」后进入「查看弦品」。核对间隔、休止或未确认提示，再从谱库重开。特殊音高仍仅预览。

```sh
npm test
PATH="$PWD/.tools/score-ai/venv/bin:$PATH" SUIXIAN_OMR_INTEGRATION=1 npm run test:omr
npm run build
npm run check:docs
python3 -B specs/003-tab-rhythm/verify.py
```

- 最后一项需本机 `.omr-cache/002-guitar-tab` 和 `.omr-cache/003-tab-rhythm`，从封存的图像、预期、实际 POST、后端响应和浏览器状态复算，逐字核对 [CSV](comparison.csv)。不联网，不重新识谱。
- 仅在新增批次时用 `--write` 重写明细。没有原始缓存的环境可按 CSV 的 batch、medium、group 和 build 分组复算总数。
- 运行真实接口回归用 `python3 -B .omr-cache/003-tab-rhythm/live/verify.py`，需要本机旧样本、Python Playwright 和 Chromium。该脚本会刷新本机联调记录。
