# -*- coding: utf-8 -*-
import argparse
import configparser
import enum
import re
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from typing import Any
from tqdm import tqdm
from api.answer import Tiku, DummyTiku
from api.base import Chaoxing, Account, StudyResult, SessionManager, infer_media_type
from api.exceptions import LoginError, InputFormatError
from api.logger import logger
from api.notification import Notification
from api.live import Live
from api.live_process import LiveProcessor
from api.process import increase_learning_count_for_course

try:
    from queue import PriorityQueue, ShutDown
except ImportError:
    from queue import PriorityQueue


    class ShutDown(Exception):
        pass


class ChapterResult(enum.Enum):
    SUCCESS = 0,
    ERROR = 1,
    NOT_OPEN = 2,
    PENDING = 3


def log_error(func):
    def wrapper(*args, **kwargs):
        try:
            func(*args, **kwargs)
        except BaseException as e:
            logger.error(f"Error in thread {threading.current_thread().name}: {e}")
            traceback.print_exception(type(e), e, e.__traceback__)
            raise

    return wrapper


def str_to_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def validate_video_mode(value: Any) -> str:
    """验证视频处理模式。"""
    mode = str(value or "normal").strip().lower()
    if mode not in {"normal", "replay_all"}:
        raise InputFormatError("视频处理模式必须是 normal 或 replay_all")
    return mode


def should_prompt_runtime_options() -> bool:
    """仅无参数启动时，在登录后显示视频模式和题库选择。"""
    return len(sys.argv) == 1


def prompt_runtime_options(common_config: dict[str, Any]) -> None:
    """固定单任务原速，选择视频处理方式和是否使用题库。"""
    common_config["jobs"] = 1
    common_config["speed"] = 1.0
    print("播放方式：单任务，原速 1.0x。")

    while True:
        choice = input(
            "请选择视频处理方式：\n"
            "1. 正常模式（只处理未完成视频，并从历史进度续播）\n"
            "2. 全部重看（忽略平台历史进度，支持本地断点继续）\n"
            "请输入 1 或 2: "
        ).strip()
        if choice == "1":
            common_config["video_mode"] = "normal"
            break
        if choice == "2":
            common_config["video_mode"] = "replay_all"
            break
        print("输入无效，请输入 1 或 2。")

    common_config["reset_replay_progress"] = False
    if common_config["video_mode"] == "replay_all":
        while True:
            choice = input(
                "请选择重看进度：\n"
                "1. 继续上一次重看（默认，无记录的视频从 0 秒开始）\n"
                "2. 重新开始本轮（清除本账号所选课程的本地重看记录）\n"
                "请输入 1 或 2，直接回车继续: "
            ).strip()
            if choice in {"", "1", "2"}:
                common_config["reset_replay_progress"] = choice == "2"
                break
            print("输入无效，请输入 1 或 2。")

    while True:
        choice = input("是否使用题库做题？(y/n，直接回车不使用): ").strip().lower()
        if choice in {"y", "yes", "是"}:
            common_config["use_tiku"] = True
            break
        if choice in {"", "n", "no", "否"}:
            common_config["use_tiku"] = False
            break
        print("输入无效，请输入 y 或 n。")

    logger.info(
        "单任务原速播放，视频处理: {}，使用题库: {}",
        "全部重看（本地记忆）" if common_config["video_mode"] == "replay_all" else "正常续播",
        "是" if common_config["use_tiku"] else "否",
    )


def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description="Samueli924/chaoxing",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    parser.add_argument("--use-cookies", action="store_true", help="使用cookies登录")

    parser.add_argument(
        "-c", "--config", type=str, default=None, help="使用配置文件运行程序"
    )
    parser.add_argument("-u", "--username", type=str, default=None, help="手机号账号")
    parser.add_argument("-p", "--password", type=str, default=None, help="登录密码")
    parser.add_argument(
        "-l", "--list", type=str, default=None, help="要学习的课程ID或班级ID列表(支持 课程ID:班级ID), 以 , 分隔"
    )
    parser.add_argument(
        "--use-tiku", action=argparse.BooleanOptionalAction, default=None,
        help="是否使用已配置的题库做题，默认不使用；--no-use-tiku 可覆盖配置关闭题库",
    )
    parser.add_argument(
        "--video-mode",
        choices=["normal", "replay_all"],
        default="normal",
        help="视频处理方式：normal 正常续播，replay_all 全部重看并自动继续本地进度",
    )
    parser.add_argument(
        "--reset-replay-progress", action="store_true",
        help="全部重看时重新开始本轮，清除本账号所选课程的本地重看记录",
    )
    parser.add_argument(
        "--proxy", type=str, default=None,
        help="网络代理地址，如 http://127.0.0.1:7890；不填则直连（默认忽略系统代理）",
    )

    parser.add_argument(
        "-v",
        "--verbose",
        "--debug",
        action="store_true",
        help="启用调试模式, 输出DEBUG级别日志",
    )
    parser.add_argument(
        "-a", "--notopen-action", type=str, default="retry",
        choices=["retry", "ask", "continue"],
        help="遇到关闭任务点时的行为: retry-重试, ask-询问, continue-继续"
    )

    parser.add_argument("--auto-sign", action="store_true", help="自动签到")
    parser.add_argument(
        "--retry-interval", type=float, default=1.0, help="重试等待时间, 单位秒 (默认1.0)"
    )

    parser.add_argument(
        "-lc",
        "--add-learning-count",
        action="store_true",
        help="开启章节学习次数增加模式",
    )
    parser.add_argument(
        "-tc",
        "--target-count",
        type=int,
        default=100,
        help="章节学习次数目标总次数 (默认100)",
    )

    # 在解析之前捕获 -h 的行为
    if len(sys.argv) == 2 and sys.argv[1] in {"-h", "--help"}:
        parser.print_help()
        sys.exit(0)

    return parser.parse_args()


def load_config_from_file(config_path):
    """从配置文件加载设置"""
    config = configparser.ConfigParser()
    config.read(config_path, encoding="utf8")

    common_config: dict[str, Any] = {}
    tiku_config: dict[str, Any] = {}
    notification_config: dict[str, Any] = {}

    # 检查并读取common节
    if config.has_section("common"):
        common_config = dict(config.items("common"))
        # 处理course_list，将字符串转换为列表
        if "course_list" in common_config and common_config["course_list"]:
            common_config["course_list"] = _parse_course_list(common_config["course_list"])
        if "speed" in common_config or "jobs" in common_config:
            logger.warning("配置中的 jobs、speed 已停用，固定使用单任务和原速 1.0x")
        common_config["speed"] = 1.0
        common_config["jobs"] = 1
        common_config["use_tiku"] = config.getboolean("common", "use_tiku", fallback=False)
        common_config["video_mode"] = validate_video_mode(common_config.get("video_mode", "normal"))
        common_config["reset_replay_progress"] = config.getboolean(
            "common", "reset_replay_progress", fallback=False
        )
        # 处理notopen_action，设置默认值为retry
        if "notopen_action" not in common_config:
            common_config["notopen_action"] = "retry"
        if "retry_interval" in common_config:
            common_config["retry_interval"] = float(common_config["retry_interval"])
        else:
            common_config["retry_interval"] = 1.0
        if "use_cookies" in common_config:
            common_config["use_cookies"] = str_to_bool(common_config["use_cookies"])
        if "add_learning_count" in common_config:
            common_config["add_learning_count"] = str_to_bool(common_config["add_learning_count"])
        if "target_count" in common_config:
            common_config["target_count"] = int(common_config["target_count"])
        if "username" in common_config and common_config["username"] is not None:
            common_config["username"] = common_config["username"].strip()
        if "password" in common_config and common_config["password"] is not None:
            common_config["password"] = common_config["password"].strip()

    # 检查并读取tiku节
    if config.has_section("tiku"):
        tiku_config = dict(config.items("tiku"))

    # 检查并读取notification节
    if config.has_section("notification"):
        notification_config = dict(config.items("notification"))

    return common_config, tiku_config, notification_config


def build_config_from_args(args):
    """从命令行参数构建配置"""
    common_config = {
        "use_cookies": args.use_cookies,
        "username": args.username,
        "password": args.password,
        "course_list": _parse_course_list(args.list) if args.list else None,
        "speed": 1.0,
        "jobs": 1,
        "use_tiku": bool(args.use_tiku),
        "video_mode": args.video_mode,
        "reset_replay_progress": args.reset_replay_progress,
        "notopen_action": args.notopen_action or "retry",
        "retry_interval": args.retry_interval or 1.0,
        "add_learning_count": args.add_learning_count,
        "target_count": args.target_count,
        "proxy": args.proxy,
    }
    return common_config, {}, {}


def init_config():
    """初始化配置"""
    args = parse_args()

    if args.config:
        common_config, tiku_config, notification_config = load_config_from_file(args.config)
        if args.reset_replay_progress:
            common_config["reset_replay_progress"] = True
    else:
        common_config, tiku_config, notification_config = build_config_from_args(args)
    if args.use_tiku is not None:
        common_config["use_tiku"] = args.use_tiku
    if args.proxy is not None:
        common_config["proxy"] = args.proxy
    return common_config, tiku_config, notification_config, args.config


def init_chaoxing(common_config, tiku_config, config_path=None):
    """初始化超星实例"""
    username = common_config.get("username", "")
    password = common_config.get("password", "")
    use_cookies = common_config.get("use_cookies", False)

    # 如果没有提供用户名密码，从命令行获取
    if (not username or not password) and not use_cookies:
        username = input("请输入你的手机号, 按回车确认\n手机号:")
        password = input("请输入你的密码, 按回车确认\n密码:")

    account = Account(username, password)
    # 配置项 proxy 为空表示直连（超星是国内站点，默认不再走系统代理）
    SessionManager.set_proxy(common_config.get("proxy"))
    return Chaoxing(account=account, tiku=DummyTiku(), query_delay=0)


def configure_tiku(chaoxing, common_config, tiku_config, config_path=None):
    """登录后按用户选择初始化题库，关闭时不读取默认题库或访问服务。"""
    if not str_to_bool(common_config.get("use_tiku", False)):
        chaoxing.tiku = DummyTiku()
        chaoxing.kwargs["query_delay"] = 0
        logger.info("未启用题库，将跳过章节测验和作业做题")
        return

    # 设置题库
    tiku = Tiku.get_tiku_from_config(tiku_config, config_path=config_path)  # 载入题库
    tiku.init_tiku()  # 初始化题库
    chaoxing.tiku = tiku
    if tiku.DISABLE:
        logger.warning("已选择使用题库，但题库配置缺失或不可用，做题任务将跳过；请检查 [tiku]")
        return

    # 默认 config.ini 和显式配置文件均使用实际载入的题库配置。
    effective_config = tiku._conf or tiku_config

    # 检查大模型连接（如果使用的是大模型题库）
    # 根据配置文件中的 provider 判断是否为大模型题库
    provider = effective_config.get('provider', '')
    provider_list = [name.strip() for name in provider.split(',') if name.strip()]
    if any(name in ['AI', 'SiliconFlow'] for name in provider_list):
        check_connection = effective_config.get('check_llm_connection', 'true').lower() == 'true'
        if check_connection:
            logger.info(f'正在验证大模型配置 (provider={provider})...')
            if not tiku.check_llm_connection():
                logger.error('大模型连接检查失败')
                choice = input('大模型连接检查失败，无法准确答题，是否继续运行？(Y/n): ').strip().lower()
                # 直接回车默认继续运行
                if choice not in ('', 'y', 'yes'):
                    raise RuntimeError('用户取消运行')
                logger.info('用户选择继续运行...')

    chaoxing.kwargs["query_delay"] = float(effective_config.get("delay", 0))
    logger.info("已启用题库：{}", tiku.name)


def process_job(
        chaoxing: Chaoxing,
        course: dict,
        job: dict,
        job_info: dict,
        speed: float,
        replay_all_videos: bool = False,
) -> StudyResult:
    """处理单个任务点"""
    speed = 1.0  # 保留内部调用签名，播放速度固定为原速。
    # 视频/音频任务
    if job["type"] == "video":
        logger.trace(f"识别到视频任务, 任务章节: {course['title']} 任务ID: {job['jobid']}")
        video_job = job
        if replay_all_videos:
            video_job = dict(job)
            video_job["playTime"] = 0
        primary_type = infer_media_type(video_job)
        fallback_type = "Audio" if primary_type == "Video" else "Video"
        video_result = chaoxing.study_video(
            course,
            video_job,
            job_info,
            _speed=speed,
            _type=primary_type,
            _force_full_playback=replay_all_videos,
        )
        if video_result.is_failure():
            if fallback_type == "Audio":
                logger.warning("当前任务非视频任务, 正在尝试音频任务解码")
            else:
                logger.warning("音频任务解码失败, 正在尝试视频任务解码")
            video_result = chaoxing.study_video(
                course,
                video_job,
                job_info,
                _speed=speed,
                _type=fallback_type,
                _force_full_playback=replay_all_videos,
            )
        if video_result.is_failure():
            logger.warning(
                f"出现异常任务 -> 任务章节: {course['title']} 任务ID: {job['jobid']}, 已跳过"
            )
        return video_result
    # 文档任务
    elif job["type"] == "document":
        logger.trace(f"识别到文档任务, 任务章节: {course['title']} 任务ID: {job['jobid']}")
        return chaoxing.study_document(course, job)
    # 测验任务
    elif job["type"] == "workid":
        logger.trace(f"识别到章节检测任务, 任务章节: {course['title']}")
        return chaoxing.study_work(course, job, job_info)
    # 阅读任务
    elif job["type"] == "read":
        logger.trace(f"识别到阅读任务, 任务章节: {course['title']}")
        return chaoxing.study_read(course, job, job_info)
    # 直播任务
    elif job["type"] == "live":
        logger.trace(f"识别到直播任务, 任务章节: {course['title']} 任务ID: {job['jobid']}")
        try:
            # 准备直播所需参数
            defaults = {
                "userid": chaoxing.get_uid(),
                "clazzId": course.get("clazzId"),
                "knowledgeid": job_info.get("knowledgeid")
            }

            # 创建直播对象
            live = Live(
                attachment=job,
                defaults=defaults,
                course_id=course.get("courseId")
            )

            # 启动直播处理线程
            thread = threading.Thread(
                target=LiveProcessor.run_live,
                args=(live, speed),
                daemon=True
            )
            thread.start()
            thread.join()  # 等待直播处理完成
            return StudyResult.SUCCESS
        except Exception as e:
            logger.error(f"处理直播任务时出错: {str(e)}")
            return StudyResult.ERROR

    logger.error(f"未知任务类型: {job['type']}")
    return StudyResult.ERROR


@dataclass
class ChapterTask:
    index: int
    point: dict[str, Any]
    course: dict[str, Any]
    result: ChapterResult = ChapterResult.PENDING
    tries: int = 0

    def __lt__(self, other):
        """比较两个任务的索引大小，用于优先级队列排序."""
        if not isinstance(other, ChapterTask):
            return NotImplemented
        return self.index < other.index


class JobProcessor:
    def __init__(self, chaoxing: Chaoxing, tasks: list[ChapterTask], config: dict[str, Any]):
        """初始化任务处理器."""
        config["jobs"] = 1
        config["speed"] = 1.0

        self.chaoxing = chaoxing
        self.speed = 1.0
        self.replay_all_videos = validate_video_mode(config.get("video_mode", "normal")) == "replay_all"
        self.max_tries = 5
        self.tasks = tasks
        self.failed_tasks: list[ChapterTask] = []
        self.task_queue: PriorityQueue[ChapterTask] = PriorityQueue()
        self.retry_queue: PriorityQueue[ChapterTask] = PriorityQueue()
        self.wait_queue: PriorityQueue[ChapterTask] = PriorityQueue()
        self.threads: list[threading.Thread] = []
        self.worker_num = 1
        self.config = config
        self.retry_interval = config.get("retry_interval", 1.0)

    def run(self):
        if str_to_bool(self.config.get("reset_replay_progress", False)):
            if not self.replay_all_videos:
                raise InputFormatError("重新开始本轮仅适用于全部重看模式")
            self.chaoxing.replay_progress.reset_courses(
                self.chaoxing.get_uid(), [task.course for task in self.tasks]
            )
            logger.info("已清除本账号所选课程的本地重看记录，本轮从 0 秒开始")

        for task in self.tasks:
            self.task_queue.put(task)

        for i in range(self.worker_num):
            thread = threading.Thread(target=self.worker_thread, daemon=True)
            self.threads.append(thread)
            thread.start()

        threading.Thread(target=self.retry_thread, daemon=True).start()

        self.task_queue.join()
        time.sleep(0.5)
        if hasattr(self.task_queue, "shutdown"):
            self.task_queue.shutdown()

    @log_error
    def worker_thread(self):
        while True:
            try:
                task = self.task_queue.get()
            except ShutDown:
                logger.info("Queue shut down")
                return

            try:
                task.result = process_chapter(
                    self.chaoxing,
                    task.course,
                    task.point,
                    self.speed,
                    self.replay_all_videos,
                )
            except Exception as e:
                # 网络抖动等异常不应直接打死工作线程：线程一退出，队列永远 join 不完，
                # 整个程序就会静默卡死。这里转成普通的失败重试。
                task.tries += 1
                logger.error(
                    f"章节处理异常 {task.course['title']} - {task.point['title']} "
                    f"({type(e).__name__}: {e})，第 {task.tries}/{self.max_tries} 次尝试"
                )
                if task.tries >= self.max_tries:
                    self.failed_tasks.append(task)
                    self.task_queue.task_done()
                else:
                    self.retry_queue.put(task)
                time.sleep(min(self.retry_interval * task.tries, 30))
                continue

            match task.result:
                case ChapterResult.SUCCESS:
                    logger.debug("Task success: {} - {}", task.course["title"], task.point["title"])
                    self.task_queue.task_done()
                    logger.debug(f"unfinished task: {self.task_queue.unfinished_tasks}")

                case ChapterResult.NOT_OPEN:
                    if self.config["notopen_action"] == "continue":
                        logger.warning("章节未开启: {} - {}, 正在跳过", task.course["title"], task.point["title"])
                        self.task_queue.task_done()
                        continue

                    task.tries += 1
                    if task.tries >= self.max_tries:
                        logger.error(
                            "章节未开启: {} - {} 可能由于上一章节的章节检测未完成, 也可能由于该章节因为时效已关闭，"
                            "请手动检查完成并提交再重试。或者在配置中配置(自动跳过关闭章节/开启题库并启用提交)"
                            , task.course["title"], task.point["title"])
                        self.task_queue.task_done()
                        continue

                    # self.wait_queue.put(task)
                    self.retry_queue.put(task)

                case ChapterResult.ERROR:
                    task.tries += 1
                    logger.warning("重试任务 {} - {} ({}/{} 次尝试)", task.course["title"], task.point["title"],
                                   task.tries,
                                   self.max_tries)
                    if task.tries >= self.max_tries:
                        logger.error("任务重试次数达到上限: {} - {}", task.course["title"], task.point["title"])
                        self.failed_tasks.append(task)
                        self.task_queue.task_done()
                        continue
                    self.retry_queue.put(task)

                case _:
                    logger.error("任务 {} 的状态无效 {}", task.result, task.point["title"])
                    self.failed_tasks.append(task)
                    self.task_queue.task_done()

    @log_error
    def retry_thread(self):
        try:
            while True:
                task = self.retry_queue.get()
                self.task_queue.put(task)
                # task_done is not called when a task failed and needs to be retried so if is reinserted into the queue,
                # the task num will increase by one and become more than the real task number
                self.task_queue.task_done()
                time.sleep(self.retry_interval)
        except ShutDown:
            pass


def process_chapter(
        chaoxing: Chaoxing,
        course: dict[str, Any],
        point: dict[str, Any],
        speed: float,
        replay_all_videos: bool = False,
) -> ChapterResult:
    """处理单个章节"""
    logger.info(f'当前章节: {point["title"]}')
    if point.get("has_finished", False):
        logger.info(f'章节：{point["title"]} 目录页显示已完成，正在复核任务卡')

    # 随机等待，避免请求过快
    chaoxing.rate_limiter.limit_rate(random_time=True, random_min=0, random_max=0.2)

    # 获取当前章节的所有任务点
    job_info = None
    jobs, job_info = chaoxing.get_job_list(
        course,
        point,
        include_completed_videos=replay_all_videos,
    )

    # 发现未开放章节, 根据配置处理
    if job_info.get("notOpen", False):
        return ChapterResult.NOT_OPEN

    # 已经默认处理空任务，此处不需要判断
    if not jobs:
        pass

    job_results: list[StudyResult] = []
    for job in jobs:
        result = process_job(
            chaoxing,
            course,
            job,
            job_info,
            speed,
            replay_all_videos=replay_all_videos,
        )
        job_results.append(result)

    for result in job_results:
        if result.is_failure():
            return ChapterResult.ERROR

    return ChapterResult.SUCCESS


def process_course(chaoxing: Chaoxing, course: dict[str, Any], config: dict):
    """处理单个课程"""
    logger.info(f"开始学习课程: {course['title']}")

    # 获取当前课程的所有章节
    point_list = chaoxing.get_course_point(
        course["courseId"], course["clazzId"], course["cpi"]
    )

    # 为了支持课程任务回滚, 采用下标方式遍历任务点

    _old_format_sizeof = tqdm.format_sizeof
    tqdm.format_sizeof = format_time

    tasks = []

    for i, point in enumerate(point_list["points"]):
        task = ChapterTask(point=point, index=i, course=course)
        tasks.append(task)
    p = JobProcessor(chaoxing, tasks, config)
    p.run()

    tqdm.format_sizeof = _old_format_sizeof


def _deduplicate_courses(courses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped = []
    seen_keys = set()
    for course in courses:
        key = (str(course.get("courseId", "")), str(course.get("clazzId", "")))
        if key not in seen_keys:
            deduped.append(course)
            seen_keys.add(key)
    return deduped


def _parse_course_list(raw_value: Any) -> list[str]:
    if raw_value is None:
        return []
    if isinstance(raw_value, str):
        raw_items = [raw_value]
    else:
        raw_items = [str(item) for item in raw_value if item is not None]

    tokens: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        normalized = item.replace("，", ",").replace("、", ",").replace("；", ",").replace(";", ",")
        for part in re.split(r"[,\s]+", normalized):
            token = part.strip()
            if token and token not in seen:
                tokens.append(token)
                seen.add(token)
    return tokens


def _format_course_label(course: dict[str, Any]) -> str:
    parts = [
        f"ID: {course.get('courseId', '')}",
        f"班级ID: {course.get('clazzId', '')}",
        f"课程名: {course.get('title', '')}",
    ]
    teacher = str(course.get("teacher", "") or "").strip()
    desc = str(course.get("desc", "") or "").strip()
    if teacher:
        parts.append(f"教师: {teacher}")
    if desc:
        parts.append(f"说明: {desc}")
    return " ".join(parts)


def _match_courses(
    all_course: list[dict[str, Any]],
    tokens: list[str],
    allow_index: bool = False,
) -> tuple[list[dict[str, Any]], list[str], list[tuple[str, str, list[dict[str, Any]]]]]:
    """按 token 匹配课程，支持 课程ID:班级ID、课程ID、班级ID 及（交互模式下的）列表序号。"""
    matched: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    unmatched: list[str] = []
    token_groups: list[tuple[str, str, list[dict[str, Any]]]] = []

    for token in tokens:
        target_course_id = token
        target_clazz_id: str | None = None
        for sep in (":", "：", "/"):
            if sep in token:
                left, right = token.split(sep, 1)
                target_course_id = left.strip()
                target_clazz_id = right.strip()
                break

        match_kind = ""
        token_matched: list[dict[str, Any]] = []

        if target_clazz_id is not None:
            match_kind = "pair"
            token_matched = [
                c
                for c in all_course
                if str(c.get("courseId", "")) == target_course_id
                and str(c.get("clazzId", "")) == target_clazz_id
            ]
        else:
            by_course = [c for c in all_course if str(c.get("courseId", "")) == token]
            if by_course:
                match_kind = "courseId"
                token_matched = by_course
            else:
                by_clazz = [c for c in all_course if str(c.get("clazzId", "")) == token]
                if by_clazz:
                    match_kind = "clazzId"
                    token_matched = by_clazz
                elif allow_index:
                    idx_str = token[1:] if token.startswith("#") else token
                    if idx_str.isdigit():
                        idx_num = int(idx_str)
                        if 1 <= idx_num <= len(all_course):
                            match_kind = "index"
                            token_matched = [all_course[idx_num - 1]]

        deduped_group = _deduplicate_courses(token_matched)
        if deduped_group:
            token_groups.append((token, match_kind, deduped_group))
            for course in deduped_group:
                key = (str(course.get("courseId", "")), str(course.get("clazzId", "")))
                if key not in seen_keys:
                    matched.append(course)
                    seen_keys.add(key)
        else:
            unmatched.append(token)

    return matched, unmatched, token_groups


def _narrow_multi_clazz_selection(
    course_id: str,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """当一个课程ID对应多个班级时，交互式让用户精确挑选其中一个或多个班级。"""
    title = candidates[0].get("title", "")
    print(f"课程《{title}》(课程ID: {course_id}) 下存在 {len(candidates)} 个不同班级：")
    for idx, course in enumerate(candidates, start=1):
        extra = []
        teacher = str(course.get("teacher", "") or "").strip()
        desc = str(course.get("desc", "") or "").strip()
        if teacher:
            extra.append(f"教师: {teacher}")
        if desc:
            extra.append(f"说明: {desc}")
        suffix = (" " + " ".join(extra)) if extra else ""
        print(f"  [{idx}] 班级ID: {course.get('clazzId', '')}{suffix}")

    while True:
        try:
            sub_raw = input(
                "请输入要学习的班级序号或班级ID（多个用逗号分隔，直接回车或输入 all 选择以上全部班级）: "
            )
        except Exception as e:
            raise InputFormatError("输入格式错误") from e

        sub_tokens = _parse_course_list(sub_raw)
        if not sub_tokens or (len(sub_tokens) == 1 and sub_tokens[0].lower() == "all"):
            return candidates

        chosen: list[dict[str, Any]] = []
        seen_sub: set[str] = set()
        bad_sub: list[str] = []

        for st in sub_tokens:
            picked = next(
                (c for c in candidates if str(c.get("clazzId", "")) == st),
                None,
            )
            if picked is None:
                idx_str = st[1:] if st.startswith("#") else st
                if idx_str.isdigit():
                    idx_num = int(idx_str)
                    if 1 <= idx_num <= len(candidates):
                        picked = candidates[idx_num - 1]
            if picked is not None:
                clid = str(picked.get("clazzId", ""))
                if clid not in seen_sub:
                    chosen.append(picked)
                    seen_sub.add(clid)
            else:
                bad_sub.append(st)

        if bad_sub:
            print(f"未识别的班级选择: {', '.join(bad_sub)}，请重新输入。")
            continue
        if chosen:
            return chosen


def filter_courses(all_course, course_list):
    """过滤要学习的课程"""
    if not all_course:
        return []

    tokens = _parse_course_list(course_list)
    if tokens:
        course_task, unmatched, _ = _match_courses(all_course, tokens, allow_index=False)
        if unmatched:
            if not course_task:
                raise InputFormatError(
                    f"未匹配到任何课程: {', '.join(unmatched)}；请核对课程ID/班级ID后重试"
                )
            logger.warning("以下课程ID/班级ID未在课程列表中找到，已忽略: {}", ", ".join(unmatched))
        return course_task

    # 手动输入要学习的课程ID列表
    print("*" * 10 + "课程列表" + "*" * 10)
    for idx, course in enumerate(all_course, start=1):
        print(f"[{idx}] {_format_course_label(course)}")
    print("*" * 28)
    print(
        "提示: 可输入 序号(如 1)、课程ID、班级ID 或 课程ID:班级ID，多个用逗号分隔；"
        "同一 courseId 下有多个班级时可继续挑选具体班级。"
    )

    while True:
        try:
            raw_input = input(
                "请输入想要学习的课程列表,以逗号分隔（直接回车学习全部课程）,例: 1,2151141,152857865\n"
            )
        except Exception as e:
            raise InputFormatError("输入格式错误") from e

        interactive_tokens = _parse_course_list(raw_input)
        if not interactive_tokens:
            return _deduplicate_courses(all_course)

        course_task, unmatched, token_groups = _match_courses(
            all_course, interactive_tokens, allow_index=True
        )
        if unmatched:
            for bad_token in unmatched:
                print(f"未找到课程 \"{bad_token}\"，请核对上方序号、课程ID或班级ID。")

            if not course_task:
                print("未匹配到任何课程，不会自动切换为全部课程，请重新输入（直接回车则学习全部课程）。")
                continue

            print(
                "已匹配到 {} 门课程: {}".format(
                    len(course_task),
                    ", ".join(f"{c['title']}({c['courseId']}/{c['clazzId']})" for c in course_task),
                )
            )
            try:
                confirm = input("存在未匹配的输入，是否重新输入？(y 重新输入 / n 仅继续已匹配课程): ").strip().lower()
            except Exception as e:
                raise InputFormatError("输入格式错误") from e
            if confirm not in {"n", "no", "否"}:
                continue

        final_courses: list[dict[str, Any]] = []
        seen_final: set[tuple[str, str]] = set()
        for token, match_kind, group in token_groups:
            selected_group = (
                _narrow_multi_clazz_selection(token, group)
                if match_kind == "courseId" and len(group) > 1
                else group
            )
            for course in selected_group:
                key = (str(course.get("courseId", "")), str(course.get("clazzId", "")))
                if key not in seen_final:
                    final_courses.append(course)
                    seen_final.add(key)
        return final_courses


def format_time(num, suffix='', divisor=''):
    total_time = round(num)
    sec = total_time % 60
    mins = (total_time % 3600) // 60
    hrs = total_time // 3600

    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{sec:02d}"

    return f"{mins:02d}:{sec:02d}"


def main():
    """主程序入口"""
    try:
        interactive_runtime_options = should_prompt_runtime_options()
        # 初始化配置
        common_config, tiku_config, notification_config, config_path = init_config()

        common_config["speed"] = 1.0
        common_config["jobs"] = 1
        common_config["video_mode"] = validate_video_mode(common_config.get("video_mode", "normal"))
        common_config["notopen_action"] = common_config.get("notopen_action", "retry")
        
        # 初始化增加章节学习次数配置
        add_learning_count = str_to_bool(common_config.get("add_learning_count", False))
        target_count = int(common_config.get("target_count", 100))
        
        # 初始化超星实例
        chaoxing = init_chaoxing(common_config, tiku_config, config_path=config_path)

        # 设置外部通知
        notification = Notification()
        notification.config_set(notification_config)
        notification = notification.get_notification_from_config()
        notification.init_notification()

        # 检查当前登录状态
        _login_state = chaoxing.login(login_with_cookies=common_config.get("use_cookies", False))
        if not _login_state["status"]:
            raise LoginError(_login_state["msg"])

        if interactive_runtime_options:
            prompt_runtime_options(common_config)
        configure_tiku(chaoxing, common_config, tiku_config, config_path=config_path)
        logger.info("任务执行方式：单任务，视频、音频和直播固定原速 1.0x")

        # 获取所有的课程列表
        all_course = chaoxing.get_course_list()

        # 过滤要学习的课程
        course_task = filter_courses(all_course, common_config.get("course_list"))

        # 开始学习
        logger.info(f"课程列表过滤完毕, 当前课程任务数量: {len(course_task)}")
        if course_task:
            logger.info(
                "将按顺序学习以下课程: {}",
                " | ".join(
                    f"{c.get('title', '未命名课程')}({c.get('courseId', '')}/{c.get('clazzId', '')})"
                    for c in course_task
                ),
            )

        _old_format_sizeof = tqdm.format_sizeof
        tqdm.format_sizeof = format_time

        tasks = []
        for course in course_task:
            logger.info(f"正在读取课程章节: {course['title']}")
            try:
                point_list = chaoxing.get_course_point(
                    course["courseId"], course["clazzId"], course["cpi"]
                )
            except Exception as e:
                # 单个课程的章节读取失败（网络抖动、代理异常等）不应中断整轮任务
                logger.error(
                    f"读取课程章节失败，已跳过该课程: {course['title']} "
                    f"({type(e).__name__}: {e})"
                )
                continue
            for point in point_list["points"]:
                # 使用全局递增索引，避免多门课程的章节因 index 从 0 重置而在 PriorityQueue 中交叉执行
                task = ChapterTask(point=point, index=len(tasks), course=course)
                tasks.append(task)

        # 全局依次执行所有课程的任务点
        p = JobProcessor(chaoxing, tasks, common_config)
        p.run()

        tqdm.format_sizeof = _old_format_sizeof

        logger.info("所有课程学习任务已完成")
        notification.send("chaoxing : 所有课程学习任务已完成")

        # 刷课完成后，如果开启了增加章节学习次数，则执行
        if add_learning_count:
            logger.info("刷课完成，开始增加章节学习次数...")
            common_config["target_count"] = target_count
            for course in course_task:
                increase_learning_count_for_course(chaoxing, course, common_config)
            logger.info("所有课程章节学习次数增加完成")
            notification.send("chaoxing : 所有课程章节学习次数增加完成")
        
    except SystemExit as e:
        if e.code != 0:
            logger.error(f"错误: 程序异常退出, 返回码: {e.code}")
        sys.exit(e.code)
    except KeyboardInterrupt as e:
        logger.error(f"错误: 程序被用户手动中断, {e}")
    except BaseException as e:
        logger.error(f"错误: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        try:
            notification.send(f"chaoxing : 出现错误 {type(e).__name__}: {e}\n{traceback.format_exc()}")
        except Exception:
            pass  # 如果通知发送失败，忽略异常
        raise e


if __name__ == "__main__":
    main()
