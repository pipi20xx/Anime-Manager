"""
BGM 缓存命名空间（引擎已上移到 recognition.data_provider.cache_engine）。

保留本模块仅为兼容既有 import：
  - client.py 使用 `cached_fetch` / `UpstreamError`
  - 测试使用 `BGM_CACHE`
实际策略全部在 `recognition.data_provider.cache_engine.CacheNamespace`，
BGM 与 TMDB 共用引擎代码，但熔断/并发状态各自独立（BGM_CACHE / TMDB_CACHE）。
"""
from recognition.data_provider.cache_engine import (  # noqa: F401
    CacheNamespace,
    UpstreamError,
    DEFAULT_TTL_HOURS,
    BACKOFF_BASE_SECONDS,
    BACKOFF_MAX_SECONDS,
    SWR_DEFAULT,
    get_namespace,
)

# BGM 专属命名空间：熔断状态只影响 BGM，不会拖累其它数据源
BGM_CACHE = get_namespace("bangumi")

# 兼容旧的函数式调用：client.py 里 `from .cache_layer import cached_fetch`
cached_fetch = BGM_CACHE.fetch
