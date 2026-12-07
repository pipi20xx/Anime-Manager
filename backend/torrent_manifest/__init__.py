"""torrent_manifest：种子文件清单与冻结识别事实的写入/读取模块。

对外只暴露两个门面：
- TorrentManifestWriter：RSS 推送成功后写表（由订阅源开关 parse_torrent_manifest 控制）
- TorrentManifestResolver：整理任务识别前查表（由任务开关 use_recognized_manifest 控制）

设计约束：数据来源完全不依赖 qB。文件清单与 info_hash 均来自程序自行下载并解析的
.torrent 字节，save_path 为推送时冻结的配置值；磁力链没有种子字节，因此不写表，
整理查不到时回退原有识别流程。
"""
from .writer import TorrentManifestWriter
from .resolver import TorrentManifestResolver

__all__ = ["TorrentManifestWriter", "TorrentManifestResolver"]
