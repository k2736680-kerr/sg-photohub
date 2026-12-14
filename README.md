# SG PhotoHub · 智能眼镜拍照样张管理系统

按 PhotoHub 原型实现：**样张管理** + **报告管理**（深色壳，对齐 AI PhotoComparer 视觉），数据落 SQLite / 本地文件。对比任务仍可由 PhotoComparer 推送。

## 能力

- 样张库：宫格 / 列表、筛选排序、详情抽屉、参数编辑、批量改、导入（文件/文件夹）
- 报告库：对比任务卡片 / 列表、PDF 导入与预览入口、与样张双向跳转
- 用户权限 / ERP：界面演示（本地身份切换），ERP 不真连
- 任务详情对比台：`/tasks/{task_key}`（同步缩放，沿用原能力）

## 存储（`data/`）

| 内容 | 路径 |
|------|------|
| 任务 / 样张元数据 | `data/board.db` |
| 原图 | `data/uploads/` |
| 缩略图 | `data/thumbs/` |
| 导入的 PDF | `data/reports/` |

## 启动

```bash
./run.sh
```

打开 http://127.0.0.1:8000

## PhotoComparer 对接

`POST /api/comparisons`；脚本见 `static/pc-board-push.js`，说明见 `docs/对接PhotoComparer上传.md`。

## 登录与权限

- 未登录一律跳 `/login`。不开放注册，账号只能由管理员在右上角「用户权限设置」添加。
- 两种角色：管理员（导入、修改、删除、管理账号）和只读成员（查看、下载）。至少保留一个可用管理员。
- 重置 `admin` 密码：启动时设 `PHOTOHUB_ADMIN_PASSWORD=新密码`。
- PhotoComparer 推送接口（`POST /api/comparisons`、`/api/reports/upload`、`/api/tasks/{id}/pdf`）不需要登录，脚本不用改。
- `nginx.conf`：nginx 转发到 8000，放开 2GB 上传。

## 大 PDF 预览

预览走按页栅格化副本 `*.preview.pdf`（大文件如 505MB → 约 4MB），卡片用首页封面图。下载仍给原件。
勿用 `rewrite_images`：对比报告里 Pattern 贴图会被拆坏，浏览器预览会花屏。
