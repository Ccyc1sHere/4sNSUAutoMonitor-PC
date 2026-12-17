# 4s活动监控 - 电脑端

Windows 11 桌面端活动监控工具，接口与手机端一致。

## 运行结构

```text
4sAutoMonitorPC\
  4sAutoMonitorPC.exe    稳定启动器（PyInstaller，含 Python/依赖）
  app\
    app.pyz              业务代码（普通更新只替换这个）
  assets\
    icon.ico
    icon.png
  使用说明.md
```

- 普通版本更新只下载 `app.pyz`，不下载 exe；
- 只有启动器版本不足时，更新页会提示并额外下载新启动器；
- 启动器在 `app.pyz` 启动失败时会尝试回退 `app.pyz.bak`。

## 功能

- 平台登录（账号密码 + 滑块验证码）
- 活动广场：全部 / 未报名 / 已报名 / 审核中 / 报名失败 / 取消报名
- 活动卡片：报名时间、活动时间、签到时间、学分、活动地点、人数限额与满员
- 主/次排序：活动开始时间、发布时间，可在设置中调整
- 后台常驻：默认每 5 分钟扫描一次
- 新活动：Windows 11 右下角弹窗 + 邮件（默认发到 227677545@qq.com）
- 设置：刷新间隔、扫描时段、弹窗开关、全屏静默、邮件配置、开机自启、关闭到托盘
- 托盘菜单：打开、立即扫描、暂停/恢复监控、账号、设置、退出
- 顶部页面切换：活动监控 / 我的成就 / 平台首页，默认显示活动监控
- 我的成就：内嵌 WebView2 加载 https://study.nsu.edu.cn/qualityActive/myAchievement
- 平台首页：内嵌 WebView2 加载 https://study.nsu.edu.cn/index，页面内链接继续在软件内浏览
- 内嵌页自动注入平台登录令牌；支持后退/前进/刷新；WebView2 不可用时提示重试并提供系统浏览器备用入口
- 独立账号页：登录状态、账号/学校/租户、重新登录/切换账号、退出登录
- 登录失效：顶部横幅 + “重新登录”入口；15 秒会话检测，及时发现被其他端顶下线
- 暂停监控后立即停止倒计时，恢复后重新按间隔扫描
- 软件更新：设置页“检查更新”，只下载 app.pyz；需要时同时更新启动器

## 源码运行

```powershell
cd E:\4sAutoNotice\pc
python -m pip install -r requirements.txt
python main.py
```

或双击 `run.bat`（使用 pythonw，无控制台窗口）。

## 打包

```powershell
cd E:\4sAutoNotice\pc
powershell -ExecutionPolicy Bypass -File build.ps1
```

产物：

```text
E:\4sAutoNotice\release_pc\4sAutoMonitorPC-<版本>\
E:\4sAutoNotice\release_pc\4sAutoMonitorPC-<版本>.zip
E:\4sAutoNotice\release_pc\updates\app-<版本>.pyz
E:\4sAutoNotice\release_pc\updates\manifest.json
```

## GitHub Release 更新发布

PC 仓库：`Ccyc1sHere/4sNSUAutoMonitor-PC`

每次普通更新：

```text
Tag：v1.2.1（必须高于 version.py 的 APP_VERSION）
Assets：
  app-v1.2.1.pyz
  manifest.json
状态：已发布，不能是 draft/prerelease
```

`manifest.json` 示例：

```json
{
  "version": "1.2.1",
  "min_launcher": 1,
  "app_asset": "app-v1.2.1.pyz",
  "app_sha256": "....",
  "launcher_asset": "4sAutoMonitorPC.exe",
  "launcher_sha256": "...."
}
```

- `min_launcher` 大于用户当前启动器版本时，更新页会显示“需要更新启动器”，并同时下载 `launcher_asset`（通常命名为 `4sAutoMonitorPC.exe`）；
- 普通更新只替换 `app/app.pyz`，不动 exe；
- 配置在 `%APPDATA%\4sAutoNotice`，更新不会丢失。

## QQ 邮箱配置（必须）

邮件通知需要 QQ 邮箱的 **SMTP 授权码**，不是 QQ 登录密码。

1. 登录 QQ 邮箱网页版；
2. 设置 → 账户 → POP3/IMAP/SMTP 服务；
3. 开启 SMTP 服务，生成授权码；
4. 软件“设置 → 邮件通知”填写：
   - SMTP 服务器：`smtp.qq.com`
   - 端口：`465`
   - 发件邮箱：你的 QQ 邮箱
   - SMTP 授权码：上一步生成的授权码
   - 收件邮箱：默认 `227677545@qq.com`
5. 点“发送测试邮件”确认。

授权码使用 Windows DPAPI 加密后保存在 `%APPDATA%\4sAutoNotice\config.json`。

## 数据目录

```text
%APPDATA%\4sAutoNotice\
  config.json          设置与加密后的密码/授权码
  session.json         登录 token
  state.json           已见活动、上次扫描、待发送邮件
  detail_cache.json    活动详情缓存（12 小时）
  logs\app.log         运行日志
  logs\launcher.log    启动器日志
  logs\update.log      更新替换日志
```

删除该目录会重置登录与本地状态（下次启动当作首次扫描，不会补发历史活动）。

## 稳定性设计

- 扫描线程单线程串行，异常只记录不退出；
- 网络 10s 连接 / 20s 读取超时；
- 登录失效自动 refresh-token，失败后暂停扫描并提示重新登录；
- 扫描失败指数退避（60s → 120s → 240s，最多一个周期）；
- 邮件独立线程，失败进待发队列，下次扫描重试；
- 配置原子写入；
- 单实例互斥；
- 详情补全缓存 12 小时，单轮最多 20 条；
- app.pyz 更新保留 `.bak`，启动失败自动回退。

## 更新记录

- **v1.7.0**：更新模块支持系统代理/自定义代理（适配本地加速器端口，如 127.0.0.1:26561）、Windows 证书库（truststore）；更新页新增“打开发布页”“选择本地更新包”离线导入；失败提示细分 SSL/代理/超时。
- **v1.6.2**：背景改为整窗内容区全局背景层并修正移动/缩放同步（背景层严格贴合主窗口）；“全局内容区 / 仅活动监控页”作用域实际生效；页面切换不再透出桌面。
- **v1.6.1**：修复页面过渡透出桌面（动画改为不透明遮罩揭示/滑动）；修复自定义壁纸溢出窗口/错位（背景改在主窗口列表 Canvas 内绘制，不再使用透明窗口）。
- **v1.6.0**：修复活动列表滚动空白与顶部过度滚动；设置页现代化（开关/步进器/主题）；新增界面动画类型/时长/开关；新增个性化（8 套主题、背景图 9 种模式、模糊/遮罩/视差、格式校验与压缩、对比度提示、恢复默认设置）。
- **v1.5.0**：平台“我的成就 / 平台首页”改为内嵌 WebView2 在软件主窗口内显示（不再单独打开浏览器），注入登录令牌并支持页内导航。
- **v1.4.0**：主界面顶部新增“活动监控 / 我的成就 / 平台首页”切换，默认活动监控；新增“我的成就”平台入口和平台首页入口。
- **v1.3.0**：独立“账号”页；15 秒会话监视（及时发现被其他端顶下线）；暂停监控立即清零倒计时；全新 UI（圆角按钮、统计卡片、滑入提示、淡入动画、卡片悬停）；设置改为分类页。
- v1.2.0：改为稳定启动器 + `app.pyz`；普通更新只下载 app.pyz；启动器不兼容时在更新页提示。
- v1.1.0：新增 GitHub Release 检查更新、下载 exe、替换并重启。
- v1.0.1：修复设置页鼠标滚轮。
- v1.0.0：首个电脑端版本。
