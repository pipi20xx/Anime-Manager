"""AniBT 站点常量：命名空间、端点与字段上限。"""

ANIBT_NS = "https://anibt.net/xmlns/rss/1.0/"
TORRENT_NS = "https://anibt.moe/xmlns/0.1/"

DEFAULT_BASE_URL = "https://anibt.net"
GLOBAL_RSS_PATH = "/rss/magnets.xml"
ANIME_RSS_PATH = "/rss/anime.xml"

PROVIDER = "anibt"

# 站点标签数量/长度上限（防御坏数据：坏值丢弃、从不整条失败）
MAX_CUSTOM_TAGS = 64
MAX_TAG_LEN = 128
