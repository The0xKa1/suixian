# 本机识谱任务
## 基础
- [x] T001 冻结 141f93e 及独立评估输入，核对 specs/001-local-omr/spec.md
- [x] T002 在 scripts/setup-ai.py 安装可校验的模型与隔离运行环境
## US1
- [x] T003 [P] [US1] 实现 server/tab_vision.py 的混排定位、弦品输出与拒绝策略
- [x] T004 [US1] 为 server/test_tab_vision.py 加入回归并核对旧样本
## US2
- [x] T005 [P] [US2] 在 server/ai_score.py 校验语义与转换分谱
- [x] T006 [P] [US2] 在 src/lib/import-score.ts 区分大图解码、识别与阅读
- [x] T007 [US2] 在 server/omr_service.py 和 src/App.tsx 串联审核与保护
## US3
- [x] T008 [US3] 比较盲评结果，在 specs/001-local-omr/results.md 记录条件与限制
## 交付
- [x] T009 回归与浏览器检查，更新 docs/project.md、docs/handoff.md、docs/index.md
