# core/engines/aria2_engine.py
import os
import re
import shutil
import ssl
import subprocess
import sys
from functools import lru_cache

ARIA2_ERROR_CODES = {
    1: "发生未知错误",
    2: "连接超时，目标服务器未响应",
    3: "资源未找到 (HTTP 404 / 链接失效)",
    4: "资源未找到且重试次数已达上限",
    5: "下载速度过慢导致连接中断",
    6: "网络连接异常中断",
    7: "存在未完成的下载任务",
    8: "远程服务器不支持断点续传",
    9: "磁盘剩余空间不足",
    10: "分片哈希校验失败",
    11: "正在进行相同文件的下载",
    12: "正在下载相同的种子信息",
    13: "目标文件已存在",
    14: "文件重命名失败",
    15: "无法打开已存在的文件",
    16: "无法创建新文件或磁盘权限受限",
    17: "本地磁盘文件 I/O 读写错误",
    18: "无法创建保存目录",
    19: "DNS 域名解析失败，请检查网址主机名是否有效",
    20: "无法解析 Metalink 文件",
    21: "FTP 协议命令执行失败",
    22: "HTTP 响应标头格式错误或异常",
    23: "发生过多重定向循环",
    24: "HTTP 身份验证失败 (需有效 Token 或登录权限)",
    25: "无法解析种子 (Torrent) 文件",
    26: "种子文件损坏或缺少关键信息",
    27: "Magnet 磁力链接解析失败",
    28: "aria2 命令参数错误",
    29: "目标服务器拒绝响应或服务不可用 (HTTP 503/地址不可达)",
    30: "RPC 响应数据解析失败",
    31: "校验和 (Checksum) 不匹配",
    32: "校验和计算过程异常",
}


def _resolve_ca_bundle() -> str | None:
    """获取可用的 PEM 根证书路径（优先使用 Python 环境自带的 certifi）"""
    try:
        import certifi

        ca_path = certifi.where()
        if ca_path and os.path.isfile(ca_path):
            return ca_path
    except ImportError:
        pass

    for candidate in (
        os.environ.get("SSL_CERT_FILE"),
        os.environ.get("REQUESTS_CA_BUNDLE"),
        ssl.get_default_verify_paths().cafile,
    ):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


@lru_cache(maxsize=8)
def _supports_ca_certificate_option(aria2_bin: str) -> bool:
    """检测 aria2c 是否基于 OpenSSL/GnuTLS 编译（WinTLS/AppleTLS 不支持 --ca-certificate）"""
    try:
        res = subprocess.run(
            [aria2_bin, "-v"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        out = res.stdout or ""
        return ("OpenSSL" in out) or ("GnuTLS" in out)
    except Exception:
        return False


def _is_valid_executable(path):
    """校验目标文件是否存在且具有可执行属性"""
    if not path or not os.path.isfile(path):
        return False
    if sys.platform.startswith("win"):
        return path.lower().endswith(".exe") or os.access(path, os.X_OK)
    return os.access(path, os.X_OK)


def detect_aria2_path(custom_path=""):
    """跨平台智能探测系统中可用的 aria2 可执行文件绝对路径"""
    # 1. 优先使用用户在设置中指定的自定义路径
    if custom_path and custom_path.strip():
        c_path = os.path.abspath(os.path.expanduser(custom_path.strip()))
        if _is_valid_executable(c_path):
            return c_path

    # 2. 检查系统全局 PATH 环境变量
    sys_aria = shutil.which("aria2c")
    if sys_aria and _is_valid_executable(sys_aria):
        return sys_aria

    # 3. 检查当前 Python / Conda 虚拟环境
    py_env_dirs = [
        sys.prefix,
        getattr(sys, "base_prefix", sys.prefix),
    ]
    for env_dir in py_env_dirs:
        candidates = [
            os.path.join(env_dir, "bin", "aria2c"),
            os.path.join(env_dir, "bin", "aria2c.exe"),
            os.path.join(env_dir, "Scripts", "aria2c.exe"),
            os.path.join(env_dir, "aria2c.exe"),
            os.path.join(env_dir, "aria2c"),
        ]
        for cand in candidates:
            if _is_valid_executable(cand):
                return cand

    # 4. 常见包管理器与桌面客户端路径扫描
    search_paths = []

    if sys.platform.startswith("win"):
        user_profile = os.environ.get("USERPROFILE", "")
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        app_data = os.environ.get("APPDATA", "")
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        prog_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        prog_data = os.environ.get("ProgramData", r"C:\ProgramData")
        sys_drive = os.environ.get("SystemDrive", "C:")

        search_paths.extend(
            [
                os.path.join(
                    local_app_data, r"Programs\Motrix\resources\engine\aria2c.exe"
                ),
                os.path.join(
                    app_data, r"Local\Programs\Motrix\resources\engine\aria2c.exe"
                ),
                os.path.join(prog_files, r"Motrix\resources\engine\aria2c.exe"),
                os.path.join(prog_files_x86, r"Motrix\resources\engine\aria2c.exe"),
                os.path.join(prog_files, r"Persepolis Download Manager\aria2c.exe"),
                os.path.join(prog_files_x86, r"Persepolis Download Manager\aria2c.exe"),
                os.path.join(
                    local_app_data, r"Programs\Persepolis Download Manager\aria2c.exe"
                ),
                os.path.join(user_profile, r"scoop\apps\aria2\current\aria2c.exe"),
                os.path.join(user_profile, r"scoop\shims\aria2c.exe"),
                os.path.join(prog_data, r"chocolatey\bin\aria2c.exe"),
                os.path.join(prog_data, r"chocolatey\lib\aria2\tools\aria2c.exe"),
                os.path.join(sys_drive, r"\tools\aria2\aria2c.exe"),
                os.path.join(sys_drive, r"\aria2\aria2c.exe"),
                os.path.join(user_profile, r"aria2\aria2c.exe"),
                os.path.join(user_profile, r"Downloads\aria2\aria2c.exe"),
                os.path.join(user_profile, r".aria2\aria2c.exe"),
                r"D:\tools\aria2\aria2c.exe",
                r"D:\aria2\aria2c.exe",
                r"E:\aria2\aria2c.exe",
            ]
        )

    elif sys.platform.startswith("darwin"):
        home = os.path.expanduser("~")
        search_paths.extend(
            [
                "/opt/homebrew/bin/aria2c",
                "/usr/local/bin/aria2c",
                "/opt/local/bin/aria2c",
                "/Applications/Motrix.app/Contents/Resources/engine/aria2c",
                f"{home}/Applications/Motrix.app/Contents/Resources/engine/aria2c",
                "/Applications/Persepolis Download Manager.app/Contents/Resources/aria2c",
                f"{home}/.local/bin/aria2c",
            ]
        )

    else:
        home = os.path.expanduser("~")
        search_paths.extend(
            [
                "/usr/bin/aria2c",
                "/usr/local/bin/aria2c",
                "/opt/aria2/aria2c",
                "/opt/aria2c/bin/aria2c",
                "/opt/Motrix/resources/engine/aria2c",
                f"{home}/.local/bin/aria2c",
                f"{home}/.linuxbrew/bin/aria2c",
                "/home/linuxbrew/.linuxbrew/bin/aria2c",
                "/var/lib/snapd/snap/bin/aria2c",
                f"{home}/bin/aria2c",
            ]
        )

    for path in search_paths:
        if path and _is_valid_executable(path):
            return os.path.abspath(path)

    return None


import logging
from collections import deque

logger = logging.getLogger(__name__)

# ... 中间 ARIA2_ERROR_CODES、_is_valid_executable、detect_aria2_path 保持不变 ...


def _mask_proxy(proxy: str | None) -> str:
    """对可能包含账号密码的代理地址做脱敏处理"""
    if not proxy:
        return "None"
    return re.sub(r"://([^:@]+):([^:@]+)@", r"://***:***@", proxy)


def run_aria2_task(
    task,
    aria2_bin,
    final_url,
    target_dir,
    file_name,
    fake_ua,
    proxy=None,
    on_complete_callback=None,
):
    """跨平台启动 Aria2 命令行子进程下载 (支持断点续传、全局网络代理与日志解析)"""
    os.makedirs(target_dir, exist_ok=True)

    cmd = [
        aria2_bin,
        "-c",
        "-x",
        "16",
        "-s",
        "16",
        "-k",
        "1M",
        "--file-allocation=trunc",
        "--disk-cache=64M",
        "--summary-interval=1",
        "--console-log-level=notice",
        "--allow-overwrite=true",
        "--auto-file-renaming=false",
        f"--header=User-Agent: {fake_ua}",
        "-d",
        target_dir,
        "-o",
        file_name,
    ]

    if proxy:
        cmd.append(f"--all-proxy={proxy}")

    cmd.append(final_url)

    env_proxies = {
        k: _mask_proxy(os.environ.get(k))
        for k in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        )
        if os.environ.get(k)
    }
    logger.info(
        "启动 Aria2 任务: file=%s, bin=%s, dir=%s, proxy=%s, env_proxies=%s",
        file_name,
        aria2_bin,
        target_dir,
        _mask_proxy(proxy),
        env_proxies or "None",
    )

    try:
        env = os.environ.copy()
        ca_bundle = _resolve_ca_bundle()
        if ca_bundle:
            env.setdefault("SSL_CERT_FILE", ca_bundle)
            if _supports_ca_certificate_option(aria2_bin):
                cmd.append(f"--ca-certificate={ca_bundle}")
            logger.debug("使用 CA 根证书: %s", ca_bundle)
        process = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        task["process_ref"] = process
        task["status"] = "DOWNLOADING"

        progress_regex = re.compile(
            r"\[#\w+\s+([\d\.]+\w+)/([\d\.]+\w+)\((\d+)%\).*?DL:([\d\.]+\w+)"
        )
        output_logs = deque(maxlen=30)

        for line in iter(process.stdout.readline, ""):
            if task["cancel_flag"]:
                logger.info("收到取消信号，终止 Aria2 进程: %s", file_name)
                process.terminate()
                break

            clean_line = line.strip()
            if clean_line:
                output_logs.append(clean_line)
                logger.debug("[aria2:%s] %s", file_name, clean_line)

            match = progress_regex.search(line)
            if match:
                task["downloaded"] = match.group(1)
                task["total"] = match.group(2)
                task["progress"] = float(match.group(3))
                task["speed"] = f"{match.group(4)}/s"

        process.stdout.close()
        return_code = process.wait()

        if task["cancel_flag"]:
            task["status"] = "CANCELLED"
            task["speed"] = "0 B/s"
            logger.info("Aria2 下载已取消: %s", file_name)
        elif return_code == 0:
            task["status"] = "COMPLETED"
            task["progress"] = 100.0
            task["speed"] = "0 B/s"
            logger.info("Aria2 下载完成: %s", file_name)
            if callable(on_complete_callback):
                on_complete_callback()
        else:
            task["status"] = "FAILED"
            task["speed"] = "0 B/s"

            logs_snapshot = list(output_logs)
            logger.error(
                "Aria2 下载失败: file=%s, return_code=%s, bin=%s\n--- aria2 输出日志 ---\n%s",
                file_name,
                return_code,
                aria2_bin,
                "\n".join(logs_snapshot) if logs_snapshot else "(无输出)",
            )

            err_lines = [
                l
                for l in logs_snapshot
                if "[ERROR]" in l or "Exception:" in l or "error" in l.lower()
            ]
            detail = (
                err_lines[-1]
                if err_lines
                else (logs_snapshot[-1] if logs_snapshot else "")
            )
            reason = ARIA2_ERROR_CODES.get(return_code, f"进程退出代码 {return_code}")
            task["error_msg"] = f"下载失败: {reason}" + (
                f" ({detail})" if detail else ""
            )

    except (OSError, subprocess.SubprocessError) as e:
        task["status"] = "FAILED"
        task["speed"] = "0 B/s"
        task["error_msg"] = f"执行 aria2 失败: {e}"
        logger.exception("执行 Aria2 子进程异常: file=%s, bin=%s", file_name, aria2_bin)
