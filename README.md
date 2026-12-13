# MindPile

MindPile 是一个围绕个人记忆组织训练、复盘与成果的个人工作台。系统名称和启动封面已经内置，主入口为「免登录体验」与「载入我的成果」，进入后包含今日、记忆库、练习室、数据画布、推进和研究助手六个主入口。

## 视觉与入口

- 启动时先展示 MindPile 全屏封面，再通过平滑转场进入工作台。
- 主色为雾灰白、粉蓝和少量荧光黄绿，工作台内部沿用同一套颜色。
- 封面品牌字支持鼠标轻微视差，移动端会自动收起侧边预览卡。

真实任务复盘与成果工作台。系统围绕六个主入口组织：

1. **今日**：根据当前计划和最近完成情况，主动给出下一步。
2. **记忆库**：按关于我、偏好、目标、人物关系、经历、近期状态和成长反馈分类管理个人记忆。支持搜索、列表/表格视图、直接编辑、标记已解决、删除和变更记录。
3. **练习室**：技术面试、学术答辩、职场沟通和关系沟通四个固定练习场。非面试场景会综合场景相关性、未解决问题、目标紧迫度、重复出现和用户重要性选择记忆。支持声音输入、压力追问、完整对话留档和练习报告。
4. **数据画布**：导入 CSV/XLSX，用自然语言提问，编辑图表并导出 PNG/XLSX；《证据局》作为页内训练入口，不占用主导航。
5. **推进**：管理任务便签、自由清单、重点标记、AI 阶段分析和桌面浮签。
6. **研究助手**：导入论文、生成证据矩阵、研究缺口、可检验假设与正式综述，并导出 Word。每篇文献会形成结构化研究记忆，跨项目显示相关证据、潜在冲突和可复用方法；分析结束后展示本次记忆变化。

成果库不再占用主导航，可从“今日 → 最近成果 → 查看全部”进入。

## 桌面浮签

推进页支持多张任务便签并存：

- 小任务全部完成后，便签进入“待归档”，不会直接删除。
- 点击“揉成纸团并归档”后播放收束动画，并保留到“已归档”筛选。
- 点击“显示到桌面”可打开带置顶能力的 Chrome / Edge 文档浮窗。
- 浮窗内勾选任务会与主页面即时同步；全部完成后也可直接归档。

当前版本的桌面浮签依附浏览器，关闭浏览器后会结束。它不是 Windows 桌面挂件，也不具备开机后自动恢复能力。完整桌面常驻需要后续单独制作 Tauri / Electron 客户端。

## 启动

```powershell
cd D:\mindpile-project\outputs\cognitive-platform-v2
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

访问 `http://127.0.0.1:8000`。

## Pilo 记忆点击演示

演示脚本会自动创建隔离数据库、临时账号和本地服务，不会写入正式账号。运行结束后自动清理测试数据，并在 `output/playwright/` 生成报告和截图。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\output\playwright\run_pilo_memory_demo.ps1
```

无界面运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\output\playwright\run_pilo_memory_demo.ps1 -Headless -StepDelayMs 100
```

## 数据存储

导入的数据集与测试临时文件默认保存到：

```text
D:\Codex\temp\cognitive-studio
```

可通过 `COGNITIVE_DATA_DIR` 覆盖。账户、登录会话与训练事件默认保存在项目根目录的 SQLite 文件；数据库位置可通过 `COGNITIVE_DB` 修改。游客计划保存在浏览器 `localStorage`。

## 个人资料与个性化

注册时可填写称呼、职业、行业、职业阶段和当前目标；登录后可在“成果库 → 编辑个人信息”中随时修改。《证据局》会按职业和行业推荐案件。

Pilo 会保存完整用户对话，并把生活事件、关系近况、偏好和训练结果提炼为可编辑的长期记忆。对话上下文中的无主语陈述默认解析为用户本人。练习室只召回与当前场景相关、仍有效且允许用于练习的记忆，并在练习中展示对象、目标和推荐原因。

## 开源与依赖

- Chart.js：本地交互图表。
- openpyxl：读取与导出 XLSX。
- pypdf：读取 PDF 论文正文。
- python-docx：导出正式综述 Word 文档。
- Python 标准库 CSV：读取 CSV。
- FastAPI、SQLite、ReportLab：后端接口、持久化与 PDF 报告。

模型不可用时，练习室、证据局、数据分析和图表仍可使用本地规则。Pilo 的自由对话优先使用本地模型；未配置本地模型时，会沿用现有 OpenAI 兼容模型配置。

## 模型配置

```powershell
$env:DEEPSEEK_API_KEY="your-key"
$env:DEEPSEEK_MODEL="deepseek-chat"
```

项目根目录的 `.env` 也支持同样的配置项。请勿提交真实密钥。
