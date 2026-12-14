# PhotoComparer → PhotoHub 同步接口

> Production entry: `http://10.0.30.5:8000`（worker-04 已切至 `.5`）。

后台：`http://10.0.30.5:8000`  
探活：`GET http://10.0.30.5:8000/api/ready`

## 只需一个接口

前端点「上传到报告板」时，**只上传导出的 PDF**。  
后台负责：保存 PDF → 解析报告 → 抽出样张入库，并自动关联到该报告。

```
POST http://10.0.30.5:8000/api/reports/upload
Content-Type: multipart/form-data
```

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `pdf` | file | 是 | 报告 PDF（字段名用 `files` 也可以） |

可一次多份：多次 `append("pdf", ...)`。单文件 ≤2GB。

### 前端示例（一个按钮）

```js
async function uploadReportToBoard(pdfBlob, fileName = "report.pdf") {
  const fd = new FormData();
  fd.append("pdf", pdfBlob, fileName);
  const resp = await fetch("http://10.0.30.5:8000/api/reports/upload", {
    method: "POST",
    body: fd,
  });
  const data = await resp.json();
  if (!resp.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data));
  }
  // data.url → 对比台；data.hub_url → 报告管理
  return data;
}
```

### 成功响应（节选）

```json
{
  "ok": true,
  "imported": 1,
  "extracted": 1,
  "photo_count": 12,
  "task_key": "某对比任务",
  "pdf_url": "/media/reports/xxxx_report.pdf",
  "url": "/tasks/某对比任务",
  "hub_url": "/?module=reports",
  "items": [
    {
      "task_key": "某对比任务",
      "title": "某对比任务.pdf",
      "pdf_url": "/media/reports/xxxx_report.pdf",
      "pages": 8,
      "extracted": true,
      "photo_count": 12,
      "note": "已从 PDF 解析 …"
    }
  ]
}
```

- `extracted: true`：已从 PDF 解析出样张并入库  
- PhotoHub「报告管理」可预览/下载 PDF；「样张管理」可见关联样张；对比台：`url`

### 说明

- PDF 需为 PhotoComparer 导出的对比报告（含对比页大图），才能解析出样张  
- 后台不再自行生成报告；展示的就是你们上传的 PDF 原件  
- CORS 已放开  
