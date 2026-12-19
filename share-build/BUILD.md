# 分享版构筑工程（直取源码真源）

构筑器 `build.py` 入库于源码库 `share-build/`，构筑产物落平级 `checkin-secure-build/`（不入源码库）。所有输入从源码真源 `workbuddy-auto-checkin/host/` 按精确白名单拉取，产物不反向污染主仓。

## 一、它能解决什么、不能解决什么

**能**：把明文 `.py` 编成原生 exe，让别人无法直接读到源码（防顺手反编译）。

**不能**（务必先接受这三点再用）：
- **不防篡改/二次分发**：二进制发出去无法阻止复制。这需要代码签名 + 在线授权，与本工程无关。
- **不防抓包学协议**：端点、body、令牌在运行时流量/进程里可见，与本工程无关。
- **非绝对防逆向**：内存 dump、动态调试仍可还原逻辑；Nuitka 只是抬高门槛。

## 二、为什么要"静态化改造"（核心）

主仓当前是 `boot → tray_host → payload → plugins` 的动态加载链（runpy），且 `core/`、`gui/`、`credential/` 包化。Nuitka 是静态编译器，看不到 runpy 动态路径，也看不到插件目录扫描——直接编译会导致 exe 内插件全空（签到链不执行）、缺包。`build.py patch` 阶段做四件事（**业务判据零改动**，只换加载方式与路径基准）：

1. 新建 `secure_boot.py` 静态 `import tray_host` 替代 boot 的 runpy 与外置文件校验；入口先把 `.work/` 根加入 `sys.path` 使 `core`/`gui`/`plugins` 包可被定位。
2. `gui/bootstrap._payload` 的 runpy → 静态 `import payload` + 托盘三符号（`_tray_notify`/`_tray_balloon`/`_cfg_wake`）属性注入；符号先在 payload globals 就位，其顶层转发循环再送往 core 消费模块（等价 runpy 的 `init_globals` 语义）。
3. `core/plugins._discover_plugins` 的按路径 import → 顶层静态 import 插件模块 + `vars(mod)` 取 ns（C2 底座能力经参数 ctx 取得，无注入符号）；保留 `SPEC` typed 校验、重名检查、`depends_on` 拓扑、能力校验、hook 解析逐字不变。**插件模块由构筑器 `build.py` 的 `_discover_plugins()` 在模块加载期动态扫描 `host/plugins/*.py` 得出**（匹配 `<数字>_<名>.py`、排除 `field_probe`、按序号升序），据此生成静态 import 行、模块 tuple 与虚拟序号 tuple——**构筑器零硬编码插件名/序号，增删插件或改序号时本文件零改动**；无 `<数字>_` 结构的插件文件 fail-closed 报停，避免漏采。插件启动序号真源为主仓文件名 `<数字>_` 前缀（主仓 `_order_from_filename` 解析，主仓 `SPEC` 已无 order 字段）；静态版落盘名剥离前缀，`sync`/`patch` 按发现顺序补虚拟机文件名喂给同一解析函数，故静态版四插件 order 为 1/3/4/5（`renewal/checkin/growth/buddy_box`；`depends_on` 链已全序，order 仅 tie-break）。
4. 路径基准：`core/config`、`core/plugins`、`log_store`、`payload`、`gui/win32` 五处的 `__file__`/`sys.executable` 改为 `WB_SECURE_BASE or sys.argv[0]` 目录（onefile 下 `sys.executable` 是临时解压目录、`sys.argv[0]` 才是原 exe）。第六处是 `gui/settings` 的 `_autostart_cmd()`：原逻辑靠 `sys.frozen` 判冻结态，Nuitka 不设该标志→误走源码态分支，把 onefile 临时解释器 + 同目录 `boot.py` 写进注册表 Run 项（二者皆不存在），开机启动必失效；改为一律以 `sys.argv[0]`（原 exe 本体）为准，`--background` 尾参语义不变。`config.json` 已删除，静态种子在 `defaults.DEFAULT_CONFIG`（代码内），运行时设置落 `state/runtime.json`。

**编译白名单**（`PY_FILES`，当前 36 文件）：顶层 5（`tray_host/payload/log_store/credential_store/defaults`）+ `core/` 13（含非空 `__init__.py`，含 `notify/schedule/token/plugin_helpers/selftest`）+ `gui/` 9（含非空 `__init__.py`，`logview` 已改名 `log_view`）+ `credential/` 5（`__init__/base/crypto/scan/store`，四层单向无环包）+ `plugins/` N（N 由 `_discover_plugins()` 动态发现、当前 4：`01_renewal/03_checkin/04_growth/05_buddy_box`，`sync` 落盘剥离前缀供静态 import；增删插件自动跟随）。**排除**：`boot.py`（secure_boot 替代）、`build.py`（开发期构筑器）、`doctor.py`（离线自检工具）、`plugins/*_field_probe.py`（临时诊断）、`tests/`、`logs/`、`state/`、`*.exe`（仅图标源）。

## 三、目录结构与数据流向

```
workbuddy-auto-checkin/           源码库（git）
├── host/                         唯一真源（零改动）
└── share-build/                  构筑器入库目录（本工程）
    ├── build.py                  编排器（全部自动化）
    └── BUILD.md                  本文档

checkin-secure-build/             产物目录（平级，不入 git）
├── manifest.sha256               sync 时生成的真源 SHA256 清单（版本追溯）
├── .work/                        中间态：真源白名单副本 + 静态化改造（每次 sync 清空）
├── cython_src/                   可选：人工改写的核心模块 .pyx + setup.py
├── build/                        Cython 中间产物（.pyd/.so）
└── dist/                         最终 exe + 首次运行生成的 config/logs/state（分享用）
```

数据单向：`host/`（真源，只读）→ `share-build/build.py`（编排）→ `checkin-secure-build/.work/`（中间态，可丢）→ `dist/`（产物）。主仓永不反向写入。

## 四、前置依赖

Python 解释器需装 `nuitka`（缺则 `build.py` 打印安装命令、不假装成功）。**强烈建议装 `zstandard`**（或 `pip install "nuitka[onefile]"`）：缺它时 onefile 只做无压缩打包，含 cryptography 的产物约 37MB；装上后 Nuitka 自动启用 payload 压缩（实测压缩率 27.17%，产物约 9.8MB），体积差近 4 倍，且不影响功能。Cython 可选。C 编译器：实测可用路径为 **Visual Studio Build Tools 2026**（MSVC 14.52 + Windows SDK 10.0.26100），Nuitka 内置 SCons 自动识别；MinGW64 不支持本机 Python 3.13，zig 路径实测缺 SDK 头文件不通（异地 Python 3.11 环境则用缓存的 MinGW64 gcc 15.2.0，可正常编译）。

**踩坑**：Nuitka 的 MSVC 环境缓存若首次在 `reg.exe` 被拦截时写坏（`%LOCALAPPDATA%/Nuitka/Nuitka/Cache/scons-msvc-config/content-14.5.json` 里 SDK 路径为空），后续一直命中坏环境报 `Windows SDK must be installed`；删除该缓存让 Nuitka 重建即可。含 cryptography 触发 `onefile_dll_mode`，中文路径下 `getWindowsShortPathName` 转换 def 文件失败报 `LNK1104`，故输出到 `tempfile.mkdtemp()` 纯 ASCII 目录编译再拷回 `dist/`。另：本机火绒（HipsDaemon）会拦截 ccache 子进程写临时 `.txt`，令 C 编译阶段报 `ccache: error: Failed to write to .../ccache-*.txt: Permission denied`；设环境变量 `WB_NUITKA_NO_CCACHE=1` 令构筑器追加 `--disable-cache=ccache` 走普通编译即可绕过（默认不设、保持常规加速，故此坑仅影响设该环境的机器）。

## 五、用法

```
PY="<装了 nuitka + zstandard + cryptography 的 Python 解释器绝对路径>"
"$PY" share-build/build.py           # 一条龙：sync -> patch -> cython -> nuitka -> verify
"$PY" share-build/build.py sync      # 仅从真源拉取白名单到 .work/（覆盖、幂等）
"$PY" share-build/build.py patch     # 仅静态化改造（失败即停）
"$PY" share-build/build.py nuitka    # 编译 exe（需 C 编译器 + zstandard）
"$PY" share-build/build.py verify    # 校验产物与无明文泄漏
```

`PY` 按本机实际解释器填写（勿硬编码某台机器的用户目录）；本机可用 `py -0p` 或 `where python` 定位。

**每次主仓源码更新后**：直接跑 `build.py`，`sync` 从真源拉最新白名单、`patch` 重新改造，产物自动更新——无需手搓副本。若源码改到 patch 锚点所在行（入口/注入/路径基准），`patch` 会报"锚点异常"并停——此时需同步更新 `build.py` 的 `PATCH_RULES`（唯一需人工介入的情况，属结构性变更，理应复核）。

## 六、验证状态与边界

- 机检 `host/tests/test_share_build.py` 10 项：白名单精确性、插件动态发现（排除 field_probe／纳入 buddy_box／import 串无硬编码）、排除开发测试脚本、包标记处理、锚点真源命中、无 config 依赖、onefile 运行时基准护栏命中/注释豁免、settings 自启动锚点在白名单、临时目录跑 sync+patch 验证 runpy 清零与 buddy_box 落盘、分享版 host.log 剔除（no-op patch）；全量用例数随版本演进，以 `unittest discover` 实跑为准（本版 186）。
- fail-closed：`patch` 13 处锚点全命中、任何缺失/次数不符即停；patch 后扫描参与编译模块无 `runpy.run_path` 残留。
- onefile 运行时基准护栏：`verify` 扫描参与编译模块的代码行（剔除 `#` 注释），凡裸用 `sys.executable` / `sys.frozen` / `getattr(sys, "frozen")` 即 FAIL——治本防复发，杜绝未来新增模块再次把「临时解释器 / 恒 False 的冻结标志」用于路径或命令推导。机检 `test_T5b` 覆盖命中与注释豁免，`test_T6` 覆盖 patch 后 `settings.py` 无裸用且 verify PASS。
- 源码态结构探针：stub 替换凭证依赖后 import patch 后 `core.plugins`，确认 `PLUGIN_GRAPH` 产出 4 插件（含 buddy_box）、拓扑正确、ctx 参数全链可达（含 `RETRY_MAX` 字段）——证明静态化非空壳。
- 编译：`verify PASS` 后 exe 落 `dist/wb-checkin-bate.exe`（PE 头 `4d5a`）；隔离冒烟（空凭证 + `api_base` 不可达 + `WB_SECURE_BASE` 隔离）确认 `daemon.log` 出现 `daemon started` → 守卫链 → `next run at`，无真实签到/续期请求。
- **仍未验证的边界**：反编译抵抗度、跨机搬迁（换机器后凭证发现路径）——需与目标环境实测。

## 七、与"免重打包热更新"架构的取舍

主仓自用走外置 `.py` + runpy（改脚本免重打包）；分享版选"保护优先"——全量静态编译，每次源码变更都要重跑 `build.py`。这是二选一。
