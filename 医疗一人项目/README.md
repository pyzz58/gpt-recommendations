# 医疗一人项目

> **本目录已迁移（2026-12-18）** 医疗一人项目已转入独立私有仓库。本目录和 PR #81 仅保留历史实现及验收记录，不再接收该项目的新开发。

> **迁移时的研究规则** 仅接收发起人明确指定的研究方向。无方向时不发起检索、研究模型调用或派工。定时跟进只限已授权的同一任务。示例、历史路线和模拟输入均不构成立项或对外授权。
>
> 本目录保留迁移时的需求与实现。公司战略由发起人确认的公司战略基线管理。应用的早期文档不再作为公司战略或自动选题依据。迁移前的进展以 [PR #81](https://github.com/pyzz58/gpt-recommendations/pull/81) 对应提交及测试为准。

思想与用户决定：[最高思想](最高思想.md)。

软件设计、开发顺序及验收：[技术路线与实施路径](技术路线与实施路径.md)。

逐项追踪：[需求映射](traceability/manifest.json)。

本文件只作入口。思想维护规则见《最高思想》第14节，技术同步操作见技术主文件TR-02、TR-22。当前W01—W20基础已实现，W21 mock/local双项目端到端已验收，科学反馈回流与A02首席整合已通过独立合成回归，W23本地部署/运维包已实现；W22来源检索已完成一次受控PubMed live验收，`deepseek-flash`模型完成一次受控live尝试但JSON验收失败，真实邮箱仍未连接；整体live/现实AT仍未VERIFIED。W23提供统一`doctor/bootstrap/start/status/smoke/stop`入口、同一仓库外配置源、数据库/存储/队列/worker健康状态和恢复边界；Compose已静态结构化但本机无Docker。W17规则审计仍不是真人专家或非mock独立Agent审查；W24仍为PREPARED且没有现实联系或执行。准确状态见[W19接手说明](docs/w19-handoff.md)、[W20可靠性报告](docs/w20-reliability-report.md)、[W21验收报告](docs/w21-end-to-end-report.md)、[科学反馈交接](docs/scientific-feedback-handoff.md)、[W22适配交接](docs/w22-handoff.md)、[W22 PubMed live验收](docs/w22-pubmed-live-acceptance.md)、[W22模型live验收尝试](docs/w22-model-live-acceptance.md)与[W23接手说明](docs/w23-handoff.md)。完成证据与源码提交绑定在`traceability/acceptance-records.json`。

