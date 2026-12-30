# 本机复核
项目根目录执行。先检查 5173 与 5174，健康实例可直接复用。首次安装见[交接](../../docs/handoff.md)。

```sh
curl -fsS http://127.0.0.1:5174/api/health
npm test
PATH="$PWD/.tools/score-ai/venv/bin:$PATH" SUIXIAN_OMR_INTEGRATION=1 npm run test:omr
npm run build
npm run check:docs
python3 -B specs/006-poly-rhythm/verify.py
```

缺服务时执行 `npm run dev`。[入口](http://127.0.0.1:5173/)上传清晰的五六线混排谱。重新解析之前存过的谱子，在「查看弦品」核对读数，间隔缺失或可疑时保留原件。

## 证据
- [verify.py](verify.py) 调用 005 的打分函数复算 [CSV](comparison.csv) 全部 607 行。默认只读，检查旧版、首版、最终版快照与标注哈希、图像、请求、响应、真实浏览器显示和 HTTP 联调。原始证据在本机 Git 忽略的 `.omr-cache/001-*` 至 `.omr-cache/006-poly-rhythm/`。只有代码和 CSV 的副本不能重新跑图。
- base 为 005/v5，release 为第一次冻结，final 为第二次冻结。历史 171 张和首批 24 张各有三条记录，另 11 张只跑 base 与 final。三个构建和六批标注的 SHA-256 在复核脚本 FROZEN 中。
- 过滤 split=blind 对比最终 9 张独立双声部。blind-extra 是共用符干。first 是 18 张首轮新站双声部，first-extra 是 3 张同节奏对照，related 是 3 张历史同站，diagnostic 是上轮 T、U。historical 为此前 161 张。各组互斥。
- columns 是目标起音数，hit 是顺序匹配完整弦品列数，interval_hit 是原位间隔命中，strict_joint 为严格联合。rhythm_returned 是输出间隔数。timed_exact 表示整张图两项均对。pause_targets 仅统计旧批次专项复核过的共同静默。
- 主表用目标列数作分母。若列数不同，严格间隔计零，不能笼统用已返回间隔数减命中数推算一般错拍数。新组 AA04 虽列数不同但也没有间隔输出。
- 浏览器 Chromium 148.0.7778.96。缓存中 bench/evaluate.py、bench/second.py 调用本机真实引擎，regression*/replay.py 回放已存 POST，live*/verify.py 使用实际 Vite 和 HTTP。两个阶段结果分别保留。原始回复记录不进入应用构建。
