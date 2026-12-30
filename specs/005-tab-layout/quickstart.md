# 本机复核
1. 参照 [README](../../README.md) 配置依赖。首次执行 `npm ci`、`npm run setup:omr`、`npm run setup:ai`。先检查 5173 / 5174，尚未启动时执行 `npm run dev`。
2. 检查[健康状态](http://127.0.0.1:5174/api/health)的 ready、aiReady。在[随弦](http://127.0.0.1:5173/)上传有权使用的完整谱行，解析并打开，查看弦品。已缓存旧谱需要重新解析。先核对原件，间隔未确认的列不要当作等长音符。
3. 执行 `npm test`、`PATH="$PWD/.tools/score-ai/venv/bin:$PATH" SUIXIAN_OMR_INTEGRATION=1 npm run test:omr`、`npm run build` 和 `npm run check:docs`。
4. 本机在项目根目录执行 `python3 -B specs/005-tab-layout/verify.py`，逐项核对 001–005 的来源清单、版本与图片哈希、浏览器请求、结果和 CSV。不要使用 -O。脚本不会联网，也不会重新运行识别器。使用 --write 可根据冻结输出重建 CSV。
5. `.omr-cache/005-tab-layout/` 为本机证据目录。单独克隆仓库缺少原始资料，无法独立复跑。公开明细只含统计、链接、审核状态与摘要，不含谱面或乐曲序列。
6. 复跑样例，在证据目录中运行 `python3 -B bench/evaluate.py v5 setT --build v5`，会复用已完成行并检查版本。重新执行真实 HTTP 联调时使用 `python3 -B live-v5/verify.py --frozen`，会更新本机联调记录。请先另存原记录。
7. `base` 为本轮开始时的 004 服务和前端。按时间先后，五次本机快照命名为 `release`、`final`、`ship`、`v4`、`v5`。这些目录名不表示已发布或已部署。最新运行版本是 v5。
