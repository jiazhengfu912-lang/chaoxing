# :computer: 超星学习通自动化任务工具（改进版）

<p align="center">
    <a href="https://github.com/jiazhengfu912-lang/chaoxing" target="_blank" style="margin-right: 20px; font-style: normal; text-decoration: none;">
        <img src="https://img.shields.io/github/stars/jiazhengfu912-lang/chaoxing" alt="Github Stars" />
    </a>
    <a href="https://github.com/jiazhengfu912-lang/chaoxing" target="_blank" style="margin-right: 20px; font-style: normal; text-decoration: none;">
        <img src="https://img.shields.io/github/forks/jiazhengfu912-lang/chaoxing" alt="Github Forks" />
    </a>
    <a href="https://github.com/jiazhengfu912-lang/chaoxing" target="_blank" style="margin-right: 20px; font-style: normal; text-decoration: none;">
        <img src="https://img.shields.io/github/languages/code-size/jiazhengfu912-lang/chaoxing" alt="Code-size" />
    </a>
    <a href="LICENSE" target="_blank" style="margin-right: 20px; font-style: normal; text-decoration: none;">
        <img src="https://img.shields.io/github/license/jiazhengfu912-lang/chaoxing" alt="License" />
    </a>
</p>

> [!IMPORTANT]
> 本仓库基于 Samueli924 的 [chaoxing](https://github.com/Samueli924/chaoxing) 项目进行改进，基础版本为上游 `main` 分支提交 [`20d7070`](https://github.com/Samueli924/chaoxing/commit/20d7070c927dec40c50f809083b26d76052e7f50)。本仓库是独立维护的改进版，不代表上游项目的官方版本。

## :books: 项目作用

这是一个使用 Python 编写的超星学习通命令行自动化工具。程序登录后读取课程和章节任务卡，并通过现有处理流程完成视频、音频、直播、文档、阅读和作业等任务点；同时保留题库、通知、未开放章节处理和章节学习次数等上游功能。

## :sparkles: 本改进版新增内容

1. **固定单任务、原速播放**：所有课程章节依次处理，视频、音频和直播使用原速；已取消多任务和倍速选项。
2. **题库做题可选**：无参数启动并登录成功后可选择是否使用题库；默认不使用，启用后按已有 `[tiku]` 配置查询和处理答案。
3. **完成章节再次复核任务卡**：不再仅依据目录页的“已完成”状态跳过章节，避免 PPT 已完成但同章节视频尚未观看时发生漏刷。
4. **显示视频观看状态**：复核时明确输出“视频已观看”或“视频未观看，将开始观看”。
5. **修复无 `job` 字段视频被跳过**：未完成视频即使没有 `job` 字段，也会继续进入视频任务处理流程。
6. **全部重看与本地进度记忆**：可忽略平台历史完成状态重新观看，支持中断后继续本地记录、跳过本轮已重看完成的视频，以及重新开始本轮。
7. **增加无网络回归测试**：覆盖题库开关、固定单任务原速、重看进度恢复和混合 PPT/视频章节等场景。

## :point_up: 上游更新记录
20241021更新通知： 感谢[sz134055](https://github.com/sz134055)提交代码[PR #360](https://github.com/Samueli924/chaoxing/pull/360)，**添加了对题库答题的支持**  

## :books: 使用方法

### 源码运行（Python 3.13+）

1. clone 项目至本地

```bash
git clone --depth=1 https://github.com/jiazhengfu912-lang/chaoxing.git
cd chaoxing
```

2. 安装依赖

```bash
pip install -r requirements.txt
```
或使用 `pip install .`（通过 pyproject.toml 安装依赖）

3. (可选直接运行)

```bash
python main.py
```

#### 无参数启动的交互选择

播放固定为单任务、原速 1.0x。无参数运行时，登录成功后会询问视频处理方式，最后询问是否使用题库做题：

- 正常模式：只处理未完成视频，并从服务器记录的历史进度续播。
- 全部重看：忽略平台的已完成状态和历史进度，默认继续本机上一次重看；没有本地记录的视频从 0 秒开始，本轮已经重看完的视频自动跳过。文档、作业等其他已完成任务不会重复处理。
- 选择全部重看后，可选择“继续上一次重看”（直接回车）或“重新开始本轮”。重新开始仅清除本账号所选课程的本地重看记录。
- 是否使用题库做题：输入 `y` 启用已配置的题库；输入 `n` 或直接回车不使用题库，跳过章节测验和作业做题。

记录自动保存在项目目录下的 `saves/replay_progress.sqlite3`，按账号、课程、班级、章节和视频区分。每次进度上报成功后保存检查点；关机、关闭终端或中断后，下次从最近保存的位置继续，因此可能重复最近一个上报间隔的内容（正常约 30～90 秒视频进度）。本轮所有视频完成后仍保留记录，只有选择重新开始才清除。旧版本没有保存过的重看进度无法自动恢复；更换电脑需在停止脚本后复制该记录文件。

本地记录不保存密码、Cookie 或令牌，`saves/` 已被 Git 忽略。本地重看完成不等于平台有效累计时长达标，最终以学习通服务器记录为准。

使用配置文件或命令行参数时不会弹出这些选择：`video_mode = normal` 为正常模式，`video_mode = replay_all` 为全部重看模式；`use_tiku = true` 启用题库，默认 `false` 不使用。旧配置中的 `jobs`、`speed` 会提示已停用并忽略，固定按单任务原速运行。

4. (可选配置文件运行)

> 复制config_template.ini文件为config.ini文件，修改文件内的账号密码内容

```bash
python main.py -c config.ini
```

5. (可选命令行运行)

```bash
python main.py --video-mode replay_all --no-use-tiku
```

上例会按提示输入登录信息和课程，使用全部重看并自动继续本地记录。`--video-mode normal` 使用正常续播；`--use-tiku` 启用题库，`--no-use-tiku` 关闭题库，这两个参数也可覆盖 `-c config.ini` 中的题库开关。已移除 `-j/--jobs` 和 `-s/--speed`，旧启动命令请删除这些参数。

全部重看模式会自动继续本地记录。如需重新开始本轮，在原命令后增加 `--reset-replay-progress`，下一次继续时去掉该参数。使用配置文件时，在 `[common]` 设置 `video_mode = replay_all`，默认 `reset_replay_progress = false`；也可单次运行 `python main.py -c config.ini --reset-replay-progress` 重新开始。如果在配置中设为 `true`，每次启动都会清除所选课程的重看记录，启动新一轮后应改回 `false`。

> Tips:  
> 如果已安装低版本 Python 推荐使用 `uv` 运行：

```bash
uv run --python 3.13 main.py
```

使用配置文件运行 ：
```bash
uv run --python 3.13 main.py -c config.ini
```

### 打包文件运行
本改进版暂不发布可执行文件。如需使用上游原版打包文件，可从[上游项目 Releases](https://github.com/Samueli924/chaoxing/releases)下载；上游打包文件不包含本仓库新增改进。

1. 从上游项目 Releases 下载 exe 文件
2. (可选直接运行) 双击运行即可
3. (可选配置文件运行) 下载config_template.ini文件保存为config.ini文件，修改文件内的账号密码内容, 执行 `./chaoxing.exe -c config.ini`
4. (可选命令行运行)`./chaoxing.exe -u "手机号" -p "密码" -l 课程ID1,课程ID2,课程ID3...(可选) -a [retry|ask|continue](可选)`

### Docker运行
1. 构建Docker镜像
   ```bash
   docker build -t chaoxing .
   ```

2. 运行Docker容器
   ```bash
   # 直接运行（将使用默认配置模板）
   docker run -it chaoxing
   
   # 使用自定义配置文件运行
   docker run -it -v /本地路径/config.ini:/config/config.ini chaoxing
   ```

3. 配置说明
   - Docker版本默认使用挂载到 `/config/config.ini` 的配置文件
   - 首次运行时，会自动将 `config_template.ini` 复制到该位置作为模板
   - 可以将本地编辑好的配置文件挂载到容器中，按照上述示例命令操作

### 题库配置说明

在配置文件的 `[tiku]` 中填写题库名（`provider`，大小写要一致）和所需 token 等信息，并在 `[common]` 设置 `use_tiku = true`，然后运行 `python main.py -c config.ini`。也可使用 `python main.py -c config.ini --use-tiku` 单次启用。

未使用 `-c` 时，启用题库会读取项目运行目录的 `config.ini` 中的 `[tiku]` 配置。仅填写 `[tiku]` 不会自动启用：无参数启动需在菜单选择 `y`，有参数启动需加 `--use-tiku`。选择不使用时，不初始化题库、不检查大模型连接，也不调用题库服务或提交做题结果。

如果后续章节需要先完成章节检测才能解锁，关闭题库时需自行在学习通完成检测；未开放章节仍按 `notopen_action` 处理。

**提交模式与答题**
不配置题库（既不提供配置文件，也没有放置默认配置文件`config.ini`或填写要使用的题库）视为不使用题库，对于章节检测等需要答题的任务会自动跳过。
题库覆盖率：搜到的题目占总题目的比例
提交模式`submit`值为

- `true`：会答完题，达到题库题目覆盖率提交，没达到只保存，**正确率不做保证**。
- `false`：会答题，但是不会提交，仅保存搜到答案的，随后你可以自行前往学习通查看、修改、提交。**任何填写不正确的`submit`值会被视为`false`**

> 题库名即`answer.py`模块中根据`Tiku`类实现的具体题库类，例如`TikuYanxi`（言溪题库），在填写时，请务必保持大小写一致。

### 已关闭任务点处理配置说明

在配置文件的 `[common]` 部分，可以通过 `notopen_action` 选项配置遇到已关闭任务点时的处理方式:

- `retry` (默认): 遇到关闭的任务点时尝试重新完成上一个任务点，如果连续重试 3 次仍然失败 (或未配置题库及自动提交) 则停止
- `ask`: 遇到关闭的任务点时询问用户是否继续。选择继续后会自动跳过连续的关闭任务点，直到遇到开放的任务点
- `continue`: 自动跳过所有关闭的任务点，继续检查和完成后续任务点

也可以通过命令行参数 `-a` 或 `--notopen-action` 指定处理方式，例如：

```bash
python main.py -a ask  # 使用询问模式
```

### 章节学习次数配置说明

在配置文件的 `[common]` 部分，可以通过下面两个选项控制章节学习次数功能：

- `add_learning_count = false`：是否在完成刷课任务后，继续对课程章节执行学习次数增加
- `target_count = 100`：章节学习次数的目标总次数，程序会轮询课程章节直到达到该次数

当前实现会先完成所选课程的任务点，再统一执行章节学习次数增加流程。如果开启了 `add_learning_count`，它会作为刷课完成后的追加步骤执行，而不是独立模式。

**外部通知配置说明**

这功能会在所有课程学习任务结束后，或是程序出现错误时，使用外部通知服务推送消息告知你（~~有用但不多~~）

与题库配置类似，不填写视为不使用，按照注释填写想要使用的外部通知服务（也是`provider`，大小写要一致），并填写必要的`url`

## :test_tube: 测试

测试不需要连接超星平台：

```powershell
python -m unittest discover -s tests -v
```

当前测试覆盖固定单任务原速、题库启用和关闭、交互输入校验、重看断点恢复，以及混合 PPT/视频章节的复核与漏刷回归场景。真实平台登录和学习效果仍需使用者以自己的账号在本机验收。

## :heart: 上游项目与贡献者

本项目保留上游完整 Git 历史。以下统计和贡献者列表来自原项目 [Samueli924/chaoxing](https://github.com/Samueli924/chaoxing)，感谢原作者及所有上游贡献者。

![Alt](https://repobeats.axiom.co/api/embed/d3931e84b4b2f17cbe60cafedb38114bdf9931cb.svg "Repobeats analytics image")  

<a style="margin-top: 15px" href="https://github.com/Samueli924/chaoxing/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=Samueli924/chaoxing" />
</a>

## :warning: 免责声明
- 本仓库基于采用 GPL-3.0 的上游源码，并继续按 [GPL-3.0 License](LICENSE) 发布。分发本项目或衍生版本时，请遵守许可证并保留相应的许可证与源码义务。
- 本代码仅用于学习、研究和技术交流。使用者应遵守所在地区法律法规、平台服务条款和学校相关规定。
- 他人或组织使用本代码进行的任何**违法行为**与本人无关
